import QtQuick
import QtQuick.Controls.Basic

// «Проверить систему» (10.6, D37): what works and what does not, in plain words with what to do; «Собрать журналы»
// makes one file for whoever helps (no keys or tokens in it). In rows and cards (Design.md, Д2.8): a line of the
// check is a row - its name, what to do (or what was found) under it, its mark on the right; the rest under
// «Подробнее».
SettingsPage {  // a page of the settings window, an arrow back to its section (Д2.4)
    id: sheet
    objectName: "checkSheet"
    title: qsTr("Проверка системы")
    iconName: "activity"
    onAboutToShow: Check.run()

    function tone(t) { return t === "ok" ? Theme.p.ok : t === "warn" ? Theme.p.warn : t === "error" ? Theme.p.error : Theme.p.muted }

    SettingCard {
        SettingRow {
            title: Check.summary
            titleName: "checkSummary"
            waiting: Check.summary.endsWith("…")
            hint: qsTr("Что работает, что нет и что с этим делать")
            PlainButton {
                iconName: "refresh"
                text: Check.busy ? qsTr("Проверяю…") : qsTr("Проверить ещё раз")
                busy: Check.busy
                enabled: !Check.busy
                onClicked: Check.run()
            }
        }
    }

    SettingCard {
        visible: Check.lines.length > 0
        Repeater {
            model: Check.lines
            delegate: SettingRow {
                id: line
                required property var modelData
                // what to do, where there is something; otherwise what was found
                readonly property string said: modelData.advice !== "" ? modelData.advice : modelData.text
                // the line cut at the row's end: its whole word under «Подробнее»
                readonly property bool cut: measure.advanceWidth > width - 48 - mark.width
                title: modelData.title
                hint: said
                warn: modelData.advice !== "" && modelData.tone !== "ok"
                // the programs' names, paths and addresses (`detail`) only here (DirectorIssues 193)
                more: (modelData.advice !== "" ? [modelData.text, modelData.advice, modelData.detail]
                                               : [cut ? modelData.text : "", modelData.detail]).filter(s => s).join("\n")
                TextMetrics { id: measure; font.family: Theme.uiFont; font.pixelSize: Theme.font.sm; text: line.said }
                Row {
                    id: mark
                    spacing: Theme.gap.sm
                    Rectangle {
                        width: 8
                        height: 8
                        radius: height / 2
                        color: sheet.tone(line.modelData.tone)
                        anchors.verticalCenter: parent.verticalCenter
                    }
                    Text {
                        text: line.modelData.mark
                        color: sheet.tone(line.modelData.tone)
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.sm
                    }
                }
            }
        }
    }

    SettingCard {
        SettingRow {
            title: qsTr("Журналы")
            hint: qsTr("Одним файлом — для того, кто помогает")
            more: qsTr("В файле — эта проверка, версии и последние записи журналов; ключи и токены из них вырезаны. Базы с вашими разговорами в нём нет.")
            PlainButton {
                objectName: "collectLogs"
                iconName: "folder"
                text: qsTr("Собрать журналы для поддержки")
                enabled: !Check.busy
                onClicked: Check.collect()
            }
        }
    }
}
