"""Heuristic suggestions only. No changes to source records or authority decisions."""
import json,re,csv
from functools import lru_cache
from collections import defaultdict
from itertools import combinations
from rapidfuzz import fuzz
from subject_review import _key,_a,_initials,name_match,compound_subject

def parts(row):
    return parsed_heading(row['heading'])

@lru_cache(maxsize=8192)
def parsed_heading(heading):
    return tuple(tuple(pair) for pair in json.loads(heading))

def dates(row):
    return set(re.findall(r'\b\d{4}\b',' '.join(v for c,v in parts(row) if c=='d')))

def initials_match(a,b):
    return bool(name_match(a,b) or name_match(b,a))

def compare(a,b):
    if a['kind']!=b['kind'] or a['ind']!=b['ind'] or compound_subject(a) or compound_subject(b):return None
    x,y=_a(a['heading']),_a(b['heading']); k,l=_key(x),_key(y)
    if not k or not l:return None
    # Preserve all qualifiers except dates; dates require explicit comparison.
    qa=[(c,_key(v)) for c,v in parts(a) if c not in ('a','d')]
    qb=[(c,_key(v)) for c,v in parts(b) if c not in ('a','d')]
    if qa!=qb:return None
    da,db=dates(a),dates(b)
    if a['kind']=='100':
        raw_a=' '.join(v for c,v in parts(a) if c=='d')
        raw_b=' '.join(v for c,v in parts(b) if c=='d')
        if raw_a and raw_b and normalize_date(raw_a)!=normalize_date(raw_b):
            return None # conservative, including partial or conflicting dates
    elif [(c,_key(v)) for c,v in parts(a) if c=='d']!=[(c,_key(v)) for c,v in parts(b) if c=='d']:return None
    if k==l:
        return (95 if parts(a)==parts(b) or (da and da==db) else 88,'Nombre normalizado idéntico; confirmar identidad')
    if a['kind']=='100' and initials_match(x,y):
        return (85 if da and da==db else 78,'Iniciales compatibles; comprobar identidad y fechas')
    if a['kind']=='110' and (acronym(k)==l.replace(' ','') or acronym(l)==k.replace(' ','')) and min(len(k),len(l))>=3:
        return (68,'Posible sigla institucional; verificar fuente')
    if a['kind'] in ('100','110','111','151','150','155','130'):
        if a['kind']=='100':
            if ',' not in x or ',' not in y:return None
            sx,gx=x.split(',',1);sy,gy=y.split(',',1)
            if _key(gx)!=_key(gy) and _key(sx)!=_key(sy):return None
        ratio=fuzz.ratio(k,l)
        if min(len(k),len(l))>=9 and ratio>=93:
            return (72,'Similitud ortográfica %.0f%%; no demuestra equivalencia'%ratio)
    return None

def normalize_date(value):
    return ''.join(value.casefold().split()).replace('–', '-').replace('—', '-')

def acronym(s):
    words=[w for w in s.split() if w not in ('de','del','la','las','el','los','y','the','of')]
    return ''.join(w[0] for w in words) if len(words)>=3 else ''

def blocks(row):
    name=_a(row['heading']);k=_key(name);kind=row['kind']
    if not k:return set()
    keys={(kind,'exact',k)}
    if kind=='100':
        if _initials(name):keys.add((kind,'initials',_initials(name)))
        if ',' in name:
            a,b=name.split(',',1);keys.add((kind,'surname',_key(a)));keys.add((kind,'given',_key(b)))
    elif kind=='110':
        if acronym(k):keys.add((kind,'sigla',acronym(k)))
        if len(k.replace(' ',''))<=10:keys.add((kind,'sigla',k.replace(' ','')))
    if len(k)>=9:
        keys.add((kind,'prefix',k[:5]));keys.add((kind,'suffix',k[-5:]))
    return keys

def publisher_key(s):
    k=_key(s)
    # Only remove explicit publisher descriptors at the beginning, not legal suffixes.
    return re.sub(r'^(editorial|ediciones|edicion|editora|ed)\s+','',k)

def scan_advanced(db,progress=lambda n:None):
    rows={r['id']:r for r in db.execute("SELECT * FROM candidates WHERE target IS NULL AND status<>'Descartado'") if not compound_subject(r)}
    bins=defaultdict(list);geo=defaultdict(list)
    row_blocks = {i: blocks(r) for i, r in rows.items()}
    for i,r in rows.items():
        for key in row_blocks[i]:bins[key].append(i)
        if r['kind']=='151':geo[_key(_a(r['heading']))].append(i)
    db.executescript("""
    CREATE TABLE IF NOT EXISTS advanced_pairs(a INTEGER,b INTEGER,score INTEGER,reason TEXT,PRIMARY KEY(a,b));
    CREATE TABLE IF NOT EXISTS advanced_geo(matter INTEGER,place INTEGER,reason TEXT,PRIMARY KEY(matter,place));
    CREATE TABLE IF NOT EXISTS advanced_publishers(value TEXT PRIMARY KEY,group_key TEXT,uses INTEGER);
    CREATE TABLE IF NOT EXISTS advanced_meta(key TEXT PRIMARY KEY,value TEXT);
    CREATE TABLE IF NOT EXISTS advanced_dismissed(a INTEGER,b INTEGER,heading_a TEXT,heading_b TEXT,PRIMARY KEY(a,b));
    """)
    eligible={k for k,ids in bins.items() if len(ids)<=180}
    skipped=len(bins)-len(eligible)
    with db:
        for t in ('advanced_pairs','advanced_geo','advanced_publishers','advanced_meta'):db.execute('DELETE FROM '+t)
        for n,(key,ids) in enumerate(bins.items(),1):
            if key not in eligible:continue
            for a,b in combinations(sorted(ids),2):
                if key!=min(row_blocks[a] & row_blocks[b] & eligible):continue
                hit=compare(rows[a],rows[b])
                if hit:db.execute('INSERT INTO advanced_pairs VALUES(?,?,?,?)',(a,b,*hit))
            if n%1000==0:progress(n)
        for r in rows.values():
            if r['kind']=='150':
                for pid in geo.get(_key(_a(r['heading'])),[]):
                    db.execute('INSERT INTO advanced_geo VALUES(?,?,?)',(r['id'],pid,'Coincidencia con nombre geográfico local; comprobar si corresponde 651'))
        pubs=defaultdict(list)
        for v,n in db.execute("SELECT value,count(*) FROM extras WHERE kind='Editoriales' GROUP BY value"):
            k=publisher_key(v)
            if k:pubs[k].append((v,k,n))
        for group in pubs.values():
            if len(group)>1:db.executemany('INSERT INTO advanced_publishers VALUES(?,?,?)',group)
        db.execute("INSERT INTO advanced_meta VALUES('skipped',?)",(str(skipped),))
    return len(rows)

def pair_queue(db):
    return db.execute("""SELECT p.*,a.heading ha,b.heading hb,a.kind,
    (SELECT count(*) FROM occurrences WHERE candidate=a.id) na,
    (SELECT count(*) FROM occurrences WHERE candidate=b.id) nb
    FROM advanced_pairs p JOIN candidates a ON a.id=p.a JOIN candidates b ON b.id=p.b
    LEFT JOIN advanced_dismissed d ON d.a=p.a AND d.b=p.b AND d.heading_a=a.heading AND d.heading_b=b.heading
    WHERE a.target IS NULL AND b.target IS NULL AND a.status<>'Descartado' AND b.status<>'Descartado' AND d.a IS NULL
    ORDER BY p.score DESC,na+nb DESC,p.a,p.b""")

def dismiss(db,a,b):
    with db:
        db.execute('INSERT OR REPLACE INTO advanced_dismissed SELECT a.id,b.id,a.heading,b.heading FROM candidates a,candidates b WHERE a.id=? AND b.id=?',(a,b))

def restore_dismissed(db):
    with db:db.execute('DELETE FROM advanced_dismissed')

def safe_merge(db,source,target,note):
    from core import edit
    a=db.execute('SELECT * FROM candidates WHERE id=?',(source,)).fetchone()
    b=db.execute('SELECT * FROM candidates WHERE id=?',(target,)).fetchone()
    if not a or not b or a['target'] is not None or b['target'] is not None or a['status']=='Descartado' or b['status']=='Descartado' or not compare(a,b):raise ValueError('La coincidencia ya no es compatible. Reanalizar.')
    if db.execute('SELECT 1 FROM subject_reviews WHERE person=? OR candidate=?',(source,source)).fetchone():raise ValueError('El origen tiene propuestas vinculadas; revisarlas antes de fusionar.')
    if not note.strip():raise ValueError('Indicar fuente o justificación.')
    edit(db,source,a['heading'],'Fusionado',note,target)
