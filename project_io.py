"""Escritura segura de archivos de entrega."""
from contextlib import contextmanager
import os
from pathlib import Path
from tempfile import NamedTemporaryFile


@contextmanager
def export_file(db, path, mode, **kwargs):
    destination = Path(path).resolve()
    databases = [Path(row[2]).resolve() for row in db.execute('PRAGMA database_list') if row[2]]
    for project in databases:
        if destination in [project, *(Path(str(project) + suffix) for suffix in ('-wal', '-shm', '-journal'))]:
            raise ValueError('Elegir un destino distinto de la base de datos.')
    if destination.is_file():
        with destination.open('rb') as current:
            if current.read(16) == b'SQLite format 3\x00':
                raise ValueError('El destino contiene una base SQLite.')
    temp = NamedTemporaryFile(mode=mode, dir=destination.parent, delete=False, **kwargs)
    try:
        with temp:
            yield temp
        os.replace(temp.name, destination)
    finally:
        Path(temp.name).unlink(missing_ok=True)
