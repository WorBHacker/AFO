import QtQuick

// A bead of glass (Design.md, Д15.7; the user, 2026-12-10: «нужно стеклянная кнопки как у мака и переключатели у нас
// всё матовая»): the ground of a button, the chosen plate of a choice, a switch's and a slider's knob. Drawn by
// graphics - shaders/bead.frag: its own colour, lighter at the top (`fill`) than at the bottom (`low`), a hairline
// round it (`edge`), and the light a rounded piece of glass catches - a thin bright line along its rim, strongest up
// and to the left, a fainter one down and to the right, a soft light a few points in; under the mouse (`lit`) the rim
// brighter. Nothing under it is taken or bent: it lies on a flat card, and a window shows dozens of them. The
// processor draws the same two colours and the hairline (a Rectangle; Д15.3) and lays the same light over them as a
// picture (ground.py's bead_light - the shader's arithmetic; Д15.8, the user, 2026-12-10: «В режиме «Процессор» света
// на кнопках … нет»): made for the bead's height, its middle column stretched along a wider bead. Either is made
// only while the bead is seen and has a colour: the window holds hundreds of buttons, most of them in pages not open.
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
            BorderImage {
                objectName: "beadLight"
                readonly property int rounded: Math.ceil(Math.min(bead.radius, parent.width / 2, parent.height / 2))
                // the picture's ends hold the corner and the soft light's reach; what is between them stretches
                readonly property int end: Math.max(rounded, Math.ceil(Math.min(Theme.gap.md, parent.height * 0.35))) + 1
                readonly property bool stretched: parent.width >= 2 * end + 1
                anchors.fill: parent
                visible: bead.gleam > 0 && parent.width >= 4 && parent.height >= 4
                border.left: stretched ? end : 0
                border.right: stretched ? end : 0
                source: !visible ? ""
                        : "image://ground/bead/" + (stretched ? 2 * end + 1 : Math.round(parent.width)) + "/"
                          + Math.round(parent.height) + "/" + rounded + "/" + (bead.lit ? 1 : 0) + "/"
                          + Math.round(bead.gleam * 100) + "/" + String(bead.light).substring(1)
            }
        }
    }
}
