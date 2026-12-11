import QtQuick

// A «живой элемент»'s drawing (Design.md, Д10.0): frames of a drawing of app/ui/live.py, stepped by the one clock
// `Live` at the place's rate (`fps`), each the drawing's frame of the clock's time at its own speed. While it goes and
// is seen it shows the frame of the clock's time; not going, less motion asked, the window minimized or hidden - the
// frame it rests on, and the clock stands when nothing goes. Its frames are asked for at the screen's pixels
// (`density`), each its own picture (cache off: the orb's frames do not come round for twelve seconds; live.py keeps
// those that do).
Item {
    id: live
    property string picture: ""  // which drawing of app/ui/live.py
    property bool running: false
    property int fps: Live.fps(picture)
    property int level: -1  // the orb's: how far the work has come, 0-100, or its other states (live.py); -1 - none
    property var colours: [Theme.p.accent]
    property var more: []  // the drawing's own numbers after the level (the orb's: its figures, the mouse)
    // pixels a point its frames are drawn at: the screen's (Д10.8: at twice that, on a 1x screen, the orb's and the
    // figure's every frame was four times the pixels the screen shows)
    property real density: Math.max(1, Screen.devicePixelRatio)
    readonly property bool seen: visible && Window.window !== null && Window.visibility !== Window.Minimized
                                 && Window.visibility !== Window.Hidden
    readonly property bool going: running && !Theme.still && seen && picture !== ""
    // the drawing's own time: the clock's at its speed - the window shows `fps` of them a second. The clock's time
    // is its steps' (live.py, Д15.19): a step of a thirtieth of a second is one frame of a drawing at 30 a second,
    // whole - the hair added keeps a sum of such steps from falling a hair short of the frame it has reached
    readonly property int frame: going ? Math.floor(Live.time * Live.speed(picture) / 1000 + 0.000001)
                                         % Live.frames(picture)
                                       : Live.still(picture)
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
        // Qt asks a provider for `sourceSize` times the screen's pixels to a point by itself, so the size named here
        // is the frame's in pixels divided by them: a frame is `density` pixels to a point, once. Named in pixels
        // (till 2026-12-11) it was asked twice over wherever the screen is not 1 : 1 - four times the points on a
        // Mac's - and the field and the card's dots, which count their canvas from the picture's size, drew one twice
        // as wide as the item: every particle half its size, and, cut at the largest picture, an oval (the user:
        // «все элементы орбитальных шаров овальные не так как оригинал»)
        readonly property real named: live.density / Math.max(0.01, Screen.devicePixelRatio)
        sourceSize: Qt.size(Math.ceil(live.width * named), Math.ceil(live.height * named))
        source: live.picture === "" || live.width <= 0 || !live.visible ? ""  // hidden: no frame asked for
                : "image://live/" + live.picture + "/" + live.frame
                  + (live.level !== -1 || live.more.length ? "/" + live.level : "")
                  + live.more.map(n => "/" + Math.round(n)).join("") + "?" + live.colours.map(live.hex).join("-")
        cache: false
        smooth: true
    }
}
