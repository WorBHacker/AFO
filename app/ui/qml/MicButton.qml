import QtQuick
import QtQuick.Controls.Basic

// (68.3) The microphone's button beside the composer: at rest - the microphone; while it records - the stop square
// in a ring that breathes with the voice (`level`, 0..1: app/ui/mic.py); while the phrase is heard - the dots of a
// wait. `phase`: "", "recording", "hearing". A press records, a second press ends it. `busy` - the phrase is being
// heard: the dots, no press (a button's wait, as PlainButton's - Д10.3).
AbstractButton {
    id: button
    property string phase: ""
    property real level: 0
    property string tip
    property bool busy: phase === "hearing"
    readonly property bool recording: phase === "recording"
    implicitWidth: 32
    implicitHeight: 32
    hoverEnabled: true
    enabled: !busy
    background: Bead {
        fill: button.hovered ? Qt.tint(Theme.p.glass_button, Theme.p.item_hover) : "transparent"
        edge: button.hovered || button.recording ? Theme.p.hairline : "transparent"
        lit: button.hovered
    }
    Rectangle {  // the voice: the louder, the wider the ring
        objectName: "micRing"
        anchors.centerIn: parent
        visible: button.recording
        width: button.width * (0.8 + 0.45 * Math.min(1, button.level * 2))
        height: width
        radius: width / 2
        color: "transparent"
        border.color: Theme.p.error
        border.width: 2
        opacity: 0.75
    }
    contentItem: Item {
        Icon {
            anchors.centerIn: parent
            visible: !button.busy
            name: button.recording ? "stop" : "mic"
            tint: button.recording ? Theme.p.error : button.hovered ? Theme.p.text : Theme.p.muted
        }
        DotLoader { anchors.centerIn: parent; visible: button.busy; size: "md" }
    }
    ToolTip.visible: tip !== "" && hovered
    ToolTip.delay: 600
    ToolTip.text: tip
}
