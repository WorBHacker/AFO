import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// The new task's «Когда» (9.7, Q23): now, by time (every day, on days of the week, every N hours), or on an event (a
// new file in a folder, a message to the bot). A schedule may control the computer only if allowed here.
Column {
    id: panel
    objectName: "schedulePanel"
    spacing: Theme.gap.md
    readonly property var d: Schedules.draft
    property bool chooser: true  // «now / by time / on an event» here; the Agent input has it as a chip

    component Label: Text {
        color: Theme.p.faint
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.sm
        font.weight: Font.DemiBold
    }
    component Hint: Text {
        width: panel.width
        wrapMode: Text.Wrap
        color: Theme.p.muted
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.sm
    }

    Label { visible: panel.chooser; text: qsTr("Когда") }
    Segmented {
        visible: panel.chooser
        objectName: "scheduleWhen"
        options: Schedules.whenOptions
        value: panel.d.when
        onPicked: (id) => Schedules.setField("when", id)
    }

    // ---------- by time ----------
    Column {
        visible: panel.d.when === "time"
        width: parent.width
        spacing: Theme.gap.md
        Segmented {
            objectName: "scheduleEvery"
            options: Schedules.everyOptions
            value: panel.d.every
            onPicked: (id) => Schedules.setField("every", id)
        }
        Flow {
            visible: panel.d.every === "weekdays"
            spacing: Theme.gap.xs
            Repeater {
                model: Schedules.dayNames
                delegate: Chip {
                    required property var modelData
                    required property int index
                    menu: false
                    text: modelData
                    active: panel.d.dayFlags[index]
                    onClicked: Schedules.toggleDay(index + 1)
                }
            }
        }
        Row {
            spacing: Theme.gap.md
            Label { text: panel.d.every === "hours" ? qsTr("Каждые, ч") : qsTr("В"); anchors.verticalCenter: parent.verticalCenter }
            Field {
                objectName: panel.d.every === "hours" ? "scheduleHours" : "scheduleAt"
                width: 90
                text: panel.d.every === "hours" ? panel.d.hours : panel.d.at
                placeholderText: panel.d.every === "hours" ? "6" : "09:00"
                onEditingFinished: Schedules.setField(panel.d.every === "hours" ? "hours" : "at", text)
            }
        }
    }

    // ---------- on an event ----------
    Column {
        visible: panel.d.when === "event"
        width: parent.width
        spacing: Theme.gap.md
        Segmented {
            objectName: "scheduleEvent"
            options: Schedules.eventOptions
            value: panel.d.event
            onPicked: (id) => Schedules.setField("event", id)
        }
        Row {
            visible: panel.d.event === "file"
            width: parent.width
            spacing: Theme.gap.md
            Field {
                objectName: "scheduleFolder"
                width: parent.width - pattern.width - choose.width - 16
                text: panel.d.folder
                // a Mac's folder as its home names it: the hub reads ~ (hub/schedule.py)
                placeholderText: Qt.platform.os === "osx" ? qsTr("Папка, например ~/Downloads") : qsTr("Папка, например D:\\Входящие")
                onEditingFinished: Schedules.setField("folder", text)
            }
            Field {
                id: pattern
                objectName: "schedulePattern"
                width: 90
                text: panel.d.pattern
                placeholderText: "*.pdf"
                onEditingFinished: Schedules.setField("pattern", text)
            }
            PlainButton { id: choose; iconName: "folder"; text: qsTr("Выбрать…"); onClicked: folderDialog.open() }
        }
        Field {
            visible: panel.d.event === "mail"
            objectName: "scheduleWords"
            width: parent.width
            text: panel.d.words
            placeholderText: qsTr("Слова в отправителе или теме (пусто — любое новое письмо)")
            onEditingFinished: Schedules.setField("words", text)
        }
        Field {
            visible: panel.d.event === "telegram"
            objectName: "scheduleContains"
            width: parent.width
            text: panel.d.contains
            placeholderText: qsTr("Слова в сообщении (пусто — любое сообщение боту)")
            onEditingFinished: Schedules.setField("contains", text)
        }
        Hint {
            text: panel.d.event === "file"
                  ? qsTr("Путь нового файла агент получит как данные. Файлы, появившиеся в тихие часы, он разберёт утром.")
                  : panel.d.event === "mail"
                  ? qsTr("Хаб заглядывает во «Входящие» раз в пару минут; отправителя и тему письма агент получит как данные. Почта подключается в «Подключениях».")
                  : qsTr("Сообщение вашему Telegram-боту (из привязанного чата) запустит задачу; текст агент получит как данные.")
        }
    }

    Row {
        visible: panel.d.when !== "now"
        spacing: Theme.gap.lg
        Label { text: qsTr("Управлять компьютером"); anchors.verticalCenter: parent.verticalCenter }
        Segmented {
            objectName: "scheduleComputer"
            options: [{ id: "no", name: qsTr("нельзя") }, { id: "yes", name: qsTr("можно") }]
            value: panel.d.computer ? "yes" : "no"
            onPicked: (id) => Schedules.setComputer(id === "yes")
        }
    }
    Hint {
        visible: panel.d.when !== "now"
        text: qsTr("%1. Подтверждения задача спросит как обычно — карточкой и в Telegram.").arg(Schedules.quietText)
    }
    Text {
        objectName: "scheduleError"
        visible: text !== ""
        width: parent.width
        wrapMode: Text.Wrap
        text: Schedules.error
        color: Theme.p.error
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.md
    }

    FolderDialog {
        id: folderDialog
        title: qsTr("Папка, в которой ждать новые файлы")
        onAccepted: Schedules.chooseFolder(selectedFolder.toString())
    }
}
