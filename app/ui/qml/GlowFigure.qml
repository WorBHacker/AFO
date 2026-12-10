import QtQuick

// The glowing figure (Design.md, Д10.5, Д10.5в; the user's own: their prism-tunnel.js and SPEC.md, moved from a web
// page to frames the processor draws - app/ui/live.py, "figure"): a wireframe cube turning in space with four echoes
// behind it, a mirror tunnel, breathing between far (nested squares, a cool haze) and near (one large «Y» over a warm
// core); the lines' glow, the light, a fade to nothing by its edge. Over something being made again: a scene of
// «Режиссёр» reshot, the Studio's video improved, a film's improved video in its row. Lines cream in the dark theme,
// plum in the light; the light their colours (Theme.prism). It comes in as theirs does - from clear and a little
// smaller, over 1.2 s; less motion - it stands deep in the far phase, and comes in at once.
// It answers the mouse (the user, 2026-12-10: «у куба нет интерактивности»; their files have none - their answer to
// the question how: it turns after the mouse): the cube turns its front to where the cursor is, softly, and held down
// it comes near; let go, it springs back. A large one only - a mark of 22 points beside a line of words has nothing to
// turn; less motion - none.
LiveImage {
    id: figure
    property bool entered: false
    readonly property bool touched: width >= 80 && !Theme.still
    // where the cursor is from its middle, -1..1 across and down; how far it is pressed, 0-1
    property real leanX: touched && hover.hovered ? Math.max(-1, Math.min(1, 2 * hover.point.position.x / width - 1)) : 0
    property real leanY: touched && hover.hovered ? Math.max(-1, Math.min(1, 2 * hover.point.position.y / height - 1)) : 0
    property real pressed: touched && press.pressed ? 1 : 0
    Behavior on leanX {
        enabled: !Theme.still
        SpringAnimation { spring: Theme.spring.soft.spring; damping: Theme.spring.soft.damping; epsilon: 0.005 }
    }
    Behavior on leanY {
        enabled: !Theme.still
        SpringAnimation { spring: Theme.spring.soft.spring; damping: Theme.spring.soft.damping; epsilon: 0.005 }
    }
    Behavior on pressed {
        enabled: !Theme.still
        SpringAnimation { spring: Theme.spring.bouncy.spring; damping: Theme.spring.bouncy.damping; epsilon: 0.01 }
    }
    HoverHandler { id: hover; enabled: figure.touched }
    TapHandler { id: press; enabled: figure.touched }  // it only brings the cube near: nothing is asked by a press
    more: touched ? [Math.round(leanX * 100), Math.round(leanY * 100), Math.round(Math.max(0, pressed) * 20)] : []
    picture: "figure"
    running: true
    fps: Live.fps("figure")
    colours: [Theme.dark ? Theme.p.text : Theme.p.accent].concat(Theme.prism)  // the lines, then the light's
    opacity: entered ? 1 : 0
    scale: entered ? 1 : 0.94
    Behavior on opacity {
        enabled: !Theme.still
        NumberAnimation { duration: Theme.move.gather * 2; easing.type: Easing.OutCubic }  // theirs: 1200 ms, ease-out
    }
    Behavior on scale {
        enabled: !Theme.still
        NumberAnimation { duration: Theme.move.gather * 2; easing.type: Easing.OutCubic }
    }
    onVisibleChanged: entered = visible
    Component.onCompleted: entered = visible
    Accessible.ignored: true
}
