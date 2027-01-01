"""Run with /usr/bin/python3 test_widget.py [path/to/ion-dev] for offline Qt checks."""
from copy import deepcopy
import math
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from PyQt6.QtCore import QObject, QEvent, QPoint, Qt, pyqtSignal
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QAbstractButton, QDialog, QMenu, QSpinBox, QWidget


SOURCE = Path("outputs/ion-dev").resolve()


def track(**changes):
    return dict(available=True, playing=True, artist="Test artist", title="Test song",
                album="Test album", track_id="/track/one", position=20, length=200,
                bpm=90) | changes | {"spotify": False}


def spotify_item(**changes):
    return dict(spotify=True, title="Tåke & lys", artist="A&B", album="Vintersol",
                track_id="/com/spotify/track/" + "T" * 22, url="spotify:track:" + "T" * 22,
                album_uri="spotify:album:" + "L" * 22, artist_names=["A&B"],
                artist_uris=["spotify:artist:" + "A" * 22]) | changes


class FakeApi(QObject):
    changed = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.settings = {}
        self.calls = []
        self.pending_links = []
        self.toasts = []

    def asset(self, name):
        return str(SOURCE / "assets" / name)

    def get(self, key, default=None):
        return self.settings.get(key, default)

    def set(self, key, value):
        self.settings[key] = value
        self.changed.emit(key)

    def toast(self, message):
        self.toasts.append(message)

    def rpc(self, method, data, callback=None):
        if method == "openSpotify":
            self.pending_links.append((data, callback))
            return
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
        self.assertFalse(self.api.pending_links, "Unexpected Spotify navigation")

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

    def finish_open(self, kind, item, *, search=False, error="", **extra):
        self.assertEqual(len(self.api.pending_links), 1)
        data, callback = self.api.pending_links.pop()
        self.assertEqual(data, dict(kind=kind, item=item, **extra))
        callback(None if error else {"search": search}, error)

    def test_spotify_links_by_mouse_and_keyboard(self):
        w = self.widget
        item = spotify_item()
        w.set_data(track(playing=False, art="https://example.invalid/cover") | item)
        w.wave.setFocus()
        tab_stops = set()
        while (focused := self.app.focusWidget()) not in tab_stops:
            self.assertIsNotNone(focused)
            tab_stops.add(focused)
            QTest.keyClick(focused, Qt.Key.Key_Tab)
        for kind, field in (("track", "title"), ("album", "album"), ("artist", "artist")):
            with self.subTest(kind=kind):
                link = w.links[kind]
                self.assertEqual(link.text(), item[field])
                self.assertIn(item[field], link.accessibleName())
                self.assertTrue(link.shortcut().isEmpty())
                self.assertEqual(link.cursor().shape(), Qt.CursorShape.PointingHandCursor)
                self.assertIn(link, tab_stops)
                QTest.mouseClick(link, Qt.MouseButton.LeftButton)
                self.finish_open(kind, item)
                link.setFocus()
                self.assertIs(self.app.focusWidget(), link)
                for key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
                    QTest.keyClick(link, key)
                    self.finish_open(kind, item)
        self.assertFalse(w.playing())
        self.assertEqual(w.wave.value(), 1000)
        self.assertFalse(self.api.toasts)

    def test_artist_menu_keeps_original_credits_when_song_changes(self):
        names = ["A&B", "Singer, Jr.", "Guest"]
        item = spotify_item(artist=", ".join(names), artist_names=names,
                            artist_uris=["spotify:artist:" + c * 22 for c in "ABC"])
        w = self.widget
        song = track() | deepcopy(item)
        w.set_data(song)
        link = w.links["artist"]
        QTest.keyClick(link, Qt.Key.Key_Return)
        menu = link.findChild(QMenu)
        self.assertIsNotNone(menu)
        self.assertTrue(menu.isVisible())
        self.assertFalse(self.api.pending_links)
        self.assertEqual([a.text() for a in menu.actions()], [n.replace("&", "&&") for n in names])
        w.set_data(track(track_id="/track/two"))
        song["artist_names"].clear()
        song["artist_uris"].clear()
        menu.setActiveAction(menu.actions()[1])
        QTest.keyClick(menu, Qt.Key.Key_Return)
        self.finish_open("artist", item, artist_index=1)

    def test_sparse_artist_credits_preserve_indices_and_skip_empty_menus(self):
        w = self.widget
        item = spotify_item(artist_names=["", "A&B"], artist_uris=["", "spotify:artist:" + "A" * 22])
        w.set_data(track() | item | {"artist_names": [None, " A&B "]})
        link = w.links["artist"]
        QTest.mouseClick(link, Qt.MouseButton.LeftButton)
        self.finish_open("artist", item, artist_index=1)
        item = spotify_item(artist_names=["", ""], artist_uris=["", ""])
        w.set_data(track() | item)
        QTest.mouseClick(link, Qt.MouseButton.LeftButton)
        self.finish_open("artist", item, search=True)
        self.assertIsNone(link.findChild(QMenu))

    def test_links_ignore_track_switch_during_press_but_allow_position_polls(self):
        w = self.widget
        song = track(artist="Singer, Jr.")
        w.set_data(song)
        link = w.links["artist"]
        QTest.mousePress(link, Qt.MouseButton.LeftButton)
        self.assertTrue(link.isDown())
        w.set_data(song | {"track_id": "/track/two"})
        QTest.mouseMove(link, QPoint(2, 2))
        QTest.mouseRelease(link, Qt.MouseButton.LeftButton)
        self.assertFalse(self.api.pending_links)
        QTest.keyPress(link, Qt.Key.Key_Space)
        self.assertTrue(link.isDown())
        w.set_data(song)
        QTest.keyRelease(link, Qt.Key.Key_Space)
        self.assertFalse(self.api.pending_links)
        QTest.mousePress(link, Qt.MouseButton.LeftButton)
        w.set_data(w.data | {"position": 21})
        QTest.mouseRelease(link, Qt.MouseButton.LeftButton)
        # Another player may provide only a display name, even one containing a comma.
        item = {k: w.data[k] for k in ("spotify", "track_id", "title", "artist", "album")}
        self.finish_open("artist", item, search=True)
        self.assertEqual(len(self.api.toasts), 1)
        self.assertIn("search", self.api.toasts[0].lower())

    def test_navigation_error_does_not_replace_new_playback_state(self):
        w = self.widget
        item = spotify_item()
        w.set_data(track() | item)
        QTest.mouseClick(w.links["track"], Qt.MouseButton.LeftButton)
        w.set_data(track(title="Next song", bpm=125, position=40))
        self.finish_open("track", item, error="private launcher details")
        self.assertEqual(len(self.api.toasts), 1)
        self.assertNotIn("private launcher details", self.api.toasts[0])
        self.assertEqual(w.links["track"].text(), "Next song")
        self.assertEqual(w.wave.value(), 2000)
        self.assertEqual(w.bpm, 125)

    def test_missing_metadata_does_not_leave_clickable_placeholders(self):
        w = self.widget
        w.set_data(track() | spotify_item())
        w.set_data(track(artist="", album=""))
        self.assertTrue(w.links["track"].isEnabled())
        self.assertFalse(w.links["artist"].isEnabled())
        self.assertFalse(w.links["album"].isVisible())
        w.set_data({"available": False})
        for link in w.links.values():
            self.assertFalse(link.isVisible() and link.isEnabled())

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

    def test_late_poll_while_workspace_minimized(self):
        workspace = QWidget()
        self.addCleanup(self.dispose, workspace)
        w = self.media.Spotify(self.api)
        w.setParent(workspace)
        workspace.show()
        self.app.processEvents()
        song = track(bpm=None) | spotify_item()
        with (patch.object(self.media, "sys", argv=["workspace"]),
              patch.object(w.probe, "read", return_value=(None, False)) as read,
              patch.object(self.api, "rpc") as rpc):
            w.set_data(song)
            self.assertTrue(read.call_args.args[1])
            w.request()
            reply = rpc.call_args.args[-1]
            workspace.showMinimized()
            self.app.processEvents()
            self.assertTrue(workspace.isMinimized())
            angles = w.phase, w.can_phase
            self.now += 10
            reply(song, "")
            self.assertFalse(read.call_args.args[1])
            self.api.set("snow", False)
            self.assertFalse(w.poll.isActive())
            self.assertFalse(w.clock.isActive())
            self.now += 10
            w.tick()
            self.assertEqual((w.phase, w.can_phase), angles)

            workspace.showNormal()
            self.app.processEvents()
            self.assertEqual(rpc.call_count, 2)
            rpc.call_args.args[-1](song, "")
            self.assertTrue(read.call_args.args[1])
            self.assertTrue(w.poll.isActive())
            self.assertTrue(w.clock.isActive())
            self.assertEqual((w.phase, w.can_phase), angles)
            self.now += 1
            w.tick()
            self.assertGreater(w.can_phase, angles[1])

    def test_tile_revealed_while_minimized_waits_for_workspace_restore(self):
        workspace = QWidget()
        self.addCleanup(self.dispose, workspace)
        w = self.media.Spotify(self.api)
        w.setParent(workspace)
        workspace.show()
        self.app.processEvents()
        with patch.object(self.api, "rpc") as rpc:
            w.hide()
            workspace.showMinimized()
            self.app.processEvents()
            # Alt+Tab to a fitted browser can reveal all tiles before Home returns.
            w.show()
            self.app.processEvents()
            self.assertTrue(workspace.isMinimized())
            rpc.assert_not_called()
            self.assertFalse(w.pending)
            self.assertFalse(w.poll.isActive())
            self.assertFalse(w.clock.isActive())

            workspace.showNormal()
            self.app.processEvents()
            rpc.assert_called_once()
            self.assertEqual(rpc.call_args.args[:2], ("music", {"action": "status", "seconds": 0}))
            rpc.call_args.args[-1](track(), "")
            self.assertTrue(w.poll.isActive())
            self.assertTrue(w.clock.isActive())

    def test_workspace_first_shown_minimized_polls_on_restore(self):
        workspace = QWidget()
        self.addCleanup(self.dispose, workspace)
        w = self.media.Spotify(self.api)
        w.setParent(workspace)
        with patch.object(self.api, "rpc") as rpc:
            workspace.showMinimized()
            self.app.processEvents()
            rpc.assert_not_called()
            workspace.showNormal()
            self.app.processEvents()
            rpc.assert_called_once()
            self.assertTrue(w.poll.isActive())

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
            widget.set_data(track(title="A long title " * 20, artist="Artist " * 20,
                                  album="Album " * 20, bpm=180))
            for width, height in ((220, 104), (330, 144), (192, 360), (600, 320)):
                widget.resize(width, height)
                self.app.processEvents()
                self.assertFalse(widget.grab().isNull())
                self.assertTrue(widget.rect().contains(widget.wave.geometry()))
                controls = [widget.wave, widget.badge, widget.device, *widget.order.controls.values()]
                for kind in ("album", "track", "artist"):
                    with self.subTest(size=(width, height), kind=kind):
                        link = widget.links[kind]
                        rect = link.geometry()
                        self.assertTrue(link.isVisible() and link.isEnabled())
                        self.assertTrue(rect.isValid() and widget.rect().contains(rect))
                        self.assertIs(widget.childAt(rect.center()), link)
                        for other_control in controls:
                            self.assertFalse(rect.intersects(other_control.geometry()),
                                             other_control.accessibleName())
                        controls.append(link)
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
