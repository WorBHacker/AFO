import QtQuick

// The work's orb (Design.md, Д10.1, Д10.1б; the user's example, a particle orb): in place of the scene on the Studio's
// and «Режиссёр»'s canvas while a picture or a video is made. A ball of points (app/ui/live.py, "orb") turning slowly;
// the work's percent and the mark under it - a camera, or a picture - are made of its particles (the user's word),
// and a figure that changes gathers anew from the ball. A model loading - no percent yet: a ring circles round the
// mark. It did not come out: the points settle at the bottom in the error's colour. Done: it shrinks and fades as the
// picture comes. The particles answer the mouse: near the cursor they give way, a press opens them wider there and
// they spring back. Its picture is larger than its own square (Live.orbRoom, the orb in its middle): the particles
// the mouse moves fly past the square - they were cut at its edge, as by a frame (the user, 2026-12-10). Less motion:
// it stands, the percent and the mark in it; the mouse moves nothing.
// A press (Д15.13; the user, 2026-12-11: «нужно чуть обновить орбитальные шары и интеркативность… нужен волна… при
// нажатом куросре когда я буду двигать курсор оно не должно само сброситься»): a wave runs out over the ball from
// where the press was; held, the points stay open round the cursor wherever it goes (a PointHandler's press: a
// TapHandler's ended at the cursor's first move).
Item {
    id: orb
    property real percent: -1  // the work's, 0-100; -1 - none yet (a model loads)
    property bool active: false  // the work goes on here
    property bool failed: false
    property bool video: false
    property int size: 200
    readonly property bool shown: active || failed
    property bool gathered: false  // it has come together: set the moment after it is shown, so it moves in
    readonly property int figure: percent < 0 ? -1 : Math.round(percent)  // the percent its particles say
    property int before: -1  // the one they said before: its figures that stay, stay
    property real gather: 1  // how far a new figure has come together from the ball's points, 0-1
    property point aim: Qt.point(-1, -1)  // the cursor over it, in hundredths of its picture; read at the clock's tick
    property real thrown: press.active ? 1 : 0  // held, the particles stay open wide; let go, they spring back
    property point waveAt: Qt.point(-1, -1)  // where the press was, in hundredths of its picture
    property real wave: 0  // how far the press's wave has gone, 0-1; 0 - none
    property int waveFrom: -1  // the clock's time at the press; -1 - no wave goes
    function inPicture(place) {  // the square's point in the picture's hundredths (the picture is larger); held past
        const across = Math.min(1, Math.max(0, place.x / Math.max(1, orb.width)))  // the square's edge - the edge
        const down = Math.min(1, Math.max(0, place.y / Math.max(1, orb.height)))
        return Qt.point(50 + (100 * across - 50) / Live.orbRoom, 50 + (100 * down - 50) / Live.orbRoom)
    }
    function ripple(place) {
        waveAt = inPicture(place)
        waveFrom = Live.time
        wave = 0.01
    }
    Behavior on thrown {
        enabled: !Theme.still
        SpringAnimation { spring: Theme.spring.bouncy.spring; damping: Theme.spring.bouncy.damping; epsilon: 0.01 }
    }

    width: size
    height: size
    visible: opacity > 0
    opacity: shown && gathered ? 1 : 0
    Behavior on opacity { NumberAnimation { duration: orb.shown ? Theme.move.gather : Theme.move.slow } }
    onShownChanged: {
        gathered = false
        if (shown) {
            before = -1
            said = figure
            regather()
            Qt.callLater(() => orb.gathered = orb.shown)
        }
    }
    Component.onCompleted: {
        said = figure
        if (shown)
            Qt.callLater(() => orb.gathered = orb.shown)
    }
    property int said: -1  // the figure last gathered: a change gathers the new one
    onFigureChanged: {
        before = said
        said = figure
        regather()
    }
    onVideoChanged: regather()
    function regather() {
        gathering.stop()
        gather = 0
        gathering.start()
    }
    NumberAnimation { id: gathering; target: orb; property: "gather"; from: 0; to: 1; duration: Theme.move.gather }

    Connections {  // the mouse, read at the clock's tick: the particles move at its pace, not at every move
        target: Live
        enabled: orb.active
        function onTimeChanged() {  // held, the cursor is the press's own point: followed past the first move
            orb.aim = press.active ? orb.inPicture(press.point.position)
                                   : hover.hovered ? orb.inPicture(hover.point.position) : Qt.point(-1, -1)
            if (orb.waveFrom >= 0) {  // the wave's way gone, by the clock
                const gone = (Live.time - orb.waveFrom) / Math.max(1, Theme.move.wave)
                orb.wave = gone >= 0 && gone < 1 ? Math.max(0.01, gone) : 0
                if (orb.wave === 0)
                    orb.waveFrom = -1
            }
        }
    }

    Accessible.role: Accessible.ProgressBar
    Accessible.name: failed ? qsTr("Не вышло") : percent < 0 ? qsTr("Загружаю модель") : qsTr("%1 %").arg(figure)

    Item {
        id: ball
        anchors.fill: parent
        scale: orb.gathered ? 1 : orb.shown ? 1.25 : 0.8  // from a cloud, larger, it settles; done, it shrinks
        Behavior on scale {
            enabled: !Theme.still
            SpringAnimation { spring: Theme.spring.soft.spring; damping: Theme.spring.soft.damping }
        }
        LiveImage {
            objectName: "orbImage"
            anchors.centerIn: parent
            width: orb.size * Live.orbRoom
            height: width
            picture: "orb"
            running: orb.active && !orb.failed
            // touched, the particles answer at a quicker pace
            fps: Live.fps(hover.hovered || orb.thrown > 0.01 || orb.wave > 0 ? "orb-touched" : "orb")
            level: orb.failed ? -2 : orb.figure
            colours: orb.failed ? [Theme.p.error, Theme.p.faint] : [Theme.p.accent, Theme.p.text]
            more: [Math.round(orb.gather * 20), orb.before, orb.video ? 1 : 2, orb.aim.x, orb.aim.y,
                   Math.round(Math.max(0, orb.thrown) * 20), orb.waveAt.x, orb.waveAt.y, Math.round(100 * orb.wave)]
        }
        HoverHandler { id: hover; enabled: orb.active }
        PointHandler {  // it only moves the particles: nothing is asked by a press, and it takes it from nobody
            id: press
            enabled: orb.active
            acceptedButtons: Qt.LeftButton
            onActiveChanged: if (active && !Theme.still) orb.ripple(point.position)
        }
    }
}
