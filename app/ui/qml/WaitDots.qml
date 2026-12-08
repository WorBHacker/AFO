import QtQuick

// The dots of a wait put into a Text (Design.md, Д10.3): they stand before its first line - the Text gives them room,
// `leftPadding: dots.room` (0 while they are not shown); in a centred Text, just before its words. `above`: in an
// empty place, the large dots over the words, in the middle (the Text gives them `topPadding: dots.room`).
// Shown while the line's words end in «…» - a line the window's Python fills says a wait so («Сохраняю…», «Подбор:
// спрашиваю хаб…»); a line that says something else besides, its own `visible`.
DotLoader {
    id: dots
    property bool above: false
    property Item line: parent  // the Text it stands in (from a Loader: the Loader's parent)
    visible: !!line && String(line.text).endsWith("…")
    readonly property real room: visible ? (above ? height : width) + Theme.gap.md : 0
    FontMetrics { id: metrics; font: dots.line ? dots.line.font : Qt.application.font }
    // the words' first line: a centred Text puts them in the middle of what is left beside the dots
    readonly property real wordsLeft: line && line.horizontalAlignment === Text.AlignHCenter
                                 ? (line.width - line.leftPadding - line.rightPadding - line.contentWidth) / 2 : 0
    readonly property real wordsTop: !line ? 0
        : line.topPadding + (line.verticalAlignment === Text.AlignVCenter
                             ? (line.height - line.topPadding - line.bottomPadding - line.contentHeight) / 2 : 0)
    x: !line ? 0 : above ? Math.round((line.width - width) / 2) : Math.round(Math.max(0, wordsLeft))
    y: !line ? 0 : above ? Math.round(wordsTop - room) : Math.round(wordsTop + (metrics.height - height) / 2)
}
