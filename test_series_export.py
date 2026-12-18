import csv
import json
import tempfile
import unittest
import sqlite3
from pathlib import Path
from defusedxml.ElementTree import parse
from series_decisions import inventory,apply
from series_export import export_authorities,export_links

class ExportTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.executescript('CREATE TABLE series_source(bib TEXT,publishers TEXT); CREATE TABLE series_mentions(bib TEXT,ordinal INTEGER,tag TEXT,title TEXT,original TEXT);')
        for bib,title,number in [('1','Coleccion Historia','15'),('2','Col. Historia','27')]:
            raw=dict(tag='490',parts=[],issn=[],numbers=[number],indicators=['0',' '],subfields=[['a',title],['v',number]])
            self.db.execute('INSERT INTO series_source VALUES(?,?)',(bib,json.dumps(['Editorial A'])))
            self.db.execute('INSERT INTO series_mentions VALUES(?,0,?,?,?)',(bib,'490',title,json.dumps(raw)))
        self.db.commit()
        ids={rows[0][0]:gid for gid,(_,rows) in inventory(self.db).items()}
        apply(self.db,[dict(gid=ids['1'],revision=None,status='approved',heading=[['a','Colección Historia']]),dict(gid=ids['2'],revision=None,status='merged',target=ids['1'])])

    def test_authorities_and_links(self):
        with tempfile.TemporaryDirectory() as folder:
            xml=Path(folder)/'authorities.xml'
            links=Path(folder)/'links.csv'
            self.assertEqual(export_authorities(self.db,xml),1)
            self.assertEqual(export_links(self.db,links),2)
            root=parse(xml).getroot()
            ns={'m':'http://www.loc.gov/MARC21/slim'}
            self.assertEqual(len(root.findall('.//m:datafield[@tag="130"]',ns)),1)
            self.assertEqual(len(root.findall('.//m:datafield[@tag="430"]',ns)),1)
            with links.open(encoding='utf-8-sig',newline='') as f:
                rows=list(csv.DictReader(f))
            self.assertEqual(len({r['authority_local_001'] for r in rows}),1)
            self.assertEqual({json.loads(r['proposed_830_json'])[3][-1][1] for r in rows},{'15','27'})
