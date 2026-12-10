import QtQuick
import QtQuick.Controls.Basic

// What stands under the title bar's capsule (Design.md, Д3.5: what is asked of the person, in one place): the capsule's
// list (ActivityPopup), who waits for an answer (WaitingPopup), the question about a new program (NewProgramPopup) -
// one width, under the capsule's middle, just below the title bar, not over it. Its place is worked out as it opens and
// again when the capsule moves (a sidebar dragged, the window resized): a question stays open a long time. With no
// capsule (the first moment), at the top in the middle.
Popup {
    id: popup
    property Item anchor: null

    function place() {
        const room = popup.parent
        if (!room)
            return
        if (!anchor) {
            x = Math.round((room.width - width) / 2)
            y = 60
            return
        }
        const p = anchor.mapToItem(room, anchor.width / 2, anchor.height)
        x = Math.round(Math.max(16, Math.min(p.x - width / 2, room.width - width - 16)))
        y = Math.round(p.y + 14)
    }
    onAboutToShow: place()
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

    parent: Overlay.overlay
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
        color: Theme.p.popup
        border.color: Theme.p.hairline_strong
        SoftShadow {}
        // drawn by graphics: live glass - the window under it blurred as it changes (Д7.2)
        Loader {
            active: Theme.effects && ground.visible
            anchors.fill: parent
            sourceComponent: LiveGlass {
                radius: ground.radius
                edge: Theme.p.hairline_strong
                words: [popup.contentItem]  // as dense as words need where its content lies (Д13)
                scope: ground.parent  // the popup: its content too (Д14)
            }
        }
    }
}
