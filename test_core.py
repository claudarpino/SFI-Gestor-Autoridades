import tempfile, unittest
from pathlib import Path
from core import *
class CoreTest(unittest.TestCase):
    def test_workflow(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp); db=connect(p/'test.sqlite')
            xml=p/'sample.xml'
            xml.write_text('<collection xmlns="http://www.loc.gov/MARC21/slim"><record><leader>00000nam a2200000 a 4500</leader><controlfield tag="001">1</controlfield><datafield tag="100" ind1="1" ind2=" "><subfield code="a">Apellido, Nombre</subfield></datafield><datafield tag="700" ind1="1" ind2=" "><subfield code="a">Apellido, Nombre</subfield></datafield></record></collection>',encoding='utf-8')
            self.assertEqual(import_catalog(db,xml),1)
            self.assertEqual(db.execute('SELECT count(*) FROM candidates').fetchone()[0],1)
            self.assertEqual(db.execute('SELECT count(*) FROM occurrences').fetchone()[0],2)
            r=db.execute('SELECT * FROM candidates').fetchone()
            edit(db,r['id'],r['heading'],'Aprobado')
            self.assertEqual(export_marc(db,p/'out.xml'),1)
            self.assertEqual(export_marc(db,p/'out.mrc'),1)
            export_csv(db,p/'out.csv')
            self.assertTrue(undo(db))
            self.assertEqual(db.execute('SELECT status FROM candidates').fetchone()[0],'Pendiente')
            db.close()
    def test_batch_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            db=connect(Path(tmp)/'test.sqlite')
            try:
                with db:
                    for kind,heading,ind in [('100',[['a','Borges, Jorge Luis'],['d','1899-1986']],'1'),('150',[['a','BORGES,J.L.-PROSA']],' '),('150',[['a','BORGES,J.L.-POESIA']],' ')]:
                        h=pack(heading)
                        db.execute('INSERT INTO candidates(kind,original,ind,heading) VALUES(?,?,?,?)',(kind,h,ind,h))
                    rid=db.execute("INSERT INTO records(bib,control,title,level,fields) VALUES('1','1','Prueba','m','[]')").lastrowid
                    for mid in (2,3):
                        db.execute('INSERT INTO occurrences VALUES(?,?,?,?)',(mid,rid,'650',pack(['650',' ','4',[['a','Prueba']]])))
                self.assertTrue(name_match('BORGES,J.L.','Borges, Jorge Luis'))
                self.assertFalse(name_match('Borges, José Luis','Borges, Jorge Luis'))
                self.assertEqual(suggested_text('POESIA'),'Poesía')
                save_subject_review(db,2,'personal',1,[['x','Prosa anterior']],'original')
                with self.assertRaises(ValueError):
                    save_subject_batch(db,1,[(2,[['x','Prosa']],'nuevo'),(3,[['a','Poesía']],'')])
                self.assertEqual(unpack(subject_decision(db,2)['subdivisions']),[['x','Prosa anterior']])
                self.assertIsNone(subject_decision(db,3))
                self.assertEqual(save_subject_batch(db,1,[(2,[['x','Prosa']],'nuevo'),(3,[['v','Poesía']],'')]),2)
                self.assertIn('$v Poesía',preview_subject(db,3,1,[['v','Poesía']])[0])
                self.assertTrue(undo(db))
                self.assertIsNone(subject_decision(db,3))
                self.assertEqual(unpack(subject_decision(db,2)['subdivisions']),[['x','Prosa anterior']])
            finally:db.close()
if __name__=='__main__': unittest.main()
