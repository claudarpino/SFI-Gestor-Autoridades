"""Importación de series desde informe 58. No modifica Koha ni tablas existentes."""
import csv
import json
import re
import unicodedata
from collections import Counter
from defusedxml.ElementTree import fromstring

TAGS = {'440', '490', '800', '810', '811', '830'}

def key(value):
    return ' '.join(''.join(c for c in unicodedata.normalize('NFKD', value.casefold())
                           if not unicodedata.combining(c)).split())

def local(element):
    return element.tag.rsplit('}', 1)[-1]

def extract(payload):
    raw = bytes.fromhex(payload)
    root = fromstring(raw, forbid_dtd=True)
    if local(root) != 'record':
        raise ValueError('Se esperaba un registro MARCXML')
    fields = [(f.get('tag'), f.get('ind1', ' '), f.get('ind2', ' '),
               [(s.get('code'), s.text or '') for s in f if local(s) == 'subfield'])
              for f in root if local(f) == 'datafield']
    publishers = [v for t, _, i2, ss in fields
                  if t == '260' or (t == '264' and i2 == '1')
                  for c, v in ss if c == 'b' and v.strip()]
    series = []
    for ordinal, (tag, i1, i2, ss) in enumerate(fields):
        if tag not in TAGS:
            continue
        title_code = 't' if tag in {'800','810','811'} else 'a'
        title = ' '.join(v for c, v in ss if c == title_code and v.strip())
        series.append(dict(ordinal=ordinal, tag=tag, indicators=[i1,i2],
                           title=title, parts=[(c,v) for c,v in ss if c in ('n','p')],
                           numbers=[v for c,v in ss if c == 'v'],
                           issn=[v for c,v in ss if c == 'x'],
                           subfields=ss))
    return publishers, series

def read_report(path):
    # csv has a process-wide limit; restore it even on parsing failure.
    old = csv.field_size_limit()
    try:
        csv.field_size_limit(64 * 1024 * 1024)
        with open(path, encoding='utf-8-sig', newline='') as stream:
            rows = csv.DictReader(stream)
            if rows.fieldnames != ['ID_bibliografico','MARCXML_HEX']:
                raise ValueError('Cabecera incompatible con informe 58')
            seen = set()
            for line, row in enumerate(rows, 2):
                bib = row.get('ID_bibliografico') or ''
                if None in row or not re.fullmatch(r'[0-9]+', bib) or not row.get('MARCXML_HEX'):
                    raise ValueError(f'Fila {line}: datos incompletos')
                bib = str(int(bib))
                if bib in seen:
                    raise ValueError(f'Fila {line}: ID duplicado')
                seen.add(bib)
                try:
                    publishers, series = extract(row['MARCXML_HEX'])
                except Exception as exc:
                    raise ValueError(f'Fila {line}: MARCXML inválido ({type(exc).__name__})') from None
                yield bib, publishers, series
    finally:
        csv.field_size_limit(old)

def import_report(db, path, progress=lambda n: None):
    """Importación atómica y separada; no sobrescribe una importación anterior."""
    if db.in_transaction:
        raise ValueError('Finalizar la transacción anterior')
    counts = Counter()
    with db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('CREATE TABLE IF NOT EXISTS series_source (bib TEXT PRIMARY KEY, publishers TEXT NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS series_mentions (bib TEXT NOT NULL REFERENCES series_source(bib), ordinal INTEGER NOT NULL, tag TEXT NOT NULL, title TEXT NOT NULL, title_key TEXT NOT NULL, original TEXT NOT NULL, PRIMARY KEY(bib, ordinal))')
        db.execute('CREATE INDEX IF NOT EXISTS series_title_key ON series_mentions(title_key)')
        if db.execute('SELECT 1 FROM series_source LIMIT 1').fetchone():
            raise ValueError('Ya existe una importación de series')
        for bib, publishers, series in read_report(path):
            db.execute('INSERT INTO series_source VALUES (?,?)', (bib,json.dumps(publishers,ensure_ascii=False)))
            counts['records'] += 1
            counts['numbered_records'] += any(any(v.strip() for v in s['numbers']) for s in series)
            for s in series:
                db.execute('INSERT INTO series_mentions VALUES (?,?,?,?,?,?)',
                           (bib,s['ordinal'],s['tag'],s['title'],key(s['title']),json.dumps(s,ensure_ascii=False)))
                counts['mentions'] += 1
                counts['missing_title'] += not bool(s['title'].strip())
            if counts['records'] % 1000 == 0:
                progress(counts['records'])
        if not counts['records']:
            raise ValueError('Informe vacío')
        progress(counts['records'])
    return dict(counts)
