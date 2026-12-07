import QtQuick
import QtQuick.Controls.Basic

// Settings → «Язык и вид»: the window's language (it opens again in it, 10.5) and its theme.
SettingsPage {
    id: sheet
    objectName: "settingsLook"
    title: qsTr("Язык и вид")
    iconName: "sun"
    navName: "settings_look"

    SettingCard {
        // both words, whatever the window's language: whoever cannot read one finds the other (10.5)
        SettingRow {
            title: "Язык · Language"  // i18n: keep
            hint: qsTr("Окно откроется заново на выбранном языке")
            more: qsTr("Разговоры и агенты в хабе продолжат работу, пока окно открывается заново.")
            Segmented {
                objectName: "language"
                options: App.languages
                value: App.language
                onPicked: (id) => App.setLanguage(id)
            }
        }
        SettingRow {
            title: qsTr("Тема")
            Segmented {
                options: [
                    { id: "system", name: qsTr("Как в системе") },
                    { id: "light", name: qsTr("Светлая") },
                    { id: "dark", name: qsTr("Тёмная") }
                ]
                value: Theme.mode
                onPicked: (id) => App.setTheme(id)
            }
        }
    }
}
