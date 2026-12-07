import QtQuick
import QtQuick.Controls.Basic

// Settings → «Автономный агент»: the programs it may drive, its folders and sites, the quiet hours.
SettingsPage {
    id: sheet
    objectName: "settingsAgent"
    title: qsTr("Автономный агент")
    iconName: "agent"
    navName: "settings_agent"

    SettingCard {
        SettingLink {
            objectName: "openPrograms"
            iconName: "shield"
            title: qsTr("Программы для агента")
            hint: qsTr("Хаб находит их сам и спрашивает о каждой новой")
            onClicked: { sheet.close(); App.openUi("programs") }
        }
        SettingLink {
            objectName: "openAgentAccess"
            iconName: "folder"
            title: qsTr("Папки и сайты для агента")
            hint: qsTr("Куда агенту можно заходить без вопроса")
            onClicked: { sheet.close(); App.openUi("agent-access") }
        }
    }

    SettingCard {
        SettingRow {
            objectName: "quietHours"
            title: qsTr("Тихие часы")
            hint: Schedules.quiet.enabled === false ? qsTr("Выключены: задачи по расписанию начинаются в любое время")
                                                    : qsTr("Задачи не начинаются, сообщения агента ждут утра")
            // a time is saved when its field is left (the row has no room for a button of its own); a refusal puts
            // the saved one back (Schedules.quietChanged)
            Row {
                spacing: Theme.gap.md
                Field {
                    id: quietFrom
                    objectName: "quietFrom"
                    width: 70
                    text: Schedules.quiet.from || "23:00"
                    onEditingFinished: Schedules.setQuiet(Schedules.quiet.enabled !== false, quietFrom.text, quietTo.text)
                }
                Text {
                    text: qsTr("до")
                    color: Theme.p.text_soft
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                    anchors.verticalCenter: parent.verticalCenter
                }
                Field {
                    id: quietTo
                    objectName: "quietTo"
                    width: 70
                    text: Schedules.quiet.to || "08:00"
                    onEditingFinished: Schedules.setQuiet(Schedules.quiet.enabled !== false, quietFrom.text, quietTo.text)
                }
                OnOff {
                    objectName: "quietEnabled"
                    anchors.verticalCenter: parent.verticalCenter
                    Accessible.name: qsTr("Тихие часы")
                    checked: Schedules.quiet.enabled !== false
                    // the saved times, not the fields': a time the hub refused in one held the switch too (Н35)
                    onSwitched: (on) => Schedules.setQuiet(on, Schedules.quiet.from || "23:00", Schedules.quiet.to || "08:00")
                }
            }
        }
    }
}
