import QtQuick
import QtQuick.Shapes

// Shared art in 1600 by 1000 design coordinates. The session splash owns
// the departure timeline. Authentication is handled only by the greeter.
Item {
    id: dial
    property bool busy: false
    property bool accepted: false
    property bool splash: false
    property bool reduced: false
    property real departure: 0
    property real span: 1600
    property real targetX: 30
    property real targetY: 32.5
    property real targetSize: 43
    property real seconds: 0
    property real winding: splash || reduced ? 0 : 1
    property real tension: busy || accepted || splash ? 1 : 0
    readonly property real travel: smooth(.59, 1.62)
    readonly property real gather: smooth(.12, 1.02)
    readonly property real release: smooth(.21, .69)
    readonly property real arrival: splash ? 0 : winding
    readonly property real centreX: 800
    readonly property real centreY: 463

    function smooth(start, end) {
        const u = Math.min(1, Math.max(0, (departure - start) / (end - start)))
        return u * u * (3 - 2 * u)
    }
    function flightX(t) { return centreX + (targetX - centreX) * t }
    function flightY(t) { return centreY + (targetY - centreY) * t - 119 * Math.sin(Math.PI * t) }

    // Settle into a still image on an idle login screen.
    NumberAnimation on seconds {
        running: dial.visible && !dial.reduced
        from: dial.splash ? 7.7 : 0; to: dial.splash ? 10 : 21
        duration: dial.splash ? 2300 : 21000
    }
    NumberAnimation on winding {
        running: !dial.splash && !dial.reduced
        from: 1; to: 0; duration: 1650; easing.type: Easing.OutCubic
    }
    Behavior on tension {
        enabled: !dial.splash && !dial.reduced
        NumberAnimation { duration: dial.busy ? 850 : 240; easing.type: Easing.InOutQuad }
    }

    Item {
        anchors.fill: parent
        opacity: 1 - dial.smooth(.64, 1.25)
        visible: opacity > 0
        Repeater {
            model: 3
            delegate: Image {
                required property int index
                readonly property int strand: 2 - index
                readonly property real phase: strand * 2.54 + dial.seconds * .713
                readonly property real h: (1 + (.27 - strand * .23) * dial.arrival +
                                          .060 * Math.sin(phase)) * (1 - .994 * dial.gather)
                width: dial.span * (1.045 + .04 * Math.sin(.61 * phase) + .043 * dial.arrival)
                height: [460, 350, 505][strand] * h
                x: dial.centreX - width / 2
                y: dial.centreY - [225, 135, 180][strand] * h
                source: ["assets/ribbon-0.png", "assets/ribbon-1.png", "assets/ribbon-2.png"][strand]
                opacity: .81 + .07 * Math.sin(.85 * phase)
                smooth: true
            }
        }
        Repeater {
            model: 42
            delegate: Image {
                required property int index
                readonly property real phase: index * 2.39996
                readonly property real glint: .5 + .5 * Math.sin(phase + dial.seconds * 1.61)
                width: index % 7 ? 4 + glint * 5 : 19 + glint * 12
                height: width
                x: dial.centreX + ((index * 489.7) % 1600 - 800) * dial.span / 1600 -
                    width / 2 + 9 * Math.sin(.33 * dial.seconds + phase)
                y: dial.centreY - height / 2 + (1 - dial.gather) *
                    (92 * Math.sin(phase) + 43 * Math.cos(phase * .7) + 9 * Math.cos(.44 * dial.seconds + phase))
                source: index % 2 ? "assets/spark-lilac.png" : "assets/spark-pink.png"
                opacity: .32 + .52 * glint
            }
        }
    }

    Item {
        id: rim
        anchors.centerIn: parent
        anchors.verticalCenterOffset: dial.centreY - parent.height / 2
        width: 440; height: 440
        opacity: 1 - dial.release
        visible: opacity > 0
        scale: (1 - .098 * dial.arrival) * (1 + .023 * dial.tension - .4 * dial.release)
        Image {
            anchors.centerIn: parent; anchors.verticalCenterOffset: 10
            width: 540; height: 524; source: "assets/shadow.png"
        }
        Image { anchors.fill: parent; source: "assets/bezel.png" }
        Repeater {
            model: 2
            delegate: Image {
                required property int index
                width: 360; height: width
                anchors.centerIn: parent
                source: index ? "assets/ring-2.png" : "assets/ring-1.png"
                rotation: (index ? -1 : 1) * (17 * dial.arrival - 8 * (1 - dial.tension))
                smooth: true
            }
        }
        Shape {
            anchors.fill: parent
            visible: opacity > 0
            opacity: dial.tension * (1 - dial.smooth(0, .41))
            ShapePath {
                strokeColor: "#dcd2acf5"; strokeWidth: 1.75; fillColor: "transparent"
                PathAngleArc {
                    centerX: 220; centerY: 220; radiusX: 177; radiusY: 177
                    startAngle: 90 - dial.tension * 180; sweepAngle: dial.tension * 360
                }
            }
        }
        Repeater {
            model: 2
            delegate: Image {
                required property int index
                readonly property real azimuth: (55 + 172 * dial.arrival) * Math.PI / 180 + Math.PI * index
                x: 220 + 177 * Math.cos(azimuth) - width / 2
                y: 220 - 177 * Math.sin(azimuth) - height / 2
                width: 82; height: 82; opacity: Math.min(1, dial.arrival * 18)
                source: "assets/spark-lilac.png"
            }
        }
    }

    // A short bundle of threads follows the same arc as the badge.
    Canvas {
        id: tail
        visible: dial.splash && !dial.reduced && dial.departure > .67 && dial.departure < 1.69
        readonly property real time: visible ? dial.departure : 0
        onTimeChanged: requestPaint()
        onAvailableChanged: if (available && visible) requestPaint()
        x: Math.min(0, dial.targetX - 50)
        y: Math.min(0, dial.targetY - 50)
        width: dial.centreX - x + 55
        height: dial.centreY - y + 55
        opacity: dial.smooth(.67, .98) * (1 - dial.smooth(1.3, 1.69))
        onPaint: {
            const c = getContext("2d")
            if (!c) return
            c.clearRect(0, 0, width, height)
            const x0 = dial.flightX(dial.travel) - x, y0 = dial.flightY(dial.travel) - y
            for (let k = -6; k <= 6; ++k) {
                c.beginPath()
                c.moveTo(x0, y0)
                let px = x0, py = y0
                for (let j = 1; j <= 28; ++j) {
                    const q = j / 28, v = Math.sin(q * Math.PI)
                    const u = Math.max(0, Math.min(1, (time - .45 * q - .59) / 1.03))
                    const t = u * u * (3 - 2 * u)
                    px = dial.flightX(t) - x + k * 1.3 * v
                    py = dial.flightY(t) - y + (-3.6 * k + 13 * Math.sin(q * 2 * Math.PI + k * .12)) * v
                    c.lineTo(px, py)
                }
                if (Math.abs(px - x0) + Math.abs(py - y0) < 1) continue
                const gradient = c.createLinearGradient(x0, y0, px, py)
                gradient.addColorStop(0, k < 0 ? "rgba(221,166,255,0.32)" : "rgba(255,198,236,0.24)")
                gradient.addColorStop(1, "rgba(221,166,255,0)")
                c.strokeStyle = gradient
                c.lineWidth = k === 0 ? 4 : 1.1
                c.stroke()
            }
        }
    }

    Image {
        objectName: "signatureBadge"
        readonly property real press: dial.smooth(.06, .22) - dial.smooth(.22, .52)
        width: 248 - 24.8 * dial.arrival + 5 * press - 107 * dial.smooth(.25, .86) -
               (141 - dial.targetSize) * dial.travel
        height: width
        x: dial.flightX(dial.travel) - .493 * width
        y: dial.flightY(dial.travel) - .510 * height
        source: "assets/badge.png"
        opacity: 1 - dial.smooth(1.67, 1.81)
        smooth: true
        mipmap: true
    }
}
