import QtQuick

// The glowing figure (Design.md, Д10.5; the user's example): thin lines - one solid, one dashed, one thin - making
// squares one in another, a triangle, a stroke, each flowing into the next and turning slowly, a soft glow round them
// (app/ui/live.py, "figure"). Over something being made again: a scene of «Режиссёр» reshot, the Studio's video
// improved, a film's improved video in its row. Lines cream in the dark theme, plum in the light; the glow lavender
// with a little pink. Unseen or less motion asked - it stands.
LiveImage {
    picture: "figure"
    running: true
    fps: Live.fps("figure")
    colours: [Theme.dark ? Theme.p.text : Theme.p.accent, Theme.p.accent]
    Accessible.ignored: true
}
