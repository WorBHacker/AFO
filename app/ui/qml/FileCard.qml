import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// (73.4) A file a model made in the chat (hub/made_files.py) under its call: the format's icon, the name, its kind and
// size; a PDF's first page as a picture, the others' first lines; «Открыть» (the system's program for it), «Показать в
// папке», «Сохранить как…». `actions` - the place it is in (`Chat`): it knows the chat and where the hub keeps it.
Rectangle {
    id: card
    objectName: "fileCard"
    property string name: ""
    property string kind: ""
    property string size: ""
    property string lines: ""
    property string picture: ""
    property var actions: null
    implicitHeight: body.implicitHeight + 20
    radius: Theme.radius.lg
    color: Theme.p.card
    border.color: Theme.p.hairline

    Column {
        id: body
        x: 12
        y: 10
        width: parent.width - 24
        spacing: Theme.gap.sm
        Row {
            spacing: Theme.gap.sm
            width: parent.width
            FileIcon { name: card.name; anchors.verticalCenter: parent.verticalCenter }
            Column {
                width: parent.width - 40
                anchors.verticalCenter: parent.verticalCenter
                Text {
                    objectName: "fileCardName"
                    width: parent.width
                    text: card.name
                    elide: Text.ElideMiddle
                    color: Theme.p.text
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                    font.weight: Font.DemiBold
                }
                Text {
                    width: parent.width
                    text: card.kind + " · " + card.size
                    elide: Text.ElideRight
                    color: Theme.p.text_soft
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                }
            }
        }
        Image {
            objectName: "fileCardPage"
            visible: card.picture !== ""
            width: Math.min(220, parent.width)
            height: implicitWidth > 0 ? width * implicitHeight / implicitWidth : 0
            sourceSize.width: Math.ceil(220 * Screen.devicePixelRatio)
            source: card.picture
            asynchronous: true
            fillMode: Image.PreserveAspectFit
        }
        Text {
            objectName: "fileCardLines"
            visible: card.picture === "" && card.lines !== ""
            width: parent.width
            text: card.lines
            wrapMode: Text.Wrap
            maximumLineCount: 4
            elide: Text.ElideRight
            color: Theme.p.text_soft
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
        }
        Row {
            spacing: Theme.gap.sm
            PlainButton {
                objectName: "fileCardOpen"
                text: qsTr("Открыть")
                onClicked: card.actions.openMadeFile(card.name)
            }
            PlainButton {
                objectName: "fileCardFolder"
                text: qsTr("Показать в папке")
                onClicked: card.actions.showMadeFile(card.name)
            }
            PlainButton {
                objectName: "fileCardSave"
                text: qsTr("Сохранить как…")
                onClicked: {
                    saveDialog.selectedFile = card.actions.saveTarget(card.name)  // in Documents, under its name
                    saveDialog.open()
                }
            }
        }
    }
    FileDialog {
        id: saveDialog
        title: qsTr("Сохранить как…")
        fileMode: FileDialog.SaveFile
        onAccepted: card.actions.saveMadeFileAs(card.name, selectedFile.toString())
    }
}
