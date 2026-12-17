import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// (86.4) «Расшифровка» (app/ui/transcripts_view.py): a recording - a file of sound or video - made text with times on
// this computer; how far it is heard, «Стоп», «Продолжить»; a line clicked plays the recording from there; the text
// and the subtitles saved, the subtitles put into a video; «Сводка, решения, задачи» by the chosen model.
WindowSheet {
    id: sheet
    objectName: "transcriptSheet"
    title: qsTr("Расшифровка")
    iconName: "sound"
    wide: true
    property string language: Transcripts.language
    property string modelId: Transcripts.models.length > 0 ? Transcripts.models[0].id : ""
    onAboutToShow: Transcripts.load()

    SettingCard {
        objectName: "transcriptNew"
        title: qsTr("Новая расшифровка")
        SettingRow {
            below: true
            hint: qsTr("Запись встречи, лекции, видео — в текст с метками времени, без облака")
            more: qsTr("Распознавание идёт на процессоре по кускам между паузами: час записи может занять десятки минут. Каждый кусок сохраняется сразу — «Стоп» и сбой ничего не теряют. Говорящие пока не различаются.")
            Row {
                spacing: Theme.gap.sm
                Segmented {
                    objectName: "transcriptLanguage"
                    options: [{ id: "ru", name: qsTr("Русский") }, { id: "en", name: qsTr("Английский") },
                              { id: "", name: qsTr("Другой") }]  // in the window's words (Д16.3)
                    value: sheet.language === "ru" || sheet.language === "en" ? sheet.language : ""
                    onPicked: (id) => sheet.language = id
                }
                PlainButton {
                    objectName: "transcriptChoose"
                    kind: "primary"
                    iconName: "mic"  // speech heard, not played (Д16.5)
                    text: qsTr("Расшифровать…")
                    onClicked: recordingDialog.open()
                }
            }
        }
    }

    EmptyNote {  // none yet: said, not a blank half of the sheet (Д16.6)
        objectName: "transcriptEmpty"
        visible: Transcripts.items.length === 0
        iconName: "mic"
        text: qsTr("Расшифровок пока нет.")
    }
    SettingCard {
        objectName: "transcriptList"
        title: qsTr("Записи")
        visible: Transcripts.items.length > 0
        Repeater {
            model: Transcripts.items
            delegate: Column {
                id: row
                required property var modelData
                x: 16
                width: parent ? parent.width - 32 : 400
                spacing: Theme.gap.xxs
                topPadding: Theme.gap.sm
                bottomPadding: Theme.gap.sm
                Text {
                    width: parent.width
                    elide: Text.ElideMiddle
                    text: row.modelData.name + " · " + row.modelData.statusText
                    color: Theme.p.text
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                    font.weight: Font.DemiBold
                }
                Text {
                    width: parent.width
                    wrapMode: Text.Wrap
                    visible: text !== ""
                    text: [row.modelData.doneText, row.modelData.error].filter(t => !!t).join(" · ")
                    color: row.modelData.status === "error" ? Theme.p.error : Theme.p.text_soft
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                }
                Row {
                    spacing: Theme.gap.md
                    PlainButton { text: qsTr("Открыть"); onClicked: Transcripts.open(row.modelData.id) }
                    PlainButton {
                        visible: row.modelData.status === "running" || row.modelData.status === "queued"
                        text: qsTr("Стоп")
                        onClicked: Transcripts.stop(row.modelData.id)
                    }
                    PlainButton {
                        visible: row.modelData.status === "stopped" || row.modelData.status === "error"
                        text: qsTr("Продолжить")
                        onClicked: Transcripts.resume(row.modelData.id)
                    }
                    PlainButton { text: qsTr("Убрать"); onClicked: Transcripts.remove(row.modelData.id) }
                }
            }
        }
    }

    SettingCard {  // the transcript open: its lines - a click plays the recording from there
        objectName: "transcriptOpen"
        title: Transcripts.current.name || ""
        visible: !!Transcripts.current.id
        AudioPlayer {
            id: player
            x: 16
            source: Transcripts.current.sourceUrl || ""
        }
        Repeater {
            model: Transcripts.current.lines || []
            delegate: Text {
                required property var modelData
                x: 16
                width: parent ? parent.width - 32 : 400
                wrapMode: Text.Wrap
                text: "[" + modelData.time + "] " + modelData.text
                color: Theme.p.text
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.md
                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: player.playAt(Math.round(modelData.start * 1000))
                }
            }
        }
        Row {
            x: 16
            spacing: Theme.gap.md
            PlainButton { text: qsTr("Сохранить текст"); onClicked: { saveDialog.kind = "txt"; saveDialog.open() } }
            PlainButton { text: qsTr("Сохранить субтитры"); onClicked: { saveDialog.kind = "srt"; saveDialog.open() } }
            PlainButton { text: qsTr("Субтитры в видео…"); onClicked: videoDialog.open() }
        }
        Row {
            x: 16
            spacing: Theme.gap.md
            Chip {
                id: modelChip
                text: (Transcripts.models.find(m => m.id === sheet.modelId) || {}).name || qsTr("Модель")
                onClicked: modelMenu.open()
                MenuPopup {
                    id: modelMenu
                    anchor: modelChip
                    menuWidth: 260
                    items: Transcripts.models.map(m => ({ id: m.id, icon: m.cloud ? "cloud" : "cpu", name: m.name }))
                    onChosen: (id) => sheet.modelId = id
                }
            }
            PlainButton {
                objectName: "transcriptSummary"
                text: qsTr("Сводка, решения, задачи")
                enabled: (Transcripts.current.lines || []).length > 0 && sheet.modelId !== ""
                onClicked: Transcripts.summarize(sheet.modelId)
            }
        }
        Text {
            x: 16
            width: parent ? parent.width - 32 : 400
            visible: text !== ""
            wrapMode: Text.Wrap
            text: Transcripts.current.summaryText || ""
            color: Theme.p.text
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.md
        }
        Text {
            x: 16
            width: parent ? parent.width - 32 : 400
            visible: (Transcripts.current.decisions || []).length > 0
            wrapMode: Text.Wrap
            text: qsTr("Решения: %1").arg((Transcripts.current.decisions || []).join("; "))
            color: Theme.p.text_soft
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
        }
        Text {
            x: 16
            width: parent ? parent.width - 32 : 400
            visible: (Transcripts.current.tasks || []).length > 0
            wrapMode: Text.Wrap
            text: qsTr("Задачи: %1").arg((Transcripts.current.tasks || []).join("; "))
            color: Theme.p.text_soft
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
        }
    }

    FileDialog {
        id: recordingDialog
        title: qsTr("Запись для расшифровки")
        nameFilters: [qsTr("Звук и видео (*.wav *.mp3 *.m4a *.ogg *.opus *.flac *.mp4 *.mov *.mkv *.webm)")]
        onAccepted: Transcripts.make(selectedFile.toString(), sheet.language)
    }
    FileDialog {
        id: saveDialog
        property string kind: "txt"
        title: kind === "srt" ? qsTr("Сохранить субтитры") : qsTr("Сохранить текст")
        fileMode: FileDialog.SaveFile
        defaultSuffix: kind
        onAccepted: Transcripts.save(kind, selectedFile.toString())
    }
    FileDialog {
        id: videoDialog
        title: qsTr("Видео для субтитров")
        nameFilters: [qsTr("Видео (*.mp4 *.mov *.mkv *.m4v)")]
        onAccepted: Transcripts.subtitleVideo(selectedFile.toString())
    }
}
