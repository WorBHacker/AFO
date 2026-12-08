import QtQuick

// A word that changes letter by letter (Design.md, Д10.2; the example «Update» → «Updating»): the letters both words
// begin with stay; the old word's letters past them melt away, the new ones come one after another
// (`Theme.move.stagger` apart, the whole within `Theme.move.morph`). Each letter is a Text of its own - the processor
// draws them as they are, nothing is scaled. Less motion: the new word is there at once.
Item {
    id: morph
    property string text
    property color color: Theme.p.text
    property int pixelSize: Theme.font.md
    property int weight: Font.Normal
    property string shown: ""  // the word on the screen
    property int kept: 0  // its first letters, there before it came
    property string gone: ""  // the old word's letters past them, melting away
    property bool ready: false  // the first word is there at once: only a change moves

    implicitWidth: whole.advanceWidth
    implicitHeight: whole.height
    Accessible.ignored: true  // the button says its word itself
    Component.onCompleted: { shown = text; kept = text.length; ready = true }

    onTextChanged: {
        if (!ready)
            return
        let same = 0
        while (same < shown.length && same < text.length && shown[same] === text[same])
            same++
        gone = Theme.still ? "" : shown.substring(same)
        kept = Theme.still ? text.length : same
        shown = text
        if (gone !== "")
            melt.restart()
    }

    TextMetrics { id: whole; font.family: Theme.uiFont; font.pixelSize: morph.pixelSize; font.weight: morph.weight; text: morph.shown }
    TextMetrics { id: head; font.family: Theme.uiFont; font.pixelSize: morph.pixelSize; font.weight: morph.weight; text: morph.shown.substring(0, morph.kept) }

    Row {
        objectName: "morphLetters"
        Repeater {
            model: morph.shown.split("")
            Text {
                id: letter
                required property string modelData
                required property int index
                text: modelData
                color: morph.color
                font.family: Theme.uiFont
                font.pixelSize: morph.pixelSize
                font.weight: morph.weight
                opacity: index < morph.kept ? 1 : 0
                Component.onCompleted: if (index >= morph.kept) come.start()
                SequentialAnimation {
                    id: come
                    PauseAnimation { duration: Math.max(0, Math.min(letter.index - morph.kept, 8)) * Theme.move.stagger }
                    NumberAnimation { target: letter; property: "opacity"; to: 1; duration: Theme.move.normal }
                }
            }
        }
    }
    Text {  // the old word's end, melting away where the new one comes
        id: old
        x: head.advanceWidth
        text: morph.gone
        color: morph.color
        font.family: Theme.uiFont
        font.pixelSize: morph.pixelSize
        font.weight: morph.weight
        opacity: 0
        NumberAnimation {
            id: melt
            target: old
            property: "opacity"
            from: 1
            to: 0
            duration: Theme.move.morph
        }
    }
}
