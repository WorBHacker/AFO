import QtQuick
import QtQuick.Controls.Basic

// The window's one on/off (Design.md, Д0.3а): a track with a knob, its name beside - for a setting, a filter, a tool
// of an agent, a film's sound. `checked` is the owner's state, bound; a click only says `switched(on)` and the owner
// changes the state: a switch that flipped itself would cut that binding, and the program's own change would no
// longer show (the lesson of Segmented after 0.1.15).
// Д15.8 - a Mac's switch (the user, 2026-12-10: «я сказал все интерактивные кнопки долны быть стклянными», a picture
// of this switch with its dark knob, and «я загрузил json файл чтобы ты мог сделать переключение как в маке» - their
// Scene.json): the knob is a light drop of glass, a capsule wider than tall, the same in both states. Told to go
// over, or held down, it swells past the track's edges and clears - the track's colour shows through it, the
// file's knob goes from whole to 35 % -, runs to the other end a little past it and back, and there draws in and
// fills again; the track's colour flows over meanwhile. Less motion asked - it stands at its end at once.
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
            width: 36
            height: 20
            radius: height / 2
            anchors.verticalCenter: parent.verticalCenter
            color: toggle.checked ? Theme.p.accent_fill : Theme.p.hairline_strong
            Behavior on color { ColorAnimation { duration: Theme.move.normal } }
        }
        Item {
            id: knob
            objectName: "switchKnob"
            readonly property real high: track.height - 4
            readonly property real wide: Math.round(high * 1.25)
            // where it stands along the track: 0 - off, 1 - on; it runs a little past its end and comes back
            property real place: toggle.checked ? 1 : 0
            Behavior on place {
                enabled: !Theme.still
                NumberAnimation { duration: Theme.move.slow; easing.type: Easing.OutBack; easing.overshoot: 0.9 }
            }
            readonly property bool onItsWay: Math.abs(place - (toggle.checked ? 1 : 0)) > 0.02
            // 1 - swollen past the track and clear: on its way, or held down
            property real swell: (toggle.down || onItsWay) && !Theme.still ? 1 : 0
            Behavior on swell { NumberAnimation { duration: Theme.move.fast; easing.type: Easing.OutCubic } }
            width: wide + 6 * swell
            height: high + 6 * swell
            x: track.x + 2 + place * (track.width - 4 - wide) - 3 * swell
            y: track.y + (track.height - height) / 2
            Rectangle {  // its shade on the track, a point lower; none under clear glass
                anchors.fill: parent
                anchors.topMargin: 1
                anchors.bottomMargin: -1
                radius: height / 2
                color: Theme.p.knob_shade
                opacity: 1 - knob.swell
            }
            Bead {
                anchors.fill: parent
                fill: Qt.alpha(Theme.p.knob, 1 - 0.65 * knob.swell)
                low: Qt.alpha(Theme.p.knob_low, 1 - 0.65 * knob.swell)
                edge: Qt.alpha(Theme.p.knob, 0.5 * knob.swell)
                lit: toggle.hovered || knob.swell > 0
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
