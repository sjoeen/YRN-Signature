"""Ion Horizon new-tab page. The mountain illustration and controls are local."""
import shutil
from urllib.parse import urlsplit
from common import *
from personal import Browser, Button, DEFAULT_SITES, icon, key, slideIndex


APPS_ROW=('Files','Notes','Calendar','Focus')


def dark_icon(pic):
    image=pic.pixmap(QSize(44,44))
    p=QPainter(image)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
    p.fillRect(image.rect(),QColor('#352648'))
    p.end()
    return QIcon(image)


class Dictation(QDialog):
    """Explicit, cancellable local transcription. Never submit a search automatically."""
    def __init__(self,host,model):
        super().__init__(host)
        self.model=model
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setWindowTitle('Offline search dictation')
        self.text=label('Record up to 10 seconds on this laptop. Review the words before searching. The temporary audio will be deleted.')
        self.text.setMaximumWidth(322)
        layout=QVBoxLayout(self)
        layout.addWidget(self.text)
        self.start=simple('Record 10 seconds',self.record,primary=True)
        row(layout,simple('Cancel',self.reject),self.start)
        self.proc=QProcess(self)
        self.proc.finished.connect(self.finished_step)
        self.proc.errorOccurred.connect(self.failed)
        self.timer=QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.failed)
        self.temp=None
        self.finished.connect(self.cleanup)

    def record(self):
        self.start.hide()
        self.temp=QTemporaryDir()
        if not self.temp.isValid():
            self.failed()
            return
        self.path=self.temp.filePath('voice.wav')
        self.text.setText('Listening…')
        self.decoding=False
        self.timer.start(15000)
        self.proc.start('arecord',['-q','-t','wav','-r','16000','-c','1','-f','S16_LE','-d','10',self.path])

    def failed(self,*_):
        if self.isVisible() and self.temp:
            self.parentWidget().api.toast('Dictation stopped. Check the microphone and the local model.')
            self.reject()

    def finished_step(self,code,status):
        if not self.isVisible() or not self.temp:return
        if code or status!=QProcess.ExitStatus.NormalExit:
            self.failed()
            return
        if not self.decoding:
            self.decoding=True
            self.text.setText('Transcribing…')
            self.timer.start(60000)
            self.proc.start('whisper-cli',['-m',str(self.model),'-np','-nt','-f',self.path])
        else:
            words=bytes(self.proc.readAllStandardOutput()).decode('utf8','replace').strip()
            host=self.parentWidget()
            if words:host.q.insert(words)
            else:host.api.toast('No speech recognized.')
            self.accept()
            host.q.setFocus()

    def cleanup(self):
        self.timer.stop()
        temp,self.temp=self.temp,None
        if self.proc.state()!=QProcess.ProcessState.NotRunning:
            self.proc.kill()
            self.proc.waitForFinished(350)
        if temp:temp.remove()


class Horizon(Browser):
    """Share history, focus and site preferences with the external launcher."""
    def __init__(self,api,navigate,submit_text):
        QWidget.__init__(self)
        self.api=api
        self.visit=navigate
        self.submit_text=submit_text
        self.visits=[s for s in api.get('horizon.visits',[]) if self.valid(s)][:18]
        if not hasattr(api,'horizonSky'):
            api.horizonSky=QPixmap(str(ROOT/'browser_horizon.svg'))
        self.sky=api.horizonSky
        self.setStyleSheet("""
          QWidget#searchBox {background:#fff9ff;border-radius:24px}
          QPushButton#searchAction {background:transparent;border:none;padding:0;border-radius:15px}
          QPushButton#searchAction:hover,QPushButton#searchAction:focus {background:#ebdff8}
          QLineEdit#query {background:transparent;border:none;padding:1px 2px;color:#2f2244;
             font-size:16px;placeholder-text-color:#514067}
          QPushButton#history {background:rgba(35,26,53,165);border:1px solid rgba(219,196,255,40);
             border-radius:13px;font-size:12px;color:#f7f2ff;padding:2px}
          QPushButton#history:hover,QPushButton#history:focus {background:#4b3d68;border-color:#d4baff}
        """)
        self.title=QLabel('',self)
        self.title.setAlignment(C)
        self.title.setStyleSheet('font-weight:650;color:#f9f3ff')
        self.search=QWidget(self)
        self.search.setObjectName('searchBox')
        self.q=QLineEdit(self.search)
        self.q.setObjectName('query')
        self.q.setPlaceholderText('Search the web')
        self.q.setAccessibleName('Search the web')
        self.attach_suggestions(self.q,api,lambda url:self.visit(url),self.search)
        self.q.returnPressed.connect(self.submit)
        self._slash=key(self,'/',self.focusQuery)
        self.q.installEventFilter(self)
        def action(pic,tip,fn):
            button=Button('',fn,tip,h=31,w=31)
            button.setParent(self.search)
            button.setObjectName('searchAction')
            button.setIcon(pic)
            button.setIconSize(QSize(20,20))
            return button
        self.go=action(icon('Search','#352648'),'Search or open address',self.submit)
        self.mic=action(dark_icon(api.icon('mic')),'Dictate a search offline',self.dictate)
        self.resume=Button('',self.openLatest,'Resume last visit',h=26)
        self.resume.setParent(self)
        self.resume.setObjectName('history')
        self.recent=Button('',self.history,'Recent sites',h=26,w=28)
        self.recent.setParent(self)
        self.recent.setIcon(icon('Recent'))
        self.recent.setObjectName('history')
        self.buttons=[]
        self.appButtons={}
        self.clockTimer=QTimer(self)
        self.clockTimer.timeout.connect(self.clock)
        self.clockTimer.setInterval(10000)
        self.refresh()
        api.changed.connect(self.changed)

    def submit(self):
        if not self.q.text().strip():
            self.focusQuery()
            return
        self.submit_text(self.q.text())

    def hideEvent(self,e):
        for d in self.findChildren(Dictation):
            if d.isVisible():d.reject()
        self.clockTimer.stop()
        QWidget.hideEvent(self,e)

    def showEvent(self,e):
        self.sizeContents()
        QWidget.showEvent(self,e)

    def dictate(self):
        model=Path.home()/'.local/share/ion/voice-model.bin'
        if backend.DEV or not (shutil.which('arecord') and shutil.which('whisper-cli') and model.is_file()):
            self.q.setFocus()
            self.api.toast('Offline dictation needs arecord, whisper-cli and a local voice model.')
            return
        Dictation(self,model).open()

    def clock(self):
        self.title.setText(QDateTime.currentDateTime().toString('HH:mm  ·  d MMM') if self.clockTimer.isActive() else '')

    def paintEvent(self,e):
        p=QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        r=QPainterPath()
        r.addRoundedRect(QRectF(self.rect()),11,11)
        r.addRect(QRectF(0,0,self.width(),min(15,self.height())))
        r.setFillRule(Qt.FillRule.WindingFill)
        p.setClipPath(r)
        if not self.prefs.get('scene',True) or self.sky.isNull():
            p.fillRect(self.rect(),QColor('#211c30'))
            return
        p.drawPixmap(self.rect(),self.sky)
        radius=min(self.width()*.03,self.height()*.054)
        x=max(self.width()*.78,self.search.geometry().right()+radius*.38)
        x=min(x,self.width()-radius-12)
        y=min(self.height()*.452,self.search.y()-radius*.4)
        if x<=self.search.geometry().right()+radius:
            y=min(y,self.search.y()-radius-10)
        if y<radius+3:return
        glow=QRadialGradient(x,y,3.5*radius)
        glow.setColorAt(0,QColor(255,231,250,98))
        glow.setColorAt(1,QColor(239,212,255,0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(glow))
        p.drawEllipse(QPointF(x,y),3.5*radius,3.5*radius)
        p.setBrush(QColor('#ede1fc'))
        p.drawEllipse(QPointF(x,y),radius,radius)

    def refresh(self):
        self.prefs=self.api.get('Browser',{}) or {}
        self.sites=[list(s) for s in self.prefs.get('sites',[]) if isinstance(s,(list,tuple)) and len(s)==2
                    and all(isinstance(v,str) and v for v in s)][:6]
        for pair in self.buttons:
            for old in pair:old.hide();old.deleteLater()
        self.buttons=[]
        self.appButtons={}
        def add(name,button,picture):
            button.setParent(self)
            if picture:
                button.setIcon(picture)
                button.setIconSize(QSize(22,22))
            else:button.setText(name[:1].upper())
            title=QLabel(name,self)
            title.setTextFormat(Qt.TextFormat.PlainText)
            title.setAlignment(C)
            title.setToolTip(name)
            title.setStyleSheet('font-weight:600;color:#f9f3ff')
            shadow=QGraphicsDropShadowEffect(title)
            shadow.setBlurRadius(5)
            shadow.setColor(QColor('#110928'))
            shadow.setOffset(0,1)
            title.setGraphicsEffect(shadow)
            self.buttons.append((button,title))
        if self.sites:
            for i,(name,url) in enumerate(self.sites):
                b=Button('',lambda link=url:self.visit(link),name+' · Drag to reorder or press Ctrl + arrows')
                b.moveable(self,i,lambda src,idx=i:self.moveSite(int(src),idx),
                           lambda k,idx=i:self.moveSite(idx,slideIndex(idx,len(self.sites),k)))
                parsed=url if '://' in url else 'https://'+url
                address=urlsplit(parsed).hostname if self.valid(parsed) else ''
                ident=next((nm for nm,host in DEFAULT_SITES if host==address),None)
                add(name,b,icon(ident) if ident else None)
        else:
            for name in APPS_ROW:
                b=Button('',lambda k=name:self.api.launch(k),name)
                self.appButtons[name]=b
                add(name,b,self.api.icon(name))
        self.sizeContents()
        self.update()

    def sizeContents(self):
        # Resize animations can tick 60 times per second. Avoid recursively
        # repolishing the search field and every icon on unchanged frames.
        def apply_style(w,css):
            if w.styleSheet()!=css:w.setStyleSheet(css)
        w,h=self.width(),self.height()
        sw=min(max(0,w-22),max(310,min(720,round(w*.64))))
        sh=min(50,max(32,round(h*.148)))
        top=max(0,(h-sh)//2)
        self.search.setGeometry((w-sw)//2,top,sw,sh)
        apply_style(self.search,'QWidget#searchBox {border-radius:%dpx;}'%(sh//2))
        inset=max(0,(sh-31)//2)
        self.go.move(inset+1,inset)
        self.mic.move(sw-32-inset,inset)
        self.mic.setVisible(sw>=153)
        self.go.setVisible(sw>=115)
        left,right=(inset+37 if sw>=115 else 9),(inset+37 if sw>=153 else 9)
        self.q.setGeometry(left,0,max(0,sw-left-right),sh)
        apply_style(self.q,'QLineEdit#query{font-size:%dpx}'%(16 if sw>=380 else 13))
        if self.prefs.get('clock',False) and self.isVisible():
            if not self.clockTimer.isActive():self.clockTimer.start()
        else:self.clockTimer.stop()
        self.clock()
        fs=trim(round(min(w*.09,h*.16)),22,62)
        if self.clockTimer.isActive():fs=min(fs,max(16,w//10))
        apply_style(self.title,'font-size:%dpx;font-weight:650;color:#f9f3ff'%fs)
        self.title.setGeometry(0,top-round(fs*1.63),w,round(fs*1.4))
        self.title.setVisible(top>=round(fs*1.63))
        n=len(self.buttons)
        gap=min(86,max(1,(w-12)//max(1,n)))
        size=min(max(20,gap-6),trim(round(h*.14),26,48))
        sy=top+sh+trim(round(h*.084),6,30)
        labels=self.prefs.get('labels',True) and sy+size+23<=h-4
        for i,(button,title) in enumerate(self.buttons):
            center=(w+(2*i+1-n)*gap)//2
            radius={'Square':5,'Rounded':11}.get(self.prefs.get('shape'),size//2)
            apply_style(button,'QPushButton {background:rgba(40,31,61,239);color:white;padding:0;'
                    'border-radius:%dpx;border:1px solid transparent;}'
                    'QPushButton:hover,QPushButton:focus{background:#534275;border-color:#d9b8ff}'%radius)
            button.setFixedSize(size,size)
            button.move(center-size//2,sy)
            button.setVisible(sy+size<=h-3 and gap>=size)
            apply_style(title,'font-size:%dpx;font-weight:600;color:#f9f3ff'%(13 if gap>=75 else 11))
            title.setGeometry(center-gap//2,sy+size+2,gap,21)
            title.setText(title.fontMetrics().elidedText(title.toolTip(),Qt.TextElideMode.ElideRight,gap-4))
            title.setVisible(labels and gap>=size)
        available=h-(sy+size+(23 if labels else 0))
        resume=bool(self.visits) and self.prefs.get('resume',True) and available>=34 and w>=160
        self.resume.setVisible(resume)
        self.recent.setVisible(resume)
        if resume:
            name=urlsplit(self.visits[0]).hostname or ''
            width=min(280,w-62,self.resume.fontMetrics().horizontalAdvance('Resume  ·  '+name)+26)
            x=(w-width-32)//2
            self.resume.setText(self.resume.fontMetrics().elidedText('Resume  ·  '+name,Qt.TextElideMode.ElideMiddle,width-16))
            y=sy+size+(26 if labels else 3)
            self.resume.setGeometry(x,y,width,26)
            self.recent.move(x+width+5,y)

    def resizeEvent(self,e):
        self.sizeContents()
