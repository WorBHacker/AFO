import QtQuick
import QtQuick.Controls.Basic

// A window in the middle (Design.md, Д3.4): what slid in from the right and does not belong to what is open - the
// budgets, the feed, the agents, the agent's memory, the proving ground, a sandbox's changes, a coordinator's tasks -
// stands in the middle on frozen glass, as the settings do, in one of two sizes: the usual one, or `wide`. Only what
// belongs to the chat or the project open stays on the right (Sheet.qml, the inspector). It keeps a sheet's ways: its
// `title`, `iconName`, `backTo`, a column of content, `reveal(item)`; as a popup it has `open()`, `close()`, `opened`,
// `aboutToShow`, `closed`. Each is as tall as its content: the usual one from 240, in the middle; the wide one as the
// settings (Design.md, Д3.6, З38: «Полигон» and «Память агента» were half empty in 720) - from 480 to 720, its top
// where the tallest one's would be, a change of its content moving the bottom alone: at once when it grows (no part of
// it under the bottom for a moment, where a click would close it), over move.normal when it shrinks.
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

    readonly property real tallest: Math.min(720, (parent ? parent.height : 600) - 64)
    readonly property real wants: head.height + body.height + 32
    parent: MacGlass.root ? MacGlass.root : Overlay.overlay  // a Mac: the layer on macOS's glass (Д15.17)
    width: Math.min(wide ? Theme.window.wide : Theme.window.normal, (parent ? parent.width : 960) - 64)
    readonly property real fits: Math.round(wide ? Math.max(Math.min(480, tallest), Math.min(tallest, wants))
                                                 : Math.min(Math.max(240, wants), (parent ? parent.height : 600) - 64))
    function fit() {
        if (!wide || !opened || fits >= height || Theme.move.normal === 0) {
            shrinking.stop()
            height = fits
        } else {
            shrinking.to = fits
            shrinking.restart()
        }
    }
    onFitsChanged: fit()
    Component.onCompleted: height = fits
    x: Math.round(((parent ? parent.width : 960) - width) / 2)
    y: Math.round(((parent ? parent.height : 600) - (wide ? tallest : height)) / 2)
    NumberAnimation { id: shrinking; target: sheet; property: "height"; duration: Theme.move.normal; easing.type: Easing.OutCubic }
    padding: 0
    modal: true
    focus: true
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
    Overlay.modal: Rectangle { color: Theme.p.scrim }
    // drawn by graphics (Design.md, Д7.2) it grows from 0.96 with a small spring as it fades in; the processor - a
    // fade alone (growing, it would draw its words anew each frame). Its glass is live there (Frosted.qml)
    enter: Transition {
        NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Theme.move.normal; easing.type: Easing.OutCubic }
        NumberAnimation {
            property: "scale"
            from: Theme.effects ? 0.96 : 1
            to: 1
            duration: Theme.effects ? Theme.move.slow : 0
            easing.type: Easing.OutBack
        }
    }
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
            // what scrolls goes out softly under the title and at the bottom (EdgeFade.qml, Д15.7)
            layer.enabled: Theme.effects
            layer.effect: EdgeFade { scrolled: flick }
            // the processor's (Д15.8); the window's lower corners are its own
            EdgeShade { parent: flick; scrolled: flick; tone: onFrost; round: Theme.radius.xl }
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
