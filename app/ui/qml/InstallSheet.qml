import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// «Установка моделей» (10.1, D37): local models from Hugging Face into llama-swap with one button. The curated list
// says for each model the variant this computer runs best and whether it fits the video memory; «Варианты» shows
// them all; the search finds any GGUF model; «Установки» shows the downloads, their pause and the trial run.
// Its look (Design.md, Д2.8б): the tabs and the filters under them as Д1.8 made them; a model of «Подборка» - a card:
// its name, a line about it, its size and how it fits here, its act; a model found - a row of one card, a click opens
// its variants; an open model's choices - rows with their names on the left (SettingRow, the settings' search finds
// them): where it goes, a folder of one's own, pictures, each variant; a word of introduction - one line and
// «Подробнее». One main button at a time: the recommended variant's «Установить» - a list's acts are ordinary ones.
SettingsPage {  // a page of the settings window, an arrow back to its section (Д2.4)
    id: sheet
    objectName: "installSheet"
    title: qsTr("Установка моделей")
    iconName: "download"
    // a model's variants are open: the arrow by the title goes back to the list - one arrow, the upper one (the user,
    // 2026-12-10: «зачем две кнопки Назад. нужно один верхний»; the page had a «Назад» of its own under the title)
    backAct: Installer.repoName !== "" ? (() => Installer.closeRepo()) : null
    backTip: qsTr("Назад: к списку моделей")

    // the Studio led to a card (the fix after 0.1.15): the sheet scrolls to it once, when it is open and the card is
    // made - its cards come with the list (a purpose picked, the picture models asked for), so a little later, once
    // they are laid out
    property bool revealShown: false
    function revealFramed() {
        if (!sheet.revealShown || !sheet.opened)
            return
        for (let i = 0; i < cards.count; i++) {
            const card = cards.itemAt(i)
            if (card && card.framed) {
                sheet.revealShown = false
                sheet.reveal(card)
                return
            }
        }
    }
    Timer { id: revealTimer; interval: 60; onTriggered: sheet.revealFramed() }
    Connections {
        target: Installer
        function onShownAsked() { sheet.revealShown = true }
    }
    onShown: if (sheet.revealShown) revealTimer.restart()
    onClosed: sheet.revealShown = false

    // the variant whose «Установить» is the page's one main button (Д2.8б): the first one recommended
    readonly property string mainVariant: (Installer.variants.find(v => v.recommended) || {}).key || ""
    // the names on the left of the search's field and filters; where the words of the filters begin - a quiet
    // option's word stands 11 points in, a field's 10 - what stands under them in that column begins there too
    readonly property real labelWidth: 84
    readonly property real wordsAt: labelWidth + Theme.gap.md + Theme.gap.lg

    // «Установить» - and once pressed, in its place: «Пауза» / «Продолжить» and ✕ to cancel (2026-10-28, the user's
    // word); an installed one says so
    component JobButtons: Row {
        id: jb
        property var job: ({})
        property string name
        property bool primary: false  // the page's one main button (Д2.8б): the recommended variant's
        property bool can: true
        // the key Installer marks it by while the hub has not answered (0.1.16 step 9а): «Устанавливается…» on it
        property string startKey
        readonly property bool starting: Installer.pending[jb.startKey] !== undefined
        readonly property bool acting: !!jb.job.id && Installer.pending["job:" + jb.job.id] !== undefined
        signal install()
        spacing: Theme.gap.sm
        // the install in the button itself (Д10.2): «Установить» → «Устанавливается», its glow as far as it has come,
        // the warning's colour paused; pausing and stopping stay the hub's acts beside it
        ProgressButton {
            objectName: jb.name
            visible: !jb.job.id || (!!jb.job.live && !jb.job.installed) || lingering
            kind: jb.primary ? "primary" : "plain"
            phase: !jb.job.live ? "idle" : jb.job.status === "paused" ? "paused" : "going"
            finished: !!jb.job.installed
            percent: jb.job.live && jb.job.percent !== undefined ? jb.job.percent : -1
            cancellable: false
            iconName: "download"
            word: jb.starting ? qsTr("Устанавливается…") : qsTr("Установить")
            goingWord: qsTr("Устанавливается")
            enabled: !jb.job.id ? !Installer.busy && !jb.starting && jb.can : true
            onStarted: jb.install()
        }
        PlainButton {
            objectName: jb.name + "_" + (jb.job.primary || "")
            visible: !!jb.job.primary
            kind: jb.primary && jb.job.primary === "resume" ? "primary" : "plain"
            iconName: jb.job.primary === "pause" ? "pause" : "play"
            text: jb.job.primaryLabel || ""
            enabled: !jb.acting
            onClicked: Installer.act(jb.job.id, jb.job.primary)
        }
        IconButton {
            objectName: jb.name + "_" + (jb.job.dismiss || "")
            visible: !!jb.job.dismiss
            enabled: !jb.acting
            implicitWidth: 32
            implicitHeight: 32
            iconName: "close"
            tint: Theme.p.error
            hoverTint: Theme.p.error
            tip: jb.job.dismiss === "cancel" ? qsTr("Отменить установку") : qsTr("Убрать из списка")
            onClicked: Installer.act(jb.job.id, jb.job.dismiss)
        }
        Text {
            visible: !!jb.job.id && !jb.job.primary && !jb.job.dismiss
            width: Math.max(0, Math.min(implicitWidth, 260))
            elide: Text.ElideRight
            text: jb.job.installed ? qsTr("✓ установлена") : (jb.job.line || "")
            color: jb.job.installed ? Theme.p.ok : Theme.p.muted
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.md
            anchors.verticalCenter: parent.verticalCenter
        }
    }
    onAboutToShow: Installer.load()

    function tone(t) { return t === "ok" ? Theme.p.ok : t === "warn" ? Theme.p.warn : t === "error" ? Theme.p.error : Theme.p.muted }

    // an error with what to do: said whole, it may be two lines
    component Note: Text {
        width: parent ? parent.width : 600
        wrapMode: Text.Wrap
        color: Theme.p.text_soft
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.sm
        lineHeight: 1.25
    }
    // a line the page says (Д2.8б): one line - a longer one ends at a whole word and «Подробнее» opens the rest right
    // there (FoldNote); while it says a wait, the dots before it (Д10.3)
    component Said: Item {
        id: said
        property string text
        property color color: Theme.p.faint
        property bool waiting: false
        property string dotsKind: "wave"
        width: parent ? parent.width : 600
        implicitHeight: saidWords.height
        height: implicitHeight
        FontMetrics { id: saidMetrics; font.family: Theme.uiFont; font.pixelSize: Theme.font.sm }
        DotLoader {
            id: saidDots
            visible: said.waiting
            kind: said.dotsKind
            y: Math.round((saidMetrics.height - height) / 2)
        }
        FoldNote {
            id: saidWords
            x: saidDots.visible ? saidDots.width + Theme.gap.md : 0
            width: said.width - x
            text: said.text
            color: said.color
        }
    }
    // a card of the page, as the settings' cards (Д2.2): rounded, a hairline round it; `framed` - the Studio led here
    component Card: Rectangle {
        id: cardBox
        default property alias content: cardBody.data
        property bool framed: false
        width: parent ? parent.width : 600
        height: cardBody.height + 2 * Theme.gap.xl
        radius: Theme.radius.lg
        color: Theme.p.card
        border.color: cardBox.framed ? Theme.p.accent : Theme.p.hairline
        Column {
            id: cardBody
            x: Theme.gap.xl3
            y: Theme.gap.xl
            width: parent.width - 2 * Theme.gap.xl3
            spacing: Theme.gap.sm
        }
    }
    // one card for a list's rows, a hairline between them (Д2.2): the models found, those on the drives
    component ListCard: Rectangle {
        default property alias rows: listBody.data
        width: parent ? parent.width : 600
        height: listBody.height
        radius: Theme.radius.lg
        color: Theme.p.card
        border.color: Theme.p.hairline
        Column {
            id: listBody
            width: parent.width
        }
    }
    // the hairline over a row of a ListCard, but the first one's
    component RowLine: Rectangle {
        visible: !!parent && parent.y > 0
        x: Theme.gap.xl3
        width: parent ? parent.width - 2 * Theme.gap.xl3 : 0
        height: 1
        color: Theme.p.hairline
    }
    // a filter of the search (32.6): its name, then the choice
    component FilterRow: Row {
        id: filterRow
        property alias label: filterLabel.text
        property alias options: filterChoice.options
        property alias value: filterChoice.value
        signal picked(string id)
        width: parent ? parent.width : 600
        spacing: Theme.gap.md
        Text {
            id: filterLabel
            width: sheet.labelWidth
            topPadding: 7
            color: Theme.p.muted
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
        }
        Segmented {
            id: filterChoice
            width: filterRow.width - filterLabel.width - filterRow.spacing
            quiet: true  // a filter under the page's tabs: words, the chosen one lavender (Design.md, Д1.8)
            onPicked: (id) => filterRow.picked(id)
        }
    }
    component Badge: Rectangle {
        property alias text: badgeText.text
        property color tint: Theme.p.muted
        width: badgeText.implicitWidth + 12
        height: 20
        radius: Theme.radius.sm
        color: "transparent"
        border.color: tint
        Text {
            id: badgeText
            anchors.centerIn: parent
            color: parent.tint
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.xs
        }
    }

    // what this computer is, in a line; all the tries to ask the hub spent, why in the error's colour and «Повторить»
    // («доделки» П12: «Смотрю, что умеет этот компьютер…» stayed for good)
    Item {
        width: parent.width
        height: Math.max(systemLine.height, systemRetry.visible ? systemRetry.height : 0)
        Said {
            id: systemLine
            objectName: "installSystem"
            width: parent.width - (systemRetry.visible ? systemRetry.width + Theme.gap.md : 0)
            anchors.verticalCenter: parent.verticalCenter
            text: Installer.systemText
            waiting: Installer.systemError === "" && Installer.systemText.endsWith("…")
            color: Installer.systemError !== "" ? Theme.p.error : Theme.p.text_soft
        }
        PlainButton {
            id: systemRetry
            objectName: "installSystemRetry"
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            visible: Installer.systemError !== ""
            iconName: "refresh"
            text: qsTr("Повторить")
            onClicked: Installer.askSystem()
        }
    }
    FoldNote {
        visible: Installer.problem !== ""
        text: Installer.problem
        color: Theme.p.error
    }

    Segmented {
        objectName: "installTabs"
        visible: Installer.repoName === ""
        width: parent.width
        options: [{ id: "catalog", name: qsTr("Подборка") }, { id: "search", name: qsTr("Поиск на Hugging Face") },
                  { id: "local", name: qsTr("На этом компьютере") }, { id: "jobs", name: Installer.activeCount ? qsTr("Установки (%1)").arg(Installer.activeCount) : qsTr("Установки") }]
        value: Installer.tab
        onPicked: (id) => Installer.setTab(id)
    }

    // ---------- the curated list: a card each ----------
    Column {
        visible: Installer.repoName === "" && Installer.tab === "catalog"
        width: parent.width
        spacing: Theme.gap.lg
        Segmented {
            objectName: "installPurposes"
            width: parent.width
            quiet: true  // a filter under the page's tabs: words, the chosen one lavender (Design.md, Д1.8)
            options: Installer.purposes
            value: Installer.purpose
            onPicked: (id) => Installer.setPurpose(id)
        }
        Said {
            visible: Installer.catalogLoading || Installer.catalogError !== ""
            waiting: Installer.catalogLoading
            text: Installer.catalogLoading ? qsTr("Спрашиваю Hugging Face о моделях и прикидываю, что поместится…") : Installer.catalogError
            color: Installer.catalogError !== "" ? Theme.p.error : Theme.p.faint
        }
        // a card stays itself while its install goes (Д9.8): a step of the download changes its line in place
        Repeater {
            id: cards
            model: Installer.catalogModel
            onItemAdded: if (sheet.revealShown && sheet.opened) revealTimer.restart()
            delegate: Card {
                id: card
                required property var row
                // the card the Studio led to (the fix after 0.1.15): the checked video model's
                framed: Installer.purpose === "image" && card.row.id === Installer.shownSet
                // its name, what it is for, its marks - and on the right its act
                Item {
                    width: parent.width
                    height: Math.max(cardName.height, cardActs.height)
                    Row {
                        id: cardHead
                        width: parent.width - cardActs.width - Theme.gap.xl
                        anchors.verticalCenter: parent.verticalCenter
                        spacing: Theme.gap.md
                        Text {
                            id: cardName
                            width: Math.max(0, Math.min(implicitWidth, cardHead.width * 0.6))
                            elide: Text.ElideRight
                            text: card.row.name
                            color: Theme.p.text
                            font.family: Theme.uiFont
                            font.pixelSize: Theme.font.lg
                            font.weight: Font.DemiBold
                            anchors.verticalCenter: parent.verticalCenter
                        }
                        Text {
                            width: Math.max(0, Math.min(implicitWidth, cardHead.width - cardName.width - cardHead.spacing
                                                        - (installedBadge.visible ? installedBadge.width + cardHead.spacing : 0)
                                                        - (gatedBadge.visible ? gatedBadge.width + cardHead.spacing : 0)))
                            elide: Text.ElideRight
                            text: card.row.purposes
                            color: Theme.p.muted
                            font.family: Theme.uiFont
                            font.pixelSize: Theme.font.sm
                            anchors.verticalCenter: parent.verticalCenter
                        }
                        Badge { id: installedBadge; visible: card.row.installed; text: qsTr("установлена"); tint: Theme.p.ok; anchors.verticalCenter: parent.verticalCenter }
                        Badge { id: gatedBadge; visible: card.row.gated; text: qsTr("лицензия на сайте"); tint: Theme.p.warn; anchors.verticalCenter: parent.verticalCenter }
                    }
                    Row {
                        id: cardActs
                        anchors.right: parent.right
                        anchors.verticalCenter: parent.verticalCenter
                        spacing: Theme.gap.sm
                        PlainButton {
                            visible: card.row.variants  // a picture model is one set of files (29.3)
                            kind: "quiet"
                            text: qsTr("Варианты…")
                            onClicked: Installer.openRepo(card.row.repo)
                        }
                        JobButtons {
                            name: "installRecommended_" + card.row.id
                            job: card.row.job
                            startKey: "recommended:" + card.row.repo
                            visible: card.row.canInstall || !!card.row.job.id
                            onInstall: Installer.installRecommended(card.row.repo)
                        }
                    }
                }
                FoldNote {  // one line about it; the rest under «Подробнее»
                    visible: text !== ""
                    text: card.row.about
                    color: Theme.p.muted
                }
                // its size and how it fits here - or how far its install has come; its licence on the right
                Item {
                    width: parent.width
                    height: cardFit.height
                    Rectangle {
                        id: cardDot
                        width: 8
                        height: 8
                        radius: height / 2
                        color: sheet.tone(card.row.tone)
                        anchors.verticalCenter: parent.verticalCenter
                    }
                    Text {
                        id: cardFit
                        x: cardDot.width + Theme.gap.sm
                        width: Math.max(0, Math.min(implicitWidth, parent.width - x
                                                    - (cardLicence.visible ? cardLicence.width + Theme.gap.lg : 0)))
                        elide: Text.ElideRight
                        text: (card.row.offer ? card.row.offer + " — " : "")
                              + (card.row.job.live ? card.row.job.line : card.row.words)
                        color: card.row.job.live ? Theme.p.accent : Theme.p.text_soft
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.sm
                    }
                    Text {
                        id: cardLicence
                        objectName: "installLicence_" + card.row.id
                        // (63.4б) a licence that forbids work says so first, in its tone - the name is what the
                        // card's end cuts; one to work under stays a quiet name
                        readonly property bool marked: !!card.row.licenceMark
                        visible: card.row.license !== ""
                        anchors.right: parent.right
                        anchors.verticalCenter: parent.verticalCenter
                        width: Math.min(implicitWidth, parent.width * (marked ? 0.45 : 0.3))
                        elide: Text.ElideRight
                        text: marked ? qsTr("%1 · лицензия %2").arg(card.row.licenceMark).arg(card.row.license)
                                     : qsTr("лицензия %1").arg(card.row.license)
                        color: marked ? sheet.tone(card.row.licenceTone) : Theme.p.faint
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.xs
                    }
                }
            }
        }
    }

    // ---------- the search ----------
    Column {
        visible: Installer.repoName === "" && Installer.tab === "search"
        width: parent.width
        spacing: Theme.gap.md
        FoldNote {
            text: qsTr("Все модели Hugging Face подряд, не только проверенные из «Подборки», и с ними модели со снятыми ограничениями — они помечены: решайте сами, чему доверять. Ищутся модели в формате GGUF — его читает движок AFO.")
            color: Theme.p.faint
        }
        // the words to look for, named on the left as the filters under them
        Row {
            width: parent.width
            spacing: Theme.gap.md
            Text {
                width: sheet.labelWidth
                anchors.verticalCenter: parent.verticalCenter
                text: qsTr("Искать")
                color: Theme.p.muted
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.sm
            }
            Field {
                objectName: "installQuery"
                width: parent.width - sheet.labelWidth - parent.spacing
                placeholderText: qsTr("Название модели, например qwen coder; пусто — самые популярные")
                onTextChanged: Installer.setQuery(text)
                onAccepted: Installer.search(text)
            }
        }
        FilterRow {
            objectName: "installSearchTask"
            label: qsTr("Для чего")
            options: Installer.searchTasks
            value: Installer.searchTask
            onPicked: (id) => Installer.setSearchTask(id)
        }
        FilterRow {
            objectName: "installSearchSize"
            label: qsTr("Размер")
            options: Installer.searchSizes
            value: Installer.searchSize
            onPicked: (id) => Installer.setSearchSize(id)
        }
        FilterRow {
            objectName: "installSearchSort"
            label: qsTr("Сначала")
            options: Installer.searchSorts
            value: Installer.searchSort
            onPicked: (id) => Installer.setSearchSort(id)
        }
        OnOff {
            objectName: "installSearchPlain"
            x: sheet.labelWidth + Theme.gap.md + Theme.gap.xs  // its track stands 6 points in
            text: qsTr("Скрыть модели со снятыми ограничениями")
            checked: Installer.searchPlain
            onSwitched: (on) => Installer.setSearchPlain(on)
        }
        // the rest of the filters (41.2), folded: how the model is built, its language, its licence, who put it there
        Text {
            objectName: "installMoreFilters"
            x: sheet.wordsAt
            text: "<a href=\"x\">" + (moreFilters.visible ? "▾ " : "▸ ") + Installer.moreFilters + "</a>"
            textFormat: Text.StyledText
            linkColor: Theme.p.link
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
            onLinkActivated: moreFilters.visible = !moreFilters.visible
            HoverHandler { cursorShape: Qt.PointingHandCursor }
        }
        Column {
            id: moreFilters
            objectName: "installMoreFilterRows"
            visible: false
            width: parent.width
            spacing: Theme.gap.md
            FilterRow {
                objectName: "installSearchBuild"
                label: qsTr("Устройство")
                options: Installer.searchBuilds
                value: Installer.searchBuild
                onPicked: (id) => Installer.setSearchBuild(id)
            }
            FilterRow {
                objectName: "installSearchLanguage"
                label: qsTr("Язык")
                options: Installer.searchLanguages
                value: Installer.searchLanguage
                onPicked: (id) => Installer.setSearchLanguage(id)
            }
            FoldNote {
                visible: Installer.searchLanguage !== ""
                x: sheet.wordsAt
                width: parent.width - x
                text: qsTr("Язык — по меткам Hugging Face; многие сжатые копии меток не ставят, и годные многоязычные модели могут не найтись.")
                color: Theme.p.faint
            }
            FilterRow {
                objectName: "installSearchLicence"
                label: qsTr("Лицензия")
                options: Installer.searchLicences
                value: Installer.searchLicence
                onPicked: (id) => Installer.setSearchLicence(id)
            }
            FoldNote {
                x: sheet.wordsAt
                width: parent.width - x
                text: qsTr("Свободная — Apache, MIT, BSD, CC-BY: для работы без условий. Можно для работы — ещё и свои лицензии Llama, Gemma, Qwen: работать можно, но у них есть условия, прочитайте их на странице модели.")
                color: Theme.p.faint
            }
            FilterRow {
                objectName: "installSearchAuthor"
                label: qsTr("Кто сжал")
                options: Installer.searchAuthors
                value: Installer.searchAuthor
                onPicked: (id) => Installer.setSearchAuthor(id)
            }
        }
        Said {
            visible: Installer.searching || Installer.searchError !== "" || Installer.nothingFound
            waiting: Installer.searching
            text: Installer.searching ? qsTr("Ищу на Hugging Face…") : Installer.searchError !== "" ? Installer.searchError
                  : qsTr("Ничего не нашлось — попробуйте другие слова или фильтры")
            color: Installer.searchError !== "" ? Theme.p.error : Theme.p.faint
        }
        // what was found: a row each in one card - its name, a line about it, how it would fit here; a click opens its
        // variants (a picture model: its set, or its page)
        ListCard {
            visible: Installer.found.length > 0
            Repeater {
                model: Installer.found
                delegate: Item {
                    id: hit
                    required property var modelData
                    width: parent ? parent.width : 600
                    height: hitWords.height + 2 * Theme.gap.xl
                    Rectangle {  // under the mouse
                        anchors.fill: parent
                        anchors.margins: Theme.gap.xs
                        radius: Theme.radius.md
                        color: hitArea.pressed ? Theme.p.item_selected : hitArea.containsMouse ? Theme.p.item_hover : "transparent"
                    }
                    RowLine {}
                    MouseArea {
                        id: hitArea
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: Installer.openFound(hit.modelData.repo)
                    }
                    Column {
                        id: hitWords
                        x: Theme.gap.xl3
                        width: parent.width - x - hitMore.width - 2 * Theme.gap.xl3
                        anchors.verticalCenter: parent.verticalCenter
                        spacing: Theme.gap.xxs
                        Row {
                            spacing: Theme.gap.md
                            Text {
                                width: Math.max(0, Math.min(implicitWidth, hitWords.width * 0.7))
                                elide: Text.ElideRight
                                text: hit.modelData.repo
                                color: Theme.p.text
                                font.family: Theme.uiFont
                                font.pixelSize: Theme.font.md
                            }
                            Repeater {
                                model: hit.modelData.badges
                                delegate: Badge {
                                    required property var modelData
                                    text: modelData
                                    tint: Theme.p.warn
                                }
                            }
                        }
                        Text {
                            width: parent.width
                            elide: Text.ElideRight
                            text: hit.modelData.note
                            color: Theme.p.muted
                            font.family: Theme.uiFont
                            font.pixelSize: Theme.font.sm
                        }
                        Text {  // whether it fits this computer: an estimate by its count of weights (41.1)
                            objectName: "installHitFit"
                            visible: !!hit.modelData.fit
                            width: parent.width
                            elide: Text.ElideRight
                            text: hit.modelData.fit || ""
                            color: sheet.tone(hit.modelData.fitTone)
                            font.family: Theme.uiFont
                            font.pixelSize: Theme.font.sm
                            ToolTip.visible: fitHover.hovered
                            ToolTip.delay: 600
                            ToolTip.text: qsTr("Оценка по числу весов, как обычно сжимают — Q4_K_M. Точнее — в самом репозитории: там каждый вариант.")
                            HoverHandler { id: fitHover }
                        }
                    }
                    Icon {
                        id: hitMore
                        anchors.right: parent.right
                        anchors.rightMargin: Theme.gap.xl3
                        anchors.verticalCenter: parent.verticalCenter
                        name: "chevron-right"
                        size: 14
                        tint: Theme.p.faint
                    }
                }
            }
        }
    }

    // ---------- the models already on this computer (15.1) ----------
    Column {
        objectName: "installLocal"
        visible: Installer.repoName === "" && Installer.tab === "local"
        width: parent.width
        spacing: Theme.gap.md
        Said { text: Installer.scanText; waiting: Installer.scanning; color: Theme.p.faint }
        Row {
            spacing: Theme.gap.md
            PlainButton {
                objectName: "scanDrives"
                visible: !Installer.scanning
                iconName: "search"
                text: qsTr("Искать на всех дисках")
                enabled: Installer.pending.scan === undefined
                onClicked: Installer.scanLocal()
            }
            PlainButton {
                visible: Installer.scanning
                text: qsTr("Остановить поиск")
                enabled: Installer.pending.stopScan === undefined
                onClicked: Installer.stopScan()
            }
            PlainButton {
                objectName: "addModelFile"
                iconName: "folder"
                text: qsTr("Добавить файл…")
                onClicked: modelFile.open()
            }
            // the models added and not tried (34.5, D57): one after another, in the order they were added - the
            // page's one main button here
            PlainButton {
                objectName: "tryAdded"
                visible: Installer.untried > 0
                kind: "primary"
                iconName: "play"
                text: qsTr("Пробный запуск (%1)").arg(Installer.untried)
                enabled: Installer.pending.tryAll === undefined
                onClicked: Installer.tryAll()
            }
            PlainButton {
                objectName: "stopTrials"
                visible: Installer.trialText !== ""
                text: qsTr("Остановить")
                enabled: Installer.pending.stopTrials === undefined
                onClicked: Installer.stopTrials()
            }
        }
        // what was asked of the hub and is not answered yet (0.1.16 step 9а)
        Said {
            objectName: "installPending"
            visible: text !== ""
            text: Installer.pendingText
            waiting: text.endsWith("…")
            dotsKind: "ring"
            color: Theme.p.accent
        }
        Said { visible: Installer.trialText !== ""; text: Installer.trialText; color: Theme.p.accent }
        FileDialog {
            id: modelFile
            title: qsTr("Файл модели GGUF")
            fileMode: FileDialog.OpenFile
            nameFilters: [qsTr("Модели GGUF (*.gguf)")]
            onAccepted: Installer.addFile(selectedFile.toString())
        }
        ListCard {
            visible: Installer.localModels.length > 0
            Repeater {
                model: Installer.localModels
                delegate: Item {
                    id: local
                    required property var modelData
                    objectName: "localRow_" + modelData.name
                    width: parent ? parent.width : 600
                    height: localColumn.height + 2 * Theme.gap.xl
                    RowLine {}
                    Column {
                        id: localColumn
                        x: Theme.gap.xl3
                        anchors.verticalCenter: parent.verticalCenter
                        width: parent.width - x - localAction.width - Theme.gap.xl3 - Theme.gap.xl - localShow.width - Theme.gap.sm
                        spacing: Theme.gap.xxs
                        Text {
                            width: parent.width
                            elide: Text.ElideRight
                            text: local.modelData.name
                            color: Theme.p.text
                            font.family: Theme.uiFont
                            font.pixelSize: Theme.font.md
                        }
                        // in its column (34.1): what does not fit goes to the next line, each part cut if still too long
                        Flow {
                            objectName: "localNote_" + local.modelData.name
                            width: parent.width
                            spacing: Theme.gap.sm
                            Text {
                                width: Math.min(implicitWidth, parent.width)
                                elide: Text.ElideRight
                                text: local.modelData.note
                                color: Theme.p.muted
                                font.family: Theme.uiFont
                                font.pixelSize: Theme.font.xs
                            }
                            Text {
                                width: Math.min(implicitWidth, parent.width)
                                elide: Text.ElideRight
                                visible: local.modelData.words !== ""
                                text: "· " + local.modelData.words
                                color: local.modelData.tone === "ok" ? Theme.p.ok : local.modelData.tone === "error"
                                       ? Theme.p.error : Theme.p.warn
                                font.family: Theme.uiFont
                                font.pixelSize: Theme.font.xs
                            }
                        }
                        Text {
                            width: parent.width
                            elide: Text.ElideMiddle
                            text: local.modelData.path
                            color: Theme.p.faint
                            font.family: Theme.uiFont
                            font.pixelSize: Theme.font.xs
                        }
                    }
                    IconButton {
                        id: localShow
                        objectName: "localShow_" + local.modelData.name
                        anchors.right: localAction.left
                        anchors.rightMargin: Theme.gap.sm
                        anchors.verticalCenter: parent.verticalCenter
                        iconName: "folder"
                        tip: Qt.platform.os === "osx" ? qsTr("Показать в Finder") : qsTr("Показать в проводнике")
                        onClicked: App.showFile(local.modelData.path)
                    }
                    Item {
                        id: localAction
                        anchors.right: parent.right
                        anchors.rightMargin: Theme.gap.xl3
                        anchors.verticalCenter: parent.verticalCenter
                        // a long id (an Ollama blob's: «sha256-» and 64 characters) - at most 40 % of the row (34.1)
                        width: Math.min(Math.max(addButton.implicitWidth, inConfig.implicitWidth), local.width * 0.4)
                        height: addButton.implicitHeight
                        PlainButton {
                            id: addButton
                            objectName: "addLocal_" + local.modelData.name
                            anchors.right: parent.right
                            visible: local.modelData.inConfig === ""
                            enabled: Installer.pending["add:" + local.modelData.path] === undefined
                            text: qsTr("Добавить")
                            onClicked: Installer.addLocal(local.modelData.path, local.modelData.projector,
                                                          local.modelData.name)
                        }
                        Text {
                            id: inConfig
                            objectName: "localInConfig_" + local.modelData.name
                            anchors.right: parent.right
                            anchors.verticalCenter: parent.verticalCenter
                            width: Math.min(implicitWidth, parent.width)
                            elide: Text.ElideMiddle
                            visible: local.modelData.inConfig !== ""
                            // the name it has in the engine's file - an id - on the pointer, not in the line
                            // (DirectorIssues 193)
                            text: qsTr("Добавлена")
                            color: Theme.p.ok
                            font.family: Theme.uiFont
                            font.pixelSize: Theme.font.sm
                            HoverHandler { id: inConfigHover }
                            ToolTip.visible: inConfigHover.hovered
                            ToolTip.delay: 600
                            ToolTip.text: qsTr("В движке под именем %1").arg(local.modelData.inConfig)
                        }
                    }
                }
            }
        }
    }

    // ---------- one repository's variants: its choices are rows (Д2.8б) ----------
    Column {
        objectName: "installRepo"
        visible: Installer.repoName !== ""
        width: parent.width
        spacing: Theme.gap.lg
        Text {
            objectName: "installRepoName"
            width: parent.width
            elide: Text.ElideRight
            text: Installer.repoName
            color: Theme.p.text
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.lg
            font.weight: Font.DemiBold
        }
        Said {
            visible: Installer.repoLoading || Installer.repoError !== ""
            waiting: Installer.repoLoading
            text: Installer.repoLoading ? qsTr("Смотрю файлы модели и прикидываю память…") : Installer.repoError
            color: Installer.repoError !== "" ? Theme.p.error : Theme.p.faint
        }
        // what it is, what its licence lets one do (41.2), what to know before it comes: a line each
        FoldNote { visible: text !== ""; text: Installer.repo.notes || ""; color: Theme.p.text_soft }
        FoldNote {
            objectName: "installRepoLicence"
            visible: !!Installer.repo.licence
            text: Installer.repo.licence || ""
            color: sheet.tone(Installer.repo.licenceTone)
        }
        FoldNote {
            visible: !!Installer.repo.unrestricted
            text: qsTr("У этой модели сняты ограничения (abliterated / uncensored): она не откажется от опасных просьб. Ставьте, только если понимаете зачем.")
            color: Theme.p.warn
        }
        FoldNote {
            visible: !!Installer.repo.gated
            text: qsTr("Модель закрыта: примите её лицензию на странице модели на huggingface.co и добавьте токен в «Подключениях».")
            color: Theme.p.warn
        }
        FoldNote {  // a part closed to this token (the fix after 0.1.16): said before «Установить», which would refuse
            objectName: "installRepoClosed"
            visible: !!Installer.repo.closed
            text: Installer.repo.closed || ""
            color: Theme.p.warn
        }
        Row {  // («Стабилизация» portion 7) its page, and the look again once its terms are accepted
            spacing: Theme.gap.sm
            visible: !!Installer.repo.closedPage
            PlainButton {
                objectName: "installRepoClosedPage"
                visible: !!Installer.repo.closedPage
                iconName: "external"
                text: qsTr("Открыть страницу на Hugging Face")
                onClicked: App.openLink(Installer.repo.closedPage)
            }
            PlainButton {
                objectName: "installRepoRecheck"
                visible: !!Installer.repo.closedPage
                enabled: !Installer.repoChecking
                iconName: "refresh"
                text: Installer.repoChecking ? qsTr("Проверяю…") : qsTr("Проверить снова")
                busy: Installer.repoChecking
                onClicked: Installer.recheck()
            }
        }
        // where it goes and what comes with it: a row each, its name on the left
        SettingCard {
            SettingRow {
                title: qsTr("Куда сохранить")
                hint: Installer.target !== "" ? qsTr("Сохранится в: %1").arg(Installer.target) : ""
                hintName: "installTarget"
                below: true
                Segmented {
                    objectName: "installPlaces"
                    width: parent.width
                    options: Installer.drives
                    value: Installer.folder === "" ? (Installer.drives.find(d => d.selected) || {}).id || "" : ""
                    onPicked: (id) => Installer.setDrive(id)
                }
            }
            SettingRow {
                title: qsTr("Своя папка")
                hint: qsTr("Необязательно: вместо места выше")
                Row {
                    spacing: Theme.gap.md
                    Field {
                        id: ownFolder
                        objectName: "installFolder"
                        width: 200
                        placeholderText: qsTr("например F:\\Модели")
                        text: Installer.folder
                        onEditingFinished: Installer.setFolder(text)
                    }
                    PlainButton {
                        id: browse
                        objectName: "installBrowse"
                        iconName: "folder"
                        text: qsTr("Обзор…")
                        onClicked: folderPick.open()
                    }
                }
            }
            SettingRow {  // the file that lets the model look at pictures: on - it comes too
                visible: !!Installer.repo.projector
                title: Installer.repo.projectorText || ""
                hint: qsTr("Модель сможет смотреть картинки в разговоре — ещё один файл")
                OnOff {
                    objectName: "installProjector"
                    Accessible.name: Installer.repo.projectorText || ""
                    checked: Installer.projector
                    onSwitched: (on) => Installer.setProjector(on)
                }
            }
        }
        FolderDialog {
            id: folderPick
            title: qsTr("Папка для моделей")
            onAccepted: Installer.setFolder(selectedFolder.toString())
        }
        // the variants: a row each - its name and size, how it would run here and how much of the model it keeps,
        // the bits behind those words under «Подробнее» (41.3); «Установить» on the right
        SettingCard {
            visible: Installer.variants.length > 0
            title: qsTr("Варианты")
            Repeater {
                model: Installer.variantsModel  // a variant's row stays itself while its install goes (Д9.8)
                delegate: SettingRow {
                    id: variant
                    required property var row
                    title: variant.row.quant + " · " + variant.row.size
                           + (variant.row.recommended ? qsTr("  — рекомендую")
                              : variant.row.pick !== "" ? "  — " + variant.row.pick : "")
                    hint: variant.row.job.live || variant.row.job.status === "failed"
                          ? variant.row.job.line
                          : [variant.row.words, variant.row.quality].filter(s => s).join(" · ")
                    warn: !variant.row.job.live && (variant.row.job.status === "failed"
                                                    || variant.row.tone === "warn" || variant.row.tone === "error")
                    more: variant.row.bitsTip || ""
                    JobButtons {
                        name: "installVariant_" + variant.row.key
                        job: variant.row.job
                        primary: variant.row.key === sheet.mainVariant
                        can: variant.row.tone !== "error" && !Installer.repo.closed  // portion 7: closed - not yet
                        startKey: "variant:" + variant.row.key
                        onInstall: Installer.install(variant.row.key)  // 48.2б: a family's with the family
                    }
                }
            }
        }
    }

    // ---------- the installs ----------
    Column {
        visible: Installer.repoName === "" && Installer.tab === "jobs"
        width: parent.width
        spacing: Theme.gap.md
        Said {
            objectName: "jobsPending"
            visible: text !== ""
            text: Installer.pendingText
            waiting: text.endsWith("…")
            dotsKind: "ring"
            color: Theme.p.accent
        }
        Text {  // nothing yet: a word in the middle
            visible: Installer.jobs.length === 0 && Installer.partLoads.length === 0 && Installer.partsHere.length === 0
            width: parent.width
            topPadding: Theme.gap.xl5
            horizontalAlignment: Text.AlignHCenter
            elide: Text.ElideRight
            text: qsTr("Установок пока нет. Выберите модель в «Подборке».")
            color: Theme.p.faint
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
        }
        // the parts of «Улучшить…» and «Звук фильма» downloading: in sight here too, their sheet closed (2026-11-27)
        Repeater {
            model: Installer.partLoads
            delegate: Card {
                id: load
                objectName: "partLoad"
                required property var modelData
                Row {
                    spacing: Theme.gap.md
                    Text {
                        width: Math.max(0, Math.min(implicitWidth, load.width * 0.6))
                        elide: Text.ElideRight
                        text: load.modelData.name
                        color: Theme.p.text
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.md
                        font.weight: Font.DemiBold
                        anchors.verticalCenter: parent.verticalCenter
                    }
                    Badge {
                        text: load.modelData.where
                        tint: Theme.p.accent
                        anchors.verticalCenter: parent.verticalCenter
                    }
                }
                Rectangle {
                    width: parent.width
                    height: 6
                    radius: height / 2
                    color: Theme.p.hairline
                    Rectangle {
                        width: parent.width * Math.min(load.modelData.percent, 100) / 100
                        height: parent.height
                        radius: Theme.radius.xs
                        color: Theme.p.accent
                    }
                }
                Text {
                    objectName: "partLoadNote"
                    width: parent.width
                    elide: Text.ElideRight
                    text: load.modelData.note
                    color: Theme.p.faint
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                }
            }
        }
        // (portion 5) the parts that are here - their size and «Удалить», as in their own sheet
        Repeater {
            model: Installer.partsHere
            delegate: Card {
                id: here
                objectName: "partHere_" + here.modelData.id
                required property var modelData
                Item {
                    width: parent.width
                    height: hereRemove.height
                    Row {
                        width: parent.width - hereRemove.width - Theme.gap.xl
                        anchors.verticalCenter: parent.verticalCenter
                        spacing: Theme.gap.md
                        Text {
                            width: Math.max(0, Math.min(implicitWidth, parent.width * 0.5))
                            elide: Text.ElideRight
                            text: here.modelData.name
                            color: Theme.p.text
                            font.family: Theme.uiFont
                            font.pixelSize: Theme.font.md
                            font.weight: Font.DemiBold
                            anchors.verticalCenter: parent.verticalCenter
                        }
                        Badge {
                            text: here.modelData.where
                            tint: Theme.p.accent
                            anchors.verticalCenter: parent.verticalCenter
                        }
                        Text {
                            width: Math.max(0, parent.width * 0.3)
                            elide: Text.ElideRight
                            text: here.modelData.note
                            color: Theme.p.faint
                            font.family: Theme.uiFont
                            font.pixelSize: Theme.font.sm
                            anchors.verticalCenter: parent.verticalCenter
                        }
                    }
                    PlainButton {
                        id: hereRemove
                        objectName: "partRemove_" + here.modelData.id
                        anchors.right: parent.right
                        kind: "danger"
                        iconName: "trash"
                        text: qsTr("Удалить")
                        onClicked: Installer.removePart(here.modelData.kind, here.modelData.id)
                    }
                }
            }
        }
        Repeater {
            model: Installer.jobsModel  // an install's row stays itself while it goes (Д9.8)
            delegate: Card {
                id: job
                required property var row
                Row {
                    spacing: Theme.gap.md
                    Text {
                        width: Math.max(0, Math.min(implicitWidth, job.width * 0.6))
                        elide: Text.ElideRight
                        text: job.row.name
                        color: Theme.p.text
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.md
                        font.weight: Font.DemiBold
                        anchors.verticalCenter: parent.verticalCenter
                    }
                    Badge {
                        text: job.row.statusWords
                        tint: job.row.status === "done" ? Theme.p.ok : job.row.status === "failed"
                              ? Theme.p.error : job.row.live ? Theme.p.accent : Theme.p.muted
                        anchors.verticalCenter: parent.verticalCenter
                    }
                }
                Rectangle {
                    visible: job.row.progress !== ""
                    width: parent.width
                    height: 6
                    radius: height / 2
                    color: Theme.p.hairline
                    Rectangle {
                        width: parent.width * Math.min(job.row.percent, 100) / 100
                        height: parent.height
                        radius: Theme.radius.xs
                        color: job.row.status === "downloading" ? Theme.p.accent : Theme.p.muted
                    }
                }
                FoldNote { visible: job.row.progress !== ""; text: job.row.progress; color: Theme.p.faint }
                FoldNote { visible: job.row.trial !== ""; text: job.row.trial; color: Theme.p.ok }
                // did not lie on the graphics card whole (0.1.16 step 11б), however it came
                FoldNote { objectName: "jobAdvice"; visible: text !== ""; text: job.row.advice; color: Theme.p.warn }
                Note { visible: job.row.error !== ""; text: job.row.error; color: Theme.p.error }
                // the hub's own words of a refusal said plainly above (DirectorIssues 193): for whoever helps
                MoreLink {
                    id: jobMore
                    objectName: "jobMore"
                    property bool shown: false
                    visible: job.row.errorMore !== ""
                    open: shown
                    onToggled: shown = !shown
                }
                Text {
                    objectName: "jobMoreText"
                    visible: jobMore.visible && jobMore.shown
                    width: parent.width
                    wrapMode: Text.Wrap
                    text: job.row.errorMore
                    color: Theme.p.muted
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                    lineHeight: 1.15
                }
                Row {
                    spacing: Theme.gap.md
                    Repeater {
                        model: job.row.actions
                        delegate: PlainButton {
                            required property var modelData
                            objectName: "installAct_" + modelData.id + "_" + job.row.id
                            // a list's acts are ordinary ones: one main button a page (Д2.8б)
                            kind: modelData.kind === "primary" ? "plain" : modelData.kind
                            text: modelData.label
                            enabled: Installer.pending["job:" + job.row.id] === undefined
                            onClicked: Installer.act(job.row.id, modelData.id)
                        }
                    }
                }
            }
        }
    }
}
