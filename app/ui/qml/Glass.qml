import QtQuick

// Glass (Design.md, Д1.3): a tint over the window's ground, which shows through it, a light edge at its top and a
// hairline round it. The processor draws it - no live blur: the ground under it stands still and is soft already.
// `framed: false` - no hairline round it. Drawn by graphics (Д7.2), a soft light follows the mouse over it
// (GlassLight.qml) - made only then: the processor has nothing of it. `lies`: what lies under it where it floats (the
// side panel over the ground, Д14) - drawn by graphics it is liquid glass over that (LiveGlass.qml, as the menus and
// the input): its rim catches the light, brighter by the mouse, its edge bends what is under it. Its words are as dense
// as they need everywhere but that edge: no word stands there.
// Over the desktop (Д15.1, the user's word 2026-12-10; Theme.systemGlass): the window is see-through under a glass
// that floats (Main.qml draws no ground under its shape), the system itself shows what lies behind the window there,
// blurred, and as it changes; the glass is its tint over that - the person's share of it let through («Прозрачность
// стекла») - and its rim's light (GlassRim.qml). No lens: what the system draws behind the window the window cannot
// take to bend.
Rectangle {
    id: glass
    property bool framed: true
    property Item lies: null
    readonly property bool desk: Theme.systemGlass && lies !== null
    readonly property bool liquid: Theme.effects && lies !== null
    color: desk ? Qt.alpha(Theme.p.desk_glass, 1 - Theme.glass / 100) : Theme.p.glass
    // over the desktop the hairline lies over the tint (below): a border of its own is drawn instead of the tint, and
    // the desktop showed bare along the edge
    border.width: framed && !desk ? 1 : 0
    border.color: Theme.p.hairline
    Loader {  // first: under everything put on the glass
        active: Theme.effects
        anchors.fill: parent
        sourceComponent: glass.desk ? rimLight : glass.lies ? liquidGlass : light
    }
    Component {
        id: light
        GlassLight { scope: glass }
    }
    Component {
        id: liquidGlass
        LiveGlass {
            radius: glass.radius
            source: glass.lies
            scope: glass
            edge: glass.framed ? Theme.p.hairline : "transparent"
        }
    }
    Component {
        id: rimLight
        Item {
            GlassRim {
                anchors.fill: parent
                radius: glass.radius
                scope: glass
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
}
