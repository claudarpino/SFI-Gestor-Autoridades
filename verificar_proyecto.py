"""Comprueba compatibilidad sobre una copia temporal. Uso: python verificar_proyecto.py proyecto.sqlite"""
import hashlib
import json
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path
from time import monotonic

from advanced import scan_advanced
from catalog_scan import scan
from core import connect
from diagnostic import diagnostics


def fingerprint(db, table):
    digest = hashlib.sha256()
    count = 0
    for row in db.execute(f'SELECT * FROM {table} ORDER BY rowid'):
        digest.update(json.dumps(tuple(row), ensure_ascii=False).encode())
        digest.update(b'\n')
        count += 1
    return count, digest.digest()


def verify(path):
    tables = ('records', 'candidates', 'occurrences', 'extras', 'history', 'subject_reviews', 'advanced_dismissed')
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / 'copia.sqlite'
        with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as original:
            with closing(sqlite3.connect(copy)) as dest:
                original.backup(dest)
        with closing(sqlite3.connect(copy)) as before:
            existing = {row[0] for row in before.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            snapshots = {table: fingerprint(before, table) for table in tables if table in existing}
        with closing(connect(copy)) as db:
            for analysis in (scan, scan_advanced):
                start = monotonic()
                print(analysis.__name__, analysis(db), round(monotonic() - start, 2), 's', flush=True)
            for table, snapshot in snapshots.items():
                if fingerprint(db, table) != snapshot:
                    raise ValueError('Cambios inesperados en ' + table)
                print(table, snapshot[0], 'filas idénticas')
            for table in ('scan_matches','advanced_pairs','advanced_geo','advanced_publishers'):
                print(table, db.execute(f'SELECT count(*) FROM {table}').fetchone()[0])
        results = diagnostics(copy)
        for title, ok, message in results:
            print('OK' if ok else 'ERROR', title, message)
        if not all(ok for _, ok, _ in results):
            raise ValueError('Falló el diagnóstico')


if __name__ == '__main__':
    verify(Path(sys.argv[1]))
