import sys
sys.path.insert(0,sys.argv[1])
from indicator import *
app=QApplication([])
p=Capsule()
for name,x,m in [('Volume',74,False),('Brightness',50,False),('Volume',100,True),('Microphone',78,True)]:
 p.show_level(name,x,m);p.opacity=1;app.processEvents()
 assert not p.grab().isNull()
 assert p.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
p.deadline=time.monotonic()-.2;p.frame()
assert not p.isVisible() and not p.animation.isActive()
print('PASS four states and popup expiry')
