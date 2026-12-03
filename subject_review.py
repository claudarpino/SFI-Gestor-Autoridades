"""Revisión conservadora de encabezamientos temáticos legados.
Nunca modifica los registros bibliográficos ni supone equivalencia de identidades.
"""
import re, json, csv, unicodedata
from collections import defaultdict

def _a(heading):
    return next((v for c,v in json.loads(heading) if c=='a'),'')
def _key(s):
    s=''.join(c for c in unicodedata.normalize('NFKD',s.casefold()) if not unicodedata.combining(c))
    return ' '.join(re.findall(r'[^\W_]+',s,re.UNICODE))
def _initials(s):
    if ',' not in s:return ''
    surname,given=s.split(',',1)
    parts=_key(given).split()
    return _key(surname)+'|'+''.join(p[0] for p in parts) if parts else ''
def compound_subject(row):
    return row['kind']=='150' and bool(re.search(r'\S\s*[-–—]+\s*\S',_a(row['original'])))
def subject_decision(db,id):
    return db.execute('SELECT * FROM subject_reviews WHERE candidate=?',(id,)).fetchone()
def subject_suggestions(db,row):
    original=_a(row['original'])
    if not compound_subject(row):return []
    # Try all possible boundaries. Never assume a hyphen is a subdivision.
    splits=[(original[:m.start()].strip(),original[m.end():].strip()) for m in re.finditer(r'[-–—]+',original)]
    exact=defaultdict(list); initials=defaultdict(list)
    for p in db.execute("SELECT id,heading,status FROM candidates WHERE kind='100' AND target IS NULL AND status<>'Descartado'"):
        a=_a(p['heading'])
        exact[_key(a)].append(p)
        if _initials(a):initials[_initials(a)].append(p)
    result=[]
    for prefix,suffix in splits:
        if not prefix or not suffix:continue
        matches=exact.get(_key(prefix),[])
        reason='Nombre coincidente'
        if not matches and _initials(prefix):
            matches=initials.get(_initials(prefix),[])
            reason='Iniciales compatibles: verificar identidad'
        for p in matches:
            if name_match(prefix,_a(p['heading'])):
                result.append((p['id'],p['heading'],suffix,reason))
    return result[:100]
def _save_subject_review(db,id,decision,person=None,subdivisions=None,note='', history=True):
    row=db.execute('SELECT * FROM candidates WHERE id=?',(id,)).fetchone()
    if not row or not compound_subject(row):raise ValueError('No es una materia compuesta de revisión')
    if row['target'] is not None or db.execute('SELECT 1 FROM candidates WHERE target=?',(id,)).fetchone():
        raise ValueError('Deshacer la fusión anterior antes de reclasificar.')
    if decision not in ('tematica','personal'):raise ValueError('Decisión inválida')
    subs=subdivisions or []
    if decision=='personal':
        p=db.execute("SELECT * FROM candidates WHERE id=? AND kind='100' AND target IS NULL AND status<>'Descartado'",(person,)).fetchone()
        if not p:raise ValueError('Seleccionar un candidato personal existente y no descartado.')
        if not subs or any(c not in ('x','v','y','z') or not v.strip() for c,v in subs):
            raise ValueError('Indicar al menos una subdivisión x, v, y o z.')
    else:person=None;subs=[]
    old=subject_decision(db,id)
    if history:
        db.execute('INSERT INTO history(candidate,old) VALUES(?,?)',(id,json.dumps({'id':id,'_subject_review_event':True,'_subject_review':dict(old) if old else None},ensure_ascii=False)))
    db.execute('INSERT OR REPLACE INTO subject_reviews(candidate,decision,person,subdivisions,note) VALUES(?,?,?,?,?)',(id,decision,person,json.dumps(subs,ensure_ascii=False),note))

def save_subject_review(db,id,decision,person=None,subdivisions=None,note=''):
    with db:
        _save_subject_review(db,id,decision,person,subdivisions,note)

def save_subject_batch(db,person,entries):
    """Atomic batch; every item is explicitly confirmed by the cataloger."""
    entries=list(entries)
    if not entries:raise ValueError('No hay materias seleccionadas.')
    ids=[e[0] for e in entries]
    if len(ids)!=len(set(ids)):raise ValueError('Materias repetidas en la operación.')
    with db:
        previous=[]
        for mid,subs,note in entries:
            old=subject_decision(db,mid)
            previous.append({'id':mid,'previous':dict(old) if old else None})
            _save_subject_review(db,mid,'personal',person,subs,note,history=False)
        db.execute('INSERT INTO history(candidate,old) VALUES(?,?)',(ids[0],json.dumps({'_subject_batch_event':True,'entries':previous},ensure_ascii=False)))
    return len(entries)

SUBDIVISION_LABELS={'x':'Temática general','v':'Forma del recurso','y':'Cronológica','z':'Geográfica'}
# Explicit local suggestions, not an authority thesaurus. Unknown terms keep original spelling.
SUGGESTED_TERMS={
    'critica e interpretacion':'Crítica e interpretación',
    'biografias':'Biografías','autobiografia':'Autobiografía',
    'ensayos conferencias etc':'Ensayos, conferencias, etc.',
    'colecciones de escritos':'Colecciones de escritos',
    'genealogia':'Genealogía','poesia':'Poesía','prosa':'Prosa',
    'traduccion':'Traducción','novela policial':'Novela policial',
    'reportajes':'Reportajes','bibliografia':'Bibliografía',
    'historia':'Historia','politica':'Política'
}
def suggested_text(value):
    return SUGGESTED_TERMS.get(_key(value),value.strip())

def preview_subject(db,mid,person,subs):
    p=db.execute("SELECT * FROM candidates WHERE id=? AND kind='100' AND target IS NULL AND status<>'Descartado'",(person,)).fetchone()
    if not p:raise ValueError('Autoridad personal no disponible.')
    result=[]
    for row in db.execute('SELECT DISTINCT field FROM occurrences WHERE candidate=?',(mid,)):
        tag,i1,i2,ss=json.loads(row['field'])
        extra=[[c,v] for c,v in ss if c in ('x','v','y','z','2','3','8')]
        heading = ' '.join(chr(36)+code+' '+value for code,value in json.loads(p['heading'])+subs+extra)
        result.append('600 '+(p['ind'] or ' ').replace(' ','#')+i2.replace(' ','#')+' '+heading)
    return list(dict.fromkeys(result))

def export_subject_proposals(db,path):
    """CSV de trabajo; no es un archivo MARC listo para aplicar a Koha."""
    count=0
    with open(path,'w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f);w.writerow(['Candidato','ID Koha','001','Titulo','Campo original JSON','Propuesta 600 JSON','ID persona','Estado persona','Nota'])
        rows=db.execute("""SELECT sr.*,p.heading,p.ind,p.status,p.target,p.kind,r.bib,r.control,r.title,o.field
          FROM subject_reviews sr JOIN candidates p ON p.id=sr.person
          JOIN occurrences o ON o.candidate=sr.candidate JOIN records r ON r.id=o.record
          WHERE sr.decision='personal' ORDER BY sr.candidate,r.id""")
        for row in rows:
            tag,i1,i2,ss=json.loads(row['field'])
            valid=row['target'] is None and row['kind']=='100' and row['status']!='Descartado'
            # Retain existing subdivisions and source; old control links must be verified.
            extra=[[c,v] for c,v in ss if c in ('x','v','y','z','2','3','8')]
            proposed=json.dumps(['600',row['ind'],i2,json.loads(row['heading'])+json.loads(row['subdivisions'])+extra],ensure_ascii=False) if valid else ''
            w.writerow([row['candidate'],row['bib'],row['control'],row['title'],row['field'],proposed,row['person'],row['status'] if valid else 'REVISAR DESTINO',row['note']]);count+=1
    return count

def name_match(prefix,full):
    if _key(prefix)==_key(full):return 'Nombre coincidente'
    if ',' not in prefix or ',' not in full:return ''
    a,b=prefix.split(',',1); c,d=full.split(',',1)
    if _key(a)!=_key(c):return ''
    left=_key(b).split();right=_key(d).split()
    if not left or len(left)!=len(right):return ''
    if all(x==y or (len(x)==1 and y.startswith(x)) for x,y in zip(left,right)) and any(len(x)==1 for x in left):
        return 'Iniciales compatibles: verificar identidad'
    return ''

def export_subject_proposals(db,path):
    """CSV de trabajo; no es un archivo MARC listo para aplicar a Koha."""
    count=0
    with open(path,'w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f);w.writerow(['Candidato','ID Koha','001','Titulo','Campo original JSON','Propuesta 600 JSON','ID persona','Estado persona','Nota'])
        rows=db.execute("""SELECT sr.*,p.heading,p.ind,p.status,p.target,p.kind,r.bib,r.control,r.title,o.field
          FROM subject_reviews sr JOIN candidates p ON p.id=sr.person
          JOIN occurrences o ON o.candidate=sr.candidate JOIN records r ON r.id=o.record
          WHERE sr.decision='personal' ORDER BY sr.candidate,r.id""")
        for row in rows:
            tag,i1,i2,ss=json.loads(row['field'])
            valid=row['target'] is None and row['kind']=='100' and row['status']!='Descartado'
            # Retain existing subdivisions and source; old control links must be verified.
            extra=[[c,v] for c,v in ss if c in ('x','v','y','z','2','3','8')]
            proposed=json.dumps(['600',row['ind'],i2,json.loads(row['heading'])+json.loads(row['subdivisions'])+extra],ensure_ascii=False) if valid else ''
            w.writerow([row['candidate'],row['bib'],row['control'],row['title'],row['field'],proposed,row['person'],row['status'] if valid else 'REVISAR DESTINO',row['note']]);count+=1
    return count
