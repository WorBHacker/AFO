import QtQuick
import QtQuick.Controls.Basic

// The settings (Design.md, Д2.1; the user's word: «нужен всплывающий окно», not a sheet on the far side): one window in
// the middle, on frozen glass as the dialogs; the sections on the left, the page on the right. The pages are put in it
// as its children (SettingsPage); those with no `backTo` are its sections, in their order. Esc and a press beside it
// close it. Opened with no page asked for, it shows the section seen last, or the first.
Popup {
    id: win
    objectName: "settingsWindow"
    property var page: null  // the page seen
    property var sections: []
    property var lastSection: null
    default property alias pages: area.data

    // the section a page belongs to: itself, or the one its arrows lead back to
    function sectionOf(p) {
        while (p && p.backTo)
            p = p.backTo
        return p
    }
    function show(p) {
        page = p
        lastSection = sectionOf(p)
        if (!opened)  // closed, or on its way out: open again
            open()
    }
    function showSettings() { show(lastSection || sections[0]) }

    Component.onCompleted: {
        const found = []
        for (const child of area.children) {
            if (child.navName === undefined)
                continue
            child.window = win
            if (!child.backTo)
                found.push(child)
        }
        sections = found
    }
    onAboutToShow: if (!page) page = lastSection || sections[0]

    parent: Overlay.overlay
    x: Math.round((parent.width - width) / 2)
    y: Math.round((parent.height - height) / 2)
    width: Math.min(1000, parent.width - 64)
    height: Math.min(720, parent.height - 64)
    padding: 0
    modal: true
    focus: true
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
    Overlay.modal: Rectangle { color: Theme.p.scrim }
    enter: Transition { NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Theme.move.normal; easing.type: Easing.OutCubic } }
    exit: Transition { NumberAnimation { property: "opacity"; from: 1; to: 0; duration: Theme.move.fast; easing.type: Easing.OutCubic } }

    background: Frosted { popup: win }

    contentItem: Item {
        Item {
            id: nav
            objectName: "settingsNav"
            width: 216
            height: parent.height
            Text {
                id: navTitle
                x: 20
                y: 20
                text: qsTr("Настройки")
                color: Theme.p.text
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.xl
                font.weight: Font.DemiBold
            }
            Column {
                x: 10
                y: navTitle.y + navTitle.height + 16
                width: parent.width - 20
                spacing: Theme.gap.xxs
                Repeater {
                    model: win.sections
                    delegate: AbstractButton {
                        id: entry
                        required property var modelData
                        objectName: modelData.navName
                        readonly property bool warn: modelData.warn
                        readonly property bool chosen: win.sectionOf(win.page) === modelData
                        width: parent ? parent.width : 196
                        implicitHeight: 34
                        hoverEnabled: true
                        text: modelData.title
                        onClicked: modelData.open()
                        background: Rectangle {
                            radius: Theme.radius.md
                            color: entry.chosen ? Theme.p.item_selected : entry.hovered ? Theme.p.item_hover : "transparent"
                        }
                        contentItem: Item {
                            Icon {
                                id: mark
                                x: 10
                                anchors.verticalCenter: parent.verticalCenter
                                name: entry.modelData.iconName
                                size: 16
                                tint: entry.chosen ? Theme.p.accent : Theme.p.text_soft
                            }
                            Text {
                                x: mark.x + mark.width + 10
                                width: parent.width - x - (dot.visible ? 22 : 8)
                                anchors.verticalCenter: parent.verticalCenter
                                elide: Text.ElideRight
                                text: entry.text
                                color: Theme.p.text
                                font.family: Theme.uiFont
                                font.pixelSize: Theme.font.md
                                font.weight: entry.chosen ? Font.DemiBold : Font.Normal
                            }
                            Rectangle {
                                id: dot
                                visible: entry.warn
                                anchors.right: parent.right
                                anchors.rightMargin: 10
                                anchors.verticalCenter: parent.verticalCenter
                                width: 7
                                height: 7
                                radius: height / 2
                                color: Theme.p.warn
                            }
                        }
                    }
                }
            }
        }
        Rectangle {
            x: nav.width
            width: 1
            height: parent.height
            color: Theme.p.hairline
        }
        Item {
            id: area
            objectName: "settingsArea"
            x: nav.width + 1
            width: parent.width - x
            height: parent.height
        }
    }
}
