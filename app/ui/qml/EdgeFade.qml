import QtQuick

// What scrolls goes out softly at the edge it scrolls under (Design.md, Д15.7; the user, 2026-12-10: «нужно плавный
// уход в верх а не резкий» - a film's form cut straight under «Вручную | Режиссёр», a page of the settings under its
// title). A scroll area's layer drawn through shaders/fade.frag: it fades to nothing at its top as far as it has
// been scrolled from its start, at its bottom as far as is left to its end - `reach` points at most, none at an end
// it stands at: the first and the last row are whole there. Where graphics draw the window:
//     layer.enabled: Theme.effects
//     layer.effect: EdgeFade { scrolled: <the scroll area> }
// The processor has no layers' shaders: it cuts the area straight, as before.
ShaderEffect {
    property Flickable scrolled: null  // not «flick»: that is the areas' usual id, and here it would mean this
    property real reach: Theme.gap.xl3
    readonly property real tall: height
    readonly property real upper: scrolled ? Math.max(0, Math.min(reach, scrolled.contentY - scrolled.originY)) : 0
    readonly property real lower: scrolled ? Math.max(0, Math.min(reach, scrolled.originY + scrolled.contentHeight
                                                                             - scrolled.contentY - scrolled.height)) : 0
    // by this file's own place: a bare name is looked for beside the file that uses the fade, not beside the fade
    fragmentShader: Qt.resolvedUrl("shaders/fade.frag.qsb")
}
