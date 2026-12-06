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
            AbstractButton {
                id: confirm
                width: confirmText.implicitWidth + 28
                height: 32
                hoverEnabled: true
                onClicked: App.answer(true)
                background: Rectangle { radius: Theme.radius.md; color: confirm.hovered ? Theme.p.accent_hover : Theme.p.accent_fill }
                contentItem: Text {
                    id: confirmText
                    text: App.question.confirm || qsTr("Да")
                    color: Theme.p.on_accent
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                    font.weight: Font.DemiBold
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
            }
            AbstractButton {
                id: other
                objectName: "questionOther"
                visible: !!App.question.other
                width: otherText.implicitWidth + 28
                height: 32
                hoverEnabled: true
                onClicked: App.answerOther()
                background: Rectangle {
                    radius: Theme.radius.md
                    color: other.hovered ? Theme.p.item_hover : "transparent"
                    border.color: Theme.p.hairline_strong
                }
                contentItem: Text {
                    id: otherText
                    text: App.question.other || ""
                    color: Theme.p.text
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
            }
            AbstractButton {
                id: cancel
                width: cancelText.implicitWidth + 28
                height: 32
                hoverEnabled: true
                onClicked: App.answer(false)
                background: Rectangle {
                    radius: Theme.radius.md
                    color: cancel.hovered ? Theme.p.item_hover : "transparent"
                    border.color: Theme.p.hairline_strong
                }
                contentItem: Text {
                    id: cancelText
                    text: qsTr("Отмена")
                    color: Theme.p.text
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
            }
        }
    }
}
