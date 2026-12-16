import QtQuick
import QtQuick.Controls.Basic

// (72.8) A table canvas (CSV): its cells in rows, the first its head; a cell changed - Enter or leaving it - is a new
// version at once (`ChatCanvas.setCell`). The rows are a list that makes only those in sight (a thousand scroll as
// ten), the columns one width each; wider than the panel, it scrolls sideways.
Flickable {
    id: table
    objectName: "canvasTable"
    readonly property int columns: ChatCanvas.tableColumns
    readonly property real cell: 150
    clip: true
    contentWidth: Math.max(width, columns * cell + 2)
    contentHeight: height
    flickableDirection: Flickable.HorizontalFlick
    boundsBehavior: Flickable.StopAtBounds
    ScrollBar.horizontal: ThinScrollBar {}

    ListView {
        id: rowsView
        objectName: "canvasTableRows"
        width: table.contentWidth
        height: table.height - 40  // the button «Строка» under it
        clip: true
        model: ChatCanvas.tableRows
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ThinScrollBar {}
        delegate: Row {
            id: line
            required property var modelData
            required property int index
            height: 32
            Repeater {
                model: line.modelData.length
                delegate: Rectangle {
                    id: box
                    required property int index
                    width: table.cell
                    height: line.height
                    color: line.index === 0 ? Theme.p.item_selected : "transparent"
                    border.color: Theme.p.hairline
                    TextInput {
                        objectName: "canvasCell"
                        anchors.fill: parent
                        anchors.leftMargin: 8
                        anchors.rightMargin: 8
                        verticalAlignment: TextInput.AlignVCenter
                        clip: true
                        text: line.modelData[box.index]
                        color: Theme.p.text
                        selectionColor: Theme.p.selection
                        selectedTextColor: Theme.p.text
                        selectByMouse: true
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.sm
                        font.weight: line.index === 0 ? Font.DemiBold : Font.Normal
                        onEditingFinished: ChatCanvas.setCell(line.index, box.index, text)
                    }
                }
            }
        }
    }
    PlainButton {
        objectName: "canvasAddRow"
        anchors.bottom: parent.bottom
        x: table.contentX + 4
        iconName: "plus"
        text: qsTr("Строка")
        onClicked: ChatCanvas.addRow()
    }
}
