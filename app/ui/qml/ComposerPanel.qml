import QtQuick
import QtQuick.Controls.Basic

// The input's less used choices, on frozen glass over it (Design.md, Д4.2, Д4.4: the agent's «Ещё», the chat's
// «Параметры» - the chips stood in two rows under the input): a column of rows, each its name and its control
// (`PanelRow`). It opens above `card` - the input's own card - no taller than the room up to the window's top.
// A press beside it closes it - on the input's own text and buttons too (the user, 2026-12-10: it closed on a press
// outside the whole card only, so within the input nothing but its own chip closed it). That chip lies beside it as
// well: its press closes the panel, and the click that ends that press must not open it again - the chip says
// `pressed()` on its press and `toggle()` on its click.
Popup {
    id: panel
    focus: true  // the keyboard is its own while it is open (Ч45)
    readonly property KeysBack keysBack: KeysBack { popup: panel }  // and goes back to where it was (problem 313)
    property Item card: null
    default property alias rows: column.data
    property real room: 600
    property real wentAt: 0  // when it began to go
    property bool wentByPress: false  // the chip's press now is the very press that sent it away

    function pressed() { wentByPress = Date.now() - wentAt < 80 }
    function toggle() {
        if (opened)
            close()
        else if (!wentByPress)
            open()
        wentByPress = false
    }
    onAboutToHide: wentAt = Date.now()

    parent: card
    x: 0
    y: -height - 8
    width: Math.min(440, card ? card.width : 440)
    height: Math.min(implicitHeight, room)
    padding: 14
    onAboutToShow: room = Math.max(160, card.mapToItem(null, 0, 0).y - 16)
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
    enter: Transition { NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Theme.move.fast } }
    exit: Transition { NumberAnimation { property: "opacity"; from: 1; to: 0; duration: Theme.move.fast } }
    background: Frosted { popup: panel; radius: Theme.radius.lg }

    contentItem: Flickable {
        implicitHeight: column.height
        contentHeight: column.height
        interactive: contentHeight > height
        clip: interactive
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ThinScrollBar {}
        Column {
            id: column
            width: parent.width
            spacing: Theme.gap.md
        }
    }
}
