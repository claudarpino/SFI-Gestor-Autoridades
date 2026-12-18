import csv
import sqlite3
import tempfile
import unittest
from pathlib import Path
from series_import import import_report, extract

XML = '<record xmlns="http://www.loc.gov/MARC21/slim"><datafield tag="260"><subfield code="b">Editorial ficticia</subfield></datafield><datafield tag="490" ind1="0"><subfield code="a">Serie de prueba</subfield><subfield code="v">2</subfield></datafield><datafield tag="830" ind2="0"><subfield code="a">Serie de prueba</subfield><subfield code="p">Subserie</subfield></datafield></record>'
class SeriesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)/'report.csv'
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.execute('CREATE TABLE records(id INTEGER)')
        self.db.execute('INSERT INTO records VALUES(42)')
        self.db.commit()

    def write(self, rows):
        with self.path.open('w', newline='', encoding='utf-8-sig') as f:
            w = csv.writer(f)
            w.writerow(['ID_bibliografico','MARCXML_HEX'])
            w.writerows(rows)

    def test_extract(self):
        publishers, series = extract(XML.encode().hex())
        self.assertEqual(publishers, ['Editorial ficticia'])
        self.assertEqual(series[0]['numbers'], ['2'])
        self.assertEqual(series[1]['parts'], [('p','Subserie')])

    def test_import(self):
        self.write([(1, XML.encode().hex())])
        self.assertEqual(import_report(self.db,self.path)['mentions'],2)
        self.assertEqual(self.db.execute('SELECT id FROM records').fetchone()[0],42)
        with self.assertRaises(ValueError):
            import_report(self.db,self.path)

    def test_rollback(self):
        self.write([(1, XML.encode().hex()),(2,'invalid')])
        with self.assertRaises(ValueError):
            import_report(self.db,self.path)
        self.assertIsNone(self.db.execute("SELECT name FROM sqlite_master WHERE name='series_source'").fetchone())

    def test_duplicate(self):
        self.write([(1, XML.encode().hex()),('01',XML.encode().hex())])
        with self.assertRaises(ValueError):
            import_report(self.db,self.path)

    def test_dtd(self):
        with self.assertRaises(Exception):
            extract(b'<!DOCTYPE record><record/>'.hex())
