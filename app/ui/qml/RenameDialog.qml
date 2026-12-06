import QtQuick
import QtQuick.Controls.Basic

// Rename a chat: the current title selected, Enter saves, Esc cancels.
Popup {
    id: dialog
    objectName: "renameDialog"
    property string chatId

    function openFor(id) {
        chatId = id
        open()
    }

    parent: Overlay.overlay
    anchors.centerIn: parent
    width: 420
    padding: 20
    modal: true
    focus: true
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
    Overlay.modal: Rectangle { color: Theme.dark ? Qt.rgba(0.02, 0.02, 0.03, 0.55) : Qt.rgba(0.1, 0.1, 0.12, 0.22) }
    onOpened: {
        title.text = App.chatTitle(chatId)
        title.selectAll()
        title.forceActiveFocus()
    }
    function save() {
        if (title.text.trim() === "") return  // Enter in an empty field, as the button: a chat keeps a title
        App.renameChat(chatId, title.text)
        close()
    }

    background: Rectangle {
        radius: Theme.radius.xl
        color: Theme.p.popup
        border.color: Theme.p.hairline_strong
        SoftShadow { corner: 10 }
    }
    contentItem: Column {
        spacing: Theme.gap.xl2
        Text {
            text: qsTr("Переименовать чат")
            color: Theme.p.text
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.xl
            font.weight: Font.DemiBold
        }
        Field {
            id: title
            objectName: "renameTitle"
            width: dialog.availableWidth
            onAccepted: dialog.save()
        }
        Row {
            anchors.right: parent.right
            spacing: Theme.gap.md
            PlainButton { text: qsTr("Отмена"); onClicked: dialog.close() }
            PlainButton { kind: "primary"; text: qsTr("Сохранить"); enabled: title.text.trim() !== ""; onClicked: dialog.save() }
        }
    }
}
