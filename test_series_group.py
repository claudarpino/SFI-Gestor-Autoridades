import json
import sqlite3
import unittest
from series_group import proposals

class GroupTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.executescript('CREATE TABLE series_source(bib TEXT,publishers TEXT); CREATE TABLE series_mentions(bib TEXT,ordinal INTEGER,tag TEXT,title TEXT,original TEXT);')
    def add(self,bib,title,pubs,parts=(),issn=(),tag='490',number='1'):
        raw=dict(parts=parts,issn=issn,indicators=['0',' '],subfields=[['a',title],['v',number]])
        self.db.execute('INSERT INTO series_source VALUES(?,?)',(bib,json.dumps(pubs)))
        self.db.execute('INSERT INTO series_mentions VALUES(?,0,?,?,?)',(bib,tag,title,json.dumps(raw)))
    def test_variants(self):
        self.add('1','Clásica',['Editorial A'])
        self.add('2','CLASICA',['editorial a'],number='2')
        self.add('3','Clásica',['Editorial B'])
        g,i,v,p=proposals(self.db)
        self.assertEqual((len(g),len(v)),(2,1))
    def test_parent(self):
        self.add('1','Colección',['A'])
        self.add('2','Colección. Historia',['A'])
        self.add('3','Colección. Filosofía',['B'])
        self.assertEqual(len(proposals(self.db)[3]),1)
    def test_unresolved(self):
        self.add('1','Serie',[])
        self.add('2','Serie',[])
        self.add('3','Serie',['A','B'])
        self.add('4','',['A'])
        g,i,v,p=proposals(self.db)
        self.assertEqual(len(g),3)
        self.assertEqual(dict(i),dict(missing_publisher=2,multiple_publishers=1,missing_title=1))
        self.assertFalse(v)
    def test_structured(self):
        self.add('1','Serie',['A'])
        self.add('2','Serie',['A'],parts=[['p','Historia']])
        self.add('3','Serie',['A'],issn=['1234-5678'])
        self.add('4','Serie',['A'],tag='830')
        self.assertEqual(len(proposals(self.db)[0]),4)
