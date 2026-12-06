import QtQuick
import QtQuick.Controls.Basic

// A question the controller asks (App.question): a title, the text, cancel / confirm - and a third answer between
// them when it has one («Не сохранять»: App.answerOther()). Answers go to App.answer().
Popup {
    id: dialog
    objectName: "confirmDialog"
    parent: Overlay.overlay
    anchors.centerIn: parent
    width: 460
    modal: true
    padding: 20
    closePolicy: Popup.CloseOnEscape
    onClosed: if (App.question.title) App.answer(false)

    Overlay.modal: Rectangle { color: Theme.dark ? Qt.rgba(0.02, 0.02, 0.03, 0.55) : Qt.rgba(0.1, 0.1, 0.12, 0.22) }
    enter: Transition { NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Theme.move.normal } }

    Connections {
        target: App
        function onQuestionChanged() {
            if (App.question.title) dialog.open()
            else if (dialog.visible) dialog.close()  // also while it is still opening
        }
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
            width: dialog.availableWidth
            text: App.question.title || ""
            wrapMode: Text.Wrap
            maximumLineCount: 4
            elide: Text.ElideRight
            color: Theme.p.text
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.xl
            font.weight: Font.DemiBold
        }
        Text {
            width: dialog.availableWidth
            text: App.question.text || ""
            wrapMode: Text.Wrap
            color: Theme.p.text_soft
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.md
            lineHeight: 1.35
        }
        Flow {  // from the right edge, the last answer first: they wrap when one line is not enough
            width: dialog.availableWidth
            layoutDirection: Qt.RightToLeft
            spacing: Theme.gap.md
            PlainButton {
                id: confirm
                kind: "primary"
                text: App.question.confirm || qsTr("Да")
                onClicked: App.answer(true)
            }
            PlainButton {
                id: other
                objectName: "questionOther"
                visible: !!App.question.other
                text: App.question.other || ""
                onClicked: App.answerOther()
            }
            PlainButton {
                id: cancel
                text: qsTr("Отмена")
                onClicked: App.answer(false)
            }
        }
    }
}
