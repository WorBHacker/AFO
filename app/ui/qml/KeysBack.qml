import QtQuick
import QtQuick.Controls.Basic

// (problem 313) A popup that takes the keyboard while it is open (a menu, the input's panel: Ч45) gives it back to
// where it was when it opened - an input. Qt gives it back to the window's own chain of focus, and that chain may end
// in an input the window does not show: in the Agent mode, after a menu of its input, the hidden chat's input took
// the words typed next. Given back only when the keys went nowhere seen: a press beside the popup that gave them to
// something of its own - another field, a button - keeps them; so does a choice that opened a sheet of its own.
QtObject {
    id: back
    required property Popup popup
    property Item were: null
    function where() {
        const room = back.popup.parent
        return room && room.Window.window ? room.Window.activeFocusItem : null
    }
    function giveBack() {
        const were = back.were, now = back.where()
        back.were = null
        if (were && were.visible && (!now || !now.visible || now === now.Window.contentItem))
            were.forceActiveFocus()
    }
    readonly property Connections watch: Connections {
        target: back.popup
        function onAboutToShow() { back.were = back.where() }
        function onClosed() { Qt.callLater(back.giveBack) }
    }
}
