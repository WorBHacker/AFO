import QtQuick
import QtQuick.Controls.Basic

// Chats or projects (tabs at the top): chats grouped by day with a new-chat button, or a project's file tree; in the
// Studio its form (drawn by StudioView into `roomTop`…`roomBottom`); at the bottom the machine - the local model in memory, VRAM and Windows' memory, «Выгрузить» - and the hub with the
// dot of its state (Design.md, Д3.1: they were the status bar's), the theme and the settings beside it. Glass over the
// window's ground (Д1.3), floating a margin in from the window's edges (Main.qml); drawn by graphics - liquid glass
// (Д14).
Glass {
    id: sidebar
    signal themeMenuRequested(Item anchor)
    signal settingsRequested()
    signal chatMenuRequested(string chatId, point at)
    signal chatOpened()  // a chat of the list opened by a plain click: its input takes the keyboard (problem 313)
    // (66.2) a chat taken from the list across to the work area: where it goes, and where it was let go
    signal chatDragged(string chatId, string title, point at)
    signal chatDropped(string chatId, point at)
    signal projectMenuRequested(Item anchor)
    signal addProjectRequested()
    radius: Theme.radius.xl
    // the room between the mode tabs and the machine at the bottom: the Studio's form stands there (Д4.1)
    readonly property real roomTop: tabs.y + tabs.height + 10
    readonly property real roomBottom: footer.y - 8

    // (66.2) a chat's row opens it beside the active area: Alt+click, or taken across to the work area and let go on
    // an area's half - a drag along the list scrolls it. Handlers of the row itself: an item laid over the row with a
    // drag handler of its own took the row's plain click
    component Carry: DragHandler {
        id: carry
        required property string key
        required property string title
        target: null
        yAxis.enabled: false
        dragThreshold: 16
        onActiveChanged: active ? sidebar.chatDragged(key, title, centroid.scenePosition)
                                : sidebar.chatDropped(key, centroid.scenePosition)
        onCentroidChanged: if (active) sidebar.chatDragged(key, title, centroid.scenePosition)
    }
    // Alt held as the row is pressed: its click opens the chat beside; Ctrl (66.3) - in a window of its own (the row's
    // own click decides - a handler that took the click for itself left the row unpressed)
    component HowClick: TapHandler {
        required property AbstractButton row
        required property string how
        onPressedChanged: if (pressed) row.how = how
        onCanceled: row.how = ""
    }

    // the brand row doubles as a handle to move the window
    Item {
        id: brand
        width: parent.width
        height: 52
        Row {
            objectName: "brandRow"
            // a Mac's traffic lights stand here (Д8.2: AppKit's, 19-73 points of the window in a title of 52), but not
            // in full screen. They are the window's, and the panel floats a margin in from its edges (Д14): the row
            // keeps the lights' line and its place after them in the window, not in the panel (Д15.11)
            readonly property bool lights: Qt.platform.os === "osx" && sidebar.Window.window
                                           && sidebar.Window.window.visibility !== Window.FullScreen
            x: lights ? 86 - sidebar.x : 16
            anchors.verticalCenter: parent.verticalCenter
            anchors.verticalCenterOffset: lights ? -sidebar.y : 0
            spacing: Theme.gap.lg
            Image {  // AFO's logo (app/ui/brand.py)
                objectName: "logo"
                width: 26; height: 26
                source: "../logo.png"
                sourceSize: Qt.size(52, 52)
                smooth: true
                mipmap: true
                anchors.verticalCenter: parent.verticalCenter
            }
            Text {
                text: "AFO"
                color: Theme.p.text
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.lg
                font.weight: Font.DemiBold
                anchors.verticalCenter: parent.verticalCenter
            }
        }
        DragHandler { target: null; onActiveChanged: if (active) brand.Window.window.startSystemMove() }
    }

    Rectangle {
        id: tabs
        objectName: "modeTabs"
        x: 8
        y: 50
        width: parent.width - 16
        height: 38
        radius: height / 2  // a capsule, as a row of choices (Segmented.qml, Д15.7)
        // over the desktop (Д15.1) a track on the glass, see-through as the glass is: the window's own colour stood
        // there as a dark box
        color: sidebar.desk ? Theme.p.segment_track : Theme.p.window
        border.color: Theme.p.hairline
        // four modes (48.7а: «Студия»). The chosen one is open - its mark and its name side by side -, the others are
        // marks that say their name under the mouse (the user, 2026-12-10: «раскрывающий… или вообще не нужно надписи
        // просто при наведение нужно показать что за режемы»; Д3.3 had each say its name under its mark, in a block
        // 50 high)
        readonly property var modes: [{ id: "chats", name: qsTr("Чаты"), icon: "chat", key: "Ctrl+1" },
                                      { id: "projects", name: qsTr("Проекты"), icon: "folder", key: "Ctrl+2" },
                                      { id: "agent", name: qsTr("Агент"), icon: "agent", key: "Ctrl+3" },
                                      { id: "studio", name: qsTr("Студия"), icon: "image", key: "Ctrl+4" }]
        // the open tab is as wide as its mark and its name want, the others share the rest - never under 28 each
        TextMetrics {
            id: chosenName
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.md
            font.weight: Font.DemiBold
            text: (tabs.modes.find(m => m.id === App.mode) || tabs.modes[0]).name
        }
        readonly property real room: width - 6
        readonly property real open: Math.min(Math.ceil(chosenName.advanceWidth) + 15 + Theme.gap.sm + 2 * Theme.gap.xl,
                                              room - 3 * 28)
        readonly property real shut: (room - open) / 3
        Row {
            x: 3
            y: 3
            Repeater {
                model: tabs.modes
                delegate: AbstractButton {
                    id: tab
                    required property var modelData
                    readonly property bool chosen: App.mode === modelData.id
                    // ⌘1 on a Mac (Д8.2); (66.5) Alt+click - beside the area that is open
                    readonly property string tip: modelData.name + " · " + Theme.keys(modelData.key) + "\n"
                                                  + qsTr("Alt+щелчок — открыть рядом")
                    objectName: "tab-" + modelData.id
                    width: chosen ? tabs.open : tabs.shut
                    height: tabs.height - 6
                    text: modelData.name
                    hoverEnabled: true
                    clip: true
                    property string how: ""
                    onClicked: {
                        if (how === "beside") App.openModeBeside(modelData.id)
                        else App.setMode(modelData.id)
                        how = ""
                    }
                    onCanceled: how = ""
                    HowClick { row: tab; how: "beside"; acceptedModifiers: Qt.AltModifier }
                    // the tab opens and the one before it shuts together: the row keeps its width
                    Behavior on width {
                        enabled: !Theme.still
                        NumberAnimation { duration: Theme.move.normal; easing.type: Easing.OutCubic }
                    }
                    background: Bead {  // the chosen one - a bead of glass on the track (Д15.7)
                        readonly property color tone: tab.chosen ? Theme.p.card_hover
                                                                 : (tab.hovered ? Theme.p.item_hover : "transparent")
                        fill: tab.chosen ? Qt.lighter(tone, 1.1) : tone
                        low: tab.chosen ? Qt.darker(tone, 1.06) : tone
                        edge: tab.chosen ? Theme.p.hairline : "transparent"
                        lit: tab.hovered
                    }
                    contentItem: Item {
                        Row {
                            anchors.centerIn: parent
                            spacing: Theme.gap.sm
                            Icon {
                                objectName: "tabMark"
                                name: tab.modelData.icon
                                size: 15
                                tint: tab.chosen ? Theme.p.accent : Theme.p.muted
                                anchors.verticalCenter: parent.verticalCenter
                            }
                            Text {
                                objectName: "tabName"
                                visible: tab.chosen
                                text: tab.text
                                textFormat: Text.PlainText
                                color: Theme.p.text
                                font.family: Theme.uiFont
                                font.pixelSize: Theme.font.md
                                font.weight: Font.DemiBold
                                anchors.verticalCenter: parent.verticalCenter
                            }
                        }
                    }
                    ToolTip.visible: hovered && !chosen
                    ToolTip.delay: 400
                    ToolTip.text: tip
                }
            }
        }
    }

    function focusProjectSearch() { projectsPanel.focusSearch() }

    ProjectsPanel {
        id: projectsPanel
        visible: App.mode === "projects"
        y: tabs.y + tabs.height + 10
        width: parent.width
        height: (projectChats.visible ? projectChats.y : footer.y) - y - 8
        onProjectMenuRequested: (anchor) => sidebar.projectMenuRequested(anchor)
        onAddRequested: sidebar.addProjectRequested()
    }

    // the project's sessions (2026-10-28, the user's word): its chats stay in «Проекты», not among «Чаты»
    component PlainRow: AbstractButton {
        id: row
        property string iconName
        property bool chosen: false
        property bool busy: false  // its chat answers: the cup of tea, as in «Чаты» (Ч64)
        height: 32
        hoverEnabled: true
        background: Rectangle {
            radius: Theme.radius.md
            color: row.chosen ? Theme.p.item_selected : (row.hovered ? Theme.p.item_hover : "transparent")
        }
        contentItem: Item {
            Icon {
                x: 10
                anchors.verticalCenter: parent.verticalCenter
                name: row.iconName
                size: 14
                tint: row.chosen ? Theme.p.text_soft : Theme.p.faint
            }
            Text {
                x: 32
                width: parent.width - (row.busy ? 62 : 40)
                anchors.verticalCenter: parent.verticalCenter
                text: row.text
                textFormat: Text.PlainText
                elide: Text.ElideRight
                color: row.chosen ? Theme.p.text : Theme.p.text_soft
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.md
            }
            Scene {
                objectName: "rowBusyScene"
                visible: row.busy
                running: row.busy
                drawing: "tea"
                size: 14
                icon: "chat"
                anchors.right: parent.right
                anchors.rightMargin: 10
                anchors.verticalCenter: parent.verticalCenter
            }
        }
    }
    // the project's chats: right under its files while they are few (Д4.3: the files stood at the top, the chats at
    // the bottom, nothing between), at the bottom with their own height when the files are many or the line between
    // was dragged (the person's own split, kept); a click on the head folds them, the files take the room
    Item {
        id: projectChats
        objectName: "projectChats"
        visible: App.mode === "projects" && Projects.currentId !== ""
        property bool folded: false
        x: 8
        width: parent.width - 16
        // as tall as the user dragged its line (kept between runs), else as its chats need; files keep 200px
        readonly property int natural: Math.min(Math.round(parent.height * 0.42), 110 + Math.max(1, App.projectChats.length) * 34)
        readonly property real own: folded ? 32 : App.projectChatsHeight > 0
                ? Math.max(76, Math.min(App.projectChatsHeight, footer.y - projectsPanel.y - 210)) : natural
        y: Math.max(projectsPanel.y + 40, App.projectChatsHeight > 0 && !folded ? footer.y - own - 8
                                          : Math.min(footer.y - own - 8, projectsPanel.y + projectsPanel.need + 8))
        height: folded ? 32 : footer.y - 8 - y
        Rectangle {
            width: parent.width
            height: grip.containsMouse || grip.pressed ? 2 : 1
            color: grip.containsMouse || grip.pressed ? Theme.p.accent : Theme.p.hairline
        }
        // the line moves up and down (2026-10-28, the user's word); a double click: back to as tall as needed
        MouseArea {
            id: grip
            objectName: "projectChatsGrip"
            y: -4
            width: parent.width
            height: 9
            hoverEnabled: true
            cursorShape: Qt.SizeVerCursor
            property real startY
            property int startHeight
            onPressed: (mouse) => { startY = mapToItem(null, 0, mouse.y).y; startHeight = projectChats.height }
            onPositionChanged: (mouse) => {
                if (pressed) App.setProjectChatsHeight(startHeight - (mapToItem(null, 0, mouse.y).y - startY))
            }
            onDoubleClicked: App.setProjectChatsHeight(0)
            ToolTip.visible: containsMouse && !pressed
            ToolTip.delay: 800
            ToolTip.text: qsTr("Потяните вверх или вниз. Двойной щелчок — по размеру списка")
        }
        Item {  // the head: a click folds the chats
            objectName: "projectChatsHead"
            y: 6
            width: parent.width
            height: 24
            Icon {
                x: -4
                anchors.verticalCenter: parent.verticalCenter
                name: projectChats.folded ? "chevron-right" : "chevron-down"
                size: 12
                tint: Theme.p.faint
            }
            Text {
                x: 10
                anchors.verticalCenter: parent.verticalCenter
                text: qsTr("Чаты проекта")
                color: Theme.p.faint
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.sm
                font.weight: Font.DemiBold
            }
            TapHandler { onTapped: projectChats.folded = !projectChats.folded }
        }
        Column {
            id: projectChatTop
            visible: !projectChats.folded
            y: 32
            width: parent.width
            spacing: Theme.gap.xxs
            PlainRow {
                objectName: "projectOverviewRow"
                width: parent.width
                iconName: "layers"
                text: qsTr("Обзор проекта")
                chosen: !App.showProjectChat
                onClicked: App.showProjectOverview()
            }
            PlainRow {
                objectName: "projectNewSession"
                width: parent.width
                iconName: "plus"
                text: qsTr("Новый сеанс")
                chosen: App.showProjectChat && Chat.currentId === ""
                onClicked: App.newProjectChat()
            }
        }
        ListView {
            id: sessions
            objectName: "projectChatList"
            visible: !projectChats.folded
            y: projectChatTop.y + projectChatTop.height + 4
            width: parent.width
            height: parent.height - y
            clip: true
            layer.enabled: Theme.effects  // its rows go out softly at the edge they scroll under (EdgeFade.qml, Д15.7)
            layer.effect: EdgeFade { scrolled: sessions }
            EdgeShade { parent: sessions; scrolled: sessions; tone: onPanel }  // the processor's (Д15.8)
            model: App.projectChatModel  // rows that change in place: the list keeps its place (as «Чаты» below)
            spacing: Theme.gap.xxs
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ThinScrollBar {}
            delegate: PlainRow {
                id: sessionRow
                required property string key  // the chat's id
                required property string title
                required busy
                width: ListView.view.width
                iconName: "chat"
                text: title
                chosen: App.showProjectChat && key === Chat.currentId
                property string how: ""
                onClicked: {
                    if (how === "beside") App.openBeside(key)
                    else if (how === "apart") App.openApart(key)
                    else App.openProjectChat(key)
                    how = ""
                }
                onCanceled: how = ""
                TapHandler {
                    acceptedButtons: Qt.RightButton
                    onTapped: (point) => sidebar.chatMenuRequested(
                        sessionRow.key, sessionRow.mapToItem(null, point.position.x, point.position.y))
                }
                Carry { key: sessionRow.key; title: sessionRow.title }
                HowClick { row: sessionRow; how: "beside"; acceptedModifiers: Qt.AltModifier }
                HowClick { row: sessionRow; how: "apart"; acceptedModifiers: Qt.ControlModifier }
            }
        }
    }

    AbstractButton {
        id: newChat
        visible: App.mode === "chats"
        x: 12
        y: tabs.y + tabs.height + 10
        width: parent.width - 24
        height: 36
        hoverEnabled: true
        onClicked: App.newChat()
        background: ButtonGlass { hovered: newChat.hovered; down: newChat.down }  // glass, a capsule (Д15.8)
        contentItem: Item {
            Row {
                x: 12
                anchors.verticalCenter: parent.verticalCenter
                spacing: Theme.gap.md
                Icon { name: "plus"; tint: Theme.p.text; anchors.verticalCenter: parent.verticalCenter }
                Text {
                    text: qsTr("Новый чат")
                    color: Theme.p.text
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                    anchors.verticalCenter: parent.verticalCenter
                }
            }
            Kbd { text: "Ctrl N"; anchors.right: parent.right; anchors.rightMargin: 8; anchors.verticalCenter: parent.verticalCenter }
        }
    }

    // ---------- the Agent mode: the autonomous agent's tasks (D40) ----------
    AbstractButton {
        id: newTask
        objectName: "newAgentTask"
        visible: App.mode === "agent"
        x: 12
        y: tabs.y + tabs.height + 10
        width: parent.width - 24
        height: 36
        hoverEnabled: true
        onClicked: Autonomy.newTask()
        background: ButtonGlass {  // glass, a capsule (Д15.8); a new task being written - a lit plate
            hovered: newTask.hovered
            down: newTask.down
            chosen: Autonomy.selectedId === ""
        }
        contentItem: Item {
            Row {
                x: 12
                anchors.verticalCenter: parent.verticalCenter
                spacing: Theme.gap.md
                Icon { name: "plus"; tint: Theme.p.text; anchors.verticalCenter: parent.verticalCenter }
                Text {
                    text: qsTr("Новая задача")
                    color: Theme.p.text
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                    anchors.verticalCenter: parent.verticalCenter
                }
            }
        }
    }
    // what the agent keeps and where it may go - in the navigator, not under the examples (Д4.2)
    Column {
        id: agentLinks
        visible: App.mode === "agent"
        x: 8
        y: newTask.y + newTask.height + 8
        width: parent.width - 16
        spacing: Theme.gap.xxs
        PlainRow {
            objectName: "agentMemory"
            width: parent.width
            iconName: "layers"
            text: qsTr("Память агента")
            onClicked: App.openUi("memory")
        }
        PlainRow {  // (93.4) cards, a test and a summary of a document or a lecture
            objectName: "studyRow"
            width: parent.width
            iconName: "history"  // its cards come back in days; «Память агента» above has «layers» (Д16.5)
            text: qsTr("Учёба")
            onClicked: App.openUi("study")
        }
        PlainRow {  // (92.5) a document put into another language, its form kept
            objectName: "translateDocs"
            width: parent.width
            iconName: "file"
            text: qsTr("Перевод документов")
            onClicked: App.openUi("translate")
        }
        PlainRow {  // (90.5) characters with a nature, a voice and a memory of their own
            objectName: "personas"
            width: parent.width
            iconName: "agent"
            text: qsTr("Персонажи")
            onClicked: App.openUi("personas")
        }
        PlainRow {  // (84.5) the person's folders of documents, read and watched
            objectName: "knowledgeBase"
            width: parent.width
            iconName: "search"  // the models search in it; «Папки и сайты» below has «folder» (Д16.5)
            text: qsTr("База знаний")
            onClicked: App.openUi("knowledge")
        }
        PlainRow {  // (86.4) a recording made text with times, its summary and tasks
            objectName: "transcripts"
            width: parent.width
            iconName: "sound"
            text: qsTr("Расшифровка")
            onClicked: App.openUi("transcripts")
        }
        PlainRow {  // (79.6) one request for each of many files or rows
            objectName: "agentBatches"
            width: parent.width
            iconName: "outline"
            text: qsTr("Пачка")
            onClicked: App.openUi("batches")
        }
        PlainRow {
            objectName: "agentAccess"
            width: parent.width
            iconName: "folder"
            text: qsTr("Папки и сайты")
            onClicked: App.openUi("agent-access")
        }
    }
    ScheduleList {
        id: scheduled
        visible: App.mode === "agent" && Schedules.items.length > 0
        x: 8
        y: agentLinks.y + agentLinks.height + 10
        width: parent.width - 16
    }
    ListView {
        id: tasks
        objectName: "agentTasks"
        visible: App.mode === "agent"
        x: 8
        y: (scheduled.visible ? scheduled.y + scheduled.height : agentLinks.y + agentLinks.height) + 12
        width: parent.width - 16
        height: footer.y - y - 8
        clip: true
        layer.enabled: Theme.effects  // its rows go out softly at the edge they scroll under (EdgeFade.qml, Д15.7)
        layer.effect: EdgeFade { scrolled: tasks }
        EdgeShade { parent: tasks; scrolled: tasks; tone: onPanel }  // the processor's (Д15.8)
        model: Autonomy.tasks
        spacing: Theme.gap.xxs
        boundsBehavior: Flickable.StopAtBounds
        section.property: "section"
        section.delegate: Text {
            required property string section
            width: tasks.width
            height: 30
            leftPadding: 10
            bottomPadding: 6
            verticalAlignment: Text.AlignBottom
            text: section
            textFormat: Text.PlainText
            color: Theme.p.faint
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
            font.weight: Font.DemiBold
        }
        ScrollBar.vertical: ThinScrollBar {}
        delegate: AbstractButton {
            id: taskRow
            required property var modelData
            objectName: "agentTaskRow"
            width: tasks.width
            height: 46
            hoverEnabled: true
            // (66.6) Alt+click - in an area of its own beside the open one; a task open in another area - that area
            property string how: ""
            onClicked: {
                if (how === "beside") App.openTaskBeside(modelData.id)
                else Autonomy.select(modelData.id)
                how = ""
            }
            onCanceled: how = ""
            HowClick { row: taskRow; how: "beside"; acceptedModifiers: Qt.AltModifier }
            ToolTip.visible: hovered
            ToolTip.delay: 900
            ToolTip.text: modelData.title + "\n" + qsTr("Alt+щелчок — открыть рядом")
            background: Rectangle {
                radius: Theme.radius.md
                color: taskRow.modelData.selected ? Theme.p.item_selected : (taskRow.hovered ? Theme.p.item_hover : "transparent")
            }
            contentItem: Item {
                Icon {
                    x: 10
                    anchors.verticalCenter: parent.verticalCenter
                    name: taskRow.modelData.waiting ? "shield" : taskRow.modelData.live ? "agent"
                          : taskRow.modelData.status === "done" ? "check" : "close"
                    size: 14
                    tint: taskRow.modelData.waiting ? Theme.p.warn : taskRow.modelData.live ? Theme.p.accent
                          : taskRow.modelData.status === "done" && taskRow.modelData.goalMet ? Theme.p.ok : Theme.p.faint
                }
                Column {
                    x: 32
                    width: parent.width - 40
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: Theme.gap.hair
                    Text {
                        width: parent.width
                        text: taskRow.modelData.title
                        textFormat: Text.PlainText
                        elide: Text.ElideRight
                        color: taskRow.modelData.selected ? Theme.p.text : Theme.p.text_soft
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.md
                    }
                    Text {
                        text: taskRow.modelData.statusLabel
                        textFormat: Text.PlainText
                        color: taskRow.modelData.waiting ? Theme.p.warn : Theme.p.faint
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.xs
                    }
                }
            }
        }
    }

    ListView {
        id: chats
        visible: App.mode === "chats"
        x: 8
        y: newChat.y + newChat.height + 12
        width: parent.width - 16
        height: footer.y - y - 8
        clip: true
        layer.enabled: Theme.effects  // its rows go out softly at the edge they scroll under (EdgeFade.qml, Д15.7)
        layer.effect: EdgeFade { scrolled: chats }
        EdgeShade { parent: chats; scrolled: chats; tone: onPanel }  // the processor's (Д15.8)
        // a model of rows, not a list: a list given anew with every change - an answer starting or ending in any
        // chat - took the view back to its top under a reader who had scrolled down
        model: App.chatModel
        spacing: Theme.gap.xxs
        boundsBehavior: Flickable.StopAtBounds
        section.property: "section"
        section.delegate: Text {
            required property string section
            width: chats.width
            height: 30
            leftPadding: 10
            bottomPadding: 6
            verticalAlignment: Text.AlignBottom
            text: section
            textFormat: Text.PlainText
            color: Theme.p.faint
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
            font.weight: Font.DemiBold
        }
        ScrollBar.vertical: ThinScrollBar {}
        delegate: AbstractButton {
            id: chatRow
            required property string key  // the chat's id
            required property string title
            required property bool busy
            required property bool cloud
            required property bool telegram  // (69.9) the chat the bot answers in
            readonly property bool selected: key === Chat.currentId
            width: chats.width
            height: 34
            hoverEnabled: true
            // (problem 313) a click leaves the keyboard where it was - the list never takes it but by Tab; the chat
            // opened here gives it to its input (Main.qml), so the next words are typed there
            focusPolicy: Qt.TabFocus
            property string how: ""
            onClicked: {
                const plain = how === ""
                if (how === "beside") App.openBeside(key)
                else if (how === "apart") App.openApart(key)
                else App.openChat(key)
                how = ""
                if (plain) sidebar.chatOpened()
            }
            onCanceled: how = ""
            background: Rectangle {
                radius: Theme.radius.md
                color: chatRow.selected ? Theme.p.item_selected : (chatRow.hovered ? Theme.p.item_hover : "transparent")
            }
            contentItem: Item {
                Icon {
                    x: 10
                    anchors.verticalCenter: parent.verticalCenter
                    objectName: "chatMark"
                    name: chatRow.telegram ? "phone" : chatRow.cloud ? "cloud" : "cpu"
                    size: 14
                    tint: chatRow.selected ? Theme.p.text_soft : Theme.p.faint
                }
                Text {
                    x: 32
                    width: parent.width - 54
                    anchors.verticalCenter: parent.verticalCenter
                    text: chatRow.title
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    color: chatRow.selected ? Theme.p.text : Theme.p.text_soft
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                }
                Scene {  // the chat answers: its cup of tea (Д5.2; a dot that breathed)
                    objectName: "chatBusyScene"
                    visible: chatRow.busy
                    running: chatRow.busy
                    drawing: "tea"
                    size: 14
                    icon: "chat"
                    anchors.right: parent.right
                    anchors.rightMargin: 10
                    anchors.verticalCenter: parent.verticalCenter
                }
            }
            TapHandler {
                acceptedButtons: Qt.RightButton
                onTapped: (point) => sidebar.chatMenuRequested(
                    chatRow.key, chatRow.mapToItem(null, point.position.x, point.position.y))
            }
            Carry { key: chatRow.key; title: chatRow.title }
            HowClick { row: chatRow; how: "beside"; acceptedModifiers: Qt.AltModifier }
            HowClick { row: chatRow; how: "apart"; acceptedModifiers: Qt.ControlModifier }
            ToolTip.visible: hovered && titleTooLong
            ToolTip.delay: 700
            ToolTip.text: title
            readonly property bool titleTooLong: title.length > 30
        }
    }

    Column {
        id: footer
        x: 12
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 12
        width: parent.width - 24
        spacing: Theme.gap.md

        // the machine (Д3.1): the local model in memory (or «видеопамять свободна», «движок не отвечает», «место движка
        // занято: strata.exe» - another program on its port, DirectorIssues 193б; the port in the tooltip), how
        // full VRAM and Windows' memory are - in the colour of «внимание» when tight - and a way to give the model's VRAM
        // and RAM back (asked first); the hub's own word on all of it - its tooltip
        Rectangle {
            id: modelCard
            objectName: "loadedModelCard"
            readonly property bool loaded: (App.status.loaded || []).length > 0
            visible: (App.status.local || "") !== ""
            width: parent.width
            height: memoryLine.y + memoryLine.height + 10  // 60; a line more where the memory takes two (Д3.1б)
            radius: Theme.radius.lg
            color: "transparent"
            border.color: Theme.p.hairline
            HoverHandler { id: machineHover }
            ToolTip.visible: machineHover.hovered && App.status.details !== "" && !unloadButton.hovered
            ToolTip.delay: 600
            ToolTip.text: App.status.details
            // the model and «Выгрузить» on the first line; how full the memory is under them, the card's whole width
            Icon {
                x: 10
                y: 12
                name: "cpu"
                tint: modelCard.loaded ? Theme.p.accent : Theme.p.muted
            }
            Text {
                objectName: "machineModel"
                x: 32
                y: 11
                width: parent.width - x - (unloadButton.visible ? unloadButton.width + 12 : 10)
                elide: Text.ElideRight
                text: App.status.local || ""
                textFormat: Text.PlainText
                color: modelCard.loaded ? Theme.p.text_soft : Theme.p.muted
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.sm
            }
            // video memory and Windows' memory, each whole (Design.md, Д3.1б: «GPU 5 % · 4…» was cut even at the
            // navigator's usual width): side by side where they fit, else one under the other; the graphics' load and
            // heat - the card's tooltip says them. A Mac's chip: its one memory alone - its graphics holds no memory of
            // its own, Metal's share is the tooltip's (rows.status_parts, «Правила минимализма», 1)
            TextMetrics {
                id: oneLine
                font: memoryLine.font
                text: memoryLine.parts.join(" · ")
            }
            Text {
                id: memoryLine
                objectName: "machineMemory"
                readonly property var parts: [
                    // «VRAM» kept short: «Видеопамять» broke the line in two at the navigator's usual width (Д3.1б);
                    // the card's tooltip says «Видеопамять» (Д16.3)
                    App.status.vramText && App.status.vramText !== "—" ? "VRAM " + App.status.vramText : "",
                    App.status.commitText && App.status.commitText !== "—" ? qsTr("Память %1").arg(App.status.commitText) : ""
                ].filter(s => s !== "")
                x: 10  // from the card's edge, under the mark too: the whole line in the usual width
                y: 36
                width: parent.width - x - 10
                elide: Text.ElideRight
                text: parts.join(oneLine.advanceWidth <= width ? " · " : "\n")
                textFormat: Text.PlainText
                color: App.status.commitWarn ? Theme.p.warn : Theme.p.faint
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.xs
            }
            PlainButton {
                id: unloadButton
                objectName: "unloadModel"
                visible: modelCard.loaded
                anchors.right: parent.right
                anchors.rightMargin: 8  // inside the card as the hub's card keeps its own: at 4 it touched the line (Д16.5)
                y: 5
                implicitHeight: 30
                implicitWidth: 104  // tighter than its own width: at that the model's name was cut («coder · гото…»)
                iconName: "power"
                text: qsTr("Выгрузить")
                onClicked: App.askUnloadLocal()
                ToolTip.visible: hovered
                ToolTip.delay: 600
                ToolTip.text: App.status.unified ? qsTr("Выгрузить модель из памяти (с подтверждением)")  // a Mac's chip: one memory
                                                 : qsTr("Выгрузить модель из видеопамяти и ОЗУ (с подтверждением)")
            }
        }

        Rectangle {
            id: hubCard
            width: parent.width
            height: 40
            radius: Theme.radius.lg
            color: "transparent"
            border.color: Theme.p.hairline
            // the hub's state - its dot (it was the status bar's, Д3.1); its address and state - the tooltip
            Row {
                x: 12
                anchors.verticalCenter: parent.verticalCenter
                spacing: Theme.gap.md
                Rectangle {
                    objectName: "hubDot"
                    readonly property string state: App.hubState
                    width: 8; height: 8; radius: height / 2
                    color: state === "up" ? Theme.p.ok : state === "lost" ? Theme.p.warn
                           : state === "connecting" ? Theme.p.muted : Theme.p.error
                    anchors.verticalCenter: parent.verticalCenter
                }
                Text {
                    objectName: "hubLine"
                    text: qsTr("Хаб · %1").arg(App.modelCountText)
                    textFormat: Text.PlainText
                    color: Theme.p.muted
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                    anchors.verticalCenter: parent.verticalCenter
                    HoverHandler { id: hubHover }
                    ToolTip.visible: hubHover.hovered
                    ToolTip.delay: 600
                    ToolTip.text: App.hubTooltip
                }
            }
            IconButton {
                id: settingsButton
                anchors.right: parent.right
                anchors.rightMargin: 6
                anchors.verticalCenter: parent.verticalCenter
                iconName: "sliders"
                tip: Theme.keys(qsTr("Настройки (Ctrl+,)"))
                onClicked: sidebar.settingsRequested()
            }
            IconButton {
                id: themeButton
                anchors.right: settingsButton.left
                anchors.verticalCenter: parent.verticalCenter
                iconName: Theme.dark ? "moon" : "sun"
                tip: qsTr("Тема")
                onClicked: sidebar.themeMenuRequested(themeButton)
            }
        }
    }
}
