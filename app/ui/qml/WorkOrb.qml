import QtQuick

// The work's orb (Design.md, Д10.1; the user's example, a particle orb): in place of the scene on the Studio's and
// «Режиссёр»'s canvas while a picture or a video is made. A ball of points (app/ui/live.py, "orb") turning slowly,
// the work's percent large in it and its particles filling it from the bottom, a small camera or picture under the
// percent. A model loading - no percent yet: the particles circle inside. It did not come out: the points settle at
// the bottom in the error's colour. Done: it shrinks and fades as the picture comes. It comes from a cloud and settles,
// leans to the cursor, gives under a press and springs back. Less motion: it stands; the percent and the mark stay.
Item {
    id: orb
    property real percent: -1  // the work's, 0-100; -1 - none yet (a model loads)
    property bool active: false  // the work goes on here
    property bool failed: false
    property bool video: false
    property int size: 200
    readonly property bool shown: active || failed
    property bool gathered: false  // it has come together: set the moment after it is shown, so it moves in
    property real shownPercent: Math.max(0, percent)  // each new percent comes over a short move
    Behavior on shownPercent { enabled: !Theme.still; NumberAnimation { duration: Theme.move.normal } }

    width: size
    height: size
    visible: opacity > 0
    opacity: shown && gathered ? 1 : 0
    Behavior on opacity { NumberAnimation { duration: orb.shown ? Theme.move.gather : Theme.move.slow } }
    onShownChanged: {
        gathered = false
        if (shown)
            Qt.callLater(() => orb.gathered = orb.shown)
    }
    Component.onCompleted: if (shown) Qt.callLater(() => orb.gathered = orb.shown)

    Accessible.role: Accessible.ProgressBar
    Accessible.name: failed ? qsTr("Не вышло") : percent < 0 ? qsTr("Загружаю модель") : qsTr("%1 %").arg(Math.round(percent))

    Item {
        id: ball
        anchors.fill: parent
        // from a cloud, larger, it settles; done, it shrinks; a press - it gives, and springs back
        scale: !orb.gathered ? (orb.shown ? 1.25 : 0.8) : press.pressed ? 0.94 : 1
        Behavior on scale {
            enabled: !Theme.still
            SpringAnimation { spring: Theme.spring.bouncy.spring; damping: Theme.spring.bouncy.damping }
        }
        transform: Translate {  // it leans to the cursor
            x: hover.hovered ? (hover.point.position.x - orb.width / 2) * 0.04 : 0
            y: hover.hovered ? (hover.point.position.y - orb.height / 2) * 0.04 : 0
            Behavior on x { enabled: !Theme.still; SpringAnimation { spring: Theme.spring.soft.spring; damping: Theme.spring.soft.damping } }
            Behavior on y { enabled: !Theme.still; SpringAnimation { spring: Theme.spring.soft.spring; damping: Theme.spring.soft.damping } }
        }

        LiveImage {
            objectName: "orbImage"
            anchors.fill: parent
            picture: "orb"
            running: orb.active && !orb.failed
            level: orb.failed ? -2 : orb.percent < 0 ? -1 : Math.round(orb.shownPercent)
            colours: orb.failed ? [Theme.p.error, Theme.p.faint] : [Theme.p.accent, Theme.p.text]
        }
        Column {
            anchors.centerIn: parent
            visible: !orb.failed
            spacing: Theme.gap.xs
            Text {
                objectName: "orbPercent"
                anchors.horizontalCenter: parent.horizontalCenter
                visible: orb.percent >= 0
                text: qsTr("%1 %").arg(Math.round(orb.shownPercent))
                color: Theme.p.text
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.display
                font.weight: Font.Light  // a large number: Inter's light face (Д1.6)
            }
            Icon {  // the camera or the picture: it gathers from the particles
                objectName: "orbMark"
                anchors.horizontalCenter: parent.horizontalCenter
                name: orb.video ? "video" : "image"
                size: 18
                tint: Theme.p.text_soft
                opacity: orb.gathered ? 1 : 0
                scale: orb.gathered ? 1 : 1.6
                Behavior on opacity { NumberAnimation { duration: Theme.move.gather } }
                Behavior on scale {
                    enabled: !Theme.still
                    SpringAnimation { spring: Theme.spring.soft.spring; damping: Theme.spring.soft.damping }
                }
            }
        }
        HoverHandler { id: hover }
        TapHandler { id: press }  // it only gives: nothing is asked by a press
    }
}
