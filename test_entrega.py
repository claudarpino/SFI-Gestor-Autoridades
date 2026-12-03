import csv
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QSettings, QTimer
from PySide6.QtWidgets import QApplication
from pymarc import parse_xml_to_array

from app import Window
from advanced import compare
from core import approve_selected, connect, edit, export_csv, export_marc, import_catalog, pack, save_subject_review, undo
from cotejo import compare_authorities, compare_titles
from diagnostic import diagnostics


class EntregaTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.path = self.folder / 'proyecto.sqlite'
        self.db = connect(self.path)
        self.addCleanup(self.db.close)
        self.heading = pack([['a', 'Ejemplo']])
        with self.db:
            for kind, text in [('100', 'Ejemplo'), ('100', 'Ejemplos'), ('150', 'Ejemplo-Prosa')]:
                heading = pack([['a', text]])
                self.db.execute('INSERT INTO candidates(kind,original,heading,ind) VALUES(?,?,?,?)',
                                (kind, heading, heading, '1' if kind == '100' else ' '))

    def test_diagnostico_completo(self):
        results = diagnostics(self.path)
        self.assertEqual(len(results), 12)
        self.assertEqual([title for title, ok, _ in results if not ok], [])

    def test_proteger_archivos(self):
        with self.assertRaises(ValueError):
            export_csv(self.db, self.path)
        dest = self.folder / 'previo.csv'
        dest.write_bytes(b'previo')
        with patch('project_io.os.replace', side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                export_csv(self.db, dest)
        self.assertEqual(dest.read_bytes(), b'previo')
        self.assertEqual(set(self.folder.iterdir()), {dest, self.path})

    def test_base_ajena(self):
        path = self.folder / 'otra.db'
        db = sqlite3.connect(path)
        db.execute('CREATE TABLE externa(id INTEGER)')
        db.close()
        with self.assertRaises(ValueError):
            connect(path)
        db = sqlite3.connect(path)
        try:
            self.assertEqual(db.execute('SELECT name FROM sqlite_master').fetchall(), [('externa',)])
        finally:
            db.close()

    def test_proteger_revisiones(self):
        save_subject_review(self.db, 3, 'personal', 1, [['x', 'Prosa']])
        for status, target in [('Fusionado', 2), ('Descartado', None), ('Aprobado', 2)]:
            with self.assertRaises(ValueError):
                edit(self.db, 1, self.heading, status, target=target)
        self.assertEqual(self.db.execute('SELECT count(*) FROM history').fetchone()[0], 1)

    def test_cotejo_y_marc(self):
        edit(self.db, 1, self.heading, 'Aprobado')
        report = self.folder / 'cotejo.csv'
        for suffix in ('xml', 'mrc'):
            ref = self.folder / ('ref.' + suffix)
            export_marc(self.db, ref)
            self.assertEqual(compare_authorities(self.db, ref, report), 3)
            with report.open(encoding='utf-8-sig', newline='') as file:
                rows = list(csv.reader(file))
                self.assertEqual([r[4] for r in rows[1:]], ['Coincidencia única', 'Sin coincidencia', 'Sin coincidencia'])
        record = parse_xml_to_array(str(self.folder / 'ref.xml'))[0]
        self.assertEqual(len(record['008'].data), 40)
        long_heading = pack([['a', 'A' * 10000]])
        edit(self.db, 1, long_heading, 'Aprobado')
        old = ref.read_bytes()
        with self.assertRaises(ValueError):
            export_marc(self.db, ref)
        self.assertEqual(ref.read_bytes(), old)

    def test_fechas_parciales(self):
        def person(date):
            heading = pack([['a','Ejemplo'],['d',date]])
            return dict(kind='100', ind='1', heading=heading, original=heading)
        self.assertIsNone(compare(person('1900-'), person('-1900')))
        self.assertIsNotNone(compare(person('1900–'), person('1900-')))

    def test_titulo_uniforme_heredado(self):
        with self.db:
            for title in ('El ejemplo', 'El otro'):
                heading = pack([['a', title]])
                cid = self.db.execute("INSERT INTO candidates(kind,original,heading,ind) VALUES('130',?,?,' ')", (heading, heading)).lastrowid
                rid = self.db.execute("INSERT INTO records(fields) VALUES('[]')").lastrowid
                field = pack(['830', ' ', '3', [['a', title]]])
                self.db.execute("INSERT INTO occurrences VALUES(?,?,'830',?)", (cid, rid, field))
        edit(self.db, 4, pack([['a','El ejemplo']]), 'Aprobado')
        edit(self.db, 5, pack([['a','El otro']]), 'Fusionado', target=4)
        output = self.folder / 'titulo.xml'
        export_marc(self.db, output)
        record = parse_xml_to_array(str(output))[0]
        for tag in ('130', '430'):
            self.assertEqual(list(record[tag].indicators), [' ', '3'])
        self.assertEqual(record['008'].data[9], 'a')

    def test_importacion_iso(self):
        from pymarc import Field, Record, Subfield
        record = Record(force_utf8=True)
        record.add_field(Field(tag='100',indicators=['1',' '],subfields=[Subfield('a','García, Ana')]))
        source = self.folder / 'bibliografico.mrc'
        source.write_bytes(record.as_marc())
        self.assertEqual(import_catalog(self.db, source), 1)
        self.assertIn('García', self.db.execute('SELECT field FROM occurrences').fetchone()[0])

    def test_aprobacion_atomica(self):
        with self.assertRaises(ValueError):
            approve_selected(self.db, [(1,self.heading),(3,pack([['a','Ejemplo-Prosa']]))])
        self.assertEqual(self.db.execute('SELECT count(*) FROM history').fetchone()[0], 0)
        self.assertEqual(approve_selected(self.db, [(1,self.heading),(2,pack([['a','Ejemplos']]))]), 2)
        self.assertTrue(undo(self.db))
        self.assertEqual([r[0] for r in self.db.execute('SELECT status FROM candidates ORDER BY id')], ['Aprobado','Pendiente','Pendiente'])

    def test_titulos(self):
        with self.db:
            self.db.executemany('INSERT INTO records(title) VALUES(?)', [('Análisis',), ('Análisis',)])
            self.db.executemany('INSERT INTO extras VALUES(?,?,?)', [('Analiticas', 'ANALISIS', 1), ('Series', 'Análisis', 1)])
        path = self.folder / 'titulos.csv'
        for kind, expected in [('Analiticas', ['1', '2']), ('Series', ['0', ''])]:
            self.assertEqual(compare_titles(self.db, kind, path), 1)
            with path.open(encoding='utf-8-sig', newline='') as file:
                self.assertEqual(list(csv.reader(file))[1][-2:], expected)

    def test_importacion_incompleta(self):
        path = self.folder / 'incompleto.xml'
        path.write_text('<collection><record></record><record>')
        with self.assertRaises(SyntaxError):
            import_catalog(self.db, path)
        self.assertEqual(self.db.execute('SELECT count(*) FROM records').fetchone()[0], 0)

    def test_paginacion_interfaz(self):
        application = QApplication.instance() or QApplication([])
        settings = QSettings(str(self.folder / 'prueba.ini'), QSettings.Format.IniFormat)
        with self.db:
            for i in range(201):
                rid = self.db.execute("INSERT INTO records(title,fields) VALUES(?,'[]')", (str(i),)).lastrowid
                self.db.execute('INSERT INTO occurrences VALUES(?,?,?,?)', (1,rid,'100',pack(['100','1',' ',[['a','Ejemplo']]])))
        window = Window(settings)
        try:
            window.attach(str(self.path))
            window.table.selectRow(0)
            application.processEvents()
            self.assertEqual(window.records_table.rowCount(), 200)
            self.assertTrue(window.record_next.isEnabled())
            window.record_next.click()
            self.assertEqual(window.records_table.rowCount(), 1)
            self.assertFalse(window.record_next.isEnabled())
            window.record_prev.click()
            self.assertEqual(window.records_table.rowCount(), 200)
            window.show()
            table = window.records_table
            for _ in range(2):
                observed = []
                def inspect_dialog():
                    dialog = window.records_panel.window()
                    try:
                        observed.append((table.viewport().isVisible(), table.rowAt(5), table.item(0, 2).text()))
                    finally:
                        dialog.accept()
                QTimer.singleShot(30, inspect_dialog)
                window.expand_button.click()
                self.assertEqual(observed, [(True, 0, '0')])
                self.assertTrue(table.isVisible())
        finally:
            window.close()
