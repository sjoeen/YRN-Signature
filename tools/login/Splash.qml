import QtQuick
import QtQuick.Shapes
import org.kde.kirigami as Kirigami

// KSplash closes the window at stage 6. Every frame is interruptible,
// and no timer delays sign-in or takes a screenshot of the session.
Item {
    id: presentation
    property int stage: 0
    property real elapsed: 0
    readonly property bool reduced: Kirigami.Units.longDuration <= 1
    readonly property real fit: Math.max(.01, Math.min(width / 1600, height / 1000))

    function start() {
        if (stage >= 2 && elapsed === 0 && !transition.running) transition.start()
    }
    Component.onCompleted: start()
    onStageChanged: start()
    NumberAnimation {
        id: transition
        target: presentation; property: "elapsed"
        from: 0; to: 1.82; duration: presentation.reduced ? 170 : 1660
    }
    // The real sidebar can be visible already. Cover its badge until the
    // moving one is in place, then reveal it behind the opaque medallion.
    Shape {
        x: -20; y: -17.5; width: 100; height: 100
        opacity: presentation.reduced ? 0 : 1 - face.smooth(1.62, 1.67)
        visible: opacity > 0
        ShapePath {
            strokeColor: "transparent"
            fillGradient: RadialGradient {
                centerX: 50; centerY: 50; centerRadius: 50
                focalX: 50; focalY: 50
                GradientStop { position: .48; color: "#4b4162" }
                GradientStop { position: 1; color: "#004b4162" }
            }
            PathAngleArc {
                centerX: 50; centerY: 50; radiusX: 50; radiusY: 50
                startAngle: 0; sweepAngle: 360
            }
        }
    }

    // First bring in the workspace's soft colours. Resolve live details
    // through the transparent splash as the medallion crosses the screen.
    Rectangle {
        anchors.fill: parent
        visible: opacity > 0
        opacity: presentation.reduced ? 0 : 1 - face.smooth(.71, 1.79)
        gradient: Gradient {
            GradientStop { position: 0; color: "#241e35" }
            GradientStop { position: .16; color: "#5a496f" }
            GradientStop { position: .36; color: "#352b4e" }
            GradientStop { position: .56; color: "#504064" }
            GradientStop { position: 1; color: "#211c30" }
        }
    }
    Image {
        anchors.fill: parent
        source: "assets/backdrop.png"
        fillMode: Image.PreserveAspectCrop
        opacity: presentation.reduced ? face.opacity : 1 - face.smooth(.34, 1.43)
    }
    Dial {
        id: face
        width: 1600; height: 1000; scale: presentation.fit
        anchors.centerIn: parent
        span: Math.max(1600, presentation.width / scale)
        splash: true
        accepted: true
        reduced: presentation.reduced
        departure: presentation.reduced ? 0 : presentation.elapsed
        opacity: presentation.reduced ? Math.max(0, 1 - presentation.elapsed / 1.82) : 1
        // The sidebar is measured in Qt logical pixels at every output scale.
        targetX: 800 + (30 - parent.width / 2) / scale
        targetY: 500 + (32.5 - parent.height / 2) / scale
        targetSize: 43 / scale
    }
}
