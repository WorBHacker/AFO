import QtQuick
import QtQuick.Controls.Basic

// The window's button (Design.md, Д0.3б), three kinds: "primary" - the main act of a screen, bright; "plain" - an
// ordinary one, outlined; "quiet" - a small act beside, words alone. "danger" is a plain one in the colour of an error
// (stop, delete). Without words it is a square with its icon (the input's «Отправить»).
// `waitsFor`: the field the button waits for - while it is empty the main button stays bright, and a click puts the
// cursor into it instead of doing the act (З26: «Нарисовать» looked switched off when it only waited for words).
// Switched off (`enabled: false`) the main button has a look of its own: no colour, faint words - not a pale accent.
// `maxWidth`: for a label made of data - the room there is; past it the label ends in «…», the whole of it in a tooltip.
// `busy`: its act is on its way («Проверяю…», «Сохраняю…») - the dots of a wait stand in its icon's place (Д10.3),
// `busyKind` which of them.
AbstractButton {
    id: button
    property string kind: "plain"
    property string iconName
    property bool busy: false
    property string busyKind: "ring"
    property Item waitsFor: null
    readonly property bool waiting: waitsFor !== null && String(waitsFor.text || "").trim() === ""
    readonly property bool primary: kind === "primary"
    readonly property bool bare: text === "" && iconName !== ""
    implicitHeight: 32
    property real maxWidth: Infinity
    readonly property real around: bare ? 0 : (iconName !== "" || busy ? 23 : 0) + (kind === "quiet" ? 16 : 28)
    implicitWidth: bare ? implicitHeight : Math.min(label.implicitWidth + around, maxWidth)
    hoverEnabled: true
    ToolTip.visible: hovered && label.truncated
    ToolTip.text: text
    opacity: enabled || primary ? 1 : 0.5
    readonly property color ink: primary ? (enabled ? Theme.p.on_accent : Theme.p.faint)
                                 : kind === "danger" ? Theme.p.error
                                 : kind === "quiet" ? Theme.p.text_soft : Theme.p.text
    // a click while it waits: the cursor into the field, the act not done
    MouseArea {
        anchors.fill: parent
        enabled: button.waiting && button.enabled
        onClicked: button.waitsFor.forceActiveFocus()
    }
    Keys.onPressed: (event) => {
        if (button.waiting && (event.key === Qt.Key_Space || event.key === Qt.Key_Return || event.key === Qt.Key_Enter)) {
            button.waitsFor.forceActiveFocus()
            event.accepted = true
        }
    }
    // held down - its own ground, before the one under the mouse (0.1.15 step 8а: a click is seen on the button)
    background: Rectangle {
        radius: Theme.radius.md
        color: button.primary
               ? (!button.enabled ? Theme.p.item_hover
                  : button.down ? Qt.darker(Theme.p.accent_hover, 1.15) : button.hovered ? Theme.p.accent_hover : Theme.p.accent_fill)
               : (button.down ? Theme.p.item_selected : button.hovered ? Theme.p.item_hover : "transparent")
        border.color: button.primary || button.kind === "quiet" ? "transparent"
                      : button.kind === "danger" ? Theme.p.error_line : Theme.p.hairline_strong
    }
    contentItem: Item {
        Row {
            id: row
            anchors.centerIn: parent
            spacing: Theme.gap.md
            Icon {
                visible: button.iconName !== "" && !button.busy
                name: button.iconName
                size: 15
                tint: button.primary || button.kind === "danger" ? button.ink : Theme.p.text_soft
                anchors.verticalCenter: parent.verticalCenter
            }
            Loader {  // made only while it waits: the window has hundreds of buttons
                objectName: "busyDots"
                active: button.busy
                visible: active
                anchors.verticalCenter: parent.verticalCenter
                sourceComponent: DotLoader {
                    kind: button.busyKind
                    size: "md"
                    // on the bright button its own ink: the wheel's colours would melt into the lavender ground
                    colours: button.primary || button.kind === "danger" ? [button.ink, button.ink]
                                                                        : Theme.rainbow.concat([Theme.p.text])
                }
            }
            Text {
                id: label
                visible: !button.bare
                // a tight button keeps its word whole; one that has to be cut keeps its margins
                width: Math.max(0, implicitWidth <= button.width - button.around + 20 ? implicitWidth : button.width - button.around)
                elide: Text.ElideRight
                text: button.text
                color: button.ink
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.md
                font.weight: button.primary ? Font.DemiBold : Font.Normal
                anchors.verticalCenter: parent.verticalCenter
            }
        }
    }
}
