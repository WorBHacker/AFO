import QtQuick
import QtQuick.Controls.Basic

// A flat round button with an icon: a mark alone at rest; under the mouse - a bead of glass lit evenly, as the
// window's buttons there (PlainButton.qml, Д15.3; Bead.qml, Д15.7).
AbstractButton {
    id: button
    property string iconName
    property color tint: Theme.p.muted
    property color hoverColour: Theme.p.item_hover
    property color hoverTint: Theme.p.text
    property string tip
    implicitWidth: 30
    implicitHeight: 30
    hoverEnabled: true
    background: Bead {
        fill: button.hovered ? Qt.tint(Theme.p.glass_button, button.hoverColour) : "transparent"
        edge: button.hovered ? Theme.p.hairline : "transparent"
        lit: button.hovered
    }
    contentItem: Item {
        Icon { anchors.centerIn: parent; name: button.iconName; tint: button.hovered ? button.hoverTint : button.tint }
    }
    ToolTip.visible: tip !== "" && hovered
    ToolTip.delay: 600
    ToolTip.text: tip
}
