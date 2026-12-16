import QtQuick
import QtQuick.Controls.Basic

// Settings → «Модели»: what the model advice weighs most, the memory a model leaves to the rest, and the way to each
// model's settings, to installing a local model and to the first-run wizard.
SettingsPage {
    id: sheet
    objectName: "settingsModels"
    title: qsTr("Модели")
    iconName: "layers"
    navName: "settings_models"

    // 38.3: what a model may not count on of the computer's memory - the installer, the wizard and the search judge by
    // it; the hub's own figures until the user changes them
    onShown: { Installer.loadReserve(); Setup.load() }  // (95.4) and which engine is running, for «Движок моделей»
    // the fields take the hub's numbers on the reserve's own signal, and not the one being typed in (the settings'
    // audit, Н4: bound to the install sheet's common signal - every second of a download - they took the stored
    // number back over the typed one: «10» became «30»)
    function showReserve() {
        if (!reserveVram.activeFocus)
            reserveVram.text = Installer.reserve.vram || ""
        if (!reserveRam.activeFocus)
            reserveRam.text = Installer.reserve.ram || ""
    }
    Component.onCompleted: showReserve()
    Connections {
        target: Installer
        function onReserveChanged() { sheet.showReserve() }
    }

    SettingCard {
        // (67.0б) the whole hub's: no request goes to a cloud model - the gate is the hub's (hub/privacy.py)
        SettingRow {
            title: qsTr("Только локальные модели")
            hint: qsTr("Ни один запрос не уходит облачным моделям")
            more: qsTr("Чат, агенты, карточки, редактор, проверка целей, «Режиссёр» и программы через адрес AFO отвечают только моделями этого компьютера. Облачные модели в списках видны, но выключены. Движок моделей на другом компьютере тоже считается облаком.")
            OnOff {
                objectName: "localOnly"
                Accessible.name: qsTr("Только локальные модели")
                checked: App.localOnly
                onSwitched: (on) => App.setLocalOnly(on)
            }
        }
        SettingRow {
            title: qsTr("Подбор модели")
            hint: qsTr("Что важнее, когда AFO советует модель")
            Segmented {
                objectName: "priority"
                options: [
                    { id: "balanced", name: qsTr("Баланс") },
                    { id: "quality", name: qsTr("Качество") },
                    { id: "speed", name: qsTr("Скорость") },
                    { id: "price", name: qsTr("Цена") }
                ]
                value: App.priority
                onPicked: (id) => App.setPriority(id)
            }
        }
    }

    SettingCard {
        title: qsTr("Запас памяти")
        // a Mac's chip (M2.2): its graphics has no memory of its own - the memory's reserve alone
        SettingRow {
            visible: !Installer.reserve.unified
            title: qsTr("Видеопамять, ГБ")
            hint: qsTr("Сколько видеопамяти локальная модель не займёт")
            more: Qt.platform.os === "osx" ? qsTr("Сколько памяти локальная модель не займёт: её держат macOS и другие программы. Больше запас — модели предлагаются поменьше, зато не замедляются.")
                                             : qsTr("Сколько памяти локальная модель не займёт: её держат Windows и другие программы. Больше запас — модели предлагаются поменьше, зато не замедляются.")
            Field {
                id: reserveVram
                objectName: "reserveVram"
                width: 72
                enabled: !!Installer.reserve.vram  // the hub has said (Н15)
                onEditingFinished: Installer.setReserve(text, reserveRam.text)
            }
        }
        SettingRow {
            title: Installer.reserve.unified ? qsTr("Память, ГБ") : qsTr("ОЗУ, ГБ")
            hint: Installer.reserve.unified ? qsTr("Сколько памяти локальная модель не займёт")
                                            : qsTr("Сколько оперативной памяти она не займёт")
            more: Installer.reserve.unified ? qsTr("Сколько памяти локальная модель не займёт: её держат macOS и другие программы. Больше запас — модели предлагаются поменьше, зато не замедляются.")
                                            : ""
            Field {
                id: reserveRam
                objectName: "reserveRam"
                width: 72
                enabled: !!Installer.reserve.vram
                onEditingFinished: Installer.setReserve(reserveVram.text, text)
            }
        }
        // the defaults and how far the reserve may be set (Н14: said only by a refusal); back to them
        SettingRow {
            visible: !!Installer.reserve.defaults
            title: qsTr("Пределы")
            hintName: "reserveBounds"
            hint: Installer.reserve.defaults ? Installer.reserve.defaults + " · " + Installer.reserve.bounds : ""
            PlainButton {
                objectName: "reserveDefault"
                visible: !!Installer.reserve.vram && !Installer.reserve.isDefault
                text: qsTr("Вернуть")
                onClicked: Installer.resetReserve()
            }
        }
        // the hub has not said its reserve yet (starting, or not answering): the fields are off, and why (Н15); all the
        // tries spent, the hub's refusal and «Повторить» (step О7 б: the line waited for good)
        SettingRow {
            visible: !Installer.reserve.vram
            titleName: "reserveUnknown"
            title: Installer.reserveError !== "" ? Installer.reserveError
                                                 : qsTr("Хаб ещё не ответил — запас памяти покажется, когда он ответит.")
            PlainButton {
                id: reserveRetry
                objectName: "reserveRetry"
                visible: Installer.reserveError !== ""
                iconName: "refresh"
                text: qsTr("Повторить")
                onClicked: Installer.loadReserve()
            }
        }
    }
    // the reserve on its way to the hub (0.1.16 step 9а): the fields stay open - a second number goes after it
    Text {
        objectName: "reservePending"
        width: parent.width
        visible: text !== ""
        text: Installer.pending.reserve || ""
        leftPadding: reserveDots.room
        WaitDots { id: reserveDots }
        color: Theme.p.accent
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.sm
    }

    SettingCard {
        title: qsTr("Модели")
        SettingLink {
            objectName: "openModelSettings"
            iconName: "sliders"
            title: qsTr("Настройка моделей")
            hint: qsTr("Показ в выборе, своё имя, параметры ответа, системный промпт, цены")
            onClicked: App.openUi("model-settings")
        }
        SettingLink {
            objectName: "openInstallModels"
            iconName: "download"
            title: qsTr("Установить локальную модель")
            hint: qsTr("Подобрать по этому компьютеру и скачать")
            onClicked: App.openUi("install-models")
        }
        SettingLink {
            objectName: "openWizard"
            iconName: "sparkle"
            title: qsTr("Мастер первого запуска")
            hint: qsTr("Движок локальных моделей и первая модель")
            onClicked: App.openUi("setup")
        }
        // (stage 95.4, the user's word 2026-12-16: «в настройках нужно добавить пункт для замены») the engine's build:
        // which one runs, another of those this card can run (the others muted, why on hover), «Заменить» - the same
        // checked version beside the old one. One this card cannot run AFO replaces by itself.
        SettingRow {
            objectName: "engineBuild"
            visible: Setup.runningBuild !== ""
            title: qsTr("Движок моделей")
            hint: Setup.engineNow
            warn: Setup.builds.some(o => o.id === Setup.runningBuild && !!o.tip)  // this card cannot run it
            more: Setup.why
            below: true
            Column {
                width: parent.width
                spacing: Theme.gap.sm
                Segmented {
                    objectName: "engineBuilds"
                    width: parent.width
                    options: Setup.builds
                    value: Setup.build
                    onPicked: (id) => Setup.setBuild(id)
                }
                PlainButton {
                    objectName: "replaceEngine"
                    visible: Setup.canReplace
                    iconName: "refresh"
                    text: qsTr("Заменить")
                    onClicked: Setup.replaceEngine()
                }
            }
        }
    }
}
