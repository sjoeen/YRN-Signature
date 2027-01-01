"""The sidebar and Ctrl+K share one searchable workspace and application grid."""
from html import escape
from common import *


class AppIcons(QStyledItemDelegate):
    def initStyleOption(self,option,index):
        super().initStyleOption(option,index)
        # Keep the labels aligned when one launcher supplies a low-resolution PNG.
        option.decorationSize=self.parent().iconSize()

    def sizeHint(self,option,index):
        # QListView can measure a whole uniform row from its last item. Reserve
        # space for a full-size icon and one label even if that item is tiny.
        grid=self.parent()
        cell=grid.gridSize()
        if not cell.isValid():cell=QSize(92,104)
        height=grid.iconSize().height()+grid.fontMetrics().height()+16
        return QSize(max(1,cell.width()-6),min(cell.height(),height))


class InstalledIcons(AppIcons):
    """Keep light-theme symbolic icons legible against the dark Apps panel."""
    def __init__(self,grid):
        super().__init__(grid)
        self.icons={}

    def initStyleOption(self,option,index):
        super().initStyleOption(option,index)
        # Resolve icons on demand so opening Apps never decodes the whole catalogue.
        scale=self.parent().devicePixelRatioF()
        key=(option.icon.cacheKey(),scale,QIcon.themeName())
        if key not in self.icons:self.icons[key]=self.tint_symbolic(option.icon,scale)
        if self.icons[key] is not None:option.icon=self.icons[key]

    @staticmethod
    def tint_symbolic(icon,scale):
        pixmap=icon.pixmap(QSize(36,36),scale)
        if not pixmap.hasAlphaChannel():return None
        image=pixmap.toImage()
        # Only tint dark, nearly single-colour silhouettes. Allow for rounding
        # along antialiased edges and preserve the original alpha mask.
        low,high=255,0
        transparent=False
        for y in range(image.height()):
            for x in range(image.width()):
                r,g,b,a=image.pixelColor(x,y).getRgb()
                if a<64:
                    transparent=True
                    continue
                low=min(low,r,g,b)
                high=max(high,r,g,b)
                if high>80 or high-low>18:return None
        if not transparent or low>high:return None
        with QPainter(pixmap) as painter:
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
            painter.fillRect(pixmap.rect(),QColor('#e7d9ff'))
        return QIcon(pixmap)


class AppGrid(QListWidget):
    """A single, horizontally paged row. Keep the items for keyboard navigation."""
    def __init__(self, title, box, delegate=AppIcons):
        super().__init__()
        self.setAccessibleName(title)
        self.setItemDelegate(delegate(self))
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setMovement(QListView.Movement.Static)
        self.setWrapping(False)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.setIconSize(QSize(36,36))
        self.setUniformItemSizes(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumSize(0,40)
        self.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Ignored)
        self.setStyleSheet("""
            QListWidget {background:transparent; outline:none; font-size:13px}
            QListWidget::item {padding:4px 3px; border:1px solid transparent; border-radius:11px}
            QListWidget::item:hover {background:#382c4c}
            QListWidget::item:selected {background:#4b3d61; border-color:#695681}
            QListWidget:focus::item:selected {border-color:#d7baff}
        """)
        self.note=label('', 'quiet')
        self.note.setParent(self.viewport())
        self.note.setAlignment(C)
        self.note.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.note.hide()
        self.previous=self.page_button('Previous',title,-1)
        self.next=self.page_button('Next',title,1)
        heading=label(title)
        heading.setStyleSheet('color:#d8baff; font-weight:600; font-size:13px; padding-left:7px')
        row(box,heading,None,self.previous,self.next)
        box.addWidget(self,1)
        bar=self.horizontalScrollBar()
        bar.valueChanged.connect(self.update_arrows)
        bar.rangeChanged.connect(self.update_arrows)

    def page_button(self,direction,title,step):
        b=QToolButton()
        b.setAccessibleName(f'{direction} {title.lower()} page')
        b.setToolTip(b.accessibleName())
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setFixedSize(26,26)
        arrow=QIcon(str(ROOT/'assets/back.svg'))
        b.setIcon(arrow if step<0 else QIcon(arrow.pixmap(32,32).transformed(QTransform().rotate(180))))
        b.setIconSize(QSize(14,14))
        b.setStyleSheet('QToolButton {background:#403650; padding:0; border-radius:13px}'
                        'QToolButton:hover {background:#615078} QToolButton:disabled {background:#2b253a}')
        b.clicked.connect(lambda:self.page(step))
        b.setEnabled(False)
        return b

    def update_arrows(self):
        bar=self.horizontalScrollBar()
        self.previous.setEnabled(bar.value()>bar.minimum())
        self.next.setEnabled(bar.value()<bar.maximum())

    def page(self,step):
        bar=self.horizontalScrollBar()
        width=self.columns*self.gridSize().width()
        # The last page may overlap its predecessor if there are spare cells.
        page=(bar.value()-1)//width if step<0 else bar.value()//width+1
        bar.setValue(page*width)
        self.select_visible()
        self.setFocus()

    def focusInEvent(self,event):
        # Qt defaults to row zero even if the row has been scrolled away.
        if not self.currentItem():self.select_visible()
        super().focusInEvent(event)

    def select_visible(self):
        for i in range(self.count()):
            item=self.item(i)
            if item.isHidden():continue
            rect=self.visualItemRect(item)
            if self.viewport().rect().contains(rect):
                self.setCurrentItem(item)
                break

    def wheelEvent(self,event):
        steps=wheel_delta(self,event)
        if steps:self.page(-steps)
        event.accept()

    def resizeEvent(self,event):
        super().resizeEvent(event)
        size=self.viewport().size()
        self.note.setGeometry(self.viewport().rect())
        self.columns=max(1,size.width()//92)
        self.setGridSize(QSize(max(1,size.width()//self.columns),min(104,size.height())))
        icon_size=trim(size.height()-34,14,36)
        self.setIconSize(QSize(icon_size,icon_size))
        current=self.currentItem()
        if current and not current.isHidden():self.scrollToItem(current)

    def add(self,icon,title,action,key):
        item=QListWidgetItem(icon,title,self)
        item.setData(Qt.ItemDataRole.UserRole,(action,key))
        item.setToolTip('<qt>'+escape(title)+('</qt>' if action=='workspace' else '<br>'+escape(key)+'</qt>'))

    def matches(self,text,empty):
        visible=[]
        for i in range(self.count()):
            item=self.item(i)
            match=text in item.text().casefold()
            item.setHidden(not match)
            if match:visible.append(item)
        self.note.setText(empty)
        self.note.setVisible(not visible)
        self.horizontalScrollBar().setValue(0)
        return visible


class AppLauncher(QWidget):
    def __init__(self,host):
        super().__init__(host.panel)
        self.host=host
        self.panel=host.panel
        box=QVBoxLayout(self)
        box.setContentsMargins(0,0,0,0)
        box.setSpacing(7)
        self.query=QLineEdit()
        self.query.setAccessibleName('Search workspace and installed apps')
        self.query.setClearButtonEnabled(True)
        self.query.addAction(host.api.icon('search'),QLineEdit.ActionPosition.LeadingPosition)
        self.query.setStyleSheet('QLineEdit {background:#181524; padding:9px 8px; border-radius:11px}')
        box.addWidget(self.query)
        self.workspace=AppGrid('Workspace',box)
        self.installed=AppGrid('Installed apps',box,InstalledIcons)
        self.status='Loading installed apps…'
        for name in APPS:
            self.workspace.add(host.api.icon(name),name+(' ↗' if name in DIRECT else ''),'workspace',name)
        for grid in (self.workspace,self.installed):
            grid.itemClicked.connect(self.pick)
            grid.itemActivated.connect(self.pick)
            grid.currentItemChanged.connect(self.highlight)
        self.query.textChanged.connect(self.filter)
        self.query.returnPressed.connect(lambda:self.pick(self.highlighted))
        self.query.installEventFilter(self)
        self.footer(box)
        self.filter()
        host.api.rpc('installedApps',{},self.loaded)

    def footer(self,box):
        line=QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet('background:#483d59')
        box.addWidget(line)
        h=self.host
        self.mode=QCheckBox('Tile next app')
        self.mode.setAccessibleName('Tile next app')
        self.mode.setChecked(h.pair)
        self.clone=QCheckBox('New copy')
        self.clone.setAccessibleName('New copy')
        self.layouts=simple('Layouts',h.layouts)
        self.more=QToolButton()
        self.more.setAccessibleName('More options')
        self.more.setToolTip('More options')
        self.more.setIcon(h.api.icon('more'))
        self.more.setFixedSize(32,32)
        self.more.setCursor(Qt.CursorShape.PointingHandCursor)
        self.more.setStyleSheet('QToolButton {padding:0; border-radius:16px; background:#403650}'
                                 'QToolButton:hover {background:#615078} QToolButton::menu-indicator {image:none}')
        menu=QMenu(self.more)
        self.layout_action=menu.addAction('Layouts',h.layouts)
        menu.addAction('Tile layout' if h.free else 'Free layout',self.toggle_layout)
        menu.addAction('Edit pins',h.edit_pins)
        menu.addAction('Windows && apps',self.windows)
        menu.addAction('Shortcuts',h.shortcut_panel)
        menu.addAction('Settings',lambda:h.settings())
        menu.addSeparator()
        if hasattr(h,'_layer'):
            menu.addAction('Power options',self.power)
        else:menu.addAction('Quit workspace',h.close)
        self.more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.more.setMenu(menu)
        self.bottom=row(box,self.mode,self.clone,None,self.layouts,self.more)
        for b in (self.mode,self.clone):
            b.setStyleSheet('QCheckBox {font-size:13px; padding:2px 0; spacing:6px}')

    def resizeEvent(self,event):
        super().resizeEvent(event)
        compact=self.width()<390
        self.layout().setSpacing(2 if self.height()<300 else 7)
        self.mode.setText('Tile' if self.width()<240 else self.mode.accessibleName())
        self.clone.setText('Copy' if self.width()<240 else self.clone.accessibleName())
        self.layouts.setVisible(not compact)
        self.layout_action.setVisible(compact)
        self.query.setPlaceholderText('Search apps' if compact else self.query.accessibleName())

    def windows(self):
        self.host.close_panel()
        self.host.center.open_page('Apps')

    def power(self):
        self.host.close_panel()
        self.host.center.show_power()

    def toggle_layout(self):
        self.host.close_panel()
        self.host.set_free(not self.host.free)

    def loaded(self,data,error):
        if sip.isdeleted(self) or self.host.panel is not self.panel:return
        self.status='Installed apps unavailable' if error else 'No matches'
        if error:self.host.toast(error)
        for uid,name,icon in data or []:
            self.installed.add(self.host.links.icon({'icon':icon}),' '.join(name.split()),'launch',uid)
        self.filter(keep=True)

    def highlight(self,item):
        if not item:return
        self.highlighted=item
        other=self.workspace if item.listWidget() is self.installed else self.installed
        other.setCurrentRow(-1)

    def filter(self,*,keep=False):
        text=self.query.text().strip().casefold()
        matches=self.workspace.matches(text,'No matches')+self.installed.matches(text,self.status)
        self.matches=matches
        if keep and self.highlighted in matches:
            self.choose(self.highlighted)
            return
        self.highlighted=None
        for grid in (self.workspace,self.installed):grid.setCurrentRow(-1)
        if matches:self.choose(matches[0])

    def choose(self,item):
        grid=item.listWidget()
        grid.setCurrentItem(item)
        grid.scrollToItem(item)

    def eventFilter(self,obj,event):
        if (obj is self.query and event.type()==QEvent.Type.KeyPress and
                not event.modifiers() and event.key() in (Key.Key_Down,Key.Key_Up)):
            if self.matches:
                index=self.matches.index(self.highlighted) if self.highlighted in self.matches else -1
                delta=1 if event.key()==Key.Key_Down else -1
                self.choose(self.matches[(index+delta)%len(self.matches)])
            return True
        return super().eventFilter(obj,event)

    def pick(self,item):
        h=self.host
        if h.panel is not self.panel or not item or item.isHidden():return
        action,key=item.data(Qt.ItemDataRole.UserRole)
        if action=='launch':
            h.close_panel()
            h.pair=False
            h.place_rail()
            h.api.rpc('systemAction',dict(action='launch',value=key))
        elif key in TILES and self.clone.isChecked():h.duplicate(key)
        else:h.open(key,self.mode.isChecked() or bool(QApplication.keyboardModifiers()&(MOD.ShiftModifier|MOD.AltModifier)))
