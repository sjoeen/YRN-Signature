#!/usr/bin/python3
"""Desktop snipping toolbar. Opened explicitly from the launcher or screenshot keys."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from PyQt6.QtCore import Qt, QRect, QRectF, QPointF, QTimer, QLockFile, QSize, QProcess
from PyQt6.QtGui import (QColor, QPainter, QPainterPath, QPen, QImage, QPixmap,
                         QIcon, QTransform, QShortcut, QKeySequence, QCursor)
from PyQt6.QtWidgets import (QApplication, QWidget, QFrame, QToolButton, QLabel,
                             QHBoxLayout)

SPECTACLE = '/usr/bin/spectacle'
RECT, LASSO, WINDOW, SCREEN, CLOSE = range(5)
LABELS = ('Rectangle', 'Freehand', 'Window', 'Full screen', 'Cancel')
KEYS = ('1', '2', '3', '4', 'Esc')
STYLE = """
QFrame#tools {
    background:#211c30; border:1px solid #74608e; border-radius:17px
}
QToolButton {
    border:1px solid transparent; border-radius:10px; background:transparent
}
QToolButton:hover { background:#49395e }
QToolButton:checked { background:#584270; border-color:#bd9ce9 }
QToolButton:focus { border-color:#edddff }
QToolButton#cancel:hover { background:#7f435e }
QFrame#divider { background:#524461 }
QLabel { background:#261f35; border:1px solid #524461;
    color:#f2ebff; font-size:12px; padding:4px 12px; border-radius:11px }
QToolTip { background:#211c30; color:#f1ebff; border:1px solid #66537f; padding:4px }
"""


def icon(mode):
    pix = QPixmap(48, 48)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(2, 2)
    pen = QPen(QColor('#efdeff'), 1.65, Qt.PenStyle.SolidLine,
               Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    if mode == RECT:
        pen.setDashPattern([1.6, 2.1])
        p.setPen(pen)
        p.drawRoundedRect(QRectF(3, 5, 18, 14), 2, 2)
    elif mode == LASSO:
        line = QPainterPath(QPointF(10, 17))
        line.cubicTo(21, 19, 25, 4, 13, 4)
        line.cubicTo(2, 4, 0, 13, 6, 16)
        line.cubicTo(9, 17.5, 10, 14, 7, 14)
        line.cubicTo(3, 14, 5, 21, 11, 20)
        p.drawPath(line)
    elif mode == WINDOW:
        p.drawRoundedRect(QRectF(3, 4, 18, 16), 2, 2)
        p.drawLine(3, 9, 21, 9)
        p.drawPoint(6, 6)
    elif mode == SCREEN:
        for _ in range(4):
            p.drawLine(4, 4, 9, 4)
            p.drawLine(4, 4, 4, 9)
            p.translate(24, 0)
            p.rotate(90)
    else:
        p.drawLine(6, 6, 18, 18)
        p.drawLine(18, 6, 6, 18)
    p.end()
    pix.setDevicePixelRatio(2)
    return QIcon(pix)


def snapshot(runtime):
    """Use the system screenshot provider without putting the full frame on the clipboard."""
    with tempfile.TemporaryDirectory(prefix='snip-', dir=runtime) as tmp:
        path = Path(tmp)/'frame.png'
        args = [SPECTACLE, '--new-instance', '--background', '--fullscreen',
                '--nonotify', '--output', str(path)]
        # Spectacle normally updates its save location and recent document list.
        # Keep those private, including when the user has enabled auto-copy.
        config = Path(tmp)/'config'
        config.mkdir(mode=0o700)
        (config/'spectaclerc').write_text('[General]\nautoSaveImage=false\nclipboardGroup=PostScreenshotDoNothing\n')
        env = dict(os.environ, XDG_CONFIG_HOME=str(config), XDG_DATA_HOME=tmp+'/data',
                   XDG_STATE_HOME=tmp+'/state', XDG_CACHE_HOME=tmp+'/cache')
        # Preserve native pixels on the laptop. Mixed-DPI desktops need a common scale.
        if len(QApplication.screens()) > 1:
            args.append('--scaled')
        subprocess.run(args, check=True, timeout=8, env=env)
        image = QImage(str(path))
        if image.isNull():
            raise ValueError('Spectacle returned no image.')
        image.setDevicePixelRatio(1)
        return image


def crop(image, bounds, path, freehand=False):
    """Convert virtual pixels to screenshot pixels, clipping before copying."""
    transform = QTransform()
    transform.scale(image.width()/bounds.width(), image.height()/bounds.height())
    transform.translate(-bounds.x(), -bounds.y())
    mapped = transform.map(path)
    rect = mapped.boundingRect().toAlignedRect().intersected(image.rect())
    if rect.isEmpty():
        return QImage()
    if not freehand:
        return image.copy(rect)
    # A line has a non-empty bounding box but no selected pixels.
    if mapped.simplified().isEmpty():
        return QImage()
    result = QImage(rect.size(), QImage.Format.Format_ARGB32_Premultiplied)
    result.fill(Qt.GlobalColor.transparent)
    painter = QPainter(result)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.translate(-rect.x(), -rect.y())
    painter.setClipPath(mapped)
    painter.drawImage(rect, image, rect)
    painter.end()
    # Also reject sub-pixel shapes whose rasterization covered no pixels.
    # Premultiplied ARGB is zero in all four channels outside the mask.
    raw = result.constBits()
    raw.setsize(result.sizeInBytes())
    if not any(raw[i:i+65536].asstring(min(65536,result.sizeInBytes()-i)).strip(b'\x00')
               for i in range(0,result.sizeInBytes(),65536)):
        return QImage()
    return result


class Overlay(QWidget):
    def __init__(self, session, screen, toolbar):
        super().__init__(None, Qt.WindowType.FramelessWindowHint |
                         Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
        self.session = session
        self.origin = screen.geometry().topLeft()
        self.setWindowTitle('Snipping toolbar')
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setGeometry(screen.geometry())
        self.setScreen(screen)
        self.toolbar = None
        self.buttons = []
        if toolbar:
            self.build_toolbar()
        for mode, key in enumerate(KEYS):
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.activated.connect(lambda n=mode: session.choose(n))
        QShortcut(QKeySequence('H'), self).activated.connect(session.toggle_tools)
        if QApplication.platformName().startswith('wayland'):
            from ion_native import attach
            attach(self, layer=3, keyboard=1 if toolbar else 0)

    def build_toolbar(self):
        self.setStyleSheet(STYLE)
        self.toolbar = QFrame(self)
        self.toolbar.setObjectName('tools')
        self.toolbar.setCursor(Qt.CursorShape.ArrowCursor)
        row = QHBoxLayout(self.toolbar)
        row.setContentsMargins(8, 7, 8, 7)
        row.setSpacing(5)
        for mode, name in enumerate(LABELS):
            if mode == CLOSE:
                divider = QFrame()
                divider.setObjectName('divider')
                divider.setFixedSize(1, 24)
                row.addWidget(divider)
            button = QToolButton()
            button.setAccessibleName(name)
            button.setToolTip(f'{name}   {KEYS[mode]}')
            button.setIcon(icon(mode))
            button.setIconSize(QSize(23, 23))
            button.setFixedSize(41, 38)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            if mode in (RECT, LASSO):
                button.setCheckable(True)
                button.setChecked(mode == RECT)
            if mode == CLOSE:
                button.setObjectName('cancel')
            button.clicked.connect(lambda checked=False, n=mode: self.session.choose(n))
            row.addWidget(button)
            self.buttons.append(button)
        self.toolbar.adjustSize()
        self.hint = QLabel(self)
        self.hint.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.position_tools()

    def position_tools(self):
        if self.toolbar:
            self.toolbar.move((self.width()-self.toolbar.width())//2, 18)
            self.hint.setText(LABELS[self.session.mode]+'   ·   H hides tools   ·   Esc cancels')
            self.hint.adjustSize()
            self.hint.move((self.width()-self.hint.width())//2, self.toolbar.geometry().bottom()+9)

    def resizeEvent(self, event):
        self.position_tools()
        super().resizeEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.RightButton:
            self.session.close()
        elif event.button() == Qt.MouseButton.LeftButton:
            self.session.start(event.position()+QPointF(self.origin))

    def mouseMoveEvent(self, event):
        self.session.move(event.position()+QPointF(self.origin))

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.session.finish(event.position()+QPointF(self.origin))

    def closeEvent(self, event):
        self.session.close()
        event.accept()

    def paintEvent(self, event):
        s = self.session
        p = QPainter(self)
        p.translate(-self.origin)
        p.drawImage(s.bounds, s.image)
        shade = QPainterPath()
        shade.addRect(QRectF(s.bounds))
        if not s.path.isEmpty():
            shade.addPath(s.path)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillPath(shade, QColor(12, 8, 22, 107))
        if not s.path.isEmpty():
            p.setPen(QPen(QColor('#e3cfff'), 1.7))
            p.drawPath(s.path)
        p.end()


class Snip:
    def __init__(self, image, lock):
        self.image = image
        self.lock = lock
        self.mode = RECT
        self.path = QPainterPath()
        self.anchor = None
        self.hidden = False
        self.done = False
        self.views = []
        screens = QApplication.screens()
        self.bounds = QRect()
        for screen in screens:
            self.bounds = self.bounds.united(screen.geometry())
        primary = QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
        for screen in screens:
            view = Overlay(self, screen, screen == primary)
            self.views.append(view)
            if view.toolbar:
                self.main = view
            screen.geometryChanged.connect(self.close)
        QApplication.instance().screenRemoved.connect(self.close)
        QApplication.instance().screenAdded.connect(self.close)

    def show(self):
        for view in self.views:
            view.show()
        self.main.activateWindow()
        if QApplication.platformName() == 'xcb':
            self.main.grabKeyboard()

    def refresh(self):
        visible = not self.hidden and self.anchor is None
        self.main.toolbar.setVisible(visible)
        self.main.hint.setVisible(visible)
        for view in self.views:
            view.update()

    def toggle_tools(self):
        self.hidden = not self.hidden
        self.refresh()

    def choose(self, mode):
        if self.done:
            return
        if mode == CLOSE:
            self.close()
        elif self.anchor is not None:
            return
        elif mode == SCREEN:
            self.copy(self.image)
        elif mode == WINDOW:
            # Spectacle requests the compositor's interactive picker. It can
            # capture a covered window without leaking neighbouring windows.
            self.dismiss()
            QTimer.singleShot(120, self.window_picker)
        else:
            self.mode = mode
            self.main.position_tools()
            for i in (RECT, LASSO):
                self.main.buttons[i].setChecked(i == mode)

    def start(self, point):
        if self.done:
            return
        self.anchor = point
        self.path = QPainterPath(point)
        self.refresh()

    def move(self, point):
        if self.anchor is None:
            return
        if self.mode == RECT:
            self.path = QPainterPath()
            self.path.addRect(QRectF(self.anchor, point).normalized())
        else:
            self.path.lineTo(point)
        self.refresh()

    def finish(self, point):
        if self.anchor is None:
            return
        self.move(point)
        self.anchor = None
        self.path.closeSubpath()
        if self.path.boundingRect().width() >= 2 and self.path.boundingRect().height() >= 2:
            picked = crop(self.image, self.bounds, self.path, self.mode == LASSO)
            if not picked.isNull():
                self.copy(picked)
                return
        self.path = QPainterPath()
        self.refresh()

    def dismiss(self):
        self.done = True
        self.anchor = None
        self.image = QImage()
        for view in self.views:
            view.hide()
            view.deleteLater()
        self.lock.unlock()

    def close(self):
        if not self.done:
            self.dismiss()
            QApplication.quit()

    def window_picker(self):
        os.execl(SPECTACLE, SPECTACLE, '--background', '--windowundercursor',
                 '--onclick', '--copy-image')

    def copy(self, image):
        if self.done:
            return
        clip = QApplication.clipboard()
        # Wayland needs the active surface and input serial when claiming selection.
        clip.setImage(image)
        self.dismiss()
        # Keep serving only the selected pixels until another copy replaces them.
        # This also works when clipboard image history is disabled.
        def released():
            if not clip.ownsClipboard():
                QApplication.quit()
        clip.dataChanged.connect(released)
        QTimer.singleShot(1200, released)
        QTimer.singleShot(30*60*1000, QApplication.quit)
        if Path('/usr/bin/notify-send').exists():
            QProcess.startDetached('/usr/bin/notify-send', ['--app-name=Snipping toolbar',
                                   '--icon=spectacle', '--expire-time=1800', 'Copied to clipboard',
                                   f'{image.width()} × {image.height()} pixels'])


def main():
    os.umask(0o077)
    app = QApplication(sys.argv)
    app.setApplicationName('Snipping toolbar')
    app.setDesktopFileName('ion-region-snip')
    app.setQuitOnLastWindowClosed(False)
    runtime = Path(os.environ['XDG_RUNTIME_DIR'])
    if not runtime.is_absolute() or runtime.stat().st_uid != os.getuid() or runtime.stat().st_mode & 0o077:
        raise SystemExit('A private desktop runtime directory is required.')
    lock = QLockFile(str(runtime/'snipping-toolbar.lock'))
    if not lock.tryLock(0):
        return 0
    try:
        session = Snip(snapshot(runtime), lock)
        session.show()
    except (OSError, ValueError, RuntimeError, AttributeError, subprocess.SubprocessError) as exc:
        print('Toolbar unavailable. Opening the region picker.', exc, file=sys.stderr)
        lock.unlock()
        os.execl(SPECTACLE, SPECTACLE, '--background', '--region', '--copy-image', '--release-capture')
    return app.exec()


if __name__ == '__main__':
    sys.exit(main())
