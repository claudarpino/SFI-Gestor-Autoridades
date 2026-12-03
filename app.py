import sys, os, sqlite3, json
from pathlib import Path
from PySide6.QtCore import Qt, QThread, Signal, QSettings
from PySide6.QtWidgets import *
from core import *
class Worker(QThread):
    progress=Signal(int); done=Signal(str)
    def __init__(self,db,path): super().__init__(); self.db=db; self.path=path
    def run(self):
        try:
            with connect(self.db) as d: n=import_catalog(d,self.path,self.progress.emit)
            self.done.emit('Importados '+str(n)+' registros')
        except Exception as e:self.done.emit('Error: '+str(e))
class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle('SFI — Gestor de Autoridades 0.1.1')
        self.resize(1240,800); self.db=None; self.path=None; self.offset=0; self.worker=None; self.extra=False
        self.settings=QSettings('SFI','Autoridades')
        root=QWidget(); self.setCentralWidget(root); layout=QHBoxLayout(root)
        side=QVBoxLayout(); layout.addLayout(side)
        self.nav=QListWidget(); self.nav.setFixedWidth(205)
        self.nav.addItems(['Inicio']+list(TYPES.values())+['Materias compuestas','Editoriales','Series','Analiticas','Auditoria'])
        side.addWidget(QLabel('SFI  |  Biblioteca Emilio Carilla')); side.addWidget(self.nav)
        for title,fn in [('Nuevo proyecto',self.new),('Abrir proyecto',self.open),('Importar catalogo',self.load),('Copia de seguridad',self.backup),('Tema claro / oscuro',self.theme)]:
            b=QPushButton(title); b.clicked.connect(fn); side.addWidget(b)
        main=QVBoxLayout(); layout.addLayout(main,1)
        self.summary=QLabel('Crear o abrir un proyecto SQLite'); self.summary.setWordWrap(True); main.addWidget(self.summary)
        filters=QHBoxLayout(); main.addLayout(filters)
        self.search=QLineEdit(); self.search.setPlaceholderText('Buscar encabezamiento, sin distinguir acentos'); filters.addWidget(self.search,1)
        self.status=QComboBox(); self.status.addItems(['Todos','Pendiente','Aprobado','Descartado','Fusionado']); filters.addWidget(self.status)
        self.table=QTableWidget(0,5); self.table.setHorizontalHeaderLabels(['ID','Tipo','Encabezamiento','Apariciones','Estado']); self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows); self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection); self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers); self.table.horizontalHeader().setSectionResizeMode(2,QHeaderView.ResizeMode.Stretch); main.addWidget(self.table,3)
        actions=QHBoxLayout(); main.addLayout(actions)
        for title,fn in [('Anterior',lambda:self.page(-1)),('Siguiente',lambda:self.page(1)),('Editar / validar',self.change),('Variantes',self.similar),('Registros',self.detail),('Revisar materia',self.review_subject),('Fusionar',self.merge),('Deshacer',self.undo),('CSV',self.csv),('MARC',self.marc)]:
            b=QPushButton(title); b.clicked.connect(fn); actions.addWidget(b)
        self.tabs=QTabWidget(); main.addWidget(self.tabs,2)
        self.details=QPlainTextEdit(); self.details.setReadOnly(True); self.tabs.addTab(self.details,'Registros asociados')
        self.variants=QPlainTextEdit(); self.variants.setReadOnly(True); self.tabs.addTab(self.variants,'Variantes y revisión')
        b=QPushButton('Exportar propuestas 600 (CSV)'); b.clicked.connect(self.export_subjects); main.addWidget(b)
        self.nav.currentRowChanged.connect(self.reset); self.search.textChanged.connect(self.reset); self.status.currentIndexChanged.connect(self.reset); self.table.itemSelectionChanged.connect(self.detail)
        self.nav.setCurrentRow(0); self.dark=False; self.theme()
        last=self.settings.value('project','')
        if last and Path(last).exists(): self.attach(last)
    def error(self,e): QMessageBox.warning(self,'SFI',str(e))
    def attach(self,p):
        if self.db:self.db.close()
        self.db=connect(p); self.path=p; self.settings.setValue('project',p); self.reset()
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
    def theme(self):
        self.dark=not self.dark
        bg,fg,panel=('#14232d','#ecf3f6','#203744') if self.dark else ('#eef3f7','#18333e','#ffffff')
        self.setStyleSheet(f'QWidget{{background:{bg};color:{fg};font-size:13px}} QPushButton{{background:#075467;color:white;padding:8px;border-radius:5px}} QLineEdit,QTableWidget,QPlainTextEdit,QComboBox,QListWidget{{background:{panel};color:{fg};padding:5px}} QHeaderView::section{{background:#075467;color:white;padding:6px}} QTableWidget::item:selected,QListWidget::item:selected{{background:#167e92;color:white}}')
    def reset(self,*args):self.offset=0; self.refresh()
    def page(self,n):self.offset=max(0,self.offset+n*200);self.refresh()
    def refresh(self):
        if not self.db:return
        d=self.db; nav=self.nav.currentItem().text() if self.nav.currentItem() else 'Inicio'
        n=d.execute('SELECT count(*) FROM records').fetchone()[0]
        stats=d.execute('SELECT status,count(*) FROM candidates GROUP BY status').fetchall()
        self.summary.setText(f'Proyecto: {Path(self.path).name}  |  Registros: {n:,}  |  '+'  |  '.join(f'{a}: {b:,}' for a,b in stats))
        self.table.setRowCount(0); self.details.clear(); self.variants.clear(); q=norm(self.search.text())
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
            rows=d.execute("""SELECT c.*, (SELECT count(*) FROM occurrences o WHERE o.candidate=c.id) n FROM candidates c WHERE (?='' OR kind=?) AND (?='Todos' OR status=?) AND instr(norm(heading),?)>0 AND (?=0 OR original LIKE '%-%' OR original LIKE '%–%' OR original LIKE '%—%') ORDER BY n DESC,id LIMIT 200 OFFSET ?""",(kind,kind,self.status.currentText(),self.status.currentText(),q,int(nav=='Materias compuestas'),self.offset))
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
    def detail(self):
        id=self.selected()
        if id is None:return
        r=self.db.execute('SELECT * FROM candidates WHERE id=?',(id,)).fetchone()
        rows=self.db.execute('SELECT r.bib,r.control,r.title,o.tag,o.field FROM occurrences o JOIN records r ON r.id=o.record WHERE candidate=? LIMIT 300',(id,))
        self.tabs.setCurrentIndex(0)
        self.variants.clear()
        self.details.setPlainText('Original: '+display(r['original'])+'\nNota: '+r['note']+'\n\n'+ '\n'.join(f"Koha {a} | 001 {b} | {c} | {e} {f}" for a,b,c,e,f in rows))
    def change(self):
        id=self.selected()
        if id is None:return
        r=self.db.execute('SELECT * FROM candidates WHERE id=?',(id,)).fetchone()
        if r['target'] is not None:return self.error('Deshacer fusion antes de editar')
        dlg=QDialog(self); dlg.setWindowTitle('Validar encabezamiento'); l=QFormLayout(dlg)
        h=QPlainTextEdit(json.dumps(unpack(r['heading']),ensure_ascii=False,indent=2)); l.addRow('Subcampos JSON',h)
        note=QLineEdit(r['note']); l.addRow('Fuente / nota',note)
        s=QComboBox(); s.addItems(['Pendiente','Aprobado','Descartado']); s.setCurrentText(r['status']);l.addRow('Estado',s)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel); buttons.accepted.connect(dlg.accept);buttons.rejected.connect(dlg.reject); l.addRow(buttons)
        if dlg.exec():
            try:edit(self.db,id,pack(json.loads(h.toPlainText())),s.currentText(),note.text());self.refresh()
            except Exception as e:self.error(e)
    def similar(self):
        id=self.selected()
        if id is None:return
        r=self.db.execute('SELECT * FROM candidates WHERE id=?',(id,)).fetchone()
        self.tabs.setCurrentIndex(1)
        if compound_subject(r):
            hits=subject_suggestions(self.db,r)
            self.variants.setPlainText('No son variantes de autoridad. Posibles personas y subdivisiones (verificar):\n'.replace(chr(10),'\\n') if False else 'No son variantes de autoridad. Usar Revisar materia.\\n'+'\\n'.join(f'ID {i} | {display(h)} | {sub} | {why}' for i,h,sub,why in hits))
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
    def backup(self):
        if not self.db:return
        p,_=QFileDialog.getSaveFileName(self,'Copia SQLite','respaldo.sqlite','SQLite (*.sqlite)')
        if p:
            if Path(p).exists():return self.error('Elegir un archivo nuevo')
            with sqlite3.connect(p) as dest:self.db.backup(dest)
            self.statusBar().showMessage('Copia creada')
    def closeEvent(self,e):
        if self.worker and self.worker.isRunning():e.ignore();return
        if self.db:self.db.close()
        e.accept()
if __name__=='__main__':
    app=QApplication(sys.argv); w=Window();w.show();sys.exit(app.exec())
