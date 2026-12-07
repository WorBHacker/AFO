import QtQuick
import QtQuick.Controls.Basic

// Settings → «Хаб»: its address and data, its own actions, how long what it keeps for undoing stays (D30).
SettingsPage {
    id: sheet
    objectName: "settingsHub"
    title: qsTr("Хаб")
    iconName: "cpu"
    navName: "settings_hub"

    Text {
        width: parent.width
        text: qsTr("Адрес 127.0.0.1%1 · данные в %2").arg(App.hubPort).arg(App.dataDir)
        wrapMode: Text.Wrap
        color: Theme.p.muted
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.sm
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
    Flow {
        width: parent.width
        spacing: Theme.gap.md
        PlainButton { iconName: "refresh"; text: qsTr("Обновить список моделей"); onClicked: App.syncModels() }
        PlainButton { iconName: "folder"; text: qsTr("Открыть папку данных"); onClicked: App.openFolder(App.dataDir) }
        PlainButton {
            objectName: "openCheck"
            iconName: "activity"
            text: qsTr("Проверить систему…")
            onClicked: { sheet.close(); App.openUi("check-system") }
        }
        // asked first, as the sidebar's button (the settings' audit, Н53): an answer going on is cut
        PlainButton {
            objectName: "hubUnload"
            iconName: "cpu"
            text: qsTr("Выгрузить локальную модель")
            onClicked: App.askUnloadLocal()
        }
        PlainButton { kind: "danger"; iconName: "power"; text: qsTr("Остановить хаб и выйти"); onClicked: App.stopHub() }
    }
    // D30: snapshots of changed files, the agent's screen snapshots, terminal logs - a term and a size per kind
    SectionTitle { text: qsTr("Хранение") }
    Text {
        width: parent.width
        wrapMode: Text.Wrap
        text: qsTr("Хранение: копии файлов — до и после правок моделей и все версии файлов проектов (для отката и «Истории файла»), снимки экрана агента, журналы терминалов, картинки из «Нарисовать» и файлы проекта, заменённые при переносе правок из песочницы. Старше срока или сверх предела — удаляются, сначала самые старые; разговоры, задачи и расходы хранятся всегда.")
        color: Theme.p.muted
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.sm
    }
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

    Flow {
        width: parent.width
        spacing: Theme.gap.md
        Text { text: qsTr("Хранить, дней"); color: Theme.p.text_soft; font.family: Theme.uiFont; font.pixelSize: Theme.font.md; height: 34; verticalAlignment: Text.AlignVCenter }
        Field {
            id: keepDays
            objectName: "retentionDays"
            width: 72
            enabled: !!App.retention.days  // off until the hub has said its terms
            onEditingFinished: App.setRetention(text, keepGb.text)
        }
        Text { text: qsTr("не больше, ГБ каждого вида"); color: Theme.p.text_soft; font.family: Theme.uiFont; font.pixelSize: Theme.font.md; height: 34; verticalAlignment: Text.AlignVCenter }
        Field {
            id: keepGb
            objectName: "retentionGb"
            width: 72
            enabled: !!App.retention.days
            onEditingFinished: App.setRetention(keepDays.text, text)
        }
        // said while the hub cleans - minutes on a big store - and off: one cleaning at a time (Н51)
        PlainButton {
            objectName: "retentionPrune"
            iconName: "trash"
            enabled: !App.pruning
            text: App.pruning ? qsTr("Чищу…") : qsTr("Очистить старое сейчас")
            onClicked: App.pruneKept()
        }
    }
    // the hub's bounds (hub/retention.py DAYS, MAX_GB), said before a refusal says them (Н48)
    Text {
        objectName: "retentionBounds"
        width: parent.width
        wrapMode: Text.Wrap
        text: qsTr("можно: от 7 до 3650 дней, от 0,1 до 1000 ГБ")
        color: Theme.p.faint
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.sm
    }
    Text {
        objectName: "retentionUsage"
        visible: text !== ""
        width: parent.width
        wrapMode: Text.Wrap
        text: App.retention.usage ? qsTr("Сейчас: %1").arg(App.retention.usage) : ""
        color: Theme.p.faint
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.sm
    }
}
