import QtQuick
import QtQuick.Controls.Basic

// The conversation: a centred reading column; follows new output while you are at the bottom.
ListView {
    id: list
    readonly property int column: Math.min(780, width - 48)
    property bool follow: true
    property bool autoScroll: false
    property real reserve: 0  // the approval card's room at the top: the first messages scroll out from under it

    model: Chat.messageModel
    spacing: Theme.gap.xl5
    topMargin: 28 + reserve
    // a conversation shorter than the view sits below the card; a longer one stays where it is
    onTopMarginChanged: if (contentHeight + topMargin + bottomMargin <= height) contentY = -topMargin
    bottomMargin: 24
    clip: true
    // the conversation goes out softly at the edge it scrolls under, as every list does (EdgeFade.qml; the user,
    // 2026-12-10: «Беседа чата и редактор кода пока уходят под край резко» - Д15.8); the processor's way - EdgeShade
    layer.enabled: Theme.effects
    layer.effect: EdgeFade { scrolled: list }
    EdgeShade { parent: list; scrolled: list }
    // rows this far out of view stay laid out, so their heights are real: a list of estimates moves under the reader
    cacheBuffer: 20000
    // a row that leaves is used again for one that comes in, not made anew (2026-11-05: the longest frames while
    // scrolling a 1000-message chat at 2560×1400 went from ~25 ms to ~15); it forgets its old message (reused())
    reuseItems: true
    // no current row: the list's highlight - unused, but there - crept towards it (the first row) across estimated
    // heights after every answer, and the window drew ~60 frames a second for minutes (24.5)
    currentIndex: -1
    highlightFollowsCurrentItem: false
    boundsBehavior: Flickable.StopAtBounds
    flickDeceleration: 4000

    ScrollBar.vertical: ThinScrollBar {}

    delegate: Item {
        id: slot
        required property int index
        required property var model
        width: list.width
        height: loader.height
        // after a theme switch a row is rendered again once in sight - on screen or within a screen of it (24.3)
        readonly property bool inSight: y + height > list.contentY - list.height && y < list.contentY + 2 * list.height
        // on the screen itself: a video in the row plays only then (2026-11-27, «лаги при прокрутке»)
        readonly property bool onScreen: y + height > list.contentY && y < list.contentY + list.height
        onInSightChanged: if (inSight) Chat.restyleRow(index)
        Component.onCompleted: if (inSight) Chat.restyleRow(index)
        Connections {
            target: Chat
            function onRestyling() { if (slot.inSight) Chat.restyleRow(slot.index) }
        }
        // the last row grows while an answer streams: its end stays in view
        onHeightChanged: if (list.follow && index === list.count - 1) Qt.callLater(list.keepAtEnd)
        ListView.onReused: {
            if (loader.item && loader.item.reused)
                loader.item.reused()
            if (inSight)
                Chat.restyleRow(index)
        }
        Loader {
            id: loader
            x: (slot.width - list.column) / 2
            width: list.column
            // while the model resets, a delegate may outlive its row for a moment
            sourceComponent: !slot.model ? null
                             : slot.model.role === "user" ? userMessage
                             : slot.model.role === "hub" ? hubNote
                             : slot.model.role === "error" ? errorMessage : assistantMessage
            onLoaded: {
                item.row = Qt.binding(() => slot.model)
                item.rowIndex = Qt.binding(() => slot.index)
                if ("onScreen" in item)
                    item.onScreen = Qt.binding(() => slot.onScreen)
            }
        }
    }
    Component { id: userMessage; UserMessage {} }
    Component { id: hubNote; HubNote {} }
    Component { id: assistantMessage; AssistantMessage {} }
    Component { id: errorMessage; ErrorMessage {} }

    // How far the last message's bottom is below the view (Infinity: that row is not laid out at all).
    function endGap() {
        const last = itemAtIndex(count - 1)
        return last ? last.y + last.height + bottomMargin - height - contentY : Infinity
    }
    // Keeps the last message's bottom in view by moving just the missing distance. It follows the last row's growth
    // and new rows, not contentHeight, and never asks positionViewAtEnd() when that row is laid out: the heights of
    // rows out of view are estimates, positionViewAtEnd() changed them, contentHeight changed, and it ran again -
    // forever, the window busy even with nothing streaming (a long chat with tool calls).
    function toEnd() {
        autoScroll = true
        const gap = endGap()
        if (gap === Infinity) {
            if (count > 0)
                positionViewAtEnd()
        } else if (gap > 1) {
            contentY += gap
        }
        autoScroll = false
    }
    // Only the reader scrolling up stops the following; being at the end again starts it. The list also moves
    // contentY itself (a new row, a corrected estimate): that never stops it. Nor does a move of the empty list -
    // nobody scrolls that: the approval card's room moved it while a chat loaded, and the chat opened at its top.
    property real lastY: 0
    onContentYChanged: {
        if (!autoScroll) {
            if (endGap() <= 40)
                follow = true
            else if (contentY < lastY - 0.5 && count > 0)
                follow = false
        }
        lastY = contentY
    }
    onCountChanged: if (follow) Qt.callLater(keepAtEnd)
    function keepAtEnd() { if (follow) toEnd() }  // asked for a moment ago: the reader may have scrolled up since (Ч54)
    function goToEnd() {
        follow = true
        toEnd()
        Qt.callLater(keepAtEnd)  // a last row that was not laid out has its own height only now
    }
    Connections {
        target: Chat
        function onCurrentChanged() { list.follow = true }
        function onMessageSent() { list.goToEnd() }  // one's own message and its answer are what is wanted now (Ч54)
    }
    // the way back from a place further up (Ч54: there was none but the wheel). The keyboard stays in the input
    AbstractButton {
        id: down
        objectName: "chatToEnd"
        parent: list
        z: 5
        visible: !list.follow && list.count > 0
        x: (list.width + list.column) / 2 - width
        y: list.height - list.bottomMargin + 12 - height
        width: 34
        height: 34
        focusPolicy: Qt.NoFocus
        hoverEnabled: true
        onClicked: list.goToEnd()
        background: Rectangle {
            radius: height / 2
            color: down.hovered ? Qt.tint(Theme.p.popup, Theme.p.item_hover) : Theme.p.popup
            border.color: Theme.p.hairline_strong
            SoftShadow {}
        }
        contentItem: Item { Icon { anchors.centerIn: parent; name: "chevron-down"; size: 16; tint: Theme.p.text } }
        ToolTip.visible: hovered
        ToolTip.delay: 600
        ToolTip.text: qsTr("К последнему сообщению")
    }

    // (70.2) the empty new chat: what can be done right now - unless the person put the cards away
    Flickable {
        objectName: "scenariosView"
        parent: list  // over the list, not inside its content: it fills the view and scrolls on its own
        z: 4
        visible: list.count === 0 && !Chat.chatReading && !Scenarios.hidden && Scenarios.cards.length > 0
        anchors.fill: parent
        anchors.bottomMargin: list.bottomMargin
        contentHeight: Math.max(height, scenarioCards.height + 48)
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ThinScrollBar {}
        ScenarioCards {
            id: scenarioCards
            room: Math.min(860, parent.width - 48)
            x: (parent.width - width) / 2
            y: Math.max(24, (parent.height - height) / 2)
        }
    }
    Column {
        anchors.centerIn: parent
        objectName: "emptyChat"
        visible: list.count === 0 && !Chat.chatReading && (Scenarios.hidden || Scenarios.cards.length === 0)  // Ч73
        spacing: Theme.gap.lg
        Icon { name: "chat"; size: 28; tint: Theme.p.faint; anchors.horizontalCenter: parent.horizontalCenter }
        Text {
            text: qsTr("Новый разговор")
            color: Theme.p.text_soft
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.xl2
            font.weight: Font.Light  // a large heading: Inter's light face (Д1.6)
            anchors.horizontalCenter: parent.horizontalCenter
        }
        Text {
            text: qsTr("Выберите модель внизу и спросите что-нибудь")
            color: Theme.p.faint
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.md
            anchors.horizontalCenter: parent.horizontalCenter
        }
    }
}
