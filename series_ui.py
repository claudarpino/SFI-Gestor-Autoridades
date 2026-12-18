"""Interfaz de revisión local de series; no escribe en Koha."""
import json
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QLineEdit,
    QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView,
    QFileDialog, QMessageBox, QPlainTextEdit, QComboBox, QDialogButtonBox
)
from contextlib import closing
from series_import import import_report, key
from series_decisions import inventory, initialize, current, apply, undo, validate_heading, group_id
from series_group import proposals as group_proposals
from series_normalize import suggest
from series_export import export_authorities, export_links


class HeadingDialog(QDialog):
    def __init__(self, initial, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Editar encabezamiento de serie — 130')
        self.resize(850,450)
        self.heading=None
        layout=QVBoxLayout(self)
        layout.addWidget(QLabel('Conservar el título y agregar únicamente subcampos verificados.'))
        self.table=QTableWidget(0,2)
        self.table.setHorizontalHeaderLabels(['Subcampo MARC','Contenido'])
        self.table.horizontalHeader().setSectionResizeMode(1,QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table)
        for code,value in initial:
            self.add(code,value)
        bar=QHBoxLayout()
        layout.addLayout(bar)
        for title,fn in [('Agregar subcampo',lambda:self.add('p','')),('Quitar fila',self.remove)]:
            b=QPushButton(title)
            b.clicked.connect(fn)
            bar.addWidget(b)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.confirm)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def add(self,code,value):
        i=self.table.rowCount()
        self.table.insertRow(i)
        combo=QComboBox()
        for c,label in [('a','Título'),('n','Número de parte'),('p','Nombre de parte'),('d','Fecha'),('f','Fecha de obra'),('g','Información adicional'),('k','Forma'),('l','Idioma'),('m','Medio de ejecución'),('o','Arreglo'),('r','Tonalidad'),('s','Versión')]:
            combo.addItem(chr(36)+c+' — '+label,c)
        combo.setCurrentIndex(combo.findData(code))
        self.table.setCellWidget(i,0,combo)
        self.table.setItem(i,1,QTableWidgetItem(value))

    def remove(self):
        row=self.table.currentRow()
        if row>=0:
            self.table.removeRow(row)

    def confirm(self):
        heading=[[self.table.cellWidget(i,0).currentData(),self.table.item(i,1).text().strip()] for i in range(self.table.rowCount())]
        try:
            validate_heading(heading)
        except ValueError as exc:
            QMessageBox.warning(self,'Encabezamiento',str(exc))
            return
        self.heading=heading
        self.accept()


class ImportWorker(QThread):
    progress=Signal(int)
    result=Signal(str)
    def __init__(self,path,source,parent=None):
        super().__init__(parent)
        self.path,self.source=path,source
    def run(self):
        from core import connect
        try:
            with closing(connect(self.path)) as db:
                stats=import_report(db,self.source,self.progress.emit)
            self.result.emit('Importación correcta: '+str(stats))
        except Exception as exc:
            self.result.emit('Error: '+str(exc))


class SeriesDialog(QDialog):
    def __init__(self,db,path,parent=None):
        super().__init__(parent)
        self.db,self.path=db,path
        self.worker=None
        self.groups={}
        self.visible=[]
        self.offset=0
        self.setWindowTitle('SFI — Series y subseries')
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint)
        self.resize(1200,800)
        layout=QVBoxLayout(self)
        self.summary=QLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        bar=QHBoxLayout()
        layout.addLayout(bar)
        self.search=QLineEdit()
        self.search.setPlaceholderText('Buscar serie o editorial')
        bar.addWidget(self.search,1)
        self.status=QComboBox()
        self.status.addItems(['Todos','Pendiente','Aprobada','Fusionada','Rechazada'])
        bar.addWidget(self.status)
        self.table=QTableWidget(0,4)
        self.table.setHorizontalHeaderLabels(['Serie original','Editorial / contexto','Apariciones','Estado'])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(0,QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1,QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table,3)
        self.detail=QPlainTextEdit()
        self.detail.setReadOnly(True)
        layout.addWidget(self.detail,2)
        self.actions=[]
        for entries in [
            [('Importar CSV Koha',self.load),('Anterior',lambda:self.page(-1)),('Siguiente',lambda:self.page(1)),('Ver registros',self.records),('Propuestas',self.proposals)],
            [('Editar / aprobar',self.edit),('Aprobar selección',self.approve),('Rechazar',self.reject_selected),('Fusionar selección',self.merge),('Deshacer lote',self.reverse)],
            [('Autoridades MARCXML',lambda:self.export(False)),('Vinculaciones 830 CSV',lambda:self.export(True)),('Cerrar',self.accept)]
        ]:
            row=QHBoxLayout()
            layout.addLayout(row)
            for title,fn in entries:
                button=QPushButton(title)
                button.clicked.connect(fn)
                row.addWidget(button)
                self.actions.append(button)
        self.search.textChanged.connect(self.reset)
        self.status.currentIndexChanged.connect(self.reset)
        self.table.itemSelectionChanged.connect(self.show_detail)
        self.reload()

    def error(self,exc):
        QMessageBox.warning(self,'Series',str(exc))

    def reload(self):
        self.groups={}
        self.decisions={}
        if self.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='series_mentions'").fetchone():
            with self.db:
                initialize(self.db)
            self.groups=inventory(self.db)
            self.decisions={r[0]:list(r) for r in self.db.execute('SELECT gid,group_key,status,heading,target,note,revision FROM series_decisions')}
        self.reset()

    def reset(self,*args):
        self.offset=0
        self.render()

    def state(self,gid):
        row=self.decisions.get(gid)
        return row[2] if row else 'pending'

    def render(self):
        labels={'pending':'Pendiente','approved':'Aprobada','merged':'Fusionada','rejected':'Rechazada'}
        query=key(self.search.text())
        matches=[]
        for gid,(group,rows) in self.groups.items():
            publisher=' / '.join(group[0]) if len(group[0])==1 else 'Editorial sin resolver'
            title=rows[0][2]
            label=labels[self.state(gid)]
            if query not in key(title+' '+publisher) or self.status.currentText() not in ('Todos',label):
                continue
            matches.append((gid,title,publisher,len(rows),label))
        matches.sort(key=lambda r:(key(r[1]),r[0]))
        self.offset=min(self.offset,max(0,(len(matches)-1)//200*200))
        self.visible=matches[self.offset:self.offset+200]
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        for i,(_,title,publisher,count,label) in enumerate(self.visible):
            self.table.insertRow(i)
            for j,v in enumerate((title,publisher,count,label)):
                self.table.setItem(i,j,QTableWidgetItem(str(v)))
        self.summary.setText(f'{len(self.groups):,} grupos | {len(matches):,} coincidencias | {self.offset+1 if matches else 0}–{self.offset+len(self.visible)}')
        self.table.blockSignals(False)
        self.detail.clear()

    def page(self,direction):
        self.offset=max(0,self.offset+direction*200)
        self.render()

    def selected(self):
        return [self.visible[i.row()][0] for i in self.table.selectionModel().selectedRows()]

    def one(self):
        gids=self.selected()
        if len(gids)!=1:
            raise ValueError('Seleccionar exactamente un grupo')
        return gids[0]

    def show_detail(self):
        gids=self.selected()
        if len(gids)!=1:
            self.detail.setPlainText(f'{len(gids)} grupos seleccionados')
            return
        gid=gids[0]
        group,rows=self.groups[gid]
        original=self.db.execute('SELECT original FROM series_mentions WHERE bib=? AND ordinal=?',rows[0][:2]).fetchone()[0]
        self.detail.setPlainText(json.dumps(json.loads(original),ensure_ascii=False,indent=2)+'\n'+str(self.decisions.get(gid) or 'Pendiente'))

    def records(self):
        try:
            gid=self.one()
            dialog=QDialog(self)
            dialog.setWindowTitle('Registros asociados — series')
            dialog.resize(1100,720)
            layout=QVBoxLayout(dialog)
            table=QTableWidget(0,4)
            table.setHorizontalHeaderLabels(['ID bibliográfico','Campo','Título original','Numeración'])
            table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            table.horizontalHeader().setSectionResizeMode(2,QHeaderView.ResizeMode.Stretch)
            layout.addWidget(table)
            for bib,ordinal,title in self.groups[gid][1]:
                raw=json.loads(self.db.execute('SELECT original FROM series_mentions WHERE bib=? AND ordinal=?',(bib,ordinal)).fetchone()[0])
                i=table.rowCount()
                table.insertRow(i)
                for j,v in enumerate((bib,raw['tag'],title,' / '.join(raw['numbers']))):
                    table.setItem(i,j,QTableWidgetItem(v))
            dialog.exec()
        except Exception as exc:
            self.error(exc)

    def change(self,gid,status,heading=None,target=None):
        old=self.decisions.get(gid)
        return dict(gid=gid,revision=old[6] if old else None,status=status,
                    heading=heading or [],target=target,note=old[5] if old else '')

    def commit(self,changes):
        try:
            if not changes:
                raise ValueError('Seleccionar grupos')
            if QMessageBox.question(self,'Confirmar',f'Aplicar {len(changes)} decisiones locales?')!=QMessageBox.StandardButton.Yes:
                return
            apply(self.db,changes)
            self.reload()
        except Exception as exc:
            self.error(exc)

    def default_heading(self,gid):
        group,rows=self.groups[gid]
        old=self.decisions.get(gid)
        if old and old[2]=='approved':
            return json.loads(old[3])
        if group[1]!='490' or group[4] or group[5] or len(group[0])!=1:
            raise ValueError('Grupo complejo: usar Editar / aprobar')
        return [['a',rows[0][2]]]

    def approve(self):
        try:
            self.commit([self.change(g,'approved',self.default_heading(g)) for g in self.selected() if self.state(g)=='pending'])
        except Exception as exc:
            self.error(exc)

    def edit(self):
        try:
            gid=self.one()
            group,rows=self.groups[gid]
            old=self.decisions.get(gid)
            raw=json.loads(self.db.execute('SELECT original FROM series_mentions WHERE bib=? AND ordinal=?',rows[0][:2]).fetchone()[0])
            initial=json.loads(old[3]) if old and old[2]=='approved' else [['a',rows[0][2]]]+raw['parts']
            dialog=HeadingDialog(initial,self)
            if dialog.exec()==QDialog.DialogCode.Accepted:
                self.commit([self.change(gid,'approved',dialog.heading)])
        except Exception as exc:
            self.error(exc)

    def merge(self):
        try:
            gids=self.selected()
            targets=[g for g in gids if self.state(g)=='approved']
            if len(targets)!=1 or len(gids)<2:
                raise ValueError('Seleccionar una autoridad aprobada y una o más variantes')
            target=targets[0]
            self.commit([self.change(g,'merged',target=target) for g in gids if g!=target])
        except Exception as exc:
            self.error(exc)

    def reverse(self):
        try:
            if QMessageBox.question(self,'Deshacer','Revertir el último lote de series?')==QMessageBox.StandardButton.Yes:
                undo(self.db)
                self.reload()
        except Exception as exc:
            self.error(exc)

    def proposals(self):
        try:
            if not self.groups:
                raise ValueError('Importar el informe 58 primero')
            results=suggest(self.db)
            _,_,variants,parents=group_proposals(self.db)
            for group,forms in variants:
                results.append(dict(kind='forms',source=group,proposed_title=' / '.join(forms),reason='Formas originales del mismo grupo'))
            for parent,child,suffix in parents:
                results.append(dict(kind='subseries',source=child,target=parent,reason='Posible subserie: '+suffix))
            dialog=QDialog(self)
            dialog.setWindowTitle('Comparador de propuestas')
            dialog.resize(1150,720)
            layout=QVBoxLayout(dialog)
            layout.addWidget(QLabel(f'{len(results)} propuestas. Comparar antes de aprobar; ninguna se aplica automáticamente.'))
            table=QTableWidget(0,5)
            table.setHorizontalHeaderLabels(['Serie original','Comparación / propuesta','Editorial','Similitud','Motivo'])
            table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
            for col in (0,1,4):
                table.horizontalHeader().setSectionResizeMode(col,QHeaderView.ResizeMode.Stretch)
            layout.addWidget(table)
            for i,row in enumerate(results):
                table.insertRow(i)
                group=row['source']
                target=row.get('target')
                left=self.groups[group_id(group)][1][0][2]
                right=self.groups[group_id(target)][1][0][2] if target else row.get('proposed_title','')
                values=(left,right,' / '.join(group[0]),f"{row['score']:.0%}" if 'score' in row else '—',row['reason'])
                for j,value in enumerate(values):
                    table.setItem(i,j,QTableWidgetItem(value))
            def inspect():
                i=table.currentRow()
                if i<0:
                    return
                item=results[i]
                panels=[]
                for group in (item['source'],item.get('target')):
                    if group is None:
                        continue
                    gid=group_id(group)
                    _,rows=self.groups[gid]
                    forms=sorted({title for _,_,title in rows})
                    panels.append('\\n'.join([f'Estado: {self.state(gid)}',f'Apariciones: {len(rows)}',*forms]))
                QMessageBox.information(dialog,'Comparación de formas originales','\\n\\n────────\\n\\n'.join(panels))
            table.cellDoubleClicked.connect(lambda *_:inspect())
            button=QPushButton('Ver formas y apariciones')
            button.clicked.connect(inspect)
            layout.addWidget(button)
            dialog.exec()
        except Exception as exc:
            self.error(exc)

    def load(self):
        path,_=QFileDialog.getOpenFileName(self,'Informe 58','','CSV (*.csv)')
        if not path:
            return
        self.worker=ImportWorker(self.path,path,self)
        for button in self.actions:
            button.setEnabled(False)
        self.worker.progress.connect(lambda n:self.summary.setText(f'Importando {n:,} registros'))
        self.worker.result.connect(self.import_done)
        self.worker.start()

    def import_done(self,message):
        self.worker.wait()
        for button in self.actions:
            button.setEnabled(True)
        self.reload()
        QMessageBox.information(self,'Importación',message)

    def reject(self):
        # QDialog.reject is also invoked by Escape; keep it separate from decisions.
        if self.worker and self.worker.isRunning():
            return
        super().reject()

    def reject_selected(self):
        self.commit([self.change(g,'rejected') for g in self.selected()])

    def closeEvent(self,event):
        if self.worker and self.worker.isRunning():
            event.ignore()
        else:
            super().closeEvent(event)

    def export(self,links):
        try:
            path,_=QFileDialog.getSaveFileName(self,'Exportar borrador de revisión','','CSV (*.csv)' if links else 'MARCXML (*.xml)')
            if path:
                n=(export_links if links else export_authorities)(self.db,path)
                QMessageBox.information(self,'Exportación',f'{n} registros de revisión. No importar directamente en Koha.')
        except Exception as exc:
            self.error(exc)
+c+' — '+label,c)
        combo.setCurrentIndex(combo.findData(code))
        self.table.setCellWidget(i,0,combo)
        self.table.setItem(i,1,QTableWidgetItem(value))

    def remove(self):
        row=self.table.currentRow()
        if row>=0:
            self.table.removeRow(row)

    def confirm(self):
        heading=[[self.table.cellWidget(i,0).currentData(),self.table.item(i,1).text().strip()] for i in range(self.table.rowCount())]
        try:
            validate_heading(heading)
        except ValueError as exc:
            QMessageBox.warning(self,'Encabezamiento',str(exc))
            return
        self.heading=heading
        self.accept()


class ImportWorker(QThread):
    progress=Signal(int)
    result=Signal(str)
    def __init__(self,path,source,parent=None):
        super().__init__(parent)
        self.path,self.source=path,source
    def run(self):
        from core import connect
        try:
            with closing(connect(self.path)) as db:
                stats=import_report(db,self.source,self.progress.emit)
            self.result.emit('Importación correcta: '+str(stats))
        except Exception as exc:
            self.result.emit('Error: '+str(exc))


class SeriesDialog(QDialog):
    def __init__(self,db,path,parent=None):
        super().__init__(parent)
        self.db,self.path=db,path
        self.worker=None
        self.groups={}
        self.visible=[]
        self.offset=0
        self.setWindowTitle('SFI — Series y subseries')
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint)
        self.resize(1200,800)
        layout=QVBoxLayout(self)
        self.summary=QLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        bar=QHBoxLayout()
        layout.addLayout(bar)
        self.search=QLineEdit()
        self.search.setPlaceholderText('Buscar serie o editorial')
        bar.addWidget(self.search,1)
        self.status=QComboBox()
        self.status.addItems(['Todos','Pendiente','Aprobada','Fusionada','Rechazada'])
        bar.addWidget(self.status)
        self.table=QTableWidget(0,4)
        self.table.setHorizontalHeaderLabels(['Serie original','Editorial / contexto','Apariciones','Estado'])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(0,QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1,QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table,3)
        self.detail=QPlainTextEdit()
        self.detail.setReadOnly(True)
        layout.addWidget(self.detail,2)
        self.actions=[]
        for entries in [
            [('Importar CSV Koha',self.load),('Anterior',lambda:self.page(-1)),('Siguiente',lambda:self.page(1)),('Ver registros',self.records),('Propuestas',self.proposals)],
            [('Editar / aprobar',self.edit),('Aprobar selección',self.approve),('Rechazar',self.reject_selected),('Fusionar selección',self.merge),('Deshacer lote',self.reverse)],
            [('Autoridades MARCXML',lambda:self.export(False)),('Vinculaciones 830 CSV',lambda:self.export(True)),('Cerrar',self.accept)]
        ]:
            row=QHBoxLayout()
            layout.addLayout(row)
            for title,fn in entries:
                button=QPushButton(title)
                button.clicked.connect(fn)
                row.addWidget(button)
                self.actions.append(button)
        self.search.textChanged.connect(self.reset)
        self.status.currentIndexChanged.connect(self.reset)
        self.table.itemSelectionChanged.connect(self.show_detail)
        self.reload()

    def error(self,exc):
        QMessageBox.warning(self,'Series',str(exc))

    def reload(self):
        self.groups={}
        self.decisions={}
        if self.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='series_mentions'").fetchone():
            with self.db:
                initialize(self.db)
            self.groups=inventory(self.db)
            self.decisions={r[0]:list(r) for r in self.db.execute('SELECT gid,group_key,status,heading,target,note,revision FROM series_decisions')}
        self.reset()

    def reset(self,*args):
        self.offset=0
        self.render()

    def state(self,gid):
        row=self.decisions.get(gid)
        return row[2] if row else 'pending'

    def render(self):
        labels={'pending':'Pendiente','approved':'Aprobada','merged':'Fusionada','rejected':'Rechazada'}
        query=key(self.search.text())
        matches=[]
        for gid,(group,rows) in self.groups.items():
            publisher=' / '.join(group[0]) if len(group[0])==1 else 'Editorial sin resolver'
            title=rows[0][2]
            label=labels[self.state(gid)]
            if query not in key(title+' '+publisher) or self.status.currentText() not in ('Todos',label):
                continue
            matches.append((gid,title,publisher,len(rows),label))
        matches.sort(key=lambda r:(key(r[1]),r[0]))
        self.offset=min(self.offset,max(0,(len(matches)-1)//200*200))
        self.visible=matches[self.offset:self.offset+200]
        self.table.setRowCount(0)
        for i,(_,title,publisher,count,label) in enumerate(self.visible):
            self.table.insertRow(i)
            for j,v in enumerate((title,publisher,count,label)):
                self.table.setItem(i,j,QTableWidgetItem(str(v)))
        self.summary.setText(f'{len(self.groups):,} grupos | {len(matches):,} coincidencias | {self.offset+1 if matches else 0}–{self.offset+len(self.visible)}')
        self.detail.clear()

    def page(self,direction):
        self.offset=max(0,self.offset+direction*200)
        self.render()

    def selected(self):
        return [self.visible[i.row()][0] for i in self.table.selectionModel().selectedRows()]

    def one(self):
        gids=self.selected()
        if len(gids)!=1:
            raise ValueError('Seleccionar exactamente un grupo')
        return gids[0]

    def show_detail(self):
        gids=self.selected()
        if len(gids)!=1:
            self.detail.setPlainText(f'{len(gids)} grupos seleccionados')
            return
        gid=gids[0]
        group,rows=self.groups[gid]
        original=self.db.execute('SELECT original FROM series_mentions WHERE bib=? AND ordinal=?',rows[0][:2]).fetchone()[0]
        self.detail.setPlainText(json.dumps(json.loads(original),ensure_ascii=False,indent=2)+'\n'+str(self.decisions.get(gid) or 'Pendiente'))

    def records(self):
        try:
            gid=self.one()
            dialog=QDialog(self)
            dialog.setWindowTitle('Registros asociados — series')
            dialog.resize(1100,720)
            layout=QVBoxLayout(dialog)
            table=QTableWidget(0,4)
            table.setHorizontalHeaderLabels(['ID bibliográfico','Campo','Título original','Numeración'])
            table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            table.horizontalHeader().setSectionResizeMode(2,QHeaderView.ResizeMode.Stretch)
            layout.addWidget(table)
            for bib,ordinal,title in self.groups[gid][1]:
                raw=json.loads(self.db.execute('SELECT original FROM series_mentions WHERE bib=? AND ordinal=?',(bib,ordinal)).fetchone()[0])
                i=table.rowCount()
                table.insertRow(i)
                for j,v in enumerate((bib,raw['tag'],title,' / '.join(raw['numbers']))):
                    table.setItem(i,j,QTableWidgetItem(v))
            dialog.exec()
        except Exception as exc:
            self.error(exc)

    def change(self,gid,status,heading=None,target=None):
        old=self.decisions.get(gid)
        return dict(gid=gid,revision=old[6] if old else None,status=status,
                    heading=heading or [],target=target,note=old[5] if old else '')

    def commit(self,changes):
        try:
            if not changes:
                raise ValueError('Seleccionar grupos')
            if QMessageBox.question(self,'Confirmar',f'Aplicar {len(changes)} decisiones locales?')!=QMessageBox.StandardButton.Yes:
                return
            apply(self.db,changes)
            self.reload()
        except Exception as exc:
            self.error(exc)

    def default_heading(self,gid):
        group,rows=self.groups[gid]
        old=self.decisions.get(gid)
        if old and old[2]=='approved':
            return json.loads(old[3])
        if group[1]!='490' or group[4] or group[5] or len(group[0])!=1:
            raise ValueError('Grupo complejo: usar Editar / aprobar')
        return [['a',rows[0][2]]]

    def approve(self):
        try:
            self.commit([self.change(g,'approved',self.default_heading(g)) for g in self.selected() if self.state(g)=='pending'])
        except Exception as exc:
            self.error(exc)

    def edit(self):
        try:
            gid=self.one()
            group,rows=self.groups[gid]
            old=self.decisions.get(gid)
            raw=json.loads(self.db.execute('SELECT original FROM series_mentions WHERE bib=? AND ordinal=?',rows[0][:2]).fetchone()[0])
            initial=json.loads(old[3]) if old and old[2]=='approved' else [['a',rows[0][2]]]+raw['parts']
            value,ok=QInputDialog.getMultiLineText(self,'Encabezamiento MARC','Editar pares JSON de subcampos; revisar identidad y calificadores',json.dumps(initial,ensure_ascii=False))
            if ok:
                self.commit([self.change(gid,'approved',json.loads(value))])
        except Exception as exc:
            self.error(exc)

    def merge(self):
        try:
            gids=self.selected()
            targets=[g for g in gids if self.state(g)=='approved']
            if len(targets)!=1 or len(gids)<2:
                raise ValueError('Seleccionar una autoridad aprobada y una o más variantes')
            target=targets[0]
            self.commit([self.change(g,'merged',target=target) for g in gids if g!=target])
        except Exception as exc:
            self.error(exc)

    def reverse(self):
        try:
            if QMessageBox.question(self,'Deshacer','Revertir el último lote de series?')==QMessageBox.StandardButton.Yes:
                undo(self.db)
                self.reload()
        except Exception as exc:
            self.error(exc)

    def proposals(self):
        try:
            results=suggest(self.db)
            lines=[]
            for row in results:
                source=row['source'][3]
                target=row.get('target')
                lines.append(f"{source} → {target[3] if target else row.get('proposed_title','')} | {row['reason']}")
            dialog=QDialog(self)
            dialog.resize(1000,650)
            layout=QVBoxLayout(dialog)
            layout.addWidget(QLabel(f'{len(lines)} propuestas para revisión manual'))
            view=QPlainTextEdit('\n'.join(lines))
            view.setReadOnly(True)
            layout.addWidget(view)
            dialog.exec()
        except Exception as exc:
            self.error(exc)

    def load(self):
        path,_=QFileDialog.getOpenFileName(self,'Informe 58','','CSV (*.csv)')
        if not path:
            return
        self.worker=ImportWorker(self.path,path,self)
        for button in self.actions:
            button.setEnabled(False)
        self.worker.progress.connect(lambda n:self.summary.setText(f'Importando {n:,} registros'))
        self.worker.result.connect(self.import_done)
        self.worker.start()

    def import_done(self,message):
        self.worker.wait()
        for button in self.actions:
            button.setEnabled(True)
        self.reload()
        QMessageBox.information(self,'Importación',message)

    def reject(self):
        # QDialog.reject is also invoked by Escape; keep it separate from decisions.
        if self.worker and self.worker.isRunning():
            return
        super().reject()

    def reject_selected(self):
        self.commit([self.change(g,'rejected') for g in self.selected()])

    def closeEvent(self,event):
        if self.worker and self.worker.isRunning():
            event.ignore()
        else:
            super().closeEvent(event)

    def export(self,links):
        try:
            path,_=QFileDialog.getSaveFileName(self,'Exportar borrador de revisión','','CSV (*.csv)' if links else 'MARCXML (*.xml)')
            if path:
                n=(export_links if links else export_authorities)(self.db,path)
                QMessageBox.information(self,'Exportación',f'{n} registros de revisión. No importar directamente en Koha.')
        except Exception as exc:
            self.error(exc)
