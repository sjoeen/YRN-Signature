"""Ion tools. Native lists keep their selection and use display-only ordering."""
import datetime
import hashlib
import re
import shlex
import uuid

from PyQt6 import sip
from PyQt6.QtCore import Qt, QTimer, QSize, QRectF, QPointF, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPainter, QPen, QPainterPath, QLinearGradient
from PyQt6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel,
    QLineEdit, QPlainTextEdit, QComboBox, QAbstractItemView, QListWidget,
    QListWidgetItem, QStyledItemDelegate, QStyle, QSizePolicy, QDialog,
    QMenu, QInputDialog, QStackedWidget, QMessageBox,
)

OFF = Qt.ScrollBarPolicy.ScrollBarAlwaysOff
USER = Qt.ItemDataRole.UserRole
ALIGN = Qt.AlignmentFlag
K = Qt.Key
CTRL = Qt.KeyboardModifier.ControlModifier
TINT = ('#c9afff', '#9fe3d0', '#9ac9ff', '#eab0e9', '#f4c594')


def size_text(v):
    if v is None:
        return '—'
    for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
        if v < 1024 or unit == 'TB':
            return (str(int(v)) if unit == 'B' else f'{v:.1f}') + ' ' + unit
        v /= 1024


def day(v):
    try:
        return datetime.datetime.fromtimestamp(v).strftime('%d %b %Y') if v else ''
    except (ValueError, OverflowError, OSError, TypeError):
        return ''


def label(text=''):
    w = QLabel(text)
    w.setTextFormat(Qt.TextFormat.PlainText)
    w.setObjectName('quiet')
    w.setMinimumWidth(0)
    w.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    w.setToolTip(text)
    return w


def button(text, action, tip='', width=0):
    w = QPushButton(text)
    w.setAccessibleName(tip or text)
    w.setToolTip(tip or text)
    w.setCursor(Qt.CursorShape.PointingHandCursor)
    w.setAutoDefault(False)
    w.setFixedHeight(29)
    if width:
        w.setFixedWidth(width)
    w.setStyleSheet('QPushButton{padding:0 4px;border-radius:8px;background:#312947;color:#e9ddff;}'
                    'QPushButton:hover,QPushButton:focus{background:#554278;}'
                    'QPushButton:pressed{background:#714da5;}QPushButton:disabled{color:#92849f;}')
    w.clicked.connect(lambda checked=False: action())
    return w


def line(placeholder, text=''):
    w = QLineEdit(text)
    w.setMinimumWidth(0)
    w.setFixedHeight(29)
    w.setClearButtonEnabled(True)
    w.setPlaceholderText(placeholder)
    w.setStyleSheet('QLineEdit {padding:1px 7px;font-size:13px;}')
    w.setAccessibleName(placeholder)
    w.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
    return w


def dropdown(options, tip):
    c = QComboBox()
    c.addItems(options)
    c.setToolTip(tip)
    c.setAccessibleName(tip)
    c.setFixedHeight(29)
    c.setMinimumWidth(0)
    c.setStyleSheet('QComboBox {padding:1px 6px;font-size:13px;}')
    c.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
    return c


def plain(text='', readonly=True):
    p = QPlainTextEdit()
    p.setMinimumSize(0, 0)
    p.setReadOnly(readonly)
    p.setPlainText(text)
    p.setHorizontalScrollBarPolicy(OFF)
    p.setVerticalScrollBarPolicy(OFF)
    p.setStyleSheet('QPlainTextEdit{background:#1c172a;border:1px solid #382e4c;border-radius:9px;padding:5px;color:#ded3ef;}')
    return p


def row(*children):
    layout = QHBoxLayout()
    layout.setSpacing(5)
    for c in children:
        if c is None:
            layout.addStretch()
        elif isinstance(c, tuple):
            layout.addWidget(c[0], c[1])
        else:
            layout.addWidget(c)
    return layout


def sheet(parent, title, height=300):
    w = QDialog(parent)
    w.setWindowTitle(title)
    w.resize(465, height)
    w.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    body = QVBoxLayout(w)
    body.setContentsMargins(14, 14, 14, 14)
    body.setSpacing(9)
    return w, body


def menu_at(anchor, choices):
    menu = QMenu(anchor)
    menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    for text, action in choices:
        if not text:
            menu.addSeparator()
        else:
            act = menu.addAction(text)
            act.setEnabled(action is not None)
            if action is not None:
                act.triggered.connect(lambda checked=False, fn=action: fn())
    menu.popup(anchor.mapToGlobal(anchor.rect().bottomLeft()))


class RowPainter(QStyledItemDelegate):
    def sizeHint(self, option, idx):
        return QSize(90, 46)

    def paint(self, painter, option, idx):
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = option.rect.adjusted(0, 1, -1, -1)
        painter.setClipRect(r)
        selected = option.state & QStyle.StateFlag.State_Selected
        hovered = option.state & QStyle.StateFlag.State_MouseOver
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor('#47355f' if selected else '#342b48' if hovered else '#241e34'))
        painter.drawRoundedRect(r, 9, 9)
        badge, title, sub, color = idx.data(USER + 1)
        tint = QColor(color)
        tint.setAlpha(36)
        painter.setBrush(tint)
        painter.drawRoundedRect(r.adjusted(7, 7, 37 - r.width(), -7), 8, 8)
        f = QFont(option.font)
        f.setPixelSize(12)
        f.setWeight(QFont.Weight.DemiBold)
        painter.setFont(f)
        painter.setPen(QColor(color))
        if badge == 'folder':
            x,y = r.x()+13, r.center().y()-6
            painter.setBrush(QColor(color))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(QRectF(x,y,9,6),2,2)
            painter.drawRoundedRect(QRectF(x,y+2,18,12),2,2)
            painter.setBrush(QColor('#dfd0ff'))
            painter.drawRoundedRect(QRectF(x,y+5,18,9),2,2)
        elif badge=='repo':
            x,y = r.x()+22, r.center().y()
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(color),1.4))
            painter.drawLine(x-4,y-5,x-4,y+5)
            painter.drawLine(x-4,y+2,x+4,y-3)
            for a,b in ((x-4,y-7),(x-4,y+7),(x+5,y-5)):
                painter.drawEllipse(QPointF(a,b),2,2)
        else:
            painter.drawText(r.adjusted(7, 7, 37 - r.width(), -7), ALIGN.AlignCenter, badge)
        for text, sz, top, col, bold in [(title, 13, 4, '#f3edff', True), (sub, 11, 23, '#c4b6d8', False)]:
            f.setBold(bold)
            f.setPixelSize(sz)
            painter.setFont(f)
            painter.setPen(QColor(col))
            bounds = r.adjusted(45, top, -16, top + 17 - r.height())
            text = painter.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, max(0, bounds.width()))
            painter.drawText(bounds, ALIGN.AlignVCenter | ALIGN.AlignLeft, text)
        if selected or hovered:
            painter.setPen(QPen(QColor('#c4aedc'), 2))
            for dy in (-4, 0, 4):
                painter.drawPoint(r.right() - 8, r.center().y() + dy)
        painter.restore()


class Rows(QListWidget):
    ordered = pyqtSignal(list)
    go_up = pyqtSignal()
    invoke = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.setMinimumSize(0, 0)
        self.setVerticalScrollBarPolicy(OFF)
        self.setHorizontalScrollBarPolicy(OFF)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setItemDelegate(RowPainter(self))
        self.setStyleSheet('QListWidget{background:transparent;border:0;padding:0;}')
        self.setMouseTracking(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setDragDropOverwriteMode(False)
        self.model().rowsMoved.connect(self.commit_order)
        self.itemDoubleClicked.connect(lambda *_: self.invoke.emit())
        self.setAccessibleDescription('Enter opens. Drag or press Ctrl and an arrow key to reorder.')
        self.empty = label('Loading…')
        self.empty.setParent(self.viewport())
        self.empty.setAlignment(ALIGN.AlignCenter)
        self.empty.setWordWrap(True)
        self.empty.setStyleSheet('color:#baabce;background:transparent;')
        self.empty.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.empty.setGeometry(self.viewport().rect())

    def keyPressEvent(self, event):
        k = event.key()
        if k in (K.Key_Up, K.Key_Down) and event.modifiers() & CTRL:
            old = self.currentRow()
            new = old + (1 if k == K.Key_Down else -1)
            if old >= 0 and 0 <= new < self.count():
                self.model().moveRow(self.rootIndex(), old, self.rootIndex(), new + int(new > old))
                self.setCurrentRow(new)
        elif k in (K.Key_Return, K.Key_Enter):
            self.invoke.emit()
        elif k == K.Key_Backspace:
            self.go_up.emit()
        else:
            super().keyPressEvent(event)

    def commit_order(self, *_):
        self.ordered.emit([self.item(i).data(USER) for i in range(self.count())])

    def key(self):
        return self.currentItem().data(USER) if self.currentItem() else None

    def fill(self, rows, order=(), empty='No matches', first=False):
        selected = self.key()
        scroll = self.verticalScrollBar().value()
        pos = {key: i for i, key in enumerate(order)}
        self.blockSignals(True)
        self.clear()
        for key, badge, title, sub, color in sorted(rows, key=lambda r: pos.get(r[0], len(pos))):
            item = QListWidgetItem()
            item.setData(USER, key)
            item.setData(USER+1, (badge, title, sub, color))
            item.setData(Qt.ItemDataRole.AccessibleTextRole, title + ' ' + sub)
            item.setText(title)
            item.setToolTip(title + '\n' + sub)
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsDropEnabled)
            self.addItem(item)
            if key == selected:
                self.setCurrentItem(item)
        if self.currentItem() is None and first and self.count():
            self.setCurrentRow(0)
        self.blockSignals(False)
        self.verticalScrollBar().setValue(scroll if self.key() == selected else 0)
        self.empty.setText(empty)
        self.empty.setVisible(not self.count())


class Tool(QWidget):
    def __init__(self, name, api):
        super().__init__()
        self.name, self.api = name, api
        self.prefix = 'native.tools.' + name + '.'
        self.root = QVBoxLayout(self)
        self.root.setContentsMargins(7, 5, 7, 6)
        self.root.setSpacing(5)
        self.setMinimumSize(0, 0)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.rows = Rows()
        self.rows.setToolTip('Double-click to open · Drag or use Ctrl+↑/↓ to reorder')
        self.rows.setAccessibleName(name)
        self.rows.ordered.connect(self.remember)
        self.order_key = 'order'
        self.data = {}
        self.epochs = {}
        self.search = line('Search ' + name.lower())
        self.more = button('•••', self.menu, 'More actions', 36)

    def get(self, key, default):
        return self.api.get(self.prefix + key, default)

    def put(self, key, value):
        self.api.set(self.prefix + key, value)

    def remember(self, keys):
        prior = self.get(self.order_key, [])
        visible = set(keys)
        it = iter(keys)
        order = [next(it) if k in visible else k for k in dict.fromkeys(prior)]
        self.put(self.order_key, (order + list(it))[:1600])

    def selected(self):
        return self.data.get(self.rows.key())

    def rpc(self, method, args, done=None, failure=None, group=None):
        token = self.epochs.get(group, 0) + 1
        self.epochs[group] = token
        def callback(result, error):
            if sip.isdeleted(self) or (group and self.epochs[group] != token):
                return
            if error:
                (failure or self.api.toast)(str(error))
            elif done:
                done(result)
        self.api.rpc(method, args, callback)

    def copy(self, value):
        if value and value.strip():
            QApplication.clipboard().setText(value)
            self.api.toast('Copied to clipboard')

    def menu(self):
        self.api.settings(self.name)


class Files(Tool):
    def __init__(self, name, api):
        super().__init__(name, api)
        self.location = 'downloads' if name == 'Downloads' else 'home'
        self.parent_dir = self.location
        self.sort = self.get('sort', 'Newest' if name == 'Downloads' else 'Name')
        self.up = button('↑', self.parent_folder, 'Parent folder · Backspace', 29)
        self.path = button('Places', self.places, 'Places', 62)
        self.root.addLayout(row(self.up, self.path, (self.search, 1), self.more))
        self.siblings = Rows()
        self.siblings.setAccessibleName('Nearby folders')
        self.siblings.invoke.connect(lambda: self.go(self.siblings.key()) if self.siblings.key() else None)
        self.siblings.ordered.connect(lambda keys: self.put(self.ancestor_order(), keys))
        self.preview = plain()
        self.preview.setAccessibleName('File preview')
        self.root.addLayout(row((self.siblings, 2), (self.rows, 3), (self.preview, 3)), 1)
        self.status = label()
        self.open_btn = button('Open', self.open, width=54)
        self.root.addLayout(row((self.status, 1), self.open_btn))
        self.rows.currentRowChanged.connect(self.select)
        self.rows.invoke.connect(self.open)
        self.rows.go_up.connect(self.parent_folder)
        self.delay = QTimer(self)
        self.delay.setSingleShot(True)
        self.delay.setInterval(280)
        self.delay.timeout.connect(self.refresh)
        self.search.textEdited.connect(self.searching)
        self.search.returnPressed.connect(self.refresh)
        self.select()
        self.refresh()

    def searching(self):
        self.epochs['files'] = self.epochs.get('files', 0) + 1
        self.delay.start()

    def ancestor_order(self):
        return 'adjacent.' + hashlib.sha256(self.parent_dir.encode()).hexdigest()[:16]

    def resizeEvent(self, e):
        super().resizeEvent(e)
        wide = e.size().width() >= 490
        self.preview.setVisible(wide)
        self.siblings.setVisible(e.size().width() >= 725 and self.location != self.parent_dir)
        self.path.setFixedWidth(108 if wide else 57)
        self.search.setPlaceholderText('Search' if not wide else 'Search ' + self.name.lower())
        self.update_path()

    def update_path(self):
        name = re.split(r'[/\\]', self.location)[-1]
        if self.path.width()<90:
            name = 'Places'
        self.path.setText(self.path.fontMetrics().elidedText(name,Qt.TextElideMode.ElideRight,self.path.width()-11))

    def places(self):
        menu_at(self.path, [(p.title(), lambda p=p: self.go(p)) for p in ('home', 'downloads', 'documents', 'desktop')])

    def menu(self):
        obj = self.selected()
        menu_at(self.more, [('Refresh', self.refresh), ('Open current folder', lambda: self.rpc('showFolder', {'path': self.location})),
                ('Preview', self.detail if obj else None), ('Copy path', lambda: self.copy(obj['path'] if obj else self.location)),
                ('', None)] + [('Sort by ' + title, lambda t=title: self.sort_by(t)) for title in ('Name', 'Newest', 'Size')])

    def sort_by(self, sort):
        self.sort = sort
        self.put('sort', sort)
        self.put(self.order_key, [])
        self.draw()

    def go(self, path):
        self.search.clear()
        self.refresh(path)

    def parent_folder(self):
        self.go(self.location if self.search.text() else self.parent_dir)

    def refresh(self, path=None):
        self.delay.stop()
        path = path or self.location
        needle = self.search.text().strip()
        self.epochs['ancestor'] = self.epochs.get('ancestor', 0)+1
        self.rows.setEnabled(False)
        self.open_btn.setEnabled(False)
        self.status.setText('Loading…')
        def loaded(d):
            self.rows.setEnabled(True)
            self.location, self.parent_dir = d['path'], d['parent']
            self.up.setEnabled(self.location != self.parent_dir or bool(needle))
            self.update_path()
            self.path.setToolTip('Places · ' + self.location)
            self.order_key = 'order.' + hashlib.sha256(self.location.encode()).hexdigest()[:16]
            self.data = {v['path']: v for v in d['items']}
            self.draw()
            self.siblings.setVisible(self.width() >= 725 and self.location != self.parent_dir)
            self.siblings.fill([], empty='Loading…')
            if self.location != self.parent_dir:
                self.rpc('files', {'path': self.parent_dir}, lambda a: self.siblings.fill(
                    [(x['path'], 'folder', x['name'], 'Folder', TINT[0]) for x in a['items'] if x['dir']],
                    self.get(self.ancestor_order(), [])), lambda _: self.siblings.fill([], empty='Unavailable'), 'ancestor')
        def failed(err):
            self.rows.setEnabled(True)
            self.open_btn.setEnabled(bool(self.selected()))
            self.api.toast(err)
            self.status.setText('Folder unavailable')
            if not self.data:
                self.rows.fill([], empty='Choose another folder from Places')
        self.rpc('files', {'path': path, 'query': needle}, loaded, failed, 'files')

    def draw(self):
        key = {'Name':lambda x: x['name'].casefold(), 'Newest':lambda x:-x['modified'], 'Size':lambda x:-x['size']}[self.sort]
        items = sorted(self.data.values(), key=lambda x: (not x['dir'], key(x)))
        self.rows.fill([(x['path'], 'folder' if x['dir'] else x['name'].split('.')[-1][:2].upper(), x['name'],
                         ('Folder' if x['dir'] else size_text(x['size']))+'  ·  '+day(x['modified']),
                         TINT[0 if x['dir'] else 2]) for x in items], self.get(self.order_key, []),
                       'No matches' if self.search.text() else 'Empty folder')
        self.select()

    def select(self, *_):
        obj = self.selected()
        self.open_btn.setEnabled(bool(obj))
        self.status.setText(obj['name'] if obj else f'{len(self.data)} items  ·  '+re.split(r'[/\\]',self.location)[-1])
        self.status.setToolTip(obj['path'] if obj else self.location)
        self.preview.setPlainText(self.location if not obj else obj['path'])
        if obj and not obj['dir']:
            self.rpc('preview', {'path':obj['path']}, lambda text: self.preview.setPlainText(
                obj['name']+'\n'+size_text(obj['size'])+'  ·  '+day(obj['modified'])+'\n\n'+(text or obj['path']))
                if self.selected() is obj else None, group='preview')

    def detail(self):
        if not self.selected():
            return
        dlg, box = sheet(self, 'Preview')
        view = plain(self.preview.toPlainText())
        box.addWidget(view)
        def update():
            if not sip.isdeleted(view):
                view.setPlainText(self.preview.toPlainText())
        self.preview.textChanged.connect(update)
        dlg.finished.connect(lambda _:self.preview.textChanged.disconnect(update))
        dlg.open()

    def open(self):
        obj = self.selected()
        if obj:
            if obj['dir']:
                self.go(obj['path'])
            else:
                self.rpc('openFile', {'path':obj['path']})


class Library(Tool):
    def __init__(self, name, api):
        super().__init__(name, api)
        self.action = button('Copy', self.copy_item, width=67)
        self.status = label('Loading…')
        self.root.addLayout(row((self.search, 1), self.action, self.more))
        self.root.addWidget(self.rows, 1)
        self.root.addWidget(self.status)
        self.rows.invoke.connect(self.edit)
        self.rows.currentRowChanged.connect(self.selection)
        self.search.textChanged.connect(self.draw)
        self.rows.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.rows.customContextMenuRequested.connect(self.context)
        self.action.setEnabled(False)

    def context(self, pos):
        obj = self.rows.itemAt(pos)
        if obj:
            self.rows.setCurrentItem(obj)
            self.edit()

    def copy_item(self):
        if self.selected():
            self.copy(self.selected()['text'])

    def draw(self, *_):
        query = self.search.text().strip().casefold()
        shown = []
        for key, x in self.data.items():
            badge, title, meta, color = self.describe(x)
            if self.include(x) and query in (title+' '+meta+' '+x.get('search', '')).casefold():
                shown.append((key, badge, title, meta, color))
        self.rows.fill(shown, self.get(self.order_key, []), 'No matches' if query else self.empty, first=True)
        self.selection()

    def include(self, x):
        return True

    def selection(self, *_):
        self.action.setEnabled(bool(self.selected()))
        self.status.setText(self.info)
        self.status.setToolTip(self.info)

    def failure(self, err):
        self.info = 'Could not refresh · Retry in menu'
        if not self.data:
            self.rows.fill([], empty='Unavailable')
        self.selection()
        self.api.toast(err)


class Terminal(Library):
    def __init__(self, name, api):
        super().__init__(name, api)
        from terminal_native import TerminalSession
        # Keep the whole command library as a separate page. Its copy and edit
        # actions deliberately have no route to the terminal's input stream.
        self.library = QWidget()
        self.library.setLayout(self.root)
        self.root = QVBoxLayout(self)
        self.root.setContentsMargins(11, 3, 11, 12)
        self.root.setSpacing(3)
        self.actions = button('•••', self.shell_menu, 'Terminal actions and saved commands', 30)
        self.actions.setStyleSheet(
            'QPushButton{background:rgba(235,222,249,28);border:none;border-radius:14px;'
            'color:#f4defe;font-size:11px;padding:0;}'
            'QPushButton:hover,QPushButton:focus{background:#7554aa;border:1px solid #f4defe;}')
        self.root.addWidget(self.actions, 0, ALIGN.AlignRight)
        self.pages = QStackedWidget()
        self.pages.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.pages.addWidget(self.library)
        self.root.addWidget(self.pages, 1)
        self.session = TerminalSession(self.pages)
        self.session.closed.connect(self.shell_ended)
        self.back = button('Shell', self.open_shell, 'Return to the shell', 55)
        self.library.layout().itemAt(0).layout().insertWidget(0, self.back)
        self.back.setVisible(self.session.available())
        self.first_show = True
        self.empty = 'Add a command from the menu'
        self.info = 'Copy only  ·  Double-click to edit'
        defaults = [('Disk space','df -h','System'), ('Memory usage','free -h','System'),
                    ('Current folder','pwd','Files'), ('Show hidden files','ls -lah','Files'),
                    ('Working tree','git status --short','Git'), ('Recent commits','git log -5 --oneline','Git'),
                    ('Python version','python3 --version','Python'), ('Installed packages','python3 -m pip list','Python')]
        self.data = self.get('commands', {str(i):dict(name=n, text=t, group=g) for i,(n,t,g) in enumerate(defaults)})
        self.group = 'All'
        self.api.changed.connect(self.library_changed)
        self.draw()

    def mount_header(self, header):
        # Leave the entire body available for the PTY, including on small tiles.
        self.root.removeWidget(self.actions)
        bar = header.layout()
        bar.insertWidget(max(0, bar.count() - 2), self.actions)
        header.container.setStyleSheet(
            'QFrame#tile{border:1px solid rgba(242,222,255,77);border-radius:23px;'
            'background:qlineargradient(x1:0,y1:0,x2:1,y2:1,'
            'stop:0 rgba(86,65,111,186),stop:1 rgba(36,28,57,216));}')

    def showEvent(self, event):
        super().showEvent(event)
        if self.first_show:
            self.first_show = False
            if self.session.available():
                self.open_shell()

    def open_shell(self):
        if not self.session.running:
            try:
                view = self.session.open()
            except RuntimeError as exc:
                self.info = 'Shell unavailable  ·  Copy only'
                self.selection()
                self.api.toast(str(exc))
                return
            self.pages.addWidget(view)
            self.info = 'Copy only  ·  Double-click to edit'
            self.back.setToolTip('Return to the shell')
            self.back.setAccessibleName('Return to the shell')
            self.selection()
        self.pages.setCurrentWidget(self.session.view)
        self.setFocusProxy(self.session.view)
        self.session.focus()

    def shell_ended(self):
        self.info = 'Shell closed  ·  Copy only'
        self.selection()
        self.back.setToolTip('Start a new shell')
        self.back.setAccessibleName('Start a new shell')
        self.show_commands(focus=False)

    def show_commands(self, focus=True):
        self.pages.setCurrentWidget(self.library)
        self.setFocusProxy(self.search)
        if focus:
            self.search.setFocus()

    def external(self):
        if self.session.available():
            self.rpc('app', dict(name='Terminal', action='start'))

    def shell_menu(self):
        choices = []
        if self.pages.currentWidget() is self.library:
            choices.append(('Return to shell' if self.session.running else 'Start shell',
                            self.open_shell if self.session.available() else None))
        else:
            choices.extend([('Copy selection', self.session.copy),
                            ('Paste from clipboard', self.session.paste),
                            ('', None), ('Saved commands', self.show_commands)])
        menu_at(self.actions, choices + [('New command', lambda: self.edit(True)),
                                        ('Open external terminal', self.external if self.session.available() else None)])

    def library_changed(self,key):
        if key==self.prefix+'commands':
            self.data=dict(self.get('commands',{}))
            self.draw()

    def describe(self, x):
        return '›_', x['name'], x['text'].replace('\n', '  '), TINT[1]

    def include(self, x):
        return self.group == 'All' or x['group'] == self.group

    def menu(self):
        def category(g):
            self.group = g
            self.info = g + '  ·  Copy only'
            self.draw()
        menu_at(self.more, [('New command', lambda: self.edit(True)),
                            ('Edit selected', self.edit if self.selected() else None),
                            ('Open external terminal', self.external if self.session.available() else None),
                            ('', None)] + [('Show '+g, lambda x=g: category(x)) for g in ('All','Files','System','Git','Python','Custom')])

    def edit(self, new=False):
        key = uuid.uuid4().hex if new else self.rows.key()
        obj = {} if new else self.selected()
        if obj is None:
            return
        dlg, box = sheet(self, 'New command' if new else 'Command library')
        title, cmd = line('Name', obj.get('name','')), plain(obj.get('text',''), False)
        cmd.setAccessibleName('Command')
        cmd.setPlaceholderText('Save a command without running it.')
        box.addWidget(title)
        box.addWidget(cmd, 1)
        def finish(remove=False):
            self.data=dict(self.get('commands',self.data))
            if not new and self.data.get(key)!=obj:
                self.api.toast('This command changed. Reopen it to edit the latest version.')
                return
            if remove:
                if QMessageBox.question(dlg, 'Remove command', 'Remove this saved command?') != QMessageBox.StandardButton.Yes:
                    return
                self.data.pop(key, None)
            else:
                if not title.text().strip() or not cmd.toPlainText().strip():
                    self.api.toast('Enter a name and command')
                    return
                self.data[key] = dict(name=title.text().strip(), text=cmd.toPlainText(), group=obj.get('group','Custom'))
            self.put('commands', dict(self.data))
            self.group = 'All'
            self.search.clear()
            self.draw()
            for i in range(self.rows.count()):
                if self.rows.item(i).data(USER) == key:
                    self.rows.setCurrentRow(i)
                    break
            dlg.accept()
        actions = row(None, button('Copy', lambda:self.copy(cmd.toPlainText())), button('Save', finish))
        if not new:
            actions.insertWidget(0, button('Remove', lambda:finish(True)))
        box.addLayout(actions)
        dlg.open()


class Packages(Library):
    def __init__(self, name, api):
        super().__init__(name, api)
        self.empty = 'No packages found'
        self.info = 'Scanning…'
        self.changed = False
        self.action.setText('Details')
        self.refresh()

    def copy_item(self):
        self.edit()

    def menu(self):
        menu_at(self.more, [('Refresh', self.refresh),
                            ('All packages' if self.changed else 'Changes only', self.toggle)])

    def toggle(self):
        self.changed = not self.changed
        self.empty = 'No changes since last scan' if self.changed else 'No packages found'
        self.draw()

    def include(self, x):
        return not self.changed or bool(x['state'])

    def describe(self, x):
        state = x['state']
        return x['name'][:2].upper(), x['name']+'   '+x['version'], '  ·  '.join(filter(None,
            (state, day(x.get('date')), x['search']))), TINT[{'New':1, 'Changed':2, 'Removed':4}.get(state,0)]

    def refresh(self):
        def loaded(d):
            self.executable = d['executable']
            suffix = hashlib.sha256(self.executable.encode()).hexdigest()[:16]
            self.order_key = 'order.' + suffix
            key = 'previous.' + suffix
            prior = self.get(key, None)
            def to_map(items):
                return {re.sub('[-_.]+', '-', x['name'].lower()):x for x in items}
            old = to_map(prior or [])
            current = to_map(d['items'])
            self.data = {}
            for name,x in {**current,**{k:v for k,v in old.items() if k not in current}}.items():
                before = old.get(name)
                state = ''
                if name not in current:
                    state = 'Removed'
                elif before is None and prior is not None:
                    state = 'New'
                elif before and any(before.get(field) != x.get(field) for field in ('version', 'modules')):
                    state = 'Changed'
                self.data[name] = dict(x, state=state, before=before, search=', '.join(x.get('modules') or []))
            self.put(key, d['items'])
            self.info = f'{len(current)} packages  ·  ' + ('First scan' if prior is None else
                       str(sum(bool(x['state']) for x in self.data.values()))+' changes')
            self.draw()
        self.rpc('packages', {}, loaded, self.failure, 'scan')

    def edit(self):
        x = self.selected()
        if not x:
            return
        dlg, box = sheet(self, x['name']+'   '+x['version'], 240)
        desc = x['state'] + '  ' + day(x.get('date'))
        if x['state']=='Changed':
            desc += '  ·  Previous version ' + x['before']['version']
        view = plain(desc+'\n\nInterpreter\n'+self.executable+'\n\nImports\n'+(x['search'] or 'No module information'))
        box.addWidget(view, 1)
        actions = row(button('Copy name', lambda:self.copy(x['name'])), None)
        if x['state']!='Removed' and re.fullmatch(r'[a-zA-Z0-9][\w.-]*', x['name']):
            cmd = shlex.join([self.executable, '-m', 'pip', 'uninstall', x['name']])
            view.appendPlainText('\nCopy only · Review the interpreter first\n'+cmd)
            actions.addWidget(button('Copy uninstall command', lambda:self.copy(cmd)))
        box.addLayout(actions)
        dlg.open()


def git_command(action, path, slug, editor='code', visibility='private'):
    """Build a POSIX shell command, never execute it."""
    if not path.startswith(('~/', '/')) or any(ord(c)<32 for c in path+slug) or '..' in path.split('/') or not path.strip('~/'):
        return ''
    q = shlex.quote
    target = '"$HOME"/'+q(path[2:]) if path.startswith('~/') else q(path)
    safe = {'code','cursor','zed','nvim','pycharm'}
    prefix = 'git -C '+target+' '
    commands = {'Status':prefix+'status --short --branch', 'History':prefix+'log -10 --oneline',
                'Open editor': (editor if editor in safe else 'code')+' '+target,
                'Pull':prefix+'pull --ff-only', 'Commit tracked':prefix+'commit -a',
                'Push':prefix+'push', 'Check local changes':prefix+'status --short --ignored && '+prefix+'stash list && '+prefix+'branch -vv'}
    if action in commands:
        return commands[action]
    if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9-]*/[a-zA-Z0-9_.-]+', slug) or slug.split('/')[-1] in ('.','..'):
        return ''
    if action=='Clone':
        return 'git clone -- '+q('https://github.com/'+slug+'.git')+' '+target
    if action=='New repository':
        return 'gh repo create '+q(slug)+' --'+('public' if visibility=='public' else 'private')+' && git clone -- '+q('https://github.com/'+slug+'.git')+' '+target
    return ''


class GitHub(Library):
    def __init__(self, name, api):
        super().__init__(name, api)
        self.action.setText('Actions')
        self.empty = 'No projects yet. Use the menu to link a folder.'
        self.info = 'Finding repositories…'
        self.remote = []
        self.api.changed.connect(self.changed)
        self.refresh()

    def changed(self, key):
        if key == self.prefix+'base':
            self.refresh()

    def describe(self, x):
        hasfiles = x.get('local')
        status = 'Linked' if x.get('linked') else 'GitHub'
        if hasfiles:
            status = 'Unknown' if x.get('dirty') is None else 'Uncommitted' if x['dirty'] else 'Clean'
            if x.get('ahead'):
                status += f"  ↑{x['ahead']}"
        return ('GH' if not hasfiles else 'repo', x['name'], '  ·  '.join(filter(None,
                (status, x.get('branch'), x.get('lang'), x.get('desc')))), TINT[4 if x.get('dirty') else 0])

    def refresh(self, remote=False):
        self.status.setText('Syncing…' if remote else 'Scanning…')
        base = self.get('base','~/Projects')
        def loaded(result):
            if remote:
                self.remote = [x for x in result if not x['local']]
            local = {x['path']:x for x in result if x.get('local')}
            seen = {x.get('repo') for x in local.values()}
            self.data = {**local, **{x['repo']:x for x in self.remote if x['repo'] not in seen}}
            for path in self.get('links', []):
                self.data.setdefault(path, dict(name=path.split('/')[-1], path=path, linked=True))
            self.info = f'{len(self.data)} projects  ·  '+base
            self.draw()
        self.rpc('repos', dict(base=base, github=remote), loaded, self.failure, 'repos')

    def menu(self):
        menu_at(self.more, [('New repository', lambda:self.edit('New repository')),
                            ('Clone repository', lambda:self.edit('Clone')),
                            ('Link folder', self.link), ('Refresh', self.refresh),
                            ('Sync GitHub', lambda:self.refresh(True)), ('Settings', lambda:self.api.settings('GitHub'))])

    def link(self):
        text, ok = QInputDialog.getText(self, 'Link a project', 'Local folder inside your home directory')
        if ok and text.strip():
            def add(folder):
                self.put('links', list(dict.fromkeys(self.get('links', []) + [folder['path']])))
                self.refresh()
            self.rpc('files', {'path':text.strip()}, add)

    def copy_item(self):
        self.edit()

    def edit(self, action=''):
        x = {} if action else self.selected()
        if x is None:
            return
        dlg, box = sheet(self, 'Workbench · Bash commands', 325)
        action = action or ('Open editor' if x.get('path') else 'Clone')
        choose = dropdown(['Open editor','Status','History','Pull','Commit tracked','Push',
                           'Check local changes','Clone','New repository'], 'Command')
        choose.setCurrentText(action)
        base = self.get('base','~/Projects').rstrip('/')
        path = line('Local project folder', x.get('path', base+'/'+x.get('name','')))
        repo = line('GitHub owner/repository', x.get('repo',''))
        output = plain()
        save = button('Copy command', lambda:self.copy(output.toPlainText()))
        def suggest(target):
            if not path.isModified() and not x.get('path'):
                project = target.strip().partition('/')[2]
                path.setText(base+'/'+project)
        def build(*args):
            repo.setVisible(choose.currentText() in ('Clone', 'New repository'))
            cmd = git_command(choose.currentText(), path.text().strip(), repo.text().strip(),
                              self.get('editor','code'), self.get('visibility','private'))
            if path.text().rstrip('/') == base and not x.get('path'):
                cmd = ''
            save.setEnabled(bool(cmd))
            output.setPlainText(cmd or 'Enter a full project folder and, if required, GitHub owner/repository.')
        for c in (choose, path, repo, output):
            box.addWidget(c)
        buttons = row((label('Review before pasting'),1), save)
        if x.get('path'):
            buttons.insertWidget(0, button('Folder', lambda:self.rpc('showFolder', {'path':x['path']})))
        if x.get('linked'):
            def unlink():
                self.put('links', [p for p in self.get('links',[]) if p!=x['path']])
                dlg.accept()
                self.refresh()
            buttons.insertWidget(0, button('Unlink', unlink, 'Forget this shortcut only'))
        box.addLayout(buttons)
        choose.currentIndexChanged.connect(build)
        path.textChanged.connect(build)
        repo.textEdited.connect(suggest)
        repo.textChanged.connect(build)
        build()
        dlg.open()


class Graph(QWidget):
    def __init__(self, name, color, host):
        super().__init__()
        self.host = host
        self.name, self.tint = name, QColor(color)
        self.samples = []
        self.setMinimumSize(0, 0)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.setAccessibleName(name)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.origin=None

    def mousePressEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:
            self.origin=event.globalPosition().toPoint()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseReleaseEvent(self,event):
        origin, self.origin = self.origin, None
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        end=event.globalPosition().toPoint()
        if origin is None or (end-origin).manhattanLength()<QApplication.startDragDistance():
            return
        host=self.host
        for name,other in host.graphs.items():
            if other.rect().contains(other.mapFromGlobal(end)):
                host.move_chart(self.name,host.charts.indexOf(other))
                break

    def keyPressEvent(self,event):
        if event.modifiers()&CTRL and event.key() in (K.Key_Left,K.Key_Right):
            host=self.host
            host.move_chart(self.name,host.charts.indexOf(self)+(-1 if event.key()==K.Key_Left else 1))
        else:
            super().keyPressEvent(event)

    def sample(self, value, detail):
        self.samples = self.samples[-59:]+[value]
        self.setToolTip(detail+' · Drag or use Ctrl+←/→ to reorder')
        self.setAccessibleDescription(detail)
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w,h = self.width(), self.height()
        p.setPen(QPen(self.tint,1) if self.hasFocus() else Qt.PenStyle.NoPen)
        p.setBrush(QColor('#282139'))
        p.drawRoundedRect(QRectF(0,0,w,h), 11,11)
        p.setPen(self.tint)
        font = p.font()
        font.setBold(True)
        font.setPixelSize(11)
        p.setFont(font)
        p.drawText(8,16,self.name)
        n = self.samples[-1] if self.samples else None
        font.setPixelSize(min(28,max(14,min(w//4,h//4))))
        p.setFont(font)
        p.setPen(QColor('#f4edff'))
        p.drawText(7,20+font.pixelSize(),f'{n:.0f}%' if n is not None else '—')
        top = 27+font.pixelSize()
        if h-top>10:
            p.setPen(QPen(QColor('#493a5e'),.6))
            for i in (0,.5,1):
                y=top+i*(h-top-6)
                p.drawLine(QPointF(7,y),QPointF(w-7,y))
            path = QPainterPath()
            start = previous = None
            for i,s in enumerate(self.samples):
                if s is None:
                    previous = None
                    continue
                pt = QPointF(w-7-(len(self.samples)-1-i)*(w-14)/59, h-6-max(0,min(s,100))*(h-top-6)/100)
                if previous is None:
                    path.moveTo(pt)
                    start = pt
                else:
                    path.lineTo(pt)
                previous = pt
            if previous is not None and start is not None:
                gradient = QLinearGradient(0,top,0,h)
                color = QColor(self.tint)
                color.setAlpha(101)
                gradient.setColorAt(0,color)
                color.setAlpha(4)
                gradient.setColorAt(1,color)
                fill=QPainterPath(path)
                fill.lineTo(previous.x(),h-6)
                fill.lineTo(start.x(),h-6)
                fill.closeSubpath()
                p.fillPath(fill,gradient)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(self.tint,1.8))
                p.drawPath(path)
                p.drawEllipse(previous,2,2)
        p.end()


class Performance(Tool):
    def __init__(self,name,api):
        super().__init__(name,api)
        self.page = dropdown(['Overview','Applications','Power'], 'Performance view')
        self.summary = label('Connecting…')
        self.root.addLayout(row((self.page,6),(self.summary,5),self.more))
        self.pages = QStackedWidget()
        self.root.addWidget(self.pages,1)
        self.overview = QWidget()
        self.charts = QHBoxLayout(self.overview)
        self.charts.setContentsMargins(0,0,0,0)
        self.charts.setSpacing(5)
        self.graphs = {n: Graph(n, c,self) for n,c in zip(('CPU','RAM','GPU'),TINT)}
        self.arrange()
        self.pages.addWidget(self.overview)
        self.pages.addWidget(self.rows)
        self.power = plain()
        self.power.setAccessibleName('Battery and power profile')
        self.pages.addWidget(self.power)
        self.action = button('App controls', self.controls)
        self.action.hide()
        self.root.addWidget(self.action)
        self.rows.invoke.connect(self.controls)
        self.page.currentIndexChanged.connect(self.switch)
        self.timer = QTimer(self)
        self.timer.setInterval(1600)
        self.timer.timeout.connect(self.tick)
        self.metrics, self.states, self.loading = {}, {}, set()

    def arrange(self):
        for name in self.get('charts', list(self.graphs)):
            if name in self.graphs:
                self.charts.addWidget(self.graphs[name],1)

    def rotate(self):
        items = self.get('charts', list(self.graphs))
        self.put('charts', items[1:]+items[:1])
        self.arrange()

    def move_chart(self,name,index):
        order=[self.charts.itemAt(i).widget().name for i in range(self.charts.count())]
        if name in order and 0 <= index < len(order):
            order.remove(name)
            order.insert(index,name)
            self.put('charts',order)
            self.arrange()

    def showEvent(self, e):
        super().showEvent(e)
        self.timer.start()
        self.tick()

    def hideEvent(self, e):
        self.timer.stop()
        super().hideEvent(e)

    def switch(self, idx):
        self.pages.setCurrentIndex(idx)
        self.action.setVisible(idx>0)
        self.action.setText('App controls' if idx==1 else 'Power profile')
        if idx==1:
            self.refresh_states()

    def menu(self):
        menu_at(self.more,[('Rotate charts',self.rotate),('Power profile',self.profile),('Refresh',self.tick)])

    def tick(self):
        if not self.isVisible():
            return
        if self.page.currentIndex()==1:
            self.refresh_states()
        if 'metrics' in self.loading:
            return
        self.loading.add('metrics')
        def failed(err):
            self.loading.discard('metrics')
            self.summary.setText('Unavailable')
            self.summary.setToolTip(err)
        def show(m):
            self.loading.discard('metrics')
            self.metrics=m
            batt, secs = m.get('battery'),m.get('seconds')
            battery = f'{batt:.0f}% battery' if batt is not None else 'Battery unavailable'
            duration = f'{int(secs)//3600}h {int(secs)%3600//60:02d}m remaining' if secs else m.get('status','')
            self.summary.setText(battery)
            self.summary.setToolTip(battery+'  '+duration)
            for key, detail in [('CPU',str(m.get('cores','—'))+' threads'),
                                ('RAM',size_text(m.get('used'))+' of '+size_text(m.get('total'))),
                                ('GPU',m.get('gpuName') or 'GPU')]:
                self.graphs[key].sample(m.get(key.lower()), detail)
            details = [battery+'   '+duration, 'Profile   '+(m.get('profile') or 'Unavailable'),
                       'CPU temperature   '+str(m.get('temp','—'))+' °C', 'Draw   '+str(m.get('watts','—'))+' W']
            if self.power.toPlainText()!='\n'.join(details):
                self.power.setPlainText('\n'.join(details))
            if self.page.currentIndex()==1:
                self.draw_apps()
        self.rpc('metrics',{},show,failed)

    def refresh_states(self):
        if 'states' in self.loading:
            return
        self.loading.add('states')
        def show(d):
            self.loading.discard('states')
            self.states=d
            self.draw_apps()
        def failed(err):
            self.loading.discard('states')
            self.rows.fill([], empty='Application status unavailable')
            self.rows.setToolTip(err)
        self.rpc('appStatus',{},show,failed)

    def draw_apps(self):
        apps=self.metrics.get('apps',{})
        aliases={'VS Code':['code','codium'],'Browser':['firefox','chrome','chromium','brave','msedge'],
                 'Teams':['teams','teams-for-linux'],'Terminal':['konsole','gnome-terminal','xterm']}
        entries=[]
        for name,state in self.states.items():
            active=state.get('running')
            # Current snapshots use canonical app names. Accept process keys
            # from older snapshots only when no grouped reading is present.
            usage=[apps[name]] if name in apps else [
                value for key,value in apps.items()
                if key.casefold().removesuffix('.exe') in aliases.get(name,[name.lower()])]
            parts=['Running' if active else 'Idle' if state.get('available') else 'Unavailable']
            if usage:
                if any('cpu' in v for v in usage):
                    parts.append(f"{sum(v.get('cpu',0) for v in usage):.1f}%")
                if any('ram' in v for v in usage):
                    parts.append(size_text(sum(v.get('ram',0) for v in usage)))
            if state.get('startup'):
                parts.append('At sign-in')
            entries.append((name,name[:2],name,'  ·  '.join(parts),TINT[1 if active else 0]))
        self.rows.fill(entries,self.get('order',[]),empty='Reading applications…',first=True)

    def profile(self):
        def set_profile(profile):
            self.rpc('power',{'profile':profile},lambda result:self.tick())
        enabled=self.metrics.get('profile') and self.metrics.get('platform')!='Windows'
        menu_at(self.action if self.page.currentIndex()==2 else self.more,
                [(name,lambda p=key:set_profile(p)) for key,name in
                 [('power-saver','Energy saver'),('balanced','Balanced'),('performance','Performance')]]
                if enabled else [('Power profiles unavailable', None)])

    def controls(self):
        if self.page.currentIndex()==2:
            self.profile()
            return
        name=self.rows.key()
        state=self.states.get(name)
        if not state:
            return
        def action(op):
            self.rpc('app',dict(name=name,action=op),lambda ok:QTimer.singleShot(
                550,lambda:None if sip.isdeleted(self) else self.refresh_states()))
        opened=state.get('running')
        login=state.get('startup')
        can_launch=state.get('canStop') if opened else state.get('available')
        can_login=state.get('canStartup') and (login or state.get('available'))
        menu_at(self.action,[(('Close ' if opened else 'Open ')+name,
                              (lambda:action('stop' if opened else 'start')) if can_launch else None),
                             ('Remove from sign-in' if login else 'Start at sign-in',
                              (lambda:action('startupOff' if login else 'startupOn')) if can_login else None)])


def create(name, api):
    """The host supplies the widget title and outer drag handle."""
    return {'Files':Files,'Downloads':Files,'GitHub':GitHub,'Terminal':Terminal,
            'Packages':Packages,'Performance':Performance}[name](name,api)
