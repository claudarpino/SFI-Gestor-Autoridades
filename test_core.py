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
if __name__=='__main__': unittest.main()
