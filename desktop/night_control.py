"""Keep the Settings switch and KWin's Night Light state in sync."""
import os
from PyQt6.QtCore import QObject, QTimer, QSignalBlocker, pyqtSignal
from PyQt6.QtWidgets import QLabel
import backend
from system_native import night_kelvin, night_strength


class NightControl(QObject):
    """One coalescing write queue per desktop, independent of page lifetime."""
    updated = pyqtSignal()

    def __init__(self, api):
        super().__init__(api)
        self.api = api
        self.state = {}
        self.enabled = False
        try:
            self.strength = max(1, min(100, int(api.get('strength', 20))))
        except (TypeError, ValueError, OverflowError):
            self.strength = 20
        self.next_value = None
        self.writing = self.reading = False
        self.revision = 0
        self.delay = QTimer(self, singleShot=True, interval=140)
        self.delay.timeout.connect(self.flush)

    def _sync(self, status):
        self.state = status or {}
        self.enabled = bool(self.state.get('enabled'))
        if self.enabled and self.state.get('manual') and self.state.get('running'):
            self.strength = night_strength(self.state['target'])
        self.updated.emit()

    def refresh(self):
        if self.reading or self.writing or self.next_value is not None:return
        self.reading = True
        version = self.revision
        def received(status, error):
            self.reading = False
            if self.revision == version:
                self._sync(status if not error else {})
        self.api.rpc('systemStatus', {'page':'night'}, received)

    def toggle(self, enabled):
        self.enabled = bool(enabled)
        self.schedule(immediate=True)

    def adjust(self, value):
        self.strength = value
        self.api.set('strength', value)
        if self.enabled:self.schedule()
        else:self.updated.emit()

    def schedule(self, immediate=False):
        self.revision += 1
        self.next_value = dict(enabled=self.enabled, strength=self.strength)
        self.updated.emit()
        if immediate:self.flush()
        else:self.delay.start()

    def flush(self):
        self.delay.stop()
        if self.writing or self.next_value is None:return
        self.writing = True
        request, self.next_value = self.next_value, None
        def applied(status, error):
            self.writing = False
            if self.next_value is not None:
                if not self.delay.isActive():self.flush()
                return
            if error or not status:
                self.api.toast(error or 'Could not apply Night Light.')
                self._sync(self.state)
                self.refresh()
                return
            self.api.set('tint', status['enabled'])
            self._sync(status)
        self.api.rpc('systemAction', dict(action='night', value=request), applied)


class NightBinding(QObject):
    """Connect an existing switch, slider and labels while the page exists."""
    def __init__(self, api, switch, slider, value):
        super().__init__(switch)
        self.switch, self.slider, self.value = switch, slider, value
        self.caption = switch.parentWidget().findChild(QLabel, 'caption')
        self.switch.setEnabled(False)
        self.slider.setEnabled(False)
        if backend.DEV or os.getenv('ION_LIVE')!='1':
            self.caption.setText('Available on the live desktop.')
            return
        if not hasattr(api, 'night_control'):api.night_control = NightControl(api)
        self.controller = api.night_control
        self.switch.toggled.connect(self.controller.toggle)
        self.slider.valueChanged.connect(self.controller.adjust)
        self.slider.sliderReleased.connect(self.controller.flush)
        self.controller.updated.connect(self.display)
        if self.controller.state:self.display()
        self.poll = QTimer(self, interval=2200)
        self.poll.timeout.connect(self.refresh)
        self.poll.start()
        self.controller.refresh()

    def refresh(self):
        if self.switch.isVisible():self.controller.refresh()

    def display(self):
        c = self.controller
        available = bool(c.state.get('available'))
        self.slider.setEnabled(available)
        self.switch.setEnabled(available)
        if self.switch.isChecked() != c.enabled:
            with QSignalBlocker(self.switch):self.switch.setChecked(c.enabled)
            self.switch.slide(c.enabled)
        if not self.slider.isSliderDown():
            with QSignalBlocker(self.slider):self.slider.setValue(c.strength)
        self.value.setText(f'{self.slider.value()}%')
        if not available:note='KDE Night Light unavailable.'
        elif c.writing or c.next_value is not None:note='Applying Night Light…'
        elif not c.enabled:note='Warm the entire screen, including open apps.'
        elif c.state.get('inhibited'):note='Night Light is paused by KDE or an app.'
        elif not c.state.get('manual'):note='KDE schedule active. Adjust for constant warmth.'
        else:note=f"Night Light   ·   {c.state['target']} K"
        self.caption.setText(note)
        self.switch.setAccessibleDescription(note)
        self.switch.setToolTip(note)
        self.slider.setToolTip(f'{night_kelvin(self.slider.value())} K')


class NightTile(QObject):
    """Use the same queue and live readback as the Settings intensity slider."""
    def __init__(self, api, button):
        super().__init__(button)
        self.button=button
        if not hasattr(api,'night_control'):api.night_control=NightControl(api)
        self.controller=api.night_control
        self.controller.updated.connect(self.display)
        self.button.toggled.connect(self.controller.toggle)
        self.display()
        self.controller.refresh()

    def display(self):
        c=self.controller
        self.button.setEnabled(bool(c.state.get('available')))
        with QSignalBlocker(self.button):self.button.setChecked(c.enabled)
        self.button.setToolTip('Adjust intensity in Settings → Red light' if self.button.isEnabled()
                               else 'Night Light unavailable')


def bind_tile(api, button):
    if not backend.DEV and os.getenv('ION_LIVE')=='1':
        button.binding=NightTile(api,button)
    else:button.setToolTip('Available on the live desktop.')
