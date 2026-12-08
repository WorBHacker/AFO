import QtQuick

// A «живой элемент»'s drawing (Design.md, Д10.0): frames of a drawing of app/ui/live.py, stepped by the one clock
// `Live` at the place's rate. While it goes and is seen it shows the frame of the clock's time; not going, less motion
// asked, the window minimized or hidden - the frame it rests on, and the clock stands when nothing goes. Its frames
// are asked for at twice its size (sharp on a 2x screen), each its own picture (cache off: the orb's frames do not
// come round for twelve seconds; live.py keeps those that do).
Item {
    id: live
    property string drawing: ""
    property bool running: false
    property int fps: Live.fps(drawing)
    property int level: -1  // the orb's: how far the work has come, 0-100
    property var colours: [Theme.p.accent]
    readonly property bool seen: visible && Window.window !== null && Window.visibility !== Window.Minimized
                                 && Window.visibility !== Window.Hidden
    readonly property bool going: running && !Theme.still && seen && drawing !== ""
    readonly property int frame: going ? Math.floor(Live.time * fps / 1000) % Live.frames(drawing) : Live.still(drawing)
    property int told: 0  // the rate the clock was told of this one going; 0 - not going

    onGoingChanged: tell()
    onFpsChanged: tell()
    Component.onCompleted: tell()
    Component.onDestruction: if (told) Live.going(told, false)

    function tell() {
        const now = going ? fps : 0
        if (now === told)
            return
        if (told)
            Live.going(told, false)
        told = now
        if (now)
            Live.going(now, true)
    }

    function hex(c) {
        const s = c.toString()
        return s.substring(s.length - 6)
    }

    Image {
        objectName: "liveImage"
        anchors.fill: parent
        sourceSize: Qt.size(Math.round(live.width * 2), Math.round(live.height * 2))
        source: live.drawing === "" || live.width <= 0 ? ""
                : "image://live/" + live.drawing + "/" + live.frame + (live.level >= 0 ? "/" + live.level : "")
                  + "?" + live.colours.map(live.hex).join("-")
        cache: false
        smooth: true
    }
}
