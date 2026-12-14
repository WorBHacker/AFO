import QtQuick
import QtQuick.Controls.Basic

// A compact control in the composer: icon, label, a chevron when it opens a menu. It is never wider than the row that
// holds it: a long name ends in «…», the whole of it in a tooltip.
AbstractButton {
    id: chip
    property string iconName
    property bool menu: true
    property bool active: false
    implicitHeight: 30
    readonly property real room: parent && parent.width > 0 ? parent.width : Infinity
    readonly property real around: (iconName !== "" ? 21 : 0) + (menu ? 19 : 0) + 20
    implicitWidth: Math.min(label.implicitWidth + around, room)
    hoverEnabled: true
    ToolTip.visible: hovered && label.truncated
    ToolTip.text: text
    // a lit glass shape, as the window's buttons (PlainButton.qml, Д15.3): lighter at the top than at the bottom,
    // see-through over the input's card; `tone` is what its state lays on that - under the mouse or chosen, evenly.
    // A bead of glass, its rim lit where graphics draw the window (Bead.qml, Д15.7)
    background: Bead {
        id: ground
        scale: chip.down && !Theme.still ? 0.96 : 1  // held down, the glass gives way (Д15.4)
        readonly property color tone: chip.active ? Theme.p.item_selected : (chip.hovered ? Theme.p.item_hover : "transparent")
        fill: Qt.tint(Theme.p.glass_button, tone)
        low: chip.active || chip.hovered ? fill : Theme.p.glass_button_low
        edge: chip.active ? Theme.p.hairline_strong : Theme.p.hairline
        lit: chip.hovered
    }
    contentItem: Item {
        Row {
            id: row
            anchors.centerIn: parent
            spacing: Theme.gap.sm
            Icon { name: chip.iconName; visible: chip.iconName !== ""; size: 15; anchors.verticalCenter: parent.verticalCenter }
            Text {
                id: label
                width: Math.max(0, Math.min(implicitWidth, chip.width - chip.around))
                elide: Text.ElideRight
                text: chip.text
                textFormat: Text.PlainText
                color: Theme.p.text_soft
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.md
                anchors.verticalCenter: parent.verticalCenter
            }
            Icon { name: "chevron-down"; visible: chip.menu; size: 13; anchors.verticalCenter: parent.verticalCenter }
        }
    }
}
