import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// Settings → «Перенос настроек» (D46, 13.10): every setting into one file, and back - what changes is shown first.
SettingsPage {
    id: sheet
    objectName: "settingsTransfer"
    title: qsTr("Перенос настроек")
    iconName: "external"
    navName: "settings_transfer"

    // (step О9) the window's own part named whole - the cross, the tray's menu and code completion (Н58), the layout
    // (25.4), what a new chat or task starts with: «тема окна» alone was said
    Text {
        width: parent.width
        wrapMode: Text.Wrap
        text: qsTr("Все настройки одним файлом: модели, бюджеты, проекты и их правила, агенты, расписания, папки и сайты агента, тихие часы, подключения без ключей, MCP-серверы — и настройки окна: тема, раскладка, крестик и меню трея, дописывание кода в редакторе, что выбрано для новых чатов и задач. Ключей, паролей и разговоров в файле нет. Перед загрузкой видно, что изменится.")
        color: Theme.p.muted
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.sm
    }
    Flow {
        width: parent.width
        spacing: Theme.gap.md
        PlainButton {
            objectName: "exportSettings"
            iconName: "external"
            text: qsTr("Сохранить все настройки в файл…")
            onClicked: settingsOut.open()
        }
        PlainButton {
            objectName: "importSettings"
            iconName: "download"
            text: qsTr("Загрузить из файла…")
            onClicked: settingsIn.open()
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
        onAccepted: if (Transfer.openFile(selectedFile.toString())) { sheet.close(); App.openUi("transfer") }
    }
}
