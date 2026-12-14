import QtQuick

// A word under a control (Design.md, Д4.6): one line while it fits; a longer one ends at a whole word with «…» and
// «Подробнее» after it - a click on it, or Space or Enter with the focus on the word, opens the whole of it right
// there, wrapped, and «Скрыть» under it folds it. Not a tooltip: that one only the mouse finds (З32: «…» in the middle
// of a word, the rest under the mouse alone). `truncated` and `lineCount` as a Text has them.
Item {
    id: note
    property string text
    property color color: Theme.p.faint
    property int pixelSize: Theme.font.sm
    property bool open: false
    readonly property bool longer: metrics.advanceWidth(text) > width + 0.5
    readonly property bool truncated: longer && !open
    readonly property int lineCount: open ? body.lineCount : 1
    width: parent ? parent.width : 300
    implicitHeight: open ? more.y + more.height : line.height
    height: implicitHeight
    activeFocusOnTab: longer
    Accessible.role: Accessible.StaticText
    Accessible.name: text
    Accessible.description: longer ? more.text : ""
    Keys.onPressed: (event) => {
        if (note.longer && (event.key === Qt.Key_Space || event.key === Qt.Key_Return || event.key === Qt.Key_Enter)) {
            note.open = !note.open
            event.accepted = true
        }
    }
    onTextChanged: open = false

    FontMetrics { id: metrics; font: line.font }

    // the longest start of whole words that fits with «…» and «Подробнее» after it
    function shortened(): string {
        const room = note.width - metrics.advanceWidth(more.text + "…") - Theme.gap.md
        const words = note.text.split(" ")
        let fit = 0, over = words.length
        while (over - fit > 1) {
            const mid = Math.floor((fit + over) / 2)
            if (metrics.advanceWidth(words.slice(0, mid).join(" ")) <= room)
                fit = mid
            else
                over = mid
        }
        return words.slice(0, Math.max(fit, 1)).join(" ").replace(/[\s,.:;—–-]+$/, "") + "…"
    }

    Text {
        id: line
        objectName: "noteLine"
        visible: !note.open
        width: Math.min(implicitWidth, note.width - (note.longer ? more.width + Theme.gap.md : 0))
        elide: Text.ElideRight  // a first word longer than the room itself
        text: note.longer ? note.shortened() : note.text
        textFormat: Text.PlainText
        color: note.color
        font.family: Theme.uiFont
        font.pixelSize: note.pixelSize
    }
    Text {
        id: body
        objectName: "noteWhole"
        visible: note.open
        width: note.width
        wrapMode: Text.Wrap
        text: note.text
        textFormat: Text.PlainText
        color: note.color
        font.family: Theme.uiFont
        font.pixelSize: note.pixelSize
        lineHeight: 1.15
    }
    Text {  // «Подробнее» after the cut line; «Скрыть» under the whole word
        id: more
        objectName: "noteMore"
        visible: note.longer
        x: note.open ? 0 : line.width + Theme.gap.md
        y: note.open ? body.height + Theme.gap.xs : 0
        text: note.open ? qsTr("Скрыть") : qsTr("Подробнее")
        textFormat: Text.PlainText
        color: moreMouse.containsMouse ? Theme.p.accent_hover : Theme.p.link
        font.family: Theme.uiFont
        font.pixelSize: note.pixelSize
        font.underline: note.activeFocus
        MouseArea {
            id: moreMouse
            anchors.fill: parent
            anchors.margins: -4
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: note.open = !note.open
        }
    }
}
