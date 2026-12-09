import QtQuick

// Glass (Design.md, Д1.3): a tint over the window's ground, which shows through it, a light edge at its top and a
// hairline round it. The processor draws it - no live blur: the ground under it stands still and is soft already.
// `framed: false` - no hairline round it. Drawn by graphics (Д7.2), a soft light follows the mouse over it
// (GlassLight.qml) - made only then: the processor has nothing of it. `lies`: what lies under it where it floats (the
// side panel over the ground, Д14) - drawn by graphics it is liquid glass over that (LiveGlass.qml, as the menus and
// the input): its rim catches the light, brighter by the mouse, its edge bends what is under it. Its words are as dense
// as they need everywhere but that edge: no word stands there.
Rectangle {
    id: glass
    property bool framed: true
    property Item lies: null
    readonly property bool liquid: Theme.effects && lies !== null
    color: Theme.p.glass
    border.width: framed ? 1 : 0
    border.color: Theme.p.hairline
    Loader {  // first: under everything put on the glass
        active: Theme.effects
        anchors.fill: parent
        sourceComponent: glass.lies ? liquidGlass : light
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
    Rectangle {
        visible: !glass.liquid  // liquid glass's rim catches its own light
        x: glass.radius
        width: glass.width - glass.radius * 2
        height: 1
        color: Theme.p.glass_edge
    }
}
