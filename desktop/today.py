"""An empty-desktop clock and a shared view of Ion's local Calendar and Tasks."""
from datetime import date, timedelta, datetime
from pathlib import Path

from PyQt6.QtCore import Qt, QTimer, QRectF, QDateTime, QSize
from PyQt6.QtGui import QPainter, QFont, QColor, QPen, QLinearGradient
from PyQt6.QtWidgets import (QWidget, QAbstractButton, QVBoxLayout, QHBoxLayout,
                             QSizePolicy, QLineEdit, QFrame, QLayout)
from common import simple, label, row, scrollbox, clear, tool, trim
from personal import uid, KINDS, shift_day, week_begin

CAL='ion.calendar.personal.v1'
TASKS='ion.tasks.v2'
INTEREST=(CAL,TASKS,'Today','Calendar')
ACCENT='#d4bfff'
EXPAND=QSizePolicy.Policy.Ignored
FIXED=QSizePolicy.Policy.Fixed


def records(api,day):
    events=api.get(CAL,{})
    if isinstance(events,dict):events=events.get('events',[])
    stamp=day.isoformat()
    scheduled=sorted([e for e in events if e.get('day')==stamp],key=lambda e:e.get('time',''))
    tasks=[t for t in api.get(TASKS,[]) if t.get('due')==stamp]
    return scheduled,tasks


def display_time(api):
    style=api.get('Today',{}).get('format','24-hour')
    now=QDateTime.currentDateTime()
    return now.toString('h:mm AP' if style=='12-hour' else 'HH:mm')


class DeskTime(QAbstractButton):
    """Deliberately transparent. The landscape remains the only background."""
    def __init__(self,host):
        super().__init__(host.area)
        self.host=host
        self.setAccessibleName('Open Today')
        self.setToolTip('Today  ·  Calendar and tasks')
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.clicked.connect(lambda:host.open('Today'))
        self.clock=QTimer(self)
        self.clock.timeout.connect(self.tick)
        self.host.api.changed.connect(self.changed)
        self.minute=None

    def changed(self,key):
        if key in INTEREST:
            self.minute=None
            self.update()

    def showEvent(self,event):
        self.tick()
        self.clock.start(2000)

    def hideEvent(self,event):
        self.clock.stop()

    def tick(self):
        minute=QDateTime.currentDateTime().toSecsSinceEpoch()//60
        if minute!=self.minute:
            self.minute=minute
            self.update()

    def enterEvent(self,event):self.update()
    def leaveEvent(self,event):self.update()

    def paintEvent(self,event):
        api=self.host.api
        h=self.height()
        w=self.width()
        p=QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.hasFocus() and self.testAttribute(Qt.WidgetAttribute.WA_KeyboardFocusChange):
            p.setPen(QPen(QColor('#d2bfff'),1))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(2,2,-2,-2),15,15)
        def line(text,y,size,weight,color):
            font=QFont(self.font())
            font.setWeight(weight)
            font.setPixelSize(round(size))
            p.setFont(font)
            p.setPen(QColor(color))
            p.drawText(14,y,text)
        today=date.today()
        day=today.strftime('%A, ')+str(today.day)+today.strftime(' %B')
        line(day,round(h*.2),max(15,h*.105),QFont.Weight.Medium,'#ddcafa')
        text=display_time(api)
        line(text,round(h*.71),h*(.47 if ' ' in text else .56),QFont.Weight.Light,
             ACCENT if self.underMouse() else '#f5efff')
        events,tasks=records(api,today)
        count=sum(t.get('state')!=2 for t in tasks)
        details=[]
        if events:details.append(str(len(events))+(' event' if len(events)==1 else ' events'))
        if count:details.append(str(count)+(' task' if count==1 else ' tasks'))
        line(('   ·   '.join(details) or 'Today')+'   ›',round(h*.91),max(14,h*.084),QFont.Weight.Medium,'#eadfff')

    def place(self):
        area=self.host.area
        size=int(trim(min(area.height()*.22,area.width()*.145),132,236))
        left=round(area.width()*.1)
        self.setGeometry(left,max(4,round(area.height()*.35-size*.5)),min(area.width()-left,size*3),size)
        self.setVisible(not self.host.layout_board and not self.host.clean and self.host.api.get('desktopClock',True))


class Weekday(QAbstractButton):
    def __init__(self,parent):
        super().__init__(parent)
        self.setSizePolicy(EXPAND,FIXED)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setCheckable(True)
        self.day=date.today()
        self.dots=[]

    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        chosen=self.isChecked()
        h=self.height()
        w=self.width()
        p.setBrush(QColor(ACCENT if chosen else '#433656' if self.underMouse() else '#272237'))
        p.setPen(QPen(QColor('#ad92dd'),1) if self.hasFocus() or self.day==date.today() else Qt.PenStyle.NoPen)
        p.drawRoundedRect(QRectF(1,1,w-2,h-2),min(12,w//3),min(12,w//3))
        p.setPen(QColor('#241931' if chosen else '#d9cdea'))
        f=self.font();f.setPixelSize(11 if w<70 else 13)
        p.setFont(f)
        p.drawText(QRectF(0,3,w,h*.37),Qt.AlignmentFlag.AlignCenter,self.day.strftime('%a')[:1 if w<44 else 3])
        f.setPixelSize(int(trim(h*.31,13,25)));f.setBold(True);p.setFont(f)
        p.drawText(QRectF(0,h*.35,w,h*.45),Qt.AlignmentFlag.AlignCenter,str(self.day.day))
        p.setPen(Qt.PenStyle.NoPen)
        for i,c in enumerate(self.dots):
            p.setBrush(QColor('#4b375f' if chosen else c))
            p.drawEllipse(QRectF(w*.5-2+(i-(len(self.dots)-1)/2)*6,h*.84,4,4))

    def enterEvent(self,event):self.update()
    def leaveEvent(self,event):self.update()


class Today(QWidget):
    def __init__(self,api,instance='Today'):
        super().__init__()
        self.api=api
        self.selected=self.today=date.today()
        self.setStyleSheet("""
        QPushButton#link {background:transparent;color:#d4bfff;border:none;padding:4px 7px;font-size:13px;}
        QPushButton#link:hover,QPushButton#link:focus {background:#403050;}
        QFrame#entry {background:#262136;border:1px solid #362c47;border-radius:11px}
        QLineEdit {background:#211c2f;border:1px solid #4f4168;border-radius:10px;padding:8px}
        QLineEdit:focus {border-color:#c9b2f8}
        """)
        self.root=QVBoxLayout(self)
        self.root.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        self.head=QHBoxLayout();self.root.addLayout(self.head)
        self.date=label('','heading');self.date.setWordWrap(False)
        self.date.setSizePolicy(EXPAND,FIXED)
        self.head.addWidget(self.date,1)
        self.back=self.link('‹',lambda:self.choose(shift_day(self.selected,-7)),'Previous week')
        self.now=self.link('Today',lambda:self.choose(date.today()),'Jump to today')
        self.next=self.link('›',lambda:self.choose(shift_day(self.selected,7)),'Next week')
        for b in [self.back,self.now,self.next]:
            if b!=self.now:b.setStyleSheet('font-size:19px;padding:0 6px;')
            self.head.addWidget(b)
        self.strip=QHBoxLayout()
        self.root.addLayout(self.strip)
        self.days=[Weekday(self) for _ in range(7)]
        for b in self.days:
            b.clicked.connect(lambda _,btn=b:self.choose(btn.day))
            self.strip.addWidget(b,1)
        self.caption=label('','group')
        self.caption.setStyleSheet('color:#d7c5f2;font-weight:600;font-size:13px;')
        self.caption.setWordWrap(False);self.caption.setSizePolicy(EXPAND,FIXED)
        self.event=self.link('+ Event',self.add_event,'New calendar event')
        self.focus=self.link('Focus',lambda:self.api.launch('Focus'),'Open focus timer')
        self.line=row(self.root,self.caption,self.event,self.focus);self.line.setStretch(0,1)
        self.entries=scrollbox(self.root)
        self.input=QLineEdit()
        self.input.setMaxLength(200)
        self.input.setAccessibleName('New task')
        self.input.returnPressed.connect(self.add_task)
        self.add=simple('+',self.add_task,primary=True)
        self.add.setAccessibleName('Save task');self.add.setFixedWidth(38)
        row(self.root,self.input,self.add)
        self.timer=QTimer(self)
        self.timer.timeout.connect(self.rollover)
        self.api.changed.connect(self.changed)
        self.refresh()

    @staticmethod
    def link(text,fn,tip):
        btn=simple(text,fn)
        btn.setToolTip(tip);btn.setAccessibleName(tip);btn.setObjectName('link')
        return btn

    def showEvent(self,event):
        self.rollover();self.timer.start(30000)
    def hideEvent(self,event):self.timer.stop()

    def rollover(self):
        now=date.today()
        if self.today!=now:
            if self.selected==self.today:self.selected=now
            self.today=now
            self.refresh()

    def changed(self,key):
        if key in INTEREST:self.refresh()

    def choose(self,day):
        self.selected=day
        self.refresh()

    def add_task(self):
        name=self.input.text().strip()
        if not name:self.input.setFocus();return
        task=dict(id=uid(),name=name,due=self.selected.isoformat(),state=0,star=False)
        self.api.set(TASKS,[*self.api.get(TASKS,[]),task])
        self.input.clear();self.input.setFocus()

    def toggle(self,ident):
        tasks=[dict(t) for t in self.api.get(TASKS,[])]
        for t in tasks:
            if t['id']==ident:
                t['state']=0 if t.get('state')==2 else 2
                self.api.set(TASKS,tasks)
                break

    def add_event(self):
        self.open_event(None)

    def open_event(self,ident):
        host=self.api.host
        # Prefer the active or visible Calendar before restoring a hidden copy.
        candidates=[host.current,*host.layout_board,*host.all_widgets]
        key=next((k for k in candidates if k.partition('#')[0]=='Calendar'),'Calendar')
        if key not in host.tiles:host.open('Calendar',True)
        if key not in host.tiles:return
        if key in host.minimized or (host.full and host.full!=key):
            if not host.resume_parked(key):return
            host.full=''
            host.switch_to(key)
        host.tiles[key].raise_()
        cal=host.tiles[key].body
        cal.select(self.selected)
        cal.edit(cal.find(ident) if ident else None,when=self.selected)

    def entry(self,item,task=False):
        frame=QFrame();frame.setObjectName('entry')
        line=QHBoxLayout(frame);line.setContentsMargins(9,5,9,5);line.setSpacing(7)
        done=task and item.get('state')==2
        fn=(lambda:self.toggle(item['id'])) if task else (lambda:self.open_event(item['id']))
        if task:
            check=simple('✓' if done else '',fn)
            check.setFixedSize(20,20)
            check.setAccessibleName('Reopen task' if done else 'Complete task')
            check.setStyleSheet('padding:0;border:1px solid #bda1e6;border-radius:10px;color:#ebdbff;')
            line.addWidget(check)
        else:
            stamp=label(item.get('time',''),'time')
            stamp.setStyleSheet('font-size:13px;font-weight:600;color:'+KINDS.get(item.get('kind'),ACCENT))
            line.addWidget(stamp)
        title=simple('',fn)
        title.setAccessibleName(item['name']);title.setToolTip(item['name'])
        title.setStyleSheet('text-align:left;padding:5px;border:none;background:transparent;color:'+('#a69ab8;text-decoration:line-through;' if done else '#f3efff;'))
        title.setSizePolicy(EXPAND,FIXED)
        title.setText(title.fontMetrics().elidedText(item['name'],Qt.TextElideMode.ElideRight,max(40,self.width()-135)).replace('&','&&'))
        line.addWidget(title,1)
        if task and item.get('star'):line.addWidget(label('★'))
        self.entries.addWidget(frame)

    def resizeEvent(self,event):
        w,h=self.width(),self.height()
        small=w<385 or h<300
        pad=8 if small else 18 if w<760 else 26
        self.root.setContentsMargins(pad,pad,pad,pad)
        self.root.setSpacing(4 if small else 10)
        self.strip.setSpacing(2 if small else 7)
        for b in self.days:b.setFixedHeight(44 if small else int(trim(h*.15,50,82)))
        self.date.setStyleSheet('font-weight:600;font-size:'+('15px' if small else '23px')+';color:#f4edff')
        self.focus.setVisible(w>=330)
        self.input.setVisible(h>=210)
        self.add.setVisible(h>=210)
        for b in self.days:b.setVisible(h>=175)
        self.refresh()

    def refresh(self):
        day=self.selected
        self.date.setText(day.strftime('%b %Y' if self.width()<385 else '%B %Y'))
        sunday=self.api.get('Calendar',{}).get('week')=='Sunday'
        first=week_begin(day,(day.weekday()+int(sunday))%7)
        for i,b in enumerate(self.days):
            b.day=first+timedelta(days=i)
            events,tasks=records(self.api,b.day)
            b.dots=([KINDS.get(e.get('kind'),ACCENT) for e in events]+['#edb6eb' for t in tasks if t.get('state')!=2])[:3]
            b.setChecked(day==b.day);b.setAccessibleName(b.day.strftime('%A %d %B'))
            b.setToolTip(b.accessibleName());b.update()
        events,tasks=records(self.api,day)
        title=day.strftime('%a ')+str(day.day)+day.strftime(' %b')
        self.caption.setText(title)
        self.input.setPlaceholderText('Add a task for '+('today' if day==date.today() else title)+'…')
        clear(self.entries)
        for e in events:self.entry(e)
        if not self.api.get('Today',{}).get('completed',True):
            tasks=[t for t in tasks if t.get('state')!=2]
        for t in sorted(tasks,key=lambda t:t.get('state')==2):self.entry(t,True)
        if not events and not tasks:
            empty=label('No events or tasks for this day.')
            empty.setContentsMargins(4,6,4,6)
            self.entries.addWidget(empty)

    def paintEvent(self,event):
        p=QPainter(self)
        g=QLinearGradient(0,0,self.width(),self.height())
        g.setColorAt(0,QColor('#292039'));g.setColorAt(.55,QColor('#1a1727'));g.setColorAt(1,QColor('#171521'))
        p.fillRect(self.rect(),g)
