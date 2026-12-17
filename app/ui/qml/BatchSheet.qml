import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// (79.6) «Пачка» (app/ui/batch_view.py): one request for each file of a folder or each row of a table, run by the hub
// while the computer is free - the results in a table; its source, request, model, «Не дороже» for a cloud model,
// «Только ночью», «Ждать свободную видеокарту»; the batches below - how far each went, «Пауза», «Продолжить», «Стоп»,
// «Открыть таблицу».
WindowSheet {
    id: sheet
    objectName: "batchSheet"
    title: qsTr("Пачка")
    iconName: "outline"
    wide: true
    property string modelId: Batches.models.length > 0 ? Batches.models[0].id : ""
    readonly property bool cloud: Batches.models.some(m => m.id === sheet.modelId && m.cloud)
    onAboutToShow: Batches.load()

    SettingCard {
        objectName: "batchNew"
        title: qsTr("Новая пачка")
        SettingRow {
            below: true
            hint: qsTr("Один запрос для каждого файла папки или строки таблицы — результат в таблицу")
            more: qsTr("Пачку ведёт хаб: модель отвечает на один вопрос за раз, каждый ответ сохраняется сразу — сбой ничего не теряет, «Продолжить» идёт с того же места. Локальная модель ждёт, пока видеокарта свободна, и уступает вашему чату; поля таблицы подставляются в запрос по их названиям в фигурных скобках.")
            Column {
                width: parent.width
                spacing: Theme.gap.sm
                Row {
                    width: parent.width
                    spacing: Theme.gap.sm
                    Field {
                        id: source
                        objectName: "batchSource"
                        width: parent.width - folderButton.width - tableButton.width - 2 * Theme.gap.sm
                        placeholderText: qsTr("Источник: папка с файлами или таблица CSV / Excel")
                    }
                    PlainButton { id: folderButton; text: qsTr("Папка…"); onClicked: folderDialog.open() }
                    PlainButton { id: tableButton; text: qsTr("Таблица…"); onClicked: tableDialog.open() }
                }
                Field {
                    id: prompt
                    objectName: "batchPrompt"
                    width: parent.width
                    placeholderText: qsTr("Запрос для каждого: «Выпиши дату и сумму»")
                }
                Flow {
                    width: parent.width
                    spacing: Theme.gap.xs
                    Repeater {
                        model: Batches.models
                        delegate: Chip {
                            required property var modelData
                            menu: false
                            active: sheet.modelId === modelData.id
                            // the cloud's icon, as every other cloud model has: the «☁» letter drew as a box (Д16.5)
                            iconName: modelData.cloud ? "cloud" : ""
                            text: modelData.name
                            onClicked: sheet.modelId = modelData.id
                        }
                    }
                }
                Field {
                    id: limit
                    objectName: "batchLimit"
                    visible: sheet.cloud
                    width: 220
                    placeholderText: qsTr("Не дороже, $")
                }
                Row {
                    spacing: Theme.gap.md
                    OnOff {
                        id: night
                        objectName: "batchNight"
                        text: qsTr("Только ночью (в тихие часы)")
                        onSwitched: (on) => checked = on  // the form keeps the choice itself
                    }
                    OnOff {
                        id: still
                        objectName: "batchStill"
                        text: qsTr("Ждать свободную видеокарту")
                        checked: true
                        onSwitched: (on) => checked = on
                    }
                }
                PlainButton {
                    objectName: "batchStart"
                    kind: "primary"
                    iconName: "play"
                    text: qsTr("Начать")
                    enabled: source.text.trim() !== "" && prompt.text.trim() !== "" && sheet.modelId !== ""
                    onClicked: Batches.make(source.text, prompt.text, sheet.modelId, limit.text, night.checked, still.checked)
                }
            }
        }
    }

    EmptyNote {  // none yet: said, not a blank half of the sheet (Д16.6)
        objectName: "batchEmpty"
        visible: Batches.items.length === 0
        iconName: "outline"
        text: qsTr("Пачек пока нет. Выберите папку и напишите просьбу — она уйдёт к каждому файлу.")
    }
    SettingCard {
        objectName: "batchList"
        title: qsTr("Пачки")
        visible: Batches.items.length > 0
        Repeater {
            model: Batches.items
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
                    elide: Text.ElideRight
                    text: row.modelData.name + " · " + row.modelData.statusText
                    color: Theme.p.text
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                    font.weight: Font.DemiBold
                }
                Text {
                    objectName: "batchDone_" + row.modelData.id
                    width: parent.width
                    wrapMode: Text.Wrap
                    text: [row.modelData.doneText, row.modelData.failedText, row.modelData.estimateText,
                           row.modelData.detail].filter(t => !!t).join(" · ")
                    color: row.modelData.status === "error" ? Theme.p.error : Theme.p.text_soft
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                }
                Row {
                    spacing: Theme.gap.md
                    PlainButton {
                        visible: row.modelData.status === "running" || row.modelData.status === "queued"
                        text: qsTr("Пауза")
                        onClicked: Batches.pause(row.modelData.id)
                    }
                    PlainButton {
                        visible: row.modelData.status === "paused" || row.modelData.status === "error"
                                 || row.modelData.status === "stopped"
                        text: qsTr("Продолжить")
                        onClicked: Batches.resume(row.modelData.id)
                    }
                    PlainButton {
                        visible: row.modelData.status !== "done" && row.modelData.status !== "stopped"
                        text: qsTr("Стоп")
                        onClicked: Batches.stop(row.modelData.id)
                    }
                    PlainButton {
                        visible: row.modelData.done > 0 || row.modelData.failed > 0
                        text: qsTr("Открыть таблицу")
                        onClicked: Batches.openTable(row.modelData.id)
                    }
                }
            }
        }
    }

    FolderDialog {
        id: folderDialog
        title: qsTr("Папка с файлами для пачки")
        onAccepted: source.text = Batches.localPath(selectedFolder.toString())
    }
    FileDialog {
        id: tableDialog
        title: qsTr("Таблица для пачки")
        nameFilters: [qsTr("Таблицы (*.csv *.xlsx)")]
        onAccepted: source.text = Batches.localPath(selectedFile.toString())
    }
}
