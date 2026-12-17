import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// (92.5) «Перевод документов» (app/ui/translate_view.py): a document and a language; the terms the model proposes,
// each to change or keep as it is; «Перевести», how far, «Стоп»; the new file beside the document.
WindowSheet {
    id: sheet
    objectName: "translateSheet"
    title: qsTr("Перевод документов")
    iconName: "file"
    wide: true
    readonly property var now: DocTranslations.now
    readonly property bool has: !!now.id

    SettingCard {
        objectName: "translateFile"
        title: qsTr("Документ")
        SettingRow {
            below: true
            hint: qsTr("Word (.docx), субтитры (.srt), PDF, текст. Перевод — новый файл рядом, сам документ не меняется.")
            Column {
                width: parent.width
                spacing: Theme.gap.sm
                Flow {
                    width: parent.width
                    spacing: Theme.gap.sm
                    Text {  // which language the chip is: the document's or the one it goes into (Д16.3)
                        height: language.height
                        verticalAlignment: Text.AlignVCenter
                        text: qsTr("На язык")
                        color: Theme.p.text_soft
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.sm
                    }
                    Chip {  // the language: the thirty in a menu, the usual ones first
                        id: language
                        objectName: "translateLanguage"
                        property string currentValue: "en"
                        text: (DocTranslations.languages.find(l => l.id === currentValue) || {}).name || currentValue
                        onClicked: languageMenu.open()
                        MenuPopup {
                            id: languageMenu
                            anchor: language
                            below: true
                            menuWidth: 220
                            items: DocTranslations.languages.map(l => l.section ? l : ({ id: l.id, name: l.name, selected: l.id === language.currentValue }))
                            onChosen: (id) => language.currentValue = id
                        }
                    }
                    PlainButton {
                        objectName: "translateChoose"
                        iconName: "file"
                        text: qsTr("Перевести…")
                        enabled: !sheet.has || ["done", "failed", "stopped"].indexOf(sheet.now.state) >= 0
                        onClicked: fileDialog.open()
                    }
                }
                Text {
                    visible: DocTranslations.error !== ""
                    width: parent.width
                    wrapMode: Text.Wrap
                    text: DocTranslations.error
                    color: Theme.p.error
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                }
                Text {
                    visible: sheet.has
                    width: parent.width
                    wrapMode: Text.Wrap
                    text: (sheet.now.fileName || "") + " → " + (sheet.now.language_name || "")
                          + (sheet.now.kind === "pdf" ? "\n" + qsTr("Вид PDF не сохраняется: перевод будет в Word") : "")
                          + (sheet.now.kind === "docx" ? "\n" + qsTr("Оглавление и поля обновите в Word после перевода; выделение внутри фразы может потеряться") : "")
                    color: Theme.p.text
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                }
            }
        }
    }

    SettingCard {
        objectName: "translateTerms"
        title: qsTr("Словарь терминов")
        visible: sheet.has && ["terms", "ready", "stopped", "failed"].indexOf(sheet.now.state) >= 0
        SettingRow {
            below: true
            hint: sheet.now.state === "terms" ? qsTr("Модель подбирает термины по документу…")
                                              : qsTr("Так эти слова будут переведены везде. Поправьте перевод или оставьте слово как есть.")
            Column {
                width: parent.width
                spacing: Theme.gap.xs
                Repeater {
                    model: sheet.now.glossary || []
                    delegate: Flow {
                        id: term
                        required property var modelData
                        required property int index
                        width: parent ? parent.width : 0
                        spacing: Theme.gap.sm
                        Text {
                            width: 180
                            height: 32
                            verticalAlignment: Text.AlignVCenter
                            elide: Text.ElideRight
                            text: term.modelData.source
                            color: Theme.p.text
                            font.family: Theme.uiFont
                            font.pixelSize: Theme.font.md
                        }
                        Field {
                            width: 200
                            text: term.modelData.target
                            onEditingFinished: DocTranslations.setTerm(term.index, text)
                        }
                        PlainButton { text: qsTr("Не переводить"); onClicked: DocTranslations.keepTerm(term.index) }
                        PlainButton { iconName: "close"; onClicked: DocTranslations.dropTerm(term.index) }
                    }
                }
                PlainButton {
                    objectName: "translateStart"
                    kind: "primary"
                    text: qsTr("Перевести")
                    enabled: sheet.now.state !== "terms"
                    onClicked: DocTranslations.start()
                }
            }
        }
    }

    EmptyNote {  // nothing chosen yet: said, not a blank half of the sheet (Д16.6)
        objectName: "translateEmpty"
        visible: !sheet.has
        iconName: "file"
        text: qsTr("Выберите документ — перевод встанет новым файлом рядом с ним.")
    }
    SettingCard {
        objectName: "translateRun"
        title: qsTr("Перевод")
        visible: sheet.has && ["running", "done", "stopped", "failed"].indexOf(sheet.now.state) >= 0
        Column {
            x: 16
            width: parent ? parent.width - 32 : 400
            spacing: Theme.gap.sm
            Text {
                width: parent.width
                wrapMode: Text.Wrap
                text: qsTr("Переведено %1 из %2").arg(sheet.now.done || 0).arg(sheet.now.total || 0)
                      + (sheet.now.kept ? " · " + qsTr("не переведено (оставлено как было): %1").arg(sheet.now.kept) : "")
                      + (sheet.now.state === "failed" ? "\n" + (sheet.now.error || "") : "")
                color: sheet.now.state === "failed" ? Theme.p.error : Theme.p.text
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.md
            }
            Flow {
                width: parent.width
                spacing: Theme.gap.sm
                PlainButton { visible: sheet.now.state === "running"; iconName: "stop"; text: qsTr("Стоп"); onClicked: DocTranslations.stop() }
                PlainButton { visible: sheet.now.state === "stopped" || sheet.now.state === "failed"; text: qsTr("Продолжить"); onClicked: DocTranslations.start() }
                PlainButton { objectName: "translateOpen"; visible: sheet.now.state === "done"; kind: "primary"; text: qsTr("Открыть файл"); onClicked: DocTranslations.openResult() }
                PlainButton { visible: sheet.now.state === "done"; iconName: "folder"; text: qsTr("Показать в папке"); onClicked: DocTranslations.showResult() }
                PlainButton { visible: sheet.now.state === "done"; text: qsTr("Перевести другой"); onClicked: DocTranslations.clear() }
            }
            Text {
                visible: sheet.now.state === "done"
                width: parent.width
                wrapMode: Text.Wrap
                text: sheet.now.resultName || ""
                color: Theme.p.faint
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.sm
            }
        }
    }

    FileDialog {
        id: fileDialog
        title: qsTr("Документ для перевода")
        nameFilters: [qsTr("Документы (*.docx *.srt *.pdf *.txt *.md)")]
        onAccepted: DocTranslations.make(selectedFile.toString(), language.currentValue)
    }
}
