import QtQuick

// «Уютная сценка» (Design.md, Д5.2): a small line drawing of what AFO does (app/ui/scenes.py) - in place of the dot
// that breathed (Pulse). While it goes and is seen it shows the next frame at each tick of the one clock - every scene
// that goes steps at the same tick, one redraw of the window for all (an endless animation drew the whole window ~60
// times a second, 24.5). Not going, less motion asked, the window minimized or hidden: the frame it rests on, and the
// clock stands when no scene goes. «Уютные сценки» off (Д5.3): the plain mark (`icon`), or nothing.
Item {
    id: scene
    property string drawing: "tea"  // which scene (app/ui/scenes.py)
    property bool running: false
    property int size: 16
    property real percent: -1  // a jar's: how far the download has come
    property color tint: Theme.p.muted
    property color live: Theme.p.accent
    property string icon: ""
    readonly property bool seen: visible && Window.window !== null && Window.visibility !== Window.Minimized
                                 && Window.visibility !== Window.Hidden
    readonly property bool going: running && Scenes.shown && !Theme.still && seen
    readonly property int frame: going ? Scenes.tick % Scenes.frames(drawing) : Scenes.still(drawing)
    property bool told: false  // what the clock was told of this one: it counts the scenes that go

    width: size
    height: size
    onGoingChanged: if (going !== told) { told = going; Scenes.going(going) }
    Component.onCompleted: if (going !== told) { told = going; Scenes.going(going) }
    Component.onDestruction: if (told) Scenes.going(false)

    function hex(c) {
        const s = c.toString()
        return s.substring(s.length - 6)
    }

    Image {
        objectName: "sceneImage"
        visible: Scenes.shown
        anchors.fill: parent
        sourceSize: Qt.size(scene.size * 2, scene.size * 2)
        source: Scenes.shown ? "image://scenes/" + scene.drawing + "/" + scene.frame
                               + (scene.percent >= 0 ? "/" + Math.round(scene.percent / 5) * 5 : "")
                               + "?" + scene.hex(scene.tint) + "-" + scene.hex(scene.live) : ""
        smooth: true
    }
    Icon {
        objectName: "sceneMark"
        visible: !Scenes.shown && scene.icon !== ""
        anchors.centerIn: parent
        name: scene.icon
        size: scene.size > 24 ? 28 : Math.min(scene.size, 16)  // the marks as they were: 14-16, 28 in an empty place
        tint: scene.tint
    }
}
