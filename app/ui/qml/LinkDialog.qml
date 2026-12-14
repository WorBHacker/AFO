import QtQuick
import QtQuick.Controls.Basic

// «Файл по ссылке» (63.5): the address of a file - a cloud's share link, or any link to a file - typed or pasted;
// Enter takes it, Esc closes. Who opens the dialog takes the link (`taken`) and has the hub fetch the file: the
// composer's row of a file, the Studio's picture, «Режиссёр»'s photo and music.
Popup {
    id: dialog
    property string heading: qsTr("Файл по ссылке")
    signal taken(string link)

    function openUp() {
        address.text = ""
        open()
    }
    function take() {
        const link = address.text.trim()
        if (link === "") return  // Enter in an empty field, as the button: nothing to fetch
        close()
        dialog.taken(link)
    }

    parent: MacGlass.root ? MacGlass.root : Overlay.overlay  // a Mac: the layer on macOS's glass (Д15.17)
    anchors.centerIn: parent
    width: 480
    padding: 20
    modal: true
    focus: true
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
    Overlay.modal: Rectangle { color: Theme.p.scrim }
    onOpened: address.forceActiveFocus()

    background: Frosted { popup: dialog }
    contentItem: Column {
        spacing: Theme.gap.xl
        Text {
            text: dialog.heading
            textFormat: Text.PlainText
            color: Theme.p.text
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.xl
            font.weight: Font.DemiBold
        }
        Field {
            id: address
            objectName: dialog.objectName + "Address"
            width: dialog.availableWidth
            placeholderText: "https://"
            onAccepted: dialog.take()
        }
        Text {
            objectName: dialog.objectName + "Note"
            width: dialog.availableWidth
            wrapMode: Text.Wrap
            text: qsTr("Ссылка из Google Диска, OneDrive, Dropbox, Яндекс Диска или прямая ссылка на файл. В аккаунт AFO не входит: файл должен быть открыт «всем, у кого есть ссылка».")
            color: Theme.p.muted
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
        }
        Row {
            anchors.right: parent.right
            spacing: Theme.gap.md
            PlainButton { objectName: dialog.objectName + "Cancel"; text: qsTr("Отмена"); onClicked: dialog.close() }
            PlainButton {
                objectName: dialog.objectName + "Take"
                kind: "primary"
                text: qsTr("Скачать")
                waitsFor: address
                onClicked: dialog.take()
            }
        }
    }
}
