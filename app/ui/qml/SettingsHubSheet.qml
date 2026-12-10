import QtQuick
import QtQuick.Controls.Basic

// Settings → «Хаб и хранение»: its address and data, its own actions, how long what it keeps for undoing stays (D30); what
// cannot be taken back - a card of its own at the bottom (Д2.5).
SettingsPage {
    id: sheet
    objectName: "settingsHub"
    title: qsTr("Хаб и хранение")
    iconName: "cpu"
    navName: "settings_hub"

    // the terms and «Сейчас: …» as they are now, not as at the connect (the settings' audit, Н49)
    onShown: App.loadRetention()

    // a field is set from the hub's terms unless it is being typed in - an answer, a refusal puts the kept term back
    // in a field left (the settings' audit, Н48: a refused «3» stayed and went again with the size)
    function showRetention() {
        if (!keepDays.activeFocus)
            keepDays.text = App.retention.days || ""
        if (!keepGb.activeFocus)
            keepGb.text = App.retention.maxGb || ""
    }
    Component.onCompleted: showRetention()
    Connections {
        target: App
        function onRetentionChanged() { sheet.showRetention() }
    }

    SettingCard {
        SettingRow {
            title: qsTr("Адрес")
            hint: qsTr("Хаб отвечает только этому компьютеру")
            Text {
                text: "127.0.0.1" + App.hubPort
                color: Theme.p.text_soft
                font.family: Theme.monoFont
                font.pixelSize: Theme.font.md
            }
        }
        SettingRow {
            title: qsTr("Папка данных")
            hint: App.dataDir
            PlainButton { iconName: "folder"; text: qsTr("Открыть"); onClicked: App.openFolder(App.dataDir) }
        }
        SettingRow {
            title: qsTr("Список моделей")
            hint: qsTr("Прочитать заново у движка и поставщиков")
            PlainButton { iconName: "refresh"; text: qsTr("Обновить"); onClicked: App.syncModels() }
        }
        // asked first, as the sidebar's button (the settings' audit, Н53): an answer going on is cut
        SettingRow {
            title: qsTr("Загруженная модель")
            hint: qsTr("Освободить её память; идущий ответ оборвётся — AFO спросит")
            PlainButton {
                objectName: "hubUnload"
                iconName: "cpu"
                text: qsTr("Выгрузить")
                onClicked: App.askUnloadLocal()
            }
        }
        SettingLink {
            objectName: "openCheck"
            iconName: "activity"
            title: qsTr("Проверить систему")
            hint: qsTr("Что работает и что нет; журналы одним файлом")
            onClicked: App.openUi("check-system")
        }
    }
    // 43.9: another program holds the hub's own port - where its address was typed by hand, the new one goes
    Text {
        objectName: "hubMoved"
        visible: text !== ""
        width: parent.width
        text: App.hubMoved
        wrapMode: Text.Wrap
        color: Theme.p.warn
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.sm
    }

    // D30: snapshots of changed files, the agent's screen snapshots, terminal logs - a term and a size per kind
    SettingCard {
        title: qsTr("Хранение")
        SettingRow {
            title: qsTr("Хранить, дней")
            hint: qsTr("Копии файлов, снимки экрана агента, журналы терминалов")
            more: qsTr("Хранение: копии файлов — до и после правок моделей и все версии файлов проектов (для отката и «Истории файла»), снимки экрана агента, журналы терминалов, картинки из «Нарисовать» и файлы проекта, заменённые при переносе правок из песочницы. Старше срока или сверх предела — удаляются, сначала самые старые; разговоры, задачи и расходы хранятся всегда.")
            Field {
                id: keepDays
                objectName: "retentionDays"
                width: 72
                enabled: !!App.retention.days  // off until the hub has said its terms
                onEditingFinished: App.setRetention(text, keepGb.text)
            }
        }
        SettingRow {
            title: qsTr("Не больше, ГБ каждого вида")
            hint: qsTr("Сверх предела удаляются самые старые")
            Field {
                id: keepGb
                objectName: "retentionGb"
                width: 72
                enabled: !!App.retention.days
                onEditingFinished: App.setRetention(keepDays.text, text)
            }
        }
        // said while the hub cleans - minutes on a big store - and off: one cleaning at a time (Н51)
        SettingRow {
            title: qsTr("Очистить старое сейчас")
            hint: qsTr("То, что старше срока или сверх предела")
            more: App.retention.usage ? qsTr("Сейчас: %1").arg(App.retention.usage) : ""
            PlainButton {
                objectName: "retentionPrune"
                iconName: "trash"
                enabled: !App.pruning
                text: App.pruning ? qsTr("Чищу…") : qsTr("Очистить")
                busy: App.pruning
                onClicked: App.pruneKept()
            }
        }
    }
    // the hub's bounds (hub/retention.py DAYS, MAX_GB), said before a refusal says them (Н48) - each with what it
    // bounds, the days in years too: «можно: от 7 до 3650 дней, от 0,1 до 1000 ГБ» read as a slip of the pen for 365
    // (the user, 2026-12-10: «не правильное информация… помоему там было 365 а не 3650»; it was 3650 from the first day)
    Text {
        objectName: "retentionBounds"
        width: parent.width
        leftPadding: 4
        wrapMode: Text.Wrap
        text: qsTr("Срок: от 7 до 3650 дней (до 10 лет). Предел: от 0,1 до 1000 ГБ")
        color: Theme.p.faint
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.sm
    }

    // what cannot be taken back: a card of its own at the bottom, in the error colour; the button asks first (Design.md,
    // Д2.5 - З11: «Остановить хаб и выйти» stood among the ordinary buttons)
    SettingCard {
        objectName: "dangerCard"
        danger: true
        title: qsTr("Осторожно")
        SettingRow {
            title: qsTr("Остановить хаб и выйти")
            hint: qsTr("Остановятся окно, хаб, модели и движок")
            more: qsTr("Идущие ответы и работа «Студии» прервутся, загрузки моделей встанут на паузу, модели выгрузятся. AFO сначала спросит.")
            PlainButton {
                objectName: "hubStop"
                kind: "danger"
                iconName: "power"
                text: qsTr("Остановить…")
                onClicked: App.stopHub()
            }
        }
    }
}
