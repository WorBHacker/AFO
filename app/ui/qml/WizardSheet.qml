import QtQuick
import QtQuick.Controls.Basic

// The first run (10.2, D37): this computer, the engine for local models (llama.cpp + llama-swap from GitHub, one
// button), and the first model for each purpose. Opens by itself when the hub has no engine yet; «Позже» keeps it
// closed until Settings opens it. In rows and cards (Design.md, Д2.8, З40: «llama-swap», «llama.cpp b11800»,
// «конфиг» in its lines): the person reads «движок - программа, которая запускает модели», «есть версия новее»; the
// programs' names, the build numbers and the paths - the view's own words - wait under «Подробнее».
SettingsPage {  // a page of the settings window, an arrow back to its section (Д2.4)
    id: sheet
    objectName: "wizardSheet"
    title: qsTr("Первый запуск")
    iconName: "sparkle"
    onAboutToShow: Setup.load()
    // 39.3: the engine came by itself - the wizard opens at its first models, once they are there to show
    property bool revealModels: false
    function showModelsIfAsked() {
        if (revealModels && opened && modelsCard.visible) {
            revealModels = false
            Qt.callLater(() => sheet.reveal(modelsCard))
        }
    }
    onShown: showModelsIfAsked()
    // another build on its way: asked for, downloading or starting
    readonly property bool changing: Setup.jobStatus === "downloading" || Setup.jobStatus === "starting"
                                     || Setup.jobText.endsWith("…")
    // the view's word that begins with the row's own name («Картинки и видео: …», «Не вышло: …»): the rest of it
    function after(said) {
        const at = said.indexOf(": ")
        return at >= 0 ? said.slice(at + 2) : said
    }

    // a row whose whole word - the view's, with the programs' names and numbers - waits under «Подробнее»; `text`
    // as a Text has it: who looks for the row by its name reads the view's words there
    component Detailed: SettingRow {
        property string text
        more: text
    }

    FoldNote {
        width: parent.width
        text: qsTr("Локальные модели работают прямо на этом компьютере: без интернета, без оплаты, и ваши тексты никуда не уходят. AFO сам поставит всё нужное — нажимайте кнопки сверху вниз.")
        color: Theme.p.text_soft
        pixelSize: Theme.font.md
    }

    SettingCard {
        title: qsTr("Этот компьютер")
        // the card AFO runs on is the first (the fix after 0.1.15); the others under «Подробнее»; a Mac's is its chip's
        // graphics (M2.1)
        SettingRow {
            title: Qt.platform.os === "osx" ? qsTr("Графика чипа") : qsTr("Видеокарта")
            hint: Setup.cards.length > 0 ? Setup.cards[0] : ""
            more: Setup.cards.length > 1 ? qsTr("Ещё: %1").arg(Setup.cards.slice(1).join("; ")) : ""
        }
        SettingRow {
            visible: Setup.memoryText !== ""
            title: qsTr("Память")
            hint: Setup.memoryText
            warn: Setup.pageAdvice !== ""
            more: Setup.pageAdvice
        }
        SettingRow {
            visible: Setup.picturesText !== ""
            title: qsTr("Картинки и видео")
            hint: sheet.after(Setup.picturesText)
            more: sheet.after(Setup.picturesText)
        }
    }

    SettingCard {
        title: qsTr("Движок")
        SettingRow {
            objectName: "wizardEngine"
            title: qsTr("Программа, которая запускает модели")
            waiting: !Setup.loaded
            hint: !Setup.loaded ? Setup.engineText
                  : Setup.needed ? qsTr("Ещё нет — AFO скачает и запустит её сам") : qsTr("Установлена")
            more: Setup.loaded ? Setup.engineText : ""
            Row {
                spacing: Theme.gap.md
                PlainButton {
                    objectName: "wizardInstallEngine"
                    visible: Setup.needed && Setup.jobStatus !== "downloading" && Setup.jobStatus !== "starting"
                    kind: "primary"
                    iconName: "download"
                    text: Setup.jobStatus === "failed" ? qsTr("Попробовать снова") : qsTr("Установить движок")
                    onClicked: Setup.installEngine()
                }
                PlainButton {
                    visible: Setup.jobStatus === "downloading"
                    kind: "danger"
                    text: qsTr("Отменить")
                    onClicked: Setup.cancelEngine()
                }
            }
        }
        // the build this computer's card wants, chosen by the hub; another one by the person
        SettingRow {
            visible: Setup.needed && Setup.jobStatus !== "downloading" && Setup.jobStatus !== "starting"
            title: qsTr("Вариант для этого компьютера")
            hint: Qt.platform.os === "osx" ? qsTr("AFO подобрал его по графике чипа") : qsTr("AFO подобрал его по видеокарте")
            more: Setup.why
            below: true
            Segmented {
                width: parent.width
                options: Setup.builds
                value: Setup.build
                onPicked: (id) => Setup.setBuild(id)
            }
        }
        // how the download goes: the line in plain words, what is fetched (the programs, their numbers) under
        // «Подробнее»; a failure's whole word there too - its line says only what did not happen (DirectorIssues
        // 193: the hub's refusal «llama-swap не запустился: …» stood in it)
        SettingRow {
            id: jobRow
            readonly property bool fetching: Setup.jobStatus === "downloading"
            readonly property bool failed: Setup.jobStatus === "failed" && !sheet.changing
            visible: Setup.jobText !== ""
            title: fetching ? qsTr("Скачиваю движок…") : failed ? qsTr("Не вышло") : Setup.jobText
            waiting: title.endsWith("…")
            hint: fetching ? (Setup.jobPercent > 0 ? Math.round(Setup.jobPercent) + " %" : "")
                  : failed ? Setup.jobFailed : ""
            warn: failed
            more: fetching ? Setup.jobText : failed ? sheet.after(Setup.jobText) : ""
            below: fetching
            Rectangle {
                visible: jobRow.fetching
                width: jobRow.fetching ? parent.width : 0  // beside the words (not fetching) it takes no room
                height: jobRow.fetching ? 6 : 0
                radius: height / 2
                color: Theme.p.hairline
                Rectangle {
                    width: parent.width * Math.min(Setup.jobPercent, 100) / 100
                    height: parent.height
                    radius: height / 2
                    color: Theme.p.accent
                }
            }
        }
        // the build running against the one AFO was checked on (12в): the numbers under «Подробнее»
        Detailed {
            objectName: "wizardUpdate"
            visible: !Setup.needed && Setup.updateText !== ""
            text: Setup.updateText
            title: qsTr("Версия")
            hint: Setup.updateAvailable ? qsTr("Есть версия новее — проверенная с AFO")
                  : Setup.updateBack ? qsTr("Новее проверенной: AFO на ней не проверялась")
                  : sheet.changing ? qsTr("Ставлю другую версию…")
                  : qsTr("Проверенная: AFO проверена на ней")
            waiting: !Setup.updateAvailable && !Setup.updateBack && sheet.changing  // the dots of that wait (Д10.3)
            warn: Setup.updateBack
            Row {
                spacing: Theme.gap.md
                PlainButton {
                    objectName: "wizardUpdateEngine"
                    visible: !Setup.needed && Setup.updateAvailable && Setup.jobStatus !== "downloading"
                    iconName: "refresh"
                    text: qsTr("Обновить движок")
                    onClicked: Setup.updateEngine()
                }
                PlainButton {
                    objectName: "wizardCheckedEngine"
                    visible: !Setup.needed && Setup.updateBack && Setup.jobStatus !== "downloading"
                    iconName: "refresh"
                    text: Setup.checkedText
                    onClicked: Setup.updateEngine()
                }
            }
        }
        // 12г: the newest build, by the person's word - after a question
        Detailed {
            objectName: "wizardNewest"
            visible: !Setup.needed && Setup.newestAvailable && Setup.jobStatus !== "downloading"
            text: Setup.newestText
            title: qsTr("Самая новая версия")
            hint: qsTr("Бывает нужна новейшим моделям")
            PlainButton {
                objectName: "wizardNewestEngine"
                visible: !Setup.needed && Setup.newestAvailable && Setup.jobStatus !== "downloading"
                iconName: "download"
                text: qsTr("Поставить самую новую")
                onClicked: Setup.putNewest()
            }
        }
    }

    SettingCard {
        id: modelsCard
        objectName: "wizardModels"
        title: qsTr("Первая модель")
        visible: Setup.loaded && !Setup.needed
        onVisibleChanged: sheet.showModelsIfAsked()
        SettingRow {
            visible: Setup.modelsLoading
            title: qsTr("Подбираю модели под этот компьютер…")
            waiting: true
        }
        Repeater {
            model: Setup.loaded && !Setup.needed ? Setup.models : []
            delegate: SettingRow {
                id: modelRow
                required property var modelData
                title: modelData.title
                hint: [modelData.name, modelData.words].filter(s => s).join(" · ")
                warn: modelData.tone === "error" || modelData.tone === "warn"
                more: modelData.what.charAt(0).toUpperCase() + modelData.what.slice(1)
                      + (modelData.offer ? " · " + modelData.offer : "")
                PlainButton {
                    objectName: "wizardModel_" + modelRow.modelData.id
                    visible: modelRow.modelData.canInstall
                    iconName: "download"
                    text: modelRow.modelData.installed ? qsTr("Уже установлена") : qsTr("Установить")
                    enabled: !modelRow.modelData.installed
                    onClicked: Setup.installModel(modelRow.modelData.id)
                }
            }
        }
        SettingLink {
            iconName: "layers"
            title: qsTr("Все модели и ход установки")
            hint: qsTr("Другие модели и то, что сейчас скачивается")
            onClicked: App.openUi("install-models")
        }
    }

    // one main button on the page: «Установить движок» while there is none, «Готово» once it is in; under the page,
    // always in sight (Д16.2)
    footer: Row {
        x: parent.width - width
        spacing: Theme.gap.md
        PlainButton {
            objectName: "wizardLater"
            text: qsTr("Позже")
            onClicked: { Setup.dismiss(); sheet.close() }
        }
        PlainButton {
            kind: "primary"
            text: qsTr("Готово")
            visible: Setup.loaded && !Setup.needed
            onClicked: { Setup.dismiss(); sheet.close() }
        }
    }
}
