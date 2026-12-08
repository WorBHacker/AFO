import QtQuick

// The glowing figure (Design.md, Д10.5, Д10.5в; the user's own: their prism-tunnel.js and SPEC.md, moved from a web
// page to frames the processor draws - app/ui/live.py, "figure"): a wireframe cube turning in space with four echoes
// behind it, a mirror tunnel, breathing between far (nested squares, a cool haze) and near (one large «Y» over a warm
// core); the lines' glow, the light, a fade to nothing by its edge. Over something being made again: a scene of
// «Режиссёр» reshot, the Studio's video improved, a film's improved video in its row. Lines cream in the dark theme,
// plum in the light; the light their colours (Theme.prism). It comes in as theirs does - from clear and a little
// smaller, over 1.2 s; less motion - it stands deep in the far phase, and comes in at once.
LiveImage {
    id: figure
    property bool entered: false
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
