import QtQuick
import QtQuick.Controls.Basic

// The inspector (Design.md, Д3.4): a panel that slides in from the right over a dimmed window - for what belongs to the
// chat or the project open: the chat's context, its goal, the project's card and settings. One width, the usual one
// of the windows (what does not belong to the open one is a window in the middle, WindowSheet.qml). Its content is a
// column. `backTo`: the sheet it was opened from: an arrow by the title goes back.
Drawer {
    id: sheet
    property string title
    property string iconName
    property var backTo: null
    default property alias content: body.data

    // scrolls the panel so that one of its items shows at the top
    function reveal(item) {
        const y = item.mapToItem(body, 0, 0).y
        flick.contentY = Math.max(0, Math.min(y - 8, flick.contentHeight - flick.height))
    }

    edge: Qt.RightEdge
    width: Math.min(Theme.window.normal, (parent ? parent.width : 960) * 0.9)
    height: parent ? parent.height : 600
    modal: true
    Overlay.modal: Rectangle { color: Theme.p.scrim }
    // a sheet comes in as a menu does (Д1.5), not at the style's own speed; less motion asked - at once
    enter: Transition { NumberAnimation { duration: Theme.move.normal; easing.type: Easing.OutCubic } }
    exit: Transition { NumberAnimation { duration: Theme.move.fast; easing.type: Easing.OutCubic } }
    // it stands over the window: a question opened over it keeps its colour (Frosted.qml, Д15.2)
    onAboutToShow: Frost.stand(sheet)
    onAboutToHide: Frost.leave(sheet)

    background: Rectangle {
        id: ground
        color: Theme.p.panel
        // drawn by graphics: liquid glass, as the windows in the middle and the menus (Д15.2, the user's word
        // 2026-12-10: «все всплывающие окно и тд должен имеет liquid glass») - the window under the panel seen through
        // it as it changes; its rim's light follows the mouse over the whole panel - its rows are the popup's: the
        // mouse is followed on the popup
        Loader {
            active: Theme.effects && ground.visible
            anchors.fill: parent
            sourceComponent: LiveGlass {
                scope: ground.parent
                veil: Theme.p.scrim  // the window behind the panel is dimmed
            }
        }
        Rectangle { width: 1; height: parent.height; color: Theme.p.hairline }
    }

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
            EdgeShade { parent: flick; scrolled: flick; tone: onFrost }  // the processor's (Д15.8)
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
