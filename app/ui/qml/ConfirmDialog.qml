import QtQuick
import QtQuick.Controls.Basic

// A question the controller asks (App.question): a title, the text, cancel / confirm - and a third answer between
// them when it has one («Не сохранять»: App.answerOther()). Answers go to App.answer().
// The keyboard is the question's while it stands (Ч45 of the «Чаты» audit, 2026-12-14: it stayed in the input under
// it - Esc did not close the question, Enter sent the unfinished message): Enter - the main answer, or the button Tab
// was moved to; Esc - «Отмена».
// (66.3) `asker`: whose questions - the main window's (App), a chat's own window's (its Panes, app/ui/pane_group.py)
Popup {
    id: dialog
    objectName: "confirmDialog"
    property QtObject asker: App
    parent: MacGlass.root ? MacGlass.root : Overlay.overlay  // a Mac: the layer on macOS's glass (Д15.17)
    anchors.centerIn: parent
    width: 460
    modal: true
    focus: true
    padding: 20
    closePolicy: Popup.CloseOnEscape
    onAboutToShow: confirm.focus = true  // each question begins at its main answer, wherever Tab stood in the last one
    onClosed: if (dialog.asker.question.title) dialog.asker.answer(false)

    // only once the question is there to be read, and never by a key held down since before it - the very Enter that
    // sent the message asked about
    function takeEnter(event) {
        event.accepted = true
        if (!dialog.opened || event.isAutoRepeat) return
        if (cancel.activeFocus) dialog.asker.answer(false)
        else if (other.activeFocus) dialog.asker.answerOther()
        else dialog.asker.answer(true)
    }

    Overlay.modal: Rectangle { color: Theme.p.scrim }
    enter: Transition { NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Theme.move.normal } }

    Connections {
        target: dialog.asker
        function onQuestionChanged() {
            if (dialog.asker.question.title) dialog.open()
            else if (dialog.visible) dialog.close()  // also while it is still opening
        }
    }

    background: Frosted { popup: dialog }

    contentItem: Column {
        Keys.onReturnPressed: (event) => dialog.takeEnter(event)
        Keys.onEnterPressed: (event) => dialog.takeEnter(event)
        spacing: Theme.gap.xl2
        Text {
            width: dialog.availableWidth
            text: dialog.asker.question.title || ""
            textFormat: Text.PlainText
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
            text: dialog.asker.question.text || ""
            textFormat: Text.PlainText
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
                text: dialog.asker.question.confirm || qsTr("Да")
                onClicked: dialog.asker.answer(true)
            }
            PlainButton {
                id: other
                objectName: "questionOther"
                visible: !!dialog.asker.question.other
                text: dialog.asker.question.other || ""
                onClicked: dialog.asker.answerOther()
            }
            PlainButton {
                id: cancel
                text: qsTr("Отмена")
                onClicked: dialog.asker.answer(false)
            }
        }
    }
}
