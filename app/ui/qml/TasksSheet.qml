import QtQuick
import QtQuick.Controls.Basic

// A coordinator's board (16.4, D50): each task - the agent and its model, the status (one that waits for the user
// says so), what it waits for, how long, what it cost, its check, why it stopped; «Открыть» opens its run. In rows and
// cards as the settings (Design.md, Д3.7б, З39): the introduction one line and «Подробнее»; the tasks a card of rows -
// the task's name on the left, its status and «Открыть» on the right, its model, time, cost and check in one line
// under the name, why it stopped under «Подробнее»; none yet - the word in the middle.
WindowSheet {  // a window in the middle (Д3.4)
    id: sheet
    objectName: "tasksSheet"
    title: qsTr("Подзадачи координатора")
    iconName: "agent"
    wide: true
    onAboutToShow: Tasks.load()

    function toneColor(tone) {
        return tone === "ok" ? Theme.p.ok : tone === "warn" ? Theme.p.warn : tone === "error" ? Theme.p.error
             : tone === "accent" ? Theme.p.accent : Theme.p.faint
    }

    FoldNote {
        color: Theme.p.muted
        text: Qt.platform.os === "osx"  // a Mac's one graphics is its chip's (Д8.3)
              ? qsTr("Подзадачи без зависимостей идут сразу: облачные — вместе, локальные — по одной, графика чипа одна. Запросы подтверждения подзадач видны и здесь, у координатора.")
              : qsTr("Подзадачи без зависимостей идут сразу: облачные — вместе, локальные — по одной, видеокарта одна. Запросы подтверждения подзадач видны и здесь, у координатора.")
    }

    SettingCard {
        visible: Tasks.rows.length > 0
        Repeater {
            model: Tasks.rows
            delegate: SettingRow {
                id: entry
                required property var modelData
                objectName: "taskRow_" + modelData.id
                title: "[" + modelData.id + "] «" + modelData.agent + "»"
                hint: [modelData.model, modelData.after, modelData.time, modelData.cost, modelData.check]
                      .filter(function (s) { return s !== "" }).join(" · ")
                more: modelData.detail
                Row {
                    spacing: Theme.gap.lg
                    Rectangle {
                        anchors.verticalCenter: parent.verticalCenter
                        width: chip.implicitWidth + 16
                        height: 20
                        radius: height / 2
                        color: "transparent"
                        border.color: sheet.toneColor(entry.modelData.tone)
                        Text {
                            id: chip
                            objectName: "taskStatus_" + entry.modelData.id
                            anchors.centerIn: parent
                            text: entry.modelData.statusText
                            color: sheet.toneColor(entry.modelData.tone)
                            font.family: Theme.uiFont
                            font.pixelSize: Theme.font.xs
                        }
                    }
                    Item {  // its place kept where the task has no run yet: the statuses stand in one column
                        width: openButton.implicitWidth
                        height: openButton.implicitHeight
                        anchors.verticalCenter: parent.verticalCenter
                        PlainButton {
                            id: openButton
                            objectName: "taskOpen_" + entry.modelData.id
                            visible: entry.modelData.runId !== ""
                            text: qsTr("Открыть")
                            onClicked: { sheet.close(); Tasks.openRun(entry.modelData.runId) }
                        }
                    }
                }
            }
        }
    }

    // none yet: the word in the middle of the window (Design.md, «Правила минимализма», 6)
    Item {
        visible: Tasks.rows.length === 0
        width: parent.width
        height: 320
        Column {
            anchors.centerIn: parent
            spacing: Theme.gap.lg
            Icon { name: "agent"; size: 28; tint: Theme.p.faint; anchors.horizontalCenter: parent.horizontalCenter }
            Text {
                text: qsTr("Подзадач пока нет.")
                color: Theme.p.muted
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.md
                anchors.horizontalCenter: parent.horizontalCenter
            }
        }
    }
}
