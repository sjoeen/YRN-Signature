"""Shared header actions, with independent keyboard and pointer targets."""
from common import *

class Capsule(QFrame):
    def __init__(self,api,actions):
        super().__init__()
        self.setObjectName('capsule')
        self.setStyleSheet("""
          QFrame#capsule {background:#392f4e;border:1px solid #48395e;border-radius:14px}
          QFrame#seam {background:#584869}
          QFrame#capsule QToolButton {background:transparent;padding:0;border:1px solid transparent;border-radius:11px}
          QFrame#capsule QToolButton:hover {background:#594873}
          QFrame#capsule QToolButton#close:hover {background:#8d395e}
          QFrame#capsule QToolButton:focus {border-color:#d9c3ff}
          QFrame#capsule QToolButton:pressed {background:#735890}
        """)
        box=QHBoxLayout(self)
        box.setContentsMargins(2,1,2,1)
        box.setSpacing(1)
        for i,(name,tip,fn) in enumerate(actions):
            if i:
                seam=QFrame()
                seam.setObjectName('seam')
                seam.setFixedSize(1,15)
                seam.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
                box.addWidget(seam)
            b=tool(api,name,tip,fn)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFixedSize(32,25)
            b.setIconSize(QSize(16,16))
            b.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            box.addWidget(b)
        self.setFixedHeight(29)
        self.setSizePolicy(QSizePolicy.Policy.Fixed,QSizePolicy.Policy.Fixed)

    def mousePressEvent(self,e):
        # A click on the gap between two controls is not a header gesture.
        e.accept()
    def mouseReleaseEvent(self,e):e.accept()
