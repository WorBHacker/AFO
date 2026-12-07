import QtQuick

// «Застывшее стекло» (Design.md, Д1.4): the ground of a dialog in the middle of the window - the window under it,
// taken once as the dialog opens, blurred, dimmed and tinted so that every word reads on whatever lies there (Frost,
// app/ui/ground.py). No live blur: the processor cannot afford it. Until the picture is made, or where none can be,
// the popup's own colour. `popup`: the dialog it is the ground of.
Rectangle {
    id: frosted
    property var popup
    radius: Theme.radius.xl
    color: Theme.p.popup
    Connections {
        target: frosted.popup
        function onAboutToShow() { frost.source = ""; Frost.take() }
        function onOpened() { frost.source = Frost.cut(frosted, frosted.radius) }
    }
    Image {
        id: frost
        objectName: "frost"
        anchors.fill: parent
        cache: false
        smooth: true
    }
    Rectangle {
        anchors.fill: parent
        radius: frosted.radius
        color: "transparent"
        border.color: Theme.p.hairline_strong
    }
    SoftShadow {}
}
