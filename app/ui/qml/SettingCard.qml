import QtQuick

// The settings' rows put together (Design.md, Д2.2): a card - rounded, a hairline between its rows - with a small
// heading over it if it has one. Its rows are SettingRow, SettingLink or anything a page's width wide.
Column {
    id: card
    property string title
    default property alias rows: list.data
    width: parent ? parent.width : 400
    spacing: Theme.gap.sm

    Text {
        visible: card.title !== ""
        leftPadding: 4
        text: card.title
        color: Theme.p.faint
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.sm
        font.weight: Font.DemiBold
    }
    Rectangle {
        width: parent.width
        height: list.height
        radius: Theme.radius.lg
        color: Theme.p.card
        border.color: Theme.p.hairline
        Column {
            id: list
            width: parent.width
        }
    }
}
