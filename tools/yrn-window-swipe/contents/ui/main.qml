// Three-finger horizontal touchpad swipes. No global key or pointer grab.
import QtQuick
import org.kde.kwin

Item {
    id: root

    // Keep the same order between successive swipes so the third app remains
    // reachable even as the compositor raises each newly selected window.
    property var cycleIds: []
    property string previous: ""
    Timer {
        id: reset
        interval: 1450
        onTriggered: { root.cycleIds = []; root.previous = "" }
    }

    function eligible(w) {
        if (!w || w.deleted || w.specialWindow || w.popupWindow ||
            w.skipSwitcher || w.skipTaskbar || !w.wantsInput ||
            !(w.normalWindow || w.dialog)) return false
        if (!w.onAllDesktops && w.desktops.indexOf(Workspace.currentDesktop) === -1)
            return false
        return !w.activities.length || w.activities.indexOf(Workspace.currentActivity) !== -1
    }

    function step(direction) {
        // Plasma uses this gesture for horizontal desktop navigation when
        // multiple desktops are configured. Leave that mapping alone.
        if (Workspace.desktops.length !== 1 || Workspace.isEffectActive("overview"))
            return
        const active = Workspace.activeWindow
        if (active && active.lockScreen) return
        const current = active ? String(active.internalId) : ""
        const order = []
        const live = new Map()
        const stack = Workspace.stackingOrder
        for (let i = stack.length - 1; i >= 0; --i) {
            const w = stack[i]
            if (!eligible(w)) continue
            const id = String(w.internalId)
            order.push(id)
            live.set(id, w)
        }
        if (order.length === 0) return
        if (!reset.running || previous !== current ||
            cycleIds.length !== order.length || cycleIds.some(id => !live.has(id)))
            cycleIds = order

        const pos = cycleIds.indexOf(current)
        const i = pos < 0 ? (direction > 0 ? 0 : cycleIds.length - 1)
                          : (pos + direction + cycleIds.length) % cycleIds.length
        const target = live.get(cycleIds[i])
        if (target && target !== active) {
            previous = cycleIds[i]
            reset.restart()
            if (target.minimized) target.minimized = false
            Workspace.activeWindow = target
        }
    }

    SwipeGestureHandler {
        id: leftSwipe
        direction: SwipeGestureHandler.Left
        fingerCount: 3
        deviceType: SwipeGestureHandler.Touchpad
        onActivated: root.step(1)
    }
    SwipeGestureHandler {
        id: rightSwipe
        direction: SwipeGestureHandler.Right
        fingerCount: 3
        deviceType: SwipeGestureHandler.Touchpad
        onActivated: root.step(-1)
    }
}
