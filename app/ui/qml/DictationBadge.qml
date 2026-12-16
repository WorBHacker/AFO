import QtQuick
import QtQuick.Window

// (68.5) The dictation's mark at the bottom of the screen, over every program: «Говорите…» with a dot that grows
// with the voice, «Распознаю…» with the dots of a wait, and a word that stays a moment (app/ui/dictation.py). It
// takes no click and no focus - the words go to the program the person speaks into, not to it.
Window {
    id: badge
    objectName: "dictationBadge"
    transientParent: null
    visible: Dictation.phase !== ""
    flags: Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowTransparentForInput
           | Qt.WindowDoesNotAcceptFocus
    color: "transparent"
    // the screen under the cursor when it began (app/ui/dictation.py `place`): its middle, above its bottom
    width: Math.min(content.implicitWidth + 36, Math.max(200, Dictation.place[2] - 40))
    height: 42
    x: Dictation.place[0] - Math.round(width / 2)
    y: Dictation.place[1] - height - 56
    Rectangle {
        anchors.fill: parent
        radius: height / 2
        color: Theme.p.popup
        border.width: 1
        border.color: Theme.p.hairline_strong
        Row {
            id: content
            anchors.centerIn: parent
            spacing: Theme.gap.md
            Item {
                width: 22
                height: 22
                anchors.verticalCenter: parent.verticalCenter
                visible: Dictation.phase === "recording" || Dictation.phase === "hearing"
                Rectangle {  // the voice: the louder, the bigger
                    objectName: "dictationLevel"
                    anchors.centerIn: parent
                    visible: Dictation.phase === "recording"
                    width: 10 + 12 * Math.min(1, Dictation.level * 2)
                    height: width
                    radius: width / 2
                    color: Theme.p.error
                }
                DotLoader { anchors.centerIn: parent; visible: Dictation.phase === "hearing"; size: "md" }
            }
            Text {
                objectName: "dictationWords"
                text: Dictation.words
                color: Theme.p.text
                elide: Text.ElideRight
                width: Math.min(implicitWidth, badge.width - 80)
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.md
                anchors.verticalCenter: parent.verticalCenter
            }
        }
    }
}
