import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// («Стабилизация» portion 7, the user's complaint 2026-11-29: «в чате … снегирировал рисунок оно не открывается в чате
// а открывается напрямую в студии») a picture a model drew in a chat, large over the window - a click on the small one
// led to the Studio at once. «Нарисовать по ней» leads there now, with it as the source; «Сохранить как…» keeps it
// where the person says; Esc, a click beside it or «Закрыть» - back to the chat.
Popup {
    id: viewer
    objectName: "pictureViewer"
    property string picture  // image://pictures/blob/<sha256>
    readonly property string blob: picture.split("/").pop()
    parent: Overlay.overlay
    x: (parent.width - width) / 2
    y: (parent.height - height) / 2
    width: Math.max(320, parent.width - 80)
    height: Math.max(240, parent.height - 80)
    padding: 12
    modal: true
    focus: true
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
    Overlay.modal: Rectangle { color: Theme.dark ? Qt.rgba(0.02, 0.02, 0.03, 0.75) : Qt.rgba(0.1, 0.1, 0.12, 0.55) }
    enter: Transition { NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Theme.move.normal } }
    background: Rectangle { radius: Theme.radius.xl; color: Theme.p.popup; border.color: Theme.p.hairline_strong }

    contentItem: Item {
        Image {
            id: big
            objectName: "pictureViewerImage"
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.bottom: buttons.top
            anchors.bottomMargin: 10
            source: viewer.picture
            asynchronous: true  // the provider may ask the hub: not on the window's thread
            fillMode: Image.PreserveAspectFit
            // read at the size it is shown, the window's whole room at most (the provider never makes it larger)
            sourceSize.width: Math.ceil(Math.max(1, viewer.parent.width - 104) * Screen.devicePixelRatio)
            sourceSize.height: Math.ceil(Math.max(1, viewer.parent.height - 150) * Screen.devicePixelRatio)
        }
        Row {
            id: buttons
            anchors.bottom: parent.bottom
            anchors.horizontalCenter: parent.horizontalCenter
            spacing: Theme.gap.md
            PlainButton {
                objectName: "pictureViewerDraw"
                kind: "primary"
                iconName: "image"
                text: qsTr("Нарисовать по ней")
                onClicked: {
                    Visual.fromChat(viewer.blob)
                    viewer.close()
                    App.openUi("draw")
                }
            }
            PlainButton {
                objectName: "pictureViewerSave"
                iconName: "download"
                text: qsTr("Сохранить как…")
                onClicked: saveDialog.open()
            }
            PlainButton {
                objectName: "pictureViewerClose"
                iconName: "close"
                text: qsTr("Закрыть")
                onClicked: viewer.close()
            }
        }
    }

    FileDialog {
        id: saveDialog
        title: qsTr("Сохранить картинку")
        fileMode: FileDialog.SaveFile
        nameFilters: [qsTr("Картинка PNG (*.png)")]
        defaultSuffix: "png"
        onAccepted: Visual.saveChatPicture(viewer.blob, selectedFile.toString())
    }
}
