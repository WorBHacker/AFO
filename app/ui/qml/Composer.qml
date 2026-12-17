import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// The input card: text that grows with what you type, the model's chip and «Параметры» - depth, the chat's rights,
// the goal, its projects, the refusal key, «Нарисовать», what the hub says of the projects, on glass over the input
// (Design.md, Д4.4: eight chips stood in two rows) - a clip and send / stop.
Item {
    id: composer
    objectName: "composer"
    signal modelMenuRequested(Item anchor)
    signal effortMenuRequested(Item anchor)
    signal projectMenuRequested(Item anchor)
    signal contextRequested()
    signal fillRequested()  // the line under the card: the model's context setting (stage 40)
    readonly property int column: Math.min(780, width - 48)
    property alias text: area.text
    property alias modelChip: modelChip
    property int mentionIndex: 0
    // how many of «Параметры» are not as a new chat has them: projects attached, a goal at work
    readonly property int paramsSet: (Chat.chatProjects.length > 0 ? 1 : 0) + (Goal.shown ? 1 : 0)
    // under the card - its room to the work area's own bottom edge, which stands a margin in from the window's (Д15.8:
    // the card kept its place in the window)
    implicitHeight: card.y + card.height + Theme.gap.xl
    // drawn by graphics (Design.md, Д7.2): the card is live glass over `conversation` - the chat, which runs on under
    // it down to `underCard` (Main.qml): what the card covers of the composer. None while a line stands over the card
    // (a question, a project to attach, a warning): the chat would show between them
    property Item conversation: null
    readonly property real underCard: Theme.effects && visible && !asked.visible && !suggestion.visible
                                      && !projectNote.visible ? card.y + card.height : 0
    // The input keeps the keyboard (the «Чаты» audit of 2026-12-14, Ч29): every button here - «Отправить», the chips,
    // a file's cross, the answers to the model's question - takes it by Tab alone, not by a click. A click moved the
    // keyboard to the button, as it does on Windows: the next words went nowhere, and the space bar pressed the
    // button - «Стоп», once the model answered
    readonly property int keys: Qt.TabFocus

    function focusInput() { area.forceActiveFocus() }
    // an item of the @-menu replaces what was typed after the @ (deeper: a project with "/" to go on to its files)
    function chooseMention(index, deeper) {
        const item = Mentions.items[index]
        if (!item) return
        const insert = deeper && item.kind === "project" ? "@" + item.name + "/" : item.insert
        const at = Mentions.start
        area.remove(at, area.cursorPosition)
        if (item.kind === "prompt" && (item.fields || []).length > 0) {  // (94.3) its fields asked first
            promptFields.at = at
            promptFields.ask(item)
            return
        }
        area.insert(at, insert)
    }
    PromptFields {
        id: promptFields
        property int at: 0
        x: Math.max(0, (composer.width - width) / 2)
        y: -height - 8
        onFilled: (text) => { area.insert(Math.min(at, area.length), text); area.forceActiveFocus() }
    }
    function submit() {
        area.forceActiveFocus()  // whatever was pressed for it, the next words are typed here (Ч29)
        const message = area.text
        if (Chat.chatQuestion.id && message.trim() !== "") {  // the model asked: the input answers it -
            area.text = ""                                   // its words come back if the hub does not take them
            Chat.send(message)
            return
        }
        if (Goal.steering && message.trim() !== "") {  // the goal works: a word to it, read at its next turn
            area.text = ""
            Chat.send(message)
            return
        }
        if (!Chat.busyNow) {
            if (message.trim() === "" && Chat.attachments.length === 0) return
            if (Chat.sendingNow) return  // the message before this one is still on its way: these words wait here
            area.text = ""
        }
        Chat.send(message)
    }

    Connections {
        target: Chat
        // a message that did not go out: its words, and after them what was typed here since - the window joined them
        function onDraftRestored(text) { composer.put(text) }
        // each chat has its own draft: another chat opened, its text in the input
        function onCurrentChanged() { composer.put(Chat.draftFor(Chat.currentId)) }
        // (68.4) the words of a dictation: where the cursor stands, a space between them and the words before it
        function onDictated(text) {
            const at = area.cursorPosition
            const before = area.text.slice(0, at)
            const after = area.text.slice(at)
            const lead = before !== "" && !/\s$/.test(before) ? " " : ""
            const tail = after !== "" && !/^\s/.test(after) ? " " : ""
            area.insert(at, lead + text + tail)
            area.cursorPosition = at + lead.length + text.length
            area.forceActiveFocus()
        }
    }
    Component.onCompleted: put(Chat.draftFor(Chat.currentId))  // typed before the window closed or crashed
    // a text that is not typed here: the cursor after it, where it goes on (it stood at the text's start: Ч46)
    function put(text) {
        if (area.text === text) return
        area.text = text
        area.cursorPosition = area.length
    }

    // the model asks (its ask_user, Claude Code's question): the answers it offers, or one's own in the input
    Rectangle {
        id: asked
        objectName: "chatQuestion"
        visible: !!Chat.chatQuestion.id
        x: (parent.width - composer.column) / 2
        y: 4
        width: composer.column
        height: visible ? askedBody.height + 24 : 0
        radius: Theme.radius.lg
        color: Theme.p.card
        border.color: Theme.p.warn
        Column {
            id: askedBody
            x: 14
            y: 12
            width: parent.width - 28
            spacing: Theme.gap.md
            Row {
                spacing: Theme.gap.md
                Icon { name: "chat"; size: 15; tint: Theme.p.warn; anchors.verticalCenter: parent.verticalCenter }
                Text {
                    text: qsTr("Модель спрашивает")
                    color: Theme.p.text
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                    font.weight: Font.DemiBold
                    anchors.verticalCenter: parent.verticalCenter
                }
            }
            Text {
                width: parent.width
                wrapMode: Text.Wrap
                text: Chat.chatQuestion.question || ""
                textFormat: Text.PlainText
                color: Theme.p.text
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.lg
            }
            Flow {
                width: parent.width
                spacing: Theme.gap.sm
                visible: (Chat.chatQuestion.options || []).length > 0
                Repeater {
                    model: Chat.chatQuestion.options || []
                    delegate: PlainButton {
                        focusPolicy: composer.keys
                        required property var modelData
                        required property int index
                        objectName: "chatAnswer_" + index
                        text: modelData.label
                        onClicked: Chat.answerChat(modelData.label)
                        ToolTip.visible: hovered && !!modelData.description
                        ToolTip.delay: 400
                        ToolTip.text: modelData.description || ""
                    }
                }
            }
            Text {
                width: parent.width
                wrapMode: Text.Wrap
                text: (Chat.chatQuestion.options || []).length ? qsTr("Или напишите свой ответ в поле ниже — Enter отправит его")
                                                              : qsTr("Ответьте в поле ниже — Enter отправит ответ")
                textFormat: Text.PlainText
                color: Theme.p.faint
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.sm
            }
        }
    }

    // a project the draft names without @: attach it?
    Rectangle {
        id: suggestion
        objectName: "mentionSuggestion"
        visible: Mentions.suggestions.length > 0
        x: card.x
        y: asked.visible ? asked.height + 10 : 4
        width: composer.column
        height: visible ? 34 : 0
        radius: Theme.radius.lg
        color: Theme.p.item_hover
        Icon {
            id: suggestionIcon
            x: 10
            anchors.verticalCenter: parent.verticalCenter
            name: "folder"
            size: 15
            tint: Theme.p.accent
        }
        Text {
            x: suggestionIcon.x + suggestionIcon.width + 8
            width: suggestionButtons.x - x - 8
            anchors.verticalCenter: parent.verticalCenter
            // the names in the language's quotes: «a», «b» - “a”, “b”
            text: (Mentions.suggestions.length === 1 ? qsTr("В сообщении упомянут проект «%1» — подключить к чату?")
                                                     : qsTr("В сообщении упомянуты проекты «%1» — подключить к чату?"))
                  .arg(Mentions.suggestions.map(p => p.name).join(App.language === "ru" ? "», «" : "”, “"))
            textFormat: Text.PlainText
            elide: Text.ElideRight
            color: Theme.p.text_soft
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.md
        }
        Row {
            id: suggestionButtons
            anchors.right: parent.right
            anchors.rightMargin: 4
            anchors.verticalCenter: parent.verticalCenter
            spacing: Theme.gap.xxs
            PlainButton {
                focusPolicy: composer.keys
                objectName: "attachSuggested"
                implicitHeight: 26
                text: qsTr("Подключить")
                onClicked: Mentions.attachSuggested()
            }
            IconButton {
                focusPolicy: composer.keys
                implicitWidth: 26
                implicitHeight: 26
                iconName: "close"
                tip: qsTr("Не предлагать в этом чате")
                onClicked: Mentions.waveAway()
            }
        }
    }

    // the @-menu: projects, or a project's files after "@project/"
    Popup {
        id: mentionMenu
        objectName: "mentionMenu"
        parent: card
        visible: Mentions.items.length > 0 && area.activeFocus
        x: 6
        y: -height - 6
        width: Math.min(460, card.width - 12)
        padding: 6
        closePolicy: Popup.NoAutoClose
        background: Rectangle {
            radius: Theme.radius.lg
            color: Theme.p.popup
            border.color: Theme.p.hairline_strong
            SoftShadow {}
        }
        onVisibleChanged: composer.mentionIndex = 0
        contentItem: Column {
            Repeater {
                model: Mentions.items
                delegate: AbstractButton {
                    id: choice
                    required property var modelData
                    required property int index
                    width: mentionMenu.availableWidth
                    height: 34
                    hoverEnabled: true
                    onClicked: composer.chooseMention(index, false)
                    background: Rectangle {
                        radius: Theme.radius.md
                        color: choice.index === composer.mentionIndex ? Theme.p.item_selected
                               : (choice.hovered ? Theme.p.item_hover : "transparent")
                    }
                    contentItem: Item {
                        Icon {
                            id: choiceIcon
                            x: 8
                            anchors.verticalCenter: parent.verticalCenter
                            name: choice.modelData.kind === "file" ? "file" : "folder"
                            size: 15
                            tint: Theme.p.text_soft
                        }
                        Text {
                            id: choiceName
                            x: choiceIcon.x + choiceIcon.width + 8
                            width: Math.min(implicitWidth, parent.width - x - 8)
                            anchors.verticalCenter: parent.verticalCenter
                            text: choice.modelData.name
                            textFormat: Text.PlainText
                            elide: Text.ElideMiddle
                            color: Theme.p.text
                            font.family: choice.modelData.kind === "file" ? Theme.monoFont : Theme.uiFont
                            font.pixelSize: Theme.font.md
                        }
                        Text {
                            x: choiceName.x + choiceName.width + 10
                            width: Math.max(0, parent.width - x - 8)
                            anchors.verticalCenter: parent.verticalCenter
                            text: choice.modelData.note || ""
                            textFormat: Text.PlainText
                            elide: Text.ElideRight
                            color: Theme.p.faint
                            font.family: Theme.uiFont
                            font.pixelSize: Theme.font.sm
                        }
                    }
                }
            }
            Text {
                width: mentionMenu.availableWidth
                topPadding: 4
                leftPadding: 8
                text: Mentions.items.length && Mentions.items[0].kind === "project" ? qsTr("Enter — выбрать, Tab — файл проекта, Esc — закрыть")
                                                                                 : qsTr("Enter — выбрать, Esc — закрыть")
                textFormat: Text.PlainText
                color: Theme.p.faint
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.xs
            }
        }
    }

    // how full the chosen model's context is after the chat's last answer (stage 40); a click - its context setting
    Text {
        id: fillLine
        objectName: "contextFill"
        visible: !!Chat.contextFill.text
        anchors.top: card.bottom
        anchors.topMargin: 3
        anchors.right: card.right
        anchors.rightMargin: 10
        text: Chat.contextFill.text || ""
        textFormat: Text.PlainText
        color: Chat.contextFill.tone === "error" ? Theme.p.error
               : Chat.contextFill.tone === "warn" ? Theme.p.warn : (fillMouse.hovered ? Theme.p.muted : Theme.p.faint)
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.xs
        HoverHandler { id: fillMouse; cursorShape: Qt.PointingHandCursor }
        TapHandler { onTapped: composer.fillRequested() }
        ToolTip.visible: fillMouse.hovered
        ToolTip.delay: 400
        ToolTip.text: Chat.contextFill.tip || ""
    }

    FileDialog {
        id: fileDialog
        title: qsTr("Файлы и картинки для модели")
        fileMode: FileDialog.OpenFiles
        onAccepted: Chat.attachFiles(selectedFiles)
    }
    MenuPopup {
        id: modeMenu
        objectName: "chatModeMenu"
        menuWidth: 440
        wrapNotes: true
        items: Chat.chatModeItems
        onChosen: (id) => Chat.setChatMode(id)
    }
    MenuPopup {
        id: refusalMenu
        objectName: "chatRefusalMenu"
        menuWidth: 420
        wrapNotes: true
        items: Chat.chatRefusalItems
        onChosen: (id) => Chat.setChatRefusal(id)
    }

    // («Стабилизация», portion 6) a chat with a project: its local model takes no tools, or has too little context
    Text {
        id: projectNote
        objectName: "projectWarning"
        visible: Chat.projectWarning !== ""
        x: card.x + 10
        y: suggestion.visible ? suggestion.y + suggestion.height + 6 : (asked.visible ? asked.height + 10 : 4)
        width: composer.column - 20
        wrapMode: Text.Wrap
        text: Chat.projectWarning
        textFormat: Text.PlainText
        color: Theme.p.warn
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.sm
    }

    ComposerPanel {
        id: params
        objectName: "chatParamsPanel"
        card: card
        PanelRow {
            label: qsTr("Глубина")
            Chip {
                focusPolicy: composer.keys
                id: effortChip
                iconName: "sparkle"
                text: qsTr("Глубина: %1").arg(Chat.effortLabel)
                onClicked: composer.effortMenuRequested(effortChip)
            }
        }
        PanelRow {
            label: qsTr("Права модели")
            Chip {
                focusPolicy: composer.keys
                id: modeChip
                objectName: "chatModeChip"
                iconName: "shield"
                text: Chat.chatModeName
                onClicked: { modeMenu.anchor = modeChip; modeMenu.open() }
                ToolTip.visible: hovered && !modeMenu.visible
                ToolTip.delay: 600
                ToolTip.text: qsTr("Права модели в этом чате: что она делает без вопроса")
            }
        }
        PanelRow {
            label: qsTr("Цель")
            Chip {
                focusPolicy: composer.keys
                id: goalChip
                objectName: "goalChip"
                iconName: "target"
                menu: false
                active: Goal.shown
                text: Goal.shown ? qsTr("Цель: %1").arg(Goal.statusText) : qsTr("Цель")
                onClicked: {
                    params.close()
                    if (Goal.shown) {
                        Goal.toggle()
                        return
                    }
                    const wish = area.text
                    area.text = ""
                    Goal.openEditor(wish)
                }
                ToolTip.visible: hovered
                ToolTip.delay: 600
                ToolTip.text: Goal.shown ? qsTr("Подробнее о цели: критерии, чего не хватает")
                                         : qsTr("Режим «Цель»: модель работает ход за ходом, пока хаб не убедится, что цель достигнута. То же — «/цель …» в поле")
            }
        }
        PanelRow {  // (81.6) «Совет»: after each answer up to two more models answer the same, beside it
            label: qsTr("Совет")
            Chip {
                id: councilChip
                focusPolicy: composer.keys
                objectName: "councilChip"
                iconName: "agent"
                menu: true
                active: Chat.councilModels.length > 0
                text: Chat.councilModels.length > 0 ? qsTr("Совет: ещё %1").arg(Chat.councilModels.length) : qsTr("Совет")
                onClicked: councilModelsMenu.open()
                ToolTip.visible: hovered
                ToolTip.delay: 600
                ToolTip.text: qsTr("Режим «Совет»: на каждый вопрос ответят ещё одна-две модели — вкладками под ответом, со сводкой расхождений. Локальные модели ответят по очереди — смена занимает время")
                MenuPopup {
                    id: councilModelsMenu
                    objectName: "councilModelsMenu"
                    anchor: councilChip
                    menuWidth: 260
                    items: Council.models.filter(m => m.id !== Chat.modelId).map(m => ({ id: m.id, icon: Chat.councilModels.indexOf(m.id) >= 0 ? "check" : (m.cloud ? "cloud" : "cpu"), name: m.name }))
                    onChosen: (id) => Chat.toggleCouncilModel(id)
                }
            }
        }
        PanelRow {  // (77.6) «Исследование»: the input's words are the topic; the chat's model drafts the plan
            label: qsTr("Исследование")
            Chip {
                focusPolicy: composer.keys
                objectName: "researchChip"
                readonly property var r: Research.all[Chat.currentId] || ({})
                iconName: "search"
                menu: false
                active: !!r.id
                text: r.id ? qsTr("Исследование: %1").arg(r.statusText) : qsTr("Исследование")
                onClicked: {
                    params.close()
                    if (r.id && r.status !== "done") return
                    const topic = area.text
                    if (topic.trim() !== "") area.text = ""
                    Research.begin(Chat.currentId, topic, Chat.modelId)
                }
                ToolTip.visible: hovered
                ToolTip.delay: 600
                ToolTip.text: qsTr("Режим «Исследование»: AFO составит план вопросов, найдёт и прочитает страницы и напишет отчёт, где у каждого утверждения есть источник. Напишите тему в поле и нажмите")
            }
        }
        PanelRow {
            label: qsTr("Проект")
            visible: Chat.chatProjectChoices.length > 0
            Chip {
                focusPolicy: composer.keys
                id: projectChip
                objectName: "chatProjects"
                readonly property var hidden: Chat.chatProjects.filter(p => p.hidden).map(p => p.name)
                iconName: Chat.chatProjects.length ? "folder" : "folder-plus"
                active: Chat.chatProjects.length > 0
                text: Chat.chatProjects.length ? Chat.chatProjects.map(p => p.name).join(", ") : qsTr("Проект")
                onClicked: composer.projectMenuRequested(projectChip)
                ToolTip.visible: hovered
                ToolTip.delay: 600
                ToolTip.text: hidden.length
                              ? qsTr("Облачная модель увидит только название: %1 (в настройках проекта облако не разрешено)").arg(hidden.join(", "))
                              : Chat.chatProjects.length ? qsTr("Модель читает эти проекты инструментами хаба")
                                                        : qsTr("Прикрепить проект: модель сможет читать его файлы, git, терминалы")
            }
        }
        PanelRow {
            // (Ч42 of the «Чаты» audit, 2026-12-14) the chat's own instructions and the way it answers are in the same
            // sheet, and the button to it stood only in a chat with a project: in any chat now, a new one too
            id: contextRow
            readonly property bool projects: Chat.chatProjects.length > 0
            label: projects ? qsTr("О проектах") : qsTr("Указания")
            Chip {
                focusPolicy: composer.keys
                objectName: "contextChip"
                iconName: contextRow.projects ? "layers" : "edit"
                menu: false
                active: !!Chat.contextSettings.instructions || !!Chat.contextSettings.preset
                text: !contextRow.projects ? (active ? qsTr("Свои указания") : qsTr("Указания чата"))
                      : Chat.contextTokens > 0 ? qsTr("О проектах ≈ %1").arg(Chat.contextTokensText) : qsTr("О проектах")
                onClicked: { params.close(); composer.contextRequested() }
                ToolTip.visible: hovered
                ToolTip.delay: 600
                ToolTip.text: contextRow.projects ? qsTr("Что хаб сообщает модели о проектах: слои, размер, закреплённые файлы; указания этого чата")
                                              : qsTr("Что модель помнит весь этот чат: ваши указания и то, как ей отвечать")
            }
        }
        PanelRow {
            label: qsTr("Снятие отказов")
            visible: Chat.chatRefusalShown
            Chip {
                focusPolicy: composer.keys
                id: refusalChip
                objectName: "chatRefusal"
                iconName: "key"
                text: Chat.chatRefusalName
                onClicked: { refusalMenu.anchor = refusalChip; refusalMenu.open() }
                ToolTip.visible: hovered && !refusalMenu.visible
                ToolTip.delay: 600
                ToolTip.text: qsTr("Вектор Strata, который убирает у модели отказы отвечать, — для этого чата")
            }
        }
        PanelRow {
            label: qsTr("Картинка")
            Chip {
                focusPolicy: composer.keys
                objectName: "drawChip"
                iconName: "image"
                menu: false
                text: qsTr("Нарисовать")
                onClicked: {  // what was typed becomes the picture's description (29.5)
                    params.close()
                    const wish = area.text
                    area.text = ""
                    Visual.open(wish)
                    App.openUi("draw")
                }
                ToolTip.visible: hovered
                ToolTip.delay: 600
                ToolTip.text: qsTr("Нарисовать картинку по описанию — локальной моделью картинок")
            }
        }
    }

    // the card's ground drawn by graphics: the conversation under it, seen through liquid glass as it scrolls (Д7.2,
    // Д13)
    Loader {
        active: Theme.effects && composer.visible && !!composer.conversation
        x: card.x
        y: card.y
        width: card.width
        height: card.height
        sourceComponent: LiveGlass {
            radius: Theme.radius.lg
            source: composer.conversation
            scope: card  // its text and buttons too (Д14)
        }
    }
    Rectangle {
        id: card
        x: (parent.width - composer.column) / 2
        y: projectNote.visible ? projectNote.y + projectNote.height + 6
           : (suggestion.visible ? suggestion.y + suggestion.height + 6 : (asked.visible ? asked.height + 10 : 4))
        width: composer.column
        height: input.y + input.height + controls.height + 18
        radius: Theme.radius.lg
        color: Theme.effects ? "transparent" : Theme.p.card
        border.color: dropHere.containsDrag || area.activeFocus ? Theme.p.hairline_strong : Theme.p.hairline

        // files dropped on the composer go with the next message (2026-10-29); while they are over it, the place
        // to let them go shows (dropZone, Д10.7)
        DropArea {
            id: dropHere
            property int coming: 0
            property var kinds: []  // the first two files' names: their kinds on the icons that fan out
            anchors.fill: parent
            onEntered: (drag) => {
                const urls = drag.hasUrls ? Array.from(drag.urls) : []
                dropHere.coming = urls.length
                dropHere.kinds = urls.slice(0, 2).map(u => String(u))
            }
            onDropped: (drop) => { if (drop.hasUrls) Chat.attachFiles(drop.urls) }
        }

        // the files and pictures going with the next message: a row each, as in the user's example (Design.md, Д10.7) -
        // a file's icon with its kind, its name (✓ once read), how far it is read and the seconds left, a line the
        // width of the row; not read - why, in red, and «прочитать снова»; too large - says so; under the rows how
        // many are still read and how much, then how many are ready and «Очистить»
        Column {
            id: attached
            objectName: "attachments"
            visible: Chat.attachments.length > 0
            x: 10
            y: 8
            width: parent.width - 20
            ListView {
                id: fileRows
                objectName: "attachmentRows"
                width: parent.width
                height: Math.min(contentHeight, 232)  // four rows and a half: more scroll
                interactive: contentHeight > height
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                model: Chat.attachedModel
                add: Transition {  // rows come in one after another
                    id: coming
                    SequentialAnimation {
                        PropertyAction { property: "opacity"; value: 0 }
                        PauseAnimation {
                            duration: Math.min(coming.ViewTransition.index - coming.ViewTransition.targetIndexes[0], 10)
                                      * Theme.move.stagger * 2
                        }
                        ParallelAnimation {
                            NumberAnimation { property: "opacity"; to: 1; duration: Theme.move.normal }
                            NumberAnimation {
                                property: "y"; from: coming.ViewTransition.destination.y + 8
                                duration: Theme.move.normal; easing.type: Easing.OutCubic
                            }
                        }
                    }
                }
                displaced: Transition {
                    NumberAnimation { property: "y"; duration: Theme.move.normal; easing.type: Easing.OutCubic }
                }
                delegate: Item {
                    id: row
                    required property int index
                    required property string name
                    required property string size
                    required property bool picture
                    required property string phase
                    required property string note
                    required property int percent
                    readonly property bool reading: phase === "reading"
                    readonly property bool failed: phase === "failed"
                    readonly property bool big: phase === "big"
                    readonly property bool ready: phase === "ready"
                    objectName: "attachment_" + index
                    width: ListView.view ? ListView.view.width : 0
                    height: reading || failed ? 58 : 46
                    Behavior on height { enabled: !Theme.still; NumberAnimation { duration: Theme.move.normal } }

                    FileIcon {
                        objectName: "attachmentIcon_" + row.index
                        x: Theme.gap.xs
                        anchors.verticalCenter: parent.verticalCenter
                        size: 30
                        name: row.name
                    }
                    Column {
                        x: 44
                        anchors.verticalCenter: parent.verticalCenter
                        width: buttons.x - x - Theme.gap.lg
                        spacing: Theme.gap.xxs
                        Row {
                            width: parent.width
                            spacing: Theme.gap.xs
                            Text {
                                text: row.name
                                textFormat: Text.PlainText
                                width: Math.min(implicitWidth, parent.width - 20)
                                elide: Text.ElideMiddle
                                color: Theme.p.text
                                font.family: Theme.uiFont
                                font.pixelSize: Theme.font.md
                            }
                            Icon {
                                objectName: "attachmentDone_" + row.index
                                name: "check"
                                size: 13
                                tint: Theme.p.text_soft
                                anchors.verticalCenter: parent.verticalCenter
                                opacity: row.ready ? 1 : 0
                                visible: opacity > 0
                                Behavior on opacity { NumberAnimation { duration: Theme.move.normal } }
                            }
                        }
                        Text {
                            objectName: "attachmentNote_" + row.index
                            width: parent.width
                            elide: Text.ElideRight
                            text: row.note || row.size
                            textFormat: Text.PlainText
                            color: row.failed || row.big ? Theme.p.error : Theme.p.faint
                            font.family: Theme.uiFont
                            font.pixelSize: Theme.font.sm
                        }
                        Item {  // how far it is read: a line the width of the row; read - it fades
                            objectName: "attachmentLine_" + row.index
                            width: parent.width
                            height: Theme.gap.xs
                            opacity: row.reading || row.failed ? 1 : 0
                            visible: opacity > 0
                            Behavior on opacity { NumberAnimation { duration: Theme.move.slow } }
                            Rectangle {
                                anchors.fill: parent
                                radius: height / 2
                                color: Theme.p.hairline_strong
                            }
                            Rectangle {
                                objectName: "attachmentFill_" + row.index
                                width: parent.width * (row.ready ? 1 : row.percent / 100)
                                height: parent.height
                                radius: height / 2
                                color: row.failed ? Theme.p.error : Theme.p.text
                                Behavior on width { NumberAnimation { duration: Theme.move.fast } }
                                Behavior on color { ColorAnimation { duration: Theme.move.normal } }
                            }
                        }
                    }
                    Row {
                        id: buttons
                        anchors.right: parent.right
                        anchors.verticalCenter: parent.verticalCenter
                        spacing: Theme.gap.xxs
                        IconButton {
                            focusPolicy: composer.keys
                            objectName: "retryAttachment_" + row.index
                            visible: row.failed
                            implicitWidth: 24
                            implicitHeight: 24
                            iconName: "refresh"
                            tip: qsTr("Прочитать снова")
                            onClicked: Chat.retryAttachment(row.index)
                        }
                        IconButton {
                            focusPolicy: composer.keys
                            objectName: "removeAttachment_" + row.index
                            implicitWidth: 24
                            implicitHeight: 24
                            iconName: "close"
                            tip: qsTr("Не отправлять этот файл")
                            onClicked: Chat.removeAttachment(row.index)
                        }
                    }
                    Rectangle {  // between two rows
                        visible: row.index < fileRows.count - 1
                        anchors.bottom: parent.bottom
                        width: parent.width
                        height: 1
                        color: Theme.p.hairline
                    }
                }
            }
            // how many are still read and how much of them; then how many are ready, «Очистить» the others
            Item {
                visible: Chat.attachSummary !== ""
                width: parent.width
                height: 30
                Rectangle {  // the line above it
                    width: parent.width
                    height: 1
                    color: Theme.p.hairline
                }
                Row {
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: Theme.gap.sm
                    Icon {
                        objectName: "attachTrouble"
                        name: "alert"
                        size: 14
                        tint: Theme.p.warn
                        visible: !Chat.attachments.some(a => a.phase === "reading")
                        anchors.verticalCenter: parent.verticalCenter
                    }
                    Text {
                        objectName: "attachSummary"
                        text: Chat.attachSummary
                        textFormat: Text.PlainText
                        color: Theme.p.text_soft
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.sm
                        anchors.verticalCenter: parent.verticalCenter
                    }
                }
                PlainButton {
                    focusPolicy: composer.keys
                    objectName: "clearUnsent"
                    kind: "quiet"
                    text: qsTr("Очистить")
                    visible: Chat.attachments.some(a => a.phase === "failed" || a.phase === "big")
                    anchors.right: parent.right
                    anchors.verticalCenter: parent.verticalCenter
                    onClicked: Chat.clearUnsent()
                    ToolTip.visible: hovered
                    ToolTip.delay: 600
                    ToolTip.text: qsTr("Убрать файлы, которые не отправятся")
                }
            }
            Text {
                visible: Chat.attachWarning !== ""
                width: parent.width
                wrapMode: Text.Wrap
                text: Chat.attachWarning
                textFormat: Text.PlainText
                color: Theme.p.warn
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.sm
            }
        }

        // files dragged over the composer (the user's example): the place to let them go over it - the dragged files'
        // icons, with their kinds, fan out from behind a card with an arrow up, «Отпустите — файлов: 4»; gone when
        // they leave or are let go. At rest the composer is as it was (the user's choice). Its edge is a window's - a
        // hairline, no frame in the accent (the user, 2026-12-10: «почему-то феолитовая контуры нужно как с другиеми
        // окнами»): the fan of files and the words say what it is
        Rectangle {
            id: dropZone
            objectName: "dropZone"
            anchors.fill: parent
            z: 2
            radius: card.radius
            color: Theme.p.card
            border.color: Theme.p.hairline_strong
            opacity: dropHere.containsDrag ? 1 : 0
            visible: opacity > 0
            Behavior on opacity { NumberAnimation { duration: Theme.move.fast } }
            Column {
                anchors.centerIn: parent
                spacing: Theme.gap.xs
                Item {  // the files fanned out behind the arrow
                    width: 120
                    height: 42
                    anchors.horizontalCenter: parent.horizontalCenter
                    readonly property bool fanned: dropHere.containsDrag && !Theme.still
                    Repeater {
                        model: 2
                        delegate: FileIcon {
                            required property int index
                            objectName: "dropCard_" + index
                            size: 34
                            name: dropHere.kinds.length > index ? dropHere.kinds[index] : ""
                            // its parent is gone a moment before it as the area closes (66.2)
                            x: parent ? (parent.width - width) / 2 + (parent.fanned ? (index ? 26 : -26) : 0) : 0
                            y: 4
                            transformOrigin: Item.Bottom
                            rotation: parent && parent.fanned ? (index ? 14 : -14) : 0
                            Behavior on rotation {
                                enabled: !Theme.still
                                SpringAnimation { spring: Theme.spring.soft.spring; damping: Theme.spring.soft.damping; epsilon: 0.05 }
                            }
                            Behavior on x {
                                enabled: !Theme.still
                                SpringAnimation { spring: Theme.spring.soft.spring; damping: Theme.spring.soft.damping; epsilon: 0.05 }
                            }
                        }
                    }
                    Rectangle {  // the arrow's card, before them: it lifts a little as they fan out
                        width: 32
                        height: 32
                        x: (parent.width - width) / 2
                        y: parent.fanned ? 0 : 4
                        Behavior on y { enabled: !Theme.still; NumberAnimation { duration: Theme.move.normal; easing.type: Easing.OutCubic } }
                        radius: Theme.radius.sm
                        color: Theme.p.card
                        border.color: Theme.p.hairline_strong
                        Icon {
                            name: "upload"
                            size: 16
                            tint: Theme.p.accent
                            anchors.centerIn: parent
                        }
                    }
                }
                Text {
                    objectName: "dropWords"
                    anchors.horizontalCenter: parent.horizontalCenter
                    text: dropHere.coming > 0 ? qsTr("Отпустите — файлов: %1").arg(dropHere.coming) : qsTr("Отпустите здесь")
                    textFormat: Text.PlainText
                    color: Theme.p.text
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                    font.weight: Font.DemiBold
                }
                Text {
                    anchors.horizontalCenter: parent.horizontalCenter
                    // a picture is made smaller as it goes: it may be heavier (problem 311)
                    // (71.7) a document goes to the hub by its path: it may be as heavy as a long scan
                    text: qsTr("Картинки до %1 МБ, PDF, Word, Excel и презентации до %3 МБ, текст и код — до %2 МБ")
                          .arg(Chat.pictureLimitMb).arg(Chat.attachLimitMb).arg(Chat.documentLimitMb)
                    textFormat: Text.PlainText
                    color: Theme.p.faint
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.xs
                }
            }
        }

        ScrollView {
            id: input
            x: 6
            y: attached.visible ? attached.y + attached.height + 2 : 6
            width: parent.width - 12
            height: Math.min(200, Math.max(40, area.implicitHeight))
            ScrollBar.vertical: ThinScrollBar {}
            TextArea {
                id: area
                objectName: "composerInput"
                wrapMode: TextArea.Wrap
                placeholderText: Goal.steering ? qsTr("Цель в работе: напишите уточнение — модель прочтёт его в начале следующего хода, не прерывая этот")
                                 : Chat.busyNow ? qsTr("Пока модель отвечает, можно набирать следующий вопрос…")
                                 : Chat.sendingNow ? qsTr("Сообщение отправляется…")
                                 // (Д16.1) «/» opens the requests and «/цель» (stage 94); a narrow input says it in one line
                                 : area.width >= 760 ? qsTr("Спросите что-нибудь…  @ — проект или файл, / — запрос или цель, Enter — отправить, Shift+Enter — новая строка")
                                 : qsTr("Спросите что-нибудь…  @ — файл, / — запрос")
                placeholderTextColor: Theme.p.faint
                color: Theme.p.text
                selectionColor: Theme.p.selection
                selectedTextColor: Theme.p.text
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.lg
                leftPadding: 10
                rightPadding: 10
                topPadding: 8
                bottomPadding: 8
                background: null
                // a keystroke changes the text and the cursor: one look at the draft after both, not one per change
                onTextChanged: {
                    mentionsLook.restart()
                    Chat.keepDraft(area.text)
                }
                onCursorPositionChanged: mentionsLook.restart()
                Timer { id: mentionsLook; interval: 0; onTriggered: Mentions.typed(area.text, area.cursorPosition) }
                onActiveFocusChanged: if (!activeFocus) Mentions.close()
                Keys.onPressed: (event) => {
                    if (event.matches(StandardKey.Paste) && Chat.pasteImage()) {  // a picture or files: attached
                        event.accepted = true
                        return
                    }
                    if (mentionMenu.visible) {  // the @-menu has the keys it needs
                        const count = Mentions.items.length
                        if (event.key === Qt.Key_Down || event.key === Qt.Key_Up) {
                            composer.mentionIndex = (composer.mentionIndex + (event.key === Qt.Key_Down ? 1 : count - 1)) % count
                            event.accepted = true
                            return
                        }
                        if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter || event.key === Qt.Key_Tab) {
                            composer.chooseMention(composer.mentionIndex, event.key === Qt.Key_Tab)
                            event.accepted = true
                            return
                        }
                        if (event.key === Qt.Key_Escape) {
                            Mentions.close()
                            event.accepted = true
                            return
                        }
                    }
                    if ((event.key === Qt.Key_Return || event.key === Qt.Key_Enter)
                            && !(event.modifiers & Qt.ShiftModifier)) {
                        event.accepted = true
                        // while the model answers Enter takes only words - an answer to its question, a word to
                        // the goal: with nothing typed it would be a press of the button, which is «Стоп» then (Ч28)
                        if (!Chat.busyNow || (area.text.trim() !== "" && (Chat.chatQuestion.id || Goal.steering)))
                            composer.submit()
                    }
                }
            }
        }

        Item {
            id: controls
            x: 10
            y: input.y + input.height + 4
            width: parent.width - 20
            height: Math.max(34, chips.height + 4)
            Flow {  // the chips wrap onto a second line when they do not fit beside the send button
                id: chips
                width: parent.width - sendRow.width - 12
                spacing: Theme.gap.sm
                anchors.verticalCenter: parent.verticalCenter
                Chip {
                    focusPolicy: composer.keys
                    id: modelChip
                    iconName: Chat.modelCloud ? "cloud" : "cpu"
                    text: Chat.modelName
                    onClicked: composer.modelMenuRequested(modelChip)
                }
                Chip {  // the rest of the chat's choices, on glass over the input
                    focusPolicy: composer.keys
                    id: paramsChip
                    objectName: "chatParams"
                    iconName: "sliders"
                    active: composer.paramsSet > 0
                    text: composer.paramsSet > 0 ? qsTr("Параметры · %1").arg(composer.paramsSet) : qsTr("Параметры")
                    onPressed: params.pressed()
                    onClicked: params.toggle()
                    ToolTip.visible: hovered && !params.visible
                    ToolTip.delay: 600
                    ToolTip.text: qsTr("Глубина, права модели, цель, проект, «Нарисовать»")
                }
            }
            Row {
                id: sendRow
                anchors.right: parent.right
                anchors.bottom: parent.bottom
                anchors.bottomMargin: 1
                spacing: Theme.gap.sm
                IconButton {
                    focusPolicy: composer.keys
                    objectName: "attachButton"
                    implicitWidth: 32
                    implicitHeight: 32
                    iconName: "clip"
                    tip: Theme.keys(qsTr("Приложить файлы или картинки — их можно и перетащить в поле, и вставить Ctrl+V"))
                    onClicked: fileDialog.open()
                }
                MicButton {  // (68.4) said, not typed: the words heard go where the cursor stands
                    focusPolicy: composer.keys
                    objectName: "micButton"
                    phase: Chat.dictation
                    busy: Chat.dictation === "hearing"  // «Распознаю…» with the dots of a wait
                    level: Chat.micLevel
                    tip: Chat.dictation === "recording" ? qsTr("Говорите… Нажмите ещё раз, когда закончите")
                         : Chat.dictation === "hearing" ? qsTr("Распознаю…")
                         : qsTr("Диктовка — нажмите и говорите; текст встанет туда, где курсор")
                    onClicked: Chat.dictate()
                }
                IconButton {  // (63.5) a file of a cloud by its share link, or any file by its address
                    focusPolicy: composer.keys
                    objectName: "attachLinkButton"
                    implicitWidth: 32
                    implicitHeight: 32
                    iconName: "link"
                    tip: qsTr("Приложить файл по ссылке — из облака или с сайта")
                    onClicked: attachLink.openUp()
                    LinkDialog { id: attachLink; objectName: "attachLink"; onTaken: (link) => Chat.attachLink(link) }
                }
                PlainButton {
                    focusPolicy: composer.keys
                    id: send
                    objectName: "sendButton"
                    // stops the answer - unless the model asked and the input holds the user's answer to it, or the
                    // goal works and the input holds a word for it
                    readonly property bool stops: Chat.busyNow && area.text.trim() === "" || Chat.busyNow
                                                  && !Chat.chatQuestion.id && !Goal.steering
                    width: 32
                    height: 32
                    kind: send.stops ? "danger" : "primary"
                    iconName: send.stops ? "stop" : "send"
                    // not while the message before is on its way to the hub: the next one waits in the input
                    enabled: send.stops || !Chat.sendingNow && (area.text.trim() !== "" || Chat.attachments.length > 0)
                    onClicked: composer.submit()
                    ToolTip.visible: hovered
                    ToolTip.delay: 600
                    ToolTip.text: send.stops ? qsTr("Остановить ответ") : Goal.steering ? qsTr("Передать уточнение цели (Enter)")
                                                                                  : qsTr("Отправить — Enter, новая строка — Shift+Enter")
                }
            }
        }
    }
}
