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
    for s in ('fingerCount: 3','deviceType: SwipeGestureHandler.Touchpad','direction: SwipeGestureHandler.'+direction,'onActivated: root.step('+str(step)+')'):
        assert s in handler
assert 'ShortcutHandler' not in qml
logic=qml[qml.index('function eligible('):qml.index('    SwipeGestureHandler {')]
script="""
var cycleIds=[], previous="", reset={running:false,restart:function(){this.running=true}}
var Workspace={desktops:[1],currentDesktop:1,currentActivity:"front",isEffectActive:function(){return false},activeWindow:null,stackingOrder:[]}
function client(index){return {normalWindow:true, wantsInput:true, internalId:String(index),desktops:[1],activities:[],minimized:false}}
function expect(cond,explanation){if(!cond)throw new Error(explanation)}
""" + logic + """
var n=0
for(const k of ['deleted','specialWindow','popupWindow','skipSwitcher','skipTaskbar']){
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
                step(delta)
                const expected=original[(start+j*delta+count*2)%count]
                expect(Workspace.activeWindow===expected,'wrong target '+start+' '+count+' '+j)
                Workspace.stackingOrder=Workspace.stackingOrder.filter(c=>c!==expected).concat([expected])
                ++n
            }
        }
    }
}
let a=client(1),b=client(2)
Workspace.stackingOrder=[a,b]; Workspace.activeWindow=b
Workspace.desktops=[1,2]
step(1);expect(Workspace.activeWindow===b,'desktop conflict')
Workspace.desktops=[1];Workspace.isEffectActive=function(){return true}
step(1);expect(Workspace.activeWindow===b,'overview conflict')
Workspace.isEffectActive=function(){return false}
b.lockScreen=true;step(1);expect(Workspace.activeWindow===b,'screen lock')
b.lockScreen=false;a.minimized=true;step(1)
expect(Workspace.activeWindow===a && !a.minimized,'restore')
Workspace.stackingOrder=[a];step(-1)
expect(Workspace.activeWindow===a,'removed client')
n
"""
engine=QJSEngine()
result=engine.evaluate(script)
assert not result.isError(),(result.toString(),result.property('lineNumber').toInt())
assert result.toInt()==4060
print('PASS',result.toInt(),'three-finger gesture window selections and focus, filter, desktop and removal checks')
