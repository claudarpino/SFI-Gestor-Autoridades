"""Exportaciones locales de revisión. Los identificadores SFI no son authid de Koha."""
import csv
import json
from datetime import date
from pymarc import Record, Field, Subfield, XMLWriter
from project_io import export_file
from series_decisions import inventory, validate_heading, pack
from series_import import key

def fixed():
    # Unknown values deliberately coded as fill; local cataloguing draft.
    data = list('|' * 40)
    data[:6] = date.today().strftime('%y%m%d')
    for pos, value in {9:'a',12:'a',13:'|',14:'b',15:'b',16:'a',17:'n',28:' ',29:' ',31:'a',32:'a',33:'c',38:' ',39:'d'}.items():
        data[pos]=value
    return ''.join(data)

def prepare(db):
    known=inventory(db)
    rows=list(db.execute("SELECT gid,status,heading,target FROM series_decisions WHERE status IN ('approved','merged') ORDER BY gid"))
    approved={}
    seen=set()
    for gid,status,raw,target in rows:
        if gid not in known:
            raise ValueError('Decisión sin grupo original')
        if status!='approved':
            continue
        heading=json.loads(raw)
        validate_heading(heading)
        group, occurrences=known[gid]
        if group[1] not in ('490','440','830'):
            raise ValueError('Encabezamiento nombre-título no admitido')
        fingerprint=tuple((c,key(v)) for c,v in heading)
        if fingerprint in seen:
            raise ValueError('Encabezamientos duplicados: revisar calificadores')
        seen.add(fingerprint)
        approved[gid]=dict(heading=heading, members=[gid])
    for gid,status,raw,target in rows:
        if status=='merged':
            if target not in approved:
                raise ValueError('Fusión sin destino aprobado')
            approved[target]['members'].append(gid)
    if not approved:
        raise ValueError('No hay series aprobadas')
    return known,approved

def export_authorities(db,path):
    known,approved=prepare(db)
    with export_file(db,path,'wb') as f:
        writer=XMLWriter(f)
        for gid,item in approved.items():
            record=Record(leader='00000nz  a2200000n  4500',force_utf8=True)
            record.add_field(Field(tag='001',data='SFI-S-'+gid))
            record.add_field(Field(tag='003',data='SFI'))
            record.add_field(Field(tag='008',data=fixed()))
            record.add_field(Field(tag='040',indicators=[' ',' '],subfields=[Subfield('a','SFI'),Subfield('b','spa'),Subfield('c','SFI')]))
            record.add_field(Field(tag='130',indicators=[' ','0'],subfields=[Subfield(c,v) for c,v in item['heading']]))
            # Only explicitly merged simple statements become variant candidates.
            variants=set()
            for member in item['members']:
                group,occurrences=known[member]
                if member==gid or group[1]!='490' or group[4]:
                    continue
                for bib,ordinal,title in occurrences:
                    if key(title)==key(item['heading'][0][1]) or title in variants:
                        continue
                    variants.add(title)
                    record.add_field(Field(tag='430',indicators=[' ','0'],subfields=[Subfield('a',title)]))
            record.add_field(Field(tag='670',indicators=[' ',' '],subfields=[Subfield('a','Catálogo Biblioteca Emilio Carilla, UNT; revisión local')]))
            writer.write(record)
        writer.close(close_fh=False)
    return len(approved)

def export_links(db,path):
    known,approved=prepare(db)
    count=0
    with export_file(db,path,'w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f)
        w.writerow(['bib','ordinal','source_tag','authority_local_001','proposed_830_json','original_json','review'])
        for gid,item in approved.items():
            for member in item['members']:
                for bib,ordinal,title in known[member][1]:
                    raw,=db.execute('SELECT original FROM series_mentions WHERE bib=? AND ordinal=?',(bib,ordinal)).fetchone()
                    original=json.loads(raw)
                    numbers=[v for v in original['numbers'] if v.strip()]
                    issn=[v for v in original['issn'] if v.strip()]
                    reasons=['Verificar indicadores y correspondencia de autoridad Koha']
                    if len(numbers)>1 or len(issn)>1:
                        reasons.append('Múltiples valores: revisión manual')
                    if original['tag']=='830':
                        reasons.append('830 existente: evitar duplicación')
                    if original['tag']=='490':
                        reasons.append('Revisar indicador 490 y posibles 830 existentes')
                    proposed=['830',' ','0',item['heading']+[['v',v] for v in numbers]+[['x',v] for v in issn]]
                    w.writerow([bib,ordinal,original['tag'],'SFI-S-'+gid,pack(proposed),raw,'; '.join(reasons)])
                    count+=1
    return count
