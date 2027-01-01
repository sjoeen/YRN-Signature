"""Check the production KWin gesture functions using Qt's JavaScript runtime."""
from pathlib import Path
from PyQt6.QtCore import QCoreApplication
from PyQt6.QtQml import QJSEngine
import re,sys

app=QCoreApplication(['Gesture model'])
source=Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).resolve().parent.parent/'tools/yrn-window-swipe'
qml=(source/'contents/ui/main.qml').read_text()
handlers=re.findall(r'    SwipeGestureHandler \{([^}]+)\}',qml)
assert len(handlers)==2
for handler,direction,step in zip(handlers,['Left','Right'],[1,-1]):
    for s in (f'onProgressChanged: root.drag({step}, progress)',f'onCancelled: root.cancel({step})','fingerCount: 3','deviceType: SwipeGestureHandler.Touchpad','direction: SwipeGestureHandler.'+direction,'onActivated: root.step('+str(step)+')'):
        assert s in handler
assert 'ShortcutHandler' not in qml
for s in ('Qt.WindowDoesNotAcceptFocus', 'Qt.WindowTransparentForInput', 'transientParent: null', 'color: "#f2dfff"', 'GridView.Contain', 'textFormat: Text.PlainText'):
    assert s in qml,s
logic=qml[qml.index('function dismiss('):qml.index('    Timer {',qml.index('function dismiss('))]+qml[qml.index('function eligible('):qml.index('    SwipeGestureHandler {')]
script="""
function qsTr(text){return text}
var logo='file:///logo.png'
var fade={running:false,stop:function(){this.running=false},restart:function(){this.running=true}}
var origin=-1,travel=0,resetting=false,leaving=false
var tiles=[],selection=-1,expectedFocus="",previewDirection=0,pendingSwipe=null,area=null
var Qt={rect:function(x,y,w,h){return [x,y,w,h]}}
var hide={running:false,stop:function(){this.running=false},restart:function(){this.running=true}}
var cycleIds=[], previous="", reset={running:false,restart:function(){this.running=true}}
var Workspace={activeScreen:{geometry:{x:-1600,y:100,width:1600,height:900}},desktops:[1],currentDesktop:1,currentActivity:"front",isEffectActive:function(){return false},activeWindow:null,stackingOrder:[]}
function client(index){return {caption:"App "+index,icon:"App"+index,normalWindow:true, wantsInput:true, internalId:String(index),desktops:[1],activities:[],minimized:false}}
function expect(cond,explanation){if(!cond)throw new Error(explanation)}
""" + logic + """
var n=0
for(const k of ['deleted','specialWindow','popupWindow','skipSwitcher','skipTaskbar','lockScreen']){
    let c=client(10)
    c[k]=true
    expect(!eligible(c),k)
}
let c=client(11); c.wantsInput=false;expect(!eligible(c),'no input')
c=client(12); c.activities=['hidden'];expect(!eligible(c),'activity')
c=client(13); c.desktops=[2];expect(!eligible(c),'other desktop')
c=client(14); c.desktops=[];c.onAllDesktops=true;expect(eligible(c),'all desktops')
for(let count=1;count<=14;++count){
    for(let start=0;start<count;++start){
        for(let delta of [1,-1]){
            const original=[]
            for(let i=0;i<count;++i)original.push(client(i))
            Workspace.activeWindow=original[start]
            Workspace.stackingOrder=original.slice().reverse()
            reset.running=false
            for(let j=1;j<=count*2;++j){
                const before=Workspace.activeWindow
                drag(delta,0.45)
                expect(Workspace.activeWindow===before,'preview took focus')
                expect(travel===0.45 && origin===original.indexOf(before) && !leaving,'progress')
                expect(tiles.length===count && previewDirection===delta && hide.running,'missing preview')
                expect(area.join(",")==="-1600,100,1600,900",'wrong monitor')
                const preview=tiles[selection]
                cancel(-delta)
                expect(hide.running,'unrelated cancellation')
                step(delta)
                const expected=original[(start+j*delta+count*2)%count]
                expect(preview.id===expected.internalId && preview.title===expected.caption &&
                       tiles[selection].icon===expected.icon && expectedFocus===expected.internalId,'wrong highlight')
                expect(previewDirection===0 && hide.running && hide.interval===310 && travel===1 && !leaving,'missing timeout')
                expect(Workspace.activeWindow===expected,'wrong target '+start+' '+count+' '+j)
                Workspace.stackingOrder=Workspace.stackingOrder.filter(c=>c!==expected).concat([expected])
                ++n
            }
        }
    }
}
let a=client(1),b=client(2)
Workspace.stackingOrder=[a,b]; Workspace.activeWindow=b
dismiss()
drag(1,0.01)
expect(!hide.running && !tiles.length,'scroll jitter')
drag(1,0.4)
drag(1,0.86)
expect(travel===0.86 && origin===0 && selection===1,'motion did not follow finger')
drag(1,0.25)
expect(travel===0.25 && Workspace.activeWindow===b,'pullback')
cancel(1)
expect(leaving && fade.running && travel===0,'missing cancel fade')
drag(-1,0.15)
expect(!leaving && !fade.running && travel===0.15,'reversal during fade')
cancel(-1)
dismiss()
expect(!hide.running && tiles.length===0 && selection===-1 && Workspace.activeWindow===b,'cancelled swipe')
drag(-1,0.4)
Workspace.desktops=[1,2]
step(1);expect(!tiles.length && !hide.running && Workspace.activeWindow===b,'desktop conflict')
Workspace.desktops=[1];Workspace.isEffectActive=function(){return true}
step(1);expect(!tiles.length && !hide.running && Workspace.activeWindow===b,'overview conflict')
Workspace.isEffectActive=function(){return false}
b.lockScreen=true;step(1);expect(!tiles.length && !hide.running && Workspace.activeWindow===b,'screen lock')
b.lockScreen=false;
const locker=client(3)
locker.lockScreen=true
Workspace.stackingOrder.push(locker)
drag(1,0.5);step(1)
expect(!tiles.length && !hide.running && Workspace.activeWindow===b,'visible locker before focus')
locker.hidden=true
a.minimized=true;step(1)
expect(Workspace.activeWindow===a && !a.minimized,'restore')
Workspace.stackingOrder=[a];step(-1)
expect(Workspace.activeWindow===a,'removed client')
let home=client(17)
home.skipTaskbar=true
home.objectName='yrn-signature-home'
home.caption=''
Workspace.stackingOrder=[home,b,a]
Workspace.activeWindow=a
reset.running=false
drag(1,0.8)
expect(tiles[selection].id===b.internalId,'wrong preview before task switcher change')
b.skipSwitcher=true
step(1)
expect(!tiles.length && Workspace.activeWindow===a && home.objectName==='yrn-signature-home','retargeted disappearing app')
b.skipSwitcher=false
drag(-1,0.4)
dismiss()
cancel(-1)
drag(-1,0.32)
expect(tiles[selection].title==='Home' && tiles[selection].icon===logo && Workspace.activeWindow===a,'Home tile')
cancel(-1)
expect(Workspace.activeWindow===a && home.objectName==='yrn-signature-home','Home cancel')
step(-1)
expect(Workspace.activeWindow===home && home.objectName==='yrn-signature-home-reveal','Home activate')
home.objectName='yrn-signature-home'
step(1)
expect(Workspace.activeWindow===a,'Return from Home')

// A window-modal dialog on a Wayland layer can lack transientFor. The
// keyboard switcher also recognizes this case by the workspace PID.
home.pid=100
const blocker=Object.assign(client(18),{pid:home.pid,dialog:true,modal:true,skipSwitcher:true})
Workspace.stackingOrder=[home,b,a,blocker]
for (const focus of [a,blocker]) {
    Workspace.activeWindow=focus
    drag(-1,0.5)
    expect(tiles[selection].title==='Home','missing blocked Home preview')
    step(-1)
    expect(!tiles.length && Workspace.activeWindow===focus && home.objectName==='yrn-signature-home',
           'swipe through workspace dialog')
}
Workspace.activeWindow=a
step(1)
expect(Workspace.activeWindow===b,'blocked unrelated app')
Workspace.activeWindow=a
blocker.pid=200
blocker.transientFor=home
step(-1)
expect(Workspace.activeWindow===a,'quick swipe through transient')
for (const flag of ['hidden','minimized','deleted','unrelated']) {
    blocker[flag]=true
    if (flag==='unrelated') blocker.transientFor=null
    step(-1)
    expect(Workspace.activeWindow===home && home.objectName==='yrn-signature-home-reveal',
           'inactive or unrelated dialog blocked Home: '+flag)
    home.objectName='yrn-signature-home'
    Workspace.activeWindow=a
    blocker[flag]=false
}
// Restoring a minimized regular Home can also uncover its modal child.
blocker.transientFor=home
blocker.minimized=true
let minimizedHome=true
Object.defineProperty(home,'minimized',{get(){return minimizedHome},set(v){
    minimizedHome=v; blocker.minimized=v
}})
drag(-1,0.5)
step(-1)
expect(Workspace.activeWindow===a && home.objectName==='yrn-signature-home',
       'activated Home after restoring its modal child')
n
"""
engine=QJSEngine()
result=engine.evaluate(script)
assert not result.isError(),(result.toString(),result.property('lineNumber').toInt())
assert result.toInt()==4060
print('PASS',result.toInt(),'three-finger previews and selections with focus, cancellation, timer, monitor and removal checks plus Home and return, continuous motion and retreat')
