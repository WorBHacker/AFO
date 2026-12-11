import QtQuick
import QtQuick.Controls.Basic

// The settings (Design.md, Д2.1; the user's word: «нужен всплывающий окно», not a sheet on the far side): one window in
// the middle, on frozen glass as the dialogs; the sections on the left, the page on the right. The pages are put in it
// as its children (SettingsPage); those with no `backTo` are its sections, in their order. Esc and a press beside it
// close it. Opened with no page asked for, it shows the section seen last, or the first. Over the sections - the search
// (Д2.6): the rows of every page by their name, their line and their «Подробнее»; a found one opens its page at it.
Popup {
    id: win
    objectName: "settingsWindow"
    property var page: null  // the page seen
    property var sections: []
    property var lastSection: null
    property var probe: null  // the page looked through by the search: seen for that moment, as if it were open
    property string query: ""  // the search field's words
    property var found: []  // what they found: {page, row, title, where}; asked again at each change of the words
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

    // the rows of a page that would be seen on it now (a row hidden by its state - «Придумайте пароль» once there is
    // one - is not found): the page is made seen for this moment, nothing is drawn meanwhile
    function rowsOf(p) {
        const rows = []
        const walk = (item) => {
            for (const child of item.children) {
                if (!child.visible)
                    continue
                if (child.settingRow === true && (child.title || "") !== "")
                    rows.push(child)
                else
                    walk(child)
            }
        }
        probe = p
        walk(p)
        probe = null
        return rows
    }
    // the pages first by their title, then the rows: by their name before their line and «Подробнее»; 30 at most
    function search(text) {
        const words = text.trim().toLowerCase()
        const byTitle = [], byWords = []
        for (const child of area.children) {
            if (child.navName === undefined)
                continue
            if (child.title.toLowerCase().indexOf(words) >= 0)
                byTitle.push({ page: child, row: null, title: child.title,
                               where: child.backTo ? win.sectionOf(child).title : "" })
            for (const row of rowsOf(child)) {
                const name = (row.title || "").toLowerCase()
                const said = ((row.hint || "") + " " + (row.more || "")).toLowerCase()
                const hit = { page: child, row: row, title: row.title, where: child.title }
                if (name.indexOf(words) >= 0)
                    byTitle.push(hit)
                else if (said.indexOf(words) >= 0)
                    byWords.push(hit)
            }
        }
        return byTitle.concat(byWords).slice(0, 30)
    }
    // a found row: its page, scrolled to it, the row lit for a moment
    function go(hit) {
        hit.page.open()
        if (!hit.row)
            return
        hit.page.reveal(hit.row)
        if (hit.row.lit !== undefined)
            hit.row.lit = true
    }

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
        height = fits
    }
    onAboutToShow: if (!page) page = lastSection || sections[0]
    onClosed: searchField.text = ""  // opened again: the sections, not an old search
    onQueryChanged: found = query.trim() === "" ? [] : search(query)

    // as tall as its page, from 480 (or what the sections need) to 720 (Design.md, Д2.7, З38: «Вид» had five rows in
    // 720, the lower half empty); the top stands where the tallest window's would - a change of page moves the bottom
    // alone, and the sections on the left keep their places. It grows at once - no part of the page lies under its
    // bottom for a moment, where a click would close it; it shrinks over move.normal (at once with less motion)
    readonly property real tallest: Math.min(720, parent.height - 64)
    readonly property real least: Math.min(tallest, Math.max(480, sectionList.y + sectionList.height + 12))
    readonly property real fits: Math.round(Math.max(least, Math.min(tallest, page ? page.wants : tallest)))
    function fit() {
        if (!opened || fits >= height || Theme.move.normal === 0) {
            shrinking.stop()
            height = fits
        } else {
            shrinking.to = fits
            shrinking.restart()
        }
    }
    onFitsChanged: fit()
    parent: MacGlass.root ? MacGlass.root : Overlay.overlay  // a Mac: the layer on macOS's glass (Д15.17)
    x: Math.round((parent.width - width) / 2)
    y: Math.round((parent.height - tallest) / 2)
    width: Math.min(Theme.window.wide, parent.width - 64)  // the wide window (Д3.4)
    NumberAnimation { id: shrinking; target: win; property: "height"; duration: Theme.move.normal; easing.type: Easing.OutCubic }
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
            Field {
                id: searchField
                objectName: "settingsSearch"
                x: 10
                y: navTitle.y + navTitle.height + 14
                width: parent.width - 20
                placeholderText: qsTr("Поиск")
                onTextChanged: win.query = text
                onAccepted: if (win.found.length > 0) win.go(win.found[0])
                // Esc empties the field first; an empty one lets the window close
                Keys.onShortcutOverride: (event) => event.accepted = event.key === Qt.Key_Escape && text !== ""
                Keys.onEscapePressed: (event) => { if (text !== "") text = ""; else event.accepted = false }
            }
            Column {
                id: sectionList
                visible: win.query.trim() === ""
                x: 10
                y: searchField.y + searchField.height + 12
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
        // what the search found, in place of the sections
        Flickable {
            id: hits
            objectName: "settingsFound"
            visible: win.query.trim() !== ""
            x: 10
            y: searchField.y + searchField.height + 12
            width: nav.width - 20
            height: parent.height - y - 10
            contentHeight: hitList.height
            boundsBehavior: Flickable.StopAtBounds
            clip: true
            ScrollBar.vertical: ThinScrollBar {}
            Column {
                id: hitList
                width: parent.width
                spacing: Theme.gap.xxs
                Text {
                    objectName: "settingsNothing"
                    visible: win.found.length === 0
                    width: parent.width
                    leftPadding: 10
                    topPadding: 6
                    wrapMode: Text.Wrap
                    text: qsTr("Ничего не нашлось")
                    color: Theme.p.muted
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                }
                Repeater {
                    model: win.found
                    delegate: AbstractButton {
                        id: hit
                        required property var modelData
                        readonly property string where: modelData.where  // the page or the section it is on
                        objectName: "settingsHit"
                        width: parent ? parent.width : 196
                        implicitHeight: hitWords.height + 14
                        hoverEnabled: true
                        text: modelData.title
                        onClicked: win.go(modelData)
                        background: Rectangle {
                            radius: Theme.radius.md
                            color: hit.hovered ? Theme.p.item_hover : "transparent"
                        }
                        contentItem: Item {
                            Column {
                                id: hitWords
                                x: 10
                                width: parent.width - 20
                                anchors.verticalCenter: parent.verticalCenter
                                Text {
                                    width: parent.width
                                    elide: Text.ElideRight
                                    text: hit.text
                                    color: Theme.p.text
                                    font.family: Theme.uiFont
                                    font.pixelSize: Theme.font.md
                                }
                                Text {
                                    visible: text !== ""
                                    width: parent.width
                                    elide: Text.ElideRight
                                    text: hit.where
                                    color: Theme.p.faint
                                    font.family: Theme.uiFont
                                    font.pixelSize: Theme.font.sm
                                }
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
