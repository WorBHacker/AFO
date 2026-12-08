import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Shapes

// The seek line of a video and of a piece of sound (Design.md, Д10.6; the user's example, a progress bar that
// «squeezes when it's paused»): the part played in the accent while it plays, in text_soft while it stands; at its
// head a small bend - paused, a wave rises there, squeezes and springs back into a small bend that stays while it
// stands; played again, the bend opens into a gentle wave that rides with the head and smooths out. Dragged, the head
// is squeezed; let go, it springs back. Less motion: no wave, only the colour. Drawn by the processor as well: a
// Shape, a piece the line's height.
Slider {
    id: seek
    property bool going: false  // its player plays
    readonly property color ink: going ? Theme.p.accent : Theme.p.text_soft
    property color shownInk: ink
    Behavior on shownInk { ColorAnimation { duration: Theme.move.normal } }
    // the bend at the head: how high (points) and how wide; a spring each, so it rises, squeezes and bounces
    property real bendHeight: Theme.still ? 0 : pressed ? 4 : going ? 0 : 3
    property real bendWidth: pressed ? 6 : going ? 24 : 12
    Behavior on bendHeight {
        enabled: !Theme.still
        SpringAnimation { spring: Theme.spring.bouncy.spring; damping: Theme.spring.bouncy.damping; epsilon: 0.05 }
    }
    Behavior on bendWidth {
        enabled: !Theme.still
        SpringAnimation { spring: Theme.spring.soft.spring; damping: Theme.spring.soft.damping; epsilon: 0.05 }
    }
    readonly property real head: leftPadding + visualPosition * availableWidth
    hoverEnabled: true
    implicitHeight: 24

    background: Item {
        id: groove
        x: seek.leftPadding
        y: seek.topPadding + (seek.availableHeight - height) / 2
        width: seek.availableWidth
        height: 16
        readonly property real at: seek.visualPosition * width  // the head, in the line's own room
        readonly property real middle: height / 2
        Rectangle {  // what is still to play
            objectName: "seekRest"
            x: parent.at
            y: parent.middle - height / 2
            width: Math.max(0, parent.width - parent.at)
            height: 2
            radius: height / 2
            color: Theme.p.hairline_strong
        }
        Shape {  // what has played, its bend at the head
            id: played
            objectName: "seekPlayed"
            anchors.fill: parent
            readonly property real wide: Math.min(seek.bendWidth, parent.at)
            ShapePath {
                strokeColor: seek.shownInk
                strokeWidth: 2
                capStyle: ShapePath.RoundCap
                fillColor: "transparent"
                startX: 1
                startY: groove.middle
                PathLine { x: Math.max(1, groove.at - played.wide); y: groove.middle }
                PathCubic {
                    x: Math.max(1, groove.at)
                    y: groove.middle
                    control1X: groove.at - played.wide * 0.75
                    control1Y: groove.middle - seek.bendHeight * 2
                    control2X: groove.at - played.wide * 0.25
                    control2Y: groove.middle - seek.bendHeight * 2
                }
            }
        }
    }
    handle: Rectangle {  // the head: a small round mark, larger under the mouse or held
        x: seek.head - width / 2
        y: seek.topPadding + (seek.availableHeight - height) / 2
        width: seek.pressed || seek.hovered ? 10 : 6
        height: width
        radius: width / 2
        color: seek.shownInk
        Behavior on width { NumberAnimation { duration: Theme.move.fast } }
    }
}
