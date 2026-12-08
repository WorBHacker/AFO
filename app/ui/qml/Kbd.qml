import QtQuick

// A keyboard hint: "Ctrl N" - "⌘N" on a Mac (Design.md, Д8.2, З29).
Rectangle {
    property string text
    implicitWidth: label.implicitWidth + 12
    implicitHeight: 20
    radius: Theme.radius.sm
    color: "transparent"
    border.color: Theme.p.hairline_strong
    Text {
        id: label
        anchors.centerIn: parent
        text: Theme.keys(parent.text)
        color: Theme.p.muted
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.xs
    }
}
