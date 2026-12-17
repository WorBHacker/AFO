import QtQuick
import QtQuick.Controls.Basic

// (66.3) A chat's own window: no navigator - its title bar («поверх всех», its own buttons), its chats side by side as
// the main window's (PaneArea.qml) and the menus, sheets and questions of its chats. Made by app/ui/windows.py in a QML
// context of its own: `Panes` is its places (app/ui/pane_group.py), `Chat`, `Goal`, `Sandbox`, `Tasks` - its active
// place's. Its cross closes it alone: its chats stay in the list and their answers go on. The main window's cross does
// what it did, this one stays. Placed and shown by Python, where it stood the last time.
Window {
    id: root
    objectName: "paneWindow"
    width: 760
    height: 820
    minimumWidth: 480
    minimumHeight: 420
    visible: false
    title: Chat.currentTitle ? Chat.currentTitle + " — AFO" : "AFO"
    color: Theme.p.window
    readonly property bool mac: Qt.platform.os === "osx"
    flags: mac ? Qt.Window | Qt.ExpandedClientAreaHint | Qt.NoTitleBarBackgroundHint : Qt.Window | Qt.FramelessWindowHint
    readonly property bool maximized: visibility === Window.Maximized

    // closed by its cross, Alt+F4, its last area's «×»: the controller lets its places go, then this window goes
    onClosing: (close) => {
        close.accepted = false
        App.closeWindow(Panes)
    }

    onWidthChanged: regrow.restart()
    onHeightChanged: regrow.restart()

    // the ground, the bar and the work, as in the main window - the live glass of its popups blurs this
    Item {
        id: content
        objectName: "windowContent"
        anchors.fill: parent

        Image {
            id: ground
            objectName: "ground"
            anchors.fill: parent
            property size madeFor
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

        Item {
            id: main
            readonly property real pad: Theme.gap.md
            x: pad
            width: parent.width - 2 * pad
            height: parent.height - pad
            Component.onCompleted: ToolTip.toolTip.contentItem.textFormat = Text.PlainText

            Rectangle {
                objectName: "workArea"
                y: bar.height
                width: parent.width
                height: parent.height - bar.height
                radius: Theme.radius.xl
                // several areas: each its own sheet, the ground between them (PaneArea.qml, Д16.7)
                color: paneArea.split ? "transparent" : Theme.p.window
            }

            // its title bar: the chat's title, what AFO says now, «поверх всех», the window's buttons
            Item {
                id: bar
                objectName: "windowBar"
                width: parent.width + main.pad
                height: 48
                DragHandler { target: null; onActiveChanged: if (active) root.startSystemMove() }
                TapHandler { onDoubleTapped: root.maximized ? root.showNormal() : root.showMaximized() }

                Column {
                    objectName: "windowWords"
                    x: root.mac ? 72 : 14
                    width: Math.max(0, buttons.x - x - 12)
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: Theme.gap.hair
                    Text {
                        width: parent.width
                        // side by side each says its own in its head (ChatArea.qml)
                        text: Panes.count > 1 ? "" : Chat.currentTitle
                        textFormat: Text.PlainText
                        elide: Text.ElideRight
                        color: Theme.p.text
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.lg
                        font.weight: Font.DemiBold
                    }
                    Text {
                        objectName: "windowFlash"
                        width: parent.width
                        visible: text !== ""
                        // the main window says it in its capsule; this one under its title (no room, a new chat
                        // made beside, the hub's word)
                        text: App.flashText || (Panes.count > 1 ? "" : Chat.currentMeta)
                        textFormat: Text.PlainText
                        elide: Text.ElideRight
                        color: App.flashText && App.flashError ? Theme.p.error : Theme.p.faint
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.sm
                    }
                }

                Row {
                    id: buttons
                    objectName: "windowButtons"
                    anchors.right: parent.right
                    anchors.rightMargin: 4
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: Theme.gap.xxs
                    IconButton {
                        objectName: "windowPin"
                        iconName: "pin"
                        implicitWidth: 42
                        tint: Panes.pinned ? Theme.p.accent : Theme.p.muted
                        hoverTint: Panes.pinned ? Theme.p.accent : Theme.p.text
                        tip: Panes.pinned ? qsTr("Не держать поверх других окон") : qsTr("Поверх других окон")
                        onClicked: Panes.setPinned(!Panes.pinned)
                    }
                    IconButton {
                        visible: !root.mac  // a Mac's are AppKit's traffic lights, on the left
                        iconName: "min"
                        implicitWidth: 42
                        tip: qsTr("Свернуть", "window")
                        onClicked: root.showMinimized()
                    }
                    IconButton {
                        visible: !root.mac
                        iconName: "max"
                        implicitWidth: 42
                        tip: root.maximized ? qsTr("Восстановить") : qsTr("Развернуть")
                        onClicked: root.maximized ? root.showNormal() : root.showMaximized()
                    }
                    IconButton {
                        objectName: "windowClose"
                        visible: !root.mac
                        iconName: "close"
                        implicitWidth: 42
                        tip: qsTr("Закрыть окно. Чаты останутся в списке")
                        hoverColour: "#c42b1c"
                        hoverTint: "#ffffff"
                        onClicked: root.close()
                    }
                }
            }

            PaneArea {
                id: paneArea
                y: bar.height
                width: parent.width
                height: parent.height - bar.height
                onModelMenuRequested: (anchor) => modelMenu.openAt(anchor)
                onEffortMenuRequested: (anchor) => effortMenu.openAt(anchor)
                onProjectMenuRequested: (anchor) => chatProjectMenu.openAt(anchor)
                onContextRequested: contextSheet.open()
                // the models' settings are the main window's: it comes forward with them
                onFillRequested: App.openUi("model-context:" + Chat.modelId)
                onBoardRequested: tasksSheet.open()
                onReviewRequested: sandboxSheet.open()
                // where it lies on the ground's picture: its sheets' corners are cut round of it (Д16.7)
                groundAt: Qt.point(main.x, bar.height)
                groundSize: ground.madeFor
                windowSize: Qt.size(root.width, root.height)
            }
            Rectangle {
                objectName: "workFrame"
                y: bar.height
                z: 2
                visible: !paneArea.split  // several areas: each sheet has its own hairline (Д16.7)
                width: parent.width
                height: parent.height - bar.height
                radius: Theme.radius.xl
                color: "transparent"
                border.color: Theme.p.hairline
            }
        }
    }

    // ---------- its chats' menus, sheets and questions ----------

    MenuPopup {
        id: modelMenu
        objectName: "modelMenu"
        menuWidth: 430
        items: {
            const models = Chat.pickerItems
            return models.concat([{ section: " ", id: "" },
                                  { id: "+settings", name: qsTr("Настроить модели…"), icon: "sliders" },
                                  { id: "+install", name: qsTr("Установить локальную модель…"), icon: "download" }])
        }
        onChosen: (id) => id === "+settings" ? App.openUi("model:" + Chat.modelId)
                        : id === "+install" ? App.openUi("install-models") : Chat.chooseModel(id)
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
        id: chatProjectMenu
        menuWidth: 340
        items: [{ section: qsTr("Проекты этого чата"), id: "" }].concat(Chat.chatProjectChoices)
        onChosen: (id) => Chat.toggleChatProject(id)
        function openAt(item) { anchor = item; open() }
    }
    ContextSheet { id: contextSheet }
    SandboxSheet { id: sandboxSheet }
    TasksSheet { id: tasksSheet }
    GoalSheet { id: goalSheet }
    RenameDialog { id: renameDialog }
    ConfirmDialog { asker: Panes }

    Connections {
        target: Goal
        function onOpenRequested() { goalSheet.open() }
    }

    // ---------- keyboard: this window's (a Shortcut is its window's) ----------

    Shortcut { sequence: "Ctrl+N"; onActivated: { Panes.newChat(); paneArea.focusInput() } }
    Shortcut { sequence: "Ctrl+L"; onActivated: paneArea.focusInput() }
    Shortcut { sequence: "Ctrl+\\"; onActivated: Panes.split() }
    Shortcut { sequence: "Ctrl+W"; onActivated: Panes.closeActive() }
    Shortcut { sequence: "Ctrl+Shift+N"; onActivated: App.newWindow() }
    Shortcut { sequence: "F2"; enabled: Chat.currentId !== ""; onActivated: renameDialog.openFor(Chat.currentId) }

    // ---------- resizing a frameless window from its edges ----------

    component Edge: MouseArea {
        property int edges
        visible: !root.mac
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
