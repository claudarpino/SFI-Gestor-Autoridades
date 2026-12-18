import json
import sqlite3
import unittest
from series_decisions import inventory, apply, undo, current

class DecisionTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.executescript('CREATE TABLE series_source(bib TEXT,publishers TEXT); CREATE TABLE series_mentions(bib TEXT,ordinal INTEGER,tag TEXT,title TEXT,original TEXT);')
        for bib,title,pub in [('1','Col. Historia','A'),('2','Coleccion Historia','A'),('3','Coleccion Historia','B')]:
            raw=dict(parts=[],issn=[],indicators=['0',' '],subfields=[['a',title]])
            self.db.execute('INSERT INTO series_source VALUES(?,?)',(bib,json.dumps([pub])))
            self.db.execute('INSERT INTO series_mentions VALUES(?,0,?,?,?)',(bib,'490',title,json.dumps(raw)))
        self.db.commit()
        self.ids={rows[0][0]:gid for gid,(_,rows) in inventory(self.db).items()}

    def decision(self,bib,status='approved',**kwargs):
        return dict(gid=self.ids[bib],revision=None,status=status,heading=[['a','Colección Historia']],**kwargs)

    def test_batch_and_undo(self):
        self.assertEqual(apply(self.db,[self.decision('1','merged',target=self.ids['2']),self.decision('2')]),2)
        self.assertEqual(current(self.db,self.ids['1'])[2],'merged')
        self.assertTrue(undo(self.db))
        self.assertIsNone(current(self.db,self.ids['1']))
        self.assertIsNone(current(self.db,self.ids['2']))
        self.assertFalse(undo(self.db))

    def test_rollback(self):
        apply(self.db,[self.decision('2')])
        with self.assertRaises(ValueError):
            apply(self.db,[self.decision('1'),self.decision('3','merged',target=self.ids['2'])])
        self.assertIsNone(current(self.db,self.ids['1']))

    def test_stale(self):
        apply(self.db,[self.decision('2')])
        with self.assertRaises(ValueError):
            apply(self.db,[self.decision('2','rejected')])

    def test_dangling(self):
        apply(self.db,[self.decision('1','merged',target=self.ids['2']),self.decision('2')])
        change=self.decision('2','rejected')
        change['revision']=current(self.db,self.ids['2'])[6]
        with self.assertRaises(ValueError):
            apply(self.db,[change])
        self.assertEqual(current(self.db,self.ids['2'])[2],'approved')
