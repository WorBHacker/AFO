import QtQuick
import QtQuick.Shapes

// The light of the glass (Design.md, Д7.2): a soft light spot following the mouse over the navigator and the inspector.
// Made only in a window drawn by graphics - by its owner's Loader, the owner's first child: over its ground, under its
// rows and buttons (Glass.qml, Sheet.qml); the processor has nothing of it. The mouse is followed by a HoverHandler
// made on `scope` - the owner, or the popup it is the ground of: one under the rows would lose the mouse over each of
// them; it goes with the light. Half the glass's light edge at its middle: the faintest word still reads at 4.5:1
// there (tests/test_graphics.py). Less motion asked - no light: it is all motion.
Item {
    id: light
    objectName: "glassLight"
    property Item scope: null
    property HoverHandler follower: null
    readonly property real reach: 280
    readonly property bool shown: !!follower && follower.hovered && !Theme.still
    readonly property point at: follower ? light.mapFromItem(scope, follower.point.position) : Qt.point(0, 0)
    anchors.fill: parent
    clip: true

    function follow() {
        if (follower)
            follower.destroy()
        follower = scope ? mouse.createObject(scope) : null
    }
    onScopeChanged: follow()
    Component.onCompleted: follow()
    Component.onDestruction: if (follower) follower.destroy()

    Component {
        id: mouse
        HoverHandler { enabled: !Theme.still }
    }

    Shape {
        id: spot
        objectName: "glassLightSpot"
        width: light.reach
        height: light.reach
        x: light.at.x - width / 2
        y: light.at.y - height / 2
        opacity: light.shown ? 0.5 : 0
        Behavior on opacity { NumberAnimation { duration: Theme.move.normal } }
        ShapePath {
            strokeColor: "transparent"
            fillGradient: RadialGradient {
                centerX: spot.width / 2
                centerY: spot.height / 2
                centerRadius: spot.width / 2
                focalX: spot.width / 2
                focalY: spot.height / 2
                GradientStop { position: 0; color: Theme.p.glass_edge }
                GradientStop { position: 1; color: "transparent" }
            }
            startX: 0
            startY: 0
            PathLine { x: spot.width; y: 0 }
            PathLine { x: spot.width; y: spot.height }
            PathLine { x: 0; y: spot.height }
            PathLine { x: 0; y: 0 }
        }
    }
}
