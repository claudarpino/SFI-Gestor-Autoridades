"""Índice de candidatos; nunca modifica autoridades ni registros originales."""
import json,re
from collections import defaultdict
from subject_review import _a,_key,_initials,name_match,compound_subject

def scan(db,progress=lambda n:None):
    people=defaultdict(list); initials=defaultdict(list); groups=defaultdict(list)
    rows=db.execute("SELECT * FROM candidates WHERE target IS NULL AND status<>'Descartado'").fetchall()
    for r in rows:
        if compound_subject(r):continue
        ss=json.loads(r['heading'])
        # Preserve dates and subdivisions: same normalized heading is a suggestion, not an identity.
        key=(r['kind'],r['ind'],tuple((c,_key(v)) for c,v in ss))
        groups[key].append(r['id'])
        if r['kind']=='100':
            name=_a(r['heading']);people[_key(name)].append((r['id'],name))
            if _initials(name):initials[_initials(name)].append((r['id'],name))
    db.executescript("""
    CREATE TABLE IF NOT EXISTS scan_matches(matter INTEGER,person INTEGER,suffix TEXT,reason TEXT,score INTEGER,uses INTEGER,PRIMARY KEY(matter,person,suffix));
    CREATE TABLE IF NOT EXISTS scan_duplicates(candidate INTEGER PRIMARY KEY,group_id INTEGER,reason TEXT);
    """)
    with db:
        db.execute('DELETE FROM scan_matches');db.execute('DELETE FROM scan_duplicates')
        for ids in groups.values():
            if len(ids)>1:
                db.executemany('INSERT INTO scan_duplicates VALUES(?,?,?)',[(i,ids[0],'Encabezamiento normalizado coincidente') for i in ids])
        for n,r in enumerate(rows,1):
            if compound_subject(r):
                original=_a(r['original']);hits={}
                for m in re.finditer(r'[-–—]+',original):
                    prefix=original[:m.start()].strip();suffix=original[m.end():].strip()
                    if not suffix:continue
                    for pid,name in people.get(_key(prefix),[])+initials.get(_initials(prefix),[]):
                        reason=name_match(prefix,name)
                        if reason:hits[(pid,suffix)]=(reason,2 if _key(prefix)==_key(name) else 1)
                if hits:
                    uses=db.execute('SELECT count(*) FROM occurrences WHERE candidate=?',(r['id'],)).fetchone()[0]
                    db.executemany('INSERT INTO scan_matches VALUES(?,?,?,?,?,?)',[(r['id'],pid,suffix,reason,score,uses) for (pid,suffix),(reason,score) in hits.items()])
            if n%1000==0:progress(n)
    return len(rows)

def queue(db):
    return db.execute("""SELECT m.*,a.heading AS matter_heading,p.heading AS person_heading,
    (SELECT count(DISTINCT person) FROM scan_matches z WHERE z.matter=m.matter) AS alternatives
    FROM scan_matches m JOIN candidates a ON a.id=m.matter JOIN candidates p ON p.id=m.person
    LEFT JOIN subject_reviews sr ON sr.candidate=m.matter
    WHERE sr.candidate IS NULL AND a.target IS NULL AND p.target IS NULL AND a.status<>'Descartado' AND p.status<>'Descartado'
    ORDER BY m.uses DESC,m.score DESC,m.matter,m.person""")
