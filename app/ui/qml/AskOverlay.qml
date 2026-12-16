import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Window

// (67.4) The overlay: a small window of AFO over any program (app/ui/overlay.py, `Ask`) - the text taken there, which
// the person may change; «Объяснить», «Перевести», «Переписать», «Ответить» or their own question about it; the answer
// as it comes, the model that gives it, «Стоп» while it goes, «Копировать» once it is there. Esc and ✕ hide it. Named
// AskOverlay: Qt Quick Controls' own type is called Overlay.
Window {
    id: win
    objectName: "askOverlay"
    transientParent: null
    visible: Ask.shown
    flags: Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
    color: "transparent"
    width: Math.min(600, Ask.place[2] - 40)
    height: Math.min(Ask.place[3] - 80, body.implicitHeight + 28)
    x: Ask.place[0] + Math.round((Ask.place[2] - width) / 2)
    y: Ask.place[1] + Math.round(Ask.place[3] / 6)
    onVisibleChanged: if (visible) { requestActivate(); words.forceActiveFocus() }

    Rectangle {
        id: frame
        anchors.fill: parent
        radius: Theme.radius.lg
        color: Theme.p.popup
        border.width: 1
        border.color: Theme.p.hairline_strong
        focus: true
        Keys.onEscapePressed: Ask.hide()

        Column {
            id: body
            x: 14
            y: 14
            width: parent.width - 28
            spacing: Theme.gap.md

            Item {  // the title: what this is, and ✕
                width: parent.width
                height: 28
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: qsTr("Спросить AFO")
                    color: Theme.p.text
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                    font.weight: Font.DemiBold
                }
                IconButton {
                    objectName: "askClose"
                    anchors.right: parent.right
                    anchors.verticalCenter: parent.verticalCenter
                    iconName: "close"
                    tip: qsTr("Закрыть (Esc)")
                    onClicked: Ask.hide()
                }
            }
            Rectangle {  // the text taken: a few lines, the person may change it
                width: parent.width
                height: Math.min(taken.implicitHeight, 110) + 12
                radius: Theme.radius.md
                color: Theme.p.card
                border.color: Theme.p.hairline
                Flickable {
                    anchors.fill: parent
                    anchors.margins: 6
                    contentHeight: taken.implicitHeight
                    clip: true
                    boundsBehavior: Flickable.StopAtBounds
                    TextEdit {
                        id: taken
                        objectName: "askText"
                        width: parent.width
                        wrapMode: TextEdit.Wrap
                        text: Ask.text
                        color: Theme.p.text_soft
                        selectionColor: Theme.p.selection
                        selectedTextColor: Theme.p.text
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.sm
                        onTextChanged: if (text !== Ask.text) Ask.setText(text)
                        Keys.onEscapePressed: Ask.hide()
                    }
                }
                Text {
                    objectName: "askUntaken"
                    visible: taken.text === ""
                    x: 8
                    y: 6
                    width: parent.width - 16
                    elide: Text.ElideRight
                    // (67.5) why the selected text was not taken - or that there is none
                    text: Ask.untaken !== "" ? Ask.untaken : qsTr("Текста нет — впишите вопрос ниже")
                    color: Theme.p.faint
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                }
            }
            Flow {  // the actions
                width: parent.width
                spacing: Theme.gap.sm
                Repeater {
                    model: Ask.actions
                    delegate: PlainButton {
                        required property var modelData
                        objectName: "askAction_" + modelData.id
                        text: modelData.name
                        enabled: !Ask.busy && taken.text.trim() !== ""
                        onClicked: Ask.ask(modelData.id, "")
                    }
                }
            }
            Field {
                id: words
                objectName: "askWords"
                width: parent.width
                placeholderText: qsTr("Свой вопрос о тексте — Enter")
                // never turned off while an answer goes: the keyboard stays here, and Esc with it
                onAccepted: if (!Ask.busy && text.trim() !== "") Ask.ask("", text)
                Keys.onEscapePressed: Ask.hide()
            }
            Rectangle {  // the answer, as it comes
                visible: Ask.phase !== ""
                width: parent.width
                height: Math.min(Math.max(answer.implicitHeight, 24), 260) + 16
                radius: Theme.radius.md
                color: Theme.p.card
                Flickable {
                    id: answerFlick
                    anchors.fill: parent
                    anchors.margins: 8
                    contentHeight: answer.implicitHeight
                    clip: true
                    boundsBehavior: Flickable.StopAtBounds
                    ScrollBar.vertical: ThinScrollBar {}
                    TextEdit {
                        id: answer
                        objectName: "askAnswer"
                        width: parent.width
                        readOnly: true
                        selectByMouse: true
                        wrapMode: TextEdit.Wrap
                        text: Ask.answer
                        color: Theme.p.text
                        selectionColor: Theme.p.selection
                        selectedTextColor: Theme.p.text
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.md
                    }
                }
            }
            Row {  // why it waits or why there is none; the model; what to do with the answer
                width: parent.width
                spacing: Theme.gap.md
                visible: Ask.phase !== ""
                DotLoader { anchors.verticalCenter: parent.verticalCenter; visible: Ask.busy; size: "md" }
                Text {
                    objectName: "askNote"
                    anchors.verticalCenter: parent.verticalCenter
                    width: Math.max(0, parent.width - x - buttons.width - 8)
                    elide: Text.ElideRight
                    text: Ask.note !== "" ? Ask.note : Ask.modelName
                    color: Ask.phase === "error" ? Theme.p.warn : Theme.p.faint
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                }
            }
            Row {
                id: buttons
                spacing: Theme.gap.sm
                visible: Ask.phase !== ""
                PlainButton {
                    objectName: "askStop"
                    visible: Ask.busy
                    iconName: "stop"
                    text: qsTr("Стоп")
                    onClicked: Ask.stop()
                }
                PlainButton {
                    objectName: "askCopy"
                    visible: Ask.phase === "done" && Ask.answer !== ""
                    iconName: "copy"
                    text: qsTr("Копировать")
                    onClicked: Ask.copy()
                }
                PlainButton {  // (67.6) the question and its answer as a chat of the main window
                    objectName: "askOpenChat"
                    visible: Ask.phase === "done" && Ask.answer !== ""
                    iconName: "chat"
                    text: qsTr("Открыть в чате")
                    onClicked: Ask.openChat()
                }
                PlainButton {  // (67.5) the answer where the selection was, in the window the overlay was called over
                    objectName: "askPutBack"
                    visible: Ask.phase === "done" && Ask.answer !== "" && Ask.canPutBack
                    iconName: "back"
                    text: qsTr("Вставить обратно")
                    onClicked: Ask.putBack()
                }
            }
        }
    }
}
