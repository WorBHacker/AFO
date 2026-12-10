import QtQuick
import QtQuick.Controls.Basic

// A button with its work inside (Design.md, Д10.2; the user's example «Micro progress button»): for a download or an
// install - AFO's update, a model, a part of sound. A click: its word changes letter by letter («Скачать» →
// «Скачивается», WordMorph), the capsule widens, a round «×» comes out of its right side; a soft glow grows inside it
// from the left as far as the work has come - with no percent known, the glow breathes. Paused: the glow in the
// warning's colour, «Пауза». Done (`finished` while it went): the glow to the edge, «Готово ✓», the «×» goes, and after a
// moment `lingering` ends - the place shows what comes next. Failed: the glow of an error, «Повторить». Esc stops it.
// The processor draws it all (a gradient, letters side by side); nothing is blurred.
AbstractButton {
    id: button
    property string phase: "idle"  // idle, going, paused, failed - the place says; "done" it says itself
    property bool finished: false  // the work came out: it says «Готово ✓» for a moment
    property real percent: -1  // the work's, 0-100; -1 - not known: the glow breathes
    property string word  // what a click does
    property string goingWord
    property string pausedWord: qsTr("Пауза")
    property string doneWord: qsTr("Готово ✓")
    property string failedWord: qsTr("Повторить")
    property string iconName
    property string kind: "primary"  // its look at rest: "primary" or "plain", as PlainButton
    property bool cancellable: true  // going or paused: the round «×»
    property string cancelName: ""  // the «×»'s objectName
    property string cancelTip: qsTr("Остановить")
    signal started()
    signal cancelled()
    signal retried()

    readonly property bool lingering: doneFor.running  // «Готово ✓» still said
    readonly property string shownPhase: lingering ? "done" : phase
    readonly property bool working: shownPhase === "going" || shownPhase === "paused"
    readonly property bool resting: shownPhase === "idle"
    readonly property bool crossShown: cancellable && working
    // no percent known while it works: its glow breathes, where it is seen
    readonly property bool breathing: percent < 0 && working && !Theme.still && visible && Window.window !== null
                                      && Window.visibility !== Window.Minimized && Window.visibility !== Window.Hidden
    property bool went: false  // it went: a `finished` now is this work's, said for a moment

    onPhaseChanged: if (phase === "going" || phase === "paused") went = true
    onFinishedChanged: {
        if (finished && went)
            doneFor.restart()
        went = false
    }
    Timer { id: doneFor; interval: 1500 }  // «Готово ✓» is read, then the place goes on

    text: shownPhase === "going" ? goingWord : shownPhase === "paused" ? pausedWord : shownPhase === "done" ? doneWord
          : shownPhase === "failed" ? failedWord : word
    onClicked: {
        if (shownPhase === "idle")
            started()
        else if (shownPhase === "failed")
            retried()
    }
    Keys.onEscapePressed: (event) => {
        if (crossShown) { cancelled(); event.accepted = true }
        else event.accepted = false
    }

    readonly property real capsuleWidth: Math.round(morph.implicitWidth + (iconName !== "" && resting ? 23 : 0) + 32)
    implicitHeight: 32
    implicitWidth: capsuleWidth + (crossShown ? cross.width + Theme.gap.sm : 0)
    property bool placed: false  // its first width is there at once: only a change moves
    Component.onCompleted: Qt.callLater(() => button.placed = true)
    Behavior on implicitWidth {
        enabled: button.placed
        NumberAnimation { duration: Theme.move.normal; easing.type: Easing.OutCubic }
    }
    hoverEnabled: true
    padding: 0
    readonly property bool bright: kind === "primary" && resting
    readonly property color glowColour: shownPhase === "paused" ? Theme.p.warn : shownPhase === "failed" ? Theme.p.error
                                        : Theme.p.accent
    property real shownPercent: shownPhase === "done" ? 100 : Math.max(0, Math.min(100, percent))
    Behavior on shownPercent { enabled: !Theme.still; NumberAnimation { duration: Theme.move.normal } }

    Accessible.role: Accessible.Button
    Accessible.name: text
    Accessible.description: working && percent >= 0 ? qsTr("%1 %").arg(Math.round(percent)) : ""

    background: Item {
        Bead {
            id: capsule
            width: Math.min(button.capsuleWidth, button.width)
            height: parent.height
            property color tone: button.bright ? (!button.enabled ? Theme.p.item_hover : button.down ? Qt.darker(Theme.p.accent_hover, 1.15)
                                                    : button.hovered ? Theme.p.accent_hover : Theme.p.accent_fill)
                                 : button.down && button.resting ? Theme.p.item_selected
                                 : button.hovered && button.resting ? Qt.tint(Theme.p.card, Theme.p.item_hover)
                                 : Theme.p.card
            Behavior on tone { ColorAnimation { duration: Theme.move.normal } }
            // a bead of glass, as the window's buttons (PlainButton.qml, Д15.3, Д15.7): lighter at the top than at
            // the bottom - under the mouse evenly -, its glow inside it
            fill: button.bright ? tone : Qt.tint(tone, Theme.p.glass_button)
            low: button.bright ? Qt.darker(tone, 1.14) : button.hovered || button.down ? fill
                                                       : Qt.tint(tone, Theme.p.glass_button_low)
            edge: button.bright ? "transparent" : Theme.p.hairline_strong
            lit: button.hovered
            // the glow: from the left as far as the work has come, brightest at its front. It has the capsule's own
            // shape and is cut straight at its front: a shape of its own, as wide as the work, stuck out past the
            // capsule's rounded left end while the work was young (the user, 2026-12-10: «не правльное расприделение
            // заполнение прогресси»)
            Item {
                id: come
                objectName: "progressGlow"
                visible: !button.resting
                width: button.percent < 0 && button.working ? parent.width * 0.4 : parent.width * button.shownPercent / 100
                height: parent.height
                clip: true
                opacity: button.percent < 0 && button.working ? breath.value : 1
                readonly property real share: capsule.width > 0 ? Math.min(1, width / capsule.width) : 0
                Rectangle {
                    objectName: "progressGlowShape"
                    width: capsule.width
                    height: capsule.height
                    radius: height / 2
                    gradient: Gradient {
                        orientation: Gradient.Horizontal
                        GradientStop { position: 0.0; color: Qt.alpha(button.glowColour, 0.08) }
                        GradientStop { position: 0.85 * come.share; color: Qt.alpha(button.glowColour, 0.32) }
                        GradientStop { position: come.share; color: Qt.alpha(button.glowColour, 0.55) }
                        GradientStop { position: Math.min(1, come.share + 0.001); color: Qt.alpha(button.glowColour, 0.55) }
                    }
                }
            }
            // no percent known: the glow breathes, 0.35 to 1 and back in twice Theme.move.gather - on the living
            // elements' one clock at its rate (Design.md, Д10.8: an animation of its own stepped the window at the
            // screen's 60 frames a second)
            QtObject {
                id: breath
                readonly property bool going: button.breathing
                readonly property int period: 2 * Theme.move.gather
                readonly property real value: going && period > 0
                                              ? 0.675 - 0.325 * Math.cos(2 * Math.PI * (Live.time % period) / period) : 0.6
                property int told: 0  // the rate the clock was told of it; 0 - not breathing
                onGoingChanged: tell()
                Component.onCompleted: tell()
                Component.onDestruction: if (told) Live.going(told, false)
                function tell() {
                    const now = going ? Live.fps("breath") : 0
                    if (now === told)
                        return
                    if (told)
                        Live.going(told, false)
                    told = now
                    if (now)
                        Live.going(now, true)
                }
            }
        }
    }
    contentItem: Item {
        Row {
            x: Math.round((Math.min(button.capsuleWidth, button.width) - width) / 2)
            anchors.verticalCenter: parent.verticalCenter
            spacing: Theme.gap.md
            Icon {
                visible: button.iconName !== "" && button.resting
                name: button.iconName
                size: 15
                tint: button.bright ? Theme.p.on_accent : Theme.p.text_soft
                anchors.verticalCenter: parent.verticalCenter
            }
            WordMorph {
                id: morph
                objectName: "progressWord"
                text: button.text
                color: button.bright ? (button.enabled ? Theme.p.on_accent : Theme.p.faint)
                       : button.shownPhase === "failed" ? Theme.p.error : Theme.p.text
                weight: button.bright ? Font.DemiBold : Font.Normal
                anchors.verticalCenter: parent.verticalCenter
            }
        }
    }
    IconButton {  // the round «×»: it comes out of the capsule's right side
        id: cross
        objectName: button.cancelName
        x: button.capsuleWidth + Theme.gap.sm
        width: button.implicitHeight
        height: button.implicitHeight
        visible: scale > 0.01
        scale: button.crossShown ? 1 : 0
        Behavior on scale {
            enabled: !Theme.still
            SpringAnimation { spring: Theme.spring.bouncy.spring; damping: Theme.spring.bouncy.damping; epsilon: 0.01 }
        }
        iconName: "close"
        tip: button.cancelTip
        background: Rectangle {
            radius: height / 2
            color: cross.hovered ? Qt.tint(Theme.p.card, Theme.p.item_hover) : Theme.p.card
            border.color: Theme.p.hairline_strong
        }
        onClicked: button.cancelled()
    }
}
