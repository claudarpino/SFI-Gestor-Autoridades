"""Presentation helpers. Original data and group identifiers are immutable."""
import json
import re
from collections import Counter
from series_import import key

def clean_title(title):
    return title.strip().rstrip(';').rstrip()

def suspicious(title):
    return bool(re.fullmatch(r'\d{12,}(?:\.0+)?', clean_title(title)))

def publishers_for(rows, publishers):
    return ' / '.join(dict.fromkeys(v.strip() for bib, _, _ in rows
                                    for v in publishers.get(bib, []) if v.strip()))

def catalog_titles(db):
    """Use the existing local catalog, without guessing from ambiguous IDs."""
    result = {}
    conflicts = set()
    for bib, title in db.execute("SELECT bib,title FROM records WHERE bib IS NOT NULL AND bib<>''"):
        if not title or not title.strip():
            continue
        if bib in result and result[bib] != title:
            conflicts.add(bib)
        result[bib] = title
    for bib in conflicts:
        result.pop(bib,None)
    return result

def describe(db, rows, decision, publisher):
    numbers, issn, parts, fields = set(),set(),set(),[]
    for bib, ordinal, _ in rows:
        raw=json.loads(db.execute('SELECT original FROM series_mentions WHERE bib=? AND ordinal=?',(bib,ordinal)).fetchone()[0])
        numbers.update(v for v in raw['numbers'] if v.strip())
        issn.update(v for v in raw['issn'] if v.strip())
        parts.update(c+' '+v for c,v in raw['parts'])
        if not fields:
            fields.append(raw['tag']+' '+''.join(raw['indicators']).replace(' ','#')+' '+ ' '.join(chr(36)+c+' '+v for c,v in raw['subfields']))
    title=rows[0][2]
    labels={'pending':'Pendiente','approved':'Aprobada','merged':'Fusionada','rejected':'Rechazada'}
    status=labels[decision[2]] if decision else 'Pendiente'
    lines=[title.strip(),'Estado: '+status,'Editorial: '+(publisher or 'Sin información'),
           f'Apariciones: {len(rows)} | Registros distintos: {len({r[0] for r in rows})}',
           'Numeraciones: '+(' / '.join(sorted(numbers)) or 'Sin información'),
           'ISSN: '+(' / '.join(sorted(issn)) or 'Sin información'),
           'Partes / subseries explícitas: '+(' / '.join(sorted(parts)) or 'Sin identificar'),
           '', 'MARC original (primera aparición):',*fields]
    if suspicious(title):
        lines+=['','ALERTA: posible marca temporal de migración. Revisar antes de aprobar.']
    elif clean_title(title)!=title.strip():
        lines+=['','Propuesta de limpieza (no aplicada): '+clean_title(title)]
    if decision and decision[2]=='approved':
        lines+=['','Encabezamiento aprobado: '+' '.join(chr(36)+c+' '+v for c,v in json.loads(decision[3]))]
    return '\n'.join(lines)
