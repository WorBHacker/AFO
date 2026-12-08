import QtQuick

// «Подробнее» that opens a longer word right there, and «Скрыть» that folds it (Design.md, Д4.6б): the mouse's and the
// keys' - Tab reaches it, Space or Enter turns it, as FoldNote's (З32: what only the mouse finds is not there for the
// keys or a screen reader). The owner keeps whether it is open (`open`) and turns it on `toggled`; the word itself is
// the owner's, under its line.
Text {
    id: link
    property bool open: false
    signal toggled()
    activeFocusOnTab: visible
    Accessible.role: Accessible.Button
    Accessible.name: text
    Keys.onPressed: (event) => {
        if (event.key === Qt.Key_Space || event.key === Qt.Key_Return || event.key === Qt.Key_Enter) {
            link.toggled()
            event.accepted = true
        }
    }
    text: open ? qsTr("Скрыть") : qsTr("Подробнее")
    color: mouse.containsMouse ? Theme.p.accent_hover : Theme.p.link
    font.family: Theme.uiFont
    font.pixelSize: Theme.font.sm
    font.underline: activeFocus
    MouseArea {
        id: mouse
        anchors.fill: parent
        anchors.margins: -4
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: link.toggled()
    }
}
