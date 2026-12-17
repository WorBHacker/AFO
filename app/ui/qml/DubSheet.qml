import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// (87.6) «Перевести ролик» (app/ui/dub_view.py): a video of one's own given subtitles - and a voice over - in another
// language: the file, the language, «Только субтитры» or «Закадровый голос», the model; the lines of the translation,
// each changed before it is voiced; «Сделать ролик»; the video made, played. Lips are not touched.
WindowSheet {
    id: sheet
    objectName: "dubSheet"
    title: qsTr("Перевести ролик")
    iconName: "play"
    wide: true
    property string language: "ru"
    property string mode: "subtitles"
    property string modelId: Dubs.models.length > 0 ? Dubs.models[0].id : ""
    onAboutToShow: Dubs.load()

    SettingCard {
        objectName: "dubNew"
        title: qsTr("Новый перевод")
        SettingRow {
            below: true
            hint: qsTr("Свой ролик — субтитры и голос на другом языке; ролики из сети AFO не скачивает")
            more: qsTr("Слова ролика расшифровываются на этом компьютере, перевод строк делает выбранная модель — каждая строка под своё время, числа и названия сохраняются. Строки можно поправить до озвучки. «Закадровый голос» — исходный звук тише, перевод поверх; картинка копируется без перекодирования. До 30 минут.")
            Column {
                width: parent.width
                spacing: Theme.gap.sm
                Flow {
                    width: parent.width
                    spacing: Theme.gap.sm
                    Text {
                        height: dubLanguage.height  // at the middle of its switch, not above it (Д16.5)
                        verticalAlignment: Text.AlignVCenter
                        text: qsTr("Язык перевода")
                        color: Theme.p.text_soft
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.sm
                    }
                    Segmented {
                        id: dubLanguage
                        objectName: "dubLanguage"
                        // in the window's words, as the document translation's menu names them (Д16.3)
                        options: [{ id: "ru", name: qsTr("Русский") }, { id: "en", name: qsTr("Английский") },
                                  { id: "de", name: qsTr("Немецкий") }, { id: "es", name: qsTr("Испанский") }]
                        value: sheet.language
                        onPicked: (id) => sheet.language = id
                    }
                }
                Segmented {
                    objectName: "dubMode"
                    options: [{ id: "subtitles", name: qsTr("Только субтитры") },
                              { id: "voice", name: qsTr("Закадровый голос") }]
                    value: sheet.mode
                    onPicked: (id) => sheet.mode = id
                }
                Flow {  // the narrowest window: the button goes under the model
                    width: parent.width
                    spacing: Theme.gap.sm
                    Chip {
                        id: modelChip
                        text: (Dubs.models.find(m => m.id === sheet.modelId) || {}).name || qsTr("Модель")
                        onClicked: modelMenu.open()
                        MenuPopup {
                            id: modelMenu
                            anchor: modelChip
                            menuWidth: 260
                            items: Dubs.models.map(m => ({ id: m.id, icon: m.cloud ? "cloud" : "cpu", name: m.name }))
                            onChosen: (id) => sheet.modelId = id
                        }
                    }
                    PlainButton {
                        objectName: "dubChoose"
                        kind: "primary"
                        text: qsTr("Перевести ролик…")
                        enabled: sheet.modelId !== ""
                        onClicked: videoDialog.open()
                    }
                }
            }
        }
    }

    EmptyNote {  // none yet: said, not a blank half of the sheet (Д16.6)
        objectName: "dubEmpty"
        visible: Dubs.items.length === 0
        iconName: "video"
        text: qsTr("Переведённых роликов пока нет.")
    }
    SettingCard {
        objectName: "dubList"
        title: qsTr("Переводы")
        visible: Dubs.items.length > 0
        Repeater {
            model: Dubs.items
            delegate: Row {
                required property var modelData
                x: 16
                spacing: Theme.gap.md
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: modelData.name + " → " + modelData.language + " · " + modelData.statusText
                    color: modelData.status === "error" ? Theme.p.error : Theme.p.text
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                }
                PlainButton { text: qsTr("Открыть"); onClicked: Dubs.open(modelData.id) }
                PlainButton { text: qsTr("Убрать"); onClicked: Dubs.remove(modelData.id) }
            }
        }
    }

    SettingCard {
        objectName: "dubOpen"
        title: qsTr("Строки перевода")
        visible: !!Dubs.current.id
        Text {
            x: 16
            width: parent ? parent.width - 32 : 400
            wrapMode: Text.Wrap
            text: [Dubs.current.statusText, Dubs.current.madeText, Dubs.current.error].filter(t => !!t).join(" · ")
            color: Dubs.current.status === "error" ? Theme.p.error : Theme.p.text_soft
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
        }
        Repeater {
            model: Dubs.current.lines || []
            delegate: Column {
                required property var modelData
                x: 16
                width: parent ? parent.width - 32 : 400
                spacing: Theme.gap.xxs
                Text {
                    width: parent.width
                    wrapMode: Text.Wrap
                    text: modelData.said
                    color: Theme.p.muted
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                }
                Field {
                    width: parent.width
                    text: modelData.text
                    onEditingFinished: if (text !== modelData.text) Dubs.setLine(modelData.number, text)
                }
                Text {
                    visible: !!modelData.longText
                    text: modelData.longText || ""
                    color: Theme.p.warn
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                }
            }
        }
        Row {
            x: 16
            spacing: Theme.gap.md
            PlainButton {
                objectName: "dubStart"
                kind: "primary"
                visible: ["ready", "done", "error", "stopped"].indexOf(Dubs.current.status) >= 0
                         && (Dubs.current.lines || []).length > 0
                text: qsTr("Сделать ролик")
                onClicked: Dubs.start()
            }
            PlainButton {
                visible: ["hearing", "translating", "making"].indexOf(Dubs.current.status) >= 0
                text: qsTr("Стоп")
                onClicked: Dubs.stop(Dubs.current.id)
            }
        }
        VideoPlayer {
            x: 16
            visible: !!Dubs.current.resultUrl
            width: parent ? parent.width - 32 : 400
            height: visible ? 280 : 0
            source: Dubs.current.resultUrl || ""
        }
    }

    FileDialog {
        id: videoDialog
        title: qsTr("Ролик для перевода")
        nameFilters: [qsTr("Видео (*.mp4 *.mov *.mkv *.m4v)")]
        onAccepted: Dubs.make(selectedFile.toString(), sheet.language, sheet.mode, "", sheet.modelId)
    }
}
