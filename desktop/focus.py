"""Ion focus timer. Only the preferred duration is saved across sessions."""
import math
import time

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, QProcess, QTime
from PyQt6.QtGui import QColor, QLinearGradient, QPainter, QPen, QRadialGradient
from PyQt6.QtWidgets import QWidget

from common import backend, simple


PRESETS = (5, 15, 25, 50)
STYLE = """
QPushButton {padding:0 2px; border-radius:10px; font-size:13px}
QPushButton#duration {background:#241e35; border:1px solid #3a304e; color:#cfc2e5; font-size:12px}
QPushButton#duration:checked {background:#4c396c; border-color:#9471c2; color:#f3eaff; font-weight:600}
QPushButton#duration:hover:enabled {background:#473758}
QPushButton#duration:disabled:!checked {background:#1f1b2b; border-color:#2f2941; color:#998da9}
QPushButton#primary {background:#d5bfff; color:#241a36; border:1px solid #decaff; font-weight:600}
QPushButton#primary:hover {background:#ecdeff}
QPushButton#duration:focus, QPushButton:focus {border:1px solid #c6a0ff}
"""


def now():
    # Includes suspend on Linux. Changing the wall clock cannot extend the timer.
    if hasattr(time, 'CLOCK_BOOTTIME'):
        return time.clock_gettime(time.CLOCK_BOOTTIME)
    return time.monotonic()


class Focus(QWidget):
    def __init__(self, api):
        super().__init__()
        self.api = api
        self.setStyleSheet(STYLE)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        self.presets = {}
        for minutes in PRESETS:
            btn = simple(f'{minutes} min', lambda n=minutes: self.choose(n))
            btn.setParent(self)
            btn.setObjectName('duration')
            btn.setCheckable(True)
            btn.setAccessibleName(f'{minutes} minutes')
            self.presets[minutes] = btn
        self.action = simple('Start', self.toggle, primary=True)
        self.reset_button = simple('Reset', self.reset)
        for b in (self.action, self.reset_button):
            b.setParent(self)
        self.reset()
        self.api.changed.connect(self.changed)

    def preference(self):
        try:
            value = int(self.api.get('Focus', {}).get('minutes', 25))
        except (TypeError, ValueError, AttributeError):
            return 25
        return value if value in PRESETS else 25

    def changed(self, key):
        if key == 'Focus' and self.state in ('Ready', 'Complete'):
            self.reset()

    def choose(self, minutes):
        if self.state in ('Ready', 'Complete'):
            current = self.api.get('Focus', {})
            options = dict(current) if isinstance(current, dict) else {}
            options['minutes'] = minutes
            self.api.set('Focus', options)

    def reset(self):
        self.timer.stop()
        self.minutes = self.preference()
        self.remaining = self.minutes * 60
        self.set_state('Ready')

    def set_state(self, state):
        self.state = state
        self.action.setText({'Ready':'Start', 'Focus':'Pause', 'Paused':'Resume', 'Complete':'Again'}[state])
        for n, btn in self.presets.items():
            btn.setEnabled(state in ('Ready', 'Complete'))
            btn.setChecked(n == self.minutes)
            btn.setToolTip('Reset to change duration' if not btn.isEnabled() else f'{n} minutes')
        self.reset_button.setEnabled(state != 'Ready')
        self.update_readout()

    def toggle(self):
        if self.state == 'Focus':
            self.timer.stop()
            self.remaining = self.deadline - now()
            if self.remaining <= 0:
                self.finish()
            else:
                self.set_state('Paused')
            return
        if self.state == 'Complete':
            self.reset()
        self.deadline = now() + self.remaining
        self.set_state('Focus')
        self.tick()

    def update_readout(self):
        minutes, seconds = divmod(math.ceil(self.remaining), 60)
        self.readout = f'{minutes:02d}:{seconds:02d}'
        self.setAccessibleName(f'{self.state}, {minutes} minutes and {seconds} seconds remaining')
        self.update()

    def tick(self):
        if self.state != 'Focus':
            return
        self.remaining = self.deadline - now()
        if self.remaining <= 0:
            self.finish()
            return
        self.update_readout()
        # Align changes with the next displayed second and correct for late events.
        delay = self.remaining - math.ceil(self.remaining) + 1
        if self.isVisible() and self.api.get('motion', True):
            delay = min(delay, 0.125)
        self.timer.start(max(1, math.ceil(1000 * delay)))

    def finish(self):
        if self.state != 'Focus':
            return
        self.timer.stop()
        self.remaining = 0
        self.set_state('Complete')
        message = f'{self.minutes}-minute focus session complete.'
        self.api.toast(message)
        if not backend.DEV:
            QProcess.startDetached('/usr/bin/notify-send', [
                '--app-name=Workspace', '--icon=' + self.api.asset('workspace.png'),
                'Focus complete', f'You focused for {self.minutes} minutes. Time for a break.'])

    def closeEvent(self, event):
        self.reset()
        super().closeEvent(event)

    def resizeEvent(self, event):
        w, h = self.width(), self.height()
        self.wide = w >= 545 and w > 1.55 * h
        small = h < 245
        pad = 7 if small else 15
        gap = 5 if small else 9
        ph, ah = (27, 31) if small else (34, 39)
        total = ph + gap + ah
        if self.wide:
            pw = min(345, int(w * .49))
            space = min(430, w - pw - 3 * pad)
            left = (w - pw - space - pad) // 2
            self.dial = QRectF(left, 0, space, h)
            x = left + space + pad
            y = (h - total) // 2 + (13 if h >= 155 else 0)
        else:
            pw = min(w - 2 * pad, 346)
            space = min(460, h - total - pad - gap)
            top = max(0, (h - space - total - gap) // 2)
            self.dial = QRectF(0, top, w, space)
            x = (w - pw) // 2
            y = top + space + gap
        self.presets_rect = QRectF(x, y - 32, pw, 25)
        for i, b in enumerate(self.presets.values()):
            start = (pw + gap) * i // 4
            end = (pw + gap) * (i + 1) // 4
            b.setGeometry(x + start, y, end - start - gap, ph)
        first = int((pw - gap) * .61)
        self.action.setGeometry(x, y + ph + gap, first, ah)
        self.reset_button.setGeometry(x + first + gap, y + ph + gap, pw - first - gap, ah)

    def paintEvent(self, event):
        if not hasattr(self, 'dial'):
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        def text(rect, caption, size, color, bold=False):
            font = p.font()
            font.setPixelSize(max(9, int(size)))
            font.setWeight(font.Weight.DemiBold if bold else font.Weight.Normal)
            p.setFont(font)
            p.setPen(QColor(color))
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, caption)

        if self.wide and self.height() >= 155:
            text(self.presets_rect, 'Session length', 13, '#c7b6e2', True)
        compact = self.dial.height() < 145
        side = max(12, min(self.dial.width() - 18, self.dial.height() - 10, 365))
        center = self.dial.center()
        if compact:
            side = min(side, self.dial.width() * .35, 105)
            center.setX(center.x() - 61)
        r = side * .46
        dial = QRectF(center.x()-r, center.y()-r, 2*r, 2*r)
        halo = QRadialGradient(center, r*1.23)
        halo.setColorAt(0, QColor('#35294e'))
        halo.setColorAt(.77, QColor('#261e38'))
        halo.setColorAt(1, QColor(45, 29, 71, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(halo)
        p.drawEllipse(center, r*1.23, r*1.23)
        p.setBrush(Qt.BrushStyle.NoBrush)
        stroke = max(3., min(10., side * .042))
        p.setPen(QPen(QColor('#413451'), stroke))
        p.drawEllipse(dial)
        colors = QLinearGradient(dial.topLeft(), dial.bottomRight())
        colors.setColorAt(0, QColor('#e6d5ff'))
        colors.setColorAt(.5, QColor('#c8a0ff'))
        colors.setColorAt(1, QColor('#9770dc'))
        p.setPen(QPen(colors, stroke, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        portion = self.remaining / (60*self.minutes)
        if self.state in ('Ready', 'Complete'):
            p.drawEllipse(dial)
        else:
            p.drawArc(dial, 90*16, -round(5760*portion))
        if side >= 90:
            for i in range(60):
                angle = math.tau*i/60
                step = QPointF(math.sin(angle), -math.cos(angle))
                major = i % 5 == 0
                p.setPen(QPen(QColor('#bca5de' if major else '#68557f'), 1.2 if major else .8))
                outer = r - stroke - 3
                p.drawLine(center + step*outer, center + step*(outer-(.037 if major else .017)*side))
            if self.state in ('Paused', 'Focus'):
                # The active tick sweeps once per minute. The outer arc tracks the session.
                elapsed = self.minutes * 60 - self.remaining
                if not self.api.get('motion', True):
                    elapsed = math.floor(elapsed)
                angle = math.tau * elapsed / 60
                point = center + QPointF(math.sin(angle), -math.cos(angle)) * (outer - side*.018)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor('#e8cbff'))
                dot = max(1.6, side*.011)
                p.drawEllipse(point, dot, dot)
        if self.state in ('Paused','Focus'):
            end = center + QPointF(math.sin(math.tau*portion), -math.cos(math.tau*portion))*r
            p.setPen(QPen(QColor('#9570ce'), 1))
            p.setBrush(QColor('#fff5ff'))
            p.drawEllipse(end, stroke*.78, stroke*.78)

        if compact:
            cx = center.x() + r + 70
            cy = center.y()
            text(QRectF(cx-61, cy-24, 122, 31), self.readout, 25, '#f7efff', True)
            text(QRectF(cx-61, cy+6, 122, 18), self.state, 12, '#d0b7ed')
        else:
            cx,cy = center.x(), center.y()
            size = min(69, side*.195)
            text(QRectF(cx-r, cy-size*.69, 2*r, size*1.38), self.readout, size, '#f9f3ff', True)
            text(QRectF(cx-r, cy-side*.25, 2*r, side*.12), self.state,
                 min(17,max(11,side*.064)), '#d9c1f8', True)
            if side >= 170:
                if self.state == 'Focus':
                    note = 'Until ' + QTime.currentTime().addMSecs(round(self.remaining*1000)).toString('HH:mm')
                elif self.state == 'Complete':
                    note = 'Take a break'
                else:
                    note = f'{self.minutes} minutes'
                text(QRectF(cx-r, cy+side*.124, 2*r, side*.12), note,
                     min(15,max(10,side*.052)), '#c5b3d8')


def create(name, api):
    return Focus(api)
