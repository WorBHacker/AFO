import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// (93.4) «Учёба» (app/ui/study_view.py): sets made of documents and lectures; a set's cards («Знаю», «Не знаю»), its
// test (options checked by the code, a free answer by the model - «по мнению модели», the source's words beside it)
// and its summary; «Выгрузить для Anki».
WindowSheet {
    id: sheet
    objectName: "studySheet"
    title: qsTr("Учёба")
    iconName: "layers"
    wide: true
    readonly property var now: Study.current
    onAboutToShow: Study.load()

    SettingCard {
        objectName: "studySets"
        title: qsTr("Наборы")
        SettingRow {
            below: true
            hint: qsTr("Из документа или расшифровки лекции — конспект, карточки и тест. У каждой карточки — цитата из источника.")
            Column {
                width: parent.width
                spacing: Theme.gap.xs
                PlainButton {
                    objectName: "studyMake"
                    iconName: "plus"
                    text: qsTr("Учить…")
                    onClicked: sourceDialog.open()
                }
                Text {
                    visible: Study.error !== ""
                    width: parent.width
                    wrapMode: Text.Wrap
                    text: Study.error
                    color: Theme.p.error
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                }
                Repeater {
                    model: Study.sets
                    delegate: AbstractButton {
                        id: setRow
                        required property var modelData
                        width: parent ? parent.width : 0
                        height: 34
                        hoverEnabled: true
                        onClicked: Study.openSet(modelData.id)
                        background: Rectangle { radius: Theme.radius.md; color: setRow.hovered || setRow.modelData.id === sheet.now.id ? Theme.p.item_hover : "transparent" }
                        contentItem: Text {
                            leftPadding: 10
                            verticalAlignment: Text.AlignVCenter
                            elide: Text.ElideRight
                            text: setRow.modelData.title + " · "
                                  + (setRow.modelData.state === "making" ? qsTr("составляется: %1 из %2").arg(setRow.modelData.done).arg(setRow.modelData.parts)
                                     : setRow.modelData.state === "failed" ? qsTr("не составлен")
                                     : qsTr("карточек: %1, к повторению: %2").arg(setRow.modelData.cards).arg(setRow.modelData.due))
                            color: Theme.p.text
                            font.family: Theme.uiFont
                            font.pixelSize: Theme.font.md
                        }
                    }
                }
            }
        }
    }

    EmptyNote {  // none yet: said, not a blank half of the sheet (Д16.6)
        objectName: "studyEmpty"
        visible: Study.sets.length === 0 && !sheet.now.id
        iconName: "history"
        text: qsTr("Наборов пока нет. «Учить…» сделает из документа конспект, карточки и тест.")
    }
    SettingCard {
        objectName: "studySet"
        visible: !!sheet.now.id
        title: sheet.now.title || ""
        Column {
            x: 16
            width: parent ? parent.width - 32 : 400
            spacing: Theme.gap.sm
            Flow {
                width: parent.width
                spacing: Theme.gap.sm
                Segmented {
                    objectName: "studyMode"
                    options: [{ id: "cards", name: qsTr("Карточки") }, { id: "test", name: qsTr("Тест") },
                              { id: "summary", name: qsTr("Конспект") }]
                    value: Study.mode
                    onPicked: (id) => Study.setMode(id)
                }
                PlainButton { text: qsTr("Выгрузить для Anki"); onClicked: ankiDialog.open() }
            }

            // ---- cards
            Column {
                visible: Study.mode === "cards"
                width: parent.width
                spacing: Theme.gap.sm
                Text {
                    width: parent.width
                    text: Study.card.id ? qsTr("К повторению сегодня: %1").arg(Study.dueCount) : qsTr("На сегодня всё: карточки вернутся по расписанию")
                    color: Theme.p.faint
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                }
                Text {
                    objectName: "studyFront"
                    visible: !!Study.card.id
                    width: parent.width
                    wrapMode: Text.Wrap
                    textFormat: Text.PlainText
                    text: Study.card.front || ""
                    color: Theme.p.text
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.lg
                }
                Text {
                    visible: !!Study.card.shown
                    width: parent.width
                    wrapMode: Text.Wrap
                    textFormat: Text.PlainText
                    text: (Study.card.back || "") + "\n«" + (Study.card.quote || "") + "» — " + qsTr("стр. %1").arg(Study.card.page || 0)
                    color: Theme.p.text_soft
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                }
                Flow {
                    visible: !!Study.card.id
                    width: parent.width
                    spacing: Theme.gap.sm
                    PlainButton { visible: !Study.card.shown; objectName: "studyShow"; text: qsTr("Показать ответ"); onClicked: Study.showAnswer() }
                    PlainButton { visible: !!Study.card.shown; objectName: "studyKnown"; kind: "primary"; text: qsTr("Знаю"); onClicked: Study.known(true) }
                    PlainButton { visible: !!Study.card.shown; text: qsTr("Не знаю"); onClicked: Study.known(false) }
                }
            }

            // ---- the test
            Column {
                visible: Study.mode === "test"
                width: parent.width
                spacing: Theme.gap.sm
                Text {
                    visible: !!Study.question.id
                    width: parent.width
                    wrapMode: Text.Wrap
                    textFormat: Text.PlainText
                    text: Study.question.front || ""
                    color: Theme.p.text
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.lg
                }
                Flow {
                    visible: Study.question.kind === "choice"
                    width: parent.width
                    spacing: Theme.gap.sm
                    Repeater {
                        model: Study.question.kind === "choice" ? Study.question.options : []
                        delegate: PlainButton {
                            required property var modelData
                            required property int index
                            objectName: "studyOption_" + index
                            text: modelData
                            enabled: !Study.feedback.card_id
                            onClicked: Study.choose(index)
                        }
                    }
                }
                Flow {
                    visible: Study.question.kind === "free"
                    width: parent.width
                    spacing: Theme.gap.sm
                    Field { id: freeAnswer; width: Math.min(parent.width, 360); placeholderText: qsTr("Ваш ответ") }
                    PlainButton { text: qsTr("Ответить"); enabled: !Study.feedback.card_id; onClicked: Study.write(freeAnswer.text) }
                }
                Text {
                    objectName: "studyFeedback"
                    visible: !!Study.feedback.card_id || !!Study.feedback.error
                    width: parent.width
                    wrapMode: Text.Wrap
                    textFormat: Text.PlainText
                    text: Study.feedback.error ? Study.feedback.error
                          : (Study.feedback.right ? qsTr("Верно") : qsTr("Неверно"))
                            + (Study.feedback.by_model ? " — " + (Study.feedback.said || qsTr("по мнению модели")) : "")
                            + (Study.feedback.why ? ": " + Study.feedback.why : "")
                            + "\n" + qsTr("Ответ: %1").arg(Study.feedback.answer || "")
                            + "\n«" + (Study.feedback.quote || "") + "» — " + qsTr("стр. %1").arg(Study.feedback.page || 0)
                    color: Study.feedback.right ? Theme.p.text : Theme.p.error
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                }
                PlainButton {
                    visible: !!Study.feedback.card_id
                    objectName: "studyNext"
                    text: qsTr("Дальше")
                    onClicked: { freeAnswer.text = ""; Study.nextQuestion() }
                }
                Text {
                    objectName: "studyTally"
                    visible: Study.tally.done
                    text: qsTr("Итог: %1 из %2").arg(Study.tally.right).arg(Study.tally.of)
                    color: Theme.p.text
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.lg
                    font.weight: Font.DemiBold
                }
                PlainButton { visible: Study.tally.done; text: qsTr("Пройти ещё раз"); onClicked: Study.againTest() }
            }

            // ---- the summary
            Column {
                visible: Study.mode === "summary"
                width: parent.width
                spacing: Theme.gap.sm
                TextEdit {
                    width: parent.width
                    readOnly: true
                    selectByMouse: true
                    wrapMode: TextEdit.Wrap
                    textFormat: TextEdit.MarkdownText
                    text: sheet.now.summary || qsTr("Конспекта нет")
                    color: Theme.p.text
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                }
                PlainButton { text: qsTr("Копировать"); onClicked: Study.copySummary() }
            }
        }
    }

    FileDialog {
        id: sourceDialog
        title: qsTr("Что учить")
        nameFilters: [qsTr("Документы (*.pdf *.docx *.pptx *.txt *.md)")]
        onAccepted: Study.make(selectedFile.toString())
    }
    FileDialog {
        id: ankiDialog
        title: qsTr("Выгрузить для Anki")
        fileMode: FileDialog.SaveFile
        defaultSuffix: "txt"
        nameFilters: [qsTr("Таблица для Anki (*.txt)")]
        onAccepted: Study.exportAnki(selectedFile.toString())
    }
}
