import QtQuick
import QtQuick.Controls.Basic

// «Капсула дел» (Design.md, Д3.2): in the middle of the title bar, what AFO is doing now (Activity.now) - an answer
// being written, an agent at work, a picture, a download, someone waiting for the person - with «ещё N» when more goes
// on, and how far it is as a thin line at its bottom. Its number, in the colour of «внимание», counts what waits for the
// person (the shield's count, before). A click: the list of it all under it (ActivityPopup). Д5's scenes will take the
// place of its mark; till then a mark, and a dot that breathes while something goes on.
AbstractButton {
    id: capsule
    objectName: "activityCapsule"
    readonly property var now: Activity.now
    readonly property color tone: now.tone === "error" ? Theme.p.error : now.tone === "warn" ? Theme.p.warn
                                                                                              : Theme.p.text_soft
    implicitHeight: 32
    hoverEnabled: true
    text: now.text

    background: Rectangle {
        radius: height / 2
        color: capsule.hovered || capsule.down ? Theme.p.card_hover : Theme.p.card
        border.color: Activity.waiting > 0 ? Theme.p.warn : Theme.p.hairline
        clip: true
        Rectangle {  // how far the one said is
            objectName: "activityProgress"
            visible: capsule.now.percent >= 0
            anchors.bottom: parent.bottom
            x: parent.radius
            width: (parent.width - 2 * parent.radius) * Math.max(0, Math.min(1, capsule.now.percent / 100))
            height: 2
            color: Theme.p.accent
        }
    }

    contentItem: Item {
        Item {
            id: mark
            x: 12
            width: 14
            height: 14
            anchors.verticalCenter: parent.verticalCenter
            Icon {
                visible: !capsule.now.busy
                name: capsule.now.icon
                size: 14
                tint: capsule.now.tone === "" ? Theme.p.muted : capsule.tone
            }
            Rectangle {
                id: dot
                objectName: "activityBusy"
                visible: capsule.now.busy
                anchors.centerIn: parent
                width: 8; height: 8; radius: height / 2
                color: Theme.p.accent
                Pulse { target: dot; running: dot.visible }
            }
        }
        Text {
            objectName: "activityText"
            x: mark.x + mark.width + 8
            width: Math.max(0, (extra.visible ? extra.x - 6 : parent.width - 12) - x)
            anchors.verticalCenter: parent.verticalCenter
            elide: Text.ElideRight
            text: capsule.text
            color: capsule.now.tone === "" ? Theme.p.text_soft : capsule.tone
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.md
        }
        Row {
            id: extra
            visible: capsule.now.more > 0 || Activity.waiting > 0  // not by its children: they are seen only when it is
            anchors.right: parent.right
            anchors.rightMargin: 8
            anchors.verticalCenter: parent.verticalCenter
            spacing: Theme.gap.sm
            Text {
                id: more
                objectName: "activityMore"
                visible: capsule.now.more > 0
                text: qsTr("ещё %1").arg(capsule.now.more)
                color: Theme.p.faint
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.sm
                anchors.verticalCenter: parent.verticalCenter
            }
            Rectangle {
                id: count
                objectName: "activityWaiting"
                visible: Activity.waiting > 0
                width: Math.max(18, number.implicitWidth + 10)
                height: 18
                radius: height / 2
                color: Theme.p.warn
                anchors.verticalCenter: parent.verticalCenter
                Text {
                    id: number
                    anchors.centerIn: parent
                    text: Activity.waiting
                    color: Theme.p.on_accent
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.xs
                    font.weight: Font.DemiBold
                }
            }
        }
    }

    ToolTip.visible: hovered
    ToolTip.delay: 600
    ToolTip.text: qsTr("Что сейчас делает AFO — щёлкните, чтобы увидеть всё")
}
