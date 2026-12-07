import QtQuick
import QtQuick.Controls.Basic

// A window in the middle (Design.md, Д3.4): what slid in from the right and does not belong to what is open - the
// budgets, the feed, the agents, the agent's memory, the proving ground, a sandbox's changes, a coordinator's tasks -
// stands in the middle on frozen glass, as the settings do, in one of two sizes: the usual one, or `wide`. Only what
// belongs to the chat or the project open stays on the right (Sheet.qml, the inspector). It keeps a sheet's ways: its
// `title`, `iconName`, `backTo`, a column of content, `reveal(item)`; as a popup it has `open()`, `close()`, `opened`,
// `aboutToShow`, `closed`. The usual one is as tall as its content, the wide one as the settings.
Popup {
    id: sheet
    property string title
    property string iconName
    property var backTo: null
    property bool wide: false
    readonly property bool windowSheet: true  // what the tests walk with the drawers: every sheet of the window
    default property alias content: body.data

    // scrolls the window so that one of its items shows at the top
    function reveal(item) {
        const y = item.mapToItem(body, 0, 0).y
        flick.contentY = Math.max(0, Math.min(y - 8, flick.contentHeight - flick.height))
    }

    parent: Overlay.overlay
    width: Math.min(wide ? Theme.window.wide : Theme.window.normal, (parent ? parent.width : 960) - 64)
    height: Math.min(wide ? 720 : Math.max(240, head.height + body.height + 32), (parent ? parent.height : 600) - 64)
    x: Math.round(((parent ? parent.width : 960) - width) / 2)
    y: Math.round(((parent ? parent.height : 600) - height) / 2)
    padding: 0
    modal: true
    focus: true
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
    Overlay.modal: Rectangle { color: Theme.p.scrim }
    enter: Transition { NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Theme.move.normal; easing.type: Easing.OutCubic } }
    exit: Transition { NumberAnimation { property: "opacity"; from: 1; to: 0; duration: Theme.move.fast; easing.type: Easing.OutCubic } }

    background: Frosted { popup: sheet }

    contentItem: Item {
        Item {
            id: head
            width: parent.width
            height: 60
            Row {
                id: headRow
                x: sheet.backTo ? 10 : 24
                anchors.verticalCenter: parent.verticalCenter
                spacing: Theme.gap.lg
                IconButton {
                    objectName: "sheetBack"
                    visible: !!sheet.backTo
                    iconName: "back"
                    tip: qsTr("Назад: %1").arg(sheet.backTo ? sheet.backTo.title : "")
                    anchors.verticalCenter: parent.verticalCenter
                    onClicked: { const back = sheet.backTo; sheet.close(); back.open() }
                }
                Icon { name: sheet.iconName; size: 18; tint: Theme.p.text; anchors.verticalCenter: parent.verticalCenter }
                Text {
                    width: Math.max(0, Math.min(implicitWidth, closeButton.x - headRow.x - x - 8))
                    elide: Text.ElideRight
                    text: sheet.title
                    color: Theme.p.text
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.xl
                    font.weight: Font.DemiBold
                    anchors.verticalCenter: parent.verticalCenter
                }
            }
            IconButton {
                id: closeButton
                objectName: "sheetClose"
                iconName: "close"
                tip: qsTr("Закрыть (Esc)")
                anchors.right: parent.right
                anchors.rightMargin: 14
                anchors.verticalCenter: parent.verticalCenter
                onClicked: sheet.close()
            }
        }
        Flickable {
            id: flick
            objectName: "sheetFlick"
            y: head.height
            width: parent.width
            height: parent.height - head.height
            contentHeight: body.height + 32
            boundsBehavior: Flickable.StopAtBounds
            clip: true
            ScrollBar.vertical: ThinScrollBar {}
            Column {
                id: body
                x: 24
                width: parent.width - 48
                spacing: Theme.gap.xl
            }
        }
    }
}
