"""Widget lifecycle, layout and launcher regression tests with no live services."""
import sys
import tempfile
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'desktop'))
from common import Api, STYLE, backend
from desktop import Desktop
from PyQt6 import sip
from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtGui import QKeySequence
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QLineEdit, QToolButton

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
    desk.switch_to('Today')
    flush()
    for _ in range(100):
        if duplicate.hasFocus():
            break
        QTest.keyClick(desk.windowHandle(), Qt.Key.Key_Tab)
    assert duplicate.hasFocus()
    QTest.keySequence(duplicate, QKeySequence('Ctrl+Alt+D'))
    flush()
    assert desk.board == ['Terminal', 'Today', 'Terminal#2']
    assert app.focusWidget() is desk.tiles['Terminal#2'].body.search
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

    desk.close()
    desk.deleteLater()
    flush()
