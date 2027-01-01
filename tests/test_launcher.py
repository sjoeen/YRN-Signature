"""Exercise both Apps entry points with a private Gio catalogue and no launches."""
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'desktop'))

with tempfile.TemporaryDirectory() as tmp:
    home = Path(tmp)
    os.environ.update(
        HOME=tmp, XDG_RUNTIME_DIR=tmp, XDG_CURRENT_DESKTOP='KDE',
        XDG_DATA_HOME=str(home / 'user'), XDG_DATA_DIRS=str(home / 'vendor'),
        XDG_CONFIG_HOME=str(home / 'config'), XDG_CACHE_HOME=str(home / 'cache'),
        QT_QPA_PLATFORM='offscreen', DBUS_SESSION_BUS_ADDRESS='unix:path=/nonexistent',
        DBUS_SYSTEM_BUS_ADDRESS='unix:path=/nonexistent')
    os.environ.pop('ION_LIVE', None)
    from ion_native import include_flatpak_apps
    exports = home / '.local/share/flatpak/exports/share'
    include_flatpak_apps(home)
    include_flatpak_apps(home)
    assert os.environ['XDG_DATA_DIRS'].split(os.pathsep) == [str(home / 'vendor'), str(exports)]
    assert not exports.exists()

    from gi.repository import Gio
    from PyQt6.QtCore import QEvent, QPoint, QPointF, QRect, Qt
    from PyQt6.QtGui import QColor, QIcon, QKeySequence, QPainter, QPixmap, QWheelEvent
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QApplication, QAbstractButton, QKeySequenceEdit, QLineEdit, QListWidget, QStyleOptionViewItem
    from common import APPS, Api, STYLE, backend
    from desktop import Desktop

    assert backend.DEV, 'Run with --test'
    app = QApplication(['Launcher test'])
    app.setStyle('Fusion')
    app.setStyleSheet(STYLE)
    icon = home / 'custom.png'
    sample = QPixmap(16, 16)
    sample.fill(QColor('#81c476'))
    assert sample.save(str(icon))

    def entry(uid, name, extra='', origin='user'):
        directory = home / origin / 'applications'
        directory.mkdir(parents=True, exist_ok=True)
        (directory / uid).write_text(
            f'[Desktop Entry]\nType=Application\nName={name}\nExec=/usr/bin/true\n{extra}\n')

    # A per-user override wins by ID. Entries sharing only a label stay distinct.
    entry('one.desktop', 'Superseded', origin='vendor')
    entry('one.desktop', 'Edit & Draw', f'Icon={icon}')
    entry('two.desktop', 'Twin')
    entry('three.desktop', 'Twin', origin='vendor')
    entry('calendar.desktop', 'Calendar')
    entry('hidden.desktop', 'Not in menus', 'NoDisplay=true')
    entry('ion-workspace.desktop', 'Workspace')
    catalog = backend.rpc('installedApps', {})
    assert [(uid, name) for uid, name, _ in catalog] == [
        ('calendar.desktop', 'Calendar'), ('one.desktop', 'Edit & Draw'),
        ('three.desktop', 'Twin'), ('two.desktop', 'Twin')], catalog
    # A change in Gio enumeration order must not change which Twin Enter opens.
    with patch.object(Gio.AppInfo, 'get_all', return_value=Gio.AppInfo.get_all()[::-1]):
        assert backend.rpc('installedApps', {}) == catalog

    pending, actions = [], []

    def rpc(method, data, callback=None):
        if method == 'installedApps':
            pending.append(callback)
        elif method == 'systemAction':
            actions.append(data)

    api = Api(home)
    api.data = dict(board=[], motion=False)
    api.rpc = rpc
    host = Desktop(api)
    host.resize(1150, 740)
    host.show()
    host.activateWindow()
    QTest.qWait(20)

    def open_apps(keyboard=False):
        if keyboard:
            QTest.keyClick(host, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier)
        else:
            button = next(b for b in host.buttons if b.name == 'Apps')
            QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        app.processEvents()
        field = host.panel.findChild(QLineEdit)
        assert field.hasFocus() and len(pending) == 1
        return field, pending.pop()

    def rows(kind):
        result = {}
        for view in host.panel.findChildren(QListWidget):
            if not view.isVisible():
                continue
            for i in range(view.count()):
                item = view.item(i)
                data = item.data(Qt.ItemDataRole.UserRole)
                if not item.isHidden() and data and data[0] == kind:
                    assert data[1] not in result, data
                    result[data[1]] = item
        return result

    def click(item):
        view = item.listWidget()
        view.scrollToItem(item)
        app.processEvents()
        point = view.visualItemRect(item).center()
        assert view.viewport().rect().contains(point) and view.itemAt(point) is item
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=point)
        app.processEvents()

    def control(name):
        return next(b for b in host.panel.findChildren(QAbstractButton)
                    if b.accessibleName() == name and b.isVisible())

    def onscreen(kind):
        return {uid for uid, item in rows(kind).items()
                if item.listWidget().viewport().rect().contains(item.listWidget().visualItemRect(item).center())}

    def wheel(view, delta):
        viewport = view.viewport()
        point = viewport.rect().center()
        event = QWheelEvent(QPointF(point), QPointF(viewport.mapToGlobal(point)), QPoint(), QPoint(0, delta),
                            Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
        QApplication.sendEvent(viewport, event)
        app.processEvents()

    # A short final entry with a 16px icon must not shrink every other item.
    # The last item still affects Qt's uniform sizing when filtered out.
    with patch.dict(api.icons, {next(reversed(APPS)): QIcon(str(icon))}):
        field, ready = open_apps()
    ready([('calendar.desktop', 'Calendar', ''), ('zig.desktop', 'Zig', str(icon))], '')
    for item in (rows('workspace')[next(reversed(APPS))], rows('launch')['zig.desktop']):
        view = item.listWidget()
        option = QStyleOptionViewItem()
        option.decorationSize = view.iconSize()
        view.itemDelegate().initStyleOption(option, view.indexFromItem(item))
        assert option.decorationSize == view.iconSize()
    for query in ('', 'Calendar'):
        field.setText(query)
        app.processEvents()
        for kind, uid in [('workspace', 'Calendar'), ('launch', 'calendar.desktop')]:
            item = rows(kind)[uid]
            view = item.listWidget()
            rect = view.visualItemRect(item)
            metrics = view.fontMetrics()
            assert rect.width() >= metrics.horizontalAdvance(item.text()) + 8, (kind, rect)
            assert rect.height() >= view.iconSize().height() + metrics.height() + 10, (kind, rect)
            if query:
                assert view.viewport().rect().contains(rect)
    QTest.keyClick(field, Qt.Key.Key_Escape)

    # A light system theme can supply dark symbols even without a "-symbolic"
    # suffix. Only their presentation in the installed row should change.
    theme = QIcon.themeName()
    field, ready = open_apps()
    entries = []
    for name, colour in [('symbol', '#232629'), ('blue', '#102045'), ('bright', '#fcfcfc')]:
        path = home / (name + '.png')
        sample.fill(Qt.GlobalColor.transparent)
        with QPainter(sample) as painter:
            painter.fillRect(4, 4, 8, 8, QColor(colour))
        assert sample.save(str(path))
        entries.append((name + '.desktop', name, str(path)))
    ready(entries, '')
    app.processEvents()
    installed = rows('launch')
    assert set(installed) == {entry[0] for entry in entries}
    for uid, item in installed.items():
        view = item.listWidget()
        option = QStyleOptionViewItem()
        option.decorationSize = view.iconSize()
        view.itemDelegate().initStyleOption(option, view.indexFromItem(item))
        original = item.icon().pixmap(16, 16).toImage()
        shown = option.icon.pixmap(16, 16).toImage()
        if uid == 'symbol.desktop':
            assert original.pixelColor(8, 8) == QColor('#232629')
            assert shown.pixelColor(8, 8).lightness() > 200
            assert shown.pixelColor(0, 0).alpha() == 0
        else:
            assert shown == original
    assert QIcon.themeName() == theme
    QTest.keyClick(field, Qt.Key.Key_Escape)

    field, late = open_apps()
    field.setText('Not in menus')
    QTest.keyClick(field, Qt.Key.Key_Return)
    assert host.panel and not actions and not host.board
    QTest.keyClick(field, Qt.Key.Key_Escape)
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert not host.panel

    field, ready = open_apps(keyboard=True)
    field.setText('  EDIt & drAw  ')
    ready(catalog, '')
    late([('stale.desktop', 'Edit & Draw', '')], '')
    app.processEvents()
    assert list(rows('launch')) == ['one.desktop']
    item = rows('launch')['one.desktop']
    assert item.text() == 'Edit & Draw'
    assert item.icon().pixmap(16, 16).toImage().pixelColor(8, 8) == QColor('#81c476')
    QTest.keyClick(field, Qt.Key.Key_Return)
    assert not host.panel and actions == [dict(action='launch', value='one.desktop')]

    host.pair = True
    field, ready = open_apps()
    ready(catalog, '')
    field.setText('Twin')
    assert set(rows('launch')) == {'two.desktop', 'three.desktop'}
    click(rows('launch')['three.desktop'])
    assert not host.panel and not host.pair and not host.board
    assert actions[1:] == [dict(action='launch', value='three.desktop')]

    # A sidebar request sets the initial checkbox. Only a selection commits it.
    tile_next = next(b for b in host.buttons if b.name == 'tile')
    QTest.mouseClick(tile_next, Qt.MouseButton.LeftButton)
    field, ready = open_apps()
    ready(catalog, '')
    mode = control('Tile next app')
    assert mode.isChecked()
    QTest.mouseClick(mode, Qt.MouseButton.LeftButton)
    QTest.keyClick(field, Qt.Key.Key_Escape)
    assert host.pair and not host.panel
    with patch.object(api, 'direct') as direct:
        field, ready = open_apps(keyboard=True)
        ready(catalog, '')
        mode = control('Tile next app')
        assert mode.isChecked()
        QTest.mouseClick(mode, Qt.MouseButton.LeftButton)
        assert not mode.isChecked()
        field.setText('Gmail')
        QTest.keyClick(field, Qt.Key.Key_Return)
        direct.assert_called_once_with('Gmail')
        assert not host.panel and not host.pair and not host.board

        field, ready = open_apps()
        ready(catalog, '')
        mode = control('Tile next app')
        assert not mode.isChecked()
        QTest.mouseClick(mode, Qt.MouseButton.LeftButton)
        click(rows('workspace')['Gmail'])
        assert host.board == ['Gmail'] and not host.panel and not host.pair
        direct.assert_called_once_with('Gmail')
        host.remove('Gmail')

    field, ready = open_apps()
    ready(catalog, '')
    field.setText('Calendar')
    assert 'Calendar' in rows('workspace') and 'calendar.desktop' in rows('launch')
    QTest.keyClick(field, Qt.Key.Key_Down)
    assert rows('launch')['calendar.desktop'].isSelected()
    QTest.keyClick(field, Qt.Key.Key_Up)
    assert rows('workspace')['Calendar'].isSelected()
    field.setText('No such app')
    QTest.keyClick(field, Qt.Key.Key_Return)
    assert host.panel and not host.board and len(actions) == 2
    field.setText('Today')
    click(rows('workspace')['Today'])
    assert host.board == ['Today'] and len(actions) == 2

    field, ready = open_apps()
    ready(None, 'Catalogue unavailable')
    field.setText('Focus')
    assert not rows('launch') and 'Focus' in rows('workspace')
    QTest.keyClick(field, Qt.Key.Key_Return)
    assert not host.panel and 'Focus' in host.board and len(actions) == 2

    field, ready = open_apps(keyboard=True)
    ready(catalog, '')
    zoom = control('Maximize or restore')

    def check_fit():
        app.processEvents()
        assert host.rect().contains(host.panel.geometry())
        more = control('More options')
        assert field.isVisible() and zoom.isVisible() and more.isEnabled()
        # Layouts moves to More on narrow panels. It must remain reachable exactly once.
        commands = host.panel.findChildren(QAbstractButton) + more.menu().actions()
        assert sum(c.isVisible() and c.text() == 'Layouts' for c in commands) == 1
        for button in host.panel.findChildren(QAbstractButton):
            if not button.isVisible():
                continue
            bounds = QRect(button.mapTo(host.panel, QPoint()), button.size())
            assert host.panel.rect().contains(bounds), (button.accessibleName(), bounds)
            if len(button.text()) > 2:
                assert button.width() >= button.minimumSizeHint().width(), (button.text(), bounds)
        assert onscreen('workspace') and onscreen('launch')

    for size in [(275, 348), (320, 488), (352, 488), (500, 520), (1150, 740)]:
        host.resize(*size)
        check_fit()
        before = host.panel.geometry()
        QTest.mouseClick(zoom, Qt.MouseButton.LeftButton)
        check_fit()
        assert host.maxpanel and host.panel.width() >= before.width()
        QTest.mouseClick(zoom, Qt.MouseButton.LeftButton)
        check_fit()
        assert not host.maxpanel and host.panel.geometry() == before

    # Enter must dispatch the highlighted result, even with identical labels.
    field.setFocus()
    field.setText('Twin')
    twins = list(rows('launch').items())
    for key, index in [(Qt.Key.Key_Down, 1), (Qt.Key.Key_Up, 0), (Qt.Key.Key_Down, 1)]:
        QTest.keyClick(field, key)
        app.processEvents()
        assert field.hasFocus() and twins[index][1].isSelected()
    QTest.keyClick(field, Qt.Key.Key_Return)
    assert not host.panel and actions[2:] == [dict(action='launch', value=twins[1][0])]

    # Each row pages independently. Filtering must reveal a hit from the far end.
    field, ready = open_apps()
    QTest.mouseClick(control('Next workspace page'), Qt.MouseButton.LeftButton)
    selected = next(uid for uid, item in rows('workspace').items() if item.isSelected())
    page_before_reply = onscreen('workspace')
    demos = [(f'demo{i}.desktop', f'Demo {i:02}', '') for i in range(63)]
    ready(demos, '')
    app.processEvents()
    assert onscreen('workspace') == page_before_reply and rows('workspace')[selected].isSelected()
    # Vertical arrows change rows without paging either one or losing the column.
    workspace = rows('workspace')[selected].listWidget()
    installed = rows('launch')['demo0.desktop'].listWidget()
    QTest.keyClick(workspace, Qt.Key.Key_Right)
    neighbor = workspace.currentItem()
    QTest.keyClick(workspace, Qt.Key.Key_Down)
    assert installed.hasFocus() and rows('launch')['demo1.desktop'].isSelected()
    QTest.keyClick(installed, Qt.Key.Key_Up)
    assert workspace.hasFocus() and neighbor.isSelected() and onscreen('workspace') == page_before_reply
    QTest.keyClick(workspace, Qt.Key.Key_Up)
    assert field.hasFocus()
    QTest.mouseClick(control('Previous workspace page'), Qt.MouseButton.LeftButton)
    app.processEvents()
    first = {kind: onscreen(kind) for kind in ('workspace', 'launch')}
    for kind, name, other in [('workspace', 'workspace', 'launch'), ('launch', 'installed apps', 'workspace')]:
        QTest.mouseClick(control('Next ' + name + ' page'), Qt.MouseButton.LeftButton)
        app.processEvents()
        assert onscreen(kind) - first[kind] and onscreen(other) == first[other]
        QTest.mouseClick(control('Previous ' + name + ' page'), Qt.MouseButton.LeftButton)
        app.processEvents()
        assert onscreen(kind) == first[kind]
    # Returning from a partial last page should retrace each previous page.
    pages=[]
    forward=control('Next installed apps page')
    while forward.isEnabled():
        pages.append(onscreen('launch'))
        QTest.mouseClick(forward, Qt.MouseButton.LeftButton)
        app.processEvents()
        assert pages[-1] != onscreen('launch') and len(pages) < len(demos)
    assert demos[-1][0] in onscreen('launch')
    for previous in reversed(pages):
        QTest.mouseClick(control('Previous installed apps page'), Qt.MouseButton.LeftButton)
        app.processEvents()
        assert onscreen('launch') == previous
    field.setFocus()
    field.setText('Demo')
    for _ in range(17):
        QTest.keyClick(field, Qt.Key.Key_Down)
    host.resize(352, 488)
    QTest.qWait(10)
    assert 'demo17.desktop' in onscreen('launch') and rows('launch')['demo17.desktop'].isSelected()
    field.setText('Demo 49')
    app.processEvents()
    assert onscreen('launch') == {'demo49.desktop'}
    click(rows('launch')['demo49.desktop'])
    assert actions[3:] == [dict(action='launch', value='demo49.desktop')]

    # Install the first per-user Flatpak while the workspace is running.
    entry('late.desktop', 'Late Export', origin=exports)
    for _ in range(100):
        QTest.qWait(10)
        refreshed = backend.rpc('installedApps', {})
        if any(uid == 'late.desktop' for uid, _, _ in refreshed):
            break
    field, ready = open_apps()
    ready(refreshed, '')
    field.setText('Late Export')
    assert list(rows('launch')) == ['late.desktop'], refreshed
    QTest.keyClick(field, Qt.Key.Key_Return)
    assert actions[4:] == [dict(action='launch', value='late.desktop')]

    # Home and End in Qt's icon view can select hidden entries at either end.
    host.resize(1150, 740)
    for key, expected in [(Qt.Key.Key_Home, 10), (Qt.Key.Key_End, 19)]:
        field, ready = open_apps()
        ready(demos, '')
        field.setText('Demo 1')
        app.processEvents()
        QTest.mouseClick(control('Next installed apps page'), Qt.MouseButton.LeftButton)
        uid = f'demo{expected}.desktop'
        view = rows('launch')[uid].listWidget()
        assert view.hasFocus()
        QTest.keyClick(view, key)
        app.processEvents()
        assert uid in onscreen('launch') and view.currentItem() is rows('launch')[uid]
        assert view.currentItem().isSelected()
        before = len(actions)
        QTest.keyClick(view, Qt.Key.Key_Return)
        assert not host.panel and actions[before:] == [dict(action='launch', value=uid)]

    field, ready = open_apps()
    ready(demos, '')
    workspace = next(iter(rows('workspace').values())).listWidget()
    view = rows('launch')['demo0.desktop'].listWidget()
    field.setText('Demo 04')
    app.processEvents()
    # A wheel notch on an empty or single-page row must leave search active.
    for listing in (workspace, view):
        for delta in (-120, 120):
            wheel(listing, delta)
            assert field.hasFocus() and rows('launch')['demo4.desktop'].isSelected()
    QTest.keyClick(field, Qt.Key.Key_Tab)
    assert view.hasFocus()  # Skip the empty workspace row.
    QTest.keyClick(view, Qt.Key.Key_Return)
    assert not host.panel and actions[-1] == dict(action='launch', value='demo4.desktop')

    field, ready = open_apps()
    ready(demos, '')
    field.setText('Demo')
    app.processEvents()
    view = rows('launch')['demo0.desktop'].listWidget()
    view.setFocus()
    first = onscreen('launch')
    QTest.keyClick(view, Qt.Key.Key_PageDown)
    app.processEvents()
    second = onscreen('launch')
    assert first.isdisjoint(second) and view.currentItem().isSelected()
    QTest.keyClick(view, Qt.Key.Key_PageUp)
    app.processEvents()
    assert onscreen('launch') == first
    wheel(view, -120)
    assert onscreen('launch') == second
    for _ in range(len(first)):
        QTest.keyClick(view, Qt.Key.Key_Left)
    app.processEvents()
    assert view.currentRow() == 0 and not control('Previous installed apps page').isEnabled()
    for _ in range(len(demos) - 1):
        QTest.keyClick(view, Qt.Key.Key_Right)
    app.processEvents()
    assert view.currentRow() == len(demos) - 1 and not control('Next installed apps page').isEnabled()
    # Scrolling beyond the last page cannot reset Enter to the first visible app.
    wheel(view, -120)
    for width in (320, 370, 1150):
        host.resize(width, 488)
        app.processEvents()
        assert demos[-1][0] in onscreen('launch') and rows('launch')[demos[-1][0]].isSelected()
        assert not control('Next installed apps page').isEnabled()
    QTest.keyClick(view, Qt.Key.Key_Return)
    assert not host.panel and actions[-1] == dict(action='launch', value=demos[-1][0])

    # A sparse filter used to let Qt type-ahead highlight a non-matching app.
    field, ready = open_apps()
    ready(demos, '')
    field.setText('5')
    app.processEvents()
    view = rows('launch')['demo5.desktop'].listWidget()
    view.setFocus()
    QTest.keyClick(view, Qt.Key.Key_Right)
    assert rows('launch')['demo15.desktop'].isSelected()
    QTest.keyClick(view, Qt.Key.Key_Space, Qt.KeyboardModifier.ControlModifier)
    assert rows('launch')['demo15.desktop'].isSelected()
    QTest.keyClick(view, Qt.Key.Key_2)
    assert field.hasFocus() and field.text() == '52' and rows('launch')['demo52.desktop'].isSelected()
    QTest.keyClick(field, Qt.Key.Key_Return)
    assert not host.panel and actions[-1] == dict(action='launch', value='demo52.desktop')

    # Changing columns must keep the unselected row aligned on the same app.
    host.resize(1150, 740)
    field, ready = open_apps()
    ready(demos, '')
    app.processEvents()
    view = rows('launch')['demo0.desktop'].listWidget()
    workspace = next(iter(rows('workspace').values())).listWidget()
    QTest.mouseClick(control('Next installed apps page'), Qt.MouseButton.LeftButton)
    first = view.currentRow()
    QTest.keyClick(view, Qt.Key.Key_Right)
    QTest.keyClick(view, Qt.Key.Key_Up)
    assert first > 0 and workspace.hasFocus() and view.currentItem() is None
    for width in (352, 1150):
        host.resize(width, 488)
        app.processEvents()
        for index in (first, first + 1):
            assert view.viewport().rect().contains(view.visualItemRect(view.item(index)))
        assert not view.viewport().rect().intersects(view.visualItemRect(view.item(first - 1)))
    QTest.keyClick(workspace, Qt.Key.Key_Down)
    assert view.hasFocus() and view.currentRow() == first + 1

    # Dragging off an icon cancels the click without hiding Enter's target.
    item = view.item(first + 2)
    point = view.visualItemRect(item).center()
    empty = QPoint(point.x(), view.viewport().height() - 2)
    assert view.itemAt(point) is item and view.itemAt(empty) is None
    before = len(actions)
    QTest.mousePress(view.viewport(), Qt.MouseButton.LeftButton, pos=point)
    QTest.mouseMove(view.viewport(), empty)
    QTest.mouseRelease(view.viewport(), Qt.MouseButton.LeftButton, pos=empty)
    app.processEvents()
    assert host.panel and len(actions) == before
    assert view.currentItem() is item and view.selectedItems() == [item]
    QTest.keyClick(view, Qt.Key.Key_Return)
    assert not host.panel and actions[before:] == [dict(action='launch', value=demos[first + 2][0])]

    # A six-widget layout can already have a Today while another Today draft
    # is parked. Apps must still be able to uncover the copy on this board.
    host.resize(1150, 740)
    host.dismiss_all()
    host.open('Today', True)
    host.duplicate('Today')
    draft = host.tiles['Today#2'].body.input
    draft.setText('Parked task')
    full = ['Today', 'Focus'] + [f'Focus#{i}' for i in range(2, 6)]
    api.set('layouts', [dict(name='Full', board=full)])
    host.layouts()
    host.panel.cards[0].click()
    host.expand('Focus')
    field, ready = open_apps(keyboard=True)
    ready(catalog, '')
    field.setText('Today')
    QTest.keyClick(field, Qt.Key.Key_Return)
    assert not host.panel and host.board == full and host.tiles['Today'].isVisible()
    assert 'Today#2' in host.parked and not draft.isVisible()

    # With only a parked copy left there really must be a free slot.
    host.remove('Today')
    host.duplicate('Focus')
    field, ready = open_apps()
    ready(catalog, '')
    field.setText('Today')
    QTest.keyClick(field, Qt.Key.Key_Return)
    assert host.panel and 'Six widgets' in host.status.text() and not draft.isVisible()
    host.close_panel()
    host.remove('Focus#6')
    field, ready = open_apps()
    ready(catalog, '')
    field.setText('Today')
    QTest.keyClick(field, Qt.Key.Key_Return)
    assert not host.panel and draft.isVisible() and draft.text() == 'Parked task'
    assert not host.parked and len(host.board) == 6

    # A real Shift+Tab delivers Shift before Tab. Moving backwards must
    # preserve both the original shortcut and a replacement just recorded.
    def open_shortcuts():
        _, ready = open_apps()
        ready(catalog, '')
        menu = control('More options').menu()
        next(action for action in menu.actions() if action.text() == 'Shortcuts').trigger()
        app.processEvents()
        return {w.accessibleName(): w for w in host.panel.findChildren(QKeySequenceEdit)}

    def press(sequence):
        QTest.keySequence(host.windowHandle(), QKeySequence(sequence))
        app.processEvents()

    def reverse_to(target):
        for _ in range(24):
            if target.hasFocus():
                return
            press('Shift+Tab')
        raise AssertionError(('Unreachable by Shift+Tab', target.accessibleName()))

    original = host.shortcuts.copy()
    fields = open_shortcuts()
    reverse_to(fields['Hide widgets'])
    press('Shift+Tab')
    assert fields['Apps'].hasFocus()
    assert fields['Hide widgets'].keySequence() == QKeySequence(original['Hide widgets'])
    QTest.keyClick(host.windowHandle(), Qt.Key.Key_Super_L, Qt.KeyboardModifier.MetaModifier)
    assert fields['Apps'].keySequence() == QKeySequence(original['Apps'])
    press('Tab')
    press('Ctrl+Shift+U')
    press('Shift+Tab')
    assert fields['Apps'].hasFocus()
    assert fields['Hide widgets'].keySequence() == QKeySequence('Ctrl+Shift+U')
    reverse_to(next(b for b in host.panel.findChildren(QAbstractButton) if b.text() == 'Save'))
    press('Space')
    expected = {**original, 'Hide widgets': 'Ctrl+Shift+U'}
    assert host.panel is None and host.shortcuts == expected and api.get('ionKeys') == expected
    fields = open_shortcuts()
    reverse_to(fields['Hide widgets'])
    press('Ctrl+Alt+Y')
    press('Shift+Tab')
    press('Esc')
    assert host.panel is None and host.shortcuts == expected and api.get('ionKeys') == expected
    host.close()
    print('PASS sidebar and Ctrl+K, Gio overrides, labels, icons, stale replies, errors, resize, keyboard launch and shortcuts')
