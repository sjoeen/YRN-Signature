"""Exercise the packaged QML with a private Qt view and synthetic SDDM models."""
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from PyQt6.QtCore import QObject, QPointF, QRectF, Qt, QUrl
from PyQt6.QtGui import QGuiApplication, QImage, QInputMethodEvent
from PyQt6.QtQuick import QQuickView
from PyQt6.QtTest import QTest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools'))
import login


# QML resolves the same names that SDDM injects. The mock keeps only the
# submission length, login name and session index. No display manager runs.
GREETER = '''
import QtQuick
Main {
    ListModel {
        id: userModel
        property int lastIndex: 50
        property bool containsAllUsers: true
        property string lastUser: ""
        ListElement { name: "fixture"; realName: "Alex"; needsPassword: true }
        ListElement { name: "guest"; realName: ""; needsPassword: false }
    }
    ListModel {
        id: sessionModel
        property int lastIndex: 50
        ListElement { name: "First session"; file: "first.desktop" }
        ListElement { name: "Second session"; file: "second.desktop" }
    }
    QtObject {
        id: keyboard
        objectName: "mockKeyboard"
        property int currentLayout: 0
        property var layouts: [{shortName:"EN", longName:"English"}, {shortName:"NO", longName:"Norwegian"}]
    }
    QtObject {
        id: sddm
        objectName: "mockSDDM"
        property bool canReboot: true
        property bool canPowerOff: true
        property bool canSuspend: true
        property int powerCalls: 0
        property int submissions: 0
        property int inputLength: -1
        property int sessionIndex: -1
        property string accountName: ""
        signal loginFailed()
        signal loginSucceeded()
        function login(name, input, index) {
            submissions++
            inputLength = input.length
            sessionIndex = index
            accountName = name
        }
        function suspend() { powerCalls++ }
        function reboot() { powerCalls++ }
        function powerOff() { powerCalls++ }
    }
    function removeSession() { sessionModel.remove(sessionModel.count - 1) }
    function removeFirstSession() { sessionModel.remove(0) }
    function renameFirstSession() { sessionModel.setProperty(0, "name", "Replacement session") }
    function replaceSessionFile() { sessionModel.setProperty(0, "file", "other.desktop") }
    function moveFirstUser() { userModel.move(0, 1, 1) }
    function removeSecondUser() { userModel.remove(1) }
    function renameFirstUser() { userModel.setProperty(0, "name", "renamed") }
    function changeLoginPolicy() { userModel.setProperty(0, "needsPassword", false) }
    function addFirstUser() { userModel.insert(0, {name: "new", realName: "Casey", needsPassword: true}) }
    function removeFirstUser() { userModel.remove(0) }
}
'''


class ThemeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        home = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        # Logical sizes of 1280x800, 1920x810 and 720x1280 at 1x, 1.25x and 2x.
        displays = home/'screens.json'
        displays.write_text(json.dumps({'screens': [
            dict(name='portrait', x=4000, width=1440, height=2560, logicalDpi=192),
            dict(name='wide', x=1600, width=2400, height=1012, logicalDpi=120),
            dict(name='laptop', x=0, width=1280, height=800, logicalDpi=96),
        ]}))
        cls.enterClassContext(patch.dict(
            os.environ, clear=True, HOME=str(home), PATH='/usr/bin:/bin', LANG='C.UTF-8',
            XDG_RUNTIME_DIR=str(home), XDG_CONFIG_DIRS=str(home), QT_QPA_PLATFORM=f'offscreen:configfile={displays}',
            QT_QUICK_BACKEND='software', QT_QUICK_CONTROLS_STYLE='Basic', QML_DISABLE_DISK_CACHE='1',
            DBUS_SESSION_BUS_ADDRESS='unix:path=/nonexistent', DBUS_SYSTEM_BUS_ADDRESS='unix:path=/nonexistent'))
        cls.app = QGuiApplication([])
        cls.app.setQuitOnLastWindowClosed(False)
        for system, directory in ((True, 'greeter'), (False, 'splash')):
            for name, data in login.package(system, login.SOURCE).items():
                path = home/directory/name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
        cls.greeter = home/'greeter/Test.qml'
        cls.greeter.write_text(GREETER)
        cls.splash = home/'splash/contents/splash/Splash.qml'

    def setUp(self):
        self.view = QQuickView()
        self.view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
        self.view.setColor(Qt.GlobalColor.transparent)
        self.warnings = []
        self.view.engine().warnings.connect(lambda errors: self.warnings.extend(e.toString() for e in errors))

    def tearDown(self):
        self.view.close()
        self.view.deleteLater()
        QTest.qWait(10)
        self.assertEqual(self.warnings, [])

    def load(self, path, width=1280, height=800):
        self.view.resize(width, height)
        self.view.setSource(QUrl.fromLocalFile(str(path)))
        self.assertEqual(self.view.status(), QQuickView.Status.Ready, self.warnings)
        self.view.show()
        self.view.requestActivate()
        QTest.qWait(40)
        self.root = self.view.rootObject()

    def item(self, name):
        child = self.root.findChild(QObject, name)
        self.assertIsNotNone(child, name)
        return child

    def focus(self):
        return self.view.activeFocusItem().objectName()

    def key(self, key, modifier=Qt.KeyboardModifier.NoModifier):
        QTest.keyClick(self.view, key, modifier)
        QTest.qWait(20)

    def compose(self, preedit='', commit=''):
        event = QInputMethodEvent(preedit, [])
        if commit:
            event.setCommitString(commit)
        self.app.sendEvent(self.view, event)
        QTest.qWait(20)

    def mouse(self, name, event=QTest.mouseClick):
        item = self.item(name)
        centre = item.mapToScene(QPointF(item.width()/2, item.height()/2)).toPoint()
        event(self.view, Qt.MouseButton.LeftButton, pos=centre)
        QTest.qWait(40)

    def next_option(self, name):
        self.mouse(name)
        self.key(Qt.Key.Key_Down)
        self.key(Qt.Key.Key_Return)

    def assert_forgotten(self):
        entry = self.item('password')
        self.assertEqual(entry.property('length'), 0)
        self.assertFalse(entry.property('inputMethodComposing'))
        self.assertEqual(entry.property('displayText'), '')
        self.assertFalse(entry.property('canUndo') or entry.property('canRedo'))

    def wait_until(self, condition):
        deadline = time.monotonic() + 4
        while not condition() and time.monotonic() < deadline:
            QTest.qWait(25)
        self.assertTrue(condition())

    def test_account_and_session_choices(self):
        self.load(self.greeter)
        backend = self.item('mockSDDM')
        self.assertEqual(self.focus(), 'password')
        self.assertEqual(self.root.property('loginName'), 'fixture')
        self.assertEqual(self.item('session').property('currentIndex'), 0)
        self.key(Qt.Key.Key_A)
        self.next_option('account')
        self.assert_forgotten()
        self.assertEqual(self.focus(), 'submit')
        self.assertFalse(self.root.property('needsPassword'))
        self.key(Qt.Key.Key_Return)
        self.assertEqual(backend.property('accountName'), 'guest')
        self.assertEqual(backend.property('inputLength'), 0)
        backend.loginFailed.emit()
        QTest.qWait(30)
        self.next_option('account')
        self.assertEqual(self.focus(), 'username')
        self.assertFalse(self.root.property('canLogin'))
        self.key(Qt.Key.Key_T)
        self.key(Qt.Key.Key_Return)
        self.assertEqual(self.focus(), 'password')
        self.assertEqual(self.root.property('loginName'), 't')
        self.mouse('userBack')
        self.assertEqual(self.root.property('loginName'), 'fixture')
        self.next_option('session')
        self.assertEqual(self.item('session').property('currentIndex'), 1)
        self.key(Qt.Key.Key_A)
        self.root.removeSession()
        self.assert_forgotten()
        self.assertEqual(self.item('session').property('currentIndex'), 0)
        self.assertFalse(self.item('session').isVisible())
        self.assertTrue(self.root.property('canLogin'))
        self.root.removeSession()
        self.key(Qt.Key.Key_Return)
        self.assertFalse(self.item('submit').isEnabled())
        self.assertTrue(self.item('notice').property('text'))
        self.assertEqual(backend.property('submissions'), 1)

    def test_submission_failure_and_success(self):
        self.load(self.greeter)
        backend = self.item('mockSDDM')
        password = self.item('password')
        self.key(Qt.Key.Key_A)
        self.next_option('session')
        self.assert_forgotten()
        self.next_option('layout')
        self.assertEqual(self.item('mockKeyboard').property('currentLayout'), 1)
        password.setProperty('text', 'x'*511)
        self.key(Qt.Key.Key_X)
        self.mouse('reveal', QTest.mousePress)
        self.assertEqual(password.property('displayText'), 'x'*512)
        self.mouse('reveal', QTest.mouseRelease)
        self.assertNotIn('x', password.property('displayText'))
        self.key(Qt.Key.Key_Return)
        self.key(Qt.Key.Key_Return)
        self.assertEqual(backend.property('submissions'), 1)
        self.assertEqual(backend.property('sessionIndex'), 1)
        self.assertEqual(backend.property('accountName'), 'fixture')
        self.assertEqual(backend.property('inputLength'), 512)
        self.assertTrue(self.root.property('busy'))
        self.assert_forgotten()
        backend.loginFailed.emit()
        QTest.qWait(30)
        self.assertEqual(self.focus(), 'password')
        self.assertTrue(self.root.property('errorMessage'))
        self.key(Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
        self.assert_forgotten()
        self.key(Qt.Key.Key_A)
        self.assertFalse(self.root.property('errorMessage'))
        self.key(Qt.Key.Key_Return)
        backend.loginSucceeded.emit()
        self.assertTrue(self.root.property('accepted'))
        self.assertFalse(self.root.property('canLogin'))
        self.assertEqual(backend.property('submissions'), 2)
        self.assert_forgotten()
        # The settled greeter badge and the first Plasma frame share a position
        # and scale despite using different parent items.
        badge = self.item('signatureBadge')
        self.wait_until(lambda: self.root.property('departure') == 1 and not badge.parentItem().property('arrival'))
        bounds = badge.mapRectToScene(QRectF(0, 0, badge.width(), badge.height()))
        self.load(self.splash)
        badge = self.item('signatureBadge')
        self.assertEqual(badge.mapRectToScene(QRectF(0, 0, badge.width(), badge.height())), bounds)

    def test_changes_at_selected_session_index_clear_password(self):
        self.load(self.greeter)
        session = self.item('session')
        self.key(Qt.Key.Key_A)
        self.root.renameFirstSession()
        self.assertEqual(session.property('currentText'), 'Replacement session')
        self.assert_forgotten()
        self.key(Qt.Key.Key_B)
        self.root.replaceSessionFile()
        self.assert_forgotten()
        self.key(Qt.Key.Key_C)
        self.mouse('session')
        self.root.removeFirstSession()
        QTest.qWait(30)
        self.assert_forgotten()
        self.assertEqual(session.property('currentIndex'), 0)
        self.assertEqual(session.property('currentText'), 'Second session')
        self.assertFalse(session.isVisible())
        self.assertEqual(self.focus(), 'password')
        self.key(Qt.Key.Key_X)
        self.key(Qt.Key.Key_Return)
        self.assertEqual(self.item('mockSDDM').property('inputLength'), 1)

    def test_account_changes_never_retarget_credentials(self):
        self.load(self.greeter)
        account = self.item('account')
        self.key(Qt.Key.Key_X)
        self.root.addFirstUser()
        self.assertFalse(self.root.property('canLogin'))
        QTest.qWait(30)
        self.assertEqual(account.property('currentIndex'), 1)
        self.assertEqual(account.property('currentText'), 'Alex')
        self.assertEqual(self.root.property('loginName'), 'fixture')
        self.root.removeFirstUser()
        QTest.qWait(30)
        self.assertEqual(account.property('currentIndex'), 0)
        self.assertEqual(account.property('currentText'), 'Alex')
        self.assertEqual(self.root.property('loginName'), 'fixture')
        self.assertEqual(self.item('password').property('length'), 1)
        self.root.moveFirstUser()
        QTest.qWait(30)
        self.assertEqual(account.property('currentIndex'), 1)
        self.assertEqual(account.property('currentText'), 'Alex')
        self.assertEqual(self.root.property('loginName'), 'fixture')
        self.root.removeSecondUser()
        QTest.qWait(30)
        self.assert_forgotten()
        self.assertTrue(self.root.property('manual'))
        self.assertFalse(self.root.property('canLogin'))
        self.assertEqual(self.focus(), 'username')
        self.key(Qt.Key.Key_Return)
        self.assertEqual(self.item('mockSDDM').property('submissions'), 0)
        self.mouse('userBack')
        self.assertEqual(account.property('currentText'), 'guest')
        self.assertEqual(self.root.property('loginName'), 'guest')
        self.assertEqual(self.focus(), 'submit')

    def test_replacing_account_or_login_policy_requires_a_fresh_selection(self):
        self.load(self.greeter)
        for change in (self.root.renameFirstUser, self.root.changeLoginPolicy):
            self.key(Qt.Key.Key_X)
            change()
            self.key(Qt.Key.Key_Return)
            self.assertEqual(self.item('mockSDDM').property('submissions'), 0)
            self.assert_forgotten()
            self.assertEqual(self.focus(), 'username')
            self.mouse('userBack')
            self.assertEqual(self.root.property('loginName'), 'renamed')
        self.assertFalse(self.root.property('needsPassword'))
        self.assertEqual(self.focus(), 'submit')

    def test_manual_entry_survives_unrelated_user_change(self):
        self.load(self.greeter)
        self.next_option('account')
        self.next_option('account')
        self.key(Qt.Key.Key_T)
        self.key(Qt.Key.Key_Return)
        self.key(Qt.Key.Key_X)
        self.root.addFirstUser()
        QTest.qWait(30)
        self.assertTrue(self.root.property('manual'))
        self.assertEqual(self.root.property('loginName'), 't')
        self.assertEqual(self.focus(), 'password')
        self.key(Qt.Key.Key_Return)
        self.assertEqual(self.item('mockSDDM').property('accountName'), 't')
        self.assertEqual(self.item('mockSDDM').property('inputLength'), 1)

    def test_drag_off_reveal_resumes_typing(self):
        self.load(self.greeter)
        self.key(Qt.Key.Key_X)
        self.mouse('reveal', QTest.mousePress)
        self.assertTrue(self.item('reveal').property('showing'))
        outside = self.item('password').mapToScene(QPointF(100, 26)).toPoint()
        QTest.mouseMove(self.view, outside)
        QTest.mouseRelease(self.view, Qt.MouseButton.LeftButton, pos=outside)
        self.assertFalse(self.item('reveal').property('showing'))
        self.assertEqual(self.focus(), 'password')
        self.key(Qt.Key.Key_A)
        self.key(Qt.Key.Key_Return)
        self.assertEqual(self.item('mockSDDM').property('inputLength'), 2)

    def test_preedit_is_masked_cleared_and_never_submitted(self):
        self.addCleanup(self.app.setLayoutDirection, self.app.layoutDirection())
        self.app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.load(self.greeter, 640, 480)
        password = self.item('password')
        backend = self.item('mockSDDM')
        self.compose('مخفي')
        self.assertTrue(password.property('inputMethodComposing'))
        self.assertEqual(password.opacity(), 0)
        self.assertTrue(self.item('passwordDots').isVisible())
        self.assertEqual(self.item('passwordDots').property('text'), '●')
        self.key(Qt.Key.Key_Return)
        self.assertEqual(backend.property('submissions'), 0)
        self.key(Qt.Key.Key_Escape)
        self.assert_forgotten()
        self.compose('مخفي')
        self.root.removeFirstSession()
        self.assert_forgotten()
        self.compose('مخفي', commit='å')
        self.assertFalse(self.item('submit').isEnabled())
        self.key(Qt.Key.Key_Return)
        self.assertEqual(backend.property('submissions'), 0)
        self.compose(commit='ن')
        self.assertEqual(password.opacity(), 1)
        self.assertEqual(password.property('displayText'), '●●')
        self.key(Qt.Key.Key_Tab)
        self.assertEqual(self.focus(), 'reveal')
        QTest.keyPress(self.view, Qt.Key.Key_Space)
        self.assertEqual(password.property('displayText'), 'åن')
        QTest.keyRelease(self.view, Qt.Key.Key_Space)
        self.assertEqual(self.focus(), 'password')
        self.assertEqual(password.property('displayText'), '●●')
        self.key(Qt.Key.Key_Return)
        self.assertEqual(backend.property('inputLength'), 2)
        self.assert_forgotten()

    def test_keyboard_account_switch_discards_uncommitted_input(self):
        self.load(self.greeter, 800, 480)
        self.compose('未')
        for expected in ('submit', 'username'):
            self.key(Qt.Key.Key_Backtab, Qt.KeyboardModifier.ShiftModifier)
            self.assertEqual(self.focus(), 'account')
            self.key(Qt.Key.Key_Space)
            self.key(Qt.Key.Key_Down)
            self.key(Qt.Key.Key_Return)
            self.assertEqual(self.focus(), expected)
            self.assert_forgotten()
        self.compose('未', commit='a')
        self.assertFalse(self.root.property('canLogin'))
        self.key(Qt.Key.Key_Return)
        self.assertEqual(self.focus(), 'username')
        self.key(Qt.Key.Key_Escape)
        self.assertEqual(self.focus(), 'password')
        self.assertEqual(self.root.property('loginName'), 'fixture')
        self.assertFalse(self.item('username').property('inputMethodComposing'))
        self.assertEqual(self.item('username').property('text'), '')
        self.assertEqual(self.item('mockSDDM').property('submissions'), 0)

    def test_late_failure_restores_form(self):
        self.load(self.greeter)
        backend = self.item('mockSDDM')
        self.key(Qt.Key.Key_A)
        self.key(Qt.Key.Key_Return)
        backend.loginSucceeded.emit()
        self.wait_until(lambda: self.root.property('departure') == 1)
        backend.loginFailed.emit()
        QTest.qWait(40)
        self.assertEqual(self.root.property('departure'), 0)
        self.assertTrue(self.root.property('canLogin'))
        self.assertTrue(self.root.property('errorMessage'))
        self.assertEqual(self.focus(), 'password')
        self.assert_forgotten()

    def test_deactivation_clears_password_and_reveal(self):
        self.load(self.greeter)
        self.key(Qt.Key.Key_A)
        self.mouse('keyboardButton')
        self.assertEqual(self.focus(), 'password')
        self.assertEqual(self.item('password').property('length'), 1)
        self.mouse('reveal', QTest.mousePress)
        self.assertTrue(self.item('reveal').property('showing'))
        # SDDM can keep a greeter visible on each display.
        other = QQuickView()
        try:
            other.show()
            other.requestActivate()
            self.wait_until(lambda: not self.view.isActive())
            self.assertTrue(self.view.isVisible())
            self.assert_forgotten()
            self.view.requestActivate()
            self.wait_until(self.view.isActive)
            self.assertFalse(self.item('reveal').property('showing'))
            self.mouse('reveal', QTest.mouseRelease)
            self.assert_forgotten()
        finally:
            other.close()
            other.deleteLater()

    def test_reveal_cancelled_on_hide(self):
        self.load(self.greeter)
        self.key(Qt.Key.Key_A)
        self.mouse('reveal', QTest.mousePress)
        self.assertEqual(self.item('password').property('displayText'), 'a')
        self.view.hide()
        QTest.qWait(30)
        self.view.show()
        self.view.requestActivate()
        QTest.qWait(30)
        self.mouse('reveal', QTest.mouseRelease)
        self.assert_forgotten()
        self.key(Qt.Key.Key_B)
        self.assertNotEqual(self.item('password').property('displayText'), 'b')
        self.assertEqual(self.item('password').property('length'), 1)

    def test_power_confirmation_and_input_reset(self):
        self.load(self.greeter)
        backend = self.item('mockSDDM')
        self.key(Qt.Key.Key_B)
        self.key(Qt.Key.Key_Backspace)
        self.key(Qt.Key.Key_Escape)
        self.assert_forgotten()
        self.mouse('powerOff')
        self.assertTrue(self.item('power').property('visible'))
        self.key(Qt.Key.Key_Escape)
        self.mouse('restart')
        self.key(Qt.Key.Key_Return)
        self.assertFalse(self.item('power').property('visible'))
        self.assertEqual(backend.property('powerCalls'), 0)
        self.key(Qt.Key.Key_C)
        self.mouse('sleep')
        self.assertEqual(backend.property('powerCalls'), 1)
        self.assert_forgotten()
        self.assertEqual(self.focus(), 'password')
        backend.setProperty('canSuspend', False)
        self.assertFalse(self.item('sleep').isEnabled())

    def test_power_confirmation_stays_centered_and_reachable(self):
        self.load(self.greeter)
        power = self.item('power')
        backend = self.item('mockSDDM')

        def bounds(item):
            return item.mapRectToScene(QRectF(0, 0, item.width(), item.height()))

        def check_dialog():
            self.assertTrue(power.property('visible'))
            screen = bounds(self.root)
            panel = bounds(power.property('background'))
            self.assertTrue(screen.contains(panel), panel)
            self.assertAlmostEqual(panel.center().x(), screen.center().x(), delta=1)
            self.assertAlmostEqual(panel.center().y(), screen.center().y(), delta=1)
            for name in ('cancel', 'confirm'):
                button = self.item(name)
                self.assertTrue(button.isVisible() and button.isEnabled())
                self.assertTrue(panel.contains(bounds(button)))

        for width, height in ((1600, 1000), (1920, 1080), (360, 800)):
            self.view.resize(width, height)
            self.wait_until(lambda: self.root.width() == width and self.root.height() == height)
            self.mouse('powerOff')
            with self.subTest(width=width, height=height):
                check_dialog()
            self.mouse('cancel')
            self.assertFalse(power.property('visible'))
            self.assertEqual(backend.property('powerCalls'), 0)
        # Changing the output with the popup open must update its scaled position.
        self.mouse('restart')
        for screen in self.app.screens():
            with self.subTest(display=screen.name()):
                self.select_display(screen)
                check_dialog()
        self.mouse('confirm')
        self.assertFalse(power.property('visible'))
        self.assertEqual(backend.property('powerCalls'), 1)

    def select_display(self, screen):
        self.view.setScreen(screen)
        self.view.setPosition(screen.geometry().topLeft())
        self.view.resize(screen.size())
        self.root.setProperty('elapsed', 0)
        QTest.qWait(20)
        self.assertEqual(self.view.devicePixelRatio(), screen.devicePixelRatio())

    def splash_frame(self, elapsed):
        self.root.setProperty('elapsed', elapsed)
        QTest.qWait(20)
        frame = self.view.grabWindow()
        self.assertEqual(frame.size(), self.view.size() * self.view.devicePixelRatio())
        return frame

    def sidebar_pixel(self):
        # grabWindow returns physical pixels, while the badge uses logical ones.
        return (QPointF(30, 32.5) * self.view.devicePixelRatio()).toPoint()

    def assert_cleared(self, frame):
        self.assertFalse(frame.isNull())
        alpha = frame.convertToFormat(QImage.Format.Format_Alpha8)
        clear = QImage(alpha.size(), alpha.format())
        clear.fill(0)
        self.assertEqual(alpha, clear, 'Splash still covers part of the desktop')

    def test_flight_geometry(self):
        self.load(self.splash)
        badge = self.item('signatureBadge')
        dial = badge.parentItem()
        self.assertEqual(sorted(s.devicePixelRatio() for s in self.app.screens()), [1, 1.25, 2])
        for screen in self.app.screens():
            with self.subTest(display=screen.name()):
                self.select_display(screen)
                width, height = self.view.width(), self.view.height()
                self.assertGreaterEqual(dial.property('span') * dial.scale(), width - 0.1)
                self.assertEqual(self.view.grabWindow().pixelColor(0, 0).alpha(), 255)
                image = self.splash_frame(1.1)
                mid = badge.mapToScene(QPointF(badge.width()/2, badge.height()/2))
                self.assertTrue(30 < mid.x() < width/2 and 32 < mid.y() < height/2)
                # Keep the stationary badge hidden while the workspace emerges.
                self.assertEqual(image.pixelColor(self.sidebar_pixel()).alpha(), 255)
                self.assertAlmostEqual(image.pixelColor(image.rect().bottomRight()).alpha(), 195, delta=3)
                image = self.splash_frame(1.64)
                landing = badge.mapToScene(QPointF(badge.width()/2, badge.height()/2))
                self.assertAlmostEqual(landing.x(), 30, delta=1)
                self.assertAlmostEqual(landing.y(), 32.5, delta=1)
                self.assertAlmostEqual(badge.width()*dial.scale(), 43)
                self.assertGreater(image.pixelColor(self.sidebar_pixel()).alpha(), 250)
                # At landing the last 5% of the veil is still fading.
                self.assertAlmostEqual(image.pixelColor(image.rect().center()).alpha(), 13, delta=3)
                self.assert_cleared(self.splash_frame(1.82))

    def test_skipped_stages(self):
        self.load(self.splash)
        self.root.setProperty('stage', 1)
        self.assertEqual(self.root.property('elapsed'), 0)
        self.root.setProperty('stage', 4)
        self.root.setProperty('stage', 5)
        self.wait_until(lambda: self.root.property('elapsed') == 1.82)
        self.assert_cleared(self.view.grabWindow())

    def test_reduced_motion(self):
        # An isolated Kirigami singleton simulates disabled animations without
        # relying on the machine's Qt style or editing desktop settings.
        imports = self.splash.parent/'imports'
        kirigami = imports/'org/kde/kirigami'
        kirigami.mkdir(parents=True)
        (kirigami/'qmldir').write_text('module org.kde.kirigami\nsingleton Units 1.0 Units.qml\n')
        (kirigami/'Units.qml').write_text(
            'pragma Singleton\nimport QtQuick\nQtObject { readonly property int longDuration: 1 }\n')
        self.view.engine().addImportPath(str(imports))
        self.load(self.splash)
        self.assertTrue(self.root.property('reduced'))
        badge = self.item('signatureBadge')
        for screen in self.app.screens():
            with self.subTest(display=screen.name()):
                self.select_display(screen)
                start = badge.mapToScene(QPointF())
                image = self.splash_frame(1.4)
                self.assertEqual(badge.mapToScene(QPointF()), start)
                self.assertEqual(badge.parentItem().property('seconds'), 0)
                # Only a uniform backdrop fade at the sidebar, with no landing mask.
                self.assertAlmostEqual(image.pixelColor(0, 0).alpha(), 59, delta=2)
                self.assertEqual(image.pixelColor(self.sidebar_pixel()).alpha(), image.pixelColor(0, 0).alpha())
                self.assert_cleared(self.splash_frame(1.82))


if __name__ == '__main__':
    unittest.main()
