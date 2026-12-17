import QtQuick
import QtQuick.Controls.Basic

// (94.3) A saved request's fields asked before its text goes into the input: one field a row, «Вставить» when all are
// filled (app/ui/prompts_view.py). The text is put in, not sent (decision В2): the person reads it and sends.
Popup {
    id: popup
    objectName: "promptFields"
    property var prompt: ({})  // the menu's row: {id, name, note, fields}
    property var values: ({})
    signal filled(string text)
    modal: true
    focus: true
    padding: 16
    width: 360
    readonly property bool complete: (prompt.fields || []).every(f => (values[f] || "").trim() !== "")
    function ask(row) {
        prompt = row
        values = ({})
        open()
    }
    background: Rectangle { radius: Theme.radius.lg; color: Theme.p.card; border.color: Theme.p.hairline }
    contentItem: Column {
        spacing: Theme.gap.sm
        Text {
            width: parent.width
            wrapMode: Text.Wrap
            text: qsTr("Заполните поля") + " — " + (popup.prompt.note || "")
            color: Theme.p.text
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.md
            font.weight: Font.DemiBold
        }
        Repeater {
            model: popup.prompt.fields || []
            delegate: Field {
                required property var modelData
                required property int index
                objectName: "promptField_" + index
                width: parent ? parent.width : 300
                placeholderText: modelData
                onTextChanged: { const v = Object.assign({}, popup.values); v[modelData] = text; popup.values = v }
                Component.onCompleted: if (index === 0) forceActiveFocus()
            }
        }
        Row {
            spacing: Theme.gap.sm
            PlainButton {
                objectName: "promptInsert"
                kind: "primary"
                text: qsTr("Вставить")
                enabled: popup.complete
                onClicked: { popup.filled(Prompts.fillText(popup.prompt.id, JSON.stringify(popup.values))); popup.close() }
            }
            PlainButton { text: qsTr("Отмена"); onClicked: popup.close() }
        }
    }
}
