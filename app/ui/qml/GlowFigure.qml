import QtQuick

// The glowing figure (Design.md, Д10.5, Д10.5б; the user's example frame by frame, their choice: its colours): thin
// light lines - one solid, one dotted, one thin - make a figure in space, seen in perspective as it turns: a tunnel of
// squares with the corners of a larger one marked round it, three arms with a bar across each end, a long beam with
// bars; each flows into the next. Points of light where the lines turn, faint planes of light between them and behind
// the moving ones, round it all a large glow in the wheel's colours, warm in its middle (app/ui/live.py, "figure").
// Over something being made again: a scene of «Режиссёр» reshot, the Studio's video improved, a film's improved video
// in its row. Lines cream in the dark theme, plum in the light. Unseen or less motion asked - it stands.
LiveImage {
    picture: "figure"
    running: true
    fps: Live.fps("figure")
    colours: [Theme.dark ? Theme.p.text : Theme.p.accent].concat(Theme.rainbow)  // the lines, then the glow's wheel
    Accessible.ignored: true
}
