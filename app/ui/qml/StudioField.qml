import QtQuick

// The particles over the empty Studio (Design.md, Д15.8; the user, 2026-12-10: «пока если в студии пусто то должно
// быть частицы как у орбитальный шары но оно должно покрывать весь окно студии и должно быть интерактивным, но иконк
// не должно исчезнуть»): the orb's own points laid flat over the whole of the Studio's centre (app/ui/live.py,
// "field"), behind the mark and the words of the empty canvas, which stay as they are - round them the points fade
// (`calm`: the place's middle and half-sizes, in this item's points). They drift slowly and answer the mouse as the
// orb's do: near the cursor they give way, a press throws them wider from where the cursor is and they spring back.
// The cursor is read at the clock's tick; while it moves, or is pressed, the frames come oftener. Shown only while the
// canvas is empty (`shown`): the clock does not go for it otherwise; and only in the window the person works in - they
// are in another program, it stands (a whole canvas a frame is work for the processor). Less motion: it stands, the
// mouse moves nothing.
// The work begins (Д15.9; the user, 2026-12-11: «при нажатие на снимать… оно просто исчезает и вместо него появится
// сам орбитальный шар нужно сделать более красиво… все частицы в поле нужно сжимать на орбитальный шар»): the field
// does not go out - its particles fall together, turning, into a ball where the work's own shape will stand
// (`ball`, `ballRadius`), and that shape comes out of the ball (`falling`: what takes the canvas waits for it).
// The canvas empty again - they fly back out of the ball. Less motion: no fall, as before.
Item {
    id: field
    property bool shown: false
    property rect calm: Qt.rect(width / 2, height / 2, 0, 0)  // x, y - its middle; width, height - its half-sizes
    property point aim: Qt.point(-1, -1)  // the cursor over it, in thousandths of it; read at the clock's tick
    property bool stirred: false  // the cursor moved a moment ago: the points answer at a quicker pace
    property real thrown: press.pressed ? 1 : 0  // a press opens the particles wider; let go, they spring back
    readonly property bool touched: stirred || thrown > 0.01
    property bool working: false  // the work's shape takes the canvas now: its card, or its orb
    property point ball: Qt.point(calm.x, calm.y)  // where that shape's middle will be
    property real ballRadius: 80
    property real gather: 0  // how far the particles have fallen together: 0 - the field, 1 - the ball
    property bool stood: false  // the field stood whole when the work came: only then is there what to fall
    // on their way into the ball, from the work's first moment: what takes the canvas waits for it
    readonly property bool falling: !Theme.still && working && !shown && stood
    onFallingChanged: {
        if (falling) {
            fall.from = gather
            fall.to = 1
            fall.restart()
        }
    }
    onShownChanged: {
        if (!shown) {
            forgetting.restart()  // not for a work: in a moment there is nothing to fall
            return
        }
        stood = true
        if (gather > 0) {  // the canvas is empty again: out of the ball
            fall.from = gather
            fall.to = 0
            fall.restart()
        }
    }
    onWorkingChanged: if (!working && !shown) forgetting.restart()
    Timer {
        id: forgetting
        interval: Theme.move.normal
        onTriggered: {
            if (field.shown || field.working)
                return
            field.stood = false  // something else stands there: a picture, the failed look, another mode
            fall.stop()
            field.gather = 0
        }
    }
    NumberAnimation {
        id: fall
        target: field
        property: "gather"
        duration: Theme.move.fall
        easing.type: Easing.InOutCubic
        onFinished: if (to === 1) field.stood = false  // all of it is the ball: the work's shape comes out of it
    }

    visible: opacity > 0
    opacity: shown || falling ? 1 : 0
    Behavior on opacity { NumberAnimation { duration: Theme.move.slow } }

    Connections {  // the mouse, read at the clock's tick: the particles move at its pace, not at every move
        target: Live
        enabled: field.shown && !Theme.still
        function onTimeChanged() {
            const at = hover.hovered ? Qt.point(Math.round(1000 * hover.point.position.x / Math.max(1, field.width)),
                                                Math.round(1000 * hover.point.position.y / Math.max(1, field.height)))
                                     : Qt.point(-1, -1)
            if (at.x !== field.aim.x || at.y !== field.aim.y) {
                field.aim = at
                field.stirred = hover.hovered
                if (hover.hovered)
                    calming.restart()
            }
        }
    }
    Timer { id: calming; interval: 1200; onTriggered: field.stirred = false }

    LiveImage {
        objectName: "fieldImage"
        anchors.fill: parent
        picture: "field"
        running: (field.shown || field.falling || fall.running) && Window.active
        fps: Live.fps(field.touched || fall.running ? "field-touched" : "field")
        colours: [Theme.p.accent, Theme.p.text]
        more: [Theme.still ? -1 : field.aim.x, Theme.still ? -1 : field.aim.y,
               Math.round(Math.max(0, field.thrown) * 20), Math.round(density * 100),
               1000 * field.calm.x / Math.max(1, field.width), 1000 * field.calm.y / Math.max(1, field.height),
               1000 * field.calm.width / Math.max(1, field.width), 1000 * field.calm.height / Math.max(1, field.height),
               Math.round(100 * field.gather), 1000 * field.ball.x / Math.max(1, field.width),
               1000 * field.ball.y / Math.max(1, field.height), 1000 * field.ballRadius / Math.max(1, field.width)]
    }
    HoverHandler { id: hover; enabled: field.shown }
    TapHandler { id: press; enabled: field.shown && !Theme.still }  // it only moves the particles: a press asks nothing
}
