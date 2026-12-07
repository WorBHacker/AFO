import QtQuick
import QtQuick.Controls.Basic

// Settings → «Вид» (Д2.3): the window's language (it opens again in it, 10.5), its theme and its moves.
SettingsPage {
    id: sheet
    objectName: "settingsLook"
    title: qsTr("Вид")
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
        // less motion (Д1.5) by the person's word: at once, the window is not opened again
        SettingRow {
            title: qsTr("Движение")
            hint: qsTr("Плавные переходы меню и окон")
            more: Qt.platform.os === "osx" ? qsTr("«Как в системе» на Mac — с движением.")
                                             : qsTr("«Как в системе» — как в Windows: «Специальные возможности → Визуальные эффекты → Анимация в Windows».")
            Segmented {
                objectName: "motion"
                options: [
                    { id: "system", name: qsTr("Как в системе") },
                    { id: "on", name: qsTr("Есть") },
                    { id: "off", name: qsTr("Нет") }
                ]
                value: Theme.motion
                onPicked: (id) => App.setMotion(id)
            }
        }
    }
}
