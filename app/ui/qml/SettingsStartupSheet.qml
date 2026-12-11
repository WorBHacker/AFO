import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// Settings → «Запуск и трей» (Д2.3: «Запуск» and «Трей и видеокарта» together, «Запускать при входе» once - З9): AFO
// at Windows' sign-in, what the window's cross does, the tray menu's items; llama-swap started by the hub, where its
// config and its start are (10.3) - chosen here, the running one's (found), or AFO's default; and «Видеокарта —
// моделям» (43.7): programs that are not games go to the integrated graphics through Windows' own «Графика» setting
// (from their next start), each program's place and why, the person's choice for one, «Вернуть как было» - the only
// way back: the programs stay there after «Выход» too. A Mac (M2.3): its chip's graphics is the only one and there
// is no «Графика» - neither the card's section nor its item in the tray's menu. A Mac says its own words: the menu
// bar for the tray, the red button for the cross (its traffic light closes the window, Д8.2).
SettingsPage {
    id: sheet
    objectName: "settingsStartup"
    title: Qt.platform.os === "osx" ? qsTr("Запуск и строка меню") : qsTr("Запуск и трей")
    iconName: "power"
    navName: "settings_startup"
    // no llama-swap anywhere yet - none chosen, none running, AFO's own engine not installed: one calm line
    readonly property bool engineMissing: App.autostart.llama_swap_config_source === "default"
        && App.autostart.llama_swap_config_found === false && App.autostart.llama_swap_script_source === "default"
        && App.autostart.llama_swap_found === false
    // the section's dot (it was the settings list's warning): no engine yet, or llama-swap's file not there
    warn: engineMissing || (App.autostart.llama_swap_script !== undefined && !App.autostart.llama_swap_found)
          || App.autostart.llama_swap_config_found === false
    // the state as it is now - changed by another window, by llama-swap started since (the settings' audit, Н49:
    // read once, at the connect)
    onShown: { App.loadAutostart(); Gpu.load() }

    SettingCard {
        SettingRow {
            title: Qt.platform.os === "osx" ? qsTr("Запускать AFO при входе в macOS") : qsTr("Запускать AFO при входе в Windows")
            hint: Qt.platform.os === "osx" ? qsTr("Сразу в строку меню, без окна") : qsTr("Сразу в трей, без окна")
            OnOff {
                objectName: "autostartLogin"
                Accessible.name: qsTr("Запускать AFO при входе")
                checked: !!App.autostart.login
                onSwitched: (on) => App.setAutostart("login", on)
            }
        }
        SettingRow {  // another copy of AFO starts at sign-in: which, and «Запускать эту»
            visible: (App.autostart.login_other || "") !== ""
            below: true
            LoginElsewhere { width: parent.width }
        }
        SettingRow {
            title: Qt.platform.os === "osx" ? qsTr("Красная кнопка прячет окно в строку меню") : qsTr("Крестик прячет окно в трей")
            hint: App.hasTray ? qsTr("AFO работает дальше")
                  : Qt.platform.os === "osx" ? qsTr("Значка в строке меню сейчас нет — красная кнопка закрывает окно.")
                  : qsTr("Значка в трее сейчас нет — крестик закрывает окно.")
            warn: !App.hasTray
            more: Qt.platform.os === "osx" ? qsTr("«Выход» в строке меню останавливает всё: окно, хаб, модели и движок, который запускает AFO.")
                                             : qsTr("«Выход» в меню трея останавливает всё: окно, хаб, модели и движок, который запускает AFO.")
            OnOff {
                objectName: "closeToTray"
                Accessible.name: Qt.platform.os === "osx" ? qsTr("Красная кнопка прячет окно в строку меню") : qsTr("Крестик прячет окно в трей")
                checked: App.closeToTray
                onSwitched: (on) => App.setCloseToTray(on)
            }
        }
    }

    SettingCard {
        title: Qt.platform.os === "osx" ? qsTr("В меню значка в строке меню") : qsTr("В меню трея")
        Repeater {
            model: [
                { id: "projects", name: qsTr("Проекты") },
                { id: "model", name: qsTr("Загруженная модель") },
                { id: "quiet", name: qsTr("Тихие часы") },
                { id: "gpu", name: qsTr("Видеокарта — моделям") }
            ].filter(item => item.id !== "gpu" || Gpu.possible)  // a Mac has no card to give (M2.3)
            delegate: SettingRow {
                id: item
                required property var modelData
                title: modelData.name
                OnOff {
                    objectName: "trayItem_" + item.modelData.id
                    Accessible.name: item.modelData.name
                    checked: !!App.trayItems[item.modelData.id]
                    onSwitched: (on) => App.setTrayItem(item.modelData.id, on)
                }
            }
        }
    }

    // the engine in AFO's words (DirectorIssues 193): «движок», «файл настроек движка»; the program's name - llama-swap,
    // its config.yaml - under «Подробнее»
    SettingCard {
        title: qsTr("Движок")
        SettingRow {
            title: qsTr("Хаб сам запускает движок")
            hint: qsTr("Если он не отвечает")
            more: qsTr("Движок — программа llama-swap, которая запускает локальные модели. Хаб запускает её сам, когда она не отвечает.")
            OnOff {
                objectName: "autostartLlamaSwap"
                Accessible.name: qsTr("Хаб сам запускает движок")
                checked: App.autostart.llama_swap !== false
                onSwitched: (on) => App.setAutostart("llama_swap", on)
            }
        }
        SettingRow {
            objectName: "engineMissing"
            visible: sheet.engineMissing
            title: qsTr("Движок локальных моделей ещё не установлен")
            hint: qsTr("Его скачает и запустит мастер первого запуска")
            more: qsTr("Если llama-swap у вас уже есть — запустите его или укажите ниже его файл настроек (config.yaml) и программу.")
            PlainButton {
                iconName: "sparkle"
                text: qsTr("Мастер…")
                onClicked: App.openUi("setup")
            }
        }
        Repeater {
            model: [
                { id: "llama_swap_config", name: qsTr("Файл настроек движка"), path: App.autostart.llama_swap_config || "",
                  found: App.autostart.llama_swap_config_found, source: App.autostart.llama_swap_config_source || "",
                  more: qsTr("config.yaml программы llama-swap: какие модели есть и как запускается каждая.") },
                { id: "llama_swap_start", name: qsTr("Запуск движка"), path: App.autostart.llama_swap_script || "",
                  found: App.autostart.llama_swap_found, source: App.autostart.llama_swap_script_source || "",
                  more: qsTr("Программа llama-swap или скрипт, которым хаб запускает движок.") }
            ]
            delegate: SettingRow {
                id: place
                required property var modelData
                readonly property bool lost: modelData.found === false && !sheet.engineMissing
                title: modelData.name
                       + (modelData.source === "chosen" ? qsTr(" (выбран вами)")
                          : modelData.source === "env" ? qsTr(" (задан переменной окружения)")
                          : modelData.source === "found" ? qsTr(" (у запущенного движка)") : "")
                hint: (modelData.path || "—") + (lost ? qsTr(" — файла нет") : "")
                warn: lost
                more: modelData.more
                below: true
                Row {
                    spacing: Theme.gap.sm
                    // a variable goes first: a choice here would change nothing, the hub refuses it (the settings'
                    // audit, Н47)
                    Text {
                        objectName: "envNote_" + place.modelData.id
                        visible: place.modelData.source === "env"
                        text: qsTr("задан переменной окружения — выбор здесь не действует")
                        color: Theme.p.faint
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.sm
                    }
                    PlainButton {
                        visible: place.modelData.source === "chosen"
                        text: qsTr("По умолчанию")
                        onClicked: App.chooseLlamaSwap(place.modelData.id, "")
                    }
                    PlainButton {
                        objectName: "choose_" + place.modelData.id
                        visible: place.modelData.source !== "env"
                        iconName: "folder"
                        text: qsTr("Выбрать…")
                        onClicked: { pathDialog.what = place.modelData.id; pathDialog.open() }
                    }
                }
            }
        }
        // a config chosen while llama-swap runs: the hub reads it at once, llama-swap at its next start (the settings'
        // audit, Н10); restarted from here only when AFO started it and no other AFO goes through it - else the line
        // says why (step О8 г: no word why the button was not there). The old file's path under «Подробнее» (193)
        SettingRow {
            id: oldConfig
            readonly property bool may: App.autostart.llama_swap_restart === true
            readonly property string why: !may && !!App.autostart.llama_swap_restart_why
                                          ? qsTr("Перезапустить отсюда нельзя: %1.").arg(App.autostart.llama_swap_restart_why) : ""
            visible: !!App.autostart.llama_swap_config_running
            title: qsTr("Движок работает со старым файлом настроек")
            titleName: "llamaSwapOldConfig"
            hint: why !== "" ? why : qsTr("Новый вступит в силу после перезапуска движка")
            warn: true
            more: [qsTr("Новый файл настроек вступит в силу после перезапуска движка."), why,
                   qsTr("Сейчас движок читает %1.").arg(App.autostart.llama_swap_config_running || "")].filter(s => s).join(" ")
            PlainButton {
                objectName: "restartLlamaSwap"
                visible: oldConfig.may
                enabled: !App.restartingLlamaSwap
                iconName: "refresh"
                text: App.restartingLlamaSwap ? qsTr("Перезапускаю…") : qsTr("Перезапустить движок")
                busy: App.restartingLlamaSwap
                onClicked: App.restartLlamaSwap()
            }
        }
    }
    FileDialog {
        id: pathDialog
        property string what
        title: what === "llama_swap_config" ? qsTr("Файл настроек движка") : qsTr("Программа или скрипт запуска движка")
        fileMode: FileDialog.OpenFile
        nameFilters: what === "llama_swap_config" ? [qsTr("Файл настроек движка (*.yaml *.yml)")]
                                                   : Qt.platform.os === "osx" ? [qsTr("Программа движка или скрипт (llama-swap *.sh *.command)")]
                                                   : [qsTr("Программа движка или скрипт (*.exe *.cmd *.bat)")]
        onAccepted: App.chooseLlamaSwap(what, selectedFile.toString())
    }

    SettingCard {
        // nothing read from the hub yet, or no Windows' «Графика» (a Mac, M2.3): no card
        visible: Gpu.possible && Gpu.summary !== ""
        title: qsTr("Видеокарта — моделям")
        SettingRow {  // what goes where and what it freed, whole: a line under a name would cut it
            titleName: "gpuSummary"
            title: Gpu.summary
        }
        SettingRow {
            visible: Gpu.available
            title: qsTr("Переводить неигровые программы на встроенную графику")
            hint: qsTr("Видеопамять видеокарты остаётся моделям")
            more: qsTr("Это настройка Windows «Графика»: программа переходит на встроенную графику со следующего своего запуска, и видеопамять видеокарты остаётся моделям. Игры и программы, которым нужна видеокарта, остаются на ней. Переведённые программы остаются на встроенной графике и после выхода из AFO — вернуть их можно только здесь.")
            OnOff {
                objectName: "gpuOn"
                visible: Gpu.available
                Accessible.name: qsTr("Переводить неигровые программы на встроенную графику")
                checked: Gpu.on
                onSwitched: (on) => Gpu.setOn(on)
            }
        }
        Repeater {
            model: Gpu.programs
            delegate: SettingRow {
                id: program
                required property var modelData
                title: modelData.name + " · " + modelData.size
                hint: modelData.text
                warn: modelData.where === "waits"
                PlainButton {
                    objectName: "gpuChoose"
                    visible: Gpu.available && program.modelData.why !== "windows" && program.modelData.why !== "never"
                    text: program.modelData.offerText
                    onClicked: Gpu.choose(program.modelData.exe, program.modelData.offer)
                }
            }
        }
        SettingRow {
            visible: Gpu.programs.some(p => p.where === "moved" || p.where === "waits")
            title: qsTr("Вернуть как было")
            hint: qsTr("Все переведённые программы — обратно на видеокарту")
            PlainButton {
                objectName: "gpuGiveBack"
                iconName: "history"
                text: qsTr("Вернуть…")
                onClicked: Gpu.giveBack()
            }
        }
    }
}
