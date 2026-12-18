import sys, os, sqlite3, json
from contextlib import closing
from pathlib import Path
from PySide6.QtCore import Qt, QThread, Signal, QSettings, QUrl
from PySide6.QtGui import QDesktopServices
from urllib.parse import urlsplit, urlencode
from PySide6.QtWidgets import *
from core import *
from catalog_scan import scan, queue
from cotejo import compare_authorities, compare_titles
from diagnostic import diagnostics, HELP
from advanced import scan_advanced, pair_queue, dismiss, restore_dismissed, safe_merge
class Worker(QThread):
    progress=Signal(int); done=Signal(str)
    def __init__(self,db,path): super().__init__(); self.db=db; self.path=path
    def run(self):
        try:
            with closing(connect(self.db)) as d: n=import_catalog(d,self.path,self.progress.emit)
            self.done.emit('Importados '+str(n)+' registros')
        except Exception as e:self.done.emit('Error: '+str(e))
class ScanWorker(QThread):
    progress=Signal(int); done=Signal(str)
    def __init__(self,path):super().__init__();self.path=path
    def run(self):
        d=None
        try:
            d=connect(self.path);n=scan(d,self.progress.emit);self.done.emit(f'Análisis completado: {n:,} candidatos examinados.')
        except Exception as e:self.done.emit('Error: '+str(e))
        finally:
            if d:d.close()
class AdvancedWorker(QThread):
    progress=Signal(int);done=Signal(str)
    def __init__(self,path):super().__init__();self.path=path
    def run(self):
        d=None
        try:
            d=connect(self.path);n=scan_advanced(d,self.progress.emit);msg=f'Análisis avanzado: {n:,} candidatos.'
        except Exception as e:msg='Error: '+str(e)
        finally:
            if d:d.close()
        self.done.emit(msg)
class Window(QMainWindow):
    def __init__(self, settings=None):
        super().__init__()
        self.setWindowTitle('SFI — Gestor de Autoridades 0.6.0 RC2')
        self.resize(1240,800); self.db=None; self.path=None; self.offset=0; self.worker=None; self.extra=False
        self.settings=settings if settings is not None else QSettings('SFI','Autoridades')
        root=QWidget(); self.setCentralWidget(root); layout=QHBoxLayout(root)
        side=QVBoxLayout(); layout.addLayout(side)
        self.nav=QListWidget(); self.nav.setFixedWidth(205)
        self.nav.addItems(['Inicio']+list(TYPES.values())+['Materias compuestas','Editoriales','Series','Analiticas','Auditoria'])
        side.addWidget(QLabel('SFI  |  Biblioteca Emilio Carilla')); side.addWidget(self.nav)
        for title,fn in [('Nuevo proyecto',self.new),('Abrir proyecto',self.open),('Importar catalogo',self.load),('Análisis global',self.global_scan),('Normalización avanzada',self.advanced_ui),('Diagnóstico técnico',self.diagnostic_ui),('Ayuda MARC21',self.help_ui),('Progreso y auditoría',self.progress_ui),('Copia de seguridad',self.backup),('Tema claro / oscuro',self.theme)]:
            b=QPushButton(title); b.clicked.connect(fn); side.addWidget(b)
        main=QVBoxLayout(); layout.addLayout(main,1)
        for label, action in [('Cotejar autoridades MARC', self.authority_report), ('Cotejar series o analíticas', self.title_report)]:
            button = QPushButton(label)
            button.clicked.connect(action)
            side.addWidget(button)
        button = QPushButton('Series y subseries')
        button.clicked.connect(self.series_ui)
        side.addWidget(button)
        self.summary=QLabel('Crear o abrir un proyecto SQLite'); self.summary.setWordWrap(True); main.addWidget(self.summary)
        filters=QHBoxLayout(); main.addLayout(filters)
        self.search=QLineEdit(); self.search.setPlaceholderText('Buscar encabezamiento, sin distinguir acentos'); filters.addWidget(self.search,1)
        self.status=QComboBox(); self.status.addItems(['Todos','Pendiente','Aprobado','Descartado','Fusionado']); filters.addWidget(self.status)
        self.table=QTableWidget(0,5); self.table.setHorizontalHeaderLabels(['ID','Tipo','Encabezamiento','Apariciones','Estado']); self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows); self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection); self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers); self.table.horizontalHeader().setSectionResizeMode(2,QHeaderView.ResizeMode.Stretch); self.table.setColumnWidth(4,175); self.table.setWordWrap(True); main.addWidget(self.table,3)
        actions=QHBoxLayout(); main.addLayout(actions)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        approve = QPushButton('Aprobar selección')
        approve.clicked.connect(self.approve_selection)
        actions.addWidget(approve)
        for title,fn in [('Anterior',lambda:self.page(-1)),('Siguiente',lambda:self.page(1)),('Editar / validar',self.change),('Variantes',self.similar),('Registros',self.expand_records),('Revisar materia',self.review_subject),('Fusionar',self.merge),('Deshacer',self.undo),('CSV',self.csv),('MARC',self.marc)]:
            b=QPushButton(title); b.clicked.connect(fn); actions.addWidget(b)
        self.tabs=QTabWidget(); main.addWidget(self.tabs,2)
        self.details=QPlainTextEdit(); self.details.setReadOnly(True)
        self.details.setMaximumHeight(85)
        records_panel=QWidget(); rp=QVBoxLayout(records_panel);rp.addWidget(self.details)
        self.records_table=QTableWidget(0,7)
        self.records_table.setHorizontalHeaderLabels(['ID Koha','Control 001','Título','Campo','Inventario / código de barras (952$p)','Signatura (952$o)','Encabezamiento original'])
        self.records_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.records_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.records_table.horizontalHeader().setSectionResizeMode(2,QHeaderView.ResizeMode.Stretch)
        self.records_table.setColumnWidth(4,220);self.records_table.setColumnWidth(6,250)
        rp.addWidget(self.records_table,1)
        self.record_offset = 0
        self.record_page = QLabel()
        self.record_prev = QPushButton('Registros anteriores')
        self.record_next = QPushButton('Registros siguientes')
        pages = QHBoxLayout()
        rp.addLayout(pages)
        for widget in (self.record_prev, self.record_page, self.record_next):
            pages.addWidget(widget)
        self.record_prev.clicked.connect(lambda: self.detail(self.record_offset - 200))
        self.record_next.clicked.connect(lambda: self.detail(self.record_offset + 200))
        tools=QHBoxLayout();rp.addLayout(tools)
        for label,fn in [('Abrir en Koha',self.open_koha),('Configurar URL Koha',self.configure_koha),('Ver ejemplares / MARC',self.record_info)]:
            b=QPushButton(label);b.clicked.connect(fn);tools.addWidget(b)
        self.records_table.cellDoubleClicked.connect(lambda *_:self.open_koha())
        self.tabs.addTab(records_panel,'Registros asociados')
        self.records_panel = records_panel
        self.expand_button = QPushButton('Ampliar registros')
        self.expand_button.clicked.connect(self.expand_records)
        tools.addWidget(self.expand_button)
        self.records_table.setColumnWidth(0, 75)
        self.records_table.setColumnWidth(1, 85)
        self.records_table.setColumnWidth(3, 60)
        self.related_table=QTableWidget(0,5);self.related_table.setHorizontalHeaderLabels(['ID materia','Encabezamiento','Subdivisión propuesta','Apariciones','Estado'])
        self.related_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.related_table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.related_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.related_table.horizontalHeader().setSectionResizeMode(1,QHeaderView.ResizeMode.Stretch)
        self.related_table.setColumnWidth(2,190);self.related_table.setWordWrap(True)
        self.related_summary=QLabel('Seleccionar una persona y buscar materias relacionadas.')
        related_panel=QWidget();rl=QVBoxLayout(related_panel);rl.addWidget(QLabel('Coincidencias textuales: verificar identidad y subdivisiones antes de confirmar.'))
        rl.addWidget(self.related_summary);rl.addWidget(self.related_table)
        rb=QHBoxLayout();rl.addLayout(rb)
        for label,fn in [('Buscar materias de esta persona',self.find_related),('Seleccionar todas',self.related_table.selectAll),('Revisar seleccionadas',self.review_group)]:
            b=QPushButton(label);b.clicked.connect(fn);rb.addWidget(b)
        self.tabs.addTab(related_panel,'Materias relacionadas')
        self.variants=QPlainTextEdit(); self.variants.setReadOnly(True); self.tabs.addTab(self.variants,'Variantes y revisión')
        b=QPushButton('Exportar propuestas 600 (CSV)'); b.clicked.connect(self.export_subjects); main.addWidget(b)
        self.nav.currentRowChanged.connect(self.reset); self.search.textChanged.connect(self.reset); self.status.currentIndexChanged.connect(self.reset); self.table.itemSelectionChanged.connect(self.detail)
        self.nav.setCurrentRow(0); self.dark=False; self.theme()
        last=self.settings.value('project','')
        if last and Path(last).exists(): self.attach(last)
    def series_ui(self):
        if not self.db or not self.path:
            return self.error('Crear o abrir un proyecto primero.')
        if self.worker and self.worker.isRunning():
            return self.error('Hay una importación en curso.')
        from series_ui import SeriesDialog
        try:
            dialog = SeriesDialog(self.db, self.path, self)
            dialog.showMaximized()
            dialog.exec()
        except Exception as exc:
            self.error(exc)

    def expand_records(self):
        if not self.selected():
            return self.error('Seleccionar un encabezamiento primero.')
        dialog = QDialog(self)
        dialog.setWindowTitle('Registros asociados')
        dialog.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint)
        layout = QVBoxLayout(dialog)
        self.tabs.removeTab(self.tabs.indexOf(self.records_panel))
        layout.addWidget(self.records_panel, 1)
        self.records_panel.show()
        self.expand_button.hide()
        close = QPushButton('Volver al listado')
        close.clicked.connect(dialog.accept)
        layout.addWidget(close)
        try:
            dialog.showMaximized()
            dialog.exec()
        finally:
            self.tabs.insertTab(0, self.records_panel, 'Registros asociados')
            self.tabs.setCurrentWidget(self.records_panel)
            self.expand_button.show()
            dialog.deleteLater()

    def error(self,e): QMessageBox.warning(self,'SFI',str(e))
    def attach(self,p):
        try:
            project = connect(p)
        except (sqlite3.Error, ValueError, OSError) as exc:
            return self.error(exc)
        if self.db:self.db.close()
        self.db=project; self.path=p; self.settings.setValue('project',p); self.reset()
    def new(self):
        p,_=QFileDialog.getSaveFileName(self,'Nuevo proyecto','','SQLite (*.sqlite)')
        if p:
            if Path(p).exists():return self.error('El archivo ya existe. Usar Abrir proyecto.')
            self.attach(p)
    def open(self):
        p,_=QFileDialog.getOpenFileName(self,'Abrir proyecto','','SQLite (*.sqlite *.db)')
        if p:self.attach(p)
    def load(self):
        if not self.db:return self.error('Crear un proyecto primero')
        p,_=QFileDialog.getOpenFileName(self,'Catalogo','','MARC (*.xml *.marcxml *.mrc *.marc *.iso);;Todos (*)')
        if not p:return
        self.worker=Worker(self.path,p); self.centralWidget().setEnabled(False)
        self.worker.progress.connect(lambda n:self.statusBar().showMessage(f'Procesando {n:,} registros'))
        self.worker.done.connect(self.finished); self.worker.start()
    def finished(self,msg):
        self.centralWidget().setEnabled(True); self.statusBar().showMessage(msg); self.reset(); QMessageBox.information(self,'Importacion',msg)
    def advanced_ui(self):
        if not self.db:return self.error('Abrir un proyecto primero.')
        dlg=QDialog(self);dlg.setWindowTitle('Normalización avanzada — propuestas locales');dlg.resize(1200,750)
        l=QVBoxLayout(dlg)
        info=QLabel('Coincidencias heurísticas, no identidades verificadas. Los puntos son prioridad de revisión, no porcentajes de certeza. Ningún cambio automático.');info.setWordWrap(True);l.addWidget(info)
        stats=QLabel();stats.setWordWrap(True);l.addWidget(stats)
        bar=QHBoxLayout();l.addLayout(bar)
        run=QPushButton('Analizar catálogo');bar.addWidget(run)
        mode=QComboBox();mode.addItems(['Variantes de autoridades','Posibles materias geográficas','Editoriales']);bar.addWidget(mode)
        search=QLineEdit();search.setPlaceholderText('Buscar nombre o denominación');bar.addWidget(search,1)
        level=QComboBox();level.addItems(['Toda prioridad','Alta (85+)','Media (75–84)','Exploratoria (<75)']);bar.addWidget(level)
        table=QTableWidget(0,7);table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows);table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection);table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers);l.addWidget(table)
        controls=QHBoxLayout();l.addLayout(controls)
        prev=QPushButton('Anterior');nxt=QPushButton('Siguiente');review=QPushButton('Comparar / revisar');restore=QPushButton('Restaurar pares descartados');back=QPushButton('Deshacer fusión');export=QPushButton('Exportar resultados CSV');close=QPushButton('Cerrar')
        for b in (prev,nxt,review,restore,back,export,close):controls.addWidget(b)
        state={'rows':[],'page':0,'worker':None,'busy':False}
        def render(*args):
            table.setRowCount(0);state['rows']=[]
            d=self.db
            if not d.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='advanced_pairs'").fetchone():
                stats.setText('Ejecutar el análisis para generar propuestas.');review.setEnabled(False);restore.setEnabled(False);export.setEnabled(False);return
            pairs=list(pair_queue(d));geo=list(d.execute("""SELECT g.*,a.heading ha,b.heading hb FROM advanced_geo g JOIN candidates a ON a.id=g.matter JOIN candidates b ON b.id=g.place WHERE a.target IS NULL AND b.target IS NULL AND a.status<>'Descartado' AND b.status<>'Descartado'"""))
            pubs=list(d.execute('SELECT * FROM advanced_publishers ORDER BY group_key,uses DESC'))
            skipped=d.execute("SELECT value FROM advanced_meta WHERE key='skipped'").fetchone()
            stats.setText(f'{len(pairs):,} pares pendientes | {len(geo):,} coincidencias geográficas | {len(pubs):,} denominaciones editoriales | bloques demasiado grandes omitidos: {skipped[0] if skipped else 0}. Reanalizar tras editar nombres.')
            if mode.currentIndex()==0:
                headers=['ID A','Encabezamiento A','ID B','Encabezamiento B','Prioridad','Usos A / B','Motivo']
                rows=[(r['a'],display(r['ha']),r['b'],display(r['hb']),r['score'],f"{r['na']} / {r['nb']}",r['reason']) for r in pairs if level.currentIndex()==0 or (level.currentIndex()==1 and r['score']>=85) or (level.currentIndex()==2 and 75<=r['score']<85) or (level.currentIndex()==3 and r['score']<75)]
            elif mode.currentIndex()==1:
                headers=['ID materia','Materia 650','ID lugar','Nombre geográfico 651','Prioridad','Usos','Motivo']
                rows=[(r['matter'],display(r['ha']),r['place'],display(r['hb']),'Revisión','',r['reason']) for r in geo]
            else:
                headers=['','Denominación original','','Grupo normalizado','','Usos','Motivo']
                rows=[('',r['value'],'',r['group_key'],'',r['uses'],'Variación textual; comprobar editorial') for r in pubs]
            q=norm(search.text());rows=[r for r in rows if q in norm(' '.join(map(str,r)))]
            state['rows']=rows;state['headers']=headers;state['page']=min(state['page'],max(0,(len(rows)-1)//200))
            table.setHorizontalHeaderLabels(headers)
            start=state['page']*200
            for i,row in enumerate(rows[start:start+200]):
                table.insertRow(i)
                for j,v in enumerate(row):
                    cell=QTableWidgetItem(str(v));cell.setToolTip(str(v));table.setItem(i,j,cell)
            for j in (1,3,6):table.horizontalHeader().setSectionResizeMode(j,QHeaderView.ResizeMode.Stretch)
            prev.setEnabled(start>0);nxt.setEnabled(start+200<len(rows));review.setEnabled(bool(rows) and mode.currentIndex()!=2);restore.setEnabled(True);export.setEnabled(True)
        def reset(*args):state['page']=0;render()
        def step(n):state['page']+=n;render()
        def done(msg):
            state['busy']=False
            for b in (run,mode,search,level,back,close):b.setEnabled(True)
            render();QMessageBox.information(dlg,'SFI',msg)
        def start():
            state['busy']=True
            for b in (run,mode,search,level,prev,nxt,review,restore,back,export,close):b.setEnabled(False)
            w=AdvancedWorker(self.path);state['worker']=w;w.progress.connect(lambda n:stats.setText(f'Bloques procesados: {n:,}'));w.done.connect(done);w.start()
        def compare_selected():
            i=table.currentRow()
            if i<0 or mode.currentIndex()==2:return
            a=int(table.item(i,0).text());b=int(table.item(i,2).text())
            if mode.currentIndex()==1:
                self.compare_candidates(a,b,False,table.item(i,6).text())
            else:self.compare_candidates(a,b,True,table.item(i,6).text())
            render()
        def restore_all():
            if QMessageBox.question(dlg,'SFI','Volver a mostrar todos los pares descartados?')==QMessageBox.StandardButton.Yes:restore_dismissed(self.db);render()
        def undo_here():
            if QMessageBox.question(dlg,'SFI','Deshacer la última operación del historial general?')==QMessageBox.StandardButton.Yes:
                if undo(self.db):render()
        def save():
            p,_=QFileDialog.getSaveFileName(dlg,'Exportar resultados filtrados','normalizacion.csv','CSV (*.csv)')
            if p:
                try:
                    with export_file(self.db,p,'w',encoding='utf-8-sig',newline='') as f:
                        w=csv.writer(f);w.writerow(state['headers']);w.writerows(state['rows'])
                except Exception as e:self.error(e)
        run.clicked.connect(start);mode.currentIndexChanged.connect(reset);search.textChanged.connect(reset);level.currentIndexChanged.connect(reset)
        prev.clicked.connect(lambda:step(-1));nxt.clicked.connect(lambda:step(1));review.clicked.connect(compare_selected);restore.clicked.connect(restore_all);back.clicked.connect(undo_here);export.clicked.connect(save);close.clicked.connect(dlg.accept)
        render();dlg.exec()
        if state['worker'] and state['worker'].isRunning():state['worker'].wait()
        self.refresh()
    def compare_candidates(self,a,b,allow_merge,reason):
        d=self.db
        rows=[d.execute('SELECT * FROM candidates WHERE id=?',(i,)).fetchone() for i in (a,b)]
        if not all(rows):return self.error('Candidatos no disponibles.')
        dlg=QDialog(self);dlg.setWindowTitle('Comparador de encabezamientos');dlg.resize(1050,650);l=QVBoxLayout(dlg)
        msg=QLabel(reason+'\nVerificar fuentes, identidad y registros asociados antes de decidir.');msg.setWordWrap(True);l.addWidget(msg)
        cols=QHBoxLayout();l.addLayout(cols)
        for r in rows:
            e=QPlainTextEdit();e.setReadOnly(True);texts=[f"ID {r['id']} | {TYPES[r['kind']]} | {r['status']}",'Original: '+display(r['original']),'Actual: '+display(r['heading']),'Indicador: '+r['ind'],'Nota: '+r['note'],'','Registros asociados (primeros 30):']
            texts.extend(f"{rec['bib']} | {rec['title']} | {rec['tag']}" for rec in d.execute('SELECT r.bib,r.title,o.tag FROM occurrences o JOIN records r ON r.id=o.record WHERE o.candidate=? LIMIT 30',(r['id'],)))
            e.setPlainText('\n'.join(texts));cols.addWidget(e)
        if allow_merge:
            destination=QComboBox()
            for r in rows:destination.addItem(f"Conservar ID {r['id']} — {display(r['heading'])}",r['id'])
            l.addWidget(destination);note=QLineEdit();note.setPlaceholderText('Fuente o justificación bibliotecológica obligatoria');l.addWidget(note)
            buttons=QHBoxLayout();l.addLayout(buttons)
            merge_btn=QPushButton('Confirmar fusión local');skip=QPushButton('Descartar este par');buttons.addWidget(merge_btn);buttons.addWidget(skip)
            def merge_now():
                target=destination.currentData();source=b if target==a else a
                if QMessageBox.question(dlg,'Confirmar','Confirmar que representan la misma autoridad? No se modifica Koha.')!=QMessageBox.StandardButton.Yes:return
                try:safe_merge(d,source,target,note.text());dlg.accept()
                except Exception as e:self.error(e)
            def skip_now():
                dismiss(d,min(a,b),max(a,b));dlg.accept()
            merge_btn.clicked.connect(merge_now);skip.clicked.connect(skip_now)
        else:l.addWidget(QLabel('Solo propuesta de auditoría: no se convierte 650 a 651 automáticamente.'))
        close=QPushButton('Cerrar sin cambios');close.clicked.connect(dlg.reject);l.addWidget(close);dlg.exec()
    def help_ui(self):
        dlg=QDialog(self);dlg.setWindowTitle('Ayuda MARC21 — Administración y Catalogación');dlg.resize(800,650)
        l=QVBoxLayout(dlg);e=QPlainTextEdit(HELP);e.setReadOnly(True);l.addWidget(e)
        b=QPushButton('Cerrar');b.clicked.connect(dlg.accept);l.addWidget(b);dlg.exec()
    def diagnostic_ui(self):
        dlg=QDialog(self);dlg.setWindowTitle('Diagnóstico técnico — SFI');dlg.resize(830,570)
        l=QVBoxLayout(dlg);label=QLabel('Pruebas con datos ficticios. El catálogo real solo se comprueba en modo lectura.');label.setWordWrap(True);l.addWidget(label)
        report=QPlainTextEdit();report.setReadOnly(True);l.addWidget(report)
        run=QPushButton('Ejecutar diagnóstico completo');l.addWidget(run)
        copy=QPushButton('Copiar resultados');l.addWidget(copy);copy.clicked.connect(lambda:QApplication.clipboard().setText(report.toPlainText()))
        close=QPushButton('Cerrar');close.clicked.connect(dlg.accept);l.addWidget(close)
        def execute():
            run.setEnabled(False);report.setPlainText('Ejecutando comprobaciones…');QApplication.processEvents()
            try:
                results=diagnostics(self.path)
                lines=[f'{sum(ok for _,ok,_ in results)}/{len(results)} pruebas correctas']
                lines.extend(('CORRECTO' if ok else 'ERROR')+' | '+title+' | '+msg for title,ok,msg in results)
                report.setPlainText('\n'.join(lines))
            except Exception as e:report.setPlainText('Error del diagnóstico: '+str(e))
            finally:run.setEnabled(True)
        run.clicked.connect(execute);dlg.exec()
    def progress_ui(self):
        if not self.db:return self.error('Abrir un proyecto primero.')
        dlg=QDialog(self);dlg.setWindowTitle('Progreso y auditoría');dlg.resize(850,570);l=QVBoxLayout(dlg)
        e=QPlainTextEdit();e.setReadOnly(True);l.addWidget(e)
        d=self.db
        total=d.execute('SELECT count(*) FROM candidates').fetchone()[0]
        n=d.execute('SELECT count(*) FROM records').fetchone()[0]
        reviewed=d.execute('SELECT count(*) FROM subject_reviews').fetchone()[0]
        lines=[f'Registros: {n:,}',f'Candidatos: {total:,}',f'Materias revisadas: {reviewed:,}','', 'Estados por tipo:']
        lines.extend(f'{TYPES.get(k,k)} | {status}: {count:,}' for k,status,count in d.execute('SELECT kind,status,count(*) FROM candidates GROUP BY kind,status'))
        lines.append('\nÚltimas 100 operaciones locales:')
        lines.extend(f'{stamp} | candidato {cid} | '+('Lote de materias' if unpack(old).get('_subject_batch_event') else 'Revisión individual' if unpack(old).get('_subject_review_event') else 'Edición de autoridad') for stamp,cid,old in d.execute('SELECT stamp,candidate,old FROM history ORDER BY id DESC LIMIT 100'))
        e.setPlainText('\n'.join(lines))
        b=QPushButton('Exportar auditoría CSV');l.addWidget(b)
        def save():
            path,_=QFileDialog.getSaveFileName(dlg,'Auditoría','auditoria.csv','CSV (*.csv)')
            if not path:return
            try:
                with export_file(self.db,path,'w',encoding='utf-8-sig',newline='') as f:
                    w=csv.writer(f);w.writerow(['Fecha','Candidato','Estado anterior (JSON)'])
                    w.writerows(d.execute('SELECT stamp,candidate,old FROM history ORDER BY id'))
                QMessageBox.information(dlg,'SFI','Auditoría exportada.')
            except Exception as ex:self.error(ex)
        b.clicked.connect(save);dlg.exec()
    def global_scan(self):
        if not self.db:return self.error('Abrir un proyecto primero.')
        dlg=QDialog(self);dlg.setWindowTitle('Análisis global del catálogo');dlg.resize(1150,720)
        l=QVBoxLayout(dlg)
        info=QLabel('Las coincidencias son propuestas para revisar, no autoridades aprobadas. Volver a analizar después de editar o fusionar nombres.')
        info.setWordWrap(True);l.addWidget(info)
        stats=QLabel();l.addWidget(stats)
        tools=QHBoxLayout();l.addLayout(tools)
        run=QPushButton('Analizar todo el catálogo');tools.addWidget(run)
        filterbox=QLineEdit();filterbox.setPlaceholderText('Filtrar nombre o materia');tools.addWidget(filterbox,1)
        mode=QComboBox();mode.addItems(['Materias pendientes','Posibles duplicados','Agrupar por persona']);tools.addWidget(mode)
        table=QTableWidget(0,7);table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        l.addWidget(table,1)
        bar=QHBoxLayout();l.addLayout(bar)
        prev=QPushButton('Anterior');nxt=QPushButton('Siguiente');review=QPushButton('Ir al candidato');close=QPushButton('Cerrar')
        direct=QPushButton('Revisar grupo aquí');undo_btn=QPushButton('Deshacer última operación')
        for b in (prev,nxt,review,direct,undo_btn,close):bar.addWidget(b)
        state={'page':0,'rows':[],'worker':None}
        def render(*args):
            table.setRowCount(0)
            d=self.db
            exists=d.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='scan_matches'").fetchone()
            if not exists:
                stats.setText('Todavía no se ha analizado este proyecto.');review.setEnabled(False);direct.setEnabled(False);return
            q=norm(filterbox.text())
            matches=list(queue(d))
            reviewed=d.execute('SELECT count(*) FROM subject_reviews').fetchone()[0]
            total=d.execute('SELECT count(*) FROM candidates').fetchone()[0]
            dup=d.execute("SELECT count(*) FROM scan_duplicates s JOIN candidates c ON c.id=s.candidate WHERE c.target IS NULL AND c.status<>'Descartado'").fetchone()[0]
            stats.setText(f'{total:,} candidatos | {reviewed:,} materias revisadas | {len(set(r["matter"] for r in matches)):,} materias pendientes con coincidencias | {dup:,} candidatos en grupos de duplicados')
            if mode.currentIndex()==0:
                table.setHorizontalHeaderLabels(['ID materia','Materia','ID persona','Persona propuesta','Subdivisión','Usos','Coincidencia'])
                rows=[(r['matter'],display(r['matter_heading']),r['person'],display(r['person_heading']),r['suffix'],r['uses'],r['reason']+(' / AMBIGUA' if r['alternatives']>1 else '')) for r in matches if q in norm(r['matter_heading']+' '+r['person_heading'])]
            elif mode.currentIndex()==2:
                table.setHorizontalHeaderLabels(['ID persona','Persona propuesta','Materias','Usos','Ambiguas','Estado','Motivo'])
                grouped={}
                for r in matches:
                    if q not in norm(r['matter_heading']+' '+r['person_heading']):continue
                    g=grouped.setdefault(r['person'],[r['person_heading'],{}]);g[1][r['matter']]=r
                rows=[(pid,display(h),len(ms),sum(x['uses'] for x in ms.values()),sum(x['alternatives']>1 for x in ms.values()),'Pendiente','Revisión profesional') for pid,(h,ms) in grouped.items()]
                rows.sort(key=lambda x:(-x[3],-x[2],x[0]))
            else:
                table.setHorizontalHeaderLabels(['ID candidato','Encabezamiento','Grupo','Tipo','Estado','Usos','Motivo'])
                rows=[(r['id'],display(r['heading']),r['group_id'],TYPES[r['kind']],r['status'],r['n'],r['reason']) for r in d.execute("SELECT c.*,s.group_id,s.reason,(SELECT count(*) FROM occurrences WHERE candidate=c.id) n FROM scan_duplicates s JOIN candidates c ON c.id=s.candidate WHERE c.target IS NULL AND c.status<>'Descartado' ORDER BY s.group_id,c.id") if q in norm(r['heading'])]
            state['rows']=rows
            state['page']=min(state['page'],max(0,(len(rows)-1)//200))
            start=state['page']*200
            for row in rows[start:start+200]:
                i=table.rowCount();table.insertRow(i)
                for j,v in enumerate(row):
                    c=QTableWidgetItem(str(v));c.setToolTip(str(v));table.setItem(i,j,c)
            table.horizontalHeader().setSectionResizeMode(1,QHeaderView.ResizeMode.Stretch)
            if mode.currentIndex()==0:table.horizontalHeader().setSectionResizeMode(3,QHeaderView.ResizeMode.Stretch)
            prev.setEnabled(start>0);nxt.setEnabled(start+200<len(rows));review.setEnabled(bool(rows));direct.setEnabled(bool(rows) and mode.currentIndex()!=1)
        def reset(*args):state['page']=0;render()
        def step(n):state['page']=max(0,state['page']+n);render()
        def finished(msg):
            run.setEnabled(True);undo_btn.setEnabled(True);close.setEnabled(True);mode.setEnabled(True);filterbox.setEnabled(True);render();QMessageBox.information(dlg,'SFI',msg)
        def start():
            run.setEnabled(False);close.setEnabled(False);mode.setEnabled(False);filterbox.setEnabled(False);review.setEnabled(False);direct.setEnabled(False);undo_btn.setEnabled(False);prev.setEnabled(False);nxt.setEnabled(False)
            w=ScanWorker(self.path);state['worker']=w
            w.progress.connect(lambda n:stats.setText(f'Analizando {n:,} candidatos…'))
            w.done.connect(finished);w.start()
        def go():
            i=table.currentRow()
            if i<0:return
            cid=int(table.item(i,0).text())
            r=self.db.execute('SELECT kind,heading FROM candidates WHERE id=?',(cid,)).fetchone()
            if not r:return
            dlg.accept()
            nav=TYPES[r['kind']]
            hits=self.nav.findItems(nav,Qt.MatchFlag.MatchExactly)
            if hits:self.nav.setCurrentItem(hits[0])
            self.status.setCurrentText('Todos')
            self.search.setText(display(r['heading']).split(' ',1)[-1].split(' $',1)[0])
            for i in range(self.table.rowCount()):
                if self.table.item(i,0).text()==str(cid):self.table.selectRow(i);break
        def direct_review():
            i=table.currentRow()
            if i<0 or mode.currentIndex()==1:return
            pid=int(table.item(i,2 if mode.currentIndex()==0 else 0).text())
            rows={}
            for r in queue(self.db):
                if r['person']!=pid:continue
                # Ambiguous matches remain visible but require explicit selection.
                old=rows.get(r['matter'])
                if r['matter'] not in rows:rows[r['matter']]=r
                elif old is not None and old['suffix']!=r['suffix']:rows[r['matter']]=None
            sources=[(r['matter'],display(r['matter_heading']),r['suffix'],r['uses'],r['alternatives']>1) for r in rows.values() if r is not None]
            if sources:self.review_group(person=pid,sources=sources);render()
            else:self.error('No hay coincidencias pendientes con una sola separación del encabezamiento.')
        def undo_here():
            if undo(self.db):render()
        direct.clicked.connect(direct_review);undo_btn.clicked.connect(undo_here)
        run.clicked.connect(start);close.clicked.connect(dlg.reject);review.clicked.connect(go)
        prev.clicked.connect(lambda:step(-1));nxt.clicked.connect(lambda:step(1))
        filterbox.textChanged.connect(reset);mode.currentIndexChanged.connect(reset)
        render();dlg.exec()
        if state['worker'] and state['worker'].isRunning():state['worker'].wait()
    def theme(self):
        self.dark=not self.dark
        bg,fg,panel=('#14232d','#ecf3f6','#203744') if self.dark else ('#eef3f7','#18333e','#ffffff')
        self.setStyleSheet(f'QWidget{{background:{bg};color:{fg};font-size:13px}} QPushButton{{background:#075467;color:white;padding:8px;border-radius:5px}} QPushButton:disabled{{background:#59656b;color:#b9c1c5}} QLineEdit,QTableWidget,QPlainTextEdit,QComboBox,QListWidget{{background:{panel};color:{fg};padding:5px}} QHeaderView::section{{background:#075467;color:white;padding:6px}} QTableWidget::item:selected,QListWidget::item:selected{{background:#167e92;color:white}}')
    def reset(self,*args):self.offset=0; self.refresh()
    def page(self,n):self.offset=max(0,self.offset+n*200);self.refresh()
    def refresh(self):
        if not self.db:return
        d=self.db; nav=self.nav.currentItem().text() if self.nav.currentItem() else 'Inicio'
        n=d.execute('SELECT count(*) FROM records').fetchone()[0]
        stats=d.execute('SELECT status,count(*) FROM candidates GROUP BY status').fetchall()
        self.summary.setText(f'Proyecto: {Path(self.path).name}  |  Registros: {n:,}  |  '+'  |  '.join(f'{a}: {b:,}' for a,b in stats))
        self.table.setRowCount(0); self.details.clear(); self.variants.clear(); self.records_table.setRowCount(0); self.related_table.setRowCount(0); q=norm(self.search.text())
        self.extra=nav in ('Editoriales','Series','Analiticas','Auditoria')
        if nav=='Auditoria':
            rows=d.execute('SELECT level,count(*) FROM records GROUP BY level').fetchall()
            self.details.setPlainText('Niveles bibliograficos:\n'+'\n'.join(f'{a}: {b}' for a,b in rows)); return
        if self.extra:
            rows=d.execute('SELECT value,count(*) n FROM extras WHERE kind=? AND instr(norm(value),?)>0 GROUP BY value ORDER BY n DESC LIMIT 200 OFFSET ?',(nav,q,self.offset))
            data=[('',nav,r['value'],r['n'],'Revision') for r in rows]
        else:
            kind=next((k for k,v in TYPES.items() if v==nav),'')
            if nav=='Materias compuestas':kind='150'
            rows=d.execute("""SELECT c.*, (SELECT count(*) FROM occurrences o WHERE o.candidate=c.id) n FROM candidates c WHERE (?='' OR kind=?) AND (?='Todos' OR status=?) AND (?='' OR instr(norm(heading),?)>0) AND (?=0 OR original LIKE '%-%' OR original LIKE '%–%' OR original LIKE '%—%') ORDER BY n DESC,id LIMIT 200 OFFSET ?""",(kind,kind,self.status.currentText(),self.status.currentText(),q,q,int(nav=='Materias compuestas'),self.offset))
            data=[]
            for r in rows:
                status=r['status']
                if compound_subject(r):
                    review=subject_decision(d,r['id'])
                    status=('Propuesta 600' if review['decision']=='personal' else 'Materia revisada: '+status) if review else 'Revisar estructura'
                data.append((r['id'],TYPES[r['kind']],display(r['heading']),r['n'],status))
        self.table.setRowCount(len(data))
        for i,row in enumerate(data):
            for j,v in enumerate(row):self.table.setItem(i,j,QTableWidgetItem(str(v)))
        self.statusBar().showMessage(f'Filas {self.offset+1}–{self.offset+len(data)}')
    def selected(self):
        i=self.table.currentRow()
        if i<0 or self.extra or self.table.item(i,0) is None:return None
        try:return int(self.table.item(i,0).text())
        except ValueError:return None
    def detail(self, offset=0):
        self.record_offset = max(0, offset)
        self.record_prev.setEnabled(False)
        self.record_next.setEnabled(False)
        self.record_page.clear()
        id=self.selected()
        self.records_table.setRowCount(0);self.related_table.setRowCount(0)
        self.details.clear()
        if id is None:return
        r=self.db.execute('SELECT * FROM candidates WHERE id=?',(id,)).fetchone()
        ids=(id,id)
        counts=self.db.execute('SELECT tag,count(*) FROM occurrences WHERE candidate IN (SELECT id FROM candidates WHERE id=? OR target=?) GROUP BY tag ORDER BY tag',ids).fetchall()
        total=sum(n for _,n in counts)
        distinct=self.db.execute('SELECT count(DISTINCT record) FROM occurrences WHERE candidate IN (SELECT id FROM candidates WHERE id=? OR target=?)',ids).fetchone()[0]
        self.tabs.setCurrentIndex(0);self.variants.clear()
        self.details.setPlainText(display(r['heading'])+' | '+str(distinct)+' registros / '+str(total)+' apariciones | '+ ' · '.join(f'{t}: {n}' for t,n in counts)+'\nNota: '+r['note']+'\nInventarios del XML importado (no datos en tiempo real).')
        rows=self.db.execute('SELECT r.id,r.bib,r.control,r.title,r.fields,o.tag,o.field FROM occurrences o JOIN records r ON r.id=o.record WHERE o.candidate IN (SELECT id FROM candidates WHERE id=? OR target=?) ORDER BY r.id,o.tag,o.rowid LIMIT 200 OFFSET ?',(*ids,self.record_offset))
        self.record_prev.setEnabled(self.record_offset > 0)
        self.record_next.setEnabled(self.record_offset + 200 < total)
        self.record_page.setText(f'{self.record_offset + 1}–{min(total,self.record_offset + 200)} de {total}' if total else 'Sin apariciones')
        self.records_table.setSortingEnabled(False)
        for rec in rows:
            fs=unpack(rec['fields']); items=[ss for t,_,__,ss in fs if t=='952']
            inventories=values(fs,'952','p');signatures=values(fs,'952','o')
            tag,i1,i2,ss=unpack(rec['field'])
            vals=[rec['bib'],rec['control'],rec['title'],tag,'; '.join(inventories) if inventories else ('Sin inventario informado' if items else 'Sin ejemplar en XML'),'; '.join(signatures),tag+' '+i1+i2+' '+display(pack(ss))]
            i=self.records_table.rowCount();self.records_table.insertRow(i)
            for j,v in enumerate(vals):
                cell=QTableWidgetItem(str(v or ''));cell.setToolTip(str(v or ''));cell.setData(Qt.ItemDataRole.UserRole,rec['id']);self.records_table.setItem(i,j,cell)
        self.records_table.setSortingEnabled(True)
    def configure_koha(self):
        url,ok=QInputDialog.getText(self,'Koha','URL base de la interfaz del personal:',text=self.settings.value('koha_url','http://biblioteca-intra.mydnsname.org'))
        if ok:
            p=urlsplit(url.strip())
            if p.scheme not in ('http','https') or not p.hostname or p.username or p.password or p.query or p.fragment:return self.error('URL HTTP o HTTPS inválida')
            self.settings.setValue('koha_url',url.strip().rstrip('/'))
    def open_koha(self):
        i=self.records_table.currentRow()
        cell=self.records_table.item(i,0) if i>=0 else None
        if not cell or not cell.text().isdigit():return self.error('Seleccionar un registro con ID Koha válido.')
        base=self.settings.value('koha_url','http://biblioteca-intra.mydnsname.org').rstrip('/')
        QDesktopServices.openUrl(QUrl(base+'/cgi-bin/koha/catalogue/detail.pl?'+urlencode({'biblionumber':cell.text()})))
    def record_info(self):
        i=self.records_table.currentRow();cell=self.records_table.item(i,0) if i>=0 else None
        if not cell:return self.error('Seleccionar un registro.')
        r=self.db.execute('SELECT * FROM records WHERE id=?',(cell.data(Qt.ItemDataRole.UserRole),)).fetchone()
        dlg=QDialog(self);dlg.setWindowTitle('Ejemplares y MARC — '+str(r['bib']));dlg.resize(900,650);l=QVBoxLayout(dlg)
        e=QPlainTextEdit();e.setReadOnly(True)
        fs=unpack(r['fields']);lines=[]
        for t,i1,i2,ss in fs:
            lines.append(t+' '+i1+i2+' '+(' '.join(v for c,v in ss) if t<'010' else display(pack(ss))))
        e.setPlainText(r['title']+'\n\n'+'\n'.join(lines));l.addWidget(e)
        b=QPushButton('Cerrar');b.clicked.connect(dlg.accept);l.addWidget(b);dlg.exec()
    def approve_selection(self):
        if not self.db or self.extra:return self.error('Seleccionar candidatos pendientes.')
        selection = []
        labels = []
        for index in self.table.selectionModel().selectedRows():
            cid = int(self.table.item(index.row(), 0).text())
            row = self.db.execute('SELECT kind,heading,status FROM candidates WHERE id=?', (cid,)).fetchone()
            if not row or row['status'] != 'Pendiente':
                return self.error(f'El candidato {cid} ya fue revisado.')
            selection.append((cid,row['heading']))
            labels.append(f"{cid} · {TYPES[row['kind']]} · {display(row['heading'])}")
        if not selection:return self.error('Seleccionar una o más filas con Ctrl o Mayús.')
        dialog = QDialog(self)
        dialog.setWindowTitle(f'Aprobar {len(selection)} encabezamientos')
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel('Confirmar que se verificaron las formas que figuran abajo. Deshacer revierte una aprobación por vez.'))
        preview = QPlainTextEdit('\n'.join(labels))
        preview.setReadOnly(True)
        layout.addWidget(preview)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec():
            try:
                count = approve_selected(self.db,selection)
                self.refresh()
                self.statusBar().showMessage(f'{count} encabezamientos aprobados.')
            except (ValueError,sqlite3.Error) as exc:
                self.error(exc)

    def change(self):
        id=self.selected()
        if id is None:return
        r=self.db.execute('SELECT * FROM candidates WHERE id=?',(id,)).fetchone()
        if r['target'] is not None:return self.error('Deshacer fusión antes de editar')
        if compound_subject(r) and not subject_decision(self.db,id):return self.review_subject()
        dlg=QDialog(self);dlg.setWindowTitle('Editor MARC21 — '+r['kind']);dlg.resize(650,440);l=QVBoxLayout(dlg)
        grid=QTableWidget(0,2);grid.setHorizontalHeaderLabels(['Subcampo','Contenido']);grid.horizontalHeader().setSectionResizeMode(1,QHeaderView.ResizeMode.Stretch);l.addWidget(grid)
        def add(code='a',value=''):
            i=grid.rowCount();grid.insertRow(i);c=QComboBox();c.addItems(list(CODES[r['kind']]));c.setCurrentText(code);grid.setCellWidget(i,0,c);grid.setItem(i,1,QTableWidgetItem(value))
        for c,v in unpack(r['heading']):add(c,v)
        row=QHBoxLayout();l.addLayout(row)
        b=QPushButton('Añadir subcampo');b.clicked.connect(lambda:add());row.addWidget(b)
        b=QPushButton('Quitar subcampo');b.clicked.connect(lambda:grid.removeRow(grid.currentRow()) if grid.currentRow()>=0 else None);row.addWidget(b)
        form=QFormLayout();l.addLayout(form)
        note=QLineEdit(r['note']);form.addRow('Fuente / nota',note)
        status=QComboBox();status.addItems(['Pendiente','Aprobado','Descartado']);status.setCurrentText(r['status']);form.addRow('Estado',status)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel);buttons.accepted.connect(dlg.accept);buttons.rejected.connect(dlg.reject);l.addWidget(buttons)
        if dlg.exec():
            try:
                heading=[[grid.cellWidget(i,0).currentText(),grid.item(i,1).text()] for i in range(grid.rowCount())]
                edit(self.db,id,pack(heading),status.currentText(),note.text());self.refresh()
            except Exception as e:self.error(e)
    def find_related(self):
        from subject_review import _a,_key,_initials
        id=self.selected()
        if id is None:return
        p=self.db.execute("SELECT * FROM candidates WHERE id=? AND kind='100' AND target IS NULL",(id,)).fetchone()
        if not p:return self.error('Seleccionar una autoridad personal no fusionada.')
        name=_a(p['heading']);exact=_key(name);initial=_initials(name)
        self.related_table.setRowCount(0)
        rows=self.db.execute("SELECT c.*, (SELECT count(*) FROM occurrences WHERE candidate=c.id) n FROM candidates c WHERE kind='150' AND target IS NULL AND (original LIKE '%-%' OR original LIKE '%–%' OR original LIKE '%—%')")
        for r in rows:
            if not compound_subject(r):continue
            original=_a(r['original']);suffix=None
            for m in re.finditer(r'[-–—]+',original):
                prefix=original[:m.start()].strip()
                if name_match(prefix,name):
                    suffix=original[m.end():].strip();break
            if not suffix:continue
            old=subject_decision(self.db,r['id'])
            i=self.related_table.rowCount();self.related_table.insertRow(i)
            for j,v in enumerate([r['id'],display(r['original']),suffix,r['n'],('Revisada' if old['decision']=='personal' and old['person']==id else 'Revisada: otro destino') if old else 'Pendiente']):
                self.related_table.setItem(i,j,QTableWidgetItem(str(v)))
        self.related_table.resizeRowsToContents()
        reviewed=sum(self.related_table.item(i,4).text()!='Pendiente' for i in range(self.related_table.rowCount()))
        self.related_summary.setText(f'{self.related_table.rowCount()} materias relacionadas | {reviewed} revisadas | {self.related_table.rowCount()-reviewed} pendientes')
        self.tabs.setCurrentIndex(1)
    def review_group(self,checked=False,person=None,sources=None):
        if person is None:person=self.selected()
        if person is None:return
        if sources is None:
            selected=sorted({x.row() for x in self.related_table.selectedIndexes()})
            sources=[(int(self.related_table.item(i,0).text()),self.related_table.item(i,1).text(),self.related_table.item(i,2).text(),int(self.related_table.item(i,3).text()),False) for i in selected]
        if not sources:return self.error('Seleccionar materias de la tabla.')
        p=self.db.execute("SELECT * FROM candidates WHERE id=? AND kind='100' AND target IS NULL AND status<>'Descartado'",(person,)).fetchone()
        if not p:return self.error('Seleccionar una persona válida.')
        dlg=QDialog(self);dlg.setWindowTitle('Revisión masiva de materias — MARC21');dlg.resize(1160,730)
        l=QVBoxLayout(dlg);l.addWidget(QLabel(display(p['heading'])))
        info=QLabel('Verificar identidad, texto y tipo de subdivisión en cada fila. Las coincidencias son sugerencias. No se modifica Koha.');info.setWordWrap(True);l.addWidget(info)
        controls=QHBoxLayout();l.addLayout(controls)
        allbox=QCheckBox('Seleccionar todas');controls.addWidget(allbox)
        count=QLabel();controls.addWidget(count,1)
        bulk=QComboBox();bulk.addItem('Asignar tipo…','')
        for k,v in SUBDIVISION_LABELS.items():bulk.addItem(chr(36)+k+' — '+v,k)
        controls.addWidget(bulk);apply=QPushButton('Aplicar a marcadas');controls.addWidget(apply)
        table=QTableWidget(0,7);table.setHorizontalHeaderLabels(['Incluir','ID','Materia original','Usos','Tipo de subdivisión','Texto propuesto','Nota / fuente'])
        table.setWordWrap(True);table.horizontalHeader().setSectionResizeMode(2,QHeaderView.ResizeMode.Stretch);table.horizontalHeader().setSectionResizeMode(5,QHeaderView.ResizeMode.Stretch)
        for j,w in [(0,65),(1,65),(3,55),(4,170),(6,135)]:table.setColumnWidth(j,w)
        l.addWidget(table,3)
        preview=QPlainTextEdit();preview.setReadOnly(True);l.addWidget(QLabel('Vista previa MARC21 (variantes de campo por materia)'));l.addWidget(preview,2)
        entries=[]
        for mid,original,suffix,uses,ambiguous in sources:
            old=subject_decision(self.db,mid)
            # Existing multi-subdivision or other-target decisions require individual review to avoid loss.
            if old and (old['decision']!='personal' or old['person']!=person or len(json.loads(old['subdivisions']))!=1):
                continue
            i=table.rowCount();table.insertRow(i)
            check=QCheckBox();check.setChecked(not bool(old) and not ambiguous);table.setCellWidget(i,0,check)
            if ambiguous:original='[AMBIGUA: verificar identidad] '+original
            for j,v in [(1,str(mid)),(2,original),(3,str(uses))]:
                cell=QTableWidgetItem(v);cell.setFlags(cell.flags() & ~Qt.ItemFlag.ItemIsEditable);cell.setToolTip(v);table.setItem(i,j,cell)
            code=QComboBox();code.addItem('Elegir tipo…','')
            for k,v in SUBDIVISION_LABELS.items():code.addItem('$'+k+' — '+v,k)
            val=QLineEdit(suggested_text(suffix))
            note=QLineEdit()
            if old:
                c,v=json.loads(old['subdivisions'])[0];code.setCurrentIndex(code.findData(c));val.setText(v);note.setText(old['note'])
            table.setCellWidget(i,4,code);table.setCellWidget(i,5,val);table.setCellWidget(i,6,note)
            entries.append((mid,uses,check,code,val,note))
        if not entries:return self.error('Las materias seleccionadas tienen decisiones previas complejas; revisarlas individualmente.')
        table.resizeRowsToContents()
        skipped=len(sources)-len(entries)
        if skipped:l.addWidget(QLabel(f'{skipped} materias con decisiones previas complejas omitidas; revisar individualmente.'))
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText('Guardar propuestas seleccionadas')
        buttons.accepted.connect(dlg.accept);buttons.rejected.connect(dlg.reject);l.addWidget(buttons)
        def update(*args):
            active=[e for e in entries if e[2].isChecked()]
            lines=[];ready=[]
            for mid,uses,ch,code,val,note in active:
                c=code.currentData();v=val.text().strip()
                if not c or not v:
                    lines.append(f'ID {mid}: elegir tipo y texto de subdivisión.');continue
                try:
                    lines.extend(f'ID {mid} | {line}' for line in preview_subject(self.db,mid,person,[[c,v]]));ready.append(mid)
                except Exception as ex:lines.append(str(ex))
            count.setText(f'{len(ready)} listas | {len(active)-len(ready)} incompletas | {sum(e[1] for e in active)} usos')
            count.ready=ready
            buttons.button(QDialogButtonBox.StandardButton.Save).setText(f'Guardar {len(ready)} propuestas válidas')
            preview.setPlainText('\n'.join(lines))
            buttons.button(QDialogButtonBox.StandardButton.Save).setEnabled(bool(ready))
        def toggle(checked):
            for e in entries:e[2].blockSignals(True);e[2].setChecked(checked);e[2].blockSignals(False)
            update()
        def apply_type():
            if not bulk.currentData():return
            for e in entries:
                if e[2].isChecked():e[3].setCurrentIndex(e[3].findData(bulk.currentData()))
            update()
        apply.clicked.connect(apply_type)
        allbox.toggled.connect(toggle)
        for mid,uses,ch,code,val,note in entries:
            ch.toggled.connect(update);code.currentIndexChanged.connect(update);val.textChanged.connect(update)
        allbox.blockSignals(True);allbox.setChecked(all(e[2].isChecked() for e in entries));allbox.blockSignals(False)
        update()
        if dlg.exec():
            try:
                batch=[(mid,[[code.currentData(),val.text().strip()]],note.text()) for mid,uses,ch,code,val,note in entries if ch.isChecked() and mid in count.ready]
                if len(batch)<sum(e[2].isChecked() for e in entries):
                    if QMessageBox.question(self,'Guardar parcialmente','Guardar solo las propuestas completas y dejar las demás pendientes?')!=QMessageBox.StandardButton.Yes:return
                n=save_subject_batch(self.db,person,batch)
                if self.selected()==person:self.find_related()
                QMessageBox.information(self,'SFI',f'{n} propuestas guardadas. Deshacer revierte el lote completo.')
            except Exception as e:self.error(e)
    def similar(self):
        id=self.selected()
        if id is None:return
        r=self.db.execute('SELECT * FROM candidates WHERE id=?',(id,)).fetchone()
        self.tabs.setCurrentWidget(self.variants)
        if compound_subject(r):
            hits=subject_suggestions(self.db,r)
            self.variants.setPlainText('No son variantes de autoridad. Usar Revisar materia.\n'+'\n'.join(f'ID {i} | {display(h)} | {sub} | {why}' for i,h,sub,why in hits))
            return
        base=norm(display(r['heading']))
        hits=[]
        for v in self.db.execute('SELECT * FROM candidates WHERE kind=? AND id<>? AND target IS NULL',(r['kind'],id)):
            if compound_subject(v):continue
            score=fuzz.ratio(base,norm(display(v['heading'])))
            if score>=78:hits.append((score,v['id'],display(v['heading'])))
        self.variants.setPlainText('Variantes sugeridas (no equivalencias confirmadas):\n'+'\n'.join(f'{i} | {s:.0f}% | {h}' for s,i,h in sorted(hits,reverse=True)[:100]))
    def review_subject(self):
        id=self.selected()
        if id is None:return
        r=self.db.execute('SELECT * FROM candidates WHERE id=?',(id,)).fetchone()
        if not compound_subject(r):return self.error('Seleccionar una materia compuesta del campo 650.')
        hits=subject_suggestions(self.db,r)
        old=subject_decision(self.db,id)
        dlg=QDialog(self);dlg.setWindowTitle('Revisión de materia compuesta');dlg.resize(760,480)
        l=QFormLayout(dlg)
        label=QLabel(display(r['original']));label.setWordWrap(True);l.addRow('Original',label)
        info=QLabel('Propuesta local: no modifica Koha ni fusiona la materia con una persona. Verificar la identidad y el tipo de subdivisión.');info.setWordWrap(True);l.addRow(info)
        decision=QComboBox();decision.addItems(['Persona + subdivisión (600)','Conservar como materia (150)']);l.addRow('Decisión',decision)
        suggestions=QComboBox();suggestions.addItem('Elegir manualmente',None)
        for p,h,sub,why in hits:suggestions.addItem(f'{p} | {display(h)} | {sub} | {why}',(p,sub))
        l.addRow('Posibles coincidencias',suggestions)
        person=QSpinBox();person.setRange(0,2147483647);l.addRow('ID candidato personal',person)
        subs=QPlainTextEdit();subs.setPlaceholderText('Una subdivisión por línea: x Prosa, v Biografía, y 1976-1982, z Argentina');l.addRow('Subdivisiones (código y texto)',subs)
        note=QLineEdit();l.addRow('Nota / fuente',note)
        def pick(*args):
            value=suggestions.currentData()
            if value:person.setValue(value[0]);subs.setPlainText('x '+value[1])
        suggestions.currentIndexChanged.connect(pick)
        if old:
            decision.setCurrentIndex(0 if old['decision']=='personal' else 1)
            person.setValue(old['person'] or 0)
            subs.setPlainText('\n'.join(c+' '+v for c,v in json.loads(old['subdivisions'])))
            note.setText(old['note'])
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dlg.accept);buttons.rejected.connect(dlg.reject);l.addRow(buttons)
        if dlg.exec():
            try:
                parts=[line.strip().split(maxsplit=1) for line in subs.toPlainText().splitlines() if line.strip()] if decision.currentIndex()==0 else []
                if any(len(x)!=2 for x in parts):raise ValueError('Cada línea necesita código y texto.')
                save_subject_review(self.db,id,'personal' if decision.currentIndex()==0 else 'tematica',person.value(),parts,note.text())
                self.refresh()
            except Exception as e:self.error(e)
    def export_subjects(self):
        if not self.db:return
        p,_=QFileDialog.getSaveFileName(self,'Exportar propuestas (revisión, no importación)','propuestas_600.csv','CSV (*.csv)')
        if p:
            try:n=export_subject_proposals(self.db,p);QMessageBox.information(self,'SFI',f'{n} ocurrencias exportadas para revisión.')
            except Exception as e:self.error(e)
    def merge(self):
        id=self.selected()
        if id is None:return
        target,ok=QInputDialog.getInt(self,'Fusion manual','ID de autoridad destino (verificar identidad)',1,1)
        if not ok:return
        if QMessageBox.question(self,'Confirmar','Fusionar solo si representan la misma identidad?')!=QMessageBox.StandardButton.Yes:return
        try:
            r=self.db.execute('SELECT * FROM candidates WHERE id=?',(id,)).fetchone()
            edit(self.db,id,r['heading'],'Fusionado',r['note'],target);self.refresh()
        except Exception as e:self.error(e)
    def undo(self):
        if self.db:undo(self.db);self.refresh()
    def csv(self):
        if not self.db:return
        p,_=QFileDialog.getSaveFileName(self,'Exportar auditoria','autoridades.csv','CSV (*.csv)')
        if p:
            try:export_csv(self.db,p);self.statusBar().showMessage('CSV exportado')
            except Exception as e:self.error(e)
    def marc(self):
        if not self.db:return
        if QMessageBox.question(self,'Exportacion de prueba','Exportar aprobados para ensayo, no importar directamente en produccion?')!=QMessageBox.StandardButton.Yes:return
        p,_=QFileDialog.getSaveFileName(self,'Exportar autoridades','autoridades.xml','XML (*.xml);;ISO 2709 (*.mrc)')
        if p:
            try: n=export_marc(self.db,p); QMessageBox.information(self,'SFI',f'{n} autoridades exportadas')
            except Exception as e:self.error(e)
    def authority_report(self):
        if not self.db:return self.error('Abrir un proyecto primero.')
        source, _ = QFileDialog.getOpenFileName(self, 'Autoridades de referencia', '', 'MARC (*.xml *.marcxml *.mrc *.iso *.marc)')
        if source:
            self.comparison_report('cotejo_autoridades.csv', compare_authorities, source)

    def title_report(self):
        if not self.db:return self.error('Abrir un proyecto primero.')
        kind, ok = QInputDialog.getItem(self, 'Cotejo de títulos', 'Comparar menciones de', ['Series', 'Analiticas'], 0, False)
        if ok:
            self.comparison_report('cotejo_titulos.csv', compare_titles, kind)

    def comparison_report(self, filename, compare, source):
        path, _ = QFileDialog.getSaveFileName(self, 'Guardar informe de coincidencias textuales', filename, 'CSV (*.csv)')
        if path:
            try:
                count = compare(self.db, source, path)
                self.statusBar().showMessage(f'{count:,} entradas cotejadas. Informe guardado.')
            except Exception as exc:
                self.error(exc)

    def backup(self):
        if not self.db:return
        p,_=QFileDialog.getSaveFileName(self,'Copia SQLite','respaldo.sqlite','SQLite (*.sqlite)')
        if p:
            if Path(p).exists():return self.error('Elegir un archivo nuevo')
            try:
                with closing(sqlite3.connect(p)) as dest:
                    self.db.backup(dest)
            except sqlite3.Error as exc:
                return self.error(exc)
            self.statusBar().showMessage('Copia creada')
    def closeEvent(self,e):
        if self.worker and self.worker.isRunning():e.ignore();return
        if self.db:self.db.close()
        e.accept()
if __name__=='__main__':
    app=QApplication(sys.argv)
    if '--verificar-paquete' in sys.argv:
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            settings=QSettings(str(Path(tmp)/'test.ini'), QSettings.Format.IniFormat)
            w=Window(settings); w.attach(str(Path(tmp)/'prueba.sqlite')); w.show(); app.processEvents()
            from series_ui import SeriesDialog, HeadingDialog
            series = SeriesDialog(w.db, w.path, w)
            editor = HeadingDialog([['a','Serie ficticia']], series)
            editor.confirm()
            series.close()
            results = diagnostics(w.path)
            results = list(results) + [('Editor de series', editor.heading == [['a','Serie ficticia']], 'Validación visual de encabezamiento')]
            ok=w.db is not None and all(result[1] for result in results)
            if not ok:
                errors = '\n'.join(f'{name}: {detail}' for name, passed, detail in results if not passed)
                Path(sys.executable).with_name('diagnostico-paquete.txt').write_text(errors, encoding='utf-8')
            w.close()
        sys.exit(0 if ok else 1)
    w=Window();w.show();sys.exit(app.exec())
