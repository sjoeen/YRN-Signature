import QtQuick
import QtQuick.Shapes
import org.kde.kwin.decoration
import org.kde.kirigami as Kirigami

Decoration {
    id: root
    readonly property string variant: "C"
    readonly property bool studio: variant === "B"
    readonly property bool glass: variant === "C"
    readonly property bool signalStyle: variant === "D"
    readonly property bool bloom: variant === "E"
    readonly property bool active: decoration.client.active
    readonly property bool maximized: decoration.client.maximized
    readonly property color paper: studio ? "#1b1924" : glass ? "#42345b" : signalStyle ? "#15131e" : bloom ? "#35233d" : "#2c243d"
    readonly property color surface: studio ? "#1b1924" : glass ? "#332747" : signalStyle ? "#15131e" : bloom ? "#24182b" : "#211c30"
    readonly property color edge: active ? (bloom ? "#82607d" : "#75618f") : "#4d415e"
    readonly property color ink: active ? "#f3ecff" : "#c7badf"
    readonly property int titleHeight: Math.max(studio || signalStyle ? 40 : 46, Math.ceil(caption.implicitHeight) + 16)
    readonly property int margin: width < 180 ? 3 : 9
    readonly property real target: width < 180 ? 26 : studio ? 30 : 36
    DecorationOptions { id: options; deco: decoration }

    Component.onCompleted: {
        borders.setBorders(1)
        extendedBorders.setAllBorders(5)
        maximizedBorders.setBorders(0)
        borders.setTitle(titleHeight)
        maximizedBorders.setTitle(titleHeight)
        decoration.installTitleItem(title)
    }
    onTitleHeightChanged: {
        borders.setTitle(titleHeight)
        maximizedBorders.setTitle(titleHeight)
    }

    Rectangle {
        anchors.fill: parent
        color: "transparent"
        border.width: root.maximized ? 0 : 1
        border.color: root.edge
        radius: root.signalStyle || root.maximized ? 0 : root.studio ? 8 : 13
        bottomLeftRadius: 0
        bottomRightRadius: 0
    }
    Item {
        id: title
        anchors { top: parent.top; left: parent.left; right: parent.right }
        height: root.titleHeight
        clip: true
        Rectangle {
            anchors { top: parent.top; left: parent.left; right: parent.right }
            height: parent.height + radius
            radius: root.maximized ? 0 : root.signalStyle ? 3 : root.studio ? 8 : 13
            border.width: root.maximized ? 0 : 1
            border.color: root.edge
            gradient: Gradient {
                orientation: Gradient.Horizontal
                GradientStop { position: 0; color: root.active ? root.paper : Qt.darker(root.paper, 1.15) }
                GradientStop { position: 1; color: root.surface }
            }
        }
        Rectangle {
            height: 1
            width: parent.width
            anchors.bottom: parent.bottom
            color: "#20dac0ff"
        }
        // No mouse handler over the caption. KWin retains title drag, double click and context actions.
        Text {
            id: caption
            anchors {
                left: root.studio ? group.right : menu.right
                right: root.studio ? menu.left : group.left
                leftMargin: 8
                rightMargin: 8
                verticalCenter: parent.verticalCenter
            }
            text: decoration.client.caption
            textFormat: Text.PlainText
            elide: Text.ElideMiddle
            color: root.ink
            font: options.titleFont
            visible: width > 26
            Accessible.role: Accessible.StaticText
            Accessible.name: text
        }
        Item {
            id: menu
            x: root.studio ? title.width - width - root.margin : root.margin
            width: title.width >= 145 ? 30 : 0
            height: parent.height
            visible: width > 0
            Accessible.role: Accessible.Button
            Accessible.name: qsTr("Window menu")
            Accessible.onPressAction: decoration.requestShowWindowMenu()
            Rectangle {
                anchors.centerIn: parent
                width: 28; height: 28; radius: 9
                color: menuMouse.containsMouse ? "#2de1cfff" : "transparent"
            }
            Kirigami.Icon {
                anchors.centerIn: parent
                width: 19; height: 19
                source: decoration.client.icon
                opacity: root.active ? 1 : 0.8
            }
            MouseArea {
                id: menuMouse
                anchors.fill: parent
                hoverEnabled: true
                acceptedButtons: Qt.LeftButton | Qt.RightButton
                onClicked: decoration.requestShowWindowMenu()
            }
        }
        Item {
            id: group
            x: root.studio ? root.margin : title.width - root.margin - width
            width: buttons.width + (root.studio ? 0 : 6)
            height: parent.height
            Rectangle {
                anchors.centerIn: parent
                width: parent.width
                height: 34
                radius: 17
                color: "#19ebdef9"
                visible: !root.studio && !root.glass && !root.signalStyle
                border.width: root.bloom ? 1 : 0
                border.color: "#45e5a0c5"
            }
            Row {
                id: buttons
                anchors.centerIn: parent
                spacing: 0
                Repeater {
                    model: root.studio ? ["close","maximize","minimize"] : ["minimize","maximize","close"]
                    delegate: Item {
                        id: button
                        required property string modelData
                        readonly property bool closing: modelData === "close"
                        readonly property bool zoom: modelData === "maximize"
                        readonly property string label: closing ? qsTr("Close") : zoom ? (root.maximized ? qsTr("Restore") : qsTr("Maximize")) : qsTr("Minimize")
                        readonly property string path: closing ? "M5 5 L19 19 M5 19 L19 5" : !zoom ? "M4 12 L20 12" : root.maximized ? "M3 8 H16 V21 H3 Z M8 8 V3 H21 V16 H16" : "M3 21 L21 3 M12 3 H21 V12 M3 12 V21 H12"
                        visible: closing ? decoration.client.closeable : zoom ? (root.width >= 92 && decoration.client.maximizeable) : (root.width >= 126 && decoration.client.minimizeable)
                        width: root.target
                        height: root.titleHeight
                        objectName: zoom ? "maximizeButton" : modelData + "Button"
                        Accessible.role: Accessible.Button
                        Accessible.name: label
                        Accessible.onPressAction: invoke(Qt.LeftButton)

                        function invoke(which) {
                            if (!button.visible) return
                            if (closing) decoration.requestClose()
                            else if (zoom) decoration.requestToggleMaximization(which)
                            else decoration.requestMinimize()
                        }
                        Rectangle {
                            anchors.centerIn: parent
                            width: root.studio ? 20 : root.glass ? height : parent.width - 3
                            height: root.studio ? 20 : root.target < 32 ? 23 : 30
                            radius: root.signalStyle ? 3 : height / 2
                            color: {
                                if (root.studio) return button.closing ? "#ff94a4" : button.zoom ? "#a9dfa8" : "#e6b76a"
                                if (hit.containsMouse) return button.closing ? "#a5456c" : "#695389"
                                if (button.closing && (root.bloom || root.glass)) return "#48cb9cca"
                                if (root.glass || root.signalStyle) return "#1febdef9"
                                return "transparent"
                            }
                            opacity: hit.pressed ? 0.65 : 1
                            border.width: root.studio && hit.containsMouse ? 2 : 0
                            border.color: "#ffffff"
                        }
                        Shape {
                            anchors.centerIn: parent
                            width: 24; height: 24
                            scale: (root.studio ? 0.56 : 0.68) * (hit.pressed ? 0.88 : 1)
                            ShapePath {
                                strokeColor: root.studio ? "#332440" : root.ink
                                strokeWidth: root.studio ? 2.25 : 1.9
                                capStyle: ShapePath.RoundCap
                                joinStyle: ShapePath.RoundJoin
                                fillColor: "transparent"
                                PathSvg { path: button.path }
                            }
                        }
                        MouseArea {
                            id: hit
                            anchors.fill: parent
                            hoverEnabled: true
                            acceptedButtons: button.zoom ? Qt.LeftButton | Qt.MiddleButton | Qt.RightButton : Qt.LeftButton
                            onClicked: mouse => button.invoke(mouse.button)
                        }
                    }
                }
            }
        }
    }
}
