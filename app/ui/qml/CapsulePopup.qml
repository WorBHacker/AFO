import QtQuick
import QtQuick.Controls.Basic

// What stands under the title bar's capsule (Design.md, Д3.5: what is asked of the person, in one place): the capsule's
// list (ActivityPopup), who waits for an answer (WaitingPopup), the question about a new program (NewProgramPopup) -
// one width, under the capsule's middle, just below the title bar, not over it. Its place is worked out as it opens and
// again when the capsule moves (a sidebar dragged, the window resized): a question stays open a long time. With no
// capsule (the first moment), at the top in the middle.
// On a Mac with Liquid Glass (Д15.18) a list that a press outside closes is drawn in the menus' picture over the
// window's own (mac_layer.py), on a plate of macOS's glass under the side panel's tint. That picture covers the
// window while it is shown, so the question that stays until answered (the new program's) keeps its place here, in
// the window's own picture on its own glass.
Popup {
    id: popup
    property Item anchor: null
    readonly property bool onGlass: MacGlass.menus !== null && parent === MacGlass.menus

    function place() {
        const room = popup.parent
        if (!room)
            return
        if (!anchor) {
            x = Math.round((room.width - width) / 2)
            y = 60
            return
        }
        // a Mac's pictures lie point over point: the capsule's place in its own picture is its place in the menus'
        const p = onGlass ? anchor.mapToItem(null, anchor.width / 2, anchor.height)
                          : anchor.mapToItem(room, anchor.width / 2, anchor.height)
        x = Math.round(Math.max(16, Math.min(p.x - width / 2, room.width - width - 16)))
        y = Math.round(p.y + 14)
    }
    onAboutToShow: {
        place()
        if (onGlass)
            MacGlass.hang(background, background.radius)
    }
    onClosed: if (onGlass) MacGlass.drop(background)
    Connections {  // a press that reached a picture under the menus' all the same (mac_layer.py)
        target: popup.onGlass && popup.visible ? MacGlass : null
        function onPressedBeside() { if (popup.closePolicy & Popup.CloseOnPressOutside) popup.close() }
    }
    Component.onDestruction: if (onGlass && MacGlass) MacGlass.drop(background)
    onWidthChanged: if (visible) place()
    onAnchorChanged: place()
    // once the layout has settled: the capsule moves before the title bar under it does
    Connections {
        target: popup.anchor
        function onXChanged() { Qt.callLater(popup.place) }
        function onWidthChanged() { Qt.callLater(popup.place) }
    }
    Connections {
        target: popup.parent
        function onWidthChanged() { Qt.callLater(popup.place) }
        function onHeightChanged() { Qt.callLater(popup.place) }
    }

    parent: MacGlass.menus && (closePolicy & Popup.CloseOnPressOutside) ? MacGlass.menus : Overlay.overlay
    width: Math.min(460, (parent ? parent.width : 960) - 32)
    // drawn by graphics (Design.md, Д7.2) it grows from 0.96 with a small spring as it fades in, from the capsule
    // above it; the processor - a fade alone (growing, it would draw its words anew each frame)
    transformOrigin: Popup.Top
    enter: Transition {
        NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Theme.move.normal }
        NumberAnimation {
            property: "scale"
            from: Theme.effects ? 0.96 : 1
            to: 1
            duration: Theme.effects ? Theme.move.normal : 0
            easing.type: Easing.OutBack
        }
    }
    exit: Transition { NumberAnimation { property: "opacity"; from: 1; to: 0; duration: Theme.move.fast } }

    background: Rectangle {
        id: ground
        radius: Theme.radius.lg
        color: popup.onGlass ? Qt.alpha(Theme.p.desk_glass, 1 - Theme.glass / 100) : Theme.p.popup
        border.color: Theme.p.hairline_strong
        SoftShadow { visible: !popup.onGlass }  // macOS's glass casts its own
        // drawn by graphics: live glass - the window under it blurred as it changes (Д7.2)
        Loader {
            active: Theme.effects && ground.visible && !popup.onGlass
            anchors.fill: parent
            sourceComponent: LiveGlass {
                radius: ground.radius
                edge: Theme.p.hairline_strong
                scope: ground.parent  // the popup: its content too (Д14)
            }
        }
    }
}
