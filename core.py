import sqlite3, json, unicodedata, re, csv
from collections import Counter
from pathlib import Path
from defusedxml.ElementTree import iterparse
from pymarc import MARCReader, Record, Field, Subfield, XMLWriter
from rapidfuzz import fuzz

TYPES = {'100':'Personas','110':'Entidades','111':'Congresos','130':'Titulos uniformes','148':'Cronologicos','150':'Materias','151':'Geograficos','155':'Genero y forma'}
MAP = {str(t):str(a) for a,ts in [(100,[100,600,700,800]),(110,[110,610,710,810]),(111,[111,611,711,811]),(130,[130,630,730,830,240]),(148,[648]),(150,[650]),(151,[651]),(155,[655])] for t in ts}
CODES = {'100':'abcdq','110':'abcdn','111':'acdenq','130':'adfghklmnoprs','148':'a','150':'ab','151':'a','155':'ab'}
def norm(s):
    return ' '.join(''.join(c for c in unicodedata.normalize('NFKD',s.casefold()) if not unicodedata.combining(c)).split())
def connect(path):
    db=sqlite3.connect(path)
    db.row_factory=sqlite3.Row
    db.executescript("""
    PRAGMA foreign_keys=ON;
    CREATE TABLE IF NOT EXISTS records(id INTEGER PRIMARY KEY, bib TEXT, control TEXT, title TEXT, level TEXT, fields TEXT);
    CREATE TABLE IF NOT EXISTS candidates(id INTEGER PRIMARY KEY, kind TEXT, original TEXT, ind TEXT, heading TEXT, status TEXT DEFAULT 'Pendiente', target INTEGER, note TEXT DEFAULT '', UNIQUE(kind,original,ind));
    CREATE TABLE IF NOT EXISTS occurrences(candidate INTEGER REFERENCES candidates(id), record INTEGER REFERENCES records(id), tag TEXT, field TEXT);
    CREATE INDEX IF NOT EXISTS occ_candidate ON occurrences(candidate);
    CREATE INDEX IF NOT EXISTS cand_kind ON candidates(kind,status);
    CREATE TABLE IF NOT EXISTS extras(kind TEXT, value TEXT, record INTEGER);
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
                    head=pack(sub); ind=i2 if tag=='240' else i1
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
    row=db.execute('SELECT * FROM candidates WHERE id=?',(id,)).fetchone()
    sub=unpack(heading)
    if not isinstance(sub,list) or any(not isinstance(x,list) or len(x)!=2 or x[0] not in CODES[row['kind']] or not isinstance(x[1],str) or not x[1].strip() for x in sub) or not any(c=='a' for c,v in sub): raise ValueError('Subcampos invalidos')
    if target is not None:
        other=db.execute('SELECT * FROM candidates WHERE id=?',(target,)).fetchone()
        if not other or target==id or other['kind']!=row['kind'] or other['target'] is not None or db.execute('SELECT 1 FROM candidates WHERE target=?',(id,)).fetchone(): raise ValueError('Fusion invalida')
    with db:
        db.execute('INSERT INTO history(candidate,old) VALUES(?,?)',(id,pack(dict(row))))
        db.execute('UPDATE candidates SET heading=?,status=?,note=?,target=? WHERE id=?',(heading,status,note,target,id))
def undo(db):
    row=db.execute('SELECT * FROM history ORDER BY id DESC LIMIT 1').fetchone()
    if not row:return False
    old=unpack(row['old'])
    with db:
        db.execute('UPDATE candidates SET heading=?,status=?,note=?,target=? WHERE id=?',(old['heading'],old['status'],old['note'],old['target'],old['id']))
        db.execute('DELETE FROM history WHERE id=?',(row['id'],))
    return True
def export_csv(db,path):
    with open(path,'w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f); w.writerow(['ID','Tipo','Original','Propuesto','Estado','Destino','Nota','Apariciones'])
        for r in db.execute('SELECT c.*, (SELECT count(*) FROM occurrences o WHERE o.candidate=c.id) n FROM candidates c'):
            w.writerow([r['id'],r['kind'],display(r['original']),display(r['heading']),r['status'],r['target'],r['note'],r['n']])
def export_marc(db,path):
    from datetime import date
    approved=list(db.execute("SELECT * FROM candidates WHERE status='Aprobado' AND target IS NULL"))
    if not approved: raise ValueError('No hay autoridades aprobadas')
    seen=set()
    for r in approved:
        k=(r['kind'],r['ind'],r['heading'])
        if k in seen: raise ValueError('Encabezamientos aprobados duplicados; revisar antes de exportar')
        seen.add(k)
    xml=Path(path).suffix.lower()=='.xml'
    with open(path,'wb') as f:
        writer=XMLWriter(f) if xml else None
        for r in approved:
            rec=Record(leader='00000nz  a2200000n  4500',force_utf8=True)
            rec.add_field(Field(tag='003',data='SFI'))
            rec.add_field(Field(tag='008',data=date.today().strftime('%y%m%d')+'n'+' '*5+'z'+' '*27+'d'))
            rec.add_field(Field(tag=r['kind'],indicators=[r['ind'] or ' ',' '],subfields=[Subfield(c,v) for c,v in unpack(r['heading'])]))
            variants=set()
            for v in db.execute('SELECT original,ind FROM candidates WHERE target=?',(r['id'],)):
                if v['original']==r['heading'] or v['original'] in variants:continue
                variants.add(v['original'])
                rec.add_field(Field(tag=str(int(r['kind'])+300),indicators=[v['ind'] or ' ',' '],subfields=[Subfield(c,t) for c,t in unpack(v['original'])]))
            rec.add_field(Field(tag='670',indicators=[' ',' '],subfields=[Subfield('a','Catalogo Biblioteca Emilio Carilla, UNT; revision local')]))
            if writer:writer.write(rec)
            else:f.write(rec.as_marc())
        if writer:writer.close(close_fh=False)
    return len(approved)
