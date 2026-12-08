import QtQuick
import QtQuick.Controls.Basic

// The first run (10.2, D37): this computer, the engine for local models (llama.cpp + llama-swap from GitHub, one
// button), and the first model for each purpose. Opens by itself when the hub has no engine yet; «Позже» keeps it
// closed until Settings opens it.
SettingsPage {  // a page of the settings window, an arrow back to its section (Д2.4)
    id: sheet
    objectName: "wizardSheet"
    title: qsTr("Первый запуск")
    iconName: "sparkle"
    onAboutToShow: Setup.load()
    // 39.3: the engine came by itself - the wizard opens at its first models, once they are there to show
    property bool revealModels: false
    function showModelsIfAsked() {
        if (revealModels && opened && modelsTitle.visible) {
            revealModels = false
            Qt.callLater(() => sheet.reveal(modelsTitle))
        }
    }
    onShown: showModelsIfAsked()

    function tone(t) { return t === "ok" ? Theme.p.ok : t === "warn" ? Theme.p.warn : t === "error" ? Theme.p.error : Theme.p.muted }

    component Note: Text {
        width: parent ? parent.width : 600
        wrapMode: Text.Wrap
        color: Theme.p.text_soft
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.md
        lineHeight: 1.3
    }

    Note {
        text: qsTr("Локальные модели работают прямо на этом компьютере: без интернета, без оплаты, и ваши тексты никуда не уходят. AFO сам поставит всё нужное — нажимайте кнопки сверху вниз.")
    }

    SectionTitle { text: qsTr("Этот компьютер") }
    Repeater {
        model: Setup.cards
        delegate: Note {
            required property var modelData
            text: "• " + modelData
            color: Theme.p.text
        }
    }
    Note { visible: Setup.why !== ""; text: Setup.why; color: Theme.p.muted }
    Note { visible: Setup.memoryText !== ""; text: Setup.memoryText; color: Theme.p.muted }
    Note { visible: Setup.pageAdvice !== ""; text: Setup.pageAdvice; color: Theme.p.warn; font.pixelSize: Theme.font.sm }
    Note { visible: Setup.picturesText !== ""; text: Setup.picturesText; color: Theme.p.muted }

    SectionTitle { text: qsTr("Движок") }
    Note { objectName: "wizardEngine"; text: Setup.engineText; leftPadding: engineDots.room; WaitDots { id: engineDots; kind: "wave" } }
    Segmented {
        visible: Setup.needed && Setup.jobStatus !== "downloading" && Setup.jobStatus !== "starting"
        width: parent.width
        options: Setup.builds
        value: Setup.build
        onPicked: (id) => Setup.setBuild(id)
    }
    Rectangle {
        visible: Setup.jobStatus === "downloading"
        width: parent.width
        height: 6
        radius: height / 2
        color: Theme.p.hairline
        Rectangle {
            width: parent.width * Math.min(Setup.jobPercent, 100) / 100
            height: parent.height
            radius: Theme.radius.xs
            color: Theme.p.accent
        }
    }
    Note {
        visible: Setup.jobText !== ""
        text: Setup.jobText
        leftPadding: jobDots.room
        WaitDots { id: jobDots }
        color: Setup.jobStatus === "failed" ? Theme.p.error : Setup.jobStatus === "done" ? Theme.p.ok : Theme.p.muted
        font.pixelSize: Theme.font.sm
    }
    Note {
        objectName: "wizardUpdate"
        visible: !Setup.needed && Setup.updateText !== ""
        text: Setup.updateText
        color: Theme.p.muted
        font.pixelSize: Theme.font.sm
    }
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
    Note {
        objectName: "wizardNewest"
        visible: !Setup.needed && Setup.newestAvailable && Setup.jobStatus !== "downloading"
        text: Setup.newestText
        color: Theme.p.muted
        font.pixelSize: Theme.font.sm
    }
    PlainButton {
        objectName: "wizardNewestEngine"
        visible: !Setup.needed && Setup.newestAvailable && Setup.jobStatus !== "downloading"
        iconName: "download"
        text: qsTr("Поставить самую новую")
        onClicked: Setup.putNewest()
    }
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

    SectionTitle {
        id: modelsTitle
        objectName: "wizardModels"
        text: qsTr("Первая модель")
        visible: Setup.loaded && !Setup.needed
        onVisibleChanged: sheet.showModelsIfAsked()
    }
    Note {
        visible: Setup.loaded && !Setup.needed && Setup.modelsLoading
        text: qsTr("Подбираю модели под этот компьютер…")
        leftPadding: wizardDots.room
        WaitDots { id: wizardDots; kind: "wave"; size: "md" }
        color: Theme.p.faint
    }
    Repeater {
        model: Setup.loaded && !Setup.needed ? Setup.models : []
        delegate: Rectangle {
            id: card
            required property var modelData
            width: parent ? parent.width : 600
            height: cardColumn.height + 24
            radius: Theme.radius.lg
            color: Theme.p.card
            border.color: Theme.p.hairline
            Column {
                id: cardColumn
                x: 14
                y: 12
                width: parent.width - 28
                spacing: Theme.gap.sm
                Text {
                    width: parent.width
                    wrapMode: Text.Wrap
                    text: card.modelData.title + " — " + card.modelData.what
                    color: Theme.p.text
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.lg
                    font.weight: Font.DemiBold
                }
                Row {
                    spacing: Theme.gap.sm
                    Rectangle { width: 8; height: 8; radius: height / 2; color: sheet.tone(card.modelData.tone); anchors.verticalCenter: parent.verticalCenter }
                    Text {
                        width: Math.max(0, Math.min(implicitWidth, cardColumn.width - 14))
                        elide: Text.ElideRight
                        text: [card.modelData.name, card.modelData.offer, card.modelData.words].filter(s => s).join(" · ")
                        color: Theme.p.text_soft
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.sm
                        anchors.verticalCenter: parent.verticalCenter
                    }
                }
                PlainButton {
                    objectName: "wizardModel_" + card.modelData.id
                    visible: card.modelData.canInstall
                    kind: card.modelData.installed ? "plain" : "primary"
                    iconName: "download"
                    text: card.modelData.installed ? qsTr("Уже установлена") : qsTr("Установить")
                    enabled: !card.modelData.installed
                    onClicked: Setup.installModel(card.modelData.id)
                }
            }
        }
    }
    Row {
        spacing: Theme.gap.md
        visible: Setup.loaded && !Setup.needed
        PlainButton {
            iconName: "layers"
            text: qsTr("Все модели и ход установки…")
            onClicked: App.openUi("install-models")
        }
    }

    Item { width: 1; height: 6 }
    Row {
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
