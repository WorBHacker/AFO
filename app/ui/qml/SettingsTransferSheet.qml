import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// Settings → «Перенос» (D46, 13.10): every setting into one file, and back - what changes is shown first.
SettingsPage {
    id: sheet
    objectName: "settingsTransfer"
    title: qsTr("Перенос")
    iconName: "external"
    navName: "settings_transfer"

    SettingCard {
        // (step О9) the window's own part named whole - the cross, the tray's menu and code completion (Н58), the
        // layout (25.4), what a new chat or task starts with: «тема окна» alone was said
        SettingRow {
            title: qsTr("Сохранить все настройки в файл")
            hint: qsTr("Без ключей, паролей и разговоров")
            more: Qt.platform.os === "osx"  // a Mac: its red button and menu bar (Д8.5)
                  ? qsTr("Все настройки одним файлом: модели, бюджеты, проекты и их правила, агенты, расписания, папки и сайты агента, тихие часы, подключения без ключей, MCP-серверы — и настройки окна: тема, раскладка, красная кнопка и меню в строке меню, дописывание кода в редакторе, что выбрано для новых чатов и задач. Ключей, паролей и разговоров в файле нет.")
                  : qsTr("Все настройки одним файлом: модели, бюджеты, проекты и их правила, агенты, расписания, папки и сайты агента, тихие часы, подключения без ключей, MCP-серверы — и настройки окна: тема, раскладка, крестик и меню трея, дописывание кода в редакторе, что выбрано для новых чатов и задач. Ключей, паролей и разговоров в файле нет.")
            PlainButton {
                objectName: "exportSettings"
                iconName: "external"
                text: qsTr("Сохранить…")
                onClicked: settingsOut.open()
            }
        }
        SettingRow {
            title: qsTr("Загрузить из файла")
            hint: qsTr("Перед загрузкой видно, что изменится")
            PlainButton {
                objectName: "importSettings"
                iconName: "download"
                text: qsTr("Загрузить…")
                onClicked: settingsIn.open()
            }
        }
    }
    FileDialog {
        id: settingsOut
        title: qsTr("Сохранить все настройки")
        fileMode: FileDialog.SaveFile
        defaultSuffix: "json"
        nameFilters: [qsTr("Настройки AFO (*.json)")]
        onAccepted: Transfer.exportTo(selectedFile.toString())
    }
    FileDialog {
        id: settingsIn
        title: qsTr("Загрузить настройки")
        fileMode: FileDialog.OpenFile
        nameFilters: [qsTr("Настройки AFO (*.json)")]
        onAccepted: if (Transfer.openFile(selectedFile.toString())) App.openUi("transfer")
    }
}
