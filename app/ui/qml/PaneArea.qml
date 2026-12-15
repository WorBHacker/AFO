import QtQuick
import QtQuick.Controls.Basic

// (66.2) The window's chats side by side: an area for each place (Panes.placeModel), in its order, in columns - two to a
// column at most, the extra ones in the last columns. An area is `least` wide at least: when they do not all fit in a
// row they stand two to a column, one under the other. The lines between them are dragged; a double click - even
// again. A chat dragged from the list onto an area's half opens beside it on that side.
// (66.3) The window's places are `Panes` (app/ui/pane_group.py): the main window's, or a chat's own window's - each
// window lays out its own; the shares the lines were dragged to are kept there, and come back after a restart.
// (66.5) An area shows its place's chat - or, in the main window, a mode's own view: the project, the agent, the
// Studio (the place's `shows`), in the area's `host`. (66.6) The agent's is the place's own (AgentArea.qml), made in
// its host once it shows the agent; (66.7) so is its project's (ProjectArea.qml): two projects side by side, or two
// files of one; (66.8) and its Studio (StudioArea.qml): two Studios side by side - the main window's first area has
// its own made at once, as the window's one Studio was.
Item {
    id: panes
    objectName: "paneArea"
    signal modelMenuRequested(Item anchor)
    signal effortMenuRequested(Item anchor)
    signal projectMenuRequested(Item anchor)
    signal contextRequested()
    signal fillRequested()
    signal boardRequested()
    signal reviewRequested()
    // (66.7) a project's view asks the window for its sheets: the folder dialog, the project's settings, the card
    signal projectAddRequested()
    signal projectSettingsRequested()
    signal cardEditRequested(string text, bool draft)
    signal exportRequested(Item anchor)
    // (66.8) the navigator's empty room, in this layout's points (Main.qml): a Studio alone in the window has its form
    // there (Д4.1)
    property rect navigatorRoom: Qt.rect(0, 0, 0, 0)

    readonly property int least: 480
    readonly property int count: Panes.count
    readonly property int columns: count <= 1 ? 1
                                   : Math.max(Math.ceil(count / 2), Math.min(count, Math.floor(width / least)))
    // each column's share of the width, and each column's share of its height for its top area - while there are
    // as many columns as values; none: even. Another count of areas evens them (PaneGroup.arrange)
    readonly property var shares: Panes.shares
    readonly property var splits: Panes.splits

    // the active place's area: Ctrl+L, the model's menu by the keyboard - when it shows its chat
    readonly property Item activeArea: {
        const active = Panes.activePlace
        for (let i = 0; i < slots.count; ++i) {
            const slot = slots.itemAt(i)
            if (slot && slot.pane === active)
                return slot.shows === "chat" ? slot.area : null
        }
        return null
    }
    // `made` counts the slots made and gone: a binding over `editorHostOf` looks again then (itemAt is no property
    // it could watch)
    property int made: 0
    // (66.7) where a tab's CodeEditor stands: in the project's view of the area whose place (by its number) shows it
    // - null, none
    function editorHostOf(number) {
        made
        for (let i = 0; i < slots.count; ++i) {
            const slot = slots.itemAt(i)
            if (slot && number >= 0 && slot.pane && slot.pane.number === number && slot.project)
                return slot.shows === "projects" ? slot.project.editorHost : null
        }
        return null
    }
    function focusInput() { if (activeArea) activeArea.focusInput() }
    // the keyboard follows the active area: another one chosen in the list, opened beside, the one beside closed - its
    // input takes the keys, unless a press in the area gave them to something of its own already. A menu or a sheet
    // over the window keeps them while it is open: then once it has given them back (a menu gives them to where they
    // were before it - the other area's input), for a few seconds at most
    property int tries: 0
    function follow() {
        if (!activeArea || activeArea.activeFocus)
            return
        for (let item = Window.activeFocusItem; item; item = item.parent) {
            if (item === Overlay.overlay) {
                if (++tries < 30)
                    again.restart()
                return
            }
        }
        activeArea.focusInput()
    }
    Timer { id: again; interval: 100; onTriggered: panes.follow() }
    Connections {
        target: Panes
        function onActiveChanged() { panes.tries = 0; Qt.callLater(panes.follow) }
    }

    // how many areas each column holds: the extra ones in the last columns
    function lanes() {
        const out = []
        let left = count
        for (let c = 0; c < columns; ++c) {
            const here = Math.floor(left / (columns - c))
            out.push(here)
            left -= here
        }
        return out
    }
    function cellOf(index) {
        const all = lanes()
        let at = index
        for (let c = 0; c < all.length; ++c) {
            if (at < all[c])
                return { column: c, row: at, rows: all[c] }
            at -= all[c]
        }
        return { column: 0, row: 0, rows: 1 }
    }
    function shareOf(c) { return shares.length === columns ? shares[c] : 1 / columns }
    function leftOf(c) {
        let x = 0
        for (let i = 0; i < c; ++i)
            x += shareOf(i)
        return Math.round(x * width)
    }
    function splitOf(c) { return splits.length === columns ? splits[c] : 0.5 }

    // ---------- a chat dragged from the list ----------
    property var drop: null  // { slot, before } under the dragged chat
    function hoverAt(point) {
        drop = null
        if (!visible)
            return
        const at = mapFromItem(null, point.x, point.y)
        for (let i = 0; i < slots.count; ++i) {
            const slot = slots.itemAt(i)
            if (slot && at.x >= slot.x && at.x < slot.x + slot.width && at.y >= slot.y && at.y < slot.y + slot.height) {
                drop = { slot: slot, before: at.x < slot.x + slot.width / 2 }
                return
            }
        }
    }
    function dropAt(chatId, point) {
        hoverAt(point)
        if (drop)
            App.dropChat(chatId, drop.slot.pane, drop.before)
        drop = null
    }

    Repeater {
        id: slots
        model: Panes.placeModel
        onItemAdded: panes.made++
        onItemRemoved: panes.made++
        delegate: Item {
            id: slot
            required property QtObject pane
            required property int index
            readonly property string shows: pane ? pane.shows : "chat"
            readonly property bool active: Panes.activePlace === pane
            property alias host: host
            readonly property var cell: panes.cellOf(index)
            readonly property real upper: Math.round(panes.splitOf(cell.column) * panes.height)  // the top area's height
            objectName: "paneSlot"
            x: panes.leftOf(cell.column)
            width: panes.leftOf(cell.column + 1) - x
            y: cell.row === 0 ? 0 : upper
            height: cell.rows === 1 ? panes.height : cell.row === 0 ? upper : panes.height - upper
            property Item area: null
            property Item agent: null  // (66.6) its place's agent: its task or its new task's form
            property Item project: null  // (66.7) its place's project: the overview, a file, its terminals
            property Item studio: null  // (66.8) its place's Studio: its form and its canvas
            function wantViews() {
                if (slot.shows === "agent" && !slot.agent)
                    slot.agent = Areas.makeView(slot, host, slot.pane, "agent")
                if (slot.shows === "projects" && !slot.project)
                    slot.project = Areas.makeView(slot, host, slot.pane, "projects")
                // the main window's first area: at once, as the window's one Studio was - the first «Студия» at once
                if ((slot.shows === "studio" || (Panes.main && slot.index === 0)) && !slot.studio)
                    slot.studio = Areas.makeView(slot, host, slot.pane, "studio")
            }
            Component.onCompleted: { area = Areas.make(slot, pane); wantViews() }
            onShowsChanged: wantViews()
            Binding {  // its chat's area while it shows the chat
                target: slot.area
                when: slot.area !== null
                property: "visible"
                value: slot.shows === "chat"
            }
            Binding {  // and its agent while it shows the agent
                target: slot.agent
                when: slot.agent !== null
                property: "visible"
                value: slot.shows === "agent"
            }
            Binding {  // and its project while it shows the project
                target: slot.project
                when: slot.project !== null
                property: "visible"
                value: slot.shows === "projects"
            }
            Binding {  // and its Studio while it shows the Studio
                target: slot.studio
                when: slot.studio !== null
                property: "visible"
                value: slot.shows === "studio"
            }
            Binding {  // its form in the navigator's room while it is alone in the window
                target: slot.studio
                when: slot.studio !== null
                property: "room"
                value: panes.navigatorRoom
            }
            // (66.5) a mode's own view - the place's, put here: under a head of its own beside other areas
            Item {
                id: host
                objectName: "paneHost"
                visible: slot.shows !== "chat"
                y: hostHead.visible ? hostHead.height : 0
                width: parent.width
                height: parent.height - y
            }
            Item {
                id: hostHead
                objectName: "hostHead"
                visible: slot.shows !== "chat" && Panes.count > 1
                width: parent.width
                height: 40
                Text {
                    objectName: "hostTitle"
                    x: 18
                    width: Math.max(0, hostClose.x - x - 8)
                    anchors.verticalCenter: parent.verticalCenter
                    text: slot.shows === "projects" ? (slot.pane.projects.currentName || qsTr("Проекты"))
                          : slot.shows === "agent" ? (slot.pane.agent.task.goal || qsTr("Автономный агент"))
                          : slot.shows === "studio" ? qsTr("Студия") : ""
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    color: slot.active ? Theme.p.text : Theme.p.text_soft
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                    font.weight: slot.active ? Font.DemiBold : Font.Normal
                }
                IconButton {
                    id: hostClose
                    objectName: "hostClose"
                    anchors.right: parent.right
                    anchors.rightMargin: 8
                    anchors.verticalCenter: parent.verticalCenter
                    iconName: "close"
                    tip: Theme.keys(qsTr("Закрыть эту часть окна (Ctrl+W)"))
                    onClicked: App.closePane(slot.pane)
                }
                Rectangle {
                    anchors.bottom: parent.bottom
                    width: parent.width
                    height: 1
                    color: Theme.p.hairline
                }
            }
            Rectangle {  // the active one of several: framed, as a chat's area is
                objectName: "hostFrame"
                z: 3
                visible: slot.shows !== "chat" && Panes.count > 1 && slot.active
                anchors.fill: parent
                anchors.margins: 3
                radius: Theme.radius.lg
                color: "transparent"
                border.width: 1.5
                border.color: Theme.p.accent
                opacity: 0.6
            }
            MouseArea {  // a press in it makes it the active one; the press goes on to what is under it
                z: 4
                visible: slot.shows !== "chat"
                anchors.fill: parent
                acceptedButtons: Qt.AllButtons
                onPressed: (mouse) => {
                    App.activatePane(slot.pane)
                    mouse.accepted = false
                }
            }
            Connections {
                target: slot.project
                function onAddRequested() { panes.projectAddRequested() }
                function onSettingsRequested() { panes.projectSettingsRequested() }
                function onCardEditRequested(text, draft) { panes.cardEditRequested(text, draft) }
                function onExportRequested(anchor) { panes.exportRequested(anchor) }
            }
            Connections {
                target: slot.area
                function onModelMenuRequested(anchor) { panes.modelMenuRequested(anchor) }
                function onEffortMenuRequested(anchor) { panes.effortMenuRequested(anchor) }
                function onProjectMenuRequested(anchor) { panes.projectMenuRequested(anchor) }
                function onContextRequested() { panes.contextRequested() }
                function onFillRequested() { panes.fillRequested() }
                function onBoardRequested() { panes.boardRequested() }
                function onReviewRequested() { panes.reviewRequested() }
            }
        }
    }

    // the lines between the columns: dragged left and right, a double click - even again
    Repeater {
        model: panes.columns - 1
        delegate: MouseArea {
            id: line
            required property int index
            objectName: "paneLine"
            z: 5
            x: panes.leftOf(index + 1) - 4
            width: 8
            height: panes.height
            hoverEnabled: true
            cursorShape: Qt.SizeHorCursor
            onPositionChanged: (mouse) => {
                if (!pressed)
                    return
                const left = panes.leftOf(index), right = panes.leftOf(index + 2)
                const least = Math.min(panes.least, (right - left) * 0.3)
                const at = Math.max(left + least, Math.min(right - least, mapToItem(panes, mouse.x, 0).x))
                const next = []
                for (let c = 0; c < panes.columns; ++c)
                    next.push(panes.shareOf(c))
                next[index] = (at - left) / panes.width
                next[index + 1] = (right - at) / panes.width
                Panes.shares = next
            }
            onDoubleClicked: Panes.shares = []
            Rectangle {
                x: 4
                width: 1
                height: parent.height
                color: line.containsMouse || line.pressed ? Theme.p.accent : Theme.p.hairline
            }
            ToolTip.visible: containsMouse && !pressed
            ToolTip.delay: 800
            ToolTip.text: qsTr("Потяните влево или вправо. Двойной щелчок — поровну")
        }
    }
    // and between the two areas of a column: up and down
    Repeater {
        model: panes.columns
        delegate: MouseArea {
            id: across
            required property int index
            objectName: "paneLineAcross"
            visible: panes.lanes()[index] === 2
            z: 5
            x: panes.leftOf(index)
            y: Math.round(panes.splitOf(index) * panes.height) - 4
            width: panes.leftOf(index + 1) - x
            height: 8
            hoverEnabled: true
            cursorShape: Qt.SizeVerCursor
            onPositionChanged: (mouse) => {
                if (!pressed)
                    return
                const least = Math.min(200, panes.height * 0.3)
                const at = Math.max(least, Math.min(panes.height - least, mapToItem(panes, 0, mouse.y).y))
                const next = []
                for (let c = 0; c < panes.columns; ++c)
                    next.push(panes.splitOf(c))
                next[index] = at / panes.height
                Panes.splits = next
            }
            onDoubleClicked: Panes.splits = []
            Rectangle {
                y: 4
                width: parent.width
                height: 1
                color: across.containsMouse || across.pressed ? Theme.p.accent : Theme.p.hairline
            }
            ToolTip.visible: containsMouse && !pressed
            ToolTip.delay: 800
            ToolTip.text: qsTr("Потяните вверх или вниз. Двойной щелчок — поровну")
        }
    }

    // where a chat dragged from the list would open: the half of an area it is over
    Rectangle {
        objectName: "paneDrop"
        z: 6
        visible: panes.drop !== null
        x: panes.drop ? panes.drop.slot.x + (panes.drop.before ? 0 : panes.drop.slot.width / 2) : 0
        y: panes.drop ? panes.drop.slot.y : 0
        width: panes.drop ? panes.drop.slot.width / 2 : 0
        height: panes.drop ? panes.drop.slot.height : 0
        radius: Theme.radius.lg
        color: Qt.alpha(Theme.p.accent, 0.12)
        border.width: 1.5
        border.color: Qt.alpha(Theme.p.accent, 0.6)
    }
}
