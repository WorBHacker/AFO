import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// The window (D36): its own title bar, chats or projects on the left, the conversation and the composer (or the
// project: its overview or a file). No status bar (Design.md, Д3.1): its readings are said once each - the machine and
// the hub at the bottom of the navigator, what goes on in the title bar's capsule.
// Drawn by the CPU through Qt Quick's software scene graph (D3).
Window {
    id: root
    width: 1280
    height: 820
    minimumWidth: 900
    minimumHeight: 560
    visible: !StartHidden  // started in the tray (43.1): the window comes when asked
    title: "AFO"
    // with the desktop under the side panel (Design.md, Д15.1; a Mac's trial of its own glass, Д8.4) the window is
    // see-through under the panel's shape: the system draws what lies behind it blurred; everything else covers it
    color: Theme.systemGlass ? "transparent" : Theme.p.window
    // a Mac (Design.md, Д8.2, З28): AppKit's title with its traffic lights, the content under it - its height and
    // the lights' place are app/ui/mac_window.py's; Windows: no frame, the window's own buttons and edges
    readonly property bool mac: Qt.platform.os === "osx"
    flags: mac ? Qt.Window | Qt.ExpandedClientAreaHint | Qt.NoTitleBarBackgroundHint : Qt.Window | Qt.FramelessWindowHint

    readonly property bool maximized: visibility === Window.Maximized

    // the cross hides the window in the tray (43.2): AFO, its hub and agents go on; «Выход» in the tray closes it for
    // good. Unsaved edits in the editor's tabs (D47, 14.4): asked before the window goes; it goes once they are decided
    onClosing: (close) => {
        if (App.hidesOnClose) {
            close.accepted = false
            root.hide()
            return
        }
        if (!Editor.mayClose()) close.accepted = false
    }
    Connections {
        target: Editor
        function onCloseWindow() { root.close() }
    }

    onWidthChanged: regrow.restart()
    onHeightChanged: regrow.restart()

    // what the window shows under its popups: the ground, the navigator, the work. Drawn by graphics, the popups' live
    // glass blurs it (Design.md, Д7.2, LiveGlass.qml) - this and not the whole window, whose popups' layer would look
    // at itself
    Item {
        id: content
        objectName: "windowContent"
        anchors.fill: parent

        // the ground (Design.md, Д1.2): plum with soft spots, one picture for the theme and the window's size
        // (ground.py); a resize stretches the last one and asks for a new one once it is over. The title bar, the
        // margins round the side panel and its glass show it; the work area covers it. With the desktop under the
        // side panel (Д15.1) it is drawn through GroundAround: everywhere but under the panel's own shape
        Image {
            id: ground
            objectName: "ground"
            anchors.fill: parent
            visible: !Theme.systemGlass
            property size madeFor
            // painted for the window's points, named in the address: Qt asks a provider for `sourceSize` times the
            // screen's pixels to a point, and the ground's top spots are a count of the picture's pixels deep
            // (ground.TOP_DEPTH) - on a Mac's screen, two pixels to a point, the light along the top edge was half
            // as deep as at 100 %, and the work area's corners below, cut from the ground painted for the points,
            // were another tone than the ground round them (found 2026-12-11)
            source: madeFor.width > 0 ? "image://ground/" + (Theme.dark ? "dark" : "light") + "/" + madeFor.width
                                        + "/" + madeFor.height : ""
            cache: false
            smooth: true
            Component.onCompleted: madeFor = Qt.size(root.width, root.height)
            Timer {
                id: regrow
                interval: 300
                onTriggered: ground.madeFor = Qt.size(root.width, root.height)
            }
        }
        Loader {
            active: Theme.systemGlass
            anchors.fill: parent
            sourceComponent: GroundAround {
                picture: ground
                hole: sidebar
            }
        }

        // the side panel floats over the ground, a margin in from the window's edges (Design.md, Д14, the user's
        // choice 2026-12-10): drawn by graphics, liquid glass over the ground - as the menus and the input; on
        // Windows 11 over the desktop - the window is empty under it (Д15.1, Glass.qml)
        Sidebar {
            id: sidebar
            objectName: "sidebar"
            readonly property real margin: Theme.gap.md
            x: margin
            y: margin
            // the main area keeps 480px
            width: Math.max(App.sidebarMin, Math.min(App.sidebarWidth, root.width - 480 - 3 * margin))
            height: parent.height - 2 * margin
            lies: ground
            // its right edge under the mouse that drags its width: the edge is lit (Glass.qml)
            held: sidebarGrip.containsMouse || sidebarGrip.pressed
            heldAt: sidebarGrip.mouseY
            onThemeMenuRequested: (anchor) => themeMenu.openAt(anchor)
            onSettingsRequested: settingsWindow.showSettings()
            onChatMenuRequested: (chatId, at) => chatMenu.openFor(chatId, at)
            // (problem 313) once the chat is in its area - another kind of area may have become «Чаты» for it
            onChatOpened: Qt.callLater(paneArea.focusInput)
            onProjectMenuRequested: (anchor) => projectMenu.openBelow(anchor)
            onAddProjectRequested: folderDialog.open()
            onChatDragged: (chatId, title, at) => { carried.title = title; carried.at = at; paneArea.hoverAt(at) }
            onChatDropped: (chatId, at) => { carried.title = ""; paneArea.dropAt(chatId, at) }
        }

        // the sidebar's right edge moves left and right (2026-10-28, the user's word); a double click: the usual width.
        // Under the mouse the panel's own edge is lit (Sidebar's `held`): a straight line of the grip's own ran past
        // the panel's rounded corners (the user, 2026-12-10)
        MouseArea {
            id: sidebarGrip
            objectName: "sidebarGrip"
            z: 3
            x: sidebar.x + sidebar.width - 4
            y: sidebar.y
            width: 8
            height: sidebar.height
            hoverEnabled: true
            cursorShape: Qt.SizeHorCursor
            property real startX
            property int startWidth
            onPressed: (mouse) => { startX = mapToItem(null, mouse.x, 0).x; startWidth = sidebar.width }
            onPositionChanged: (mouse) => {
                if (pressed) App.setSidebarWidth(startWidth + (mapToItem(null, mouse.x, 0).x - startX))
            }
            onDoubleClicked: App.setSidebarWidth(0)  // the mode shown: each has its own width (Д3.3)
            ToolTip.visible: containsMouse && !pressed
            ToolTip.delay: 800
            ToolTip.text: qsTr("Потяните влево или вправо. Двойной щелчок — обычная ширина")
        }

        Item {
            id: main
            x: sidebar.x + sidebar.width + sidebar.margin
            // a margin to the window's right and bottom edges, as the panel has to its own (Д15.8): the work area
            // is a sheet rounded whole, and all that stands in it ends with it
            readonly property real pad: sidebar.margin
            width: parent.width - x - pad
            height: parent.height - pad
            // The window's one tooltip (every `ToolTip.text` shows in it) reads its words as words (the «Чаты» audit
            // of 2026-12-14, Ч30): a name, a description the model gave with a tag in it was read as rich text there,
            // and Qt fetches the picture such a text names
            Component.onCompleted: ToolTip.toolTip.contentItem.textFormat = Text.PlainText

            // the work area (Д1.2): a solid colour under the chat, the agent, the Studio and the project - no spot
            // there. A sheet under the title bar, beside the floating panel, rounded as the panel is, a hairline
            // round it (the user, 2026-12-10: «другие проблемы не решены типа округлость в область чата» - a box with
            // square corners stood beside the rounded panel; then, with one corner rounded: «эти части тоже должно
            // быть округлыми. короче область разговора должно быть округлым» - all four, Д15.8)
            Rectangle {
                objectName: "workArea"
                y: titleBar.height
                width: parent.width
                height: parent.height - titleBar.height
                radius: Theme.radius.xl
                // several areas: each its own sheet, the ground between them (PaneArea.qml, Д16.7)
                color: paneArea.split ? "transparent" : Theme.p.window
            }
            TitleBar {
                id: titleBar
                width: parent.width + main.pad  // the window's own buttons stay in the window's corner
                onSearchRequested: palette.open()
                onActivityRequested: activityList.open()
            }
            // (66.2) the chats: an area for each place, side by side - one as before, more opened beside it; (66.5) an
            // area shows a mode's own view too: (66.6) the agent - each area of it its own task (AgentArea.qml, made by
            // the area); (66.7) the project - each its own (ProjectArea.qml); (66.8) the Studio - each its own form and
            // canvas (StudioArea.qml)
            PaneArea {
                id: paneArea
                y: titleBar.height
                width: parent.width
                height: parent.height - titleBar.height
                // a Studio alone in the window has its form in the navigator's empty room (Д4.1), in this one's points
                navigatorRoom: Qt.rect(sidebar.x - main.x, sidebar.y + sidebar.roomTop - paneArea.y, sidebar.width,
                                       sidebar.roomBottom - sidebar.roomTop)
                // where it lies on the ground's picture: its sheets' corners are cut round of it (Д16.7)
                groundAt: Qt.point(main.x, titleBar.height)
                groundSize: ground.madeFor
                windowSize: Qt.size(root.width, root.height)
                onModelMenuRequested: (anchor) => modelMenu.openAt(anchor)
                onEffortMenuRequested: (anchor) => effortMenu.openAt(anchor)
                onProjectMenuRequested: (anchor) => chatProjectMenu.openAt(anchor)
                onContextRequested: contextSheet.open()
                onFillRequested: modelsSheet.openAtContext(Chat.modelId)
                onBoardRequested: tasksSheet.open()
                onReviewRequested: sandboxSheet.open()
                // (66.7) a project's area asks: the press in it made it the active one - the sheets are its project's
                onProjectAddRequested: folderDialog.open()
                onProjectSettingsRequested: projectSheet.open()
                onCardEditRequested: (text, draft) => cardSheet.openWith(text, draft)
                onExportRequested: (anchor) => { Projects.loadExport(); exportMenu.openAt(anchor) }
            }
            // where a tab's CodeEditor waits while no area shows it: unseen, with what it had - as large as the work
            // area, so that what it lays out and a popup of it opened meanwhile stand where they would (a popup's
            // place by a view of no size was off the window)
            Item {
                id: parked
                visible: false
                y: titleBar.height
                width: parent.width
                height: parent.height - titleBar.height
            }
            // (66.7) a CodeEditor per tab (14.4) - the window's, one each: its document and undo history stay with it.
            // It stands in the project's view of the area whose place shows its tab (one at a time), else waits unseen
            Repeater {
                model: Editor.tabs
                delegate: CodeEditor {
                    id: tabEditor
                    required property string key
                    readonly property Item host: { Editor.placesRevision; return paneArea.editorHostOf(Editor.placeOf(key)) }
                    tabKey: key
                    // seen where it stands: `parked` is unseen. Its own `visible` is not bound - hidden and moved
                    // at once, a TextEdit that had the keys crashed the window
                    parent: host || parked
                    anchors.fill: parent
                    // the active area's tab takes the keys - another area's, shown beside it, waits for a press
                    onVisibleChanged: if (visible && Editor.active === key) focusText()
                }
            }
            // What stands in the work area ends with the sheet's rounded corners (Д15.8): a view that paints a ground
            // of its own to its edges - a project's file, the terminal under it - stood with square corners over
            // the sheet's round ones. Over each corner lies the window's own ground there, cut round (ground.py's
            // corner_ground; painted for `madeFor`, as the ground under it is), and the sheet's hairline goes over the views
            Repeater {
                model: ground.madeFor.width > 0 ? ["tl", "tr", "bl", "br"] : []
                delegate: Image {
                    required property string modelData
                    readonly property int rounding: Theme.radius.xl
                    objectName: "workCorner-" + modelData
                    // several areas: each sheet cuts its own corners and draws its hairline over them (Д16.7) -
                    // these, over the areas, hid the outer ones' hairline at the window's corners
                    visible: !paneArea.split
                    x: modelData[1] === "r" ? main.width - width : 0
                    y: modelData[0] === "b" ? main.height - height : titleBar.height
                    z: 2
                    width: rounding
                    height: rounding
                    source: "image://ground/corner/" + (Theme.dark ? "dark" : "light") + "/" + ground.madeFor.width
                            + "/" + ground.madeFor.height + "/"
                            + Math.round((main.x + x) * ground.madeFor.width / Math.max(root.width, 1)) + "/"
                            + Math.round(y * ground.madeFor.height / Math.max(root.height, 1)) + "/" + rounding
                            + "/" + modelData
                }
            }
            Rectangle {
                objectName: "workFrame"
                y: titleBar.height
                z: 2
                visible: !paneArea.split  // several areas: each sheet has its own hairline (Д16.7)
                width: parent.width
                height: parent.height - titleBar.height
                radius: Theme.radius.xl
                color: "transparent"
                border.color: Theme.p.hairline
            }
        }
    }

    // (66.2) a chat taken from the list: its name follows the mouse to the area it opens beside
    Rectangle {
        id: carried
        objectName: "carriedChat"
        property string title
        property point at
        visible: title !== ""
        z: 100
        x: at.x + 14
        y: at.y + 10
        width: Math.min(260, words.implicitWidth + 24)
        height: 30
        radius: height / 2
        color: Theme.p.popup
        border.color: Theme.p.hairline
        Text {
            id: words
            x: 12
            width: parent.width - 24
            anchors.verticalCenter: parent.verticalCenter
            text: carried.title
            textFormat: Text.PlainText
            elide: Text.ElideRight
            color: Theme.p.text
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
        }
    }

    // ---------- menus, panels, dialogs ----------

    MenuPopup {
        id: modelMenu
        objectName: "modelMenu"
        menuWidth: 430
        // read once (0.1.16 step 10): `Chat.pickerItems.concat(…)` read the whole list again from Python for each of
        // its rows - 327 models, 330 lists built, 0,3 s of the window each time the models came
        items: {
            const models = Chat.pickerItems
            return models.concat([{ section: " ", id: "" },
                                  { id: "+settings", name: qsTr("Настроить модели…"), icon: "sliders" },
                                  { id: "+install", name: qsTr("Установить локальную модель…"), icon: "download" }])
        }
        onChosen: (id) => id === "+settings" ? modelsSheet.openFor(Chat.modelId)
                        : id === "+install" ? installSheet.open() : Chat.chooseModel(id)
        function openAt(item) { anchor = item; open() }
    }
    MenuPopup {
        id: effortMenu
        menuWidth: 260
        items: Chat.efforts.map(e => ({ id: e.value, name: e.label, icon: "sparkle", selected: e.value === Chat.effort }))
        onChosen: (id) => Chat.chooseEffort(id)
        function openAt(item) { anchor = item; open() }
    }
    MenuPopup {
        id: themeMenu
        objectName: "themeMenu"
        menuWidth: 220
        items: [
            { id: "system", name: Qt.platform.os === "osx" ? qsTr("Как в системе", "macos") : qsTr("Как в системе"),
              icon: "layers", selected: Theme.mode === "system" },
            { id: "light", name: qsTr("Светлая"), icon: "sun", selected: Theme.mode === "light" },
            { id: "dark", name: qsTr("Тёмная"), icon: "moon", selected: Theme.mode === "dark" }
        ]
        onChosen: (id) => App.setTheme(id)
        function openAt(item) { anchor = item; open() }
    }
    MenuPopup {
        id: chatMenu
        property string chatId
        menuWidth: 200
        objectName: "chatMenu"
        items: [{ id: "beside", name: qsTr("Открыть рядом"), icon: "split" },
                { id: "apart", name: qsTr("Открыть в новом окне"), icon: "external" },
                { id: "rename", name: qsTr("Переименовать"), icon: "edit" }, { id: "delete", name: qsTr("Удалить"), icon: "trash" }]
        onChosen: (id) => id === "beside" ? App.openBeside(chatId) : id === "apart" ? App.openApart(chatId)
                        : id === "rename" ? renameDialog.openFor(chatId) : App.askDeleteChat(chatId)
        function openFor(id, point) { chatId = id; at = point; open() }
    }
    MenuPopup {
        id: chatProjectMenu
        menuWidth: 340
        items: [{ section: qsTr("Проекты этого чата"), id: "" }].concat(Chat.chatProjectChoices)
        onChosen: (id) => Chat.toggleChatProject(id)
        function openAt(item) { anchor = item; open() }
    }
    MenuPopup {
        id: projectMenu
        menuWidth: 320
        items: Projects.projectList.map(p => ({ id: p.id, name: p.name, note: p.path, icon: "folder", selected: p.selected }))
                   .concat([{ section: " ", id: "" }, { id: "+add", name: qsTr("Добавить проект…"), icon: "folder-plus" }])
        onChosen: (id) => id === "+add" ? folderDialog.open() : Projects.openProject(id)
        function openBelow(item) { at = item.mapToItem(null, 0, item.height + 4); open() }
    }
    MenuPopup {
        id: exportMenu
        objectName: "exportMenu"
        menuWidth: 360
        items: [{ section: qsTr("Записать карточку в проект"), id: "" }].concat(Projects.exportTargets)
        onChosen: (id) => Projects.exportCard(id)
        function openAt(item) { anchor = item; open() }
    }
    FolderDialog {
        id: folderDialog
        title: qsTr("Папка проекта")
        onAccepted: Projects.addProject(selectedFolder.toString())
    }
    CommandPalette { id: palette }
    BudgetsSheet { id: budgetsSheet }
    // the settings: one window in the middle, its sections on the left in this order (Design.md, Д2.1)
    SettingsWindow {
        id: settingsWindow
        SettingsLookSheet { id: settingsLook }
        SettingsVoiceSheet { id: settingsVoice }  // (68.6) dictation: the key, the language, own words
        SettingsModelsSheet { id: settingsModels }
        ConnectionsSheet { id: connectionsSheet }
        SettingsAgentSheet { id: settingsAgent }
        SettingsStartupSheet { id: settingsStartup }
        SettingsHubSheet { id: settingsHub }
        SettingsTransferSheet { id: settingsTransfer }
        SettingsAboutSheet { id: settingsAbout }
        // nested pages (Д2.4): opened from their section or from elsewhere, an arrow leads back to the section
        ModelsSheet { id: modelsSheet; backTo: settingsModels }
        InstallSheet { id: installSheet; backTo: settingsModels }
        WizardSheet { id: wizardSheet; backTo: settingsModels }
        ProgramsSheet { id: programsSheet; backTo: settingsAgent }
        AgentAccessSheet { id: accessSheet; backTo: settingsAgent }
        CheckSheet { id: checkSheet; backTo: settingsHub }
        TransferSheet { id: transferSheet; backTo: settingsTransfer }
    }
    FeedSheet { id: feedSheet }
    // what is asked of the person, and the capsule's list: under the capsule, in one place (Д3.2, Д3.5)
    WaitingPopup { id: waitingPopup; anchor: titleBar.capsule }
    ActivityPopup { id: activityList; anchor: titleBar.capsule }
    AgentsSheet { id: agentsSheet }
    ProjectSheet { id: projectSheet }
    ContextSheet { id: contextSheet }
    CardSheet { id: cardSheet }
    MemorySheet { id: memorySheet }
    BatchSheet { id: batchSheet }  // (79.6) «Пачка»
    KnowledgeSheet { id: knowledgeSheet }  // (84.5) «База знаний»
    TranscriptSheet { id: transcriptSheet }  // (86.4) «Расшифровка»
    DubSheet { id: dubSheet }  // (87.6) «Перевести ролик»
    VoiceSheet { id: ownVoiceSheet }  // (88.3) «Свой голос»
    PersonaSheet { id: personaSheet }  // (90.5) «Персонажи»
    TranslateSheet { id: translateSheet }  // (92.5) «Перевод документов»
    StudySheet { id: studySheet }  // (93.4) «Учёба»
    PagePreview { id: pagePreview }  // (84.6) a page of the knowledge base, opened from «(file, p. N)»
    Connections {
        target: Knowledge
        function onPageShown() { pagePreview.open() }
    }
    SandboxSheet { id: sandboxSheet }
    TasksSheet { id: tasksSheet }
    GoalSheet { id: goalSheet }
    ProvingSheet { id: provingSheet }
    NewProgramPopup { held: wizardSheet.opened; anchor: titleBar.capsule }
    ComputerFrame {}  // the agent at the desktop: its frame and «Стоп» (D41)
    DictationBadge {}  // (68.5) dictation into any program: its mark at the bottom of the screen
    AskOverlay {}  // (67.4) the small window over any program: «Объяснить», «Перевести»…
    RenameDialog { id: renameDialog }
    ConfirmDialog {}

    // the wizard opening by itself (10.2) waits while the keys are in an open panel or list: it would take them from
    // a comment being typed in a card (2026-10-28); asked for from Settings, it opens at once
    property bool wizardWaits: false
    function openWizardWhenFree() {
        let item = root.activeFocusItem
        while (item && item !== Overlay.overlay)
            item = item.parent
        wizardWaits = !!item
        if (!wizardWaits)
            wizardSheet.open()
    }
    Timer { interval: 400; repeat: true; running: root.wizardWaits; onTriggered: root.openWizardWhenFree() }

    Connections {
        target: Goal
        function onOpenRequested() { goalSheet.open() }
    }
    Connections {
        target: App
        function onUiRequested(what) {
            if (what === "budgets") budgetsSheet.open()
            else if (what === "settings") settingsWindow.showSettings()
            else if (what === "settings-look") settingsLook.open()
            else if (what === "settings-voice") settingsVoice.open()
            else if (what === "settings-models") settingsModels.open()
            else if (what === "settings-agent") settingsAgent.open()
            else if (what === "settings-startup") settingsStartup.open()
            else if (what === "settings-tray") settingsStartup.open()  // «Трей и видеокарта» is in «Запуск и трей» (Д2.3)
            else if (what === "settings-hub") settingsHub.open()
            else if (what === "settings-transfer") settingsTransfer.open()
            else if (what === "settings-about") settingsAbout.open()
            else if (what === "feed") feedSheet.open()
            else if (what === "approvals") waitingPopup.open()
            else if (what === "agents") agentsSheet.open()
            else if (what === "programs") programsSheet.open()
            else if (what === "model-settings") modelsSheet.openFor("")
            else if (what === "model-roles") modelsSheet.openFor("*")  // the general row: the roles (Н4)
            // (66.3) from a chat's own window: its chat's model, its settings - its window's fill
            else if (what.startsWith("model:")) modelsSheet.openFor(what.slice(6))
            else if (what.startsWith("model-context:")) modelsSheet.openAtContext(what.slice(14))
            else if (what === "install-models") installSheet.open()
            else if (what === "draw") App.setMode("studio")  // «Студия» (48.7а)
            else if (what === "setup") wizardSheet.open()
            else if (what === "setup-first-run") root.openWizardWhenFree()
            else if (what === "setup-first-model") { wizardSheet.revealModels = true; root.openWizardWhenFree() }
            else if (what === "check-system") checkSheet.open()
            else if (what === "transfer") transferSheet.open()
            else if (what === "memory") memorySheet.open()
            else if (what === "batches") batchSheet.open()
            else if (what === "knowledge") knowledgeSheet.open()
            else if (what === "transcripts") transcriptSheet.open()
            else if (what === "dubs") dubSheet.open()
            else if (what === "own-voice") ownVoiceSheet.open()
            else if (what === "personas") personaSheet.open()
            else if (what === "translate") translateSheet.open()
            else if (what === "study") studySheet.open()
            else if (what === "agent-access") accessSheet.open()
            else if (what === "connections") connectionsSheet.open()
            else if (what === "rename") renameDialog.openFor(Chat.currentId)
            else if (what === "models") modelMenu.openAt(paneArea.activeArea ? paneArea.activeArea.composer.modelChip : null)
            else if (what === "add-project") folderDialog.open()
            else if (what === "search-project") Qt.callLater(sidebar.focusProjectSearch)
        }
    }

    // ---------- keyboard ----------

    Shortcut { sequence: "Ctrl+N"; onActivated: { App.setMode("chats"); App.newChat(); paneArea.focusInput() } }
    Shortcut { sequence: "Ctrl+L"; onActivated: { App.setMode("chats"); paneArea.focusInput() } }
    // (66.2) a new chat beside the active one; the active one closed while another is beside it
    Shortcut {
        sequence: "Ctrl+\\"
        // (66.6) a task's form beside; (66.7) the project beside its file
        enabled: App.mode === "chats" || App.mode === "projects" || App.mode === "agent"
        onActivated: App.splitPane()
    }
    Shortcut {
        sequence: "Ctrl+W"
        enabled: App.paneCount > 1  // (66.5) an area of any mode
        onActivated: App.closeActivePane()
    }
    Shortcut { sequence: "Ctrl+Shift+N"; onActivated: App.newWindow() }  // (66.3) a new chat in a window of its own
    Shortcut { sequence: "Ctrl+1"; onActivated: App.setMode("chats") }
    Shortcut { sequence: "Ctrl+2"; onActivated: App.setMode("projects") }
    Shortcut { sequence: "Ctrl+3"; onActivated: App.setMode("agent") }
    Shortcut { sequence: "Ctrl+4"; onActivated: App.setMode("studio") }
    Shortcut { sequence: "F5"; enabled: App.mode === "projects"; onActivated: Projects.refresh() }
    // a Mac's F5 is a media key: ⌘R there, as Safari reloads
    Shortcut { sequence: "Ctrl+R"; enabled: root.mac && App.mode === "projects"; onActivated: Projects.refresh() }
    // the terminals: a Mac's ⌘` and ⇧⌘` are the system's (AFO's next window) - there ⌃` and ⌃⇧`, as in VS Code
    readonly property string terminalKey: mac ? "Meta" : "Ctrl"
    Shortcut {
        sequences: ["Ctrl+J", root.terminalKey + "+`"]
        onActivated: {
            App.setMode("projects")
            Terminals.setPanelOpen(!Terminals.panelOpen)  // shown, the panel takes the keys itself (TerminalPanel.qml)
        }
    }
    Shortcut {
        sequence: root.terminalKey + "+Shift+`"
        onActivated: { App.setMode("projects"); Terminals.newTerminal() }
    }
    Shortcut {
        sequence: "Ctrl+Shift+F"
        onActivated: { App.setMode("projects"); Qt.callLater(sidebar.focusProjectSearch) }
    }
    Shortcut { sequence: "Ctrl+K"; onActivated: palette.open() }
    Shortcut { sequence: "Ctrl+B"; onActivated: budgetsSheet.open() }
    Shortcut { sequence: "Ctrl+E"; onActivated: feedSheet.open() }
    Shortcut { sequence: "Ctrl+Shift+A"; onActivated: waitingPopup.open() }
    Shortcut { sequence: "Ctrl+Shift+G"; onActivated: agentsSheet.open() }
    Shortcut { sequence: "Ctrl+Shift+K"; onActivated: connectionsSheet.open() }
    Shortcut { sequence: "Ctrl+,"; enabled: !root.mac; onActivated: settingsWindow.showSettings() }  // a Mac: the menu bar's ⌘,
    Shortcut { sequence: "F2"; enabled: Chat.currentId !== ""; onActivated: renameDialog.openFor(Chat.currentId) }
    Shortcut { sequence: "Ctrl+Shift+U"; onActivated: App.unloadLocal() }

    // ---------- resizing a frameless window from its edges ----------

    component Edge: MouseArea {
        property int edges
        visible: !root.mac  // a Mac's window is resized by AppKit's own edges
        enabled: !root.maximized
        hoverEnabled: true
        onPressed: root.startSystemResize(edges)
    }
    Edge { edges: Qt.LeftEdge; x: 0; y: 8; width: 5; height: parent.height - 16; cursorShape: Qt.SizeHorCursor }
    Edge { edges: Qt.RightEdge; x: parent.width - 5; y: 8; width: 5; height: parent.height - 16; cursorShape: Qt.SizeHorCursor }
    Edge { edges: Qt.TopEdge; x: 8; y: 0; width: parent.width - 16; height: 4; cursorShape: Qt.SizeVerCursor }
    Edge { edges: Qt.BottomEdge; x: 8; y: parent.height - 4; width: parent.width - 16; height: 4; cursorShape: Qt.SizeVerCursor }
    Edge { edges: Qt.LeftEdge | Qt.TopEdge; width: 8; height: 8; cursorShape: Qt.SizeFDiagCursor }
    Edge { edges: Qt.RightEdge | Qt.TopEdge; x: parent.width - 8; width: 8; height: 8; cursorShape: Qt.SizeBDiagCursor }
    Edge { edges: Qt.LeftEdge | Qt.BottomEdge; y: parent.height - 8; width: 8; height: 8; cursorShape: Qt.SizeBDiagCursor }
    Edge {
        edges: Qt.RightEdge | Qt.BottomEdge
        x: parent.width - 8; y: parent.height - 8; width: 8; height: 8
        cursorShape: Qt.SizeFDiagCursor
    }
}
