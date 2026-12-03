import sqlite3, json, unicodedata, re, csv
from collections import Counter
from pathlib import Path
from project_io import export_file
from defusedxml.ElementTree import iterparse
from pymarc import MARCReader, Record, Field, Subfield, XMLWriter
from rapidfuzz import fuzz
from subject_review import compound_subject, subject_decision, subject_suggestions, save_subject_review, export_subject_proposals, save_subject_batch, preview_subject, suggested_text, SUBDIVISION_LABELS, name_match

TYPES = {'100':'Personas','110':'Entidades','111':'Congresos','130':'Titulos uniformes','148':'Cronologicos','150':'Materias','151':'Geograficos','155':'Genero y forma'}
MAP = {str(t):str(a) for a,ts in [(100,[100,600,700,800]),(110,[110,610,710,810]),(111,[111,611,711,811]),(130,[130,630,730,830,240]),(148,[648]),(150,[650]),(151,[651]),(155,[655])] for t in ts}
CODES = {'100':'abcdq','110':'abcdn','111':'acdenq','130':'adfghklmnoprs','148':'a','150':'ab','151':'a','155':'ab'}
def norm(s):
    return ' '.join(''.join(c for c in unicodedata.normalize('NFKD',s.casefold()) if not unicodedata.combining(c)).split())
def connect(path):
    db=sqlite3.connect(path)
    try:
        tables = {name for name, in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if tables:
            required = {
                'records': 'id bib control title level fields',
                'candidates': 'id kind original ind heading status target note',
                'occurrences': 'candidate record tag field',
                'extras': 'kind value record',
                'history': 'id stamp candidate old',
            }
            for table, columns in required.items():
                actual = {row[1] for row in db.execute(f'PRAGMA table_info({table})')}
                if not set(columns.split()) <= actual:
                    raise ValueError('El archivo no es un proyecto SFI compatible.')
    except (sqlite3.Error, ValueError):
        db.close()
        raise
    db.row_factory=sqlite3.Row
    db.executescript("""
    PRAGMA foreign_keys=ON;
    CREATE TABLE IF NOT EXISTS records(id INTEGER PRIMARY KEY, bib TEXT, control TEXT, title TEXT, level TEXT, fields TEXT);
    CREATE TABLE IF NOT EXISTS candidates(id INTEGER PRIMARY KEY, kind TEXT, original TEXT, ind TEXT, heading TEXT, status TEXT DEFAULT 'Pendiente', target INTEGER, note TEXT DEFAULT '', UNIQUE(kind,original,ind));
    CREATE TABLE IF NOT EXISTS occurrences(candidate INTEGER REFERENCES candidates(id), record INTEGER REFERENCES records(id), tag TEXT, field TEXT);
    CREATE INDEX IF NOT EXISTS occ_candidate ON occurrences(candidate);
    CREATE INDEX IF NOT EXISTS cand_kind ON candidates(kind,status);
    CREATE INDEX IF NOT EXISTS cand_target ON candidates(target);
    CREATE TABLE IF NOT EXISTS extras(kind TEXT, value TEXT, record INTEGER);
    CREATE INDEX IF NOT EXISTS extras_kind_value ON extras(kind,value);
    CREATE TABLE IF NOT EXISTS subject_reviews(
        candidate INTEGER PRIMARY KEY REFERENCES candidates(id),
        decision TEXT NOT NULL CHECK(decision IN ('tematica','personal')),
        person INTEGER REFERENCES candidates(id),
        subdivisions TEXT NOT NULL DEFAULT '[]',
        note TEXT NOT NULL DEFAULT ''
    );
    CREATE INDEX IF NOT EXISTS subject_person ON subject_reviews(person);
    CREATE TABLE IF NOT EXISTS history(id INTEGER PRIMARY KEY, stamp TEXT DEFAULT CURRENT_TIMESTAMP, candidate INTEGER, old TEXT);
    """)
    db.create_function('norm',1,norm)
    return db
def xml_records(path):
    root=None
    for event,e in iterparse(path,events=('start','end')):
        if root is None: root=e
        if event=='end' and e.tag.split('}')[-1]=='record':
            fields=[]; leader=''
            for f in e:
                tag=f.tag.split('}')[-1]
                if tag=='leader': leader=f.text or ''
                elif tag=='controlfield': fields.append([f.get('tag'),'','', [['',f.text or '']]])
                elif tag=='datafield': fields.append([f.get('tag'),f.get('ind1',' '),f.get('ind2',' '),[[s.get('code'),s.text or ''] for s in f]])
            yield leader,fields
            e.clear()
            if root is not e: root.remove(e)
def records(path):
    if Path(path).suffix.lower() in ('.xml','.marcxml'):
        yield from xml_records(path)
    else:
        with open(path,'rb') as f:
            for r in MARCReader(f,to_unicode=True):
                if r is None: raise ValueError('Registro ISO 2709 invalido')
                yield str(r.leader),[[x.tag,'','',[['',x.data]]] if x.is_control_field() else [x.tag,x.indicator1,x.indicator2,[[s.code,s.value] for s in x.subfields]] for x in r.fields]
def values(fields,tag,code):
    return [v for t,_,__,ss in fields if t==tag for c,v in ss if c==code]
def pack(x): return json.dumps(x,ensure_ascii=False,separators=(',',':'))
def unpack(x): return json.loads(x)
def import_catalog(db,path,progress=lambda n:None):
    if db.execute('SELECT count(*) FROM records').fetchone()[0]: raise ValueError('Crear un proyecto nuevo para otra importacion')
    cache={}; n=0
    with db:
        for leader,fs in records(path):
            n+=1
            first=lambda t,c: next(iter(values(fs,t,c)),'')
            rid=db.execute('INSERT INTO records(bib,control,title,level,fields) VALUES(?,?,?,?,?)',(first('999','c'),first('001',''),' '.join(values(fs,'245','a')+values(fs,'245','b')),leader[7:8],pack(fs))).lastrowid
            for tag,i1,i2,ss in fs:
                kind=MAP.get(tag)
                if kind:
                    # Name-title combinations retain the title rather than silently becoming person-only records.
                    if kind in ('100','110','111') and any(c=='t' for c,v in ss): continue
                    sub=[[c,' '.join(v.split())] for c,v in ss if c in CODES[kind] and v.strip()]
                    if not any(c=='a' for c,v in sub): continue
                    head=pack(sub); ind=i2 if tag in ('240','830') else i1
                    if kind in ('148','150','151','155'): ind=' '
                    key=(kind,head,ind)
                    if key not in cache:
                        cache[key]=db.execute('INSERT INTO candidates(kind,original,ind,heading) VALUES(?,?,?,?)',(kind,head,ind,head)).lastrowid
                    db.execute('INSERT INTO occurrences VALUES(?,?,?,?)',(cache[key],rid,tag,pack([tag,i1,i2,ss])))
                for c,v in ss:
                    if (tag in ('260','264') and c=='b') or (tag=='490' and c=='a') or (tag=='773' and c=='t'):
                        db.execute('INSERT INTO extras VALUES(?,?,?)',({'260':'Editoriales','264':'Editoriales','490':'Series','773':'Analiticas'}[tag],v,rid))
            if n%1000==0: progress(n)
        if not n: raise ValueError('Archivo sin registros')
    progress(n)
    return n
def display(s): return ' '.join('$'+c+' '+v for c,v in unpack(s))
def edit(db,id,heading,status,note='',target=None):
    with db:
        if not db.in_transaction:
            db.execute('BEGIN IMMEDIATE')
        _edit(db,id,heading,status,note,target)

def _edit(db,id,heading,status,note,target):
    row=db.execute('SELECT * FROM candidates WHERE id=?',(id,)).fetchone()
    if row is None: raise ValueError('Candidato inexistente')
    if status not in ('Pendiente', 'Aprobado', 'Descartado', 'Fusionado') or (status == 'Fusionado') != (target is not None):
        raise ValueError('Estado y destino de fusión incompatibles.')
    if row['target'] is not None:
        raise ValueError('Deshacer la fusión anterior antes de editar.')
    if status in ('Descartado', 'Fusionado') and (
        db.execute('SELECT 1 FROM subject_reviews WHERE person=? OR candidate=?', (id, id)).fetchone()
        or db.execute('SELECT 1 FROM candidates WHERE target=?', (id,)).fetchone()
    ):
        raise ValueError('El candidato tiene revisiones o variantes vinculadas.')
    if compound_subject(row):
        review=subject_decision(db,id)
        if status=='Fusionado': raise ValueError('No fusionar materias compuestas como variantes de autoridad; revisar su estructura.')
        if status=='Aprobado' and (not review or review['decision']!='tematica'):
            raise ValueError('Revisar materia compuesta antes de aprobarla como autoridad tematica.')
    sub=unpack(heading)
    if not isinstance(sub,list) or any(not isinstance(x,list) or len(x)!=2 or not isinstance(x[0],str) or len(x[0])!=1 or x[0] not in CODES[row['kind']] or not isinstance(x[1],str) or not x[1].strip() for x in sub) or not any(c=='a' for c,v in sub): raise ValueError('Subcampos invalidos')
    if target is not None:
        other=db.execute('SELECT * FROM candidates WHERE id=?',(target,)).fetchone()
        if other and compound_subject(other): raise ValueError('No fusionar hacia una materia compuesta; revisar su estructura.')
        if not other or other['status']=='Descartado' or target==id or other['kind']!=row['kind'] or other['target'] is not None or db.execute('SELECT 1 FROM candidates WHERE target=?',(id,)).fetchone(): raise ValueError('Fusion invalida')
    db.execute('INSERT INTO history(candidate,old) VALUES(?,?)',(id,pack(dict(row))))
    db.execute('UPDATE candidates SET heading=?,status=?,note=?,target=? WHERE id=?',(heading,status,note,target,id))

def approve_selected(db, selections):
    """Una transacción, con historial individual compatible con proyectos anteriores."""
    selections = list(selections)
    if not selections or len({cid for cid, _ in selections}) != len(selections):
        raise ValueError('Seleccionar candidatos distintos.')
    with db:
        if not db.in_transaction:
            db.execute('BEGIN IMMEDIATE')
        for cid, heading in selections:
            row = db.execute('SELECT * FROM candidates WHERE id=?', (cid,)).fetchone()
            if not row or row['heading'] != heading or row['status'] != 'Pendiente':
                raise ValueError(f'El candidato {cid} cambió o ya fue revisado.')
            _edit(db,cid,heading,'Aprobado',row['note'],None)
    return len(selections)
def undo(db):
    row=db.execute('SELECT * FROM history ORDER BY id DESC LIMIT 1').fetchone()
    if not row:return False
    old=unpack(row['old'])
    with db:
        if old.get('_subject_batch_event'):
            for entry in old['entries']:
                db.execute('DELETE FROM subject_reviews WHERE candidate=?',(entry['id'],))
                previous=entry['previous']
                if previous:
                    db.execute('INSERT INTO subject_reviews(candidate,decision,person,subdivisions,note) VALUES(?,?,?,?,?)',(previous['candidate'],previous['decision'],previous['person'],previous['subdivisions'],previous['note']))
        elif old.get('_subject_review_event'):
            db.execute('DELETE FROM subject_reviews WHERE candidate=?',(old['id'],))
            previous=old['_subject_review']
            if previous:
                db.execute('INSERT INTO subject_reviews(candidate,decision,person,subdivisions,note) VALUES(?,?,?,?,?)',(previous['candidate'],previous['decision'],previous['person'],previous['subdivisions'],previous['note']))
        else:
            db.execute('UPDATE candidates SET heading=?,status=?,note=?,target=? WHERE id=?',(old['heading'],old['status'],old['note'],old['target'],old['id']))
        db.execute('DELETE FROM history WHERE id=?',(row['id'],))
    return True
def export_csv(db,path):
    with export_file(db,path,'w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f); w.writerow(['ID','Tipo','Original','Propuesto','Estado','Destino','Nota','Apariciones'])
        for r in db.execute('SELECT c.*, (SELECT count(*) FROM occurrences o WHERE o.candidate=c.id) n FROM candidates c'):
            w.writerow([r['id'],r['kind'],display(r['original']),display(r['heading']),r['status'],r['target'],r['note'],r['n']])
def authority_indicators(db, row):
    if row['kind'] != '130':
        return [row['ind'] or ' ', ' ']
    # Older projects stored the first indicator of 830. Recover from preserved fields.
    digits = set()
    for field, in db.execute('SELECT DISTINCT field FROM occurrences WHERE candidate=?', (row['id'],)):
        tag, first, second, _ = unpack(field)
        digits.add(second if tag in ('240', '830') else first)
    if not digits:
        digits.add(row['ind'])
    if len(digits) != 1 or next(iter(digits)) not in tuple('0123456789'):
        raise ValueError(f"Verificar los caracteres de no alfabetización del título ID {row['id']}.")
    return [' ', digits.pop()]

def fixed_authority_data(date):
    data = [' '] * 40
    data[:6] = date.strftime('%y%m%d')
    for index in (6, 7, 10, 11, 12, 13, 14, 15, 16, 28, 29, 31, 32, 33):
        data[index] = '|'
    data[9], data[17], data[39] = 'a', 'n', 'd'
    return ''.join(data)

def export_marc(db,path):
    from datetime import date
    # A confirmed personal-subject proposal is not a separate 150 authority.
    approved=list(db.execute("SELECT c.* FROM candidates c LEFT JOIN subject_reviews sr ON sr.candidate=c.id WHERE c.status='Aprobado' AND c.target IS NULL AND COALESCE(sr.decision,'')<>'personal'"))
    blocked=[r['id'] for r in approved if compound_subject(r) and not subject_decision(db,r['id'])]
    if blocked: raise ValueError('Revisar materias compuestas aprobadas antes de exportar (ID: '+', '.join(map(str,blocked[:20]))+')')
    for r in approved:
        for v in db.execute('SELECT * FROM candidates WHERE target=?',(r['id'],)):
            if compound_subject(v): raise ValueError('Hay una fusion antigua de una materia compuesta (ID '+str(v['id'])+'); deshacer y revisar antes de exportar.')
    if not approved: raise ValueError('No hay autoridades aprobadas')
    seen=set()
    for r in approved:
        k=(r['kind'],tuple(authority_indicators(db,r)),pack(unpack(r['heading'])))
        if k in seen: raise ValueError('Encabezamientos aprobados duplicados; revisar antes de exportar')
        seen.add(k)
    xml=Path(path).suffix.lower()=='.xml'
    with export_file(db,path,'wb') as f:
        writer=XMLWriter(f) if xml else None
        for r in approved:
            rec=Record(leader='00000nz  a2200000n  4500',force_utf8=True)
            rec.add_field(Field(tag='008',data=fixed_authority_data(date.today())))
            rec.add_field(Field(tag=r['kind'],indicators=authority_indicators(db,r),subfields=[Subfield(c,v) for c,v in unpack(r['heading'])]))
            variants=set()
            for v in db.execute('SELECT * FROM candidates WHERE target=?',(r['id'],)):
                indicators = authority_indicators(db,v)
                key = (tuple(indicators), pack(unpack(v['original'])))
                if key == (tuple(authority_indicators(db,r)), pack(unpack(r['heading']))) or key in variants:continue
                variants.add(key)
                rec.add_field(Field(tag=str(int(r['kind'])+300),indicators=indicators,subfields=[Subfield(c,t) for c,t in unpack(v['original'])]))
            rec.add_field(Field(tag='670',indicators=[' ',' '],subfields=[Subfield('a','Catalogo Biblioteca Emilio Carilla, UNT; revision local')]))
            if writer:writer.write(rec)
            else:
                data = rec.as_marc()
                if len(data) > 99999 or any(len(field.as_marc('utf-8')) > 9999 for field in rec.fields):
                    raise ValueError(f"Autoridad {r['id']} demasiado extensa para ISO 2709. Exportar como XML.")
                f.write(data)
        if writer:writer.close(close_fh=False)
    return len(approved)
