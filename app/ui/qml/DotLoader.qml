import QtQuick

// The dots of a wait (Design.md, Д10.3; the user's choice, variant А): a small matrix of dots, softly lit, before a
// word that ends in «…» - «Проверяю…», «Ищу…», «Составляю план…». Its kinds (app/ui/live.py): "ring" - a bright
// head runs round (a short wait: reads, checks, saves), "wave" - columns rise one after another (it looks round:
// searches), "lava" - drops of light float up and sink (a model thinks). Sizes: "sm" 12 beside a small word, "md" 16
// beside an ordinary one and in a button, "lg" 32 in an empty place. Its step ~90 ms, on the one clock; unseen or less
// motion asked - it stands. The words beside it say what it waits for: it is no more than their picture.
LiveImage {
    id: dots
    property string kind: "ring"
    property string size: "sm"
    readonly property var sizes: ({ sm: 12, md: 16, lg: 32 })
    width: sizes[size] || sizes.sm
    height: width
    picture: "dots-" + kind
    running: true
    fps: Live.fps("dots")
    colours: [Theme.p.accent, Theme.p.text]
    density: 2  // its grid is counted in pixels (5 x 5 from 48: live.py's _grid); its frames are drawn once
    Accessible.ignored: true
}
