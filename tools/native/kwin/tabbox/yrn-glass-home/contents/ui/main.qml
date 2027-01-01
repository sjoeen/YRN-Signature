// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick
import QtCore
import org.kde.kwin as KWin
import org.kde.plasma.core as PlasmaCore
import org.kde.kirigami as Kirigami

KWin.TabBoxSwitcher {
    id: switcher
    readonly property url logo: StandardPaths.locate(StandardPaths.GenericDataLocation,
        "ion-workspace/current/assets/workspace.png")
    property string homeId: ""
    property string startedOn: ""
    property string selectedHomeId: ""
    property int cycle: 0
    property var previewHome: null
    property var pendingHome: null
    property var guardedHome: null

    function availableHome(context) {
        const home = context?.window
        if (!home || home.deleted || home.hidden || home.minimized || home.lockScreen || home.modal ||
            !home.normalWindow || !home.wantsInput || home.objectName !== "yrn-signature-home" ||
            !home.output || home.output !== context.output ||
            context.desktop !== KWin.Workspace.currentDesktop ||
            context.activity !== KWin.Workspace.currentActivity)
            return false
        const windows = KWin.Workspace.stackingOrder
        return windows.indexOf(home) >= 0 && !windows.some(w =>
            !w.deleted && !w.hidden && !w.minimized &&
            (switcherLocker(w) || (w.modal && (w.pid === home.pid || w.transientFor === home))))
    }

    function switcherLocker(w) {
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

    function releaseHomeGuard() {
        const home = switcher.guardedHome
        switcher.guardedHome = null
        if (home && !home.deleted && home.objectName === "yrn-signature-home-cancel")
            home.objectName = "yrn-signature-home"
    }

    onAboutToHide: {
        // The grid is gone by the deferred focus check. A click on a widget
        // after dismissing another tile must not count as selecting Home.
        switcher.selectedHomeId = loader.object?.homeSelected ? homeId : ""
        if (!switcher.selectedHomeId) return
        const home = switcher.previewHome?.window
        if (!home || home.deleted || home.objectName !== "yrn-signature-home") return
        // A visible switcher decides only after checking the final focus and
        // context. Suppress fullscreen recovery and shortcut hints from the
        // intervening activation, even when the preview is already stale.
        const reselect = !switcher.noModifierGrab && homeId === startedOn &&
            availableHome(switcher.previewHome) && KWin.Workspace.activeWindow === home
        switcher.guardedHome = home
        home.objectName = "yrn-signature-home-cancel"
        // KWin 6.7 consumes Escape before QML gets the key. When Home already
        // has focus, allow KWin's acceptance to activate it again. On Escape
        // no activation follows and we can restore focus without a reveal.
        if (!reselect) return
        switcher.pendingHome = switcher.previewHome
        KWin.Workspace.activeWindow = null
        if (KWin.Workspace.activeWindow) switcher.pendingHome = null
    }

    onVisibleChanged: {
        if (visible) {
            ++switcher.cycle
            releaseHomeGuard()
            switcher.selectedHomeId = ""
            // A second switcher can open before the deferred focus check.
            // Keep any unresolved cancellation until that preview also ends.
            if (KWin.Workspace.activeWindow) switcher.pendingHome = null
            const home = KWin.Workspace.stackingOrder.find(w => w.objectName === "yrn-signature-home")
            // Do not move a selection to a different output or desktop if
            // the workspace changes while the grid is open or closing.
            switcher.previewHome = home ? { window: home, output: home.output,
                desktop: KWin.Workspace.currentDesktop, activity: KWin.Workspace.currentActivity } : null
            homeId = String(home?.internalId ?? "")
            startedOn = String(KWin.Workspace.activeWindow?.internalId ?? "")
        } else {
            // KWin first dismisses the grid, then activates the chosen window.
            const selected = switcher.selectedHomeId
            const preview = switcher.previewHome
            switcher.previewHome = null
            if (!selected && !switcher.pendingHome) return
            const before = startedOn
            const closing = switcher.cycle
            Qt.callLater(function() {
                if (!switcher || switcher.visible || closing !== switcher.cycle) return
                releaseHomeGuard()
                const active = KWin.Workspace.activeWindow
                const pending = switcher.pendingHome
                switcher.pendingHome = null
                if (pending) {
                    const home = pending.window
                    if ((active && active !== home) || !availableHome(pending)) return
                    if (!active) {
                        // The observer must not mistake the restored focus for a quick Alt+Tab.
                        home.objectName = "yrn-signature-home-cancel"
                        try { KWin.Workspace.activeWindow = home }
                        finally {
                            if (home && !home.deleted && home.objectName === "yrn-signature-home-cancel")
                                home.objectName = "yrn-signature-home"
                        }
                        return
                    }
                }
                if (selected && active === preview?.window && availableHome(preview) &&
                    (pending || selected !== before))
                    active.objectName = "yrn-signature-home-reveal"
            })
        }
    }
    Component.onDestruction: releaseHomeGuard()
    // Give each Alt+Tab cycle a complete new surface. Cached Plasma dialogs
    // can expose unpainted regions in a nested software compositor.
    currentIndex: (loader.object as GlassDialog)?.selectedIndex ?? currentIndex
    Instantiator {
        id: loader
        active: switcher.visible
        delegate: GlassDialog {}
    }
    component GlassDialog: PlasmaCore.Dialog {
        property alias selectedIndex: grid.currentIndex
        readonly property bool homeSelected: grid.currentItem?.home ?? false
        location: PlasmaCore.Types.Floating
        flags: Qt.Popup | Qt.X11BypassWindowManagerHint
        backgroundHints: PlasmaCore.Dialog.NoBackground
        visible: switcher.visible
        x: Math.round(switcher.screenGeometry.x + (switcher.screenGeometry.width - panel.width) / 2)
        y: Math.round(switcher.screenGeometry.y + (switcher.screenGeometry.height - panel.height) / 2)
        onSceneGraphError: () => {}
        mainItem: Rectangle {
            id: panel
            readonly property int columns: Math.max(1, Math.min(7, Math.max(3, grid.count),
                Math.floor((switcher.screenGeometry.width * 0.93 - 30) / grid.cellWidth)))
            readonly property int rows: Math.max(1, Math.min(4, Math.ceil(grid.count / columns),
                Math.floor((switcher.screenGeometry.height * 0.88 - 106) / grid.cellHeight)))
            width: columns * grid.cellWidth + 30
            height: rows * grid.cellHeight + 106
            radius: 28
            gradient: Gradient {
                GradientStop { position: 0; color: "#f04b3a64" }
                GradientStop { position: 1; color: "#f6241c39" }
            }
            border.width: 1
            border.color: "#89759c"
            focus: true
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
                        ? (grid.currentIndex + 1) + " / " + grid.count : "Alt + Tab"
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
                boundsBehavior: Flickable.StopAtBounds
                focus: true
                keyNavigationWraps: true
                highlightMoveDuration: 0
                model: switcher.model
                currentIndex: switcher.currentIndex
                Connections {
                    target: switcher
                    function onCurrentIndexChanged() {
                        grid.currentIndex = switcher.currentIndex
                        grid.positionViewAtIndex(grid.currentIndex, GridView.Contain)
                    }
                }
                delegate: MouseArea {
                    id: cell
                    readonly property bool home: !!switcher.homeId && switcher.homeId === String(model.windowId)
                    readonly property string title: home ? qsTr("Home") : (model.caption || "")
                    readonly property bool selected: GridView.isCurrentItem
                    width: grid.cellWidth
                    height: grid.cellHeight
                    hoverEnabled: true
                    Accessible.name: title
                    Accessible.role: Accessible.ListItem
                    Accessible.selected: selected
                    function activateTile() {
                        grid.currentIndex = index
                        grid.model.activate(index)
                    }
                    Accessible.onPressAction: activateTile()
                    onClicked: {
                        if (switcher.noModifierGrab || selected) activateTile()
                        else grid.currentIndex = index
                    }
                    Rectangle {
                        anchors.fill: parent
                        anchors.margins: 4
                        radius: 20
                        border.width: cell.selected ? 2 : 0
                        border.color: "#f2dfff"
                        color: cell.containsMouse ? "#21ead5ff" : cell.selected ? "#11362a50" : "transparent"
                    }
                    Kirigami.Icon {
                        anchors.horizontalCenter: parent.horizontalCenter
                        y: 18
                        width: 38
                        height: 38
                        source: cell.home ? (String(switcher.logo) ? switcher.logo : "user-home") : model.icon
                        fallback: "preferences-system-windows"
                    }
                    Text {
                        x: 10
                        y: 68
                        width: parent.width - 20
                        text: cell.title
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
                text: !grid.count ? qsTr("No open windows")
                    : grid.currentItem?.home ? qsTr("Release Alt to show Home")
                    : (grid.currentItem?.title.length ?? 0) > 10 ? grid.currentItem.title
                    : qsTr("Release Alt to switch. Esc cancels.")
            }
            Keys.onPressed: event => {
                switch (event.key) {
                case Qt.Key_Left: grid.moveCurrentIndexLeft(); break
                case Qt.Key_Right: grid.moveCurrentIndexRight(); break
                case Qt.Key_Up: grid.moveCurrentIndexUp(); break
                case Qt.Key_Down: grid.moveCurrentIndexDown(); break
                default: return
                }
                event.accepted = true
            }
        }
    }
}
