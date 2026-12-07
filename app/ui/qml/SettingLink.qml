import QtQuick
import QtQuick.Controls.Basic

// A row of the settings that leads further (Design.md, Д2.2, Д2.4): its name, one line under it, an arrow on the
// right; the whole row is the button - a page of the same window opens (models' settings, installing, the wizard...).
// The settings' search reads `title` and `hint` (Д2.6).
AbstractButton {
    id: link
    property string title
    property string hint
    property string iconName
    readonly property bool settingRow: true
    readonly property string more: ""

    width: parent ? parent.width : 400
    implicitHeight: Math.max(52, words.height + 24)
    hoverEnabled: true
    text: title
    Accessible.name: title

    background: Item {
        Rectangle {
            anchors.fill: parent
            anchors.margins: 4
            radius: Theme.radius.md
            color: link.down ? Theme.p.item_selected : link.hovered ? Theme.p.item_hover : "transparent"
        }
        Rectangle {  // the hairline between this row and the one above
            visible: link.y > 0
            x: 16
            width: parent.width - 32
            height: 1
            color: Theme.p.hairline
        }
    }
    contentItem: Item {
        Icon {
            id: mark
            visible: link.iconName !== ""
            x: 16
            anchors.verticalCenter: parent.verticalCenter
            name: link.iconName
            size: 16
            tint: Theme.p.text_soft
        }
        Column {
            id: words
            x: mark.visible ? mark.x + mark.width + 12 : 16
            width: parent.width - x - 40
            anchors.verticalCenter: parent.verticalCenter
            spacing: Theme.gap.xxs
            Text {
                objectName: "rowTitle"
                width: parent.width
                wrapMode: Text.Wrap
                text: link.title
                color: Theme.p.text
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.md
            }
            Text {
                objectName: "rowHint"
                width: parent.width
                visible: text !== ""
                elide: Text.ElideRight
                maximumLineCount: 1
                text: link.hint
                color: Theme.p.muted
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.sm
            }
        }
        Icon {
            anchors.right: parent.right
            anchors.rightMargin: 16
            anchors.verticalCenter: parent.verticalCenter
            name: "chevron-right"
            size: 14
            tint: Theme.p.faint
        }
    }
}
