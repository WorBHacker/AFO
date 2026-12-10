import QtQuick
import QtQuick.Controls.Basic

// The window's slider (Design.md, Д15.7): a thin track, the part before the knob in the accent, and a knob of glass
// (Bead.qml) - a capsule, a little longer while it is held; under the mouse its rim is brighter. One look for every
// slider of the window: «Прозрачность стекла», a film's levels, a video's moment, the sound's loudness (they were the
// style's own grey ones but the first). A player's seek line is its own thing (SeekLine.qml).
Slider {
    id: slider
    implicitWidth: 160
    implicitHeight: 28
    hoverEnabled: true
    opacity: enabled ? 1 : 0.45
    background: Item {
        x: slider.leftPadding
        y: slider.topPadding + (slider.availableHeight - height) / 2
        width: slider.availableWidth
        height: 4
        Rectangle {
            anchors.fill: parent
            radius: height / 2
            color: Theme.p.hairline_strong
        }
        Rectangle {
            objectName: "sliderDone"
            width: slider.visualPosition * parent.width
            height: parent.height
            radius: height / 2
            color: Theme.p.accent_fill
        }
    }
    handle: Bead {
        objectName: "sliderKnob"
        x: slider.leftPadding + slider.visualPosition * (slider.availableWidth - width)
        y: slider.topPadding + (slider.availableHeight - height) / 2
        width: slider.pressed ? 26 : 22
        height: 16
        fill: Theme.dark ? Theme.p.text_soft : Theme.p.segment_on
        low: Qt.darker(fill, 1.12)
        edge: Theme.p.hairline_strong
        lit: slider.hovered || slider.pressed
        Behavior on width { enabled: !Theme.still; NumberAnimation { duration: Theme.move.fast } }
    }
}
