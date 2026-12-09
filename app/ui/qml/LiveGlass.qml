import QtQuick
import QtQuick.Effects

// Live glass (Design.md, Д7.2): what lies under an item, blurred as it changes, then dimmed and tinted as the frozen
// glass is (frost_dim, frost - a word on it reads at 4.5:1 over white as over black). Made only in a window drawn by
// graphics (Theme.effects), by a Loader of its owner while the owner is seen: the processor has no live blur - its
// dialogs stand on the frozen picture (Frosted.qml), its menus on their colour. `source`: what lies under it - by
// default the window's content (Main.qml's `windowContent`: the ground, the navigator, the work), never the popups'
// layer, which would look at itself; the input's card - the conversation under it. `base`: what shows where the
// source has nothing; `edge`: a hairline round it, drawn over the glass (an owner's own border is under it).
// Liquid glass (Design.md, Д11; Theme.liquid): the blur goes through shaders/liquid.frag - bent near the edge as a
// thick lens - and shaders/rim.frag lays the light its rim catches over the tint. Their .qsb are compiled once and
// kept with them: pyside6-qsb --glsl "100 es,120,150" --hlsl 50 --msl 12 -o <name>.frag.qsb <name>.frag
Item {
    id: glass
    objectName: "liveGlass"
    property Item source: null
    property real radius: 0
    property color base: Theme.p.window
    property color edge: "transparent"
    property bool liquid: Theme.liquid
    readonly property Item under: source || content(Window.contentItem)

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
    // the part of the source under the glass, at half its points: it is blurred all the same
    ShaderEffectSource {
        id: taken
        anchors.fill: parent
        sourceItem: glass.under
        sourceRect: glass.place
        textureSize: Qt.size(Math.max(1, Math.round(width / 2)), Math.max(1, Math.round(height / 2)))
        visible: false
    }
    Item {
        id: corners
        anchors.fill: parent
        layer.enabled: true
        visible: false
        Rectangle {
            anchors.fill: parent
            radius: glass.radius
        }
    }
    MultiEffect {
        objectName: "liveBlur"
        anchors.fill: parent
        source: taken
        autoPaddingEnabled: false
        blurEnabled: true
        blurMax: 32
        blur: 1
        maskEnabled: !glass.liquid // the lens cuts the corners itself
        maskSource: corners
        maskThresholdMin: 0.5
        maskSpreadAtMin: 1
        layer.enabled: glass.liquid
        layer.effect: ShaderEffect {
            objectName: "liquidLens"
            readonly property size extent: Qt.size(width, height)
            readonly property real radius: glass.radius
            readonly property real rim: Theme.gap.xl4 // the lens bends this far in from the edge
            readonly property real bend: Theme.gap.xl // a point at the very edge comes from this far in
            // the tint, drawn by the lens: whole from `clear` points in - no word stands nearer the edge (the nearest,
            // a field's or a menu row's, 10 points in) - thinner at the very edge, where the bending shows
            readonly property real clear: Theme.gap.md
            readonly property real edge_tint: 0.35
            readonly property vector4d dim: glass.premultiplied(Theme.p.frost_dim)
            readonly property vector4d frost: glass.premultiplied(Theme.p.frost)
            fragmentShader: "shaders/liquid.frag.qsb"
        }
    }
    // the tint of the plain live glass (the liquid one's lens draws its own)
    Rectangle {
        anchors.fill: parent
        radius: glass.radius
        color: Theme.p.frost_dim
        visible: !glass.liquid
    }
    Rectangle {
        anchors.fill: parent
        radius: glass.radius
        color: Theme.p.frost
        border.color: glass.edge
        visible: !glass.liquid
    }
    // the light the liquid glass's rim catches: over the tint, within a few points of the edge, where no word stands
    Loader {
        anchors.fill: parent
        active: glass.liquid
        sourceComponent: ShaderEffect {
            objectName: "liquidRim"
            readonly property size extent: Qt.size(width, height)
            readonly property real radius: glass.radius
            readonly property real glow: Theme.gap.md
            readonly property real strength: Theme.p.dark ? 0.32 : 0.9
            readonly property color light: "#ffffff"
            fragmentShader: "shaders/rim.frag.qsb"
        }
    }
}
