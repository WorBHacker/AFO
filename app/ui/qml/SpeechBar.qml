import QtQuick
import QtQuick.Controls.Basic

// (74.4) A reading aloud going on (app/ui/speech_view.py, `Speech`): what it is at, pause, the next sentence, «Стоп».
// Floats over the chat's top: the bars over the input stay where they are.
Rectangle {
    id: bar
    objectName: "speechBar"
    implicitWidth: row.implicitWidth + 24
    implicitHeight: 36
    radius: height / 2
    color: Theme.p.card
    border.color: Theme.p.hairline

    Row {
        id: row
        anchors.centerIn: parent
        spacing: Theme.gap.sm
        Icon { name: "sound"; size: 15; tint: Theme.p.accent; anchors.verticalCenter: parent.verticalCenter }
        Text {
            objectName: "speechStatus"
            text: Speech.status
            color: Theme.p.text
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
            anchors.verticalCenter: parent.verticalCenter
        }
        IconButton {
            objectName: "speechPause"
            iconName: Speech.paused ? "play" : "pause"
            tip: Speech.paused ? qsTr("Дальше читать") : qsTr("Пауза")
            implicitWidth: 26
            implicitHeight: 26
            anchors.verticalCenter: parent.verticalCenter
            onClicked: Speech.togglePause()
        }
        IconButton {
            objectName: "speechNext"
            iconName: "chevron-right"
            tip: qsTr("Следующее предложение")
            implicitWidth: 26
            implicitHeight: 26
            anchors.verticalCenter: parent.verticalCenter
            onClicked: Speech.next()
        }
        IconButton {
            objectName: "speechStop"
            iconName: "stop"
            tip: qsTr("Стоп")
            implicitWidth: 26
            implicitHeight: 26
            anchors.verticalCenter: parent.verticalCenter
            onClicked: Speech.stop()
        }
    }
}
