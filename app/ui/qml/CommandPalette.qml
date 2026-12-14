import QtQuick
import QtQuick.Controls.Basic

// Ctrl+K: type to find an action, a chat, a model or a budget; ↑↓ to move, Enter to run, Esc to close.
// Its id is not «palette»: every item has a `palette` of its own (its colours), and inside a row - a component of
// its own - that name meant the row's: the chosen row was never lit, the mouse over the list lit nothing or all of
// them, and a click on a row ran nothing («Property 'run' of object QQuickPalette is not a function»; the user,
// 2026-12-10: «проблемы у окон поиска. перое свечение»).
Popup {
    id: finder
    objectName: "palette"
    property var items: []
    property int current: -1

    parent: MacGlass.root ? MacGlass.root : Overlay.overlay  // a Mac: the layer on macOS's glass (Д15.17)
    x: (parent.width - width) / 2
    y: 96
    width: Math.min(Theme.window.normal, parent.width - 80)  // the usual window's width (Д3.4)
    padding: 0
    modal: true
    focus: true
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
    Overlay.modal: Rectangle { color: Theme.p.scrim }
    enter: Transition { NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Theme.move.normal } }

    onOpened: {
        search.text = ""
        refresh()
        search.forceActiveFocus()
    }

    function refresh() {
        items = App.paletteItems(search.text)
        current = next(-1, 1)
        list.positionViewAtBeginning()
    }
    function next(from, step) {
        for (let i = from + step; i >= 0 && i < items.length; i += step)
            if (!items[i].section) return i
        return from
    }
    function move(step) {
        current = next(current, step)
        list.positionViewAtIndex(current, ListView.Contain)
    }
    function run(index) {
        if (index < 0 || index >= items.length || items[index].section) return
        const id = items[index].id
        close()
        App.runCommand(id)
    }

    background: Frosted { popup: finder }

    contentItem: Column {
        Item {
            width: finder.width
            height: 54
            Icon { x: 18; anchors.verticalCenter: parent.verticalCenter; name: "search"; size: 18 }
            TextField {
                id: search
                objectName: "paletteSearch"
                x: 44
                width: parent.width - 110
                anchors.verticalCenter: parent.verticalCenter
                placeholderText: qsTr("Команда, чат, модель или бюджет…")
                placeholderTextColor: Theme.p.faint
                color: Theme.p.text
                selectionColor: Theme.p.selection
                selectedTextColor: Theme.p.text
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.xl
                background: null
                onTextChanged: finder.refresh()
                Keys.onUpPressed: finder.move(-1)
                Keys.onDownPressed: finder.move(1)
                Keys.onReturnPressed: finder.run(finder.current)
                Keys.onEnterPressed: finder.run(finder.current)
            }
            Kbd { text: "Esc"; anchors.right: parent.right; anchors.rightMargin: 14; anchors.verticalCenter: parent.verticalCenter }
            Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Theme.p.hairline }
        }

        ListView {
            id: list
            x: 8
            width: finder.width - 16
            height: Math.min(contentHeight + 12, 430, (finder.parent ? finder.parent.height : 600) - finder.y - 74)  // ends inside the window
            topMargin: 6
            bottomMargin: 6
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            model: finder.items
            ScrollBar.vertical: ThinScrollBar {}
            delegate: Loader {
                required property var modelData
                required property int index
                width: list.width
                sourceComponent: modelData.section ? sectionRow : commandRow
                onLoaded: { item.info = modelData; item.row = index }
            }
        }

        Text {
            visible: finder.items.length === 0
            width: finder.width
            height: 64
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
            text: qsTr("Ничего не найдено")
            color: Theme.p.faint
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.md
        }
    }

    Component {
        id: sectionRow
        Text {
            property var info: ({})
            property int row: -1
            height: 28
            leftPadding: 10
            bottomPadding: 5
            verticalAlignment: Text.AlignBottom
            text: info.section || ""
            textFormat: Text.PlainText
            color: Theme.p.faint
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
            font.weight: Font.DemiBold
        }
    }
    Component {
        id: commandRow
        AbstractButton {
            id: entry
            property var info: ({})
            property int row: -1
            readonly property bool chosen: row === finder.current
            height: 40
            hoverEnabled: true
            onHoveredChanged: if (hovered) finder.current = row
            onClicked: finder.run(row)
            background: Rectangle { radius: Theme.radius.md; color: entry.chosen ? Theme.p.item_selected : "transparent" }
            contentItem: Item {
                Icon {
                    x: 12
                    anchors.verticalCenter: parent.verticalCenter
                    name: entry.info.icon || "chat"
                    tint: entry.chosen ? Theme.p.text : Theme.p.muted
                }
                Text {
                    x: 40
                    width: Math.min(implicitWidth, parent.width - 52 - note.width - hint.width)
                    anchors.verticalCenter: parent.verticalCenter
                    text: entry.info.name || ""
                    textFormat: Text.StyledText
                    elide: Text.ElideRight
                    color: Theme.p.text
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                }
                Text {
                    id: note
                    width: Math.min(implicitWidth, parent.width * 0.4)
                    elide: Text.ElideRight
                    anchors.right: hint.left
                    anchors.rightMargin: 10
                    anchors.verticalCenter: parent.verticalCenter
                    text: entry.info.note || ""
                    textFormat: Text.PlainText
                    color: Theme.p.faint
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                }
                Kbd {
                    id: hint
                    visible: !!entry.info.key
                    width: visible ? implicitWidth : 0
                    text: entry.info.key || ""
                    anchors.right: parent.right
                    anchors.rightMargin: 10
                    anchors.verticalCenter: parent.verticalCenter
                }
            }
        }
    }
}
