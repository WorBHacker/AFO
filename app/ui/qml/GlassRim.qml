import QtQuick

// The light a thick glass's rim catches (Design.md, Д11, Д13, Д15.1): shaders/rim.frag laid over a glass's tint, under
// its words - a thin bright line along the rim, strongest up and to the left, a soft glow a few points in, where no
// word stands; by the mouse over the glass a brighter one that follows it (none with less motion). Made only in a
// window drawn by graphics: liquid glass's last layer (LiveGlass.qml), and all there is of it on a glass over the
// desktop (Glass.qml), where the system itself draws what lies under it. `scope`: what the glass's rows stand in - the
// mouse is followed by a HoverHandler made there: one on the glass, under the rows, lost the mouse over each of them
// (Д14). `seen`: the picture the light takes its colour from - what lies under the glass, blurred
// (from the sharp one the rim drew the words under it again, in colour); none: the light is white.
// `beam`: the glass's side is held to be dragged (the side panel's edge under the mouse) - the light stands at
// `beamAt` and runs far along that side, with less motion too: it says the edge is taken, it follows nothing (the
// user, 2026-12-10: «убрать линию а сделай световым боковой части как светиться при наведение мышкой»).
Item {
    id: rim
    property real radius: 0
    property Item scope: null
    property var seen: nothing
    property bool beam: false
    property point beamAt: Qt.point(0, 0)
    property HoverHandler follower: null

    function follow() {
        if (follower)
            follower.destroy()
        follower = hoverMaker.createObject(scope || rim)
    }
    onScopeChanged: follow()
    Component.onCompleted: follow()
    Component.onDestruction: if (follower) follower.destroy()
    Component {
        id: hoverMaker
        HoverHandler { objectName: "liquidHover" }
    }
    // a point of nothing: stands in for the picture where there is none
    Item {
        id: point
        width: 1
        height: 1
    }
    ShaderEffectSource {
        id: nothing
        width: 1
        height: 1
        sourceItem: point
        hideSource: true
        visible: false
    }
    ShaderEffect {
        objectName: "liquidRim"
        anchors.fill: parent
        readonly property size extent: Qt.size(width, height)
        readonly property real radius: rim.radius
        readonly property real glow: Theme.gap.md
        readonly property real strength: Theme.p.dark ? 0.42 : 0.9
        readonly property color light: "#ffffff"
        readonly property point pointer: rim.beam ? rim.beamAt
                                         : rim.follower ? rim.mapFromItem(rim.scope || rim, rim.follower.point.position)
                                         : Qt.point(0, 0)
        property real lit: rim.beam || (rim.follower && rim.follower.hovered && !Theme.still) ? 1 : 0
        Behavior on lit { NumberAnimation { duration: Theme.move.normal } }
        property real wide: rim.beam ? 1 : 0
        Behavior on wide { NumberAnimation { duration: Theme.move.normal } }
        // a little of the colour under the rim: more of it drew those colours again along the whole edge - «радужное
        // переливание» (the user, 2026-12-10)
        readonly property real tinted: 0.15
        readonly property var seen: rim.seen
        fragmentShader: "shaders/rim.frag.qsb"
    }
}
