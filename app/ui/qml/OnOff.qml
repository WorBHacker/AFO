import QtQuick
import QtQuick.Controls.Basic

// The window's one on/off (Design.md, Д0.3а): a track with a knob, its name beside - for a setting, a filter, a tool
// of an agent, a film's sound. `checked` is the owner's state, bound; a click only says `switched(on)` and the owner
// changes the state: a switch that flipped itself would cut that binding, and the program's own change would no
// longer show (the lesson of Segmented after 0.1.15).
// Д15.7 (the user, 2026-12-10: «нужно стеклянная кнопки как у мака и переключатели у нас всё матовая»): the knob is a
// bead of glass (Bead.qml) - a light capsule on the track, its rim lit where graphics draw the window; held down it
// stretches towards the other side, as a drop would.
AbstractButton {
    id: toggle
    signal switched(bool on)
    property real maxWidth: Infinity  // the room there is: past it the name wraps
    implicitWidth: Math.min(Math.ceil(natural.advanceWidth) + 1 + label.x + 6, maxWidth)
    implicitHeight: Math.max(28, label.implicitHeight + 8)
    hoverEnabled: true
    opacity: enabled ? 1 : 0.45
    onClicked: switched(!checked)
    Accessible.role: Accessible.CheckBox
    Accessible.checkable: true
    Accessible.checked: checked
    TextMetrics { id: natural; font: label.font; text: toggle.text }
    background: Rectangle {
        radius: Theme.radius.md
        color: toggle.hovered ? Theme.p.item_hover : "transparent"
    }
    contentItem: Item {
        Rectangle {
            id: track
            objectName: "switchTrack"
            x: 6
            width: 34
            height: 20
            radius: height / 2
            anchors.verticalCenter: parent.verticalCenter
            color: toggle.checked ? Theme.p.accent_fill : Theme.p.hairline_strong
            Behavior on color { ColorAnimation { duration: Theme.move.fast } }
            Bead {
                id: knob
                objectName: "switchKnob"
                width: toggle.down && !Theme.still ? 22 : 18
                height: 16
                y: 2
                x: toggle.checked ? track.width - width - 2 : 2
                fill: toggle.checked ? Theme.p.on_accent : Theme.p.text_soft
                low: Qt.darker(fill, 1.12)
                lit: toggle.hovered
                Behavior on x { NumberAnimation { duration: Theme.move.fast; easing.type: Easing.OutCubic } }
                Behavior on width { NumberAnimation { duration: Theme.move.fast; easing.type: Easing.OutCubic } }
            }
        }
        Text {
            id: label
            x: track.x + track.width + 8
            width: Math.max(0, toggle.width - x - 6)
            anchors.verticalCenter: parent.verticalCenter
            wrapMode: toggle.maxWidth < Infinity ? Text.Wrap : Text.NoWrap
            text: toggle.text
            color: toggle.checked ? Theme.p.text : Theme.p.text_soft
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.md
        }
    }
}
