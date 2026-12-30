"""Shared header actions, with independent keyboard and pointer targets."""
from common import *

class Capsule(QFrame):
    def __init__(self,api,actions):
        super().__init__()
        self.setObjectName('capsule')
        self.setStyleSheet("""
          QFrame#capsule {background:transparent;border:none}
          QFrame#capsule QToolButton {background:rgba(231,209,255,32);padding:0;border:1px solid transparent;border-radius:14px}
          QFrame#capsule QToolButton:hover {background:#594873}
          QFrame#capsule QToolButton#close {background:rgba(242,178,222,52)}
          QFrame#capsule QToolButton#close:hover {background:#8d395e}
          QFrame#capsule QToolButton:focus {border-color:#d9c3ff}
          QFrame#capsule QToolButton:pressed {background:#735890}
        """)
        box=QHBoxLayout(self)
        box.setContentsMargins(1,0,1,0)
        box.setSpacing(4)
        for name,tip,fn in actions:
            b=tool(api,name,tip,fn)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFixedSize(28,28)
            b.setIconSize(QSize(16,16))
            b.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            box.addWidget(b)
        self.setFixedHeight(28)
        self.setSizePolicy(QSizePolicy.Policy.Fixed,QSizePolicy.Policy.Fixed)

    def mousePressEvent(self,e):
        # A click on the gap between two controls is not a header gesture.
        e.accept()
    def mouseReleaseEvent(self,e):e.accept()
