import QtQuick

// A bead of glass (Design.md, Д15.7; the user, 2026-12-10: «нужно стеклянная кнопки как у мака и переключатели у нас
// всё матовая»): the ground of a button, the chosen plate of a choice, a switch's and a slider's knob. Drawn by
// graphics - shaders/bead.frag: its own colour, lighter at the top (`fill`) than at the bottom (`low`), a hairline
// round it (`edge`), and the light a rounded piece of glass catches - a thin bright line along its rim, strongest up
// and to the left, a fainter one down and to the right, a soft light a few points in; under the mouse (`lit`) the rim
// brighter. Nothing under it is taken or bent: it lies on a flat card, and a window shows dozens of them. The
// processor draws the same two colours and the hairline, no light (a Rectangle; Д15.3). Either is made only while the
// bead is seen and has a colour: the window holds hundreds of buttons, most of them in pages not open.
Item {
    id: bead
    property real radius: height / 2
    property color fill: "transparent"
    property color low: fill
    property color edge: "transparent"
    property color light: "#ffffff"
    property bool lit: false
    property real gleam: Theme.beadGleam
    readonly property bool shown: fill.a > 0 || low.a > 0 || edge.a > 0

    function premultiplied(colour) {
        const c = Qt.color(colour)
        return Qt.vector4d(c.r * c.a, c.g * c.a, c.b * c.a, c.a)
    }

    Loader {
        anchors.fill: parent
        active: bead.shown && bead.visible
        sourceComponent: Theme.effects ? glass : plain
    }
    Component {
        id: glass
        ShaderEffect {
            objectName: "beadGlass"
            readonly property size extent: Qt.size(width, height)
            readonly property real radius: bead.radius
            readonly property real bevel: Math.min(Theme.gap.md, height * 0.35)
            readonly property real gleam: bead.gleam
            property real lit: bead.lit ? 1 : 0
            Behavior on lit { NumberAnimation { duration: Theme.move.fast } }
            readonly property vector4d fill: bead.premultiplied(bead.fill)
            readonly property vector4d low: bead.premultiplied(bead.low)
            readonly property vector4d hair: bead.premultiplied(bead.edge)
            readonly property color light: bead.light
            fragmentShader: "shaders/bead.frag.qsb"
        }
    }
    Component {
        id: plain
        Rectangle {
            objectName: "beadFlat"
            radius: bead.radius
            gradient: Gradient {
                GradientStop { position: 0; color: bead.fill }
                GradientStop { position: 1; color: bead.low }
            }
            border.color: bead.edge
        }
    }
}
