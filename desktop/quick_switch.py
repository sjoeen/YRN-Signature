"""Bottom layout picker. Thumbnails reflect the saved positions, without capturing windows."""
from common import *
from workspace import saved_board, caption, kind
from copy import deepcopy
from html import escape


def snapshot(host):
    # Linked windows are session-only. Even their titles and positions stay out of presets.
    return dict(board=saved_board(host.board), free=host.free,
                bounds=deepcopy({k:v for k,v in host.bounds.items() if kind(k)!='Window'}),
                splits=deepcopy(host.splits))


def rectangles(item):
    board=saved_board(item.get('board',[]))
    count=len(board)
    if item.get('free'):
        for i,key in enumerate(board):
            default={'Today':[.06,.12,.37,.54],'Focus':[.49,.12,.29,.48]}.get(key,[.06*i,.06*i,.53,.55])
            x,y,w,h=item.get('bounds',{}).get(key,default)
            yield (trim(x,0,1-w),trim(y,0,1-h),trim(w,0,1),trim(h,0,1))
    elif count==1:
        yield (0,0,1,1)
    elif count>1:
        columns=3 if count>4 else 2
        defaults=[1/3,2/3,.5] if columns==3 else [.5,.5]
        cuts=item.get('splits',{}).get(str(count),defaults)
        if len(cuts)!=columns:cuts=defaults
        xs=[0,*cuts[:-1],1]
        ys=[0,cuts[-1],1] if count>2 else [0,1]
        span=int(count in (3,5))
        if span:yield (0,0,xs[1],1)
        for i in range(count-span):
            y,x=divmod(i,columns-span)
            x+=span
            yield (xs[x],ys[y],xs[x+1]-xs[x],ys[y+1]-ys[y])


def signature(item):
    return (saved_board(item.get('board',[])),bool(item.get('free')),list(rectangles(item)))


class LayoutCard(QPushButton):
    def __init__(self,strip,index,item,active):
        super().__init__(item['name'],strip)
        self.item=item
        self.active=active
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        names=' · '.join(map(caption,saved_board(item.get('board',[])))) or 'Empty desktop'
        self.setAccessibleName(item['name'])
        self.setAccessibleDescription(('Active. ' if active else '')+names)
        self.setToolTip('<qt>'+escape(item['name'])+'<br>'+escape(names)+'<br>Right-click to edit</qt>')
        self.clicked.connect(lambda:strip.apply_item(item))
        self.edit=LayoutAction('Edit')
        self.edit.clicked.connect(lambda:strip.edit_item(index))
        self.edit.setCursor(Qt.CursorShape.PointingHandCursor)
        self.edit.setParent(self)
        self.edit.setAccessibleName('Edit '+item['name'])
        self.edit.setToolTip('Rename, replace or delete')
        self.edit.setIcon(strip.host.api.icon('more'))
        self.edit.setIconSize(QSize(17,17))
        self.edit.setFixedSize(24,21)
        self.edit.setStyleSheet('QPushButton {padding:0px 1px 0px 2px;border:1px solid transparent;background:#3b314e;border-radius:7px} QPushButton:hover,QPushButton:focus{background:#594572;border-color:#b295d9}')
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def resizeEvent(self,event):
        self.edit.move(self.width()-30,self.height()-26)

    def contextMenuEvent(self,event):
        self.edit.click()

    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r=QRectF(self.rect()).adjusted(1,1,-1,-1)
        p.setPen(QPen(QColor('#e2c8ff' if self.hasFocus() else '#c8a1f9' if self.active else '#75608d' if self.underMouse() else '#493c5e'),1.7 if self.hasFocus() or self.active else 1))
        p.setBrush(QColor('#60457c' if self.isDown() else '#49365f' if self.active else '#392e4c' if self.underMouse() else '#2b243b'))
        p.drawRoundedRect(r,12,12)
        thumb=r.adjusted(9,7,-9,-29)
        tints=['#d6bcff','#a487d8','#755b9e','#b49ae1','#9576be','#e4cdff']
        p.setPen(QPen(QColor('#30253f'),1))
        for i,(x,y,w,h) in enumerate(rectangles(self.item)):
            pane=QRectF(thumb.left()+x*thumb.width(),thumb.top()+y*thumb.height(),w*thumb.width(),h*thumb.height()).adjusted(1.5,1.5,-1.5,-1.5)
            p.setBrush(QColor(tints[i]))
            if pane.isValid():p.drawRoundedRect(pane,3,3)
        if not self.item.get('board'):
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor('#9c88bd'),1.5,Qt.PenStyle.DashLine))
            p.drawRoundedRect(thumb.adjusted(2,2,-2,-2),4,4)
        font=p.font()
        font.setPixelSize(12)
        font.setWeight(QFont.Weight.DemiBold)
        p.setFont(font)
        x=11
        if self.active:
            y=self.height()-16
            p.setPen(QPen(QColor('#a2efcf'),1.9,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap))
            p.drawLine(x,y,x+3,y+3)
            p.drawLine(x+3,y+3,x+9,y-4)
            x+=15
        title=QRect(x,self.height()-27,max(0,self.width()-x-33),22)
        p.setPen(QColor('#f5eeff'))
        p.drawText(title,L|V,p.fontMetrics().elidedText(self.text(),Qt.TextElideMode.ElideRight,title.width()))


class LayoutAction(QPushButton):
    def paintEvent(self,event):
        opt=QStyleOptionButton()
        self.initStyleOption(opt)
        opt.text=''
        p=QStylePainter(self)
        p.drawControl(QStyle.ControlElement.CE_PushButton,opt)


class QuickSwitch(QFrame):
    def __init__(self,host,presets,apply_item,edit_item,message):
        super().__init__(host.modal)
        self.host=host
        self.apply_item=apply_item
        self.edit_item=edit_item
        self.setObjectName('quickSwitch')
        self.setAccessibleName('Desktop layouts')
        self.setStyleSheet('QFrame#quickSwitch {background:#211c30;border:1px solid #716085;border-radius:19px}')
        self.add=LayoutAction('+  Save current')
        self.add.clicked.connect(lambda:edit_item())
        self.add.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add.setParent(self)
        self.add.setAccessibleName('Save current layout')
        self.add.setToolTip('Save current layout' if len(presets)<6 else 'Six saved layouts. Edit a layout to replace or remove it.')
        self.add.setEnabled(len(presets)<6)
        self.add.setFixedSize(48,48)
        self.add.setIcon(host.api.icon('desk'))
        self.add.setIconSize(QSize(23,23))
        self.add.setStyleSheet('QPushButton {background:#584776;border:1px solid transparent;border-radius:12px;padding:0px 0px 0px 2px;} QPushButton:hover,QPushButton:focus{border-color:#dfc9ff;background:#73569d} QPushButton:disabled{background:#342c47}')
        self.plus=QLabel('+',self.add)
        self.plus.setAlignment(C)
        self.plus.setGeometry(31,2,15,15)
        self.plus.setStyleSheet('background:#d6bcff;color:#271d36;border-radius:7px;font-weight:bold;font-size:14px')
        self.plus.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.plus.setVisible(self.add.isEnabled())
        now=signature(snapshot(host))
        selected=getattr(host,'lastLayoutName','')
        matches=[i for i,item in enumerate(presets) if not host.linked and signature(item)==now]
        chosen=next((i for i in matches if presets[i]['name']==selected),matches[0] if matches else None)
        active=None
        self.cards=[]
        for i,item in enumerate(presets):
            match=i==chosen
            card=LayoutCard(self,i,item,match)
            self.cards.append(card)
            if match:active=card
        for w in self.findChildren(QPushButton):w.installEventFilter(self)
        self.initial=active or (self.cards[0] if self.cards else self.add)
        self.empty=label('Save your first layout')
        self.empty.setParent(self)
        self.empty.setVisible(not self.cards)
        self.feedback=label(message or (active.text()+' active' if active else 'Choose a layout' if self.cards else 'No saved layouts'))
        self.feedback.setParent(host.modal)
        self.feedback.setAlignment(C)
        self.feedback.setStyleSheet('background:#584475;color:#f6f0ff;border:1px solid #7e659f;border-radius:18px;padding:8px 20px;font-weight:600;font-size:13px')
        if active and not message:self.feedback.setText('✓   '+self.feedback.text())

    def place(self):
        limit=max(1,self.host.width()-26)
        count=len(self.cards)
        self.columns=max(1,min(count,(limit-82)//105))
        rows=max(1,(count+self.columns-1)//self.columns)
        self.columns=max(1,(count+rows-1)//rows)
        width=min(limit,82+151*self.columns if count else 240)
        gap=7
        height=min(95,max(46,(self.host.height()-116)//rows))
        self.setGeometry((self.host.width()-width)//2,self.host.height()-height*rows-34,width,height*rows+13)
        self.add.move(13,(self.height()-self.add.height())//2)
        self.empty.setGeometry(72,8,width-85,self.height()-16)
        for i,card in enumerate(self.cards):
            rowno,col=divmod(i,self.columns)
            start=72+col*(width-75)//self.columns
            end=72+(col+1)*(width-75)//self.columns
            card.setGeometry(start,10+height*rowno,end-start-gap,height-gap)
        self.feedback.setMaximumWidth(limit)
        self.feedback.setWordWrap(False)
        self.feedback.ensurePolished()
        self.feedback.setWordWrap(self.feedback.sizeHint().width()>limit)
        self.feedback.adjustSize()
        self.feedback.move((self.host.width()-self.feedback.width())//2,self.y()-self.feedback.height()-14)

    def eventFilter(self,watched,event):
        if event.type()!=QEvent.Type.KeyPress or event.modifiers()!=MOD.NoModifier:return False
        key=event.key()
        if key in (Key.Key_Return,Key.Key_Enter):
            if not event.isAutoRepeat():watched.click()
            return True
        if not self.cards:return False
        index=next((i for i,c in enumerate(self.cards) if c is watched or c.edit is watched),-1)
        steps={Key.Key_Left:-1,Key.Key_Right:1,Key.Key_Up:-self.columns,Key.Key_Down:self.columns}
        if key in steps:
            offset=steps[key]
            if index<0:index=-offset if offset>0 else 0
            self.cards[(index+offset)%len(self.cards)].setFocus()
            return True
        if key==Key.Key_E and index>=0:
            self.cards[index].edit.click()
            return True
        return False


class LayoutFeedback(QFrame):
    """One-shot reversible layout action, discarded on the next desktop change."""
    def __init__(self,host,message,undo):
        super().__init__(host)
        self.host=host
        self.setObjectName('layoutFeedback')
        self.setStyleSheet('QFrame#layoutFeedback{background:#584475;border:1px solid #866aa8;border-radius:20px} QPushButton {padding:4px 13px;border-radius:14px;background:#332941;border:1px solid transparent;color:#ebdcff;font-size:13px} QPushButton:hover,QPushButton:focus{background:#433755;border-color:#d5bfff}')
        content=QHBoxLayout(self)
        content.setContentsMargins(15,5,6,5)
        check=label('✓')
        check.setStyleSheet('color:#a2efcf;font-size:16px;font-weight:600')
        self.message=label(message)
        self.message.setStyleSheet('color:#f3efff;font-weight:600;font-size:13px')
        self.message.setWordWrap(False)
        self.message.ensurePolished()
        self.message.setToolTip(escape(message))
        self.full_message=message
        self.undo=simple('Undo',lambda:(self.dismiss(),undo()))
        self.undo.setAccessibleName('Undo layout')
        for w in (check,self.message,self.undo):content.addWidget(w)
        self.place()
        self.timer=QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.dismiss)
        self.timer.start(6500)
        self.host.api.changed.connect(self.changed)
        self.show()
        self.raise_()
        if host.motion:animate(self,b'pos',self.pos()+QPoint(0,12),self.pos(),140)

    def place(self):
        animation=getattr(self,'_fadeAnim',None)
        if animation:animation.stop()
        width=max(0,min(380,self.host.width()-160))
        self.message.setText(self.message.fontMetrics().elidedText(self.full_message,Qt.TextElideMode.ElideMiddle,width))
        self.adjustSize()
        self.move((self.host.width()-self.width())//2,max(0,self.host.height()-self.height()-28))

    def changed(self,key):
        if key in ('board','free','bounds','splits') and self.isVisible():self.dismiss()

    def dismiss(self):
        self.timer.stop()
        self.hide()
        if getattr(self.host,'layoutFeedback',None) is self:self.host.layoutFeedback=None
        self.deleteLater()
