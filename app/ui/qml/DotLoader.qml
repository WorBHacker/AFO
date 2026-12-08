import QtQuick

// The dots of a wait (Design.md, Д10.3, Д10.3б; the user's choice, variant А, and their example of a dot-matrix
// loader): soft dots in the colours of the wheel, before a word that ends in «…» - «Проверяю…», «Ищу…», «Составляю
// план…». Its kinds (app/ui/live.py): "ring" - the example's bubble, a ring whose colours go round after a bright
// spark (a short wait: reads, checks, saves), "wave" - its pendulum wave, seven dots swinging each a little quicker
// (it looks round: searches), "lava" - its lava lamp, a pink drop and an orange one rising and sinking (a model
// thinks). Sizes: "sm" 12 beside a small word, "md" 16 beside an ordinary one and in a button, "lg" 32 in an empty
// place. Its step ~90 ms, on the one clock; unseen or less motion asked - it stands. The words beside it say what it
// waits for: it is no more than their picture.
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
    colours: Theme.rainbow.concat([Theme.p.text])  // the wheel's, then the spark's
    density: 2  // its 7 x 7 dots want the pixels at 12 and 16 points; its frames are drawn once
    Accessible.ignored: true
}
