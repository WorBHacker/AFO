import QtQuick
import QtQuick.Controls.Basic

// The open chat's approval requests as a card over the top of its conversation (D38), as wide as the reading
// column: oldest first, "1 из N", the next one after an answer. The conversation under it neither moves nor dims.
// It slides in and out; a new request takes the keyboard unless the user is typing a message.
Item {
    id: banner
    objectName: "approvalBanner"
    property real column: 780
    property real room: 600  // the height the card may take: from its top to the composer
    // (66.2) "chats": over an area's conversation (ChatArea.qml), its place's card; "agent": over the agent's task
    // (66.6: AgentArea.qml, its place's too - each area of the agent its task's card)
    property string where: "chats"
    // a project's session open in «Проекты» too: without its card a Claude Code session there seemed stuck (2026-10-28);
    // (66.3) a chat's own window shows its chats whatever the main window's mode; (66.5) the area shows the chat -
    // not another mode's view in its place -, the agent's card while its area shows the agent
    readonly property bool here: Chat.shows === (where === "agent" ? "agent" : "chat")
    readonly property bool wanted: Approvals.cardCount > 0 && here
    property var shown: ({})  // kept while the card fades out after the last answer
    signal finished()  // the last request is answered: the keyboard goes back to the composer

    width: column
    height: card.implicitHeight
    visible: opacity > 0
    opacity: wanted ? 1 : 0
    // on its way out it takes no click and no key: else the next mode's switch under it lost its click (Д1.5)
    enabled: wanted
    transform: Translate { y: banner.wanted ? 0 : -12; Behavior on y { NumberAnimation { duration: Theme.move.slow; easing.type: Easing.OutCubic } } }
    Behavior on opacity { NumberAnimation { duration: Theme.move.slow } }

    function follow() {
        const next = Approvals.card
        const had = shown && shown.id ? shown.id : ""
        if (next && next.id) {
            shown = next
            // the keyboard: in the active area only - a request in the chat beside does not take it from the one read
            if (next.id !== had && banner.here && Panes.activePlace === Chat && !banner.typing())
                Qt.callLater(card.forceActiveFocus)
        } else if (had && card.activeFocus) {
            banner.finished()
        }
    }
    // a message being written keeps the keyboard: an empty composer or no text field gives it to the card
    function typing() {
        const item = Window.activeFocusItem
        return !!item && item.hasOwnProperty("cursorPosition") && item.text !== undefined && item.text !== ""
    }
    Connections {
        target: Approvals
        function onHereChanged() { banner.follow() }
    }
    Component.onCompleted: follow()

    SoftShadow {}
    ApprovalCard {
        id: card
        objectName: banner.where === "agent" ? "agentApprovalCard" : "chatApprovalCard"
        width: parent.width
        height: implicitHeight
        request: banner.shown
        position: Approvals.cardCount > 1 ? qsTr("1 из %1").arg(Approvals.cardCount) : ""
        // all of it: up to half the window, and the card ends above the composer (the rest of it is ~300px)
        previewMax: Math.min((banner.parent ? banner.parent.height : 800) * 0.5, banner.room - 300)
    }
}
