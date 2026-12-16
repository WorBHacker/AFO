import QtQuick
import QtQuick.Controls.Basic

// (70.2) The empty chat's cards (app/ui/scenarios_view.py, `Scenarios`): what can be done here right now - each with
// what it takes («секунды», «около 20 с») and whether it is ready: «Готово», «Через облако», «Скачать 4,7 ГБ» (it leads
// to the wizard's install), «На этом компьютере нельзя». A press prepares the scenario in the input; «На примере» on a
// quick one sends it with its example at once. «Скрыть» puts the cards away (the palette's «Что умеет AFO» brings them
// back). Two cards a row in an area of 480 points, up to four in a wide one.
Column {
    id: cards
    objectName: "scenarioCards"
    property real room: 760  // the width it may take
    readonly property int across: room >= 920 ? 4 : room >= 680 ? 3 : 2
    readonly property real cardWidth: Math.floor((room - (across - 1) * Theme.gap.md) / across)
    width: room
    spacing: Theme.gap.lg

    Text {
        width: parent.width
        horizontalAlignment: Text.AlignHCenter
        text: qsTr("Что можно сделать прямо сейчас")
        color: Theme.p.text_soft
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.xl
        font.weight: Font.Light
    }
    Flow {
        width: parent.width
        spacing: Theme.gap.md
        Repeater {
            model: Scenarios.cards
            delegate: AbstractButton {
                id: card
                required property var modelData
                objectName: "scenario_" + modelData.id
                width: cards.cardWidth
                height: 128
                hoverEnabled: true
                enabled: modelData.state !== "impossible"
                onClicked: Scenarios.run(modelData.id)
                background: Rectangle {
                    radius: Theme.radius.lg
                    color: card.hovered ? Theme.p.item_hover : Theme.p.card
                    border.color: Theme.p.hairline
                }
                contentItem: Item {
                    Column {
                        x: 12
                        y: 10
                        width: parent.width - 24
                        spacing: Theme.gap.xs
                        Row {
                            spacing: Theme.gap.sm
                            Icon { name: card.modelData.icon; size: 15; tint: Theme.p.accent; anchors.verticalCenter: parent.verticalCenter }
                            Text {
                                width: Math.min(implicitWidth, card.width - 50)
                                text: card.modelData.title
                                elide: Text.ElideRight
                                color: Theme.p.text
                                font.family: Theme.uiFont
                                font.pixelSize: Theme.font.md
                                font.weight: Font.DemiBold
                            }
                        }
                        Text {
                            width: parent.width
                            height: 34
                            text: card.modelData.hint
                            wrapMode: Text.Wrap
                            maximumLineCount: 2
                            elide: Text.ElideRight
                            color: Theme.p.text_soft
                            font.family: Theme.uiFont
                            font.pixelSize: Theme.font.sm
                        }
                        Text {
                            objectName: "scenarioState"
                            width: parent.width
                            text: card.modelData.words + " · " + card.modelData.time
                            elide: Text.ElideRight
                            color: card.modelData.state === "ready" ? Theme.p.ok
                                   : card.modelData.state === "impossible" ? Theme.p.faint : Theme.p.warn
                            font.family: Theme.uiFont
                            font.pixelSize: Theme.font.xs
                        }
                    }
                    PlainButton {
                        objectName: "scenarioExample"
                        visible: card.modelData.quick
                        anchors.right: parent.right
                        anchors.bottom: parent.bottom
                        anchors.margins: 8
                        text: qsTr("На примере")
                        onClicked: Scenarios.tryExample(card.modelData.id)
                    }
                }
                ToolTip.visible: hovered && card.modelData.why !== ""
                ToolTip.delay: 600
                ToolTip.text: card.modelData.why
            }
        }
    }
    Text {
        objectName: "scenariosHide"
        anchors.horizontalCenter: parent.horizontalCenter
        text: qsTr("Скрыть")
        color: Theme.p.faint
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.sm
        MouseArea {
            anchors.fill: parent
            cursorShape: Qt.PointingHandCursor
            onClicked: Scenarios.hide()
        }
    }
}
