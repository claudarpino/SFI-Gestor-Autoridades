import sqlite3
from test_series_group import GroupTests
from series_normalize import suggest, signature, number_proposal

class NormalizationTests(GroupTests):
    def test_abbreviation(self):
        self.add('1','Col. Historia',['A'])
        self.add('2','Colección Historia',['A'])
        self.add('3','Colección Historia',['B'])
        matches = [x for x in suggest(self.db) if x['kind']=='variant']
        self.assertEqual(len(matches),1)
        self.assertEqual(matches[0]['score'],1.0)

    def test_numbers(self):
        self.assertEqual(number_proposal('Colección, n.º 15'),('coleccion','15'))
        self.assertIsNone(number_proposal('Siglo 21'))

    def test_conflicts(self):
        self.add('1','Colección Historia 1',['A'])
        self.add('2','Colección Historia 2',['A'])
        self.add('3','Colección Historia 1',['A'],issn=['1234-5678'])
        self.add('4','Colección Historia 1',['A'],parts=[['p','Arte']])
        self.assertEqual(suggest(self.db),[])
