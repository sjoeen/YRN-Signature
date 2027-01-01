"""Search completions shared by the native Horizon and address fields."""
from typing import NamedTuple
from urllib.parse import parse_qs, quote, unquote, urlsplit

from PyQt6.QtCore import QEvent, QObject, QPoint, QSize, Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (QApplication, QBoxLayout, QLabel, QListWidget, QListWidgetItem,
                             QPushButton, QStyle, QStyledItemDelegate, QWidget)
from personal import DEFAULT_SITES, ENGINES, icon


class Suggestion(NamedTuple):
    text: str
    url: str = ''
    source: str = ''


def _origin_path(parts):
    return parts.hostname.removeprefix('www.'),parts.path.rstrip('/')


_SEARCHES={_origin_path(urlsplit(url)) for url in ENGINES.values()}
_LIMIT=7
_ROW_HEIGHT=34


def local_matches(query,sites=DEFAULT_SITES,visits=(),*,limit=_LIMIT):
    """Prefer prefix matches, breaking ties by shortcut order and visit recency."""
    needle=query.strip().casefold()
    if not needle:return []
    matches=[]
    seen=set()

    def add(choice,address=''):
        terms=[choice.text.casefold()]
        if address:
            terms.extend((address.casefold(),address.casefold().removeprefix('www.')))
            if '://' in needle:terms.append(choice.url.casefold())
        if not any(needle in s for s in terms):return
        # Query strings and fragments can contain private tokens. Only show
        # one visit per visible host/path, but keep distinct named shortcuts.
        key=('url',choice.url.rstrip('/')) if choice.url else ('text',terms[0])
        if key in seen or (choice.source=='Recent site' and ('address',address) in seen):return
        seen.add(key)
        if address:seen.add(('address',address))
        matches.append((not any(s.startswith(needle) for s in terms),choice))

    def site(url,name=''):
        if not isinstance(url,str) or len(url)>4096 or not url.isprintable() or '\\' in url:return
        if name and '://' not in url:url='https://'+url
        try:
            parts=urlsplit(url)
            if (parts.scheme not in ('http','https') or not parts.hostname or parts.username is not None
                    or any(c.isspace() for c in parts.netloc)):return
            default_port=443 if parts.scheme=='https' else 80
            if parts.port in (None,default_port) and not name and _origin_path(parts) in _SEARCHES:
                text=parse_qs(parts.query,max_num_fields=100).get('q',[''])[0].strip()
                if text:
                    if text.isprintable():add(Suggestion(text,source='Recent search'))
                    return
        except ValueError:
            return
        address=parts.netloc.lower()+unquote(parts.path).rstrip('/')
        if not address.isprintable():return
        add(Suggestion(name or address,url,'Shortcut' if name else 'Recent site'),address)

    if isinstance(sites,(list,tuple)):
        for pair in sites[:6]:
            if (isinstance(pair,(list,tuple)) and len(pair)==2 and isinstance(pair[0],str)
                    and pair[0].strip() and pair[0].isprintable()):
                site(pair[1],pair[0].strip())
    if isinstance(visits,(list,tuple)):
        for url in visits[:18]:site(url)
    matches.sort(key=lambda item:item[0])
    return [choice for _,choice in matches[:limit]]


class Row(QStyledItemDelegate):
    """Draw plain text only. Keep the origin visible beside a long completion."""
    def paint(self,painter,option,index):
        choice=index.data(Qt.ItemDataRole.UserRole)
        if not choice:return
        painter.save()
        rect=option.rect.adjusted(0,1,0,-1)
        if option.state & (QStyle.StateFlag.State_Selected|QStyle.StateFlag.State_MouseOver):
            painter.setRenderHint(painter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor('#504166' if option.state & QStyle.StateFlag.State_Selected else '#382e4b'))
            painter.drawRoundedRect(rect,8,8)
        index.data(Qt.ItemDataRole.DecorationRole).paint(painter,rect.x()+9,rect.center().y()-7,16,16)
        rect=rect.adjusted(34,0,-10,0)
        font=option.font
        font.setPixelSize(12)
        painter.setFont(font)
        detail=urlsplit(choice.url).netloc if choice.source=='Shortcut' else choice.source
        width=painter.fontMetrics().horizontalAdvance(detail)
        if width<rect.width()*.5:
            painter.setPen(QColor('#c3b5d6'))
            painter.drawText(rect,Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter,detail)
            rect.adjust(0,0,-width-13,0)
        font.setPixelSize(14)
        painter.setFont(font)
        painter.setPen(QColor('#faf4ff'))
        text=painter.fontMetrics().elidedText(choice.text,Qt.TextElideMode.ElideRight,rect.width())
        painter.drawText(rect,Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignVCenter,text)
        painter.restore()


class Popup(QListWidget):
    """A focusless overlay above the workspace, outside the tile's clip rectangle."""
    def __init__(self,field):
        super().__init__(field.window())
        field.destroyed.connect(self.deleteLater)
        self.setObjectName('browserSuggestions')
        self.setAccessibleName('Search suggestions')
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(self.ScrollMode.ScrollPerPixel)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet("""
          QListWidget#browserSuggestions {background:#211c30;border:1px solid #66547e;
              padding:4px;border-radius:13px;outline:none}
          QListWidget#browserSuggestions::item {padding:0}
          QListWidget#browserSuggestions QScrollBar:vertical {width:5px;background:transparent}
          QListWidget#browserSuggestions QScrollBar::handle:vertical {background:#75668c;min-height:12px;border-radius:2px}
          QListWidget#browserSuggestions QScrollBar::add-line:vertical,
          QListWidget#browserSuggestions QScrollBar::sub-line:vertical {height:0}
          QListWidget#browserSuggestions QLabel {color:#c8bbdc;font-size:12px;background:transparent}
          QPushButton#enableSuggestions {color:#ddcaff;background:#392e4e;padding:4px 9px;
              border:none;border-radius:8px;font-size:12px;font-weight:600}
          QPushButton#enableSuggestions:hover {background:#58456e}
        """)
        self.setItemDelegate(Row(self))
        self.icons={key:icon(key) for key in ('Search','Recent','Pin')}

    def append(self,choice):
        glyph={'Shortcut':'Pin','Recent search':'Recent','Recent site':'Recent'}.get(choice.source,'Search')
        item=QListWidgetItem(self.icons[glyph],choice.text,self)
        item.setData(Qt.ItemDataRole.UserRole,choice)
        item.setData(Qt.ItemDataRole.AccessibleDescriptionRole,choice.source)
        item.setSizeHint(QSize(0,_ROW_HEIGHT))

    def offer(self,engine,enable):
        footer=QWidget()
        line=QBoxLayout(QBoxLayout.Direction.LeftToRight,footer)
        line.setContentsMargins(5,2,5,2)
        line.setSpacing(5)
        button=QPushButton('Enable '+engine+' suggestions')
        button.setObjectName('enableSuggestions')
        button.setAccessibleName(button.text())
        button.setAutoDefault(False)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.clicked.connect(enable)
        hint=QLabel('Sends searches to '+engine+' as you type.')
        hint.setWordWrap(True)
        button.setAccessibleDescription(hint.text())
        line.addWidget(hint,1)
        line.addWidget(button)
        item=QListWidgetItem(self)
        item.setFlags(Qt.ItemFlag.ItemIsEnabled)
        self.setItemWidget(item,footer)

    def place(self,anchor):
        window=self.parentWidget()
        pos=anchor.mapTo(window,QPoint())
        width=min(max(anchor.width(),340),window.width()-10)
        x=max(5,min(pos.x()+(anchor.width()-width)//2,window.width()-width-5))
        last=self.item(self.count()-1)
        footer=self.itemWidget(last)
        if footer:
            line=footer.layout()
            button=line.itemAt(1).widget()
            title=button.accessibleName()
            if button.fontMetrics().horizontalAdvance(title)+45>width:
                title=title.replace(' suggestions','\nsuggestions')
            button.setText(title)
            line.setDirection(QBoxLayout.Direction.LeftToRight if width>=490 else QBoxLayout.Direction.TopToBottom)
            last.setSizeHint(QSize(0,line.heightForWidth(width-15)))
        height=sum(self.item(i).sizeHint().height() for i in range(self.count()))+10
        below=pos.y()+anchor.height()+5
        above=pos.y()-5
        space=window.height()-below-5
        if min(height,4*_ROW_HEIGHT+10)>space and above-5>space:
            height=min(height,above-5)
            y=above-height
        else:
            height=min(height,space)
            y=below
        self.setGeometry(x,y,width,height)
        self.doItemsLayout()
        self.raise_()
        self.show()


class Suggestions(QObject):
    def __init__(self,field,api,navigate,anchor=None):
        super().__init__(field)
        self.field=field
        self.api=api
        self.navigate=navigate
        self.anchor=anchor or field
        self.popup=self.suggest=self.query=None
        self.choices=[]
        field.textEdited.connect(self.edited)
        field.textChanged.connect(self.changed)
        field.returnPressed.connect(self.dismiss)
        api.changed.connect(self.preference)

    def dismiss(self):
        if self.query is None:return
        self.query=None
        QApplication.instance().removeEventFilter(self)
        if self.suggest:self.suggest.cancel()
        self.choices=[]
        if self.popup:
            self.popup.hide()
            self.popup.clear()

    def changed(self,text):
        if self.query!=text:self.dismiss()

    def preference(self,key):
        if key=='Browser':self.dismiss()
        if key!='horizon.visits' or self.query is None:return
        # A background page can finish while the user is choosing a result.
        # Keep the order and any pending request. Retire deleted history even
        # when new visits have pushed an existing result below the display limit.
        recent=local_matches(self.query,(),self.api.get(key,[]),limit=None)
        removed=[i for i,choice in enumerate(self.choices)
                 if choice.source in ('Recent site','Recent search') and choice not in recent]
        if not removed:return
        if self.popup.currentRow() in removed or len(removed)==len(self.choices):
            self.dismiss()
            return
        for row in reversed(removed):
            self.popup.takeItem(row)
            self.choices.pop(row)
        self.popup.place(self.anchor)

    def edited(self,text):
        self.dismiss()
        if not (text.strip() and self.field.hasFocus() and self.field.isVisible()):return
        prefs=self.api.get('Browser',{}) or {}
        engine=prefs.get('engine','Brave')
        supported=isinstance(engine,str) and engine in ENGINES
        self.engine=engine if supported else 'Brave'
        self.choices=local_matches(text,prefs.get('sites',DEFAULT_SITES),self.api.get('horizon.visits',[]))
        from search_suggest import eligible
        allowed=supported and eligible(text)
        online=allowed and prefs.get('onlineSuggestions') is True and len(self.choices)<_LIMIT
        offer=allowed and 'onlineSuggestions' not in prefs
        if not (self.choices or online or offer):return
        self.query=text
        if self.popup is None:
            self.popup=Popup(self.field)
            self.popup.itemClicked.connect(self.clicked)
        # Watch outside clicks and handle plain Escape before workspace shortcuts,
        # only while this editor has a live completion or request.
        QApplication.instance().installEventFilter(self)
        for choice in self.choices:self.popup.append(choice)
        if offer:self.popup.offer(self.engine,self.enable)
        if self.popup.count():self.popup.place(self.anchor)
        if online:
            if self.suggest is None:
                from search_suggest import SearchSuggest
                self.suggest=SearchSuggest(self.api,self.field)
                self.suggest.ready.connect(self.received)
            self.suggest.request(text)

    def active(self):
        return self.query==self.field.text() and self.field.hasFocus() and self.field.isVisible()

    def enable(self):
        prefs=self.api.get('Browser',{}) or {}
        if not self.sender().isVisible() or not self.active() or 'onlineSuggestions' in prefs:return
        self.api.set('Browser',dict(prefs,onlineSuggestions=True))
        self.edited(self.field.text())

    def received(self,query,items):
        if (self.query!=query or not self.active()
                or self.api.get('Browser',{}).get('onlineSuggestions') is not True):return
        seen={query.strip().casefold(),*(choice.text.casefold() for choice in self.choices)}
        for text in items:
            if len(self.choices)>=_LIMIT:break
            if not isinstance(text,str) or not text.isprintable():continue
            text=text.strip()
            if not text or text.casefold() in seen:continue
            seen.add(text.casefold())
            choice=Suggestion(text,source=self.engine)
            self.choices.append(choice)
            self.popup.append(choice)
        if self.choices:self.popup.place(self.anchor)
        else:self.dismiss()

    def clicked(self,item):
        row=self.popup.row(item)
        if 0<=row<len(self.choices):self.choose(row)

    def choose(self,row):
        if not self.active() or not self.popup.isVisible():return
        choice=self.choices[row]
        self.dismiss()
        self.field.setText(choice.url or choice.text)
        # Only a local shortcut or visit may supply a navigation target. Even a
        # domain-shaped search suggestion must go through the selected engine.
        self.navigate(choice.url or ENGINES[self.engine]+quote(choice.text,safe=''))

    def key_event(self,event):
        if event.modifiers() not in (Qt.KeyboardModifier.NoModifier,Qt.KeyboardModifier.KeypadModifier):
            return False
        pressed=event.type()==QEvent.Type.KeyPress
        key=event.key()
        row=self.popup.currentRow()
        count=len(self.choices)
        if key==Qt.Key.Key_Escape:
            if pressed:self.dismiss()
        elif count and key in (Qt.Key.Key_Down,Qt.Key.Key_Up):
            if pressed:
                target=row+1 if key==Qt.Key.Key_Down else max(0,row)-1
                self.popup.setCurrentRow(target%count)
        elif key in (Qt.Key.Key_Return,Qt.Key.Key_Enter) and 0<=row<count:
            if pressed:self.choose(row)
        else:return False
        event.accept()
        return True

    def eventFilter(self,obj,event):
        kind=event.type()
        if obj is self.field:
            if kind in (QEvent.Type.FocusOut,QEvent.Type.Hide,QEvent.Type.WindowDeactivate):self.dismiss()
            elif kind in (QEvent.Type.KeyPress,QEvent.Type.ShortcutOverride):return self.key_event(event)
        if kind==QEvent.Type.MouseButtonPress and isinstance(obj,QWidget):
            if obj is self.field:self.popup.setCurrentRow(-1)
            elif obj is self.popup.viewport():return event.button()!=Qt.MouseButton.LeftButton
            elif obj is not self.popup and not self.popup.isAncestorOf(obj):self.dismiss()
        if (kind in (QEvent.Type.Move,QEvent.Type.Resize) and isinstance(obj,QWidget)
                and (obj is self.anchor or obj.isAncestorOf(self.anchor)) and self.popup.isVisible()):
            self.popup.place(self.anchor)
        return False
