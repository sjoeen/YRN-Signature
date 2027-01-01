"""Widget lifecycle, layout and launcher regression tests with no live services."""
import sys
import tempfile
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'desktop'))
from common import Api, STYLE, backend
from desktop import Desktop
from PyQt6 import sip
from PyQt6.QtCore import QEvent, QPoint, Qt
from PyQt6.QtGui import QKeySequence
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QDialog, QLineEdit, QPushButton, QToolButton

app = QApplication(['Workspace'])
assert backend.DEV and app.platformName() == 'offscreen'
app.setStyle('Fusion')
app.setStyleSheet(STYLE)


def flush():
    app.processEvents()
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()


def click(button):
    assert button.isVisible() and button.isEnabled(), button.accessibleName()
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    flush()


def action(name, label):
    header = desk.tiles[name].head
    button, = [b for b in header.findChildren(QToolButton) if b.accessibleName() == label]
    assert not button.icon().isNull() and button.toolTip()
    assert header.childAt(button.mapTo(header, button.rect().center())) is button
    return button


def sidebar(name):
    click(next(b for b in desk.buttons if b.name == name and b.isVisible()))


def tab_cycle(key):
    start = app.focusWidget()
    seen = [start]
    for _ in range(100):
        QTest.keyClick(desk.windowHandle(), key)
        current = app.focusWidget()
        if current is start:
            return seen
        assert current is not None and current not in seen
        seen.append(current)
    raise AssertionError('Tab did not return to the starting control')


with tempfile.TemporaryDirectory() as home:
    api = Api(Path(home))
    api.data.update(board=['Today', 'Focus'], pins=['Today', 'Gmail'], motion=False, free=True)
    api.rpc = Mock()
    api.direct = Mock()
    desk = Desktop(api)
    desk.resize(1280, 800)
    desk.show()
    desk.activateWindow()
    flush()

    today = desk.tiles['Today']
    draft = today.body.input
    draft.setText('Unsubmitted task')
    before = today.geometry()
    focus = desk.tiles['Focus'].body
    click(focus.action)
    deadline = focus.deadline
    click(action('Focus', 'Minimize'))
    assert focus.timer.isActive() and focus.state == 'Focus'
    assert desk.minimized == {'Focus'} and not focus.isVisible()
    assert today.geometry() == before and desk.current == 'Today'
    assert 'Focus' in desk.board and 'Focus' in api.get('board')
    desk.hide_tiles()
    desk.hide_tiles()
    assert today.isVisible() and not focus.isVisible()
    sidebar('Focus')  # Unpinned widgets also have a sidebar entry.
    assert desk.tiles['Focus'].body is focus and focus.isVisible() and focus.deadline == deadline
    assert not desk.full and not desk.minimized

    click(action('Today', 'Maximize or restore'))
    assert desk.full == 'Today'
    minimize = action('Today', 'Minimize')
    minimize.setFocus()
    QTest.keyClick(minimize, Qt.Key.Key_Space)
    flush()
    assert not desk.full and not today.isVisible() and focus.isVisible()
    QTest.keySequence(focus, QKeySequence('Ctrl+Alt+Left'))
    flush()
    assert desk.current == 'Today' and today.geometry() == before
    assert today.isVisible() and draft.text() == 'Unsubmitted task'
    click(action('Today', 'Minimize'))
    sidebar('Apps')
    query = desk.panel.findChild(QLineEdit)
    query.setText('Today')
    QTest.keyClick(query, Qt.Key.Key_Return)
    flush()
    assert not desk.panel and desk.tiles['Today'] is today and today.isVisible()
    assert not desk.full and draft.text() == 'Unsubmitted task'
    print('PASS minimize preserves timer, input and bounds across keyboard, sidebar and launcher restores')

    desk.duplicate('Today')
    flush()
    copy = desk.tiles['Today#2']
    copy.body.input.setText('Second draft')
    click(action('Today#2', 'Minimize'))
    assert today.isVisible() and not copy.isVisible() and desk.minimized == {'Today#2'}
    sidebar('Today')
    assert desk.shelf.isVisible()
    click(next(c for c in desk.shelf.cards if c.item.key == 'Today#2'))
    assert desk.current == 'Today#2' and copy.isVisible()
    assert copy.body.input.text() == 'Second draft' and draft.text() == 'Unsubmitted task'
    click(action('Today#2', 'Close'))
    assert sip.isdeleted(copy) and 'Today#2' not in desk.board and 'Today#2' not in api.get('board')
    assert not sip.isdeleted(today) and draft.text() == 'Unsubmitted task'
    desk.open('Gmail', True)
    flush()
    gmail = desk.tiles['Gmail']
    click(action('Gmail', 'Minimize'))
    sidebar('Gmail')
    assert gmail.isVisible()
    api.direct.assert_not_called()
    desk.dismiss_all()
    flush()
    assert not desk.minimized and sip.isdeleted(focus) and sip.isdeleted(today)
    print('PASS separate copies, specific preview target, real close and direct-app widget restore')

    # A full-size floating copy completely covers the original. Neither its editor
    # nor its Close button should receive the next keystroke through the new tile.
    desk.open('Today', True)
    desk.set_free(False)
    desk.set_free(True)
    flush()
    original = desk.tiles['Today']
    original.body.input.setText('Keep this draft')
    for source in (original.body.input, action('Today', 'Close')):
        source.setFocus()
        QTest.keySequence(desk.windowHandle(), QKeySequence('Ctrl+Alt+D'))
        flush()
        copy = desk.tiles['Today#2']
        assert copy.geometry() == original.geometry()
        assert desk.current == copy.name and app.focusWidget() is copy.body.input
        QTest.keyClick(desk.windowHandle(), Qt.Key.Key_Space)
        assert copy.body.input.text() == ' ' and original.body.input.text() == 'Keep this draft'
        click(action(copy.name, 'Close'))
    desk.dismiss_all()
    flush()
    print('PASS duplicating a widget transfers typing focus away from the covered editor and Close button')

    # Alt+1 can open a new widget or restore a minimized one through Tile next app.
    # Typing after either action must never operate a covered widget.
    desk.open('Focus')
    for key in ('Today', 'Focus'):
        desk.bounds[key] = [.1, .1, .6, .6]
    desk.arrange()
    flush()
    original = desk.tiles['Focus']
    click(original.body.action)
    for restore in (False, True):
        if restore:
            click(action('Today', 'Minimize'))
            sidebar('tile')
        action('Focus', 'Close').setFocus()
        QTest.keySequence(desk.windowHandle(), QKeySequence('Alt+1'))
        flush()
        today = desk.tiles['Today']
        assert today.geometry() == original.geometry()
        assert today.isAncestorOf(desk.area.childAt(today.geometry().center()))
        assert app.focusWidget() is today.body.input
        QTest.keyClick(desk.windowHandle(), Qt.Key.Key_Space)
        flush()
        assert today.body.input.text() == ('  ' if restore else ' ')
        assert desk.tiles['Focus'] is original and original.body.timer.isActive()

    # Reopening the front widget keeps its own focused control, including
    # when zooming back over a tile that was previously on top.
    desk.switch_to('Focus')
    QTest.keySequence(desk.windowHandle(), QKeySequence('Alt+1'))
    flush()
    assert desk.full == 'Today'
    control = action('Today', 'Minimize')
    control.setFocus()
    QTest.keySequence(desk.windowHandle(), QKeySequence('Alt+1'))
    flush()
    assert not desk.full and control.hasFocus()
    assert desk.childAt(control.mapTo(desk, control.rect().center())) is control

    # Blank areas also raise floating widgets without Qt moving focus for us.
    desk.bounds['Focus'] = [.2, .05, .6, .7]
    desk.arrange()
    flush()
    close = action('Today', 'Close')
    close.setFocus()
    point = original.body.mapTo(desk, original.body.rect().topRight()) + QPoint(-12, 12)
    assert desk.childAt(point) is original.body
    QTest.mouseClick(desk.windowHandle(), Qt.MouseButton.LeftButton, pos=point)
    flush()
    assert original.isAncestorOf(desk.childAt(close.mapTo(desk, close.rect().center())))
    assert original.isAncestorOf(app.focusWidget())
    QTest.keyClick(desk.windowHandle(), Qt.Key.Key_Space)
    flush()
    assert desk.tiles['Today'] is today and today.body.input.text() == '  '
    desk.dismiss_all()
    flush()
    print('PASS pinned opens and restores keep keyboard focus on the front widget')

    # Middle-clicking a label must not cover a focused action on a different tile.
    desk.open('Today')
    desk.open('Focus')
    desk.bounds.update(Today=[.1, .1, .7, .8], Focus=[.34, .2, .4, .55])
    desk.arrange()
    flush()
    today, timer = desk.tiles['Today'], desk.tiles['Focus']
    click(timer.body.action)
    QTest.keySequence(desk.windowHandle(), QKeySequence('Shift+Tab'))
    close = action('Focus', 'Close')
    assert close.hasFocus()
    date = today.body.date
    point = date.mapTo(desk, QPoint(10, date.height() // 2))
    assert desk.childAt(point) is date
    QTest.mouseClick(desk.windowHandle(), Qt.MouseButton.MiddleButton, pos=point)
    flush()
    assert desk.current == 'Focus' and close.hasFocus()
    assert desk.childAt(close.mapTo(desk, close.rect().center())) is close

    # Tab should skip a covered tile in both directions without raising it.
    click(today.body.input)
    for key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
        assert not any(timer.isAncestorOf(w) for w in tab_cycle(key))
    assert today.isAncestorOf(desk.area.childAt(timer.geometry().center()))
    # An exposed button on a partially covered tile is still a valid tab stop.
    desk.bounds.update(Today=[.68, .05, .25, .9], Focus=[.02, .28, .68, .5])
    desk.arrange()
    flush()
    for _ in range(100):
        if close.hasFocus():
            break
        QTest.keyClick(desk.windowHandle(), Qt.Key.Key_Tab)
    assert close.hasFocus() and desk.childAt(close.mapTo(desk, close.rect().center())) is close
    # Fractional bounds scale with the desktop while the header controls
    # stay the same size. This puts the focused button underneath Today.
    desk.resize(2560, 1440)
    flush()
    assert today.isAncestorOf(desk.childAt(close.mapTo(desk, close.rect().center())))
    assert not close.hasFocus()
    QTest.keyClick(desk.windowHandle(), Qt.Key.Key_Space)
    flush()
    assert desk.tiles['Focus'] is timer and timer.body.timer.isActive()
    desk.resize(1280, 800)

    # Controls dismissal asks Qt for a fallback even without a Tab key.
    desk.bounds['Focus'] = desk.bounds['Today'].copy()
    desk.switch_to('Focus')
    flush()
    previous = app.focusWidget()
    QTest.keySequence(desk.windowHandle(), QKeySequence('Ctrl+Alt+C'))
    assert desk.center.isVisible()
    QTest.keyClick(desk.windowHandle(), Qt.Key.Key_Escape)
    flush()
    assert app.focusWidget() is previous and timer.isAncestorOf(previous)
    QTest.keyClick(desk.windowHandle(), Qt.Key.Key_Space)
    flush()
    assert desk.board == ['Today', 'Focus'] and timer.body.timer.isActive()
    desk.dismiss_all()
    flush()
    print('PASS middle-click, Tab traversal and Controls dismissal respect floating widget coverage')

    # An empty command list remains a Tab stop even though bool(rows) is False.
    desk.open('Terminal')
    desk.open('Focus')
    desk.bounds.update(Terminal=[.12, .13, .6, .63], Focus=[.12, .13, .6, .63])
    desk.toggle_rail()
    flush()
    terminal, timer = desk.tiles['Terminal'], desk.tiles['Focus']
    click(timer.body.action)
    desk.switch_to('Terminal')
    terminal.body.show_commands()
    terminal.body.search.setText('zzz_no_matches')
    flush()
    rows = terminal.body.rows
    assert rows.count() == 0 and rows.isVisible() and terminal.body.search.hasFocus()
    for key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
        assert rows in tab_cycle(key)
    rows.setFocus()
    QTest.keySequence(desk.windowHandle(), QKeySequence('Ctrl+Alt+C'))
    assert desk.center.isVisible()
    QTest.keyClick(desk.windowHandle(), Qt.Key.Key_Escape)
    flush()
    assert rows.hasFocus()
    desk.switch_to('Focus')
    timer.body.action.setFocus()
    flush()
    for key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
        assert not any(terminal.isAncestorOf(w) for w in tab_cycle(key))
    desk.toggle_rail()
    print('PASS empty command lists support Tab and Controls focus restoration only when exposed')

    # The lower Close button starts just beyond the upper tile's right edge.
    # Shrink the screen while both sessions are parked, then restore them.
    desk.switch_to('Terminal')
    flush()
    close = action('Focus', 'Close')
    center = close.mapTo(desk.area, close.rect().center()).x()
    desk.bounds['Focus'][0] += (terminal.geometry().right() - center + 3) / desk.area.width()
    desk.arrange()
    flush()
    for _ in range(100):
        if close.hasFocus():
            break
        QTest.keyClick(desk.windowHandle(), Qt.Key.Key_Tab)
    assert close.hasFocus() and desk.childAt(close.mapTo(desk, close.rect().center())) is close
    api.set('layouts', [dict(name='Solo', board=['Today'], free=True)])
    QTest.keySequence(desk.windowHandle(), QKeySequence('Ctrl+Alt+L'))
    flush()
    click(desk.panel.cards[0])
    assert {'Terminal', 'Focus'} <= desk.parked.keys()
    desk.resize(850, 660)
    flush()
    click(desk.layoutFeedback.undo)
    assert terminal.isAncestorOf(desk.childAt(close.mapTo(desk, close.rect().center())))
    assert not close.hasFocus()
    QTest.keyClick(desk.windowHandle(), Qt.Key.Key_Space)
    flush()
    assert desk.tiles['Focus'] is timer and timer.body.timer.isActive()
    desk.resize(1280, 800)
    flush()
    print('PASS Undo after resize skips a newly covered Close button on a running timer')

    # A middle click can focus an exposed Close while the front tile is
    # sliding over it. Advance the animation directly to avoid timing races.
    right = [.45, .1, .54, .65]
    desk.bounds.update(Terminal=[.1, .1, .54, .65], Focus=right.copy())
    desk.switch_to('Terminal')
    flush()
    api.set('motion', True)
    api.set('layouts', [dict(name='Pair', board=desk.board.copy(), free=True,
                             bounds={key: right.copy() for key in desk.board})])
    QTest.keySequence(desk.windowHandle(), QKeySequence('Ctrl+Alt+L'))
    QTest.keyClick(desk.windowHandle(), Qt.Key.Key_Return)
    slide = terminal._fadeAnim
    slide.pause()
    slide.setCurrentTime(100)
    point = close.mapTo(desk, close.rect().center())
    assert desk.childAt(point) is close
    QTest.mouseClick(desk.windowHandle(), Qt.MouseButton.MiddleButton, pos=point)
    assert close.hasFocus()
    slide.setCurrentTime(slide.duration())
    assert terminal.isAncestorOf(desk.childAt(point)) and not close.hasFocus()
    QTest.keyClick(desk.windowHandle(), Qt.Key.Key_Space)
    flush()
    assert desk.tiles['Focus'] is timer and timer.body.timer.isActive()
    api.set('motion', False)
    print('PASS a sliding widget cannot leave a covered Close button armed')

    # A native activation can raise a tile without asking Qt to take focus.
    desk.switch_to('Focus')
    close.setFocus()
    assert desk.childAt(point) is close
    desk.switch_to('Terminal', focus=False)
    assert terminal.isAncestorOf(desk.childAt(point))
    QTest.keyClick(desk.windowHandle(), Qt.Key.Key_Space)
    flush()
    assert desk.tiles['Focus'] is timer and timer.body.timer.isActive() and desk.area.hasFocus()
    QTest.keyClick(desk.windowHandle(), Qt.Key.Key_Tab)
    assert app.focusWidget() is not None and not desk.area.hasFocus()
    assert not timer.isAncestorOf(app.focusWidget())
    # Changing the stacking order while Apps is open can cover its origin.
    desk.switch_to('Focus')
    close.setFocus()
    QTest.keySequence(desk.windowHandle(), QKeySequence('Ctrl+K'))
    desk.switch_to('Terminal', focus=False)
    assert desk.panel and terminal.isAncestorOf(desk.area.childAt(close.mapTo(desk.area, close.rect().center())))
    QTest.keyClick(desk.windowHandle(), Qt.Key.Key_Escape)
    assert desk.area.hasFocus()
    QTest.keyClick(desk.windowHandle(), Qt.Key.Key_Space)
    assert desk.tiles['Focus'] is timer and timer.body.timer.isActive()
    desk.dismiss_all()
    flush()
    print('PASS external activation cannot send Space through to an obscured timer')

    # Hover previews don't normally take keyboard focus. Put a timer's Close
    # under the second card, with a separate editor still exposed on the right.
    desk.open('Today', True)
    desk.duplicate('Today')
    desk.open('Focus', True)
    anchor = next(b for b in desk.buttons if b.name == 'Today')
    hover = anchor.mapTo(desk, anchor.rect().center())
    desk.bounds.update(Today=[.52, .1, .42, .5],
                       Focus=[.015, (hover.y() - 30) / desk.area.height(), .23, .56])
    desk.bounds['Today#2'] = [.52, .62, .42, .34]
    desk.arrange()
    flush()
    timer = desk.tiles['Focus'].body
    click(timer.action)
    close = action('Focus', 'Close')
    QTest.keyClick(desk.windowHandle(), Qt.Key.Key_Backtab)
    assert close.hasFocus()
    QTest.keyPress(desk.windowHandle(), Qt.Key.Key_Space)
    assert close.isDown()

    def hover_today():
        QTest.mouseMove(desk.windowHandle(), QPoint(1100, 700))
        QTest.mouseMove(desk.windowHandle(), hover)
        assert desk.shelf.delay.isActive()
        desk.shelf.delay.stop()
        desk.shelf.delay.timeout.emit()
        flush()
        assert desk.childAt(close.mapTo(desk, close.rect().center())) is desk.shelf.cards[1]

    hover_today()
    assert not close.hasFocus() and not close.isDown()
    QTest.keyRelease(desk.windowHandle(), Qt.Key.Key_Space)
    QTest.keyClick(desk.windowHandle(), Qt.Key.Key_Space)
    flush()
    assert desk.tiles['Focus'].body is timer and timer.timer.isActive()
    timer.action.setFocus()
    for key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
        assert close not in tab_cycle(key)
    QTest.keyClick(desk.windowHandle(), Qt.Key.Key_Escape)
    draft = desk.tiles['Today'].body.input
    draft.setFocus()
    hover_today()
    assert draft.hasFocus()
    QTest.keyClick(desk.windowHandle(), Qt.Key.Key_X)
    assert draft.text() == 'x' and desk.shelf.isVisible()
    QTest.keySequence(desk.windowHandle(), QKeySequence('Ctrl+K'))
    assert desk.panel and not desk.shelf.isVisible()
    QTest.keyClick(desk.windowHandle(), Qt.Key.Key_Escape)
    assert not desk.panel and draft.hasFocus()

    def reopen_previews():
        anchor.setFocus()
        QTest.keyClick(desk.windowHandle(), Qt.Key.Key_Space)
        assert desk.shelf.cards[0].hasFocus()
        QTest.keySequence(desk.windowHandle(), QKeySequence('Ctrl+Alt+C'))
        assert desk.center.isVisible() and not desk.shelf.isVisible()
        QTest.keyClick(desk.windowHandle(), Qt.Key.Key_Escape)
        assert not desk.center.isVisible() and anchor.hasFocus()
        QTest.keyClick(desk.windowHandle(), Qt.Key.Key_Space)
        assert desk.shelf.cards[0].hasFocus() and len(desk.board) == 3

    reopen_previews()
    QTest.keyClick(desk.windowHandle(), Qt.Key.Key_Right)
    assert desk.shelf.cards[1].hasFocus()
    QTest.keyClick(desk.windowHandle(), Qt.Key.Key_Return)
    assert desk.current == 'Today#2' and not desk.shelf.isVisible()
    desk.set_free(False)
    reopen_previews()
    QTest.keyClick(desk.windowHandle(), Qt.Key.Key_Escape)
    # One Escape closes only the topmost target, including native key delivery.
    desk.expand('Focus')
    reopen_previews()
    dialog = QDialog(timer)
    dialog.show()
    dialog.activateWindow()
    flush()
    QTest.keyClick(dialog.windowHandle(), Qt.Key.Key_Escape)
    assert not dialog.isVisible() and desk.shelf.isVisible() and desk.full == 'Focus'
    dialog.deleteLater()
    desk.activateWindow()
    flush()
    QTest.keyClick(desk.windowHandle(), Qt.Key.Key_Escape)
    assert not desk.shelf.isVisible() and desk.full == 'Focus'
    desk.dismiss_all()
    desk.set_free(True)
    flush()
    print('PASS hover previews disarm hidden buttons and preserve editor and preview navigation')

    # Qt's next tab stop may be a button on a completely covered floating tile.
    for _ in range(4):
        desk.duplicate('Today')
    for key in desk.board:
        desk.bounds[key] = [.1, .1, .6, .6]
    desk.arrange()
    flush()
    draft = desk.tiles['Today'].body.input
    draft.clear()
    for label, expected in (('Minimize', ' '), ('Close', '  ')):
        desk.switch_to('Today')
        desk.switch_to('Today#2')
        flush()
        click(action('Today#2', label))
        assert desk.current == 'Today' and app.focusWidget() is draft
        QTest.keyClick(app.focusWidget(), Qt.Key.Key_Space)
        assert draft.text() == expected
    assert desk.board == ['Today', 'Today#3', 'Today#4']
    # Middle-clicking another title bar should leave the selected editor alone.
    desk.bounds['Today#3'] = [.7, .1, .3, .6]
    desk.arrange()
    click(draft)
    draft.selectAll()
    QTest.mouseClick(desk.tiles['Today#3'].head, Qt.MouseButton.MiddleButton)
    flush()
    assert 'Today#3' not in desk.tiles and app.focusWidget() is draft and draft.hasSelectedText()
    desk.expand('Today')
    desk.remove('Today#4')
    flush()
    assert desk.full == 'Today' and app.focusWidget() is draft
    desk.dismiss_all()
    flush()
    print('PASS minimize and close restore keyboard focus in the exposed floating widget')

    # Middle presses ignored by a button must not reach the title bar's close gesture.
    desk.open('Terminal')
    desk.open('Today', True)
    desk.set_free(False)
    flush()
    terminal = desk.tiles['Terminal']
    duplicate = action('Terminal', 'New Terminal widget')
    for button in (duplicate, terminal.body.actions, action('Terminal', 'Minimize')):
        point = button.mapTo(desk, button.rect().center())
        assert desk.childAt(point) is button
        QTest.mouseClick(desk.windowHandle(), Qt.MouseButton.MiddleButton, pos=point)
        flush()
        assert desk.board == ['Terminal', 'Today'] and not desk.minimized

    # Tab changes keyboard focus without selecting the tile with the pointer.
    # The empty command list still owns focus despite having no results.
    terminal.body.show_commands()
    terminal.body.search.setText('zzz_no_matches')
    rows = terminal.body.rows
    flush()
    assert rows.isVisible() and rows.count() == 0
    for target in (duplicate, rows):
        desk.switch_to('Today')
        flush()
        for _ in range(100):
            if target.hasFocus():
                break
            QTest.keyClick(desk.windowHandle(), Qt.Key.Key_Tab)
        assert target.hasFocus() and desk.current == 'Today'
        QTest.keySequence(desk.windowHandle(), QKeySequence('Ctrl+Alt+D'))
        flush()
        assert desk.board == ['Terminal', 'Today', 'Terminal#2']
        assert app.focusWidget() is desk.tiles['Terminal#2'].body.search
        desk.remove('Terminal#2')
        flush()

    # Controls leaves the other tile interactive. Dismissing it must respect
    # a new focus choice outside the panel, including an empty results list.
    desk.swap('Terminal', 'Today')
    flush()
    click(desk.tiles['Today'].body.input)
    QTest.keySequence(desk.windowHandle(), QKeySequence('Ctrl+Alt+C'))
    flush()
    point = rows.viewport().mapTo(desk, rows.viewport().rect().center())
    QTest.mouseClick(desk.windowHandle(), Qt.MouseButton.LeftButton, pos=point)
    flush()
    assert desk.center.isVisible() and rows.hasFocus()
    QTest.keySequence(desk.windowHandle(), QKeySequence('Ctrl+Alt+C'))
    flush()
    assert not desk.center.isVisible() and rows.hasFocus()
    desk.dismiss_all()
    flush()
    print('PASS middle-click on header buttons preserves the session and duplication follows keyboard focus')

    # Even a six-tile layout on the smallest test display must allow closing a terminal.
    desk.open('Terminal')
    for _ in range(5):
        desk.duplicate('Terminal')
    desk.set_free(False)
    for width in (352, 320, 530, 960, 1280):
        desk.resize(width, 800)
        flush()
        for key in desk.board:
            header = desk.tiles[key].head
            controls = [action(key, label) for label in ('Minimize', 'Maximize or restore', 'Close')]
            assert all(b.visibleRegion().boundingRect().width() == b.width() for b in controls)
            assert all(a.geometry().right() < b.x() for a, b in zip(controls, controls[1:]))
    desk.dismiss_all()
    flush()
    print('PASS terminal controls remain unclipped and separate on narrow tiled desktops')

    # Reflow between three and two columns. Divider changes affect only the visible layout.
    for _ in range(6):
        desk.duplicate('Focus')
    desk.set_free(False)
    flush()
    order = desk.board.copy()
    original = {k: desk.tiles[k].geometry() for k in order}
    for i in (1, 3):
        click(action(order[i], 'Minimize'))
    assert desk.board == order and len(desk.tiles) == 6
    desk.duplicate('Today')
    assert desk.board == order  # A minimized copy still owns its session.
    remaining = [desk.tiles[order[i]] for i in (0, 2, 4, 5)]
    assert all(t.isVisible() for t in remaining)
    assert len({t.x() for t in remaining}) == len({t.y() for t in remaining}) == 2
    assert remaining[0].pos().isNull() and remaining[-1].geometry().bottomRight() == desk.area.rect().bottomRight()
    assert sorted(g.edge for g in desk.dividers) == ['x', 'xy', 'y']
    first_width = remaining[0].width()
    grip = next(g for g in desk.dividers if g.edge == 'x')
    QTest.keyClick(grip, Qt.Key.Key_Right)
    flush()
    assert remaining[0].width() == first_width + 10 and '4' in desk.splits
    for i in (1, 3):
        desk.switch_to(order[i])
    flush()
    assert {k: desk.tiles[k].geometry() for k in order} == original
    for key in order[:-1]:
        click(action(key, 'Minimize'))
    assert not desk.dividers and desk.tiles[order[-1]].geometry() == desk.area.rect()
    click(action(order[-1], 'Minimize'))
    assert not desk.current and desk.deskTime.isVisible() and all(not t.isVisible() for t in desk.tiles.values())
    assert app.focusWidget() is next(b for b in desk.buttons if b.name == 'Apps')
    desk.dismiss_all()
    desk.open('Focus')
    flush()
    assert not desk.minimized and desk.tiles['Focus'].isVisible()
    print('PASS tiled reflow, per-layout splits, six-widget limit, all minimized and fresh reopen')

    desk.open('Today')
    desk.open('Calendar')
    flush()
    calendar = desk.tiles['Calendar']
    click(action('Calendar', 'Minimize'))
    click(action('Today', 'Maximize or restore'))
    assert desk.free and desk.full == 'Today'
    desk.tiles['Today'].body.open_event(None)
    flush()
    assert desk.free and not desk.full and calendar.isVisible() and calendar.body.editor.isVisible()
    calendar.body.editor.reject()
    flush()
    click(action('Calendar', 'Minimize'))
    api.set('layouts', [dict(name='Agenda', board=['Calendar', 'Today'], free=False)])
    desk.layouts()
    flush()
    click(desk.panel.cards[0])
    assert not desk.minimized and calendar.isVisible()
    click(desk.layoutFeedback.undo)
    assert desk.minimized == {'Calendar'} and not calendar.isVisible() and desk.tiles['Today'].isVisible()
    print('PASS calendar event restores its widget and undo restores temporary minimized state')

    # The tempo editor is modeless. Its native window and its controls must
    # both keep keyboard input, even with a launcher open in the background.
    desk.dismiss_all()
    desk.open('Spotify')
    desk.duplicate('Spotify')
    desk.set_free(False)
    desk.activateWindow()
    flush()
    first, second = (desk.tiles[k].body for k in ('Spotify', 'Spotify#2'))
    for music, title in ((first, 'First'), (second, 'Second')):
        music.set_data(dict(available=True, title=title, length=180, bpm=110))
    click(first.wave)
    for _ in range(50):
        if second.badge.hasFocus():
            break
        QTest.keyClick(desk.windowHandle(), Qt.Key.Key_Tab)
    assert desk.current == 'Spotify' and second.badge.hasFocus()
    QTest.keyClick(desk.windowHandle(), Qt.Key.Key_Space)
    flush()
    dialog = second.panel
    assert not dialog.isModal() and dialog.spin.hasFocus()
    for chord in ('Ctrl+K', 'Ctrl+Alt+L', 'Ctrl+Alt+C', 'Alt+1', 'Ctrl+Alt+D'):
        QTest.keySequence(app.focusWindow(), QKeySequence(chord))
        flush()
        assert not desk.panel and not desk.center.isVisible()
        assert desk.board == ['Spotify', 'Spotify#2'] and dialog.spin.hasFocus()
    QTest.keySequence(app.focusWindow(), QKeySequence('Ctrl+A'))
    for key in (Qt.Key.Key_1, Qt.Key.Key_5, Qt.Key.Key_7, Qt.Key.Key_Return):
        QTest.keyClick(app.focusWindow(), key)
    assert dialog.spin.value() == 157 and dialog.dirty
    desk.activateWindow()
    flush()
    QTest.keySequence(app.focusWindow(), QKeySequence('Ctrl+K'))
    flush()
    query = desk.panel.findChild(QLineEdit)
    assert query.hasFocus()
    dialog.activateWindow()
    flush()
    QTest.keyClick(app.focusWindow(), Qt.Key.Key_Tab)
    assert dialog.apply.hasFocus() and desk.focusWidget() is query
    for chord in ('Ctrl+Shift+Space', 'Ctrl+Alt+Space', 'Meta+Space'):
        QTest.keySequence(app.focusWindow(), QKeySequence(chord))
        assert not desk.clean and dialog.dirty and not api.get('media.tempo', {})
        assert dialog.apply.hasFocus() and not desk.center.isVisible()
    QTest.keyClick(app.focusWindow(), Qt.Key.Key_Space)
    assert api.get('media.tempo') == {second.titlekey: 157}
    QTest.keyClick(app.focusWindow(), Qt.Key.Key_Escape)
    assert not dialog.isVisible() and desk.panel.isVisible()
    desk.activateWindow()
    flush()
    QTest.keyClick(app.focusWindow(), Qt.Key.Key_Escape)
    assert not desk.panel
    print('PASS modeless tempo editor keeps typing, Tab and shortcuts separate from Home')

    # A window-modal editor also owns its keys. A workspace shortcut must not
    # click Delete, while a deliberate Space should still activate the button.
    desk.dismiss_all()
    desk.open('Notes')
    flush()
    notes = desk.tiles['Notes'].body
    click(notes.add)
    editor = notes.editor
    assert app.activeModalWidget() is editor
    title = editor.findChild(QLineEdit)
    assert title.hasFocus()
    QTest.keyClicks(title, 'Keep this note')
    flush()
    assert notes.items[0]['name'] == 'Keep this note'
    delete = next(b for b in editor.findChildren(QPushButton) if b.accessibleName() == 'Delete note')
    delete.setFocus()
    QTest.keySequence(app.focusWindow(), QKeySequence('Ctrl+K'))
    for chord in ('Ctrl+Shift+Space', 'Ctrl+Alt+Space', 'Meta+Space'):
        QTest.keySequence(delete, QKeySequence(chord))
        flush()
        assert app.activeModalWidget() is editor and delete.hasFocus()
        assert notes.items[0]['name'] == 'Keep this note' and not notes.removed
        assert not desk.panel and not desk.clean and not desk.center.isVisible()
    QTest.keyClick(app.focusWindow(), Qt.Key.Key_Space)
    flush()
    assert sip.isdeleted(editor) and not notes.items and notes.removed
    click(notes.undoBtn)
    assert notes.items[0]['name'] == 'Keep this note'
    print('PASS modal note editor accepts spaces and keeps modified Space from deleting a note')

    # With the sidebar hidden, Qt's automatic focus choice after closing Apps
    # used to arm the first tile's "New widget" button.
    desk.dismiss_all()
    desk.toggle_rail()
    desk.set_free(False)
    api.set('Browser', dict(browser='Brave', onlineSuggestions=False,
                            sites=[['Guide', 'https://guide.example.org']]))
    desk.open('Focus', True)
    desk.open('Browser', True)
    desk.activateWindow()
    flush()
    field = desk.tiles['Browser'].body.q
    click(field)
    assert desk.railHidden and field.hasFocus()
    QTest.keyClicks(field, 'guid')
    assert field.suggestions.popup.isVisible()

    def press(*sequences):
        for sequence in sequences:
            QTest.keySequence(desk.windowHandle(), QKeySequence(sequence))
            flush()

    press('Down', 'Ctrl+K', 'Ctrl+Alt+C', 'Esc')
    assert desk.panel.findChild(QLineEdit).hasFocus() and not field.suggestions.popup.isVisible()
    press('Esc', 'Space')
    assert field.hasFocus() and field.text() == 'guid ' and desk.board == ['Focus', 'Browser']
    # Dismiss the launcher underneath Controls first. Controls still owns
    # the keyboard, but its return target must survive closing the launcher.
    press('Ctrl+K', 'Ctrl+Alt+C')
    corner = QPoint(desk.width() - 10, desk.height() - 10)
    assert desk.childAt(corner) is desk.modal
    QTest.mouseClick(desk.windowHandle(), Qt.MouseButton.LeftButton, pos=corner)
    flush()
    assert not desk.panel and desk.center.isAncestorOf(app.focusWidget())
    press('Esc')
    assert field.hasFocus()
    press('Ctrl+K')
    more = next(b for b in desk.panel.findChildren(QToolButton) if b.accessibleName() == 'More options')
    next(a for a in more.menu().actions() if a.text() == 'Settings').trigger()
    flush()
    assert app.focusWidget().property('settingsSearch')
    press('Esc')
    assert field.hasFocus()
    press('Ctrl+K', 'Ctrl+Alt+L', 'Esc')
    assert field.hasFocus()
    press('Ctrl+Alt+D', 'Ctrl+K')
    assert desk.current == 'Browser#2' and desk.panel
    desk.remove('Browser#2')
    flush()
    press('Esc', 'Space')
    assert desk.area.hasFocus() and desk.board == ['Focus', 'Browser'] and field.text() == 'guid '
    print('PASS dismissing Apps and replacement panels restores only a surviving, exposed editor')

    desk.close()
    desk.deleteLater()
    flush()
