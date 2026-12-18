"""Decisiones locales sobre grupos de series, con reversión atómica por lote."""
import hashlib
import json
import uuid
from series_group import analyze

def pack(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))

def group_id(group):
    return hashlib.sha256(pack(group).encode('utf-8')).hexdigest()

def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS series_decisions(
        gid TEXT PRIMARY KEY, group_key TEXT NOT NULL,
        status TEXT NOT NULL CHECK(status IN ('approved','rejected','merged','pending')),
        heading TEXT NOT NULL, target TEXT, note TEXT NOT NULL,
        revision TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS series_history(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        stamp TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        changes TEXT NOT NULL)""")

def inventory(db):
    groups, issues = analyze(db)
    return {group_id(g): (g, rows) for g, rows in groups.items()}

def current(db, gid):
    row = db.execute("""SELECT gid,group_key,status,heading,target,note,revision
                        FROM series_decisions WHERE gid=?""", (gid,)).fetchone()
    return list(row) if row else None

def validate_heading(heading):
    if not isinstance(heading, (list,tuple)) or not heading:
        raise ValueError('Encabezamiento vacío')
    for pair in heading:
        if (not isinstance(pair,(list,tuple)) or len(pair)!=2 or
                pair[0] not in ('a','n','p','d','f','g','k','l','m','o','r','s') or
                not isinstance(pair[1],str) or not pair[1].strip()):
            raise ValueError('Subcampo de título inválido')
    if heading[0][0]!='a' or sum(p[0]=='a' for p in heading)!=1:
        raise ValueError('Se requiere un único $a inicial')

def apply(db, changes):
    """Cada cambio exige gid, revision observada (None si nuevo), status y nota.
    heading contiene pares MARC; target se usa únicamente en fusiones.
    """
    changes = list(changes)
    if not changes or len({c['gid'] for c in changes}) != len(changes):
        raise ValueError('Lote vacío o grupos repetidos')
    if db.in_transaction:
        raise ValueError('Finalizar transacción previa')
    with db:
        db.execute('BEGIN IMMEDIATE')
        initialize(db)
        known = inventory(db)
        before = []
        for c in changes:
            gid = c['gid']
            if gid not in known:
                raise ValueError('Grupo inexistente')
            group = known[gid][0]
            old = current(db,gid)
            if c['revision'] != (old[6] if old else None):
                raise ValueError('La decisión cambió; actualizar la revisión')
            status = c['status']
            if status not in ('approved','rejected','merged','pending'):
                raise ValueError('Estado inválido')
            target = c.get('target')
            if (status=='merged') != bool(target) or target==gid:
                raise ValueError('Destino incompatible')
            heading = c.get('heading',[])
            if status=='approved':
                validate_heading(heading)
                if group[1] not in ('490','440','830'):
                    raise ValueError('Los encabezamientos nombre-título requieren revisión especializada')
            if status=='merged':
                if target not in known:
                    raise ValueError('Destino inexistente')
                other = known[target][0]
                if (len(group[0])!=1 or group[0]!=other[0] or
                        group[1:3]!=other[1:3] or group[4:]!=other[4:]):
                    raise ValueError('Contextos incompatibles para fusión')
            before.append((gid,old))
            db.execute('INSERT OR REPLACE INTO series_decisions VALUES(?,?,?,?,?,?,?)',
                       (gid,pack(group),status,pack(heading),target,
                        str(c.get('note','')),uuid.uuid4().hex))
        # Validate final state, not input order. No chains or dangling destinations.
        if db.execute("""SELECT 1 FROM series_decisions m
            LEFT JOIN series_decisions t ON t.gid=m.target
            WHERE m.status='merged' AND (t.gid IS NULL OR t.status<>'approved')
            LIMIT 1""").fetchone():
            raise ValueError('Toda fusión debe apuntar a un grupo aprobado')
        db.execute('INSERT INTO series_history(changes) VALUES(?)',(pack(before),))
    return len(changes)

def undo(db):
    if db.in_transaction:
        raise ValueError('Finalizar transacción previa')
    with db:
        db.execute('BEGIN IMMEDIATE')
        initialize(db)
        event = db.execute('SELECT id,changes FROM series_history ORDER BY id DESC LIMIT 1').fetchone()
        if not event:
            return False
        for gid,old in json.loads(event[1]):
            if old is None:
                db.execute('DELETE FROM series_decisions WHERE gid=?',(gid,))
            else:
                old[6]=uuid.uuid4().hex
                db.execute('INSERT OR REPLACE INTO series_decisions VALUES(?,?,?,?,?,?,?)',old)
        db.execute('DELETE FROM series_history WHERE id=?',(event[0],))
    return True
