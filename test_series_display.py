import json
import sqlite3
import unittest
from series_display import clean_title, suspicious, publishers_for, catalog_titles, describe

class DisplayTests(unittest.TestCase):
    def test_title_alert(self):
        self.assertEqual(clean_title('Antología hispánica ; '),'Antología hispánica')
        self.assertTrue(suspicious('20110826014122.0 ; '))
        self.assertFalse(suspicious('1627-1927 ;'))
        self.assertFalse(suspicious('21 ;'))
    def test_original_publishers(self):
        self.assertEqual(publishers_for([('1',0,'Serie'),('2',0,'Serie')],{'1':['Gredos,'],'2':['Gredos,']}),'Gredos,')
    def test_catalog_lookup(self):
        with sqlite3.connect(':memory:') as db:
            db.execute('CREATE TABLE records(bib TEXT,title TEXT)')
            db.executemany('INSERT INTO records VALUES(?,?)',[('1','Libro A'),('2','Libro B'),('2','Libro C')])
            self.assertEqual(catalog_titles(db),{'1':'Libro A'})
    def test_detail(self):
        with sqlite3.connect(':memory:') as db:
            db.execute('CREATE TABLE series_mentions(bib TEXT, ordinal INTEGER, original TEXT)')
            for bib,number in [('1','3'),('2','12')]:
                raw=dict(tag='490',indicators=['0',' '],numbers=[number],issn=[],parts=[],subfields=[['a','Antología ;'],['v',number]])
                db.execute('INSERT INTO series_mentions VALUES(?,?,?)',(bib,0,json.dumps(raw)))
            result=describe(db,[('1',0,'Antología ;'),('2',0,'Antología ;')],None,'Gredos,')
            self.assertIn('Apariciones: 2',result)
            self.assertIn('12 / 3',result)
            self.assertIn('Propuesta de limpieza',result)
            self.assertIn('490 0#',result)
            self.assertEqual(db.execute('SELECT count(*) FROM series_mentions').fetchone()[0],2)
