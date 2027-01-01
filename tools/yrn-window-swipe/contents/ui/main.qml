// Three-finger horizontal touchpad swipes. No global key or pointer grab.
import QtQuick
import QtCore
import QtQuick.Window
import org.kde.kirigami as Kirigami
import org.kde.kwin

Item {
    id: root
    readonly property url logo: StandardPaths.locate(StandardPaths.GenericDataLocation,
        "ion-workspace/current/assets/workspace.png")
    Component.onCompleted: console.info("YRN Glass swipe preview 1.3 ready")

    // Keep the same order between successive swipes so the third app remains
    // reachable even as the compositor raises each newly selected window.
    property var cycleIds: []
    property string previous: ""
    Timer {
        id: reset
        interval: 1450
        onTriggered: {
            if (root.previewDirection) restart()
            else { root.cycleIds = []; root.previous = "" }
        }
    }

    // Snapshot captions and icons. A client can close at any point during
    // a swipe, so the view never keeps references to compositor windows.
    property var tiles: []
    property int selection: -1
    property int previewDirection: 0
    property var pendingSwipe: null
    property string expectedFocus: ""
    property rect area: Qt.rect(0, 0, 0, 0)

    // Use KWin's continuous progress for motion. Only activation changes
    // focus. The ring can move backwards without cycling the window list.
    property int origin: -1
    property real travel: 0
    property bool leaving: false
    property bool resetting: false
    property real fraction: travel
    Behavior on fraction {
        enabled: !root.resetting
        NumberAnimation {
            duration: root.previewDirection ? 36 : 90
            easing.type: Easing.OutQuad
        }
    }

    function dismiss() {
        // KWin can keep sending progress and a final activation after the
        // target disappeared or the desktop changed. Consume that gesture.
        if (pendingSwipe) pendingSwipe.cancelled = true
        fade.stop()
        leaving = false
        origin = -1
        resetting = true
        travel = 0
        resetting = false
        hide.stop()
        previewDirection = 0
        expectedFocus = ""
        selection = -1
        tiles = []
    }

    function label(w) {
        return w.objectName === "yrn-signature-home" ? qsTr("Home") : (w.caption || "")
    }

    function display(order, live, index, direction, focusId) {
        const screen = Workspace.activeScreen
        if (!screen) return
        const g = screen.geometry
        area = Qt.rect(g.x, g.y, g.width, g.height)
        expectedFocus = focusId
        previewDirection = direction
        if (tiles.length !== order.length || tiles.some((item, n) =>
            item.id !== order[n] || item.title !== label(live.get(order[n])))) {
            tiles = order.map(id => {
                const w = live.get(id)
                return { id: id, title: label(w),
                    icon: w.objectName === "yrn-signature-home" ? (String(logo) ? logo : "user-home") : w.icon }
            })
        }
        selection = index
        hide.interval = direction ? 6000 : 310
        hide.restart()
    }

    function closePreview() {
        if (!tiles.length || leaving) return
        leaving = true
        fade.restart()
    }

    function beginMotion(start, index) {
        fade.stop()
        leaving = false
        resetting = true
        origin = start < 0 ? index : start
        travel = 0
        resetting = false
    }

    function drag(direction, progress) {
        if (!Number.isFinite(progress) || progress <= 0) return
        if (pendingSwipe?.cancelled && pendingSwipe.direction === direction) return
        if (previewDirection !== direction || leaving) {
            if (progress < 0.035) return
            step(direction, true)
        }
        if (previewDirection !== direction) return
        travel = Math.min(1, progress)
        hide.restart()
    }

    function cancel(direction) {
        if (pendingSwipe?.direction === direction) pendingSwipe = null
        if (previewDirection !== direction) return
        previewDirection = 0
        hide.stop()
        travel = 0
        closePreview()
    }

    Timer {
        id: hide
        onTriggered: root.closePreview()
    }
    Timer {
        id: fade
        interval: 95
        onTriggered: root.dismiss()
    }

    Connections {
        target: Workspace
        function onWindowActivated(w) {
            if (root.tiles.length && w && (w.lockScreen ||
                String(w.internalId) !== root.expectedFocus)) root.dismiss()
        }
        function onWindowRemoved(w) {
            if (w && root.tiles.some(t => t.id === String(w.internalId))) root.dismiss()
        }
        function onCurrentDesktopChanged() { root.dismiss() }
        function onCurrentActivityChanged() { root.dismiss() }
        function onScreensChanged() { root.dismiss() }
    }

    // Same Glass geometry as the keyboard switcher. Do not grab focus or
    // input. The application under the brief confirmation stays usable.
    // A fresh compositor surface on every opening prevents partial redraws
    // after cancellation. Consecutive swipes reuse it while it is visible.
    readonly property bool previewVisible: previewLoader.object?.visible ?? false
    Instantiator {
        id: previewLoader
        active: root.selection >= 0 && root.tiles.length > 0
        delegate: PreviewSurface {}
    }
    component PreviewSurface: Window {
        transientParent: null
        flags: Qt.ToolTip | Qt.BypassWindowManagerHint | Qt.FramelessWindowHint |
               Qt.WindowDoesNotAcceptFocus | Qt.WindowTransparentForInput | Qt.WindowStaysOnTopHint
        color: "transparent"
        visible: root.selection >= 0 && root.tiles.length > 0
        width: panel.columns * grid.cellWidth + 30
        height: panel.rows * grid.cellHeight + 106
        x: Math.round(root.area.x + (root.area.width - width) / 2)
        y: Math.round(root.area.y + (root.area.height - height) / 2)
        Rectangle {
            id: panel
            anchors.fill: parent
            opacity: root.leaving ? 0 : 1
            Behavior on opacity { NumberAnimation { duration: 85; easing.type: Easing.OutQuad } }
            readonly property int columns: Math.max(1, Math.min(7, Math.max(3, grid.count),
                Math.floor((root.area.width * 0.93 - 30) / grid.cellWidth)))
            readonly property int rows: Math.max(1, Math.min(4, Math.ceil(grid.count / columns),
                Math.floor((root.area.height * 0.88 - 106) / grid.cellHeight)))
            radius: 28
            gradient: Gradient {
                GradientStop { position: 0; color: "#f04b3a64" }
                GradientStop { position: 1; color: "#f6241c39" }
            }
            border.width: 1
            border.color: "#89759c"
            Text {
                x: 20
                y: 18
                text: qsTr("Switch windows")
                color: "#f3e9ff"
                font.pixelSize: 17
                font.weight: Font.DemiBold
                width: parent.width - badge.width - 46
                elide: Text.ElideRight
            }
            Rectangle {
                id: badge
                x: parent.width - width - 19
                y: 16
                width: hint.implicitWidth + 18
                height: 27
                radius: 14
                color: "#1fd4bfff"
                Text {
                    id: hint
                    anchors.centerIn: parent
                    text: grid.count > panel.columns * panel.rows
                        ? (root.selection + 1) + " / " + grid.count : qsTr("3 fingers")
                    color: "#eadbff"
                    font.pixelSize: 12
                }
            }
            GridView {
                id: grid
                x: Math.round((parent.width - width) / 2)
                y: 57
                cellWidth: 102
                cellHeight: 100
                width: Math.max(1, Math.min(count, panel.columns)) * cellWidth
                height: panel.rows * cellHeight
                clip: true
                interactive: false
                highlightMoveDuration: 0
                model: root.tiles
                currentIndex: root.selection
                onCurrentIndexChanged: if (currentIndex >= 0) positionViewAtIndex(currentIndex, GridView.Contain)
                delegate: Item {
                    id: cell
                    required property var modelData
                    required property int index
                    readonly property bool selected: index === root.selection
                    width: grid.cellWidth
                    height: grid.cellHeight
                    Accessible.name: modelData.title
                    Accessible.role: Accessible.ListItem
                    Accessible.selected: selected
                    // Adjacent cells share a single sliding focus ring.
                    // Crossfade across rows and wraparound instead of sweeping
                    // through windows that were never selected.
                    readonly property bool startTile: index === root.origin
                    readonly property bool adjacent: Math.abs(root.selection - root.origin) === 1 &&
                        Math.floor(root.selection / panel.columns) === Math.floor(root.origin / panel.columns)
                    readonly property real weight: selected && startTile ? 1 :
                        selected ? root.fraction : startTile ? 1 - root.fraction : 0
                    Rectangle {
                        visible: cell.selected || (cell.startTile && !cell.adjacent)
                        opacity: cell.adjacent ? 1 : cell.weight
                        x: 4 + (cell.adjacent && cell.selected ?
                            (root.origin - root.selection) * grid.cellWidth * (1 - root.fraction) : 0)
                        y: 4
                        width: parent.width - 8
                        height: parent.height - 8
                        radius: 20
                        border.width: 2
                        border.color: "#f2dfff"
                        color: "#20362a50"
                    }
                    Kirigami.Icon {
                        anchors.horizontalCenter: parent.horizontalCenter
                        y: 18
                        width: 38
                        height: 38
                        scale: 0.92 + 0.08 * cell.weight
                        source: cell.modelData.icon
                        fallback: "preferences-system-windows"
                    }
                    Text {
                        x: 10
                        y: 68
                        width: parent.width - 20
                        text: cell.modelData.title
                        textFormat: Text.PlainText
                        horizontalAlignment: Text.AlignHCenter
                        elide: Text.ElideRight
                        color: "#f3e9ff"
                        font.pixelSize: 12
                    }
                }
            }
            Text {
                x: 19
                y: parent.height - 36
                width: parent.width - 38
                color: "#e0d3f4"
                textFormat: Text.PlainText
                font.pixelSize: 12
                elide: Text.ElideMiddle
                text: root.tiles[root.selection]?.title ?? ""
            }
        }
    }

    function eligible(w) {
        if (!w || w.deleted || swipeLocker(w) || w.specialWindow || w.popupWindow ||
            w.skipSwitcher || (w.skipTaskbar && w.objectName !== "yrn-signature-home") || !w.wantsInput ||
            !(w.normalWindow || w.dialog)) return false
        if (!w.onAllDesktops && w.desktops.indexOf(Workspace.currentDesktop) === -1)
            return false
        return !w.activities.length || w.activities.indexOf(Workspace.currentActivity) !== -1
    }

    function swipeLocker(w) {
        if (!w || w.deleted) return false
        if (w.lockScreen) return true
        // KWin 6.7 exposes lockScreen on EffectWindow only. The Wayland
        // locker is a compositor-owned, untitled layer covering one output.
        if (!w.normalWindow || !w.wantsInput || w.minimizable || !w.skipSwitcher || !w.skipTaskbar ||
            w.layer !== 3 || w.caption || w.desktopFileName || String(w.resourceClass) !== "kwin_wayland")
            return false
        const frame = w.frameGeometry, screen = w.output?.geometry
        return frame && screen && frame.x === screen.x && frame.y === screen.y &&
            frame.width === screen.width && frame.height === screen.height
    }

    function screenLocked() {
        return swipeLocker(Workspace.activeWindow) || Workspace.stackingOrder.some(w =>
            !w.deleted && !w.hidden && !w.minimized && swipeLocker(w))
    }

    function homeBlocked(home) {
        // A Wayland layer cannot parent a native dialog. Match the Glass
        // switcher by also checking for a visible modal from the same PID.
        return home.hidden || home.modal || Workspace.stackingOrder.some(w =>
            !w.deleted && !w.hidden && !w.minimized && w.modal &&
            (w.pid === home.pid || w.transientFor === home))
    }

    function sameTarget(preview, target) {
        return !preview || (preview.id === String(target.internalId) && preview.output === target.output &&
            preview.desktop === Workspace.currentDesktop && preview.activity === Workspace.currentActivity)
    }

    function step(direction, previewOnly) {
        const preview = previewOnly ? null : pendingSwipe
        if (!previewOnly) pendingSwipe = null
        if (preview && (preview.cancelled || preview.direction !== direction)) return dismiss()
        // Plasma uses this gesture for horizontal desktop navigation when
        // multiple desktops are configured. Leave that mapping alone.
        if (Workspace.desktops.length !== 1 || Workspace.isEffectActive("overview"))
            return dismiss()
        const active = Workspace.activeWindow
        if (!Workspace.activeScreen || screenLocked()) return dismiss()
        const current = active ? String(active.internalId) : ""
        const order = []
        const live = new Map()
        const stack = Workspace.stackingOrder
        let homeId = ""
        for (let i = stack.length - 1; i >= 0; --i) {
            const w = stack[i]
            if (!eligible(w)) continue
            const id = String(w.internalId)
            if (w.objectName === "yrn-signature-home") homeId = id
            else order.push(id)
            live.set(id, w)
        }
        if (homeId) order.push(homeId)
        if (order.length === 0) return dismiss()
        if ((!reset.running && !previewDirection) || previous !== current ||
            cycleIds.length !== order.length || cycleIds.some(id => !live.has(id)))
            cycleIds = order

        const pos = cycleIds.indexOf(current)
        const i = pos < 0 ? (direction > 0 ? 0 : cycleIds.length - 1)
                          : (pos + direction + cycleIds.length) % cycleIds.length
        const target = live.get(cycleIds[i])
        if (!target) return dismiss()
        // A switcher flag or a window's output can change without a removal
        // signal. A quick swipe without a preview still works normally.
        if (preview && (current !== expectedFocus || preview.screen !== Workspace.activeScreen ||
                        !sameTarget(preview, target)))
            return dismiss()
        if (previewOnly || previewDirection !== direction || leaving || selection !== i)
            beginMotion(pos, i)
        if (previewOnly) {
            pendingSwipe = {direction, id:cycleIds[i], output:target.output, screen:Workspace.activeScreen,
                            desktop:Workspace.currentDesktop, activity:Workspace.currentActivity}
            previous = current
            reset.restart()
            display(cycleIds, live, i, direction, current)
            return
        }
        const toHome = homeId && cycleIds[i] === homeId
        if (toHome && homeBlocked(target)) return dismiss()
        display(cycleIds, live, i, 0, cycleIds[i])
        travel = 1
        if (target !== active) {
            previous = cycleIds[i]
            reset.restart()
            if (target.minimized) {
                target.minimized = false
                // Some KWin builds do not expose lockScreen on every window.
                // Respect any focus handoff during the synchronous restore.
                const currentFocus = Workspace.activeWindow
                if ((currentFocus !== active && currentFocus !== target) || selection < 0 ||
                    screenLocked() || !eligible(target) || target.minimized ||
                    !sameTarget(preview, target) || (toHome && homeBlocked(target))) return dismiss()
            }
            Workspace.activeWindow = target
        }
        if (toHome && Workspace.activeWindow === target && !homeBlocked(target))
            target.objectName = "yrn-signature-home-reveal"
    }

    SwipeGestureHandler {
        id: leftSwipe
        direction: SwipeGestureHandler.Left
        fingerCount: 3
        deviceType: SwipeGestureHandler.Touchpad
        onProgressChanged: root.drag(1, progress)
        onCancelled: root.cancel(1)
        onActivated: root.step(1)
    }
    SwipeGestureHandler {
        id: rightSwipe
        direction: SwipeGestureHandler.Right
        fingerCount: 3
        deviceType: SwipeGestureHandler.Touchpad
        onProgressChanged: root.drag(-1, progress)
        onCancelled: root.cancel(-1)
        onActivated: root.step(-1)
    }
}
