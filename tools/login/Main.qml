import QtQuick
import QtQuick.Controls.Basic as Controls
import QtQuick.Shapes
import org.kde.plasma.private.keyboardindicator as Indicators
import org.kde.plasma.workspace.keyboardlayout as Keyboards

Rectangle {
    id: root
    width: 1600
    height: 1000
    color: "#120b1d"

    property bool busy: false
    property bool accepted: false
    property bool initialized: false
    readonly property bool locked: busy || accepted
    property string errorMessage: ""
    property int submittedDots: 0
    property date now: new Date()
    property real elapsed: 0
    property real departure: 0
    readonly property string typeface: "IBM Plex Sans"
    property var accounts: []
    property bool updatingAccounts: false
    readonly property var selectedUser: accounts[account.currentIndex]
    readonly property bool manual: !selectedUser?.login
    readonly property bool needsPassword: manual || selectedUser.requiresPassword
    readonly property bool sessionAvailable: session.currentIndex >= 0 && session.currentIndex < session.count
    readonly property string loginName: manual ? username.text.trim() : selectedUser.login
    readonly property bool canLogin: !locked && !updatingAccounts && sessionAvailable && loginName.length > 0
        && !(manual && username.inputMethodComposing) && !(needsPassword && password.inputMethodComposing)

    function initialIndex(model) {
        return model.count === 0 ? -1 : (model.lastIndex >= 0 && model.lastIndex < model.count ? model.lastIndex : 0)
    }

    function focusEntry() {
        if (locked) return
        const target = manual && !loginName ? username : needsPassword ? password : submit
        target.forceActiveFocus(Qt.TabFocusReason)
    }

    function clearEntry(entry) {
        if (entry.inputMethodComposing && entry.activeFocus) Qt.inputMethod.reset()
        // TextInput.clear() is undoable. A text assignment also discards edit history.
        // Uncommitted input can remain on screen even when length is zero.
        if (!entry.length && (entry.inputMethodComposing || entry.canUndo || entry.canRedo)) entry.text = " "
        entry.text = ""
    }

    function resetPassword() {
        reveal.held = false
        clearEntry(password)
    }

    function changeAccount(index) {
        root.resetPassword()
        clearEntry(username)
        errorMessage = ""
        account.currentIndex = index
        Qt.callLater(focusEntry)
    }

    function queueAccounts() {
        if (!initialized || updatingAccounts) return
        // Ignore submissions while the model and its delegates are settling.
        updatingAccounts = true
        Qt.callLater(refreshAccounts)
    }

    function refreshAccounts() {
        const prior = selectedUser
        const resumeEntry = password.activeFocus || account.activeFocus || account.popup.visible
        if (account.popup.visible) account.popup.close()
        const rows = []
        for (let i = 0; i < users.count; ++i) {
            const user = users.objectAt(i)
            rows.push({login: user.login, label: user.label, requiresPassword: user.requiresPassword})
        }
        rows.push({login: "", label: qsTr("Other user…"), requiresPassword: true})
        // Follow the account through row changes. If it disappeared or its
        // authentication changed, never transfer its password to a replacement.
        const selected = manual ? rows.length - 1
            : rows.findIndex(u => u.login === prior.login && u.requiresPassword === prior.requiresPassword)
        accounts = rows
        if (selected < 0) changeAccount(rows.length - 1)
        else {
            account.currentIndex = selected
            if (resumeEntry) Qt.callLater(focusEntry)
        }
        updatingAccounts = false
    }

    function signIn() {
        if (!canLogin) return
        errorMessage = ""
        submittedDots = needsPassword ? Math.min(11, password.length) : 0
        busy = true
        Qt.inputMethod.hide()
        try {
            // Hand off directly to SDDM. Never keep a second copy of the secret.
            sddm.login(loginName, needsPassword ? password.text : "", session.currentIndex)
        } catch (e) {
            failed()
        } finally {
            root.resetPassword()
        }
    }

    function failed() {
        root.resetPassword()
        submittedDots = 0
        accepted = false
        departure = 0
        busy = false
        errorMessage = qsTr("Sign-in failed. Please try again.")
        Qt.callLater(focusEntry)
    }

    Connections {
        target: sddm
        function onLoginFailed() { root.failed() }
        function onLoginSucceeded() {
            root.accepted = true
            root.busy = false
            root.resetPassword()
            root.errorMessage = ""
        }
    }

    Connections {
        target: sessionModel
        // Two session files can share the same display name and index.
        function onDataChanged() { session.resetForChange() }
        function onRowsMoved() { session.resetForChange() }
        function onModelReset() { session.resetForChange() }
        function onLayoutChanged() { session.resetForChange() }
    }

    // Another display can take focus without hiding this window.
    Window.onActiveChanged: {
        if (!root.Window.active && password && reveal) root.resetPassword()
    }
    Window.onVisibilityChanged: {
        if (password && reveal && (root.Window.visibility === Window.Hidden || root.Window.visibility === Window.Minimized))
            root.resetPassword()
    }

    Indicators.KeyState { id: caps; key: Qt.Key_CapsLock }
    Timer { interval: 1000; repeat: true; running: !root.accepted; onTriggered: root.now = new Date() }

    // The extra row supports hidden accounts and machines with no enumerated users.
    Instantiator {
        id: users
        model: userModel
        delegate: QtObject {
            readonly property int row: index
            readonly property string login: model.name
            readonly property string label: model.realName || model.name
            readonly property bool requiresPassword: model.needsPassword !== false
            onRowChanged: root.queueAccounts()
            onLoginChanged: root.queueAccounts()
            onLabelChanged: root.queueAccounts()
            onRequiresPasswordChanged: root.queueAccounts()
        }
        onObjectAdded: root.queueAccounts()
        onObjectRemoved: root.queueAccounts()
    }
    Component.onCompleted: {
        refreshAccounts()
        session.currentIndex = initialIndex(sessionModel)
        account.currentIndex = userModel.count === 0 || (!userModel.containsAllUsers && userModel.lastIndex < 0)
                ? accounts.length - 1 : initialIndex(userModel)
        if (manual) username.text = userModel.lastUser || ""
        initialized = true
        Qt.callLater(focusEntry)
    }

    // Arrival never gates input. Only a positive SDDM response starts the exit.
    function arrive(delay, end) {
        const t = Math.min(1, Math.max(0, (elapsed - delay) / (end - delay)))
        return 1 - Math.pow(1 - t, 3)
    }
    NumberAnimation on elapsed { from: 0; to: 1340; duration: 1340 }
    SequentialAnimation {
        running: root.accepted
        PauseAnimation { duration: 200 }
        NumberAnimation { target: root; property: "departure"; to: 1; duration: 430; easing.type: Easing.InOutQuad }
        ScriptAction { script: root.submittedDots = 0 }
    }

    component Label: Text {
        font.family: root.typeface
        font.pixelSize: 21
        font.hintingPreference: Font.PreferNoHinting
        textFormat: Text.PlainText
        verticalAlignment: Text.AlignVCenter
        horizontalAlignment: Text.AlignHCenter
        elide: Text.ElideRight
        color: "#fff7ff"
    }

    component Action: Controls.Button {
        id: action
        property url symbol
        property int symbolSize: 40
        width: 56
        height: 56
        padding: 0
        hoverEnabled: true
        focusPolicy: Qt.StrongFocus
        Accessible.name: text
        opacity: enabled || root.locked ? 1 : 0.36
        background: Rectangle {
            radius: height / 2
            color: action.down ? "#40e1bcff" : action.hovered || action.visualFocus ? "#23e1bcff" : "transparent"
            border.color: action.visualFocus ? "#f3dcff" : "transparent"
            border.width: 2
        }
        contentItem: Item {
            Image {
                anchors.centerIn: parent
                width: action.symbolSize; height: width
                source: action.symbol
                smooth: true
                scale: action.down ? 0.90 : 1
                Behavior on scale { NumberAnimation { duration: 100 } }
            }
        }
        Controls.ToolTip.text: text
        Controls.ToolTip.visible: (hovered || visualFocus) && enabled && !down
        Controls.ToolTip.delay: 550
        Keys.onReturnPressed: click()
        Keys.onEnterPressed: click()
    }

    component Selector: Controls.ComboBox {
        id: control
        property string caption
        property bool large: false
        readonly property bool engaged: visualFocus || hovered || popup.visible
        height: 56
        hoverEnabled: true
        focusPolicy: Qt.StrongFocus
        padding: 0
        Accessible.name: caption + "  " + currentText
        font.family: root.typeface
        font.weight: Font.Medium
        font.pixelSize: large ? 38 : 20
        font.letterSpacing: large ? -0.32 : 0.55
        font.hintingPreference: Font.PreferNoHinting
        background: Rectangle {
            color: control.engaged ? "#18e7c8ff" : "transparent"
            radius: height / 2
            border.color: control.visualFocus ? "#f3dcff" : "transparent"
            border.width: 2
        }
        indicator: null
        contentItem: Label {
            text: control.displayText
            font: control.font
            leftPadding: control.width < 70 ? 2 : 22
            rightPadding: leftPadding
            Label {
                x: parent.width - width - 10
                anchors.verticalCenter: parent.verticalCenter
                color: "#e8ceff"
                text: "⌄"
                font.pixelSize: 19
                visible: control.width >= 70 && (control.engaged || (control.large && control.count > 2))
            }
        }
        delegate: Controls.ItemDelegate {
            id: choice
            required property int index
            width: ListView.view.width
            height: 49
            text: control.textAt(index)
            highlighted: control.highlightedIndex === index
            contentItem: Label {
                text: choice.text
                horizontalAlignment: Text.AlignLeft
            }
            background: Rectangle {
                color: choice.highlighted ? "#533467" : "transparent"
                radius: 12
            }
        }
        popup: Controls.Popup {
            width: Math.max(control.width, 330)
            height: Math.min(325, choices.contentHeight + 16)
            padding: 8
            x: control.large ? (control.width - width) / 2 : 0
            y: -height - 5
            scale: design.scale
            transformOrigin: Item.TopLeft
            background: Rectangle {
                color: "#fa21122f"; radius: 18
                border.width: 1; border.color: "#aa89c3"
            }
            contentItem: ListView {
                id: choices
                clip: true
                model: control.delegateModel
                currentIndex: control.highlightedIndex
                highlightMoveDuration: 0
                boundsBehavior: Flickable.StopAtBounds
                Controls.ScrollIndicator.vertical: Controls.ScrollIndicator {}
            }
        }
    }

    Image {
        anchors.fill: parent
        source: "assets/backdrop.png"
        fillMode: Image.PreserveAspectCrop
    }

    Item {
        id: design
        width: 1600; height: 1000
        anchors.centerIn: parent
        scale: Math.min(root.width / width, root.height / height)
        Dial {
            anchors.fill: parent
            busy: root.busy
            accepted: root.accepted
            span: Math.max(1600, root.width / Math.max(0.01, design.scale))
        }

        Item {
            id: timeBlock
            readonly property real intro: root.arrive(60, 930)
            y: 18 * (1 - intro) - 23 * root.departure
            width: parent.width; height: 234
            opacity: 1 - root.departure
            Accessible.role: Accessible.StaticText
            Accessible.name: Qt.formatTime(root.now, "HH:mm") + "  " + calendar.text

            // Measure the ink of each digit pair so the raised colon stays optically centered.
            TextMetrics { id: hourMetrics; font: hours.font; text: hours.text }
            TextMetrics { id: minuteMetrics; font: minutes.font; text: minutes.text }
            Shape {
                id: clockFace
                anchors.fill: parent
                opacity: timeBlock.intro
                readonly property rect h: hourMetrics.tightBoundingRect
                readonly property rect m: minuteMetrics.tightBoundingRect
                readonly property real mid: 800 + (h.width - m.width) / 2
                ShapePath {
                    strokeWidth: -1
                    fillGradient: LinearGradient {
                        x1: 0; y1: 76; x2: 0; y2: 167
                        GradientStop { position: 0; color: "#fffbff" }
                        GradientStop { position: 1; color: "#e9d7ff" }
                    }
                    PathText {
                        id: hours
                        text: Qt.formatTime(root.now, "HH")
                        font.family: "Space Grotesk"
                        font.weight: Font.Light
                        font.pixelSize: 131
                        font.letterSpacing: -1.4
                        font.hintingPreference: Font.PreferNoHinting
                        x: clockFace.mid - 18 - clockFace.h.width - clockFace.h.x
                        y: 117 - clockFace.h.height / 2
                    }
                    PathText {
                        id: minutes
                        text: Qt.formatTime(root.now, "mm")
                        font: hours.font
                        x: clockFace.mid + 18 - clockFace.m.x
                        y: 117 - clockFace.m.height / 2
                    }
                    PathAngleArc { centerX: clockFace.mid; centerY: 98; radiusX: 6.2; radiusY: 6.2; sweepAngle: 360 }
                    PathAngleArc { centerX: clockFace.mid; centerY: 136; radiusX: 6.2; radiusY: 6.2; sweepAngle: 360 }
                }
            }
            Label {
                id: calendar
                width: parent.width; height: 52; y: 171
                text: Qt.formatDate(root.now, "dddd d MMMM")
                font.pixelSize: 27; font.letterSpacing: 0.18
                color: "#eadbf5"
                opacity: root.arrive(210, 1030)
            }
        }

        Item {
            id: form
            readonly property real intro: root.arrive(360, 1240)
            width: parent.width; height: 905
            y: 16 * (1 - intro) + 14 * root.departure - keyboardOffset
            readonly property real keyboardOffset: Qt.inputMethod.visible
                    ? Math.max(0, (Qt.inputMethod.keyboardRectangle.height - (root.height - 1000 * design.scale) / 2) / design.scale - 105)
                    : 0
            opacity: 1 - root.departure
            enabled: !root.locked
            Selector {
                id: account
                objectName: "account"
                large: true
                caption: qsTr("Choose account")
                x: 800 - width / 2; y: 699
                width: Math.max(175, Math.min(550, accountMetrics.advanceWidth + 67))
                TextMetrics { id: accountMetrics; text: account.currentText; font: account.font }
                opacity: form.intro
                model: root.accounts
                textRole: "label"
                visible: !root.manual
                onActivated: index => root.changeAccount(index)
            }
            Controls.TextField {
                id: username
                objectName: "username"
                visible: root.manual
                x: 606; y: 700; width: userBack.visible ? 334 : 388; height: 54
                opacity: form.intro
                horizontalAlignment: TextInput.AlignHCenter
                color: "#fff7ff"
                font.family: root.typeface
                font.pixelSize: 26
                placeholderText: qsTr("Username")
                placeholderTextColor: "#d7c5e5"
                Accessible.name: placeholderText
                inputMethodHints: Qt.ImhNoAutoUppercase | Qt.ImhNoPredictiveText
                background: Rectangle {
                    radius: height / 2; color: "#80130c20"
                    border.color: username.activeFocus ? "#efdcff" : "#906aa8"
                    border.width: username.activeFocus ? 2 : 1
                }
                onAccepted: if (root.loginName && !inputMethodComposing) password.forceActiveFocus()
                onTextEdited: { root.resetPassword(); root.errorMessage = "" }
                Keys.onEscapePressed: if (userBack.visible) userBack.click()
            }
            Action {
                id: userBack
                objectName: "userBack"
                x: 938; y: 699
                text: qsTr("Back to accounts")
                visible: root.manual && root.accounts.length > 1
                opacity: form.intro
                contentItem: Label { text: "×"; font.pixelSize: 32 }
                onClicked: root.changeAccount(root.initialIndex(userModel))
            }

            Item {
                id: field
                x: 580; y: 742; width: 440; height: 112
                opacity: root.arrive(470, 1340)
                readonly property bool filled: password.length > 0 || root.submittedDots > 0
                Image { anchors.fill: parent; source: "assets/field.png" }
                Rectangle {
                    x: 25; y: 23; width: 390; height: 66; radius: 33
                    antialiasing: true
                    color: "transparent"
                    border.color: root.errorMessage ? "#f5a5b7" : "#eaceff"
                    border.width: 1.5
                    opacity: root.errorMessage ? 0.95 : field.filled ? 0.45 : 0
                    Behavior on opacity { NumberAnimation { duration: 170 } }
                }
                Image {
                    source: "assets/highlight.png"
                    width: field.filled ? 304 : 8; height: 4
                    anchors.horizontalCenter: parent.horizontalCenter
                    y: 86
                    opacity: field.filled ? 1 : 0
                    Behavior on width { NumberAnimation { duration: 275; easing.type: Easing.OutCubic } }
                    Behavior on opacity { NumberAnimation { duration: 160 } }
                }
                Image { source: "assets/lock.png"; width: 36; height: 36; x: 45; y: 38 }
                Label {
                    text: root.needsPassword ? qsTr("Password") : qsTr("Sign in")
                    x: 93; y: 30; width: 195; height: 50
                    font.pixelSize: 23
                    color: "#c9b6d8"
                    horizontalAlignment: Text.AlignLeft
                    visible: !field.filled && !password.inputMethodComposing
                }
                TextInput {
                    id: password
                    objectName: "password"
                    x: 91; y: 29; width: 200; height: 52
                    visible: root.needsPassword && !root.locked
                    // Qt can draw IME preedit in clear text even in Password mode.
                    // Keep keyboard focus and composition while showing dots instead.
                    readonly property bool hidePreedit: inputMethodComposing && !reveal.showing
                    opacity: hidePreedit ? 0 : 1
                    focus: true
                    clip: true
                    autoScroll: true
                    activeFocusOnTab: true
                    verticalAlignment: TextInput.AlignVCenter
                    color: "#fff6ff"
                    selectionColor: "#8053ac"
                    font.family: root.typeface
                    font.pixelSize: reveal.showing ? 23 : 14
                    font.letterSpacing: reveal.showing ? 0 : 5.8
                    font.hintingPreference: Font.PreferNoHinting
                    echoMode: reveal.showing ? TextInput.Normal : TextInput.Password
                    passwordCharacter: "●"
                    passwordMaskDelay: 0
                    cursorDelegate: Item {
                        width: 2
                        visible: password.activeFocus
                        Rectangle {
                            anchors.centerIn: parent
                            width: 1.9; height: 22; radius: 0.9
                            color: "#f6dfff"
                            SequentialAnimation on opacity {
                                running: password.activeFocus
                                loops: Animation.Infinite
                                NumberAnimation { to: 0.10; duration: 550; easing.type: Easing.InOutQuad }
                                NumberAnimation { to: 1; duration: 550; easing.type: Easing.InOutQuad }
                            }
                        }
                    }
                    inputMethodHints: Qt.ImhHiddenText | Qt.ImhSensitiveData | Qt.ImhNoPredictiveText | Qt.ImhNoAutoUppercase
                    selectByMouse: !reveal.showing
                    Accessible.name: qsTr("Password")
                    onTextEdited: root.errorMessage = ""
                    onAccepted: root.signIn()
                    Keys.onEscapePressed: { root.resetPassword(); root.errorMessage = "" }
                    Keys.onShortcutOverride: event => {
                        if (event.matches(StandardKey.Copy) || event.matches(StandardKey.Cut)) event.accepted = true
                    }
                    Keys.onPressed: event => {
                        if (event.matches(StandardKey.Copy) || event.matches(StandardKey.Cut)) event.accepted = true
                    }
                }
                Label {
                    objectName: "passwordDots"
                    visible: root.locked || (password.visible && password.hidePreedit)
                    x: password.x; y: password.y; width: password.width; height: password.height
                    font.pixelSize: 14
                    font.letterSpacing: 5.8
                    horizontalAlignment: Text.AlignLeft
                    color: "#fff6ff"
                    text: "●".repeat(root.locked ? root.submittedDots : Math.min(11, password.length + 1))
                }
                Action {
                    id: reveal
                    objectName: "reveal"
                    x: 296; y: 30; width: 52; height: 52
                    visible: root.needsPassword
                    text: qsTr("Hold to show password")
                    symbol: "assets/eye.png"
                    symbolSize: 36
                    property bool held: false
                    readonly property bool showing: held && pressed && root.Window.active && !root.locked
                    onPressed: { password.deselect(); held = true }
                    onReleased: { held = false; root.focusEntry() }
                    onCanceled: {
                        held = false
                        if (root.Window.active) root.focusEntry()
                    }
                }
                Action {
                    id: submit
                    objectName: "submit"
                    x: 353; y: 28
                    text: root.busy ? qsTr("Signing in") : root.accepted ? qsTr("Signed in") : qsTr("Sign in")
                    enabled: root.canLogin
                    opacity: root.locked || enabled ? 1 : 0.45
                    onClicked: root.signIn()
                    contentItem: Item {
                        id: disc
                        property real pulse: 1
                        scale: (submit.down ? 0.88 : submit.hovered && submit.enabled ? 1.04 : 1) * pulse
                        Behavior on scale { NumberAnimation { duration: 85; easing.type: Easing.OutCubic } }
                        SequentialAnimation {
                            running: root.busy
                            NumberAnimation { target: disc; property: "pulse"; to: 0.88; duration: 55 }
                            NumberAnimation { target: disc; property: "pulse"; to: 1; duration: 105 }
                            onStopped: disc.pulse = 1
                        }
                        SequentialAnimation {
                            running: root.accepted
                            NumberAnimation { target: disc; property: "pulse"; to: 1.06; duration: 100 }
                            NumberAnimation { target: disc; property: "pulse"; to: 1; duration: 120 }
                        }
                        Image { anchors.centerIn: parent; width: 52; height: 52; source: "assets/submit.png" }
                        Rectangle {
                            anchors.centerIn: parent; width: 50; height: 50; radius: 25
                            color: "#fffdf2"
                            opacity: root.accepted ? 0.89 : 0
                            Behavior on opacity { NumberAnimation { duration: 140 } }
                        }
                        Image {
                            anchors.centerIn: parent; width: 32; height: 32
                            source: root.accepted ? "assets/check.png" : "assets/arrow.png"
                            visible: !root.busy
                        }
                        Shape {
                            width: 24; height: 24; anchors.centerIn: parent
                            visible: root.busy
                            RotationAnimator on rotation { from: 0; to: 360; duration: 890; running: root.busy; loops: Animation.Infinite }
                            ShapePath {
                                fillColor: "transparent"; strokeColor: "#30193d"; strokeWidth: 2.64; capStyle: ShapePath.RoundCap
                                PathAngleArc { centerX: 12; centerY: 12; radiusX: 10; radiusY: 10; startAngle: -90; sweepAngle: 228 }
                            }
                        }
                    }
                }
            }
            Label {
                id: notice
                objectName: "notice"
                x: 500; y: 847; width: 600; height: 43
                opacity: root.arrive(470, 1340)
                color: root.errorMessage || !root.sessionAvailable ? "#ffc4d1" : "#ecd8ff"
                text: !root.sessionAvailable ? qsTr("No desktop session is available.")
                    : caps.locked && root.needsPassword
                        ? (root.errorMessage ? qsTr("Sign-in failed. Caps Lock is on.") : qsTr("Caps Lock is on"))
                        : root.errorMessage
                Accessible.role: Accessible.AlertMessage
                Accessible.name: text
            }
        }

        Item {
            id: footer
            width: parent.width; height: 110; y: 887
            opacity: root.arrive(410, 1210) * (1 - root.departure)
            enabled: !root.locked

            Action {
                id: keyboardButton
                objectName: "keyboardButton"
                x: 43; y: 27; width: 48
                text: qsTr("On-screen keyboard")
                symbol: "assets/keyboard.png"
                focusPolicy: Qt.TabFocus
                enabled: !Qt.platform.pluginName.includes("wayland") || Keyboards.KWinVirtualKeyboard.available
                onClicked: {
                    if (!username.activeFocus) root.focusEntry()
                    if (Qt.inputMethod.visible) {
                        Qt.inputMethod.hide()
                    } else {
                        if (Qt.platform.pluginName.includes("wayland") && Keyboards.KWinVirtualKeyboard.available)
                            Keyboards.KWinVirtualKeyboard.active = true
                        Qt.inputMethod.show()
                    }
                }
            }
            Selector {
                id: layout
                objectName: "layout"
                x: 91; y: 27; width: Math.max(40, layoutMetrics.advanceWidth + 8)
                TextMetrics { id: layoutMetrics; font: layout.font; text: layout.displayText }
                caption: qsTr("Keyboard layout")
                model: keyboard.layouts
                textRole: "longName"
                currentIndex: keyboard.currentLayout
                displayText: (keyboard.layouts[currentIndex]?.shortName ?? "").toUpperCase()
                visible: count > 0
                enabled: count > 1
                onActivated: index => {
                    keyboard.currentLayout = index
                    root.focusEntry()
                }
            }
            Selector {
                id: session
                objectName: "session"
                x: layout.visible ? layout.x + layout.width + 8 : 111; y: 27; width: Math.min(360, sessionMetrics.advanceWidth + 60)
                TextMetrics { id: sessionMetrics; text: session.currentText; font: session.font }
                caption: qsTr("Desktop session")
                model: sessionModel
                visible: count > 1
                textRole: "name"
                function resetForChange() {
                    if (!root.initialized) return
                    root.resetPassword()
                    if (activeFocus || popup.visible) {
                        popup.close()
                        Qt.callLater(root.focusEntry)
                    }
                }
                onCountChanged: {
                    // Removing a session can change the destination without
                    // changing the index, and hide the selector entirely.
                    resetForChange()
                    if (currentIndex >= 0 && currentIndex < count) return
                    currentIndex = count > 0 ? 0 : -1
                }
                onActivated: { root.resetPassword(); root.focusEntry() }
            }
            Action {
                objectName: "sleep"
                x: 1376; y: 27
                text: qsTr("Sleep")
                enabled: sddm.canSuspend
                symbol: "assets/sleep.png"
                onClicked: {
                    root.resetPassword()
                    // Give the next keypress back to the entry, even if suspend is declined.
                    root.focusEntry()
                    sddm.suspend()
                }
            }
            Action {
                objectName: "restart"
                x: 1444; y: 27
                text: qsTr("Restart")
                enabled: sddm.canReboot
                symbol: "assets/restart.png"
                onClicked: power.ask(true)
            }
            Action {
                objectName: "powerOff"
                x: 1512; y: 27
                text: qsTr("Shut down")
                enabled: sddm.canPowerOff
                symbol: "assets/power.png"
                onClicked: power.ask(false)
            }
        }
    }
    Controls.Popup {
        id: power
        objectName: "power"
        property bool restart: false
        function ask(reboot) {
            restart = reboot
            open()
        }
        width: 470; height: 187
        scale: design.scale
        // Keep the scaled bounds centered even if the output changes while open.
        transformOrigin: Item.TopLeft
        x: (root.width - width * scale) / 2
        y: (root.height - height * scale) / 2
        modal: true
        focus: true
        onOpened: cancelButton.forceActiveFocus(Qt.TabFocusReason)
        onClosed: root.focusEntry()
        background: Rectangle {
            color: "#fc241532"; radius: 25; border.color: "#ae8ac9"
        }
        contentItem: Item {
            Label {
                width: parent.width; height: 80
                text: power.restart ? qsTr("Restart this computer?") : qsTr("Shut down this computer?")
                font.pixelSize: 25
            }
            Row {
                y: 95; spacing: 12
                anchors.horizontalCenter: parent.horizontalCenter
                Action {
                    id: cancelButton
                    objectName: "cancel"
                    text: qsTr("Cancel")
                    width: 180
                    contentItem: Label { text: cancelButton.text }
                    onClicked: power.close()
                }
                Action {
                    id: confirmButton
                    objectName: "confirm"
                    text: power.restart ? qsTr("Restart") : qsTr("Shut down")
                    width: 180
                    enabled: !root.locked && (power.restart ? sddm.canReboot : sddm.canPowerOff)
                    contentItem: Label { text: confirmButton.text; color: "#ffc8d4" }
                    onClicked: {
                        power.close()
                        root.resetPassword()
                        if (power.restart) sddm.reboot()
                        else sddm.powerOff()
                    }
                }
            }
        }
    }
}
