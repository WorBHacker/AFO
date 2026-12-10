import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Shapes

// The seek line of a video and of a piece of sound (Design.md, Д10.6б; the user's example, a progress bar that
// «squeezes when it's paused», frame by frame): the part played in the accent while it plays, in text_soft while it
// stands. Paused: just behind the head a wave rises - one hump up and one dip down - squeezes in, past where it stays,
// till the line nearly loops over itself, and springs back into a narrow high wave that stands while it is paused.
// Played again: the wave opens wide and low and smooths out. Held by the hand: squeezed. Less motion: no wave, only the
// colour. Drawn by the processor as well: a Shape - by graphics with the curve renderer, its line smoothed.
Slider {
    id: seek
    property bool going: false  // its player plays
    readonly property color ink: going ? Theme.p.accent : Theme.p.text_soft
    property color shownInk: ink
    Behavior on shownInk { ColorAnimation { duration: Theme.move.normal } }
    // the wave behind the head: how high its hump and dip (points) and how wide the two; a spring each - paused, it
    // rises past its height and squeezes past its width (the line all but loops), then springs back; played, it
    // widens and lowers (the width springs out at once, the height comes down softly)
    readonly property real restHeight: 6
    readonly property real restWidth: 14
    property real bendHeight: Theme.still ? 0 : pressed ? restHeight : going ? 0 : restHeight
    property real bendWidth: pressed ? restWidth * 0.4 : going ? restWidth * 3 : restWidth
    Behavior on bendHeight {
        enabled: !Theme.still
        SpringAnimation {
            spring: Theme.spring.bouncy.spring; damping: seek.going ? Theme.spring.soft.damping : Theme.spring.bouncy.damping
            epsilon: 0.05
        }
    }
    Behavior on bendWidth {
        enabled: !Theme.still
        SpringAnimation { spring: Theme.spring.bouncy.spring; damping: Theme.spring.bouncy.damping; epsilon: 0.05 }
    }
    readonly property real head: leftPadding + visualPosition * availableWidth
    hoverEnabled: true
    implicitHeight: 24

    background: Item {
        id: groove
        x: seek.leftPadding
        y: seek.topPadding + (seek.availableHeight - height) / 2
        width: seek.availableWidth
        height: 20  // room for the wave: its hump up and its dip down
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
        Shape {  // what has played, the wave just behind its head: flat, a hump up, a dip down, a short flat to the head
            id: played
            objectName: "seekPlayed"
            anchors.fill: parent
            // drawn by graphics the plain renderer left the wave in steps, as a jag: «не плавная… как будто
            // низко разрешение кривая» (the user, 2026-12-10) - the curve renderer smooths it
            preferredRendererType: Shape.CurveRenderer
            // the room the wave takes, the head's short flat after it; the line too short - the wave shrinks with it
            readonly property real wide: Math.max(1, Math.min(seek.bendWidth, (groove.at - 1) * 0.7))
            readonly property real flat: Math.min(4, Math.max(0, groove.at - 1 - wide))
            readonly property real start: Math.max(1, groove.at - flat - wide)
            readonly property real half: wide / 2
            readonly property real reach: Math.max(0, seek.bendHeight) * 4 / 3  // a cubic's control for that height
            // squeezed narrower than it is high, each half bulges out past its base: the line all but loops
            readonly property real lean: Math.max(0, reach * 0.45 - half * 0.5)
            ShapePath {
                strokeColor: seek.shownInk
                strokeWidth: 2
                capStyle: ShapePath.RoundCap
                joinStyle: ShapePath.RoundJoin
                fillColor: "transparent"
                startX: 1
                startY: groove.middle
                PathLine { x: played.start; y: groove.middle }
                PathCubic {  // the hump
                    x: played.start + played.half; y: groove.middle
                    control1X: played.start - played.lean; control1Y: groove.middle - played.reach
                    control2X: played.start + played.half + played.lean; control2Y: groove.middle - played.reach
                }
                PathCubic {  // the dip
                    x: played.start + played.wide; y: groove.middle
                    control1X: played.start + played.half - played.lean; control1Y: groove.middle + played.reach
                    control2X: played.start + played.wide + played.lean; control2Y: groove.middle + played.reach
                }
                PathLine { x: Math.max(1, groove.at); y: groove.middle }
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
