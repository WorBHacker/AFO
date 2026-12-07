import QtQuick
import QtQuick.Controls.Basic

// Settings → «Автономный агент»: the programs it may drive, its folders and sites, the quiet hours.
SettingsPage {
    id: sheet
    objectName: "settingsAgent"
    title: qsTr("Автономный агент")
    iconName: "agent"
    navName: "settings_agent"

    Text {
        width: parent.width
        wrapMode: Text.Wrap
        text: qsTr("Программы, которыми агент может управлять: хаб находит их сам и спрашивает о каждой новой.")
        color: Theme.p.text_soft
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.md
    }
    PlainButton {
        objectName: "openPrograms"
        iconName: "shield"
        text: qsTr("Программы для агента…")
        onClicked: { sheet.close(); App.openUi("programs") }
    }
    PlainButton {
        objectName: "openAgentAccess"
        iconName: "folder"
        text: qsTr("Папки и сайты для агента…")
        onClicked: { sheet.close(); App.openUi("agent-access") }
    }
    SectionTitle { text: qsTr("Тихие часы") }
    Row {
        objectName: "quietHours"
        spacing: Theme.gap.md
        OnOff {
            objectName: "quietEnabled"
            anchors.verticalCenter: parent.verticalCenter
            text: qsTr("Тихие часы: с")
            checked: Schedules.quiet.enabled !== false
            // the saved times, not the fields': a time the hub refused in one held the switch too (Н35)
            onSwitched: (on) => Schedules.setQuiet(on, Schedules.quiet.from || "23:00", Schedules.quiet.to || "08:00")
        }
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
    }  // a time is saved when its field is left (the row has no room for a button of its own); a refusal puts the
       // saved one back (Schedules.quietChanged)
    Text {
        width: parent.width
        wrapMode: Text.Wrap
        text: Schedules.quietText + "."
        color: Theme.p.faint
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.sm
    }
}
