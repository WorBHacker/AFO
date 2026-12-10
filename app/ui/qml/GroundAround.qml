import QtQuick
import QtQuick.Effects

// The window's ground drawn everywhere but under one item's own shape (Design.md, Д15.1; the user's word, 2026-12-10:
// «под этой панелью нужно убрать фон приложение а сделать пустым»): under the floating side panel the window is
// see-through, and the system's own glass shows what lies behind the window there. Made only then (Theme.systemGlass,
// a window drawn by graphics) by Main.qml's Loader; the ground itself is hidden and drawn through this. `picture`: the
// ground; `hole`: the item whose rounded shape is left empty - the margin round it and its corners outside the
// rounding keep the ground.
Item {
    id: around
    property Item picture: null
    property Item hole: null

    // the hole's shape, where it is in the window: redrawn as the panel moves or grows
    Item {
        id: shape
        anchors.fill: parent
        visible: false
        layer.enabled: true
        Rectangle {
            x: around.hole ? around.hole.x : 0
            y: around.hole ? around.hole.y : 0
            width: around.hole ? around.hole.width : 0
            height: around.hole ? around.hole.height : 0
            radius: around.hole && around.hole.radius !== undefined ? around.hole.radius : 0
            color: "#000000"
        }
    }
    MultiEffect {
        objectName: "groundAround"
        anchors.fill: parent
        source: around.picture
        maskEnabled: true
        maskInverted: true
        maskSource: shape
        // inverted, what lies between the two thresholds is taken away: from the shape's half-covered points on (at
        // the default 0 all of the ground went); the widest spread keeps the shape's smooth edge smooth - no line of
        // the desktop round the panel
        maskThresholdMin: 0.5
        maskSpreadAtMin: 1
    }
}
