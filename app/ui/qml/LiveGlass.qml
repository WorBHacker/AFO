import QtQuick
import QtQuick.Effects

// Live glass (Design.md, Д7.2): what lies under an item, blurred as it changes, then dimmed and tinted as the frozen
// glass is (frost_dim, frost - a word on it reads at 4.5:1 over white as over black). Made only in a window drawn by
// graphics (Theme.effects), by a Loader of its owner while the owner is seen: the processor has no live blur - its
// dialogs stand on the frozen picture (Frosted.qml), its menus on their colour. `source`: what lies under it - by
// default the window's content (Main.qml's `windowContent`: the ground, the navigator, the work), never the popups'
// layer, which would look at itself; the input's card - the conversation under it. `base`: what shows where the
// source has nothing; `edge`: a hairline round it, drawn over the glass (an owner's own border is under it).
Item {
    id: glass
    objectName: "liveGlass"
    property Item source: null
    property real radius: 0
    property color base: Theme.p.window
    property color edge: "transparent"
    readonly property Item under: source || content(Window.contentItem)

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
        maskEnabled: true
        maskSource: corners
        maskThresholdMin: 0.5
        maskSpreadAtMin: 1
    }
    Rectangle {
        anchors.fill: parent
        radius: glass.radius
        color: Theme.p.frost_dim
    }
    Rectangle {
        anchors.fill: parent
        radius: glass.radius
        color: Theme.p.frost
        border.color: glass.edge
    }
}
