"""Opt-in tab sets for native apps. Session handles and titles stay in memory."""
import re
from common import *

_STORE='windowGroupsV1'
_DESKTOP=re.compile(r'[a-z0-9_][a-z0-9.+_-]*\.desktop',re.ASCII)

def identity(record):
    # Only match the desktop entry. Do not substitute a caption, executable,
    # generic pin like Browser, or the last window of an unrelated app.
    ident=record.get('desktop')
    if not isinstance(ident,str) or not ident.isascii():return ''
    ident=ident.lower()
    return ident if len(ident)<=255 and _DESKTOP.fullmatch(ident) else ''

def saved_groups(api):
    raw=api.get(_STORE,[])
    result=[]
    if isinstance(raw,list):
        for entry in raw:
            if not isinstance(entry,dict):continue
            apps=entry.get('apps')
            index=entry.get('active')
            if (isinstance(apps,list) and type(index) is int and 0<=index<len(apps)
                    and all(v and identity({'desktop':v})==v for v in apps)):
                result.append(dict(apps=apps[:],active=index))
    return result

def current_group(body):
    records={w['id']:w for w in body.host.links.windows}
    if body.dead or body.wid not in body.members:return None
    apps=[identity(records.get(wid,{})) for wid in body.members]
    if all(apps):return dict(apps=apps,active=body.members.index(body.wid))

def save_group(body):
    host=body.host
    group=current_group(body)
    if group is None or not host.links.live:return
    # Re-saving the same ordered tabs updates the active tab.
    groups=[g for g in saved_groups(host.api) if g['apps']!=group['apps']]
    host.api.set(_STORE,groups+[group])
    host.api.save()
    body.update_pin()
    host.toast('Window group saved   ·   Meta+Space → Apps → Saved groups')

def _available(host):
    joined={wid for key in host.linked for wid in host.tiles[key].body.members}
    joined.update(host.browser_windows())
    return {w['id']:w for w in host.links.windows
            if w['id'] not in joined and host.links._known(w['id'])}

def restore_group(host,group,ids):
    """Validate a reviewed selection again before altering any window."""
    host.links.flush_status()
    if group not in saved_groups(host.api):return 'This saved group has changed. Go back and select it again.'
    if len(host.board)>=6:return 'Close a widget to make room, then try again.'
    if len(ids)!=len(group['apps']) or not all(isinstance(i,str) and i for i in ids):
        return 'Choose a window for each tab.'
    if len(set(ids))!=len(ids):return 'Choose a different window for each tab.'
    records=_available(host)
    if [identity(records.get(i,{})) for i in ids]!=group['apps']:
        return 'A window changed. Refresh the list and check your selection.'
    before=set(host.linked)
    active=ids[group['active']]
    host.join_window(records[active],separate=True)
    fresh=set(host.linked)-before
    if len(fresh)!=1:return 'Could not create a workspace for these windows.'
    key=fresh.pop()
    body=host.tiles[key].body
    # Place the tile at its final size before touching any client. Do not
    # minimize windows now and defer the active client's fit to a later timer.
    host.arrange()
    host.tiles[key].layout().activate()
    # Home will restore its own minimizations when the selected tab activates.
    # Transfer inactive tabs to the group, leaving prior user minimizations alone.
    park=[wid for wid in ids if wid!=active and
          (not records[wid]['minimized'] or records[wid].get('tucked'))]
    if not host.links.place_group(body,active,park):
        host.remove(key)
        return 'Could not group the windows. Try again from the desktop.'
    body.members=list(ids)
    body.render(records)
    host.tiles[key].raise_()
    return ''

def _name(ident):
    return ident.removesuffix('.desktop').split('.')[-1].replace('_',' ').capitalize()

class SavedGroups(QWidget):
    """Review exact clients inside the control overlay, above native apps."""
    def __init__(self,center):
        super().__init__()
        self.center=center
        self.host=center.host
        self.box=QVBoxLayout(self)
        self.box.setContentsMargins(0,0,0,0)
        self.box.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.box.setSpacing(9)
        self.hide()

    def toggle(self,on):
        center=self.center
        center.error.hide()
        center.query.setVisible(not on)
        center.pagesHolder.setVisible(not on)
        center.results.setVisible(not on)
        center.fit_mode.setVisible(not on)
        center.groups_button.setText('Back to apps' if on else 'Saved groups')
        center.groups_button.setIcon(self.host.api.icon('back' if on else 'pin'))
        center.groups_button.setAccessibleName(center.groups_button.text())
        self.setVisible(on)
        if on:self.show_list()
        else:center.query.setFocus()

    def reset(self):
        self.center.error.hide()
        clear(self.box)
        parent=self.parentWidget()
        while parent and not isinstance(parent,QScrollArea):parent=parent.parentWidget()
        if parent:parent.verticalScrollBar().setValue(0)

    def show_list(self):
        self.reset()
        entries=saved_groups(self.host.api)
        if not entries:
            self.box.addWidget(label('Save your first window group','group'))
            self.box.addWidget(label('Use Fit window to widget, then join more windows with the grid. Click the pin beside the tabs to save the group.'))
            return
        self.box.addWidget(label('Saved groups','group'))
        self.box.addWidget(label('Open the apps first. Review their windows before restoring a group. Only app IDs, tab order and the selected tab are saved.'))
        for i,group in enumerate(entries,1):
            title='  ·  '.join(map(_name,group['apps']))
            b=simple('',lambda g=group:self.review(g),self.host.api.icon('tile'))
            b.setObjectName('item')
            b.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
            b.setToolTip(title)
            b.setAccessibleName('Review group '+str(i)+'  '+title)
            b.setText(b.fontMetrics().elidedText(title,Qt.TextElideMode.ElideRight,
                                                max(96,self.center.card.width()-105)))
            self.box.addWidget(b)

    def forget(self,group):
        self.reset()
        self.box.addWidget(label('Forget this saved group?','group'))
        self.box.addWidget(label('Open windows and their current tabs will stay as they are.'))
        def confirm():
            groups=[g for g in saved_groups(self.host.api) if g!=group]
            self.host.api.set(_STORE,groups)
            self.host.api.save()
            for key in self.host.linked:self.host.tiles[key].body.update_pin()
            self.show_list()
        row(self.box,simple('Keep',self.show_list),None,simple('Forget group',confirm))

    def review(self,group):
        self.reset()
        records=_available(self.host)
        self.box.addWidget(label('Match open windows','group'))
        fields=[]
        for i,ident in enumerate(group['apps']):
            name=str(i+1)+'   '+_name(ident)
            if i==group['active']:name+='   ·   Active tab'
            self.box.addWidget(label(name))
            field=QComboBox()
            field.setAccessibleName(name)
            field.setMinimumWidth(0)
            field.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
            choices=[w for w in records.values() if identity(w)==ident]
            field.addItem('Choose a window' if choices else 'Open this app, then refresh',None)
            for n,w in enumerate(choices,1):
                title=' '.join(w['title'].split()) or _name(ident)
                if len(choices)>1:title=f'{n}  ·  '+title
                field.addItem(self.host.links.icon(w),title[:200].replace('<','‹'),w['id'])
            # Identical-app tabs and multiple possible matches require an
            # explicit choice, never positional matching by KWin list order.
            if len(choices)==group['apps'].count(ident)==1:field.setCurrentIndex(1)
            field.setEnabled(bool(choices))
            fields.append(field)
            self.box.addWidget(field)
        self.box.addWidget(label('Restore fits the active window to a new widget and minimizes its other tabs. Windows already in a group are excluded.'))
        def restore():
            message=restore_group(self.host,group,[field.currentData() for field in fields])
            if message:
                if self.center.isVisible():self.center.warn(message)
                else:self.host.toast(message)
        row(self.box,simple('Back',self.show_list),None,
            simple('Refresh',lambda:self.review(group)))
        button=simple('Restore group',restore,primary=True)
        button.setStyleSheet('QPushButton {background:#d4bfff;color:#211733} QPushButton:hover {background:#eadfff}')
        self.box.addWidget(button)
        forget=simple('Forget saved group',lambda:self.forget(group))
        forget.setObjectName('sub')
        self.box.addWidget(forget)
