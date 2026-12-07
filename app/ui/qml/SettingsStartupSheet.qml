import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// Settings → «Запуск»: the hub at Windows' sign-in, llama-swap started by the hub, and where llama-swap's config and
// its start are (10.3): chosen here, the running one's (found), or AFO's default.
SettingsPage {
    id: sheet
    objectName: "settingsStartup"
    title: qsTr("Запуск")
    iconName: "power"
    navName: "settings_startup"
    // the section's dot (it was the settings list's warning): no engine yet, or llama-swap's file not there
    warn: startup.engineMissing || (App.autostart.llama_swap_script !== undefined && !App.autostart.llama_swap_found)
          || App.autostart.llama_swap_config_found === false
    // the state as it is now - changed in «Трей», by another window, by llama-swap started since (the settings'
    // audit, Н49: read once, at the connect)
    onShown: App.loadAutostart()

    Column {
        id: startup
        // no llama-swap anywhere yet - none chosen, none running, AFO's own engine not installed: one calm line
        readonly property bool engineMissing: App.autostart.llama_swap_config_source === "default"
            && App.autostart.llama_swap_config_found === false && App.autostart.llama_swap_script_source === "default"
            && App.autostart.llama_swap_found === false
        width: parent.width
        spacing: Theme.gap.sm
        OnOff {
            objectName: "autostartLogin"
            text: Qt.platform.os === "osx" ? qsTr("Запускать AFO при входе в macOS — сразу в строку меню")
                                             : qsTr("Запускать AFO при входе в Windows — сразу в трей")
            checked: !!App.autostart.login
            onSwitched: (on) => App.setAutostart("login", on)
        }
        LoginElsewhere { width: parent.width }
        OnOff {
            objectName: "autostartLlamaSwap"
            text: qsTr("Хаб сам запускает llama-swap, если тот не отвечает")
            checked: App.autostart.llama_swap !== false
            onSwitched: (on) => App.setAutostart("llama_swap", on)
        }
        Text {
            width: parent.width
            wrapMode: Text.Wrap
            visible: App.autostart.llama_swap_script !== undefined && !App.autostart.llama_swap_found
                     && !startup.engineMissing
            text: qsTr("Запуск llama-swap не найден: %1").arg(App.autostart.llama_swap_script || "")
            color: Theme.p.warn
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
        }
        Text {
            objectName: "engineMissing"
            visible: startup.engineMissing
            width: parent.width
            wrapMode: Text.Wrap
            text: qsTr("Движок локальных моделей ещё не установлен: его скачает и запустит мастер первого запуска. Если llama-swap у вас уже есть — запустите его или укажите его конфиг и программу ниже.")
            color: Theme.p.text_soft
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
        }
        PlainButton {
            visible: startup.engineMissing
            iconName: "sparkle"
            text: qsTr("Мастер первого запуска…")
            onClicked: { sheet.close(); App.openUi("setup") }
        }
        Repeater {
            model: [
                { id: "llama_swap_config", name: qsTr("Конфиг llama-swap"), path: App.autostart.llama_swap_config || "",
                  found: App.autostart.llama_swap_config_found, source: App.autostart.llama_swap_config_source || "" },
                { id: "llama_swap_start", name: qsTr("Запуск llama-swap"), path: App.autostart.llama_swap_script || "",
                  found: App.autostart.llama_swap_found, source: App.autostart.llama_swap_script_source || "" }
            ]
            delegate: Column {
                id: place
                required property var modelData
                width: parent ? parent.width : 400
                spacing: Theme.gap.xs
                Text {
                    width: parent.width
                    wrapMode: Text.WrapAnywhere
                    text: place.modelData.name + ": " + (place.modelData.path || "—")
                          + (place.modelData.source === "chosen" ? qsTr(" (выбран вами)")
                             : place.modelData.source === "env" ? qsTr(" (задан переменной окружения)")
                             : place.modelData.source === "found" ? qsTr(" (у запущенного llama-swap)") : "")
                          + (place.modelData.found === false && !startup.engineMissing ? qsTr(" — файла нет") : "")
                    color: place.modelData.found === false && !startup.engineMissing ? Theme.p.warn : Theme.p.muted
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                }
                Row {
                    spacing: Theme.gap.sm
                    // a variable goes first: a choice here would change nothing, the hub refuses it (the settings'
                    // audit, Н47)
                    PlainButton {
                        objectName: "choose_" + place.modelData.id
                        visible: place.modelData.source !== "env"
                        iconName: "folder"
                        text: qsTr("Выбрать…")
                        onClicked: { pathDialog.what = place.modelData.id; pathDialog.open() }
                    }
                    PlainButton {
                        visible: place.modelData.source === "chosen"
                        text: qsTr("По умолчанию")
                        onClicked: App.chooseLlamaSwap(place.modelData.id, "")
                    }
                }
                Text {
                    objectName: "envNote_" + place.modelData.id
                    visible: place.modelData.source === "env"
                    width: parent.width
                    wrapMode: Text.Wrap
                    text: qsTr("задан переменной окружения — выбор здесь не действует")
                    color: Theme.p.faint
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                }
            }
        }
        // a config chosen while llama-swap runs: the hub reads it at once, llama-swap at its next start (the settings'
        // audit, Н10); restarted from here only when AFO started it and no other AFO goes through it - else the line
        // says why (step О8 г: no word why the button was not there)
        Text {
            objectName: "llamaSwapOldConfig"
            visible: !!App.autostart.llama_swap_config_running
            width: parent.width
            wrapMode: Text.WrapAtWordBoundaryOrAnywhere  // the words whole, a long path wherever it must
            text: qsTr("llama-swap сейчас работает со старым конфигом (%1). Новый вступит в силу после перезапуска llama-swap.")
                  .arg(App.autostart.llama_swap_config_running || "")
                  + (App.autostart.llama_swap_restart !== true && !!App.autostart.llama_swap_restart_why
                     ? " " + qsTr("Перезапустить отсюда нельзя: %1.").arg(App.autostart.llama_swap_restart_why) : "")
            color: Theme.p.warn
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
        }
        PlainButton {
            objectName: "restartLlamaSwap"
            visible: !!App.autostart.llama_swap_config_running && App.autostart.llama_swap_restart === true
            enabled: !App.restartingLlamaSwap
            iconName: "refresh"
            text: App.restartingLlamaSwap ? qsTr("Перезапускаю…") : qsTr("Перезапустить llama-swap")
            onClicked: App.restartLlamaSwap()
        }
        FileDialog {
            id: pathDialog
            property string what
            title: what === "llama_swap_config" ? qsTr("Конфиг llama-swap") : qsTr("Программа или скрипт запуска llama-swap")
            fileMode: FileDialog.OpenFile
            nameFilters: what === "llama_swap_config" ? [qsTr("Конфиг llama-swap (*.yaml *.yml)")]
                                                       : Qt.platform.os === "osx" ? [qsTr("llama-swap или скрипт (llama-swap *.sh *.command)")]
                                                       : [qsTr("llama-swap или скрипт (*.exe *.cmd *.bat)")]
            onAccepted: App.chooseLlamaSwap(what, selectedFile.toString())
        }
    }
}
