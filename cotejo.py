"""Informes de cotejo local para Catalogación."""
import csv
from collections import defaultdict
from pathlib import Path

from core import TYPES, authority_indicators, display, norm, records, unpack
from project_io import export_file


def heading_key(kind, indicator, fields):
    return kind, indicator, tuple((code, norm(value)) for code, value in fields)


def compare_authorities(db, source, destination):
    if Path(source).resolve() == Path(destination).resolve():
        raise ValueError('El archivo de referencia y el informe deben ser distintos.')
    external = defaultdict(list)
    for number, (leader, fields) in enumerate(records(source), 1):
        if leader[6:7] != 'z':
            raise ValueError(f'El registro {number} no es una autoridad MARC.')
        control = next((ss[0][1] for tag, _, _, ss in fields if tag == '001' and ss), '')
        for tag, ind, second, ss in fields:
            if tag in TYPES:
                data = [(c, v) for c, v in ss if c not in ('0', '1', '6', '8')]
                external[heading_key(tag, (ind,second), data)].append((number, control))
    if not external:
        raise ValueError('El archivo no contiene encabezamientos de autoridad compatibles.')
    count = 0
    with export_file(db, destination, 'w', encoding='utf-8-sig', newline='') as output:
        writer = csv.writer(output)
        writer.writerow(['ID candidato', 'Tipo', 'Encabezamiento', 'Estado local', 'Cotejo textual',
                         'Registro externo', '001 externo'])
        for candidate in db.execute("SELECT * FROM candidates WHERE target IS NULL AND status <> 'Descartado' ORDER BY id"):
            try:
                indicators = tuple(authority_indicators(db, candidate))
                key = heading_key(candidate['kind'], indicators, unpack(candidate['heading']))
                hits = external.get(key, [])
                result = 'Coincidencia única' if len(hits) == 1 else 'Ambigua' if hits else 'Sin coincidencia'
            except ValueError:
                hits, result = [], 'Revisar indicadores originales'
            for position, control in hits or [('', '')]:
                writer.writerow([candidate['id'], candidate['kind'], display(candidate['heading']),
                                 candidate['status'], result, position, control])
            count += 1
    return count


def compare_titles(db, kind, destination):
    if kind not in ('Series', 'Analiticas'):
        raise ValueError('Seleccionar Series o Analíticas.')
    lookup = defaultdict(list)
    if kind == 'Series':
        for row in db.execute("SELECT id,heading FROM candidates WHERE kind='130' AND target IS NULL AND status<>'Descartado'"):
            parts = unpack(row['heading'])
            if len(parts) == 1 and parts[0][0] == 'a':
                lookup[norm(parts[0][1])].append(row['id'])
    else:
        for row in db.execute("SELECT id,title FROM records WHERE title<>''"):
            lookup[norm(row['title'])].append(row['id'])
    count = 0
    with export_file(db, destination, 'w', encoding='utf-8-sig', newline='') as output:
        writer = csv.writer(output)
        writer.writerow(['ID registro local', 'ID Koha', '001', 'Título', 'Mención original',
                         'Coincidencias', 'IDs candidatos 130' if kind == 'Series' else 'IDs registros anfitriones locales'])
        for row in db.execute("""SELECT r.id,r.bib,r.control,r.title,e.value FROM extras e
                                 JOIN records r ON r.id=e.record WHERE e.kind=? ORDER BY r.id,e.rowid""", (kind,)):
            ids = lookup.get(norm(row['value']), ())
            if kind == 'Analiticas':
                ids = [target for target in ids if target != row['id']]
            writer.writerow([*row, len(ids), ' / '.join(map(str, ids))])
            count += 1
    return count
