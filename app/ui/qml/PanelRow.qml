import QtQuick

// A row of ComposerPanel: its name on the left, its control (a chip, a switch) on the right of it, the room left.
Item {
    id: row
    property string label
    default property alias control: place.data
    width: parent ? parent.width : 300
    height: Math.max(30, place.childrenRect.height)
    Text {
        id: name
        width: 120
        anchors.verticalCenter: parent.verticalCenter
        elide: Text.ElideRight
        text: row.label
        color: Theme.p.muted
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.sm
        font.weight: Font.DemiBold
    }
    Item {
        id: place
        x: name.width + 10
        width: row.width - x
        height: childrenRect.height
        anchors.verticalCenter: parent.verticalCenter
    }
}
