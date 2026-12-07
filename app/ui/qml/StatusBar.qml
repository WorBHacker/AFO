import QtQuick
import QtQuick.Controls.Basic

// 26px: the hub and its port, the active model; on the right the loaded local model, VRAM, Windows' commit charge and
// the GPU. Its short messages, downloads, «Видеокарта отдана», the session's cost and Claude Code's limits went to the
// title bar's capsule (Design.md, Д3.2).
Rectangle {
    id: bar
    height: 26
    color: Theme.p.panel
    Rectangle { width: parent.width; height: 1; color: Theme.p.hairline }

    function hubColour(state) {
        return state === "up" ? Theme.p.ok : state === "lost" ? Theme.p.warn
               : state === "connecting" ? Theme.p.muted : Theme.p.error
    }

    component Small: Text {
        color: Theme.p.muted
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.sm
        anchors.verticalCenter: parent ? parent.verticalCenter : undefined
    }

    Row {
        id: left
        x: 12
        height: parent.height
        spacing: Theme.gap.lg
        // the right side of the bar stays whole: here the model's name gives way
        readonly property real room: right.x - x - 16 - 82 - hubLabel.implicitWidth
        Rectangle {
            width: 7; height: 7; radius: height / 2
            color: bar.hubColour(App.hubState)
            anchors.verticalCenter: parent.verticalCenter
        }
        Small {
            id: hubLabel
            text: qsTr("Хаб %1").arg(App.hubPort)
            HoverHandler { id: hubHover }
            ToolTip.visible: hubHover.hovered
            ToolTip.text: App.hubTooltip
        }
        Separator { anchors.verticalCenter: parent.verticalCenter }
        Icon { name: App.modelCloud ? "cloud" : "cpu"; size: 13; anchors.verticalCenter: parent.verticalCenter }
        Small {
            id: modelLabel
            objectName: "statusModel"
            width: Math.max(0, Math.min(implicitWidth, left.room))
            elide: Text.ElideRight
            text: App.modelName
            HoverHandler { id: modelHover }
            ToolTip.visible: modelHover.hovered && truncated
            ToolTip.text: text
        }
    }

    Row {
        id: right
        objectName: "statusRight"
        anchors.right: parent.right
        anchors.rightMargin: 12
        height: parent.height
        spacing: Theme.gap.lg
        HoverHandler { id: machineHover }
        ToolTip.visible: machineHover.hovered && App.status.details !== ""
        ToolTip.text: App.status.details
        Icon { name: "cpu"; size: 13; anchors.verticalCenter: parent.verticalCenter }
        Small { text: App.status.local; width: Math.min(implicitWidth, bar.width * 0.14); elide: Text.ElideRight }
        Separator { anchors.verticalCenter: parent.verticalCenter }
        Meter {
            label: "VRAM"
            value: App.status.vram
            valueText: App.status.vramText
            anchors.verticalCenter: parent.verticalCenter
        }
        Separator { anchors.verticalCenter: parent.verticalCenter }
        Meter {
            label: qsTr("Память")
            value: App.status.commit
            valueText: App.status.commitText
            warn: App.status.commitWarn
            anchors.verticalCenter: parent.verticalCenter
        }
        Separator { anchors.verticalCenter: parent.verticalCenter; visible: App.status.gpu !== "" }
        Icon { name: "bolt"; size: 13; visible: App.status.gpu !== ""; anchors.verticalCenter: parent.verticalCenter }
        Small { text: App.status.gpu; visible: text !== "" }
    }
}
