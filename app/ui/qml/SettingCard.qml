import QtQuick

// The settings' rows put together (Design.md, Д2.2): a card - rounded, a hairline between its rows - with a small
// heading over it if it has one. Its rows are SettingRow, SettingLink or anything a page's width wide. `danger`: what
// cannot be taken back (Д2.5) - the heading and the outline in the error colour; such a card stands at a page's bottom.
Column {
    id: card
    property string title
    property bool danger: false
    default property alias rows: list.data
    width: parent ? parent.width : 400
    spacing: Theme.gap.sm

    Text {
        visible: card.title !== ""
        leftPadding: 4
        text: card.title
        color: card.danger ? Theme.p.error : Theme.p.faint
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.sm
        font.weight: Font.DemiBold
    }
    Rectangle {
        width: parent.width
        height: list.height
        radius: Theme.radius.lg
        color: Theme.p.card
        border.color: card.danger ? Theme.p.error_line : Theme.p.hairline
        Column {
            id: list
            width: parent.width
        }
    }
}
