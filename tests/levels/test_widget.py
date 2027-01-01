"""Run with /usr/bin/python3 test_widget.py [path/to/ion-dev] for offline Qt checks."""
import math
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from PyQt6.QtCore import QObject, QEvent, pyqtSignal
from PyQt6.QtWidgets import QApplication, QAbstractButton, QDialog, QSpinBox


SOURCE = Path("outputs/ion-dev").resolve()


def track(**changes):
    return dict(available=True, playing=True, artist="Test artist", title="Test song",
                album="Test album", track_id="/track/one", position=20, length=200,
                bpm=90) | changes | {"spotify": False}


class FakeApi(QObject):
    changed = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.settings = {}
        self.calls = []

    def asset(self, name):
        return str(SOURCE / "assets" / name)

    def get(self, key, default=None):
        return self.settings.get(key, default)

    def set(self, key, value):
        self.settings[key] = value
        self.changed.emit(key)

    def rpc(self, method, data, callback=None):
        self.calls.append((method, data.get("action")))
        if callback:
            callback({"available": False, "spotify": False}, "")


class SpotifyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        home = cls.enterClassContext(tempfile.TemporaryDirectory())
        cls.enterClassContext(patch.dict(os.environ, HOME=home, XDG_RUNTIME_DIR=home,
            XDG_CONFIG_HOME=home + "/config", XDG_CACHE_HOME=home + "/cache",
            XDG_DATA_HOME=home + "/data", QT_QPA_PLATFORM="offscreen",
            DBUS_SESSION_BUS_ADDRESS="unix:path=" + home + "/no-bus",
            PULSE_SERVER="unix:" + home + "/no-audio"))
        cls.enterClassContext(patch.object(sys, "argv", [sys.argv[0], "--test"]))
        cls.enterClassContext(patch.object(sys, "path", [str(SOURCE), *sys.path]))
        cls.enterClassContext(patch.object(sys, "dont_write_bytecode", True))
        import media_native
        cls.media = media_native
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.now = 1000.0
        clock = self.enterContext(patch.object(self.media, "time", wraps=time))
        clock.monotonic.side_effect = lambda: self.now
        self.api = FakeApi()
        self.widget = self.make_widget()

    def make_widget(self):
        widget = self.media.Spotify(self.api)
        self.addCleanup(self.dispose, widget)
        widget.resize(440, 272)
        widget.show()
        self.app.processEvents()
        return widget

    def dispose(self, widget):
        widget.close()
        widget.deleteLater()
        self.app.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def tearDown(self):
        self.assertTrue(self.api.calls)
        self.assertEqual(set(self.api.calls), {("music", "status")})

    def advance_second(self):
        before = self.widget.phase
        for _ in range(32):
            self.now += 1 / 32
            self.widget.tick()
        return (self.widget.phase - before) % 360

    def dialog(self):
        self.widget.details()
        self.app.processEvents()
        dialogs = [d for d in self.widget.findChildren(QDialog) if d.isVisible()]
        self.assertEqual(len(dialogs), 1)
        self.assertFalse(dialogs[0].isModal())
        return dialogs[0]

    def button(self, dialog, label):
        self.app.processEvents()
        buttons = [b for b in dialog.findChildren(QAbstractButton)
                   if b.text().startswith(label) and b.isVisible() and b.isEnabled()]
        self.assertEqual(len(buttons), 1, label)
        return buttons[0]

    def test_record_speed_changes_but_playback_time_does_not(self):
        for bpm in (60, 120, 180):
            with self.subTest(bpm=bpm):
                self.widget.set_data(track(bpm=bpm))
                self.assertEqual(self.widget.bpm, bpm)
                self.assertIn(str(bpm), self.widget.tempo)
                self.assertAlmostEqual(self.widget.lap, 3840 / bpm)
                self.assertAlmostEqual(self.advance_second(), 360 * bpm / 3840)
                self.assertEqual(self.widget.wave.value(), 1050)  # 21 of 200 seconds

    def test_can_and_vinyl_have_independent_turns(self):
        w = self.widget
        self.assertFalse(w.can.isNull())
        for bpm in (30, 60, 120, 123.5, 180, 300):
            with self.subTest(bpm=bpm):
                w.set_data(track(bpm=bpm))
                self.assertAlmostEqual(w.can_lap, 480 / bpm)
                self.assertIn(f'Can {480 / bpm:.1f} s', w.tempo)
                start = w.can_phase
                self.assertAlmostEqual(self.advance_second(), 360 * bpm / 3840)
                self.assertAlmostEqual((w.can_phase - start) % 360, 360 * bpm / 480)
                # Observe the actual paint transform so an accidental second
                # rotation inherited from the record cannot go unnoticed.
                angles = []
                def observe(p, rect, pixmap):
                    if pixmap is w.can:
                        transform = p.worldTransform()
                        angles.append(math.degrees(math.atan2(transform.m12(), transform.m11())))
                with patch.object(self.media, 'image', observe):
                    w.grab()
                self.assertEqual(len(angles), 1)
                self.assertAlmostEqual(angles[0] % 360, (13 + w.can_phase) % 360)

    def test_can_keeps_its_angle_on_tempo_changes_and_stops_when_hidden(self):
        w = self.widget
        w.set_data(track(bpm=60))
        self.now += .25
        self.api.set('media.tempo', {w.titlekey: 120})
        self.assertAlmostEqual(w.can_phase, 11.25)
        self.now += .25
        w.tick()
        self.assertAlmostEqual(w.can_phase, 33.75)
        w.set_data(track(track_id='/other', bpm=None))
        self.assertAlmostEqual(w.can_phase, 33.75)
        self.assertEqual(w.can_lap, 32)
        self.advance_second()
        self.assertAlmostEqual(w.can_phase, 45)
        w.hide()
        self.now += 90
        w.set_data(track(bpm=180))
        self.assertAlmostEqual(w.can_phase, 45)
        w.show()
        w.set_data(track(bpm=60))
        self.assertEqual(w.bpm, 120)  # Original track's manual override.
        self.advance_second()
        self.assertAlmostEqual(w.can_phase, 135)

    def test_invalid_tempo_never_reuses_previous_song(self):
        for bpm in (None, 0, -1, True, 9999, math.nan, math.inf, "bad", [], {}):
            with self.subTest(bpm=bpm):
                self.widget.set_data(track(bpm=140))
                self.widget.set_data(track(track_id="/track/two", bpm=bpm))
                self.assertIsNone(self.widget.bpm)
                self.assertNotIn("140", self.widget.tempo)
                self.assertTrue(0 < self.widget.lap < math.inf)
                self.assertTrue(math.isfinite(self.advance_second()))

    def test_pause_and_reduced_motion(self):
        self.widget.set_data(track(playing=False))
        self.assertEqual(self.advance_second(), 0)
        self.assertEqual(self.widget.can_phase, 0)
        self.assertEqual(self.widget.wave.value(), 1000)
        self.api.set("motion", "Reduced")
        self.widget.set_data(track())
        self.assertEqual(self.advance_second(), 0)
        self.assertEqual(self.widget.can_phase, 0)
        self.assertEqual(self.widget.wave.value(), 1050)
        self.api.set("motion", True)
        self.assertGreater(self.advance_second(), 0)
        self.assertGreater(self.widget.can_phase, 0)

    def test_position_bounds_and_missing_fields(self):
        for seconds, expected in ((-20, 0), (55, 2750), (208, 10000)):
            self.widget.set_data(track(position=seconds, playing=False))
            self.assertEqual(self.widget.wave.value(), expected)
        self.widget.set_data({"available": True, "spotify": False, "title": "Stream"})
        self.assertIsNone(self.widget.bpm)
        self.assertFalse(self.widget.wave.isEnabled())
        self.assertEqual(self.widget.wave.value(), 0)

    def test_manual_override_tracks_identity_and_resets(self):
        w = self.widget
        w.set_data(track())
        dialog = self.dialog()
        dialog.findChild(QSpinBox).setValue(147)
        self.button(dialog, "Set BPM").click()
        self.assertEqual(w.override, 147)
        w.set_data(track(position=27))
        self.assertEqual(w.bpm, 147)
        self.assertAlmostEqual(w.lap, 3840 / 147)
        self.assertAlmostEqual(w.can_lap, 480 / 147)
        # A different recording can have the same visible metadata.
        w.set_data(track(track_id="/track/two", bpm=88))
        self.assertIsNone(w.override)
        self.assertEqual(w.bpm, 88)
        w.set_data(track())
        self.assertEqual(w.bpm, 147)
        self.button(dialog, "Reset").click()
        self.assertIsNone(w.override)
        self.assertEqual(w.bpm, 90)

    def test_tapping_without_track_id(self):
        w = self.widget
        song = track(bpm=None)
        del song["track_id"]
        w.set_data(song)
        dialog = self.dialog()
        tap = self.button(dialog, "Tap tempo")
        for _ in range(4):
            tap.click()
            self.now += 0.5
        self.assertEqual(w.bpm, 120)
        self.assertEqual(w.override, 120)
        self.assertAlmostEqual(w.lap, 32)
        self.assertAlmostEqual(w.can_lap, 4)
        self.button(dialog, "Reset").click()
        self.assertIsNone(w.bpm)
        self.assertFalse(w.taps)
        tap.click()
        self.assertTrue(w.taps)
        w.set_data(song | {"title": "Different song"})
        self.assertFalse(w.taps)

    def test_two_widgets_and_compact_layouts(self):
        other = self.make_widget()
        for widget in (self.widget, other):
            widget.set_data(track(title="A long title " * 20, bpm=180))
            for width, height in ((220, 104), (330, 144), (192, 360), (600, 320)):
                widget.resize(width, height)
                self.app.processEvents()
                self.assertFalse(widget.grab().isNull())
                self.assertTrue(widget.rect().contains(widget.wave.geometry()))
        self.dialog()
        self.dialog()
        self.widget.hide()
        self.assertFalse(self.widget.clock.isActive())
        self.assertFalse(self.widget.poll.isActive())
        self.assertTrue(other.isVisible())


if __name__ == "__main__":
    if len(sys.argv) > 1 and not sys.argv[1].startswith("-"):
        SOURCE = Path(sys.argv.pop(1)).resolve()
    unittest.main()
