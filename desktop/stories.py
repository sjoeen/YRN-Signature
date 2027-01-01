"""Stories rail with transient widget and portal-approved window previews."""
from common import *
from html import escape
from dataclasses import dataclass
from thumbnails import WindowPreview, can_preview

@dataclass
class Story:
    title:str
    source:str
    icon:QIcon
    selected:bool=False
    wid:str=''
    key:str=''
    page:QWidget|None=None

def rail_items(host,name):
    """Share one item per native client across previews, badges and menus."""
    group=host.groups.get(name,())
    browsers=host.browser_windows() if name=='Browser' else {}
    shown={browsers[w['id']] for w in group if w['id'] in browsers}
    keys=[key for key in host.all_widgets if key.partition('#')[0]==name and key not in shown]
    return group,keys,browsers

def stories(host,name):
    group,keys,browsers=rail_items(host,name)
    items=[]
    for w in group:
        key=browsers.get(w['id'],'')
        minimized=key and key in host.minimized
        prefix='Minimized  ·  ' if minimized else ''
        items.append(Story(prefix+' '.join(w['title'].split()),w['app'],host.links.icon(w),
                           w['active'] and not minimized,wid=w['id'],key=key))
    current=host.full or host.current
    for key in keys:
        if key not in host.tiles:continue
        body=host.tiles[key].body
        icon=host.api.icon(name)
        prefix='Minimized  ·  ' if key in host.minimized else ''
        if name=='Browser' and isinstance(getattr(body,'tabs',None),QTabBar) and hasattr(body,'stack'):
            for i in range(body.tabs.count()):
                thumb=body.tabs.tabIcon(i)
                page=body.stack.widget(i)
                if page is None:continue
                video=getattr(body,'video',None)
                if video and page is video.slot:page=video.view
                items.append(Story(prefix+(body.tabs.tabText(i).replace('&&','&') or 'New tab'),'Horizon',
                                   icon if thumb.isNull() else thumb,key==current and i==body.tabs.currentIndex(),key=key,page=page))
        else:
            items.append(Story(prefix+key.replace('#','  '),'Widget',icon,key==current,key=key,page=body))
    return items

def present(host,item):
    if item.wid:
        if not host.present_window(item.wid):host.toast('That window has closed.')
        return
    if item.key not in host.tiles or item.page is None or sip.isdeleted(item.page):return
    body=host.tiles[item.key].body
    if body is not item.page:
        if not hasattr(body,'stack'):return
        # The WebEngine view temporarily lives outside its tab during playback.
        # Resolve its current position even if fullscreen changed with the shelf open.
        video=getattr(body,'video',None)
        i=body.stack.indexOf(video.slot if video and item.page is video.view else item.page)
        if i<0 or not host.resume_parked(item.key):return
        body.tabs.setCurrentIndex(i)
    host.switch_to(item.key)
    if not sip.isdeleted(item.page) and body is not item.page:
        edit=next((w for w in item.page.findChildren(QLineEdit) if w.isVisible() and w.isEnabled()),None)
        (edit or item.page).setFocus()

def paint_button(button):
    host=button.host
    key=button.name
    group,keys,browsers=rail_items(host,key)
    is_app=button.app_button
    count=len(group)
    for k in keys:
        body=getattr(host.tiles.get(k),'body',None)
        tabs=getattr(body,'tabs',None)
        count+=tabs.count() if key=='Browser' and isinstance(tabs,QTabBar) else 1
    current=host.full or host.current
    active=(any(w['active'] for w in group) or current in keys or current in browsers.values() or
            (host.shelf.isVisible() and host.shelf.name==key) or
            (key=='tile' and host.pair) or (key=='desk' and host.clean))
    p=QPainter(button)
    p.setRenderHints(QPainter.RenderHint.Antialiasing|QPainter.RenderHint.SmoothPixmapTransform)
    cx,cy=button.width()/2,button.height()/2
    d=max(6,min(46,button.height()-4))
    r=QRectF(cx-d/2,cy-d/2,d,d)
    p.setPen(Qt.PenStyle.NoPen)
    if is_app:
        floating=host.api.get('floatingRail',True)
        gradient=QLinearGradient(r.topLeft(),r.bottomRight())
        for position,color in [(0,'#ffe3b9'),(.35,'#f1abd3'),(.65,'#d69aff'),(1,'#9f8eff')]:
            gradient.setColorAt(position,QColor(color))
        if active or button.hasFocus() or host.unread(key):
            p.setPen(QPen(QBrush(gradient),2.35))
        elif not floating:p.setPen(QPen(QColor('#b8a6d4' if count else '#8c7aa6'),1.4 if count else 1.0))
        if p.pen().style()!=Qt.PenStyle.NoPen:p.drawEllipse(r)
        p.setPen(Qt.PenStyle.NoPen)
        inset=3.6 if d>26 else 2.4
        inside=r.adjusted(inset,inset,-inset,-inset)
        if not floating and not host.api.get('clearRail',False):
            p.setBrush(QColor('#57446f' if active else '#2b223b'));p.drawEllipse(inside)
        if count and not active:
            p.setBrush(QColor('#e4d3ff'));p.drawEllipse(QPointF(r.left()-4.5,cy),1.7,1.7)
    if button.hover or (not is_app and (active or button.hasFocus())):
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(213,182,255,int(25+button.hover*31)));p.drawEllipse(r)
    if key=='controls':
        size=round(d*.96+button.hover*1.5)
        icon=host.api.icon('workspace')
    else:
        size=round(d*(.75 if key=='J.A.R.V.I.S' else .51 if is_app else .59)+button.hover*1.5)
        icon=host.links.icon(group[0]) if group and key.startswith('@') else host.api.icon('switcher' if key=='layouts' else key)
    icon.paint(p,QRect(round(cx-size/2),round(cy-size/2),size,size))
    if count>1 or host.unread(key):
        n=15 if count>1 else 9
        badge=QRectF(r.right()-n*.62,max(0,r.top()-1),n,n)
        p.setPen(QPen(QColor('#271b38'),1))
        p.setBrush(QColor('#f0ceff' if count>1 else '#f6afd8'));p.drawEllipse(badge)
        if count>1:
            f=p.font();f.setPixelSize(10 if count<10 else 8);f.setBold(True)
            p.setFont(f);p.setPen(QColor('#23162d'));p.drawText(badge,C,str(count) if count<100 else '99')

        if count>1 and host.unread(key):
            p.setPen(QPen(QColor('#271b38'),1))
            p.setBrush(QColor('#f6afd8'))
            p.drawEllipse(QPointF(r.right()-2,r.bottom()-3),4,4)

class Preview(QAbstractButton):
    def __init__(self,shelf,item):
        super().__init__(shelf)
        self.shelf=shelf;self.item=item
        self.setAccessibleName(item.title)
        hint='<br>Ctrl+wheel to switch app tabs' if item.wid else ''
        self.setToolTip('<qt>'+escape(item.title[:240])+hint+'</qt>')
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.clicked.connect(self.open)
        self.preview=QPixmap()
        self.stream=None
        if can_preview(shelf.host,item.wid):
            self.live=QPushButton('Live preview',self)
            self.live.setAccessibleName('Preview window with KDE')
            self.live.setToolTip('Choose this window in KDE. Escape ends the local preview.   P')
            self.live.setCursor(Qt.CursorShape.PointingHandCursor)
            self.live.setStyleSheet('QPushButton{font-size:11px;color:#f5eaff;background:#48345f;border:1px solid #9176af;border-radius:10px;padding:0}QPushButton:hover,QPushButton:focus{background:#65507c;border-color:#e5ccff}')
            self.live.setGeometry(39,62,104,22)
            self.live.clicked.connect(self.toggle_preview)
        page=item.page
        if page is not None and not sip.isdeleted(page) and page.width()>24 and page.height()>20:
            self.preview=page.grab().scaled(360,210,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation)
    def toggle_preview(self):
        if self.stream:
            self.stream.close()
        elif self.isVisible() and can_preview(self.shelf.host,self.item.wid):
            self.shelf.request_preview(self.item.wid)
    def begin_preview(self,stream):
        self.stream=stream
        self.live.setText('Stop')
        self.live.setAccessibleName('Stop window preview')
        self.live.setToolTip('Stop window preview   P')
        self.live.setGeometry(125,10,44,22)
        self.setFocus()
    def end_preview(self):
        self.stream=None
        self.preview=QPixmap()
        self.live.setText('Live preview')
        self.live.setAccessibleName('Preview window with KDE')
        self.live.setToolTip('Choose this window in KDE. Escape ends the local preview.   P')
        self.live.setGeometry(39,62,104,22)
        self.update()
    def hideEvent(self,e):
        if self.stream:self.stream.close()
        super().hideEvent(e)
    def open(self):
        self.shelf.dismiss()
        present(self.shelf.host,self.item)
    def enterEvent(self,e):
        self.raise_();self.update();super().enterEvent(e)
    def leaveEvent(self,e):self.update();super().leaveEvent(e)
    def focusInEvent(self,e):self.raise_();self.update();super().focusInEvent(e)
    def wheelEvent(self,e):
        if e.modifiers()==MOD.ControlModifier and self.item.wid:
            delta=wheel_delta(self,e)
            if delta:self.shelf.host.external_tab(self.item.wid,-delta)
            e.accept()
        else:super().wheelEvent(e)
    def keyPressEvent(self,e):
        if e.key() in (Key.Key_Left,Key.Key_Right):
            self.shelf.step(1 if e.key()==Key.Key_Right else -1)
        elif e.key()==Key.Key_P and not e.modifiers() and hasattr(self,'live'):
            self.toggle_preview()
        elif e.key() in (Key.Key_Enter,Key.Key_Return):self.open()
        else:super().keyPressEvent(e)
    def contextMenuEvent(self,e):
        self.shelf.dismiss()
        self.shelf.host.rail_menu(self.shelf.name,e.globalPos())

    def paintEvent(self,e):
        p=QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing|QPainter.RenderHint.SmoothPixmapTransform)
        hover=self.underMouse() or self.hasFocus()
        r=QRectF(self.rect()).adjusted(1,1,-1,-1)
        p.setPen(QPen(QColor('#ead9ff' if hover else '#87729f' if self.item.selected else '#58476d'),1.4 if hover else 1))
        p.setBrush(QColor('#3a2c50' if hover else '#231d32'));p.drawRoundedRect(r,14,14)
        inner=r.adjusted(6,6,-6,-34)
        path=QPainterPath();path.addRoundedRect(inner,9,9);p.save();p.setClipPath(path)
        bg=QLinearGradient(inner.topLeft(),inner.bottomRight())
        bg.setColorAt(0,QColor('#493958'));bg.setColorAt(1,QColor('#1c192d'));p.fillRect(inner,bg)
        if not self.preview.isNull():
            sz=self.preview.size().scaled(inner.size().toSize(),Qt.AspectRatioMode.KeepAspectRatioByExpanding)
            area=QRect(QPoint(),sz);area.moveCenter(inner.center().toPoint())
            if area.height()>inner.height() and self.item.source=='Widget':area.moveTop(round(inner.top()))
            p.drawPixmap(area,self.preview)
        else:
            # Retain icon and title before permission, on cancel and after Stop.
            center=int(inner.center().x())
            self.item.icon.paint(p,QRect(center-19,round(inner.y())+13,38,38))
            if not hasattr(self,'live'):
                p.setPen(QColor('#e5d7fb'));f=p.font();f.setPixelSize(12);p.setFont(f)
                p.drawText(inner.adjusted(2,49,-2,0),C,p.fontMetrics().elidedText(self.item.source,Qt.TextElideMode.ElideRight,int(inner.width()-7)))
        p.restore()
        p.setPen(QColor('#f5f1ff'));f=p.font();f.setPixelSize(12);f.setWeight(QFont.Weight.DemiBold);p.setFont(f)
        p.drawText(12,self.height()-14,p.fontMetrics().elidedText(self.item.title,Qt.TextElideMode.ElideRight,self.width()-24))
        if self.item.selected:
            p.setPen(Qt.PenStyle.NoPen);p.setBrush(QColor('#d5acff'))
            p.drawRoundedRect(QRectF(20,self.height()-5,self.width()-40,3),1.5,1.5)

class StoryShelf(QWidget):
    def __init__(self,host):
        super().__init__(host)
        self.host=host;self.cards=[];self.name='';self.anchor=None
        self.pending=None
        self.delay=QTimer(self);self.delay.setSingleShot(True);self.delay.timeout.connect(self.peek)
        self.leave=QTimer(self);self.leave.setSingleShot(True);self.leave.timeout.connect(self.dismiss)
        self.hide()
    def request_preview(self,wid):
        if self.pending:self.pending.close()
        self.dismiss()
        self.pending=WindowPreview(self,wid)
        self.pending.start()
    def return_to_preview(self,stream):
        # A desktop portal window may have rebuilt the rail. Resolve by the
        # original KWin id rather than retaining a deleted card or button.
        if self.pending is not stream or self.isVisible() or not can_preview(self.host,stream.wid):
            return None
        self.pending=None
        for button in self.host.buttons:
            if not button.isVisible() or button.name not in self.host.groups:continue
            group=stories(self.host,button.name)
            index=next((i for i,w in enumerate(group) if w.wid==stream.wid),None)
            if index is None:continue
            self.anchor=button
            capacity=max(1,min(5,(self.host.width()-90)//176))
            self.peek(True,(index//capacity)*capacity)
            for card in self.cards:
                if card.item.wid==stream.wid and hasattr(card,'live'):
                    card.begin_preview(stream)
                    return card
        return None
    def watch(self,button):
        self.leave.stop()
        if self.isVisible() and self.name!=button.name:self.dismiss()
        self.anchor=button
        self.delay.start(310)
    def away(self):
        self.delay.stop()
        if self.isVisible():self.leave.start(310)
    def enterEvent(self,e):self.leave.stop();super().enterEvent(e)
    def leaveEvent(self,e):
        if any(c.stream for c in self.cards) or not self.isAncestorOf(QApplication.focusWidget()):
            self.away()
        super().leaveEvent(e)
    def dismiss(self):
        self.delay.stop();self.leave.stop()
        if self.isVisible() and self.anchor and not sip.isdeleted(self.anchor) and self.isAncestorOf(QApplication.focusWidget()):
            self.anchor.setFocus()
        self.hide()
        if self.anchor and not sip.isdeleted(self.anchor):self.anchor.update()
        for card in self.cards:card.hide();card.deleteLater()
        self.cards=[]
    def peek(self,keyboard=False,offset=0):
        h=self.host
        anchor=self.anchor
        if not anchor or sip.isdeleted(anchor) or not anchor.isVisible() or h.panel or h.center.isVisible() or QApplication.activePopupWidget():return
        if not keyboard and not offset and (not anchor.underMouse() or QApplication.mouseButtons()!=Qt.MouseButton.NoButton):return
        items=stories(h,anchor.name)
        if not items:return
        self.dismiss()
        self.name=anchor.name
        self.total=len(items)
        self.capacity=max(1,min(5,(h.width()-90)//176))
        self.offset=max(0,min(offset,self.total-1))
        page=items[self.offset:self.offset+self.capacity]
        self.heading=(items[0].source if anchor.name.startswith('@') else anchor.name)+'   ·   '+str(self.total)+(' open' if self.total>1 else '')
        if self.capacity<self.total:self.heading+='     '+str(self.offset+1)+'–'+str(self.offset+len(page))+'    ↔'
        for n,item in enumerate(page):
            card=Preview(self,item)
            card.setGeometry(13+n*174,35+n*9,182,123)
            self.cards.append(card)
        for card in reversed(self.cards):card.show();card.raise_()
        height=164+(len(page)-1)*9
        y=trim(anchor.y()+anchor.height()//2-height//2,4,h.height()-height-4)
        self.setGeometry(53,y,211+174*(len(page)-1),height)
        self.show();self.raise_();anchor.update()
        if keyboard:self.cards[0].setFocus()
        elif h.motion:animate(self,b'pos',QPoint(45,y+3),QPoint(53,y),140)
    def step(self,delta):
        if not self.cards:return
        i=next((i for i,c in enumerate(self.cards) if c.hasFocus()),None)
        if i is None:i=next((i for i,c in enumerate(self.cards) if c.underMouse()),0)
        index=(self.offset+i+delta)%self.total
        if not self.offset<=index<self.offset+len(self.cards):
            self.peek(True,(index//self.capacity)*self.capacity)
        if 0<=index-self.offset<len(self.cards):self.cards[index-self.offset].setFocus()
    def wheelEvent(self,e):
        delta=wheel_delta(self,e)
        if not delta:e.accept();return
        direction=-delta
        if e.modifiers()==MOD.ControlModifier:
            pointed=self.childAt(e.position().toPoint())
            card=next((c for c in self.cards if c==pointed or (pointed and c.isAncestorOf(pointed))),None)
            if card is None:card=next((c for c in self.cards if c.underMouse() or c.hasFocus()),None)
            if card and card.item.wid:
                self.host.external_tab(card.item.wid,direction)
                e.accept()
                return
        self.step(direction)
        e.accept()
    def paintEvent(self,e):
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing)
        font=p.font();font.setPixelSize(12);font.setWeight(QFont.Weight.DemiBold);p.setFont(font)
        text=p.fontMetrics().elidedText(self.heading,Qt.TextElideMode.ElideRight,self.width()-30)
        p.setPen(Qt.PenStyle.NoPen);p.setBrush(QColor(35,29,50,238))
        p.drawRoundedRect(QRectF(13,4,p.fontMetrics().horizontalAdvance(text)+22,26),11,11)
        p.setPen(QColor('#f7f0ff'));p.drawText(24,22,text)
