import QtQuick
import QtQuick.Controls.Basic

// A small menu above its anchor (`below`: under it): sections and items { section | id, name, note, icon, cloud,
// loaded, selected }.
// On a Mac with Liquid Glass (Design.md, Д15.18) it is drawn in the menus' picture over the window's own
// (mac_layer.py) and its ground is macOS's own glass - a plate under that picture - under the side panel's tint, the
// slider's share of it showing through; a press beside it closes it and does no more, as a Mac's own menus do.
// The keyboard is the menu's while it is open (Ч45): the arrows go over its rows, Enter takes the one they stand at,
// Esc closes it. (On a Mac's glass the menus' picture takes no keyboard, mac_layer.py: there it is the mouse's.)
Popup {
    id: menu
    focus: true
    readonly property KeysBack keysBack: KeysBack { popup: menu }  // and gives them back to where they were (313)
    property var items: []
    property int at_row: -1  // the row the arrows stand at
    function step(by) {
        const all = menu.items || []
        for (let i = at_row < 0 && by < 0 ? all.length - 1 : at_row + by; i >= 0 && i < all.length; i += by) {
            if (!all[i].section && all[i].enabled !== false) {
                at_row = i
                rows.positionViewAtIndex(i, ListView.Contain)
                return
            }
        }
    }
    function take(index) {
        const one = (menu.items || [])[index]
        if (!one || one.section || one.enabled === false) return
        menu.chosen(one.id)
        menu.close()
    }
    property Item anchor
    property point at: Qt.point(-1, -1)  // open at a point (a right click) instead of above `anchor`
    property bool below: false  // under `anchor` rather than above it
    property int menuWidth: 300
    property bool wrapNotes: false  // a note that explains the choice: whole, on several lines
    signal chosen(string id)

    readonly property bool onGlass: MacGlass.menus !== null && parent === MacGlass.menus
    parent: MacGlass.menus ? MacGlass.menus : Overlay.overlay  // a Mac: the menus' picture on macOS's glass (Д15.18)
    width: menuWidth
    padding: 8
    // Where it opens is worked out each time it opens, and again when its size settles or the window's changes.
    // A binding to the anchor's place was worked out only when the anchor changed: opened again from the same chip
    // after the window changed size, the menu came where the chip had been (2026-11-05). It stays in the window;
    // without room on its side of the anchor it goes to the other.
    function place() {
        const room = menu.parent
        if (!room)
            return
        let left = 0, top = 0
        if (at.x >= 0) {
            left = at.x
            top = at.y
        } else if (anchor) {
            // a Mac's pictures lie point over point: the anchor's place in its own picture is its place in the menus'
            const p = onGlass ? anchor.mapToItem(null, 0, 0) : anchor.mapToItem(room, 0, 0)
            const above = p.y - height - 8, under = p.y + anchor.height + 8
            left = p.x - 4
            top = below ? (under + height <= room.height - 8 ? under : above)
                        : (above >= 8 ? above : under)
        }
        x = Math.max(8, Math.min(left, room.width - width - 8))
        y = Math.max(8, Math.min(top, room.height - height - 8))
    }
    // opened from inside another popup (a window in the middle, the settings): its live glass would show the window
    // under that popup, not the popup - such a menu keeps its colour (Design.md, Д7.2)
    property bool overPopup: false
    function inPopup(item) {
        for (; item; item = item.parent) {
            if (item === Overlay.overlay)
                return true
        }
        return false
    }
    onAboutToShow: {
        at_row = (menu.items || []).findIndex(one => one && one.selected)
        overPopup = !onGlass && at.x < 0 && inPopup(anchor)
        place()
        if (onGlass)
            MacGlass.hang(background, background.radius)
    }
    onClosed: if (onGlass) MacGlass.drop(background)
    Connections {  // a press that reached a picture under the menus' all the same (mac_layer.py)
        target: menu.onGlass && menu.visible ? MacGlass : null
        function onPressedBeside() { if (menu.closePolicy & Popup.CloseOnPressOutside) menu.close() }
    }
    Component.onDestruction: if (onGlass && MacGlass) MacGlass.drop(background)
    onHeightChanged: if (visible) place()
    onWidthChanged: if (visible) place()
    Connections {
        target: menu.parent
        function onWidthChanged() { if (menu.visible) menu.place() }
        function onHeightChanged() { if (menu.visible) menu.place() }
    }
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
    // drawn by graphics (Д7.2) it grows from 0.96 with a small spring as it fades in; the processor - a fade alone
    // (growing, it would draw its words anew each frame)
    enter: Transition {
        NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Theme.move.normal }
        NumberAnimation {
            property: "scale"
            from: Theme.effects ? 0.96 : 1
            to: 1
            duration: Theme.effects ? Theme.move.normal : 0
            easing.type: Easing.OutBack
        }
    }
    exit: Transition { NumberAnimation { property: "opacity"; from: 1; to: 0; duration: Theme.move.fast } }

    background: Rectangle {
        id: ground
        radius: Theme.radius.lg
        color: menu.onGlass ? Qt.alpha(Theme.p.desk_glass, 1 - Theme.glass / 100) : Theme.p.popup
        border.color: Theme.p.hairline_strong
        SoftShadow { visible: !menu.onGlass }  // macOS's glass casts its own
        // drawn by graphics: live glass - the window under the menu blurred as it changes (Д7.2)
        Loader {
            active: Theme.effects && ground.visible && !menu.overPopup && !menu.onGlass
            anchors.fill: parent
            sourceComponent: LiveGlass {
                radius: ground.radius
                edge: Theme.p.hairline_strong
                scope: ground.parent  // the menu: its rows too (Д14)
            }
        }
    }

    // no taller than the window: a long list (many models) scrolls inside the menu instead of going past an edge.
    // 0.1.16 step 10: a closed menu builds no rows, an open one only those in sight and a few around - 327 models
    // held the window 317 ms each time their list came, the menu built a row for each even closed
    contentItem: ListView {
        id: rows
        objectName: "menuList"
        focus: true
        Keys.onPressed: (event) => {
            if (event.key === Qt.Key_Down) menu.step(1)
            else if (event.key === Qt.Key_Up) menu.step(-1)
            else if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter) {
                if (!event.isAutoRepeat) menu.take(menu.at_row)
            } else return
            event.accepted = true
        }
        model: menu.visible ? menu.items : []
        implicitHeight: Math.min(contentHeight, (menu.parent ? menu.parent.height : 800) - 16 - menu.topPadding
                                                - menu.bottomPadding)
        interactive: contentHeight > height
        clip: interactive
        boundsBehavior: Flickable.StopAtBounds
        cacheBuffer: 200
        ScrollBar.vertical: ThinScrollBar {}
        // more below (or above): the list goes out softly at that edge - thirty languages stopped at «Португальский»
        // with no sign of the six under it (Д16.2)
        layer.enabled: Theme.effects && interactive
        layer.effect: EdgeFade { scrolled: rows }
        EdgeShade { parent: rows; scrolled: rows; tone: Theme.p.popup }
        delegate: Loader {
            required property var modelData
            required property int index
            width: menu.availableWidth
            sourceComponent: modelData.section ? sectionRow : itemRow
            onLoaded: {
                item.info = modelData
                if (!modelData.section) item.place = index
            }
        }
        onCountChanged: if (count > 0) Qt.callLater(menu.showSelected)
    }
    // the chosen one in sight when it opens: the middle of the list, when it scrolls
    function showSelected() {
        const items = menu.items || []
        for (let i = 0; i < items.length; ++i) {
            if (items[i] && items[i].selected) {
                rows.positionViewAtIndex(i, ListView.Center)
                return
            }
        }
    }
    onOpened: showSelected()

    Component {
        id: sectionRow
        Text {
            property var info: ({})
            // { section: " " } - a line between two groups: it stood as an empty band 28 high (Д16.5)
            readonly property bool line: (info.section || "").trim() === ""
            height: line ? 13 : 28
            Rectangle {
                visible: parent.line
                x: 10
                width: parent.width - 20
                height: 1
                anchors.verticalCenter: parent.verticalCenter
                color: Theme.p.hairline
            }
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
        id: itemRow
        AbstractButton {
            id: entry
            objectName: "menuItem_" + (info.id || "")
            property var info: ({})
            property int place: -1
            readonly property bool pointed: place >= 0 && place === menu.at_row
            // a note wraps (Д16.2): cut to one line, the reason it gave was lost - «только для локальных мод…»
            height: info.note ? Math.max(46, body.implicitHeight + 16) : 36
            hoverEnabled: true
            enabled: info.enabled !== false
            opacity: enabled ? 1 : 0.5
            onClicked: menu.take(place)
            background: Rectangle {
                radius: Theme.radius.md
                color: entry.info.selected ? Theme.p.item_selected
                       : (entry.hovered || entry.pointed ? Theme.p.item_hover : "transparent")
                border.color: entry.pointed ? Theme.p.hairline_strong : "transparent"
            }
            contentItem: Item {
                Icon {
                    x: 10
                    visible: !!entry.info.icon || entry.info.cloud !== undefined
                    anchors.verticalCenter: parent.verticalCenter
                    name: entry.info.icon || (entry.info.cloud ? "cloud" : "cpu")
                    tint: Theme.p.text_soft
                }
                Column {
                    id: body
                    x: 36
                    // the room of the check on the right only where it is: «Открыть в новом окне» was cut by an empty one
                    width: parent.width - x - (entry.info.selected ? 34 : 8)
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: Theme.gap.hair
                    Text {
                        width: parent.width
                        text: entry.info.name || ""
                        textFormat: Text.PlainText
                        elide: Text.ElideRight
                        color: Theme.p.text
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.md
                    }
                    Text {
                        width: parent.width
                        visible: !!entry.info.note
                        text: Theme.unbroken(entry.info.note || "")  // «48 кГц» stays on one line (Д16.2)
                        textFormat: Text.PlainText
                        wrapMode: Text.Wrap
                        maximumLineCount: menu.wrapNotes ? 100 : 3
                        elide: Text.ElideRight
                        lineHeight: 1.15
                        color: entry.info.loaded ? Theme.p.ok : Theme.p.faint
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.sm
                    }
                }
                Icon {
                    visible: !!entry.info.selected
                    name: "check"
                    tint: Theme.p.accent
                    size: 15
                    anchors.right: parent.right
                    anchors.rightMargin: 10
                    anchors.verticalCenter: parent.verticalCenter
                }
            }
        }
    }
}
