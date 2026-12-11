import QtQuick
import QtQuick.Effects

// Live glass (Design.md, Д7.2, Д11, Д13, Д15.7): what lies under an item, as it changes, seen through liquid glass. Made
// only in a window drawn by graphics (Theme.effects), by a Loader of its owner while the owner is seen: the processor
// has no live blur - its dialogs stand on the frozen picture (Frosted.qml), its menus on their colour. `source`: what
// lies under it - by default the window's content (Main.qml's `windowContent`: the ground, the navigator, the work),
// never the popups' layer, which would look at itself; the input's card - the conversation under it. `base`: what shows
// where the source has nothing; `edge`: a hairline round it, drawn over the glass (an owner's own border is under it).
// `scope`: what its rows stand in - the mouse is followed there, over them too (none: the glass itself). `Theme.glass` %
// of what lies under it shows through (the person's «Прозрачность стекла»), the same all over the glass, its brightness
// kept where every colour of words reads on it (palette.liquid_band) - words need no ground of their own.
// shaders/liquid.frag tints the picture, bends it near the edge as a thick lens and lights the edge; shaders/rim.frag
// lays the thin light its rim catches over that, brighter by the mouse. Coming, the lens bends harder for a moment and
// settles (Theme.move: none with less motion).
// Д15.2 (the shots of 2026-12-10, problems 245-246): the picture is taken at a quarter of its points and blurred hard -
// through the glass of Д13 the words under it could be read between its own rows, and along its edge they stood
// sharp, cut and magnified.
// Д15.7 (the user, 2026-12-10): the glass knew where words lay on it (a mask of its content) and was denser there than
// between them - seen as matte spots under every word and icon, as lit plates under the rows of the search window, as
// a window within the settings window: «какой-то матовое поверхность нужно это убрать нужно сделать чистым». No mask
// now: one glass under words and between them.
// Д15.14 (the user, 2026-12-11, the slider at its end: «вообще эффекта стекла не видно цвета обекта под ним»): the
// picture under the glass is drawn more colourful (Theme.glassVivid) - blurred hard and dimmed into the band, a
// thing's colour was all but gone -, and past the usual share the band widens to the slider's end
// (Theme.glassBandWide): the glass may be brighter there, the main words still read on it.
// The shaders' .qsb are compiled once and kept with them - Direct3D's part ready made (-c: fxc.exe of the Windows SDK
// on PATH), so that no window compiles it as it first shows the glass:
//     pyside6-qsb --glsl "100 es,120,150" --hlsl 50 --msl 12 -c -o <name>.frag.qsb <name>.frag
Item {
    id: glass
    objectName: "liveGlass"
    property Item source: null
    property real radius: 0
    property color base: Theme.p.window
    property color edge: "transparent"
    // what dims the window behind its owner (a dialog's Overlay.modal): what the glass shows is dimmed so too - the
    // picture of the window's content is taken without it, and showed through brighter than the window round the
    // dialog, as light spots (the user, 2026-12-10)
    property color veil: "transparent"
    property Item scope: null
    // its side is held to be dragged: its rim's light stands there and runs along that side (GlassRim.qml)
    property bool beam: false
    property point beamAt: Qt.point(0, 0)
    readonly property Item under: source || content(Window.contentItem)
    // coming: 1, settling to 0 - the lens bends harder meanwhile
    property real wobble: 1
    NumberAnimation on wobble {
        objectName: "liquidWobble"
        to: 0
        duration: Theme.move.gather
        easing.type: Easing.OutElastic
        easing.amplitude: 1
        easing.period: 0.45
    }

    function premultiplied(colour) {
        const c = Qt.color(colour)
        return Qt.vector4d(c.r * c.a, c.g * c.a, c.b * c.a, c.a)
    }
    function content(top) {
        if (!top)
            return null
        for (const child of top.children) {
            if (child.objectName === "windowContent")
                return child
        }
        return null
    }
    // its place in `under`'s points, worked out again when it or any item it stands in moves, grows or scales (a
    // window's spring): what the blur shows is what lies under it now. The items' places are read for that alone
    readonly property rect place: {
        for (let item = glass; item; item = item.parent)
            item.x + item.y + item.width + item.height + item.scale
        if (!under)
            return Qt.rect(0, 0, 0, 0)
        for (let item = under; item; item = item.parent)
            item.x + item.y
        const from = glass.mapToItem(under, 0, 0), to = glass.mapToItem(under, glass.width, glass.height)
        return Qt.rect(from.x, from.y, to.x - from.x, to.y - from.y)
    }

    Rectangle {
        anchors.fill: parent
        radius: glass.radius
        color: glass.base
    }
    // the part of the source under the glass, at a quarter of its points - soft: a word in it is a smudge - for the
    // blur to work on
    ShaderEffectSource {
        id: taken
        objectName: "liquidTaken"
        anchors.fill: parent
        sourceItem: glass.under
        sourceRect: glass.place
        textureSize: Qt.size(Math.max(1, Math.round(width / 4)), Math.max(1, Math.round(height / 4)))
        visible: false
    }
    MultiEffect {
        id: blurred
        objectName: "liveBlur"
        anchors.fill: parent
        source: taken
        autoPaddingEnabled: false
        blurEnabled: true
        blurMax: 64  // hard: a line of words under the glass is a soft spot, no letter of it is left
        blur: 1.0
        layer.enabled: true // the lens cuts the corners itself
        layer.effect: ShaderEffect {
            objectName: "liquidLens"
            readonly property size extent: Qt.size(width, height)
            readonly property real radius: glass.radius
            // the lens bends this far in; the point at the very edge is taken from this far in - gently, at most 1.7
            // times larger at the very edge: 28 points turned a word under the edge over and into a rainbow (the user,
            // 2026-12-10, Д13.7)
            readonly property real rim: (Theme.gap.xl5 + Theme.gap.lg) * (1 + 0.3 * glass.wobble)
            readonly property real bend: Theme.gap.md * (1 + 0.8 * glass.wobble)
            // no word stands nearer the edge than this (the nearest, a field's or a menu row's, 10 points in): the
            // edge's light and shade lie there
            readonly property real clear: Theme.gap.md
            readonly property real share: Theme.glass / 100
            // the glass's own light at its top - «Ночь»'s glass is all but the window's colour, over a flat ground it
            // was not seen (problem 244) - and the light its edge catches. The numbers are the palette's: its test of
            // the words on the glass counts with them
            readonly property real sheen: Theme.glassSheen
            readonly property real gleam: Theme.glassGleam
            // past the usual share the band widens, to the wide one at the slider's end
            readonly property real wider: Math.max(0, Math.min(1, (Theme.glass - Theme.glassBounds.usual)
                                                                / Math.max(1, Theme.glassBounds.to - Theme.glassBounds.usual)))
            readonly property point band: Qt.point(Theme.glassBand[0] + (Theme.glassBandWide[0] - Theme.glassBand[0]) * wider,
                                                   Theme.glassBand[1] + (Theme.glassBandWide[1] - Theme.glassBand[1]) * wider)
            readonly property real vivid: Theme.glassVivid
            readonly property vector4d dim: glass.premultiplied(Theme.p.frost_dim)
            readonly property vector4d frost: glass.premultiplied(Theme.p.frost)
            readonly property vector4d ground: glass.premultiplied(glass.base)
            readonly property vector4d veil: glass.premultiplied(glass.veil)
            fragmentShader: "shaders/liquid.frag.qsb"
        }
    }
    // the light the glass's rim catches (GlassRim.qml): over the tint, within a few points of the edge, by the mouse
    // a brighter one; a little of its colour from the blurred picture
    GlassRim {
        anchors.fill: parent
        radius: glass.radius
        scope: glass.scope || glass
        seen: blurred
        beam: glass.beam
        beamAt: glass.beamAt
    }
    Rectangle {
        objectName: "glassEdge"
        anchors.fill: parent
        radius: glass.radius
        color: "transparent"
        border.color: glass.edge
        visible: glass.edge.a > 0
    }
}
