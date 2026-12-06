import QtQuick
import QtQuick.Controls.Basic

// A text button: kind "primary" (accent), "plain" (outlined) or "danger" (error outline), with an optional icon.
// `maxWidth`: for a label made of data - the room there is; past it the label ends in «…», the whole of it in a tooltip.
AbstractButton {
    id: button
    property string kind: "plain"
    property string iconName
    implicitHeight: 32
    property real maxWidth: Infinity
    readonly property real around: (iconName !== "" ? 23 : 0) + 28
    implicitWidth: Math.min(label.implicitWidth + around, maxWidth)
    hoverEnabled: true
    ToolTip.visible: hovered && label.truncated
    ToolTip.text: text
    opacity: enabled ? 1 : 0.5
    // held down - its own ground, before the one under the mouse (0.1.15 step 8а: a click is seen on the button)
    background: Rectangle {
        radius: Theme.radius.md
        color: button.kind === "primary"
               ? (button.down ? Qt.darker(Theme.p.accent_hover, 1.15) : button.hovered ? Theme.p.accent_hover : Theme.p.accent_fill)
               : (button.down ? Theme.p.item_selected : button.hovered ? Theme.p.item_hover : "transparent")
        border.color: button.kind === "primary" ? "transparent"
                      : button.kind === "danger" ? Theme.p.error_line : Theme.p.hairline_strong
    }
    contentItem: Item {
        Row {
            id: row
            anchors.centerIn: parent
            spacing: Theme.gap.md
            Icon {
                visible: button.iconName !== ""
                name: button.iconName
                size: 15
                tint: button.kind === "primary" ? Theme.p.on_accent : button.kind === "danger" ? Theme.p.error : Theme.p.text_soft
                anchors.verticalCenter: parent.verticalCenter
            }
            Text {
                id: label
                // a tight button keeps its word whole; one that has to be cut keeps its margins
                width: Math.max(0, implicitWidth <= button.width - button.around + 20 ? implicitWidth : button.width - button.around)
                elide: Text.ElideRight
                text: button.text
                color: button.kind === "primary" ? Theme.p.on_accent : button.kind === "danger" ? Theme.p.error : Theme.p.text
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.md
                font.weight: button.kind === "primary" ? Font.DemiBold : Font.Normal
                anchors.verticalCenter: parent.verticalCenter
            }
        }
    }
}
