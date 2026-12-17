import QtQuick
import QtQuick.Controls.Basic

// «Капсула дел» (Design.md, Д3.2): in the middle of the title bar, what AFO is doing now (Activity.now) - an answer
// being written, an agent at work, a picture, a download, someone waiting for the person - with «ещё N» when more goes
// on, and how far it is as a thin line at its bottom. Its number, in the colour of «внимание», counts what waits for the
// person (the shield's count, before). A click: the list of it all under it (ActivityPopup). Its mark is the scene of
// what it says (Д5.2): the cup of tea of an answer, the jar of a download filling, the cat watching while someone waits,
// the cat asleep when nothing goes on.
AbstractButton {
    id: capsule
    objectName: "activityCapsule"
    readonly property var now: Activity.now
    readonly property color tone: now.tone === "error" ? Theme.p.error : now.tone === "warn" ? Theme.p.warn
                                                                                              : Theme.p.text_soft
    implicitHeight: 32
    hoverEnabled: true
    text: now.text

    background: ButtonGlass {  // glass (Д15.8); someone waits for the person - its hairline says so
        hovered: capsule.hovered
        down: capsule.down
        line: Activity.waiting > 0 ? Theme.p.warn : Theme.p.hairline_strong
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
        Scene {
            id: mark
            objectName: "activityScene"
            x: 8
            anchors.verticalCenter: parent.verticalCenter
            size: 22  // a scene reads from 22 points: the cat at 18 was a blot
            drawing: capsule.now.scene || "cat-sleep"
            running: !!capsule.now.busy
            percent: capsule.now.percent
            icon: capsule.now.icon
            tint: capsule.now.tone === "" ? Theme.p.muted : capsule.tone
            live: capsule.now.tone === "" ? Theme.p.accent : capsule.tone
        }
        Text {
            objectName: "activityText"
            x: mark.x + mark.width + 8
            width: Math.max(0, (extra.visible ? extra.x - 6 : parent.width - 12) - x)
            anchors.verticalCenter: parent.verticalCenter
            elide: Text.ElideRight
            text: capsule.text
            textFormat: Text.PlainText
            color: capsule.now.tone === "" ? Theme.p.text_soft : capsule.tone
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.md
        }
        Row {
            id: extra
            visible: capsule.now.more > 0 || Activity.waiting > 1  // not by its children: they are seen only when it is
            anchors.right: parent.right
            anchors.rightMargin: 8
            anchors.verticalCenter: parent.verticalCenter
            spacing: Theme.gap.sm
            Text {
                id: more
                objectName: "activityMore"
                visible: capsule.now.more > 0
                // what goes on besides: beside who waits «ещё 1» read as one more waiting, by the badge «2» (Д16.5)
                text: Activity.waiting > 0 ? qsTr("идёт %1").arg(capsule.now.more) : qsTr("ещё %1").arg(capsule.now.more)
                textFormat: Text.PlainText
                color: Theme.p.faint
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.sm
                anchors.verticalCenter: parent.verticalCenter
            }
            Rectangle {
                id: count
                objectName: "activityWaiting"
                visible: Activity.waiting > 1  // one waits: its own words say it, «Ждут вас» and how many - more (Д3.2б)
                width: Math.max(18, number.implicitWidth + 10)
                height: 18
                radius: height / 2
                color: Theme.p.warn
                anchors.verticalCenter: parent.verticalCenter
                Text {
                    id: number
                    anchors.centerIn: parent
                    text: Activity.waiting
                    textFormat: Text.PlainText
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
