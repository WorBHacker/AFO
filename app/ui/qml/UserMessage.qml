import QtQuick
import QtQuick.Controls.Basic

// The user's message: a card on the right; the files and pictures sent with it under its text.
Item {
    id: message
    property var row: ({})  // read as row?.x: while a delegate is torn down, its row is null for a moment
    property int rowIndex: -1
    readonly property var files: message.row?.files || []
    implicitHeight: bubble.height
    HoverHandler { id: hover }
    IconButton {  // (94.3) «Сохранить как запрос»: the message kept under a name, called later by «/»
        objectName: "saveAsPrompt"
        anchors.right: bubble.left
        anchors.rightMargin: 6
        anchors.verticalCenter: bubble.verticalCenter
        visible: (hover.hovered || hovered) && (message.row?.text || "") !== ""
        iconName: "plus"
        tip: qsTr("Сохранить как запрос")
        onClicked: { promptName.text = ""; saveDialog.open() }
    }
    Popup {
        id: saveDialog
        modal: true
        padding: 14
        width: 300
        x: Math.max(0, bubble.x - width - 8)
        background: Rectangle { radius: Theme.radius.lg; color: Theme.p.card; border.color: Theme.p.hairline }
        contentItem: Column {
            spacing: Theme.gap.sm
            Field { id: promptName; objectName: "promptName"; width: parent.width; placeholderText: qsTr("Имя для вызова через /") }
            Row {
                spacing: Theme.gap.sm
                PlainButton {
                    kind: "primary"
                    text: qsTr("Сохранить как запрос")
                    enabled: promptName.text.trim() !== ""
                    onClicked: { Prompts.saveFrom(message.row?.text || "", promptName.text); saveDialog.close() }
                }
                PlainButton { text: qsTr("Отмена"); onClicked: saveDialog.close() }
            }
        }
    }
    function reused() { body.deselect() }  // the chat's row now shows another message (ChatView.reuseItems)
    Rectangle {
        id: bubble
        anchors.right: parent.right
        width: Math.min(message.width * 0.8, Math.max(body.visible ? body.implicitWidth : 0, sent.implicitWidth) + 32)
        height: column.height + 24
        radius: Theme.radius.lg
        color: Theme.p.card
        border.color: Theme.p.hairline
        Column {
            id: column
            x: 16
            y: 12
            width: parent.width - 32
            spacing: Theme.gap.md
            TextEdit {
                id: body
                visible: text !== ""
                width: Math.min(message.width * 0.8 - 32, implicitWidth)
                readOnly: true
                selectByMouse: true
                textFormat: TextEdit.PlainText
                wrapMode: TextEdit.Wrap
                text: message.row?.text || ""
                color: Theme.p.text
                selectionColor: Theme.p.selection
                selectedTextColor: Theme.p.text
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.lg
            }
            Flow {
                id: sent
                objectName: "sentFiles"
                visible: message.files.length > 0
                width: parent.width
                spacing: Theme.gap.sm
                Repeater {
                    model: message.files
                    delegate: Rectangle {
                        required property var modelData
                        width: fileRow.implicitWidth + 16
                        height: 24
                        radius: Theme.radius.md
                        color: Theme.p.item_hover
                        Row {
                            id: fileRow
                            x: 8
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: Theme.gap.sm
                            Icon {
                                name: modelData.picture ? "image" : "file"
                                size: 13
                                tint: Theme.p.text_soft
                                anchors.verticalCenter: parent.verticalCenter
                            }
                            Text {
                                text: modelData.name
                                textFormat: Text.PlainText
                                color: Theme.p.text_soft
                                font.family: Theme.uiFont
                                font.pixelSize: Theme.font.sm
                                elide: Text.ElideMiddle
                                width: Math.min(implicitWidth, 260)
                                anchors.verticalCenter: parent.verticalCenter
                            }
                        }
                    }
                }
            }
        }
    }
}
