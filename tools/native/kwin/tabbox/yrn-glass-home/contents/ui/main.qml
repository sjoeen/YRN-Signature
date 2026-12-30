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
    onVisibleChanged: {
        if (visible) {
            const home = KWin.Workspace.stackingOrder.find(w => w.objectName === "yrn-signature-home")
            homeId = String(home?.internalId ?? "")
            startedOn = String(KWin.Workspace.activeWindow?.internalId ?? "")
        } else {
            // KWin first dismisses the grid, then activates the chosen window.
            // Escape leaves focus unchanged and must leave all apps visible.
            const before = startedOn
            Qt.callLater(function() {
                const w = KWin.Workspace.activeWindow
                if (!switcher.visible && w && w.objectName === "yrn-signature-home" &&
                    String(w.internalId) !== before)
                    w.objectName = "yrn-signature-home-reveal"
            })
        }
    }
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
                    Accessible.onPressAction: grid.model.activate(index)
                    onClicked: {
                        if (switcher.noModifierGrab || selected) grid.model.activate(index)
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
