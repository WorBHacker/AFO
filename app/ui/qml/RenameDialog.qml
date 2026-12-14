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

    parent: MacGlass.root ? MacGlass.root : Overlay.overlay  // a Mac: the layer on macOS's glass (Д15.17)
    anchors.centerIn: parent
    width: 420
    padding: 20
    modal: true
    focus: true
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
    Overlay.modal: Rectangle { color: Theme.p.scrim }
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

    background: Frosted { popup: dialog }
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
            maximumLength: 200  // the hub's limit of a title: a longer one was refused with the sheet closed (Ч60)
            onAccepted: dialog.save()
        }
        Row {
            anchors.right: parent.right
            spacing: Theme.gap.md
            PlainButton { text: qsTr("Отмена"); onClicked: dialog.close() }
            PlainButton { kind: "primary"; text: qsTr("Сохранить"); waitsFor: title; onClicked: dialog.save() }
        }
    }
}
