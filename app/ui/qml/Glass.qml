import QtQuick

// Glass (Design.md, Д1.3): a tint over the window's ground, which shows through it, a light edge at its top and a
// hairline round it. The processor draws it - no live blur: the ground under it stands still and is soft already.
// `framed: false` - no hairline round it (the side panel keeps its own line on the right).
Rectangle {
    id: glass
    property bool framed: true
    color: Theme.p.glass
    border.width: framed ? 1 : 0
    border.color: Theme.p.hairline
    Rectangle {
        x: glass.radius
        width: glass.width - glass.radius * 2
        height: 1
        color: Theme.p.glass_edge
    }
}
