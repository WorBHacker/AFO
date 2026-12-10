import QtQuick

// «Застывшее стекло» (Design.md, Д1.4): the ground of a dialog in the middle of the window - the window under it,
// taken once as the dialog opens, blurred, dimmed and tinted so that every word reads on whatever lies there (Frost,
// app/ui/ground.py). No live blur: the processor cannot afford it. Until the picture is made, or where none can be,
// the popup's own colour. `popup`: the dialog it is the ground of. Drawn by graphics (Д7.2) the glass is live instead -
// the window under it blurred as it changes (LiveGlass.qml), made while the dialog is seen; no picture is taken.
Rectangle {
    id: frosted
    property var popup
    radius: Theme.radius.xl
    color: Theme.p.popup
    Connections {
        target: Theme.effects ? null : frosted.popup
        function onAboutToShow() { frost.source = ""; Frost.take() }
        function onOpened() { frost.source = Frost.cut(frosted, frosted.radius) }
    }
    // opened over another window in the middle or a panel from the right (a question over the settings): its live
    // glass would show the main window under both, not the one it stands on - a hole through that one. Such a dialog
    // keeps the popup's colour, as a menu opened there does (MenuPopup.qml; problem 247, Д15.2). Frost keeps who
    // stands over the window; one on its way out no longer counts
    property bool overPopup: false
    Connections {
        target: frosted.popup
        function onAboutToShow() { frosted.overPopup = Frost.stand(frosted.popup) }
        function onAboutToHide() { Frost.leave(frosted.popup) }
    }
    Image {
        id: frost
        objectName: "frost"
        anchors.fill: parent
        cache: false
        smooth: true
    }
    Loader {
        active: Theme.effects && frosted.visible && !frosted.overPopup
        anchors.fill: parent
        // as dense as words need where the dialog's content lies (Д13)
        sourceComponent: LiveGlass {
            radius: frosted.radius
            words: frosted.popup && frosted.popup.contentItem ? [frosted.popup.contentItem] : []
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
    SoftShadow {}
}
