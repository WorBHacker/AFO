import QtQuick
import QtQuick.Controls.Basic

// (66.2) One area of the window's chats: a place's conversation, the bars over its composer, the composer and the
// approval card over the conversation. Made by app/ui/areas.py in a QML context of its own: `Chat`, `Goal`,
// `Sandbox`, `Tasks`, `ChatFolder`, `Mentions` and `Approvals` here are its place's. Beside another one it has a head
// - its chat's title and «×» -, and the active one a frame round it. A press in it makes it the active one: the
// navigator, Ctrl+N, the model's menu are for it then, and the keyboard goes to it (PaneArea.qml).
// (72.3) Its chat's canvas (`ChatCanvas`, CanvasPanel.qml): beside the conversation where the area is wider than 900 points,
// else a tab «Беседа | Холст» under its head.
FocusScope {
    id: area
    objectName: "chatArea"
    anchors.fill: parent
    signal modelMenuRequested(Item anchor)
    signal effortMenuRequested(Item anchor)
    signal projectMenuRequested(Item anchor)
    signal contextRequested()
    signal fillRequested()
    signal boardRequested()
    signal reviewRequested()
    readonly property bool active: Panes.activePlace === Chat
    readonly property bool split: Panes.count > 1
    readonly property real head: split ? 40 : 0
    // (72.3) the canvas: beside, or the area's other tab; the conversation and its parts keep `chatWidth`
    readonly property bool canvasBeside: ChatCanvas.shown && width > 900
    readonly property bool canvasTab: ChatCanvas.shown && !canvasBeside
    readonly property bool canvasOnly: canvasTab && ChatCanvas.tab === "canvas"
    readonly property real canvasWidth: canvasBeside ? Math.round(Math.min(Math.max(width * 0.45, 380), width - 480)) : 0
    readonly property real chatWidth: width - canvasWidth
    readonly property real bodyTop: head + (canvasTab ? 40 : 0)  // under the head and the tabs
    property alias composer: composer
    // the bars over a chat's composer: what the conversation and the approval card leave them
    readonly property real bars: (sandboxBar.visible ? sandboxBar.height : 0) + (folderBar.visible ? folderBar.height : 0)
                                 + (goalBar.visible ? goalBar.height : 0) + (tasksBar.visible ? tasksBar.height : 0)
    // (66.3, problem 337) a request waits and its card has no room above the input even over the head - a low area,
    // two one under the other in a low window: the input gives way to the card till it is answered (it covered it)
    readonly property bool cramped: approvalBanner.wanted
                                    && approvalBanner.height + 20 > height - composer.height - bars
    function focusInput() { composer.focusInput() }


    Item {
        id: header
        objectName: "areaHead"
        visible: area.split
        width: parent.width
        height: area.head
        Column {
            x: 18
            width: Math.max(0, close.x - x - 8)
            anchors.verticalCenter: parent.verticalCenter
            spacing: 0
            Text {
                objectName: "areaTitle"
                width: parent.width
                text: Chat.currentTitle
                textFormat: Text.PlainText
                elide: Text.ElideRight
                color: area.active ? Theme.p.text : Theme.p.text_soft
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.md
                font.weight: area.active ? Font.DemiBold : Font.Normal
            }
            Text {
                width: parent.width
                visible: text !== ""
                text: Chat.currentMeta
                textFormat: Text.PlainText
                elide: Text.ElideRight
                color: Theme.p.faint
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.xs
            }
        }
        IconButton {
            id: close
            objectName: "areaClose"
            anchors.right: parent.right
            anchors.rightMargin: 8
            anchors.verticalCenter: parent.verticalCenter
            iconName: "close"
            tip: Theme.keys(qsTr("Закрыть эту часть окна (Ctrl+W). Чат останется в списке"))
            onClicked: App.closePane(Chat)
        }
        Rectangle {
            anchors.bottom: parent.bottom
            width: parent.width
            height: 1
            color: Theme.p.hairline
        }
    }

    // (72.3) a narrow area with its canvas open: «Беседа | Холст»
    Segmented {
        objectName: "canvasTabs"
        visible: area.canvasTab
        x: 16
        y: area.head + 6
        options: [{ id: "chat", name: qsTr("Беседа") }, { id: "canvas", name: qsTr("Холст") }]
        value: ChatCanvas.tab
        onPicked: (id) => ChatCanvas.showTab(id)
    }
    IconButton {
        objectName: "canvasTabClose"
        visible: area.canvasTab
        anchors.right: parent.right
        anchors.rightMargin: 8
        y: area.head + 6
        iconName: "close"
        tip: qsTr("Спрятать холст")
        onClicked: ChatCanvas.close()
    }

    ChatView {
        id: chatView
        objectName: "chatView"
        visible: !area.canvasOnly
        // drawn by graphics (Design.md, Д7.2) the conversation runs on under the input's card, seen blurred
        // through its glass; its last message still ends above the input. Not under a bar over the input
        readonly property real underInput: area.bars > 0 ? 0 : composer.underCard
        reserve: approvalBanner.visible ? approvalBanner.height + 10 : 0
        bottomMargin: 24 + underInput  // ChatView's own 24 and the card's room
        y: area.bodyTop
        width: area.chatWidth
        height: Math.max(0, parent.height - area.bodyTop - composer.height - area.bars + underInput)
    }
    TasksBar {
        id: tasksBar
        visible: Tasks.shown && !area.canvasOnly
        anchors.bottom: goalBar.visible ? goalBar.top : sandboxBar.visible ? sandboxBar.top : folderBar.visible
                        ? folderBar.top : composer.top
        width: area.chatWidth
        onBoardRequested: area.boardRequested()
    }
    GoalBar {
        id: goalBar
        visible: Goal.shown && !area.canvasOnly
        anchors.bottom: sandboxBar.visible ? sandboxBar.top : folderBar.visible ? folderBar.top : composer.top
        width: area.chatWidth
        // the conversation keeps 160px and the bar takes 45% of the window at most: the rest of it scrolls
        // (2026-11-27)
        room: Math.min(parent.height * 0.45, parent.height - area.bodyTop - composer.height - 160
                       - (sandboxBar.visible ? sandboxBar.height : 0) - (folderBar.visible ? folderBar.height : 0)
                       - (tasksBar.visible ? tasksBar.height : 0))
    }
    SandboxBar {
        id: sandboxBar
        visible: Sandbox.active && !area.canvasOnly
        anchors.bottom: folderBar.visible ? folderBar.top : composer.top
        width: area.chatWidth
        onReviewRequested: area.reviewRequested()
    }
    ChatFolderBar {  // what Claude Code made in a chat with no project (31.7)
        id: folderBar
        visible: ChatFolder.shown && !area.canvasOnly
        anchors.bottom: composer.top
        width: area.chatWidth
    }
    Composer {
        id: composer
        visible: !area.cramped && !area.canvasOnly
        conversation: chatView
        anchors.bottom: parent.bottom
        width: area.chatWidth
        onModelMenuRequested: (anchor) => area.modelMenuRequested(anchor)
        onEffortMenuRequested: (anchor) => area.effortMenuRequested(anchor)
        onProjectMenuRequested: (anchor) => area.projectMenuRequested(anchor)
        onContextRequested: area.contextRequested()
        onFillRequested: area.fillRequested()
    }
    SpeechBar {  // (74.4) a reading aloud of this chat's answer: pause, the next sentence, «Стоп»
        id: speechBar
        visible: Speech.active && (Speech.conversation === Chat.currentId || Speech.conversation === "")
                 && !area.canvasOnly
        z: 3
        x: (area.chatWidth - width) / 2
        y: area.bodyTop + Theme.gap.md
    }
    ResearchCard {  // (77.6) the chat's research: its plan, how far it went, its report
        visible: !!r.id && !area.canvasOnly
        z: 3
        width: Math.min(600, area.chatWidth - 2 * Theme.gap.lg)
        height: implicitHeight
        x: (area.chatWidth - width) / 2
        y: area.bodyTop + Theme.gap.md + (speechBar.visible ? speechBar.height + Theme.gap.sm : 0)
    }
    // (72.3) the chat's canvas: beside the conversation, or the area's other tab
    CanvasPanel {
        id: canvasPanel
        visible: area.canvasBeside || area.canvasOnly
        beside: area.canvasBeside
        x: area.canvasBeside ? area.chatWidth : 0
        y: area.bodyTop
        width: area.canvasBeside ? area.canvasWidth : area.width
        height: Math.max(0, area.height - area.bodyTop)
    }
    IconButton {  // a canvas there, its panel hidden: brought back
        objectName: "openCanvas"
        visible: !ChatCanvas.shown && ChatCanvas.canvases.length > 0
        z: 1
        anchors.right: parent.right
        anchors.rightMargin: 14
        y: area.bodyTop + 10
        iconName: "file"
        tip: qsTr("Показать холст")
        onClicked: ChatCanvas.open()
    }

    // the chat's requests: a card over the top of its conversation (D38)
    ApprovalBanner {
        id: approvalBanner
        z: 2
        column: Math.min(780, area.chatWidth - 48)
        x: (area.chatWidth - width) / 2
        // (66.3, problem 337) where it does not fit between the head and the input - a low area, two of them one under
        // the other in a low window - it rises over the head: it ends above the input, which it covered
        y: Math.max(0, Math.min(area.bodyTop + 10,
                                parent.height - (area.cramped ? 0 : composer.height) - area.bars - 10 - height))
        // down to the bars over the composer: a goal's, the tasks', the sandbox's, the folder's (2026-11-27) - from
        // under the head, wherever it stands (its own height follows this)
        room: parent.height - area.bodyTop - 10 - composer.height - area.bars - 10
        onFinished: composer.focusInput()
    }

    // the active one of several: a frame in the accent round it
    Rectangle {
        objectName: "areaFrame"
        z: 3
        visible: area.split && area.active
        anchors.fill: parent
        anchors.margins: 3
        radius: Theme.radius.xl - 3  // along its sheet's rounding, 3 points in (PaneArea.qml, Д16.7)
        color: "transparent"
        border.width: 1.5
        border.color: Theme.p.accent
        opacity: 0.6
    }
    // a press anywhere in it - on the conversation, the composer, a bar - makes it the active one; the press goes on
    // to what is under it, not taken (a pointer handler laid over the area took the clicks of the buttons under it)
    MouseArea {
        anchors.fill: parent
        z: 4
        acceptedButtons: Qt.AllButtons
        onPressed: (mouse) => {
            App.activatePane(Chat)
            mouse.accepted = false
        }
    }
}
