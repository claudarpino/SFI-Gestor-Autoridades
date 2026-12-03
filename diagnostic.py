"""Diagnóstico aislado: no escribe en el catálogo del usuario."""
import tempfile, traceback, sqlite3, csv
from contextlib import closing
from pathlib import Path
from core import connect, import_catalog, pack, unpack, edit, undo, export_marc, export_csv, save_subject_batch, subject_decision, preview_subject, name_match
from catalog_scan import scan, queue
from advanced import scan_advanced, pair_queue, compare, publisher_key, dismiss, restore_dismissed, safe_merge
from pymarc import MARCReader, parse_xml_to_array

HELP = """GUÍA DE TRABAJO SFI
ADMINISTRACIÓN
Importar el catálogo, realizar copias de seguridad, ejecutar el diagnóstico y consultar el avance. No requiere decisiones bibliotecológicas.
CATALOGACIÓN
Los candidatos son encabezamientos extraídos; no son autoridades verificadas. Una coincidencia de texto no demuestra identidad. Confirmar homónimos, fechas y fuentes antes de aprobar o fusionar.
CAMPOS
100: nombre personal principal en bibliografía; también forma autorizada de persona en autoridades.
600: persona utilizada como materia.
650: materia temática. 700: nombre personal secundario.
110/610/710: entidades corporativas. 651: nombre geográfico. 655: género o forma.
SUBDIVISIONES
$x: tema general (ejemplo: Crítica e interpretación).
$v: forma del documento (ejemplo: Bibliografía, si describe el recurso).
$y: período tratado (no equivale a las fechas de vida de la persona).
$z: lugar tratado.
La elección depende del contenido y del vocabulario utilizado.
INDICADORES
Los indicadores dependen del campo. Por ejemplo, en 100/600 el primero distingue la forma de entrada del nombre; en 600 el segundo identifica el sistema de materias. No copiar indicadores entre campos sin comprobar su significado.
IDENTIFICADORES
999$c: ID bibliográfico interno. 001: número de control. 952$p: código de barras/inventario según configuración local. 952$o: signatura.
FLUJO SEGURO
Analizar → revisar → guardar propuesta → exportar auditoría → validar en entorno de prueba de Koha. El CSV de propuestas 600 no es un archivo listo para importar. Nunca fusionar automáticamente ni eliminar subdivisiones.
Referencia: https://www.loc.gov/marc/bibliographic/
Autoridades: https://www.loc.gov/marc/authority/
"""

def diagnostics(project=None):
    results=[]
    def check(title,fn):
        try:
            fn()
            results.append((title,True,'Resultado esperado obtenido'))
        except Exception as exc:
            results.append((title,False,str(exc) or traceback.format_exc(limit=2)))
    def require(value,message):
        if not value:raise ValueError(message)
    if project:
        def integrity():
            with closing(sqlite3.connect(Path(project).resolve().as_uri()+'?mode=ro',uri=True)) as d:
                require(d.execute('PRAGMA quick_check').fetchall()==[('ok',)],'SQLite informa inconsistencias')
                require(not d.execute('PRAGMA foreign_key_check').fetchone(),'Referencias inconsistentes')
        check('Integridad de la base real (solo lectura)',integrity)
    with tempfile.TemporaryDirectory(prefix='sfi_diagnostic_') as tmp:
        p=Path(tmp);d=connect(p/'test.sqlite')
        try:
            xml=p/'test.xml'
            xml.write_text("""<collection xmlns="http://www.loc.gov/MARC21/slim">
<record><leader>00000nam a2200000 a 4500</leader><controlfield tag="001">1</controlfield><datafield tag="100" ind1="1" ind2=" "><subfield code="a">Ejemplo, Ana María</subfield></datafield><datafield tag="700" ind1="1" ind2=" "><subfield code="a">Ejemplo, Ana María</subfield></datafield><datafield tag="650" ind1=" " ind2="4"><subfield code="a">EJEMPLO,A.M.-PROSA</subfield></datafield><datafield tag="650" ind1=" " ind2="4"><subfield code="a">EJEMPLO, ANA MARÍA-POESIA</subfield></datafield></record>
</collection>""",encoding='utf-8')
            check('Importación ficticia',lambda:require(import_catalog(d,xml)==1,'Se esperaba un registro'))
            check('Extracción y agrupación',lambda:require(d.execute('SELECT count(*) FROM candidates').fetchone()[0]==3 and d.execute('SELECT count(*) FROM occurrences').fetchone()[0]==4,'Se esperaban 3 candidatos y 4 apariciones'))
            check('Distinción de nombres',lambda:require(name_match('EJEMPLO,A.M.','Ejemplo, Ana María') and not name_match('Ejemplo, Alicia María','Ejemplo, Ana María'),'Comparación incorrecta'))
            def scanning():
                scan(d)
                require(len(list(queue(d)))==2,'Se esperaban dos materias relacionadas')
            check('Análisis global',scanning)
            def batch():
                save_subject_batch(d,1,[(2,[['x','Prosa']],''),(3,[['x','Poesía']],'')])
                require(d.execute('SELECT count(*) FROM subject_reviews').fetchone()[0]==2,'Guardado incompleto')
                require(chr(36)+'x Prosa' in preview_subject(d,2,1,[['x','Prosa']])[0],'Vista previa incorrecta')
            check('Guardado por lotes y vista previa',batch)
            def rollback():
                require(undo(d),'No hay operación para deshacer')
                require(d.execute('SELECT count(*) FROM subject_reviews').fetchone()[0]==0,'Deshacer incompleto')
            check('Reversión conjunta',rollback)
            def atomic():
                try:save_subject_batch(d,1,[(2,[['x','Prosa']],''),(3,[['a','Inválido']],'')])
                except ValueError:pass
                else:raise ValueError('Se aceptó una subdivisión inválida')
                require(subject_decision(d,2) is None,'Guardado parcial accidental')
            check('Validación y transacción segura',atomic)
            def export():
                r=d.execute('SELECT * FROM candidates WHERE id=1').fetchone()
                edit(d,1,r['heading'],'Aprobado')
                require(export_marc(d,p/'out.xml')==1,'Cantidad XML incorrecta')
                require(len(parse_xml_to_array(str(p/'out.xml')))==1,'XML no legible')
                require(export_marc(d,p/'out.mrc')==1,'Cantidad ISO incorrecta')
                with open(p/'out.mrc','rb') as f:
                    records=list(MARCReader(f))
                    require(len(records)==1 and records[0] is not None,'ISO no legible')
            check('Exportación MARC y lectura de retorno',export)
            def csv_check():
                export_csv(d,p/'out.csv')
                with open(p/'out.csv',encoding='utf-8-sig',newline='') as f:
                    require(len(list(csv.reader(f)))==4,'Cantidad CSV incorrecta')
            check('Exportación CSV',csv_check)
            def persistence():
                other=connect(p/'test.sqlite')
                try:require(other.execute('SELECT count(*) FROM records').fetchone()[0]==1,'Registro no persistido')
                finally:other.close()
            check('Persistencia SQLite',persistence)
            def advanced_test():
                with d:
                    for kind,ss,ind in [
                        ('100',[['a','Ejemplo, A. M.']],'1'),
                        ('100',[['a','Ejemplo, Ana María'],['d','1900-1980']],'1'),
                        ('100',[['a','Ejemplo, Ana María'],['d','1920-1990']],'1'),
                        ('110',[['a','Instituto Nacional de Estudios']],'2'),
                        ('110',[['a','INE']],'2'),
                        ('150',[['a','Ciudad Ficticia']],' '),
                        ('151',[['a','Ciudad Ficticia']],' ')]:
                        h=pack(ss);d.execute('INSERT INTO candidates(kind,original,ind,heading) VALUES(?,?,?,?)',(kind,h,ind,h))
                    d.executemany("INSERT INTO extras VALUES('Editoriales',?,1)",[('Editorial Ejemplo',),('Ediciones Ejemplo',)])
                scan_advanced(d)
                pairs={(r['a'],r['b']) for r in pair_queue(d)}
                require((1,4) in pairs,'No detectó iniciales compatibles')
                require((5,6) not in pairs,'Sugirió fechas incompatibles')
                require((7,8) in pairs,'No detectó sigla institucional')
                require(d.execute('SELECT count(*) FROM advanced_geo').fetchone()[0]==1,'No detectó lugar')
                require(d.execute('SELECT count(*) FROM advanced_publishers').fetchone()[0]==2,'No agrupó editoriales')
                dismiss(d,1,4)
                require((1,4) not in {(r['a'],r['b']) for r in pair_queue(d)},'No ocultó par descartado')
                scan_advanced(d)
                require((1,4) not in {(r['a'],r['b']) for r in pair_queue(d)},'No conservó descarte')
                restore_dismissed(d)
                require((1,4) in {(r['a'],r['b']) for r in pair_queue(d)},'No restauró par')
                try:safe_merge(d,5,6,'Prueba')
                except ValueError:pass
                else:raise ValueError('Aceptó fusión incompatible')
                safe_merge(d,4,1,'Fuente ficticia')
                require(d.execute('SELECT target FROM candidates WHERE id=4').fetchone()[0]==1,'No fusionó')
                require(undo(d) and d.execute('SELECT target FROM candidates WHERE id=4').fetchone()[0] is None,'No revirtió fusión')
            check('Motor avanzado, fechas, siglas, geográficos, editoriales y reversión',advanced_test)
        finally:d.close()
    return results
