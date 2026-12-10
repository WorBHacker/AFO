import QtQuick

// The processor's soft edge of what scrolls (Design.md, Д15.8; the user, 2026-12-10: «В режиме «Процессор» … плавного
// ухода нет»). The processor has no layers' shaders (EdgeFade.qml fades the area itself where graphics draw), so the
// colour of what the area lies on is laid over its edge - whole at the edge, none `reach` points in: at its top as far
// as it has been scrolled from its start, at its bottom as far as is left to its end, nothing at an end it stands at.
// The grounds the processor draws are even (a sheet's frozen glass 33,29,41 from its top to its bottom; the panel
// within four steps of 255), so one colour meets them: `tone` - the work area's own by default, `onPanel` on the side
// panel, `onFrost` on a window's or a sheet's frozen glass. Inside the area it stands over:
//     EdgeShade { parent: <the scroll area>; scrolled: <the scroll area>; tone: onPanel }
// `round`: the area ends at the rounded lower corners of what it lies on (a window in the middle, the inspector) -
// the colour keeps inside them (Д15.10: laid square, it stood past the corners as two dark wedges).
Item {
    id: shade
    property Flickable scrolled: null
    property color tone: Theme.p.window
    property real reach: Theme.gap.xl3
    property real round: 0
    readonly property color onPanel: Qt.alpha(Theme.p.glass, 1)
    // the window under a dialog, dimmed and tinted as its frozen glass is made (ground.py's frosted)
    readonly property color onFrost: Qt.tint(Qt.tint(Theme.p.window, Theme.p.frost_dim), Theme.p.frost)
    readonly property real upper: scrolled ? Math.max(0, Math.min(reach, scrolled.contentY - scrolled.originY)) : 0
    readonly property real lower: scrolled ? Math.max(0, Math.min(reach, scrolled.originY + scrolled.contentHeight
                                                                             - scrolled.contentY - scrolled.height)) : 0
    anchors.fill: parent
    z: 2
    visible: !Theme.effects

    Rectangle {
        objectName: "edgeShadeUpper"
        visible: shade.upper > 0
        width: parent.width
        height: shade.upper
        gradient: Gradient {
            GradientStop { position: 0; color: shade.tone }
            GradientStop { position: 1; color: Qt.alpha(shade.tone, 0) }
        }
    }
    Item {  // its lower part: the band alone is seen of a sheet as large as the area, rounded as the area ends
        objectName: "edgeShadeLower"
        visible: shade.lower > 0
        y: parent.height - height
        width: parent.width
        height: shade.lower
        clip: shade.round > 0
        Rectangle {
            id: band
            readonly property real tall: shade.round > 0 ? Math.max(shade.height, 2 * shade.round) : parent.height
            y: parent.height - height
            width: parent.width
            height: tall
            radius: shade.round
            gradient: Gradient {
                GradientStop { position: 0; color: Qt.alpha(shade.tone, 0) }
                GradientStop { position: 1 - shade.lower / Math.max(1, band.tall); color: Qt.alpha(shade.tone, 0) }
                GradientStop { position: 1; color: shade.tone }
            }
        }
    }
}
