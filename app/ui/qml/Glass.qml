import QtQuick

// Glass (Design.md, Д1.3): a tint over the window's ground, which shows through it, a light edge at its top and a
// hairline round it. The processor draws it - no live blur: the ground under it stands still and is soft already.
// `framed: false` - no hairline round it. `lies`: what lies under it where it floats (the side panel over the ground,
// Д14) - drawn by graphics it is liquid glass over that (LiveGlass.qml, as the menus and the input): its rim catches the
// light, brighter by the mouse, its edge bends what is under it. Its words are as dense as they need everywhere but
// that edge: no word stands there.
// Over the desktop (Д15.1, the user's word 2026-12-10; Theme.systemGlass): the window is see-through under a glass
// that floats (Main.qml draws no ground under its shape), the system itself shows what lies behind the window there,
// blurred, and as it changes; the glass is its tint over that - the person's share of it let through («Прозрачность
// стекла») - and its rim's light (GlassRim.qml). No lens: what the system draws behind the window the window cannot
// take to bend.
// `held`: its right edge is under the mouse that drags its width (Main.qml's grip), `heldAt` - how far down: the
// edge itself is lit - the rim's light stands there and runs along that side, round its corners; the processor, which
// has no such light, lights the edge with a line of the same rounding (the user, 2026-12-10: a straight line of its
// own beside the panel ran past its rounded corners - «убрать линию а сделай световым боковой части»).
Rectangle {
    id: glass
    property bool framed: true
    property Item lies: null
    property bool held: false
    property real heldAt: 0
    readonly property bool desk: Theme.systemGlass && lies !== null
    readonly property bool liquid: Theme.effects && lies !== null
    color: desk ? Qt.alpha(Theme.p.desk_glass, 1 - Theme.glass / 100) : Theme.p.glass
    // over the desktop the hairline lies over the tint (below): a border of its own is drawn instead of the tint, and
    // the desktop showed bare along the edge
    border.width: framed && !desk ? 1 : 0
    border.color: Theme.p.hairline
    Loader {  // first: under everything put on the glass
        active: glass.liquid
        anchors.fill: parent
        sourceComponent: glass.desk ? rimLight : liquidGlass
    }
    Component {
        id: liquidGlass
        LiveGlass {
            radius: glass.radius
            source: glass.lies
            scope: glass
            edge: glass.framed ? Theme.p.hairline : "transparent"
            beam: glass.held
            beamAt: Qt.point(glass.width, glass.heldAt)
        }
    }
    Component {
        id: rimLight
        Item {
            GlassRim {
                anchors.fill: parent
                radius: glass.radius
                scope: glass
                beam: glass.held
                beamAt: Qt.point(glass.width, glass.heldAt)
            }
            Rectangle {
                objectName: "glassEdge"
                anchors.fill: parent
                radius: glass.radius
                color: "transparent"
                border.color: Theme.p.hairline
                visible: glass.framed
            }
        }
    }
    Rectangle {
        visible: !glass.liquid  // liquid glass's rim catches its own light
        x: glass.radius
        width: glass.width - glass.radius * 2
        height: 1
        color: Theme.p.glass_edge
    }
    // held by its edge where no rim's light is (the processor): the edge itself lit, round the right corners
    Item {
        objectName: "heldEdge"
        visible: glass.held && !glass.liquid
        x: glass.width - width
        width: glass.radius + 2
        height: glass.height
        clip: true
        Rectangle {
            x: parent.width - glass.width
            width: glass.width
            height: glass.height
            radius: glass.radius
            color: "transparent"
            border.width: 2
            border.color: Qt.alpha(Theme.p.dark ? Theme.p.text : Theme.p.accent, 0.55)
        }
    }
}
