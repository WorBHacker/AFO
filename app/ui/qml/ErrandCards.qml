import QtQuick
import QtQuick.Controls.Basic

// (75.7) The ready errands (`Errands.builtin`): on the agent's empty screen one chip - the screen fits the narrowest
// window -, the cards in a popup: what each does, what it needs that is not here («нужна почта»); «Добавить» makes it
// the person's own, turned off till its blanks are filled.
Item {
    id: cards
    objectName: "errandCards"
    visible: Errands.builtin.length > 0
    implicitHeight: chip.implicitHeight
    implicitWidth: chip.implicitWidth

    Chip {
        id: chip
        objectName: "errandChip"
        iconName: "bolt"
        menu: false
        text: qsTr("Готовые дела · %1").arg(Errands.builtin.length)
        onClicked: shelf.open()
    }
    Popup {
        id: shelf
        objectName: "errandShelf"
        modal: true
        parent: Overlay.overlay
        anchors.centerIn: parent
        width: Math.min(600, (parent ? parent.width : 640) - 48)
        height: Math.min(flow.implicitHeight + 72, (parent ? parent.height : 600) - 48)
        padding: 16
        background: Rectangle { radius: Theme.radius.lg; color: Theme.p.card; border.color: Theme.p.hairline }
        Text {
            id: heading
            text: qsTr("Готовые дела")
            color: Theme.p.text
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.lg
            font.weight: Font.DemiBold
        }
        Flickable {
            y: heading.height + Theme.gap.md
            width: parent.width
            height: parent.height - y
            contentHeight: flow.implicitHeight
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ThinScrollBar {}
            Flow {
                id: flow
                width: parent.width
                spacing: Theme.gap.sm
                // (Д16.5) the cards fill the row evenly and are of one height: side by side, two of different heights
                // put their «Добавить» at different heights, and the row stood off its middle
                readonly property int columns: Math.max(1, Math.floor((width + spacing) / (250 + spacing)))
                readonly property real cardWidth: Math.floor((width - (columns - 1) * spacing) / columns)
                readonly property real tallest: {
                    let most = 0
                    for (let i = 0; i < children.length; ++i)
                        if (children[i].natural !== undefined)
                            most = Math.max(most, children[i].natural)
                    return most
                }
                Repeater {
                    model: Errands.builtin
                    delegate: Rectangle {
                        id: card
                        required property var modelData
                        objectName: "errand_" + modelData.id
                        readonly property real natural: texts.implicitHeight + addButton.height + 30
                        width: flow.cardWidth
                        height: Math.max(natural, flow.tallest)
                        radius: Theme.radius.lg
                        color: Theme.p.window
                        border.color: Theme.p.hairline
                        Column {
                            id: texts
                            x: 10
                            y: 10
                            width: parent.width - 20
                            spacing: Theme.gap.xs
                            Text {
                                width: parent.width
                                wrapMode: Text.Wrap
                                text: card.modelData.title
                                color: Theme.p.text
                                font.family: Theme.uiFont
                                font.pixelSize: Theme.font.md
                                font.weight: Font.DemiBold
                            }
                            Text {
                                width: parent.width
                                wrapMode: Text.Wrap
                                maximumLineCount: 3
                                elide: Text.ElideRight
                                text: card.modelData.goalShown  // the blanks by their names (Д16.3)
                                color: Theme.p.text_soft
                                font.family: Theme.uiFont
                                font.pixelSize: Theme.font.sm
                            }
                            Text {
                                visible: card.modelData.missing.length > 0
                                width: parent.width
                                wrapMode: Text.Wrap
                                text: card.modelData.needText  // «Нужна почта» - «Нужно: нужна почта» said it twice
                                color: Theme.p.warn
                                font.family: Theme.uiFont
                                font.pixelSize: Theme.font.xs
                            }
                        }
                        PlainButton {  // at the card's foot: in a row of cards the buttons stand on one line
                            id: addButton
                            objectName: "errandAdd_" + card.modelData.id
                            x: 10
                            y: card.height - height - 10
                            enabled: !card.modelData.added
                            text: card.modelData.added ? qsTr("Добавлено") : qsTr("Добавить")
                            onClicked: Errands.addBuiltin(card.modelData.id)
                        }
                    }
                }
            }
        }
    }
}
