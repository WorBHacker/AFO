import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Shapes

// The window's one tick (Design.md, Д0.3в): some of a list chosen - the projects on a chat's map, an exam's models and
// tasks, a sandbox's files and hunks, a write's hunks on its card, an agent's projects. A setting's yes or no is the
// switch (OnOff); «which of these» is this. `checked` is the owner's state, bound - or `mark`, when there is a third:
// "part", some of a file's hunks. A click only says `switched(on)` and the owner changes the state, as OnOff does: a
// tick that flipped itself would cut that binding, and the program's own change would no longer show.
// Filled lavender when ticked, as the switch when on (the user's choice of the three, 2026-12-08). The check is a line
// of its own, its box's middle its own middle: the icon's check of 12 in the box of 16 sat high and to the right.
AbstractButton {
    id: tick
    signal switched(bool on)
    property string mark: checked ? "all" : "none"
    property string note: ""  // grey words after the name: what the thing is to the chat
    property bool code: false  // a path or a hunk's header: the code's letters, smaller
    property real maxWidth: Infinity  // the room there is: past it the name is cut with «…»
    readonly property bool marked: mark !== "none"
    readonly property real side: 16
    implicitWidth: Math.min(label.x + Math.ceil(natural.advanceWidth) + 1
                            + (note !== "" ? Math.ceil(noteText.implicitWidth) + 8 : 0) + 6, maxWidth)
    implicitHeight: code ? 24 : 28
    hoverEnabled: true
    opacity: enabled ? 1 : 0.45
    onClicked: switched(mark !== "all")
    Accessible.role: Accessible.CheckBox
    Accessible.checkable: true
    Accessible.checked: mark === "all"
    Accessible.checkStateMixed: mark === "part"
    TextMetrics { id: natural; font: label.font; text: tick.text }
    background: Rectangle {
        radius: Theme.radius.sm
        color: tick.hovered ? Theme.p.item_hover : "transparent"
    }
    contentItem: Item {
        Rectangle {
            id: box
            objectName: "tickBox"
            x: 6
            y: Math.round((parent.height - height) / 2)  // on whole points: the check's line is drawn to the box
            width: tick.side
            height: tick.side
            radius: Theme.radius.xs
            color: tick.marked ? Theme.p.accent_fill : "transparent"
            border.color: tick.marked ? Theme.p.accent_fill : Theme.p.faint  // empty, its edge still 3:1
            Shape {
                objectName: "tickCheck"
                anchors.fill: parent
                visible: tick.mark === "all"
                antialiasing: true
                preferredRendererType: Shape.CurveRenderer  // drawn by graphics, the check smoothed (Д15.7)
                // its ends and its corner as parts of the side: what the line covers (with its round ends) is as far
                // from the box's left as from its right, from its top as from its bottom
                ShapePath {
                    strokeColor: Theme.p.on_accent
                    strokeWidth: 1.8
                    fillColor: "transparent"
                    capStyle: ShapePath.RoundCap
                    joinStyle: ShapePath.RoundJoin
                    startX: tick.side * 0.25
                    startY: tick.side * 0.52
                    PathLine { x: tick.side * 0.42; y: tick.side * 0.69 }
                    PathLine { x: tick.side * 0.75; y: tick.side * 0.31 }
                }
            }
            Rectangle {  // a part: some of a file's hunks
                objectName: "tickPart"
                anchors.centerIn: parent
                visible: tick.mark === "part"
                width: tick.side / 2
                height: 2
                radius: height / 2
                color: Theme.p.on_accent
            }
        }
        Text {
            id: label
            x: box.x + box.width + 8
            width: Math.max(0, Math.min(Math.ceil(natural.advanceWidth) + 1,
                                        tick.width - x - (tick.note !== "" ? Math.ceil(noteText.implicitWidth) + 8 : 0) - 6))
            anchors.verticalCenter: parent.verticalCenter
            elide: tick.code ? Text.ElideMiddle : Text.ElideRight
            text: tick.text
            textFormat: Text.PlainText
            color: tick.marked ? Theme.p.text : Theme.p.text_soft
            font.family: tick.code ? Theme.monoFont : Theme.uiFont
            font.pixelSize: tick.code ? Theme.font.sm : Theme.font.md
        }
        Text {
            id: noteText
            visible: tick.note !== ""
            x: label.x + label.width + 8
            anchors.verticalCenter: parent.verticalCenter
            text: tick.note
            color: Theme.p.faint
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
        }
    }
}
