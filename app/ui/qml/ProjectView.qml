import QtQuick
import QtQuick.Controls.Basic

// The main area in projects mode: the project's overview (git: branch, changes, recent commits), or an open file
// with line numbers and, for a changed file, its diff.
Item {
    id: view
    signal addRequested()
    signal settingsRequested()
    signal cardEditRequested(string text, bool draft)
    signal exportRequested(Item anchor)

    // one copy each from Python per change: every `Projects.file.x` would convert the whole file (text and HTML)
    readonly property var file: Projects.file
    readonly property var git: Projects.git
    readonly property var links: Projects.links
    readonly property var outline: Projects.outline
    // the open file is in the editor (D47, 14.2): the viewer steps aside for it - (66.7) its tab, shown in this area
    // (`Editor` here is the area's own view of the window's editor, app/ui/editor.py EditorPlace)
    readonly property bool editing: Editor.editing && Editor.projectId === Projects.currentId
                                    && Editor.path === (file.path || "")
    // (66.7) where the shown tab's CodeEditor stands: the window has one per tab (Main.qml) and puts it here
    property alias editorHost: editorHost

    // «История файла» (stage 26.2): from the viewer's header, or for a deleted file from the overview
    function showHistory(path) {
        FileHistory.show(Projects.currentId, path)
        historySheet.open()
    }
    HistorySheet { id: historySheet }

    // a section of the overview on a card of its own (Д4.3)
    component Card: Rectangle {
        default property alias body: inner.data
        width: parent ? parent.width : 400
        height: inner.height + 36
        radius: Theme.radius.lg
        color: Theme.p.card
        border.color: Theme.p.hairline
        Column {
            id: inner
            x: 18
            y: 18
            width: parent.width - 36
        }
    }

    // the overview's less used actions (Design.md, Д4.3: eight marks without words stood in its head)
    MenuPopup {
        id: projectMore
        objectName: "projectMoreMenu"
        menuWidth: 320
        below: true
        items: (App.claudeCodeInstalled
                ? [{ id: "claude", name: qsTr("Claude Code в терминале"), icon: "agent",
                     note: qsTr("с инструментами хаба; проекту нужно разрешение на облако") }] : [])
               .concat([{ id: "folder", icon: "external",
                          name: Qt.platform.os === "osx" ? qsTr("Открыть в Finder") : qsTr("Открыть в проводнике") },
                        { id: "path", icon: "copy", name: qsTr("Копировать путь") },
                        { id: "refresh", icon: "refresh", name: qsTr("Обновить"),
                          note: Qt.platform.os === "osx" ? Theme.keys("Ctrl+R") : "F5" },  // a Mac's F5: a media key
                        { id: "remove", icon: "trash", name: qsTr("Убрать из списка"), note: qsTr("папка останется") }])
        onChosen: (id) => {
            if (id === "claude") Terminals.newClaudeCode()
            else if (id === "folder") Projects.openFolder("")
            else if (id === "path") Projects.copyPath("")
            else if (id === "refresh") Projects.refresh()
            else if (id === "remove") Projects.askRemoveProject(Projects.currentId)
        }
    }

    // ---------- no project ----------

    Column {
        visible: Projects.currentId === ""
        anchors.centerIn: parent
        width: Math.min(420, parent.width - 48)
        spacing: Theme.gap.xl
        Icon { anchors.horizontalCenter: parent.horizontalCenter; name: "folder"; size: 36; tint: Theme.p.faint }
        Text {
            width: parent.width
            horizontalAlignment: Text.AlignHCenter
            text: qsTr("Нет открытого проекта")
            color: Theme.p.text
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.xl
            font.weight: Font.DemiBold
        }
        Text {
            width: parent.width
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.Wrap
            lineHeight: 1.3
            text: qsTr("Добавьте папку с кодом: её файлы, git и изменения будут видны здесь. Папка не меняется — хаб только читает её.")
            color: Theme.p.muted
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.md
        }
        PlainButton {
            anchors.horizontalCenter: parent.horizontalCenter
            kind: "primary"
            iconName: "folder-plus"
            text: qsTr("Добавить проект…")
            onClicked: view.addRequested()
        }
    }

    // ---------- the overview ----------

    Flickable {
        id: overview
        objectName: "projectOverview"
        visible: Projects.currentId !== "" && !view.file.path
        anchors.fill: parent
        contentHeight: page.height + 56
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        flickDeceleration: 4000
        ScrollBar.vertical: ThinScrollBar {}

        Column {
            id: page
            // wide enough for two columns of cards (Д4.3), else one as before
            readonly property bool wide: overview.width - 48 >= 900
            x: (overview.width - width) / 2
            y: 28
            width: wide ? Math.min(1240, overview.width - 48) : Math.min(860, overview.width - 48)
            spacing: Theme.gap.xl4

            Item {
                id: head
                objectName: "projectHead"
                width: parent.width
                // (Д16.1) a narrow area - one of two side by side: the three buttons under the title, not beside it.
                // Beside it they left the title 136 px; the path's room went below zero and the badge out to the left
                readonly property bool stacked: width - actions.implicitWidth - 16 < 300
                height: titleColumn.height + (stacked ? actions.height + Theme.gap.md : 0)
                Column {
                    id: titleColumn
                    width: head.stacked ? parent.width : parent.width - actions.width - 16
                    spacing: Theme.gap.xs
                    Text {
                        objectName: "projectTitle"
                        width: parent.width
                        // (Д16.1) several areas: the area's own head names the project - here it stood a third time
                        visible: Panes.count < 2
                        text: Projects.currentName
                        elide: Text.ElideRight
                        color: Theme.p.text
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.xl3
                        font.weight: Font.Light  // a large heading: Inter's light face (Д1.6)
                    }
                    Text {
                        width: parent.width
                        visible: text !== ""
                        text: Projects.currentDescription
                        elide: Text.ElideRight
                        color: Theme.p.text_soft
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.md
                    }
                    Flow {
                        objectName: "projectPathRow"
                        width: parent.width
                        spacing: Theme.gap.md
                        Text {
                            // the path whole if it fits; the badge goes under it when both do not fit in one line,
                            // and only a path longer than the line gives way (in the middle) - Д16.1
                            width: Math.min(implicitWidth, parent.width)
                            height: cloudBadge.height
                            verticalAlignment: Text.AlignVCenter
                            text: Projects.currentPath
                            elide: Text.ElideMiddle
                            color: Theme.p.faint
                            font.family: Theme.monoFont
                            font.pixelSize: Theme.font.sm
                        }
                        Rectangle {
                            id: cloudBadge
                            objectName: "cloudBadge"
                            width: badge.implicitWidth + 14
                            height: 20
                            radius: height / 2
                            color: "transparent"
                            border.color: Projects.currentCloud ? Theme.p.accent : Theme.p.hairline_strong
                            Text {
                                id: badge
                                anchors.centerIn: parent
                                text: Projects.currentCloud ? qsTr("облачные модели — можно") : qsTr("только локальные модели")
                                color: Projects.currentCloud ? Theme.p.accent : Theme.p.muted
                                font.family: Theme.uiFont
                                font.pixelSize: Theme.font.xs
                            }
                        }
                    }
                }
                // the three used most - with their words; the rest in «Ещё» (Д4.3)
                Row {
                    id: actions
                    objectName: "projectActions"
                    x: head.stacked ? -8 : parent.width - width  // under the title: its first word under the title's
                    y: head.stacked ? titleColumn.height + Theme.gap.md : 0
                    spacing: Theme.gap.sm
                    PlainButton {
                        objectName: "projectNewChat"
                        kind: "quiet"
                        iconName: "chat"
                        text: qsTr("Чат")
                        onClicked: App.newChatAbout(Projects.currentId)
                        ToolTip.visible: hovered
                        ToolTip.delay: 500
                        ToolTip.text: qsTr("Новый чат об этом проекте")
                    }
                    PlainButton {
                        objectName: "projectTerminals"
                        kind: "quiet"
                        iconName: "terminal"
                        text: qsTr("Терминал")
                        onClicked: Terminals.setPanelOpen(!Terminals.panelOpen)
                        ToolTip.visible: hovered
                        ToolTip.delay: 500
                        ToolTip.text: Theme.keys(Terminals.panelOpen ? qsTr("Скрыть терминалы (Ctrl+J)") : qsTr("Терминалы проекта (Ctrl+J)"))
                    }
                    PlainButton {
                        objectName: "projectSettings"
                        kind: "quiet"
                        iconName: "sliders"
                        text: qsTr("Настройки")
                        onClicked: view.settingsRequested()
                        ToolTip.visible: hovered
                        ToolTip.delay: 500
                        ToolTip.text: qsTr("Настройки проекта: описание, облачные модели")
                    }
                    IconButton {
                        id: projectMoreButton
                        objectName: "projectMore"
                        iconName: "dots"
                        tip: qsTr("Ещё")
                        onClicked: { projectMore.anchor = projectMoreButton; projectMore.open() }
                    }
                }
            }

            Rectangle {
                visible: Projects.currentMissing
                width: parent.width
                height: 40
                radius: Theme.radius.md
                color: "transparent"
                border.color: Theme.p.error_line
                Text {
                    x: 14
                    anchors.verticalCenter: parent.verticalCenter
                    text: qsTr("Папки проекта нет на месте — её переместили или удалили.")
                    color: Theme.p.error
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                }
            }

            // git at a glance
            Rectangle {
                objectName: "projectGit"
                width: parent.width
                height: Math.max(52, gitLines.height + 24)  // the hint under it in two lines in a narrow area (Д16.1)
                radius: Theme.radius.lg
                color: Theme.p.card
                border.color: Theme.p.hairline
                Icon {
                    x: 16
                    anchors.verticalCenter: parent.verticalCenter
                    name: "branch"
                    size: 18
                    tint: view.git.repo ? Theme.p.accent : Theme.p.faint
                }
                Column {
                    id: gitLines
                    x: 46
                    width: parent.width - 62
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: Theme.gap.xxs
                    Text {
                        width: parent.width
                        text: view.git.repo === undefined ? qsTr("Читаю git…") : view.git.summary
                        leftPadding: gitDots.room
                        WaitDots { id: gitDots; visible: view.git.repo === undefined }
                        elide: Text.ElideRight
                        color: Theme.p.text
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.lg
                    }
                    Text {
                        width: parent.width
                        visible: view.git.repo === false
                        text: qsTr("Дерево без служебных папок (node_modules, .venv, кэши); с git — по .gitignore.")
                        wrapMode: Text.Wrap
                        color: Theme.p.faint
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.sm
                    }
                }
            }

            // the sections on cards (Design.md, Д4.3: six sections stood one long column): what models know about
            // the project on the left, what goes on in it on the right; one under the other in a narrow overview
            Flow {
                id: cards
                objectName: "projectCards"
                width: parent.width
                spacing: Theme.gap.xl2
                readonly property real side: page.wide ? (width - spacing) / 2 : width
                Column {
                    id: aboutSide
                    objectName: "projectAbout"
                    width: cards.side
                    spacing: Theme.gap.xl2
                    Card {
                        // the project's card (D24): what models learn about the project first
                        Column {
                            id: cardBox
                            objectName: "projectCard"
                            width: parent.width
                            spacing: Theme.gap.md
                            property bool expanded: false
                            readonly property var card: Projects.card

                            Item {
                                width: parent.width
                                height: 24
                                Text {
                                    anchors.verticalCenter: parent.verticalCenter
                                    text: cardBox.card.confirmed ? qsTr("Карточка проекта · версия %1").arg(cardBox.card.version) : qsTr("Карточка проекта")
                                    color: Theme.p.faint
                                    font.family: Theme.uiFont
                                    font.pixelSize: Theme.font.sm
                                    font.weight: Font.DemiBold
                                }
                                Row {
                                    anchors.right: parent.right
                                    anchors.verticalCenter: parent.verticalCenter
                                    spacing: Theme.gap.xxs
                                    visible: cardBox.card.state === "confirmed"
                                    IconButton {
                                        iconName: "edit"
                                        tip: qsTr("Изменить карточку")
                                        onClicked: view.cardEditRequested(cardBox.card.text, false)
                                    }
                                    IconButton {
                                        iconName: "sparkle"
                                        tip: qsTr("Новый черновик от модели «%1»").arg(cardBox.card.writer)
                                        onClicked: Projects.draftCard()
                                    }
                                    IconButton {
                                        id: exportButton
                                        objectName: "cardExport"
                                        iconName: "external"
                                        tip: qsTr("В проект: записать карточку в CLAUDE.md, AGENTS.md или .clinerules")
                                        onClicked: view.exportRequested(exportButton)
                                    }
                                }
                            }

                            Text {
                                visible: cardBox.card.state === "none"
                                width: parent.width
                                wrapMode: Text.Wrap
                                lineHeight: 1.3
                                text: qsTr("Карточки нет. Модель составит черновик по README, зависимостям, дереву папок и истории git — вы проверите и подтвердите. Подтверждённая карточка — первое, что модели узнают о проекте.")
                                color: Theme.p.muted
                                font.family: Theme.uiFont
                                font.pixelSize: Theme.font.md
                            }
                            PlainButton {
                                visible: cardBox.card.state === "none"
                                maxWidth: parent.width
                                iconName: "sparkle"
                                // the model by a dash: its own name may have brackets - «(Kimi-VL A3B (stand))», Д16.1
                                text: cardBox.card.writer ? qsTr("Составить черновик — %1").arg(cardBox.card.writer) : qsTr("Составить черновик")
                                onClicked: Projects.draftCard()
                            }
                            Row {  // the model writes the card: the lamp and the quill (Д5.2; the line breathed)
                                width: parent.width
                                spacing: Theme.gap.md
                                visible: cardBox.card.state === "drafting"
                                Scene {
                                    objectName: "draftingScene"
                                    drawing: "lamp"
                                    running: parent.visible
                                    size: 18
                                    anchors.verticalCenter: parent.verticalCenter
                                }
                                Text {
                                    id: drafting
                                    width: parent.width - 18 - parent.spacing
                                    elide: Text.ElideRight
                                    text: qsTr("Модель «%1» составляет черновик…").arg(cardBox.card.writer)
                                    color: Theme.p.muted
                                    font.family: Theme.uiFont
                                    font.pixelSize: Theme.font.md
                                    anchors.verticalCenter: parent.verticalCenter
                                }
                            }
                            Rectangle {
                                visible: cardBox.card.state === "draft"
                                width: parent.width
                                height: 48
                                radius: Theme.radius.lg
                                color: "transparent"
                                border.color: Theme.p.accent
                                Text {
                                    x: 14
                                    width: Math.max(0, Math.min(implicitWidth, parent.width * 0.5))
                                    elide: Text.ElideRight
                                    anchors.verticalCenter: parent.verticalCenter
                                    text: qsTr("Черновик от «%1» готов — проверьте и подтвердите").arg(cardBox.card.draftModel)
                                    color: Theme.p.text
                                    font.family: Theme.uiFont
                                    font.pixelSize: Theme.font.md
                                }
                                Row {
                                    anchors.right: parent.right
                                    anchors.rightMargin: 8
                                    anchors.verticalCenter: parent.verticalCenter
                                    spacing: Theme.gap.sm
                                    PlainButton {
                                        kind: "primary"
                                        text: qsTr("Открыть черновик")
                                        onClicked: view.cardEditRequested(cardBox.card.draft, true)
                                    }
                                    PlainButton { text: qsTr("Выбросить"); onClicked: Projects.dropCardDraft() }
                                }
                            }
                            Text {
                                visible: cardBox.card.missing.length > 0
                                width: parent.width
                                wrapMode: Text.Wrap
                                text: qsTr("Карточка устарела: в ней есть то, чего уже нет в проекте — %1").arg(cardBox.card.missing.join(", "))
                                color: Theme.p.warn
                                font.family: Theme.uiFont
                                font.pixelSize: Theme.font.sm
                            }
                            // the project moved on since the card was confirmed (D24): offer an update of what changed
                            Item {
                                objectName: "cardStale"
                                visible: cardBox.card.state === "confirmed" && cardBox.card.changes !== ""
                                width: parent.width
                                height: visible ? Math.max(staleText.height, updateButton.height) : 0
                                Text {
                                    id: staleText
                                    width: parent.width - updateButton.width - 12
                                    anchors.verticalCenter: parent.verticalCenter
                                    wrapMode: Text.Wrap
                                    text: qsTr("%1 — карточка могла устареть.").arg(cardBox.card.changes)
                                    color: Theme.p.warn
                                    font.family: Theme.uiFont
                                    font.pixelSize: Theme.font.sm
                                }
                                PlainButton {
                                    id: updateButton
                                    anchors.right: parent.right
                                    anchors.verticalCenter: parent.verticalCenter
                                    implicitHeight: 28
                                    iconName: "sparkle"
                                    text: qsTr("Обновить карточку")
                                    onClicked: Projects.updateCard()
                                    ToolTip.visible: hovered
                                    ToolTip.delay: 600
                                    ToolTip.text: qsTr("Модель «%1» поправит только разделы, которых касаются изменения; вы проверите").arg(cardBox.card.writer)
                                }
                            }
                            Item {
                                visible: cardBox.card.confirmed && cardBox.card.state !== "draft"
                                width: parent.width
                                height: cardBox.expanded ? cardText.height : Math.min(cardText.height, 200)
                                clip: true
                                Column {
                                    id: cardText
                                    width: parent.width
                                    spacing: Theme.gap.lg
                                    Repeater {
                                        model: cardBox.card.segments
                                        delegate: Loader {
                                            required property var modelData
                                            width: cardText.width
                                            sourceComponent: modelData.kind === "code" ? cardCode : cardProse
                                            onLoaded: item.info = Qt.binding(() => modelData)
                                        }
                                    }
                                }
                            }
                            Component { id: cardProse; Prose { width: parent ? parent.width : 0 } }
                            Component { id: cardCode; CodeBlock { width: parent ? parent.width : 0 } }
                            PlainButton {
                                visible: cardBox.card.confirmed && cardBox.card.state !== "draft" && cardText.height > 200
                                text: cardBox.expanded ? qsTr("Свернуть") : qsTr("Показать полностью")
                                onClicked: cardBox.expanded = !cardBox.expanded
                            }
                        }
                    }
                    Card {
                        // notes for models (D22 L4): facts and decisions a model should always know
                        Column {
                            objectName: "projectNotes"
                            width: parent.width
                            spacing: Theme.gap.xs
                            Text {
                                bottomPadding: 2
                                text: qsTr("Заметки для моделей")
                                color: Theme.p.faint
                                font.family: Theme.uiFont
                                font.pixelSize: Theme.font.sm
                                font.weight: Font.DemiBold
                            }
                            Repeater {
                                model: Projects.notes
                                delegate: Item {
                                    id: note
                                    required property var modelData
                                    width: parent ? parent.width : 0
                                    height: Math.max(30, noteText.implicitHeight + 10)
                                    HoverHandler { id: noteHover }
                                    Rectangle { anchors.fill: parent; radius: Theme.radius.md; color: noteHover.hovered ? Theme.p.item_hover : "transparent" }
                                    Text {
                                        id: noteText
                                        x: 10
                                        width: parent.width - 50
                                        anchors.verticalCenter: parent.verticalCenter
                                        text: "• " + note.modelData.text
                                        wrapMode: Text.Wrap
                                        color: Theme.p.text_soft
                                        font.family: Theme.uiFont
                                        font.pixelSize: Theme.font.md
                                    }
                                    IconButton {
                                        visible: noteHover.hovered
                                        anchors.right: parent.right
                                        anchors.rightMargin: 4
                                        anchors.verticalCenter: parent.verticalCenter
                                        implicitWidth: 26
                                        implicitHeight: 26
                                        iconName: "trash"
                                        tip: qsTr("Удалить заметку")
                                        onClicked: Projects.deleteNote(note.modelData.id)
                                    }
                                }
                            }
                            Field {
                                id: newNote
                                objectName: "newNote"
                                width: parent.width
                                placeholderText: qsTr("Добавить заметку: например, «деплой только из main» — Enter")
                                onAccepted: { Projects.addNote(text); text = "" }
                            }
                        }
                    }
                    Card {
                        visible: Projects.fileChanges.length > 0 || Projects.rules.length > 0
                        // what models wrote here, each undoable, and the project's "always" answers (stage 5, D17)
                        Column {
                            objectName: "projectWrites"
                            width: parent.width
                            spacing: Theme.gap.xs
                            Text {
                                bottomPadding: 2
                                text: qsTr("Правки моделей")
                                color: Theme.p.faint
                                font.family: Theme.uiFont
                                font.pixelSize: Theme.font.sm
                                font.weight: Font.DemiBold
                            }
                            Repeater {
                                model: Projects.fileChanges.slice(0, 10)
                                delegate: Item {
                                    id: write
                                    required property var modelData
                                    width: parent ? parent.width : 0
                                    height: 40
                                    HoverHandler { id: writeHover }
                                    Rectangle { anchors.fill: parent; radius: Theme.radius.md; color: writeHover.hovered ? Theme.p.item_hover : "transparent" }
                                    Icon { x: 10; anchors.verticalCenter: parent.verticalCenter; name: "edit"; size: 15
                                           tint: write.modelData.reverted ? Theme.p.faint : Theme.p.text_soft }
                                    Column {
                                        x: 34
                                        width: parent.width - x - 110
                                        anchors.verticalCenter: parent.verticalCenter
                                        Text {
                                            width: parent.width
                                            text: write.modelData.reverted ? qsTr("%1 — откачена").arg(write.modelData.path) : write.modelData.path
                                            elide: Text.ElideMiddle
                                            color: write.modelData.reverted ? Theme.p.faint : Theme.p.text
                                            font.family: Theme.uiFont
                                            font.pixelSize: Theme.font.md
                                        }
                                        Text {
                                            width: parent.width
                                            text: write.modelData.note
                                            elide: Text.ElideRight
                                            color: Theme.p.faint
                                            font.family: Theme.uiFont
                                            font.pixelSize: Theme.font.sm
                                        }
                                    }
                                    PlainButton {
                                        visible: writeHover.hovered && !write.modelData.reverted
                                        anchors.right: parent.right
                                        anchors.rightMargin: 4
                                        anchors.verticalCenter: parent.verticalCenter
                                        implicitHeight: 28
                                        text: qsTr("Откатить")
                                        onClicked: Projects.revertChange(write.modelData.id)
                                    }
                                }
                            }
                            Repeater {
                                model: Projects.rules
                                delegate: Item {
                                    id: rule
                                    required property var modelData
                                    width: parent ? parent.width : 0
                                    height: 30
                                    HoverHandler { id: ruleHover }
                                    Text {
                                        x: 10
                                        width: parent.width - 50
                                        anchors.verticalCenter: parent.verticalCenter
                                        text: qsTr("Без вопроса в этом проекте: %1").arg(rule.modelData.text)
                                        elide: Text.ElideRight
                                        color: Theme.p.muted
                                        font.family: Theme.uiFont
                                        font.pixelSize: Theme.font.md
                                    }
                                    IconButton {
                                        visible: ruleHover.hovered
                                        anchors.right: parent.right
                                        anchors.rightMargin: 4
                                        anchors.verticalCenter: parent.verticalCenter
                                        implicitWidth: 26
                                        implicitHeight: 26
                                        iconName: "trash"
                                        tip: qsTr("Снова спрашивать")
                                        onClicked: Projects.removeRule(rule.modelData.id)
                                    }
                                }
                            }
                        }
                    }
                    Card {
                        // links with other projects (D25): confirmed ones, and what the hub found evidence for
                        Column {
                            id: linksBox
                            objectName: "projectLinks"
                            width: parent.width
                            spacing: Theme.gap.xs
                            Item {
                                width: parent.width
                                height: 24
                                Text {
                                    anchors.verticalCenter: parent.verticalCenter
                                    text: qsTr("Связи с другими проектами")
                                    color: Theme.p.faint
                                    font.family: Theme.uiFont
                                    font.pixelSize: Theme.font.sm
                                    font.weight: Font.DemiBold
                                }
                                PlainButton {
                                    objectName: "scanLinks"
                                    anchors.right: parent.right
                                    anchors.verticalCenter: parent.verticalCenter
                                    implicitHeight: 26
                                    iconName: "search"
                                    enabled: !view.links.scanning
                                    text: view.links.scanning ? qsTr("Ищу…") : qsTr("Найти связи")
                                    busy: view.links.scanning
                                    busyKind: "wave"
                                    onClicked: Projects.scanLinks()
                                    ToolTip.visible: hovered
                                    ToolTip.delay: 600
                                    ToolTip.text: qsTr("Пути к папкам других проектов в файлах зависимостей, имена их пакетов, порты, которые они слушают")
                                }
                            }
                            Text {
                                visible: view.links.confirmed.length === 0 && view.links.proposed.length === 0
                                width: parent.width
                                wrapMode: Text.Wrap
                                text: qsTr("Связей нет. Хаб поищет улики — зависимости, пути, порты — и предложит, а вы подтвердите.")
                                color: Theme.p.faint
                                font.family: Theme.uiFont
                                font.pixelSize: Theme.font.sm
                            }
                            Repeater {
                                model: view.links.confirmed
                                delegate: Item {
                                    id: link
                                    required property var modelData
                                    width: parent ? parent.width : 0
                                    height: 30
                                    HoverHandler { id: linkHover }
                                    Rectangle { anchors.fill: parent; radius: Theme.radius.md; color: linkHover.hovered ? Theme.p.item_hover : "transparent" }
                                    Text {
                                        x: 10
                                        width: parent.width - 50
                                        anchors.verticalCenter: parent.verticalCenter
                                        text: link.modelData.arrow + " " + link.modelData.other + " · " + link.modelData.kind
                                              + (link.modelData.description ? " · " + link.modelData.description : "")
                                        elide: Text.ElideRight
                                        color: Theme.p.text_soft
                                        font.family: Theme.uiFont
                                        font.pixelSize: Theme.font.md
                                    }
                                    IconButton {
                                        visible: linkHover.hovered
                                        anchors.right: parent.right
                                        anchors.rightMargin: 4
                                        anchors.verticalCenter: parent.verticalCenter
                                        implicitWidth: 26
                                        implicitHeight: 26
                                        iconName: "trash"
                                        tip: qsTr("Удалить связь")
                                        onClicked: Projects.deleteLink(link.modelData.id)
                                    }
                                }
                            }
                            Repeater {
                                model: view.links.proposed
                                delegate: Rectangle {
                                    id: proposal
                                    required property var modelData
                                    width: parent ? parent.width : 0
                                    height: proposalColumn.height + 20
                                    radius: Theme.radius.lg
                                    color: "transparent"
                                    border.color: Theme.p.hairline_strong
                                    Column {
                                        id: proposalColumn
                                        x: 12
                                        y: 10
                                        width: parent.width - 24
                                        spacing: Theme.gap.sm
                                        Text {
                                            width: parent.width
                                            wrapMode: Text.Wrap
                                            text: qsTr("Похоже на связь: %1").arg(proposal.modelData.title)
                                            color: Theme.p.text
                                            font.family: Theme.uiFont
                                            font.pixelSize: Theme.font.md
                                            font.weight: Font.DemiBold
                                        }
                                        Repeater {
                                            model: proposal.modelData.evidence
                                            delegate: Text {
                                                required property string modelData
                                                width: proposalColumn.width
                                                wrapMode: Text.Wrap
                                                text: "• " + modelData
                                                color: Theme.p.muted
                                                font.family: Theme.uiFont
                                                font.pixelSize: Theme.font.sm
                                            }
                                        }
                                        Row {
                                            spacing: Theme.gap.sm
                                            Field {
                                                id: linkNote
                                                width: Math.min(360, proposalColumn.width - 220)
                                                implicitHeight: 30
                                                placeholderText: qsTr("Описание, например: REST /api, порт 8000")
                                            }
                                            PlainButton {
                                                kind: "primary"
                                                implicitHeight: 30
                                                text: qsTr("Подтвердить")
                                                onClicked: Projects.confirmLink(proposal.modelData.id, linkNote.text)
                                            }
                                            PlainButton {
                                                implicitHeight: 30
                                                text: qsTr("Не связаны")
                                                onClicked: Projects.rejectLink(proposal.modelData.id)
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
                Column {
                    id: nowSide
                    objectName: "projectNow"
                    width: cards.side
                    spacing: Theme.gap.xl2
                    Card {
                        visible: Projects.processes.length > 0
                        // what runs in the project's folder (the hub scans every few seconds)
                        Column {
                            objectName: "projectProcesses"
                            width: parent.width
                            spacing: Theme.gap.xxs
                            Text {
                                bottomPadding: 6
                                text: qsTr("Процессы · %1").arg(Projects.processesSummary)
                                color: Theme.p.faint
                                font.family: Theme.uiFont
                                font.pixelSize: Theme.font.sm
                                font.weight: Font.DemiBold
                            }
                            Repeater {
                                model: Projects.processes
                                delegate: Item {
                                    id: proc
                                    required property var modelData
                                    width: parent ? parent.width : 0
                                    height: 34
                                    HoverHandler { id: procHover }
                                    Rectangle { anchors.fill: parent; radius: Theme.radius.md; color: procHover.hovered ? Theme.p.item_hover : "transparent" }
                                    Icon {
                                        id: procIcon
                                        x: 10 + proc.modelData.depth * 16
                                        anchors.verticalCenter: parent.verticalCenter
                                        name: proc.modelData.hub ? "layers" : "cpu"
                                        size: 14
                                        tint: proc.modelData.ports.length ? Theme.p.accent : Theme.p.faint
                                    }
                                    Text {
                                        id: procName
                                        objectName: "procName"
                                        x: procIcon.x + 22
                                        width: Math.max(0, Math.min(implicitWidth, ports.x - x - 12))
                                        elide: Text.ElideRight
                                        anchors.verticalCenter: parent.verticalCenter
                                        text: proc.modelData.name
                                        color: Theme.p.text
                                        font.family: Theme.uiFont
                                        font.pixelSize: Theme.font.md
                                    }
                                    Text {
                                        x: procName.x + procName.width + 8
                                        width: Math.max(0, ports.x - x - 12)
                                        anchors.verticalCenter: parent.verticalCenter
                                        text: proc.modelData.args
                                        elide: Text.ElideRight
                                        color: Theme.p.faint
                                        font.family: Theme.monoFont
                                        font.pixelSize: Theme.font.sm
                                    }
                                    Row {
                                        id: ports
                                        objectName: "procPorts"
                                        anchors.right: stats.left
                                        anchors.rightMargin: 12
                                        anchors.verticalCenter: parent.verticalCenter
                                        spacing: Theme.gap.xs
                                        Repeater {
                                            model: proc.modelData.ports
                                            delegate: AbstractButton {
                                                id: port
                                                required property int modelData
                                                implicitWidth: portText.implicitWidth + 12
                                                implicitHeight: 20
                                                hoverEnabled: true
                                                onClicked: Projects.openPort(modelData)
                                                background: ButtonGlass { hovered: port.hovered; down: port.down }
                                                contentItem: Text {
                                                    id: portText
                                                    text: ":" + port.modelData
                                                    color: Theme.p.accent
                                                    horizontalAlignment: Text.AlignHCenter
                                                    verticalAlignment: Text.AlignVCenter
                                                    font.family: Theme.monoFont
                                                    font.pixelSize: Theme.font.xs
                                                }
                                                ToolTip.visible: hovered
                                                ToolTip.delay: 600
                                                ToolTip.text: qsTr("Открыть http://localhost:%1").arg(modelData)
                                            }
                                        }
                                    }
                                    Text {
                                        id: stats
                                        anchors.right: stopButton.left
                                        anchors.rightMargin: 8
                                        anchors.verticalCenter: parent.verticalCenter
                                        text: [proc.modelData.cpu, proc.modelData.memory, proc.modelData.age].filter(s => !!s).join(" · ")
                                        color: Theme.p.muted
                                        font.family: Theme.uiFont
                                        font.pixelSize: Theme.font.sm
                                    }
                                    IconButton {
                                        id: stopButton
                                        anchors.right: parent.right
                                        anchors.rightMargin: 2
                                        anchors.verticalCenter: parent.verticalCenter
                                        // the hub itself, and what it runs under (ВО95): the hub would refuse to end them
                                        opacity: proc.modelData.hub || proc.modelData.holds_hub ? 0 : 1
                                        enabled: !proc.modelData.hub && !proc.modelData.holds_hub
                                        iconName: "power"
                                        hoverTint: Theme.p.error
                                        tip: qsTr("Завершить (вместе с дочерними)")
                                        onClicked: Projects.askStopProcess(proc.modelData.pid)
                                    }
                                    ToolTip.visible: procHover.hovered && !stopButton.hovered
                                    ToolTip.delay: 900
                                    ToolTip.text: (proc.modelData.hub ? qsTr("Это сам хаб AFO\n")
                                                   : proc.modelData.holds_hub ? qsTr("AFO работает под этим процессом\n") : "")
                                                  + "PID " + proc.modelData.pid
                                                  + (proc.modelData.folder ? qsTr(" · папка %1").arg(proc.modelData.folder) : "")
                                                  + "\n" + proc.modelData.cmdline
                                }
                            }
                        }
                    }
                    Card {
                        visible: !!view.git.changes && view.git.changes.length > 0
                        // changed files
                        Column {
                            width: parent.width
                            spacing: Theme.gap.xxs
                            Text {
                                bottomPadding: 6
                                text: qsTr("Изменения")
                                color: Theme.p.faint
                                font.family: Theme.uiFont
                                font.pixelSize: Theme.font.sm
                                font.weight: Font.DemiBold
                            }
                            Repeater {
                                model: view.git.changes || []
                                delegate: AbstractButton {
                                    id: change
                                    required property var modelData
                                    width: parent ? parent.width : 0
                                    height: 32
                                    hoverEnabled: true
                                    onClicked: Projects.openFile(modelData.path, true)
                                    background: Rectangle { radius: Theme.radius.md; color: change.hovered ? Theme.p.item_hover : "transparent" }
                                    contentItem: Item {
                                        GitMark {
                                            id: changeMark
                                            x: 10
                                            width: 14
                                            anchors.verticalCenter: parent.verticalCenter
                                            mark: change.modelData.mark
                                        }
                                        Text {
                                            id: changeName
                                            x: 32
                                            width: Math.max(0, Math.min(implicitWidth, parent.width * 0.5))
                                            elide: Text.ElideRight
                                            anchors.verticalCenter: parent.verticalCenter
                                            text: change.modelData.name
                                            color: Theme.p.text
                                            font.family: Theme.uiFont
                                            font.pixelSize: Theme.font.md
                                            font.strikeout: change.modelData.deleted
                                        }
                                        Text {
                                            x: changeName.x + changeName.width + 10
                                            width: Math.max(0, parent.width - x - 110)
                                            anchors.verticalCenter: parent.verticalCenter
                                            text: change.modelData.folder
                                            elide: Text.ElideMiddle
                                            color: Theme.p.faint
                                            font.family: Theme.uiFont
                                            font.pixelSize: Theme.font.sm
                                        }
                                        Text {
                                            anchors.right: parent.right
                                            anchors.rightMargin: 10
                                            anchors.verticalCenter: parent.verticalCenter
                                            text: change.modelData.label
                                            color: changeMark.colour
                                            font.family: Theme.uiFont
                                            font.pixelSize: Theme.font.sm
                                        }
                                    }
                                }
                            }
                            // (91.3) «Проверить изменения»: a model reads the changes - notes at their lines, a commit
                            // message to copy; nothing is written to git from here
                            Flow {
                                objectName: "reviewBar"
                                width: parent.width
                                topPadding: 8
                                spacing: Theme.gap.sm
                                PlainButton {
                                    objectName: "reviewStart"
                                    iconName: Projects.review.running ? "stop" : "check"
                                    text: Projects.review.running ? qsTr("Стоп") : qsTr("Проверить изменения")
                                    onClicked: Projects.review.running ? Projects.stopReview()
                                                                       : Projects.startReview(reviewStaged.checked)
                                }
                                Tick {
                                    id: reviewStaged
                                    objectName: "reviewStaged"
                                    text: qsTr("Только подготовленные к коммиту")
                                    onSwitched: (on) => checked = on
                                }
                                Text {
                                    visible: Projects.review.running
                                    height: 32
                                    verticalAlignment: Text.AlignVCenter
                                    text: qsTr("Проверено файлов: %1 из %2").arg(Projects.review.done).arg(Projects.review.total)
                                    color: Theme.p.faint
                                    font.family: Theme.uiFont
                                    font.pixelSize: Theme.font.sm
                                }
                            }
                            Text {
                                visible: Projects.review.error !== ""
                                width: parent.width
                                wrapMode: Text.Wrap
                                text: Projects.review.error
                                color: Theme.p.error
                                font.family: Theme.uiFont
                                font.pixelSize: Theme.font.sm
                            }
                            Column {
                                objectName: "reviewResult"
                                visible: Projects.review.has && !Projects.review.running
                                width: parent.width
                                spacing: Theme.gap.xs
                                Text {
                                    width: parent.width
                                    wrapMode: Text.Wrap
                                    text: qsTr("Проверено файлов: %1 из %2").arg(Projects.review.checked).arg(Projects.review.all)
                                          + (Projects.review.model ? " · " + Projects.review.model : "")
                                          + (Projects.review.notes.length === 0 ? "\n" + qsTr("Замечаний нет — по мнению модели") : "")
                                    color: Theme.p.faint
                                    font.family: Theme.uiFont
                                    font.pixelSize: Theme.font.sm
                                }
                                Repeater {
                                    model: Projects.review.notes
                                    delegate: AbstractButton {
                                        id: noteRow
                                        required property var modelData
                                        objectName: "reviewNote"
                                        width: parent ? parent.width : 0
                                        height: noteText.implicitHeight + 10
                                        hoverEnabled: true
                                        onClicked: Projects.openNote(modelData.path, modelData.line)
                                        background: Rectangle { radius: Theme.radius.md; color: noteRow.hovered ? Theme.p.item_hover : "transparent" }
                                        contentItem: Text {
                                            id: noteText
                                            leftPadding: 10
                                            rightPadding: 10
                                            wrapMode: Text.Wrap
                                            textFormat: Text.PlainText
                                            text: (noteRow.modelData.kind === "error" ? "● " : "○ ") + noteRow.modelData.where
                                                  + " — " + noteRow.modelData.text
                                            color: noteRow.modelData.kind === "error" ? Theme.p.error : Theme.p.text
                                            font.family: Theme.uiFont
                                            font.pixelSize: Theme.font.sm
                                        }
                                    }
                                }
                                Repeater {
                                    model: Projects.review.left
                                    delegate: Text {
                                        required property var modelData
                                        width: parent ? parent.width : 0
                                        leftPadding: 10
                                        wrapMode: Text.Wrap
                                        textFormat: Text.PlainText
                                        text: qsTr("Не проверено: %1 — %2").arg(modelData.path).arg(modelData.why)
                                        color: Theme.p.faint
                                        font.family: Theme.uiFont
                                        font.pixelSize: Theme.font.sm
                                    }
                                }
                                Text {
                                    visible: Projects.review.subject !== ""
                                    topPadding: 6
                                    text: qsTr("Текст коммита")
                                    color: Theme.p.faint
                                    font.family: Theme.uiFont
                                    font.pixelSize: Theme.font.sm
                                    font.weight: Font.DemiBold
                                }
                                TextEdit {
                                    objectName: "reviewCommit"
                                    visible: Projects.review.subject !== ""
                                    width: parent.width
                                    readOnly: true
                                    selectByMouse: true
                                    wrapMode: TextEdit.Wrap
                                    textFormat: TextEdit.PlainText
                                    text: Projects.review.subject + (Projects.review.body ? "\n\n" + Projects.review.body : "")
                                    color: Theme.p.text
                                    selectionColor: Theme.p.selection
                                    selectedTextColor: Theme.p.text
                                    font.family: Theme.monoFont
                                    font.pixelSize: Theme.font.sm
                                }
                                Flow {
                                    width: parent.width
                                    spacing: Theme.gap.sm
                                    PlainButton {
                                        objectName: "reviewCopy"
                                        visible: Projects.review.subject !== ""
                                        iconName: "file"
                                        text: qsTr("Копировать")
                                        onClicked: Projects.copyCommit()
                                    }
                                    PlainButton {
                                        objectName: "reviewDiscuss"
                                        iconName: "agent"
                                        text: qsTr("Обсудить в чате")
                                        onClicked: Projects.discussReview()
                                    }
                                }
                            }
                        }
                    }
                    Card {
                        visible: Feed.recent.length > 0
                        // what happened here lately (from the event log)
                        Column {
                            objectName: "projectRecent"
                            width: parent.width
                            spacing: Theme.gap.xxs
                            Text {
                                bottomPadding: 6
                                text: qsTr("Недавно")
                                color: Theme.p.faint
                                font.family: Theme.uiFont
                                font.pixelSize: Theme.font.sm
                                font.weight: Font.DemiBold
                            }
                            Repeater {
                                model: Feed.recent
                                delegate: Item {
                                    id: recentRow
                                    required property var modelData
                                    width: parent ? parent.width : 0
                                    height: 28
                                    Icon {
                                        x: 8
                                        anchors.verticalCenter: parent.verticalCenter
                                        name: recentRow.modelData.icon
                                        size: 14
                                        tint: recentRow.modelData.level === "error" ? Theme.p.error : Theme.p.faint
                                    }
                                    Text {
                                        x: 30
                                        width: parent.width - x - recentTime.width - 20
                                        anchors.verticalCenter: parent.verticalCenter
                                        text: recentRow.modelData.title
                                        elide: Text.ElideRight
                                        color: Theme.p.text_soft
                                        font.family: Theme.uiFont
                                        font.pixelSize: Theme.font.md
                                    }
                                    Text {
                                        id: recentTime
                                        anchors.right: parent.right
                                        anchors.rightMargin: 10
                                        anchors.verticalCenter: parent.verticalCenter
                                        text: recentRow.modelData.time
                                        color: Theme.p.faint
                                        font.family: Theme.uiFont
                                        font.pixelSize: Theme.font.sm
                                    }
                                }
                            }
                        }
                    }
                    Card {
                        visible: !!view.git.log && view.git.log.length > 0
                        // recent commits
                        Column {
                            width: parent.width
                            spacing: Theme.gap.xxs
                            Text {
                                bottomPadding: 6
                                text: qsTr("Последние коммиты")
                                color: Theme.p.faint
                                font.family: Theme.uiFont
                                font.pixelSize: Theme.font.sm
                                font.weight: Font.DemiBold
                            }
                            Repeater {
                                model: view.git.log || []
                                delegate: Item {
                                    id: commit
                                    required property var modelData
                                    width: parent ? parent.width : 0
                                    height: 30
                                    Icon { x: 8; anchors.verticalCenter: parent.verticalCenter; name: "commit"; size: 14; tint: Theme.p.faint }
                                    Text {
                                        id: sha
                                        x: 30
                                        anchors.verticalCenter: parent.verticalCenter
                                        text: commit.modelData.sha
                                        color: Theme.p.muted
                                        font.family: Theme.monoFont
                                        font.pixelSize: Theme.font.sm
                                    }
                                    Text {
                                        x: sha.x + 72
                                        width: parent.width - x - who.width - 20
                                        anchors.verticalCenter: parent.verticalCenter
                                        text: commit.modelData.subject
                                        elide: Text.ElideRight
                                        color: Theme.p.text_soft
                                        font.family: Theme.uiFont
                                        font.pixelSize: Theme.font.md
                                    }
                                    Text {
                                        id: who
                                        anchors.right: parent.right
                                        anchors.rightMargin: 10
                                        anchors.verticalCenter: parent.verticalCenter
                                        text: commit.modelData.author + " · " + commit.modelData.when
                                        color: Theme.p.faint
                                        font.family: Theme.uiFont
                                        font.pixelSize: Theme.font.sm
                                    }
                                }
                            }
                        }
                    }
                    Card {
                        visible: Projects.deletedFiles.length > 0
                        // files gone from the disk whose versions the hub keeps (stage 26): a click opens the file's history
                        Column {
                            objectName: "projectDeleted"
                            width: parent.width
                            spacing: Theme.gap.xxs
                            Text {
                                bottomPadding: 6
                                text: qsTr("Удалённые файлы")
                                color: Theme.p.faint
                                font.family: Theme.uiFont
                                font.pixelSize: Theme.font.sm
                                font.weight: Font.DemiBold
                            }
                            Repeater {
                                model: Projects.deletedFiles
                                delegate: AbstractButton {
                                    id: gone
                                    objectName: "deletedFile"
                                    required property var modelData
                                    width: parent ? parent.width : 0
                                    height: 32
                                    hoverEnabled: true
                                    onClicked: view.showHistory(modelData.path)
                                    ToolTip.visible: hovered
                                    ToolTip.delay: 700
                                    ToolTip.text: qsTr("История файла: его версии, вернуть любую")
                                    background: Rectangle { radius: Theme.radius.md; color: gone.hovered ? Theme.p.item_hover : "transparent" }
                                    contentItem: Item {
                                        Icon {
                                            x: 10
                                            anchors.verticalCenter: parent.verticalCenter
                                            name: "trash"
                                            size: 14
                                            tint: Theme.p.faint
                                        }
                                        Text {
                                            id: goneName
                                            x: 32
                                            width: Math.max(0, Math.min(implicitWidth, parent.width * 0.5))
                                            elide: Text.ElideRight
                                            anchors.verticalCenter: parent.verticalCenter
                                            text: gone.modelData.name
                                            color: Theme.p.text
                                            font.family: Theme.uiFont
                                            font.pixelSize: Theme.font.md
                                            font.strikeout: true
                                        }
                                        Text {
                                            x: goneName.x + goneName.width + 10
                                            width: Math.max(0, parent.width - x - 150)
                                            anchors.verticalCenter: parent.verticalCenter
                                            text: gone.modelData.folder
                                            elide: Text.ElideMiddle
                                            color: Theme.p.faint
                                            font.family: Theme.uiFont
                                            font.pixelSize: Theme.font.sm
                                        }
                                        Text {
                                            anchors.right: parent.right
                                            anchors.rightMargin: 10
                                            anchors.verticalCenter: parent.verticalCenter
                                            text: gone.modelData.when
                                            color: Theme.p.faint
                                            font.family: Theme.uiFont
                                            font.pixelSize: Theme.font.sm
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    // ---------- an open file ----------

    Item {
        id: fileView
        objectName: "projectFile"
        visible: Projects.currentId !== "" && !!view.file.path
        anchors.fill: parent

        // the editor's tabs (D47, 14.4): the files open for editing, a dot on those with unsaved edits - (66.7) of
        // this project: the editor holds the tabs of every project shown
        Rectangle {
            id: tabBar
            objectName: "editorTabs"
            readonly property int own: { tabList.count; return Editor.countOf(Projects.currentId) }
            width: parent.width
            height: own > 0 ? 32 : 0
            visible: own > 0
            color: Theme.p.panel
            Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Theme.p.hairline }
            ListView {
                id: tabList
                anchors.fill: parent
                orientation: ListView.Horizontal
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                model: Editor.tabs
                delegate: Rectangle {
                    id: tabItem
                    required property string key
                    required property string projectId
                    required property string path
                    required property string name
                    required property string folder
                    required property bool dirty
                    required property bool restored
                    readonly property bool shown: view.editing && Editor.active === key
                    objectName: "editorTab"
                    visible: projectId === Projects.currentId
                    width: visible ? tabRow.implicitWidth + 20 : 0
                    height: tabList.height
                    color: shown ? Theme.p.code_bg : tabMouse.containsMouse ? Theme.p.item_hover : "transparent"
                    Rectangle { visible: tabItem.shown; width: parent.width; height: 2; color: Theme.p.accent }
                    Rectangle { anchors.right: parent.right; width: 1; height: parent.height; color: Theme.p.hairline }
                    MouseArea {
                        id: tabMouse
                        anchors.fill: parent
                        hoverEnabled: true
                        acceptedButtons: Qt.LeftButton | Qt.MiddleButton
                        onClicked: (mouse) => {
                            if (mouse.button === Qt.MiddleButton) Projects.closeTab(tabItem.key)
                            else Projects.openFile(tabItem.path, false)
                        }
                        ToolTip.visible: containsMouse && tabItem.folder !== ""
                        ToolTip.delay: 800
                        ToolTip.text: tabItem.folder + "/" + tabItem.name
                    }
                    Row {
                        id: tabRow
                        x: 10
                        anchors.verticalCenter: parent.verticalCenter
                        spacing: Theme.gap.sm
                        Text {
                            anchors.verticalCenter: parent.verticalCenter
                            width: Math.max(0, Math.min(implicitWidth, 200))
                            elide: Text.ElideRight
                            text: tabItem.name
                            color: tabItem.shown ? Theme.p.text : Theme.p.muted
                            font.family: Theme.uiFont
                            font.pixelSize: Theme.font.sm
                            font.italic: tabItem.restored
                        }
                        Text {
                            anchors.verticalCenter: parent.verticalCenter
                            visible: tabItem.restored
                            text: qsTr("восстановлено")
                            color: Theme.p.warn
                            font.family: Theme.uiFont
                            font.pixelSize: Theme.font.xs
                        }
                        Item {  // the dot while there are unsaved edits; its × under the mouse
                            width: 16
                            height: 16
                            anchors.verticalCenter: parent.verticalCenter
                            Rectangle {
                                anchors.centerIn: parent
                                visible: tabItem.dirty && !tabMouse.containsMouse && !tabClose.hovered
                                width: 8
                                height: 8
                                radius: height / 2
                                color: Theme.p.accent
                            }
                            IconButton {
                                id: tabClose
                                objectName: "closeTab"
                                anchors.fill: parent
                                visible: !tabItem.dirty || tabMouse.containsMouse || hovered
                                iconName: "close"
                                tip: qsTr("Закрыть вкладку")
                                onClicked: Projects.closeTab(tabItem.key)
                            }
                        }
                    }
                }
            }
        }

        Rectangle {
            id: fileHead
            objectName: "fileHead"
            // the file's name before the marks: those not all know are «Ещё»'s rows in every width (Д4.3, З19: the
            // name was squeezed to «src….py» beside seven marks; Д4.3б, З37: six stood without words in a wide one)
            y: tabBar.height
            width: parent.width
            height: 44
            color: Theme.p.code_head
            MenuPopup {
                id: fileMore
                objectName: "fileMoreMenu"
                menuWidth: 300
                below: true
                // what has no mark all know (Design.md, Д4.3б: six marks stood on the head without words) - with
                // words, in every width; «Копировать» keeps its mark on the head
                items: [
                    !view.file.binary ? { id: "history", icon: "history", name: qsTr("История файла") } : null,
                    !!view.file.outline && !view.file.diffMode && !view.file.missing
                        ? { id: "outline", icon: "outline", name: qsTr("Структура файла") } : null,
                    !view.file.binary && !view.file.missing && Chat.currentId !== ""
                        ? { id: "pin", icon: "pin", name: qsTr("Закрепить в контексте чата") } : null,
                    !view.file.missing ? { id: "code", icon: "code", name: qsTr("Открыть в VS Code") } : null,
                    { id: "folder", icon: "external",
                      name: Qt.platform.os === "osx" ? qsTr("Показать в Finder") : qsTr("Показать в проводнике") }
                ].filter(item => item !== null)
                onChosen: (id) => {
                    if (id === "history") view.showHistory(view.file.path)
                    else if (id === "outline") { Projects.loadOutline(); outlinePopup.open() }
                    else if (id === "pin") Chat.pinFile(Projects.currentId, view.file.path)
                    else if (id === "code") Projects.openInCode(view.editing ? Editor.line : (view.file.gotoLine || 1))
                    else if (id === "folder") Projects.openFolder(view.file.path)
                }
            }
            Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Theme.p.hairline }
            IconButton {
                id: back
                x: 8
                anchors.verticalCenter: parent.verticalCenter
                iconName: "back"
                tip: qsTr("К обзору проекта (вкладки остаются)")
                onClicked: Projects.closeView()
            }
            Column {
                x: back.x + back.width + 6
                width: Math.max(0, fileButtons.x - x - 12)
                anchors.verticalCenter: parent.verticalCenter
                spacing: Theme.gap.hair
                Text {
                    width: parent.width
                    textFormat: Text.StyledText
                    text: (view.file.folder ? "<font color='" + Theme.p.faint + "'>" + view.file.folder + "/</font>" : "")
                          + (view.file.name || "") + (view.editing && Editor.dirty ? "  <font color='" + Theme.p.accent
                          + "'>" + qsTr("● не сохранено") + "</font>" : "")
                          + (view.editing && Editor.restored ? "  <font color='" + Theme.p.warn
                          + "'>" + qsTr("восстановлено после сбоя") + "</font>" : "")
                    elide: Text.ElideMiddle
                    color: Theme.p.text
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                    font.weight: Font.DemiBold
                }
                Text {
                    width: parent.width
                    text: view.file.missing ? qsTr("удалён с диска")
                          : [view.file.sizeText, view.file.encoding, view.file.eol, view.file.lang,
                             view.file.truncated ? qsTr("показаны первые 2 МБ") : "",
                             view.file.linesText].filter(s => !!s).join(" · ")
                    elide: Text.ElideRight
                    color: Theme.p.faint
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.xs
                }
                Text {  // bidi or zero-width characters: the code may read differently from what it does (D46)
                    objectName: "fileHidden"
                    width: parent.width
                    visible: !!view.file.hidden && !view.file.missing
                    text: view.file.hidden || ""
                    elide: Text.ElideRight
                    color: Theme.p.error
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.xs
                }
            }
            Row {
                id: fileButtons
                anchors.right: parent.right
                anchors.rightMargin: 8
                anchors.verticalCenter: parent.verticalCenter
                spacing: Theme.gap.sm
                PlainButton {
                    objectName: "editFile"
                    visible: !view.editing && !view.file.diffMode && !view.file.binary && !view.file.missing
                    enabled: !view.file.editBlock && !Editor.busy
                    anchors.verticalCenter: parent.verticalCenter
                    iconName: "edit"
                    text: qsTr("Править")
                    ToolTip.visible: hovered && !!view.file.editBlock
                    ToolTip.text: view.file.editBlock || ""
                    onClicked: Editor.open(Projects.currentId, view.file.path)
                }
                PlainButton {
                    objectName: "saveFile"
                    visible: view.editing
                    enabled: Editor.dirty && !Editor.busy
                    anchors.verticalCenter: parent.verticalCenter
                    kind: "primary"
                    iconName: "check"
                    text: Editor.busy ? qsTr("Сохраняю…") : qsTr("Сохранить")
                    busy: Editor.busy
                    onClicked: Editor.save()  // the shown tab's, its text checked first (editor.py save)
                }
                PlainButton {
                    objectName: "doneEditing"
                    visible: view.editing
                    anchors.verticalCenter: parent.verticalCenter
                    text: qsTr("Готово")
                    onClicked: Editor.stop()
                }
                Segmented {
                    visible: !!view.file.hasDiff && !view.editing
                    anchors.verticalCenter: parent.verticalCenter
                    options: [{ id: "file", name: qsTr("Файл") }, { id: "diff", name: qsTr("Изменения") }]
                    value: view.file.diffMode ? "diff" : "file"
                    onPicked: (id) => Projects.showDiff(id === "diff")
                }
                IconButton {  // a mark all know (Д4.3б); the rest are «⋯»'s rows, with words
                    objectName: "copyFile"
                    visible: !view.file.binary && !view.file.diffMode && !view.file.missing
                    anchors.verticalCenter: parent.verticalCenter
                    iconName: "copy"
                    tip: qsTr("Копировать содержимое")
                    onClicked: Projects.copyFile()
                }
                IconButton {
                    id: fileMoreButton
                    objectName: "fileMore"
                    anchors.verticalCenter: parent.verticalCenter
                    iconName: "dots"
                    tip: qsTr("Ещё")
                    onClicked: { fileMore.anchor = fileMoreButton; fileMore.open() }
                }
                IconButton {
                    anchors.verticalCenter: parent.verticalCenter
                    iconName: "close"
                    tip: qsTr("Закрыть файл")
                    onClicked: Projects.closeFile()
                }
            }
        }

        // the file's definitions from the symbol index (D26); a click shows the line
        Popup {
            id: outlinePopup
            objectName: "outlinePopup"
            focus: true  // (Ч45)
            parent: Overlay.overlay
            property real room: 520  // down to the window's bottom edge, set on opening
            width: 380
            height: Math.min(room, 520, Math.max(outlineList.contentHeight, 40) + 44)
            onAboutToShow: {
                // under «⋯», its right edges in line (a binding to mapToItem would not follow the layout)
                const at = fileMoreButton.mapToItem(Overlay.overlay, fileMoreButton.width, fileMoreButton.height)
                x = Math.max(8, at.x - width)
                y = at.y + 6
                room = Math.max(120, Overlay.overlay.height - y - 8)
            }
            padding: 6
            closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
            background: Rectangle {
                radius: Theme.radius.lg
                color: Theme.p.popup
                border.color: Theme.p.hairline_strong
                SoftShadow {}
            }
            contentItem: Item {
                Text {
                    id: outlineHead
                    x: 8
                    width: parent.width - 16
                    height: 28
                    verticalAlignment: Text.AlignVCenter
                    leftPadding: outlineDots.room
                    WaitDots { id: outlineDots; visible: view.outline.state === "loading" && view.outline.rows.length === 0 }
                    text: view.outline.state === "loading" && view.outline.rows.length === 0 ? qsTr("Читаю…")
                          : view.outline.state === "failed" ? qsTr("Структуру получить не удалось")
                          : view.outline.rows.length === 0 ? qsTr("Определений нет")
                          : qsTr("Структура · %1").arg(view.outline.rows.length)
                    color: Theme.p.faint
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                    font.weight: Font.DemiBold
                }
                ListView {
                    id: outlineList
                    objectName: "outlineList"
                    y: outlineHead.height + 4
                    width: parent.width
                    height: parent.height - y
                    clip: true
                    model: view.outline.rows
                    boundsBehavior: Flickable.StopAtBounds
                    ScrollBar.vertical: ThinScrollBar {}
                    delegate: AbstractButton {
                        id: entry
                        required property var modelData
                        width: outlineList.width
                        height: 28
                        hoverEnabled: true
                        onClicked: { Projects.openFileAt(view.file.path, modelData.line); outlinePopup.close() }
                        ToolTip.visible: hovered
                        ToolTip.delay: 700
                        ToolTip.text: modelData.tip
                        background: Rectangle { radius: Theme.radius.md; color: entry.hovered ? Theme.p.item_hover : "transparent" }
                        contentItem: Item {
                            SymbolBadge {
                                id: entryBadge
                                x: 6 + entry.modelData.depth * 16
                                anchors.verticalCenter: parent.verticalCenter
                                badge: entry.modelData.badge
                            }
                            Text {
                                x: entryBadge.x + entryBadge.width + 8
                                width: parent.width - x - 48
                                anchors.verticalCenter: parent.verticalCenter
                                text: entry.modelData.name
                                elide: Text.ElideRight
                                color: Theme.p.text
                                font.family: Theme.monoFont
                                font.pixelSize: Theme.font.sm
                            }
                            Text {
                                anchors.right: parent.right
                                anchors.rightMargin: 8
                                anchors.verticalCenter: parent.verticalCenter
                                text: entry.modelData.line
                                color: Theme.p.faint
                                font.family: Theme.monoFont
                                font.pixelSize: Theme.font.xs
                            }
                        }
                    }
                }
            }
        }

        // the disk and the editor disagree (D47, 14.2): another program, a model or a command changed the file
        Rectangle {
            id: conflictBar
            objectName: "conflictBar"
            y: fileHead.y + fileHead.height
            width: parent.width
            height: visible ? 40 : 0
            visible: view.editing && !!Editor.conflict.reason
            color: Theme.p.card
            Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Theme.p.hairline }
            Icon {
                x: 14
                anchors.verticalCenter: parent.verticalCenter
                name: "refresh"
                size: 14
                tint: Theme.p.warn
            }
            Text {
                x: 36
                width: Math.max(0, conflictButtons.x - x - 12)
                anchors.verticalCenter: parent.verticalCenter
                text: (Editor.conflict.message || "") + (Editor.dirty ? qsTr(" У вас есть несохранённые правки.") : "")
                elide: Text.ElideRight
                color: Theme.p.text
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.sm
            }
            Row {
                id: conflictButtons
                anchors.right: parent.right
                anchors.rightMargin: 8
                anchors.verticalCenter: parent.verticalCenter
                spacing: Theme.gap.sm
                PlainButton {
                    objectName: "takeDisk"
                    visible: Editor.conflict.reason === "changed"
                    text: qsTr("Взять с диска")
                    onClicked: Editor.takeDisk()
                }
                PlainButton {
                    objectName: "compareDisk"
                    text: qsTr("Сравнить")
                    onClicked: { Editor.compare(); compareSheet.open() }
                }
                PlainButton {
                    objectName: "keepMine"
                    kind: "primary"
                    text: Editor.conflict.reason === "gone" ? qsTr("Создать заново") : qsTr("Оставить мой")
                    onClicked: Editor.keepMine()
                }
            }
        }

        // a CodeEditor per tab (14.4) keeps its document and its undo history while another shows - (66.7) the
        // window's, one each (Main.qml): the one this area's tab has stands here
        Item {
            id: editorHost
            objectName: "editorHost"
            y: fileHead.y + fileHead.height + conflictBar.height
            width: fileView.width
            height: fileView.height - y - editorStatus.height
            visible: view.editing
        }

        // the editor's bottom line: where the cursor is, encoding, line ends, indentation
        Rectangle {
            id: editorStatus
            objectName: "editorStatus"
            anchors.bottom: parent.bottom
            width: parent.width
            height: view.editing ? 24 : 0
            visible: view.editing
            color: Theme.p.code_head
            Rectangle { width: parent.width; height: 1; color: Theme.p.hairline }
            Text {  // the model's grey text (14.6): on or off, a pause - and its menu
                id: ghostStatus
                objectName: "ghostStatus"
                anchors.right: parent.right
                anchors.rightMargin: 12
                anchors.verticalCenter: parent.verticalCenter
                width: Math.min(implicitWidth, parent.width / 2)
                elide: Text.ElideRight
                leftPadding: ghostDots.room
                WaitDots { id: ghostDots }
                text: Ghost.state !== "" ? Ghost.state
                      : Ghost.everywhere && Ghost.inProject(Projects.currentId) ? qsTr("Дописывание: вкл ▾") : qsTr("Дописывание: выкл ▾")
                color: Ghost.paused !== "" ? Theme.p.warn : Theme.p.faint
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.xs
                MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: ghostMenu.openAt(ghostStatus) }
            }
            MenuPopup {
                id: ghostMenu
                objectName: "ghostMenu"
                menuWidth: 340
                wrapNotes: true
                items: [
                    { id: "project", name: qsTr("Дописывание в этом проекте"), icon: "sparkle",
                      selected: Ghost.inProject(Projects.currentId) },
                    { id: "everywhere", name: qsTr("Дописывание везде"), icon: "sparkle", selected: Ghost.everywhere }
                ].concat(Ghost.paused === "not_loaded" ? [{ id: "load", name: qsTr("Загрузить модель дописывания"), icon: "cpu",
                         note: qsTr("Может выгрузить модель чата из видеокарты, если обе не помещаются рядом") }] : [])
                 .concat(Ghost.paused === "no_fill" ? [{ id: "roles", name: qsTr("Выбрать другую модель дописывания"),
                         icon: "sliders", note: qsTr("Настройки моделей → роль «Дописывание кода»") }] : [])  // (Н4)
                onChosen: (id) => id === "project" ? Ghost.setInProject(Projects.currentId, !Ghost.inProject(Projects.currentId))
                                 : id === "everywhere" ? Ghost.setEverywhere(!Ghost.everywhere)
                                 : id === "roles" ? Ghost.chooseModel() : Ghost.load()
                function openAt(item) { anchor = item; open() }
            }
            Text {
                objectName: "editorStatusText"
                x: 12
                anchors.verticalCenter: parent.verticalCenter
                width: ghostStatus.x - 24
                text: [Editor.position, Editor.status].filter(s => !!s).join("  ·  ")
                      + (Editor.hidden ? "  ·  ⚠ " + Editor.hidden : "")
                elide: Text.ElideRight
                color: Editor.hidden ? Theme.p.error : Theme.p.faint
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.xs
            }
        }

        Popup {
            id: compareSheet
            objectName: "compareSheet"
            focus: true  // (Ч45)
            parent: Overlay.overlay
            anchors.centerIn: parent
            width: Math.min(900, (parent ? parent.width : 900) - 48)
            height: Math.min(640, (parent ? parent.height : 640) - 48)
            modal: true
            padding: 0
            closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
            background: Rectangle {
                radius: Theme.radius.xl
                color: Theme.p.popup
                border.color: Theme.p.hairline_strong
                SoftShadow {}
            }
            contentItem: Item {
                Text {
                    x: 16
                    height: 40
                    verticalAlignment: Text.AlignVCenter
                    text: Editor.compareView.empty ? qsTr("Различий нет: на диске то же, что у вас")
                          : qsTr("Что изменит сохранение: на диске → у вас")
                    color: Theme.p.text
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                    font.weight: Font.DemiBold
                }
                IconButton {  // a sheet this size has its «×», as the others do: only Esc or a click beside closed it (Д16.5)
                    objectName: "compareClose"
                    anchors.right: parent.right
                    anchors.rightMargin: 8
                    y: 6
                    iconName: "close"
                    tip: qsTr("Закрыть (Esc)")
                    onClicked: compareSheet.close()
                }
                CodeView {
                    y: 40
                    width: parent.width
                    height: parent.height - y
                    source: Editor.compareView
                    reader: "compare-" + Chat.number  // (66.7) each area's viewers their own colours
                    showNumbers: false
                }
            }
        }

        CodeView {
            id: code
            objectName: "codeView"
            y: fileHead.y + fileHead.height
            width: parent.width
            height: parent.height - fileHead.y - fileHead.height
            visible: !view.editing && (!!view.file.diffMode || (!view.file.binary && !view.file.missing))
            // (66.7) its colours by a name of its own: two areas' viewers by one name took each other's document
            reader: "file-" + Chat.number
            source: Projects.fileShown
            showNumbers: !view.file.diffMode
            noteLines: view.file.diffMode ? [] : Projects.noteLines  // (91.3) the check's notes at their lines
            gotoLine: view.file.gotoLine || 0
            gotoOffset: view.file.gotoOffset === undefined ? -1 : view.file.gotoOffset
            gotoSeq: view.file.gotoSeq || 0
        }

        Text {
            visible: view.file.diffMode ? !!view.file.diffEmpty : (!!view.file.binary || !!view.file.missing)
            anchors.centerIn: code
            width: Math.min(420, parent.width - 48)
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.Wrap
            text: view.file.diffMode ? qsTr("Изменений нет: файл совпадает с последним коммитом (или изменения уже в индексе).")
                  : view.file.missing ? (view.file.hasDiff ? qsTr("Файла больше нет на диске. Его удаление — во вкладке «Изменения».") : qsTr("Файла больше нет на диске."))
                  : qsTr("Двоичный файл (%1) — не показывается.").arg(view.file.sizeText || "")
            color: Theme.p.muted
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.md
        }
    }
}
