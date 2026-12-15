import QtQuick

// «Застывшее стекло» (Design.md, Д1.4): the ground of a dialog in the middle of the window - the window under it,
// taken once as the dialog opens, blurred, dimmed and tinted so that every word reads on whatever lies there (Frost,
// app/ui/ground.py). No live blur: the processor cannot afford it. Until the picture is made, or where none can be,
// the popup's own colour. `popup`: the dialog it is the ground of. Drawn by graphics (Д7.2) the glass is live instead -
// the window under it blurred as it changes (LiveGlass.qml), made while the dialog is seen; no picture is taken.
// On a Mac with Liquid Glass (Д15.17) a window in the middle stands in a second picture over the window's own
// (mac_layer.py), and its ground is macOS's own glass - a plate between the two pictures - under the side panel's
// tint, the slider's share of it showing through; neither a picture nor the live glass is made.
Rectangle {
    id: frosted
    property var popup
    // in the Mac's layer; `glassy` - on a plate of macOS's glass (one that comes over another keeps its colour)
    readonly property bool own: MacGlass.root !== null && popup !== undefined && popup !== null && popup.parent === MacGlass.root
    readonly property bool glassy: own && !overPopup
    // a window in the middle dims the window under it (scrim), and with it macOS's glass under itself: the tint is
    // so much thinner that the slider's share of the glass shows all the same, as through the side panel
    readonly property color dimmer: popup && popup.modal ? Theme.p.scrim : "transparent"
    readonly property real tint: Math.max(0, 1 - Theme.glass / 100 / (1 - dimmer.a))
    radius: Theme.radius.xl
    color: glassy ? Qt.alpha(Theme.p.desk_glass, tint) : Theme.p.popup
    Connections {
        target: Theme.effects ? null : frosted.popup
        function onAboutToShow() { frost.source = ""; Frost.take(Panes.number) }  // its window (66.3)
        function onOpened() { frost.source = Frost.cut(frosted, frosted.radius) }
    }
    // opened over another window in the middle or a panel from the right (a question over the settings): its live
    // glass would show the main window under both, not the one it stands on - a hole through that one. Such a dialog
    // keeps the popup's colour, as a menu opened there does (MenuPopup.qml; problem 247, Д15.2). Frost keeps who
    // stands over the window; one on its way out no longer counts
    property bool overPopup: false
    Connections {
        target: frosted.popup
        function onAboutToShow() {
            frosted.overPopup = Frost.stand(frosted.popup)
            if (frosted.own)
                MacGlass.stand(frosted, frosted.radius, !frosted.overPopup)
        }
        function onAboutToHide() { Frost.leave(frosted.popup) }
        function onClosed() { if (frosted.own) MacGlass.leave(frosted) }
    }
    Component.onDestruction: if (own && MacGlass) MacGlass.leave(frosted)
    Image {
        id: frost
        objectName: "frost"
        anchors.fill: parent
        cache: false
        smooth: true
    }
    Loader {
        active: Theme.effects && frosted.visible && !frosted.overPopup && !frosted.own
        anchors.fill: parent
        sourceComponent: LiveGlass {
            radius: frosted.radius
            scope: frosted.parent  // the dialog: its content too (Д14)
            veil: frosted.popup && frosted.popup.modal ? Theme.p.scrim : "transparent"  // the window behind it is dimmed
        }
    }
    Rectangle {
        anchors.fill: parent
        radius: frosted.radius
        color: "transparent"
        border.color: Theme.p.hairline_strong
    }
    SoftShadow { visible: !frosted.glassy }  // macOS's glass casts its own
}
