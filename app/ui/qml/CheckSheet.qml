import QtQuick
import QtQuick.Controls.Basic

// «Проверить систему» (10.6, D37): what works and what does not, in plain words with what to do; «Собрать журналы»
// makes one file for whoever helps (no keys or tokens in it).
SettingsPage {  // a page of the settings window, an arrow back to its section (Д2.4)
    id: sheet
    objectName: "checkSheet"
    title: qsTr("Проверка системы")
    iconName: "activity"
    onAboutToShow: Check.run()

    function tone(t) { return t === "ok" ? Theme.p.ok : t === "warn" ? Theme.p.warn : t === "error" ? Theme.p.error : Theme.p.muted }

    Text {
        objectName: "checkSummary"
        width: parent.width
        wrapMode: Text.Wrap
        text: Check.summary
        leftPadding: summaryDots.room
        WaitDots { id: summaryDots }
        color: Theme.p.text
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.lg
        font.weight: Font.DemiBold
    }
    Repeater {
        model: Check.lines
        delegate: Row {
            id: line
            required property var modelData
            width: parent ? parent.width : 560
            spacing: Theme.gap.lg
            Rectangle {
                y: 6
                width: 9
                height: 9
                radius: Theme.radius.md
                color: sheet.tone(line.modelData.tone)
            }
            Column {
                width: line.width - 20
                spacing: Theme.gap.xxs
                Text {
                    width: parent.width
                    wrapMode: Text.Wrap
                    text: line.modelData.title + " — " + line.modelData.mark
                    color: Theme.p.text
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                }
                Text {
                    width: parent.width
                    wrapMode: Text.WrapAnywhere
                    text: line.modelData.text
                    color: Theme.p.muted
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                }
                Text {
                    visible: line.modelData.advice !== ""
                    width: parent.width
                    wrapMode: Text.Wrap
                    text: line.modelData.advice
                    color: sheet.tone(line.modelData.tone)
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                }
            }
        }
    }
    Row {
        spacing: Theme.gap.md
        PlainButton {
            iconName: "refresh"
            text: Check.busy ? qsTr("Проверяю…") : qsTr("Проверить ещё раз")
            busy: Check.busy
            enabled: !Check.busy
            onClicked: Check.run()
        }
        PlainButton {
            objectName: "collectLogs"
            iconName: "folder"
            text: qsTr("Собрать журналы для поддержки")
            enabled: !Check.busy
            onClicked: Check.collect()
        }
    }
    Text {
        width: parent.width
        wrapMode: Text.Wrap
        text: qsTr("В файле — эта проверка, версии и последние записи журналов; ключи и токены из них вырезаны. Базы с вашими разговорами в нём нет.")
        color: Theme.p.faint
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.xs
    }
}
