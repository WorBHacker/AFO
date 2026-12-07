import QtQuick
import QtQuick.Controls.Basic

// Settings → «Модели»: what the model advice weighs most, and the way to each model's settings, to installing a
// local model and to the first-run wizard.
SettingsPage {
    id: sheet
    objectName: "settingsModels"
    title: qsTr("Модели")
    iconName: "layers"
    navName: "settings_models"

    SectionTitle { text: qsTr("Подбор модели: что важнее") }
    Segmented {
        objectName: "priority"
        width: parent.width
        options: [
            { id: "balanced", name: qsTr("Баланс") },
            { id: "quality", name: qsTr("Качество") },
            { id: "speed", name: qsTr("Скорость") },
            { id: "price", name: qsTr("Цена") }
        ]
        value: App.priority
        onPicked: (id) => App.setPriority(id)
    }

    // 38.3: what a model may not count on of the computer's memory - the installer, the wizard and the search judge by
    // it; the hub's own figures until the user changes them
    onShown: Installer.loadReserve()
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
    SectionTitle { text: qsTr("Запас памяти") }
    Text {
        width: parent.width
        wrapMode: Text.Wrap
        text: Qt.platform.os === "osx" ? qsTr("Сколько памяти локальная модель не займёт: её держат macOS и другие программы. Больше запас — модели предлагаются поменьше, зато не замедляются.")
                                         : qsTr("Сколько памяти локальная модель не займёт: её держат Windows и другие программы. Больше запас — модели предлагаются поменьше, зато не замедляются.")
        color: Theme.p.muted
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.sm
    }
    Flow {
        width: parent.width
        spacing: Theme.gap.md
        Text { text: qsTr("Видеопамять, ГБ"); color: Theme.p.text_soft; font.family: Theme.uiFont; font.pixelSize: Theme.font.md; height: 34; verticalAlignment: Text.AlignVCenter }
        Field {
            id: reserveVram
            objectName: "reserveVram"
            width: 64
            enabled: !!Installer.reserve.vram  // the hub has said (Н15)
            onEditingFinished: Installer.setReserve(text, reserveRam.text)
        }
        Text { text: qsTr("ОЗУ, ГБ"); color: Theme.p.text_soft; font.family: Theme.uiFont; font.pixelSize: Theme.font.md; height: 34; verticalAlignment: Text.AlignVCenter }
        Field {
            id: reserveRam
            objectName: "reserveRam"
            width: 64
            enabled: !!Installer.reserve.vram
            onEditingFinished: Installer.setReserve(reserveVram.text, text)
        }
        PlainButton {
            objectName: "reserveDefault"
            visible: !!Installer.reserve.vram && !Installer.reserve.isDefault
            text: qsTr("По умолчанию")
            onClicked: Installer.resetReserve()
        }
    }
    // the reserve on its way to the hub (0.1.16 step 9а): the fields stay open - a second number goes after it
    Text {
        objectName: "reservePending"
        width: parent.width
        visible: text !== ""
        text: Installer.pending.reserve || ""
        color: Theme.p.accent
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.sm
    }
    // the defaults and how far the reserve may be set (Н14: said only by a refusal)
    Text {
        objectName: "reserveBounds"
        width: parent.width
        wrapMode: Text.Wrap
        visible: !!Installer.reserve.defaults
        text: Installer.reserve.defaults ? Installer.reserve.defaults + " · " + Installer.reserve.bounds : ""
        color: Theme.p.faint
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.sm
    }
    // the hub has not said its reserve yet (starting, or not answering): the fields are off, and why (Н15); all the
    // tries spent, the hub's refusal and «Повторить» (step О7 б: the line waited for good)
    Row {
        width: parent.width
        spacing: Theme.gap.md
        visible: !Installer.reserve.vram
        Text {
            objectName: "reserveUnknown"
            width: parent.width - (reserveRetry.visible ? reserveRetry.width + 8 : 0)
            anchors.verticalCenter: parent.verticalCenter
            wrapMode: Text.Wrap
            text: Installer.reserveError !== "" ? Installer.reserveError
                                                : qsTr("Хаб ещё не ответил — запас памяти покажется, когда он ответит.")
            color: Installer.reserveError !== "" ? Theme.p.error : Theme.p.muted
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
        }
        PlainButton {
            id: reserveRetry
            objectName: "reserveRetry"
            visible: Installer.reserveError !== ""
            iconName: "refresh"
            text: qsTr("Повторить")
            onClicked: Installer.loadReserve()
        }
    }

    SectionTitle { text: qsTr("Модели") }
    Text {
        width: parent.width
        wrapMode: Text.Wrap
        text: qsTr("Для каждой модели: показывать ли в выборе, своё имя, параметры ответа, системный промпт, цены.")
        color: Theme.p.text_soft
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.md
    }
    PlainButton {
        objectName: "openModelSettings"
        iconName: "sliders"
        text: qsTr("Настройка моделей…")
        onClicked: { sheet.close(); App.openUi("model-settings") }
    }
    PlainButton {
        objectName: "openInstallModels"
        iconName: "download"
        text: qsTr("Установить локальную модель…")
        onClicked: { sheet.close(); App.openUi("install-models") }
    }
    PlainButton {
        objectName: "openWizard"
        iconName: "sparkle"
        text: qsTr("Мастер первого запуска…")
        onClicked: { sheet.close(); App.openUi("setup") }
    }
}
