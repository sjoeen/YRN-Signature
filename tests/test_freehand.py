from pathlib import Path
import sys, os
sys.path.insert(0, 'desktop')
from snip import *
from PyQt6.QtTest import QTest
from unittest.mock import patch
app=QApplication(['Offscreen'])
assert app.platformName()=='offscreen'
app.setQuitOnLastWindowClosed(False)
image=QImage(app.primaryScreen().size(),QImage.Format.Format_ARGB32)
image.fill(QColor('#919abc'))
lock=QLockFile(str(Path.home()/'test-snip.lock'))
for p in [[(130,140),(170,180)],[(200,155),(220,175),(240,195)],[(140,140),(160,140),(150,160)], [(190,140),(230,150),(240,130)]]:
 assert lock.tryLock()
 s=Snip(image,lock);s.show();QTest.qWait(30)
 clip=app.clipboard()
 clip.setText('prior')
 with patch('snip.QProcess'):
  s.choose(LASSO)
  s.start(QPointF(*p[0]))
  for v in p[1:-1]:s.move(QPointF(*v))
  s.finish(QPointF(*p[-1]))
  QTest.qWait(30)
  pic=clip.image();print(p,'done',s.done,'clip',clip.text(),pic.size(), 'number of pixels with alpha',sum(pic.pixelColor(x,y).alpha()!=0 for x in range(pic.width()) for y in range(pic.height())))
  assert (not s.done and clip.text()=='prior') if p[0] in ((130,140),(200,155)) else (s.done and not pic.isNull())
  if not s.done:s.close()
