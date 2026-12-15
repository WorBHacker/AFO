import QtQuick

// (66.6) A place's agent: its task or its new task's form (AgentView), and the card of its task's requests over its
// top (D38). Made for the place in a QML context of its own (app/ui/areas.py), where `Autonomy`, `Schedules` and
// `Approvals` are the place's: two areas of the agent side by side, each with its own task, form and card. It stands
// in the host of its place's area (PaneArea.qml) while that shows the agent.
Item {
    id: place
    objectName: "agentPlace"
    anchors.fill: parent

    AgentView {
        anchors.fill: parent
        reserveTop: approvalBanner.visible ? approvalBanner.height + 10 : 0
    }
    ApprovalBanner {
        id: approvalBanner
        objectName: "agentApprovalBanner"
        where: "agent"
        z: 2
        column: Math.min(780, parent.width - 48)
        x: (parent.width - width) / 2
        y: 10
        room: parent.height - y - 130
    }
}
