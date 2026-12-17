import QtQuick

// (Design.md, Д16.6) A list with nothing in it yet says so in the middle of its room, an icon over one line - as
// «Подзадач пока нет.» does (TasksSheet.qml; «Правила минимализма», 6). Without it a sheet's lower half stood blank
// under its form, with nothing to tell that the made things come there.
Item {
    id: empty
    property string iconName: ""
    property string text: ""
    width: parent ? parent.width : 300
    height: visible ? 200 : 0
    Column {
        anchors.centerIn: parent
        width: Math.min(parent.width - 32, 420)
        spacing: Theme.gap.lg
        Icon {
            visible: empty.iconName !== ""
            name: empty.iconName
            size: 28
            tint: Theme.p.faint
            anchors.horizontalCenter: parent.horizontalCenter
        }
        Text {
            width: parent.width
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.Wrap
            text: empty.text
            color: Theme.p.muted
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.md
        }
    }
}
