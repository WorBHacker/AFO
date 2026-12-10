import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Shapes

// The projects side of the sidebar: which project (a menu with the list and "add"), then its file tree. Folders
// open on a click and load then; files changed in git carry their mark. «Файлы» folds on a click of its head
// (Design.md, Д4.3); `need` - how tall the files want to be, so that the project's chats stand right under them.
// The tree's rail (Д10.4, the user's example): a thin line down its left, each row its piece - straight, or bending
// from the row above's indent to its own where a nested list begins or ends; the open file's dot on it, the line
// above the dot darker; another file opened - the dot goes there on a spring; a folder opened - its rows come one
// after another, a little from the right.
Item {
    id: panel
    // a row's piece of the rail: from `from` (the row above's place) bending to `to`, then straight down to `end`
    // (the darker piece ends at the dot: a clip does not cut a Shape the processor draws). Two points wide, on whole
    // points - a line of one point at 8 % was «не чёткий… слышком тонький» (the user, 2026-12-10); drawn by graphics
    // its bend is smoothed by the curve renderer, the plain one left it in steps
    component RailPiece: Shape {
        id: piece
        property real from
        property real to
        property color ink
        property real end: height
        readonly property real bend: from === to ? 0 : 8
        width: parent ? parent.width : 0
        height: 26
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
            strokeColor: piece.ink
            strokeWidth: 2
            fillColor: "transparent"
            startX: piece.from
            startY: 0
            PathCubic {
                x: piece.to
                y: piece.bend
                control1X: piece.from
                control1Y: piece.bend / 2
                control2X: piece.to
                control2Y: piece.bend / 2
            }
            PathLine { x: piece.to; y: Math.max(piece.bend, piece.end) }
        }
    }
    signal projectMenuRequested(Item anchor)
    signal addRequested()
    property bool folded: false
    // the head, and every row of the tree (a row is 26 high: its count, not the list's own height - no loop); a
    // search's results take what they are given
    readonly property real need: treeHead.y + treeHead.height
                                 + (folded ? 0 : Projects.searchActive ? 100000 : tree.count * 26 + 8)

    AbstractButton {
        id: picker
        objectName: "projectPicker"
        x: 12
        width: parent.width - 24
        height: 36
        hoverEnabled: true
        onClicked: Projects.projectList.length ? panel.projectMenuRequested(picker) : panel.addRequested()
        background: Rectangle {
            radius: Theme.radius.md
            color: picker.hovered ? Theme.p.card_hover : Theme.p.card
            border.color: Theme.p.hairline
        }
        contentItem: Item {
            Icon {
                x: 10
                anchors.verticalCenter: parent.verticalCenter
                name: Projects.currentId ? "folder" : "folder-plus"
                tint: Theme.p.text
            }
            Text {
                x: 34
                width: parent.width - 60
                anchors.verticalCenter: parent.verticalCenter
                text: Projects.currentName || (Projects.projectList.length ? qsTr("Выбрать проект") : qsTr("Добавить проект…"))
                elide: Text.ElideRight
                color: Theme.p.text
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.md
            }
            Icon {
                visible: Projects.projectList.length > 0
                anchors.right: parent.right
                anchors.rightMargin: 10
                anchors.verticalCenter: parent.verticalCenter
                name: "chevron-down"
                size: 14
            }
        }
    }

    function focusSearch() { searchField.forceActiveFocus(); searchField.selectAll() }

    // ---------- search in the project's files ----------

    Item {
        id: searchRow
        visible: Projects.currentId !== ""
        x: 12
        y: picker.height + 8
        width: parent.width - 24
        height: 32
        Field {
            id: searchField
            objectName: "projectSearch"
            width: parent.width - toggles.width - 4
            height: parent.height
            rightPadding: clearSearch.visible ? 30 : 10
            placeholderText: symbolToggle.checked ? qsTr("Поиск определений") : qsTr("Поиск по файлам")
            onTextEdited: Projects.search(text, regexToggle.checked, caseToggle.checked)
            Keys.onEscapePressed: { text = ""; Projects.clearSearch() }
            IconButton {
                id: clearSearch
                visible: searchField.text !== ""
                anchors.right: parent.right
                anchors.rightMargin: 3
                anchors.verticalCenter: parent.verticalCenter
                implicitWidth: 24
                implicitHeight: 24
                iconName: "close"
                tip: qsTr("Очистить (Esc)")
                onClicked: { searchField.text = ""; Projects.clearSearch() }
            }
        }
        Row {
            id: toggles
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            spacing: Theme.gap.xxs
            component Toggle: AbstractButton {
                id: toggle
                property string tip
                checkable: true
                implicitWidth: 28
                implicitHeight: 28
                hoverEnabled: true
                opacity: enabled ? 1 : 0.4
                onToggled: {
                    if (symbolToggle.checked !== Projects.symbolSearch)
                        Projects.setSymbolSearch(symbolToggle.checked)  // runs the query again
                    else
                        Projects.search(searchField.text, regexToggle.checked, caseToggle.checked)
                }
                background: Rectangle {
                    radius: Theme.radius.md
                    color: toggle.checked ? Theme.p.item_selected : (toggle.hovered ? Theme.p.item_hover : "transparent")
                    border.color: toggle.checked ? Theme.p.accent : "transparent"
                }
                contentItem: Text {
                    text: toggle.text
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                    color: toggle.checked ? Theme.p.text : Theme.p.muted
                    font.family: Theme.monoFont
                    font.pixelSize: Theme.font.sm
                }
                ToolTip.visible: hovered
                ToolTip.delay: 600
                ToolTip.text: tip
            }
            Toggle {
                id: caseToggle
                enabled: !symbolToggle.checked
                text: "Aa"
                tip: qsTr("Учитывать регистр (без этого — только если в запросе есть заглавные)")
            }
            Toggle { id: regexToggle; enabled: !symbolToggle.checked; text: ".*"; tip: qsTr("Регулярное выражение") }
            Toggle {
                id: symbolToggle
                objectName: "symbolToggle"
                text: "ƒ"
                tip: qsTr("Только определения: функции, классы, методы — по индексу символов (Класс.метод тоже можно)")
            }
        }
    }

    Item {
        id: treeHead
        objectName: "filesHead"
        visible: Projects.currentId !== ""
        x: 18
        y: searchRow.y + searchRow.height + 6
        width: parent.width - 30
        height: 28
        Icon {  // a click on the head folds the files (Д4.3)
            x: -14
            anchors.verticalCenter: parent.verticalCenter
            name: panel.folded ? "chevron-right" : "chevron-down"
            size: 12
            tint: Theme.p.faint
        }
        Text {
            width: parent.width - 30
            anchors.verticalCenter: parent.verticalCenter
            text: Projects.searchActive ? Projects.searchSummary : qsTr("Файлы")
            elide: Text.ElideRight
            color: Theme.p.faint
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
            font.weight: Font.DemiBold
        }
        TapHandler { onTapped: panel.folded = !panel.folded }
        IconButton {
            visible: !Projects.searchActive
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            implicitWidth: 26
            implicitHeight: 26
            iconName: "refresh"
            tip: qsTr("Обновить дерево и git (F5)")
            onClicked: Projects.refresh()
        }
    }

    ListView {
        id: results
        objectName: "searchResults"
        visible: Projects.currentId !== "" && Projects.searchActive && !panel.folded
        x: 8
        y: treeHead.y + treeHead.height + 2
        width: parent.width - 16
        height: parent.height - y
        clip: true
        layer.enabled: Theme.effects  // its rows go out softly at the edge they scroll under (EdgeFade.qml, Д15.7)
        layer.effect: EdgeFade { scrolled: results }
        EdgeShade { parent: results; scrolled: results; tone: onPanel }  // the processor's (Д15.8)
        model: Projects.searchRows
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ThinScrollBar {}
        delegate: AbstractButton {
            id: hit
            required property var modelData
            readonly property bool isFile: modelData.kind === "file"
            readonly property bool isSymbol: modelData.kind === "symbol"
            width: results.width
            height: isSymbol ? 40 : (isFile ? 28 : 24)
            hoverEnabled: true
            onClicked: Projects.openFileAt(modelData.path, isFile ? 1 : modelData.line)
            ToolTip.visible: isSymbol && hovered
            ToolTip.delay: 700
            ToolTip.text: modelData.tip || ""
            background: Rectangle {
                radius: Theme.radius.sm
                color: hit.hovered ? Theme.p.item_hover : "transparent"
            }
            contentItem: Item {
                Icon {
                    visible: hit.isFile
                    x: 6
                    anchors.verticalCenter: parent.verticalCenter
                    name: "file"
                    size: 14
                    tint: Theme.p.muted
                }
                Text {
                    id: hitName
                    visible: hit.isFile
                    x: 26
                    width: Math.max(0, Math.min(implicitWidth, parent.width * 0.6))
                    elide: Text.ElideRight
                    anchors.verticalCenter: parent.verticalCenter
                    text: hit.modelData.name
                    color: Theme.p.text
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                    font.weight: Font.DemiBold
                }
                Text {
                    visible: hit.isFile
                    x: hitName.x + hitName.width + 6
                    width: Math.max(0, parent.width - x - 34)
                    anchors.verticalCenter: parent.verticalCenter
                    text: hit.modelData.folder
                    elide: Text.ElideMiddle
                    color: Theme.p.faint
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.xs
                }
                Text {
                    visible: hit.isFile
                    anchors.right: parent.right
                    anchors.rightMargin: 8
                    anchors.verticalCenter: parent.verticalCenter
                    text: hit.modelData.count
                    color: Theme.p.faint
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.xs
                }
                // a definition from the symbol index: badge, name, its class; file and line under them
                SymbolBadge {
                    visible: hit.isSymbol
                    x: 6
                    y: 5
                    badge: hit.modelData.badge || ""
                }
                Text {
                    id: symbolName
                    visible: hit.isSymbol
                    x: 30
                    y: 3
                    width: Math.min(implicitWidth, parent.width - x - 8)
                    text: hit.modelData.name
                    elide: Text.ElideRight
                    color: Theme.p.text
                    font.family: Theme.monoFont
                    font.pixelSize: Theme.font.sm
                    font.weight: Font.DemiBold
                }
                Text {
                    visible: hit.isSymbol && !!hit.modelData.container
                    x: symbolName.x + symbolName.width + 6
                    y: 4
                    width: Math.max(0, parent.width - x - 8)
                    text: hit.modelData.container || ""
                    elide: Text.ElideLeft
                    color: Theme.p.faint
                    font.family: Theme.monoFont
                    font.pixelSize: Theme.font.xs
                }
                Text {
                    visible: hit.isSymbol
                    x: 30
                    y: 21
                    width: parent.width - x - 8
                    text: hit.modelData.folder
                    elide: Text.ElideMiddle
                    color: Theme.p.faint
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.xs
                }
                Text {
                    id: lineNo
                    visible: !hit.isFile && !hit.isSymbol
                    x: 10
                    width: 34
                    anchors.verticalCenter: parent.verticalCenter
                    horizontalAlignment: Text.AlignRight
                    text: hit.modelData.line
                    color: Theme.p.faint
                    font.family: Theme.monoFont
                    font.pixelSize: Theme.font.xs
                }
                Item {
                    visible: !hit.isFile && !hit.isSymbol
                    x: 52
                    width: parent.width - x - 4
                    height: parent.height
                    clip: true
                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: hit.modelData.html
                        textFormat: Text.RichText
                        color: Theme.p.text_soft
                        font.family: Theme.monoFont
                        font.pixelSize: Theme.font.sm
                    }
                }
            }
        }
    }

    ListView {
        id: tree
        objectName: "projectTree"
        visible: Projects.currentId !== "" && !Projects.searchActive && !panel.folded
        x: 8
        y: treeHead.y + treeHead.height + 2
        width: parent.width - 16
        height: parent.height - y
        clip: true
        layer.enabled: Theme.effects  // its rows go out softly at the edge they scroll under (EdgeFade.qml, Д15.7)
        layer.effect: EdgeFade { scrolled: tree }
        EdgeShade { parent: tree; scrolled: tree; tone: onPanel }  // the processor's (Д15.8)
        model: Projects.treeModel
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ThinScrollBar {}
        // the rail's place at a depth: left of the row's chevron
        function rail(depth) { return 4 + depth * 14 }
        // the open file's dot, in the list's own height: the line above it is darker
        readonly property real dotAt: railDot.visible ? railDot.y + railDot.height / 2 : -1
        // a folder opened: its rows come one after another, a little from the right (at most twelve wait their turn)
        add: Transition {
            id: adding
            SequentialAnimation {
                PropertyAction { property: "opacity"; value: 0 }
                PauseAnimation {
                    duration: Math.min(adding.ViewTransition.index - adding.ViewTransition.targetIndexes[0], 12)
                              * Theme.move.stagger
                }
                ParallelAnimation {
                    NumberAnimation { property: "opacity"; to: 1; duration: Theme.move.normal }
                    NumberAnimation {
                        property: "x"; from: 4; to: 0; duration: Theme.move.normal; easing.type: Easing.OutCubic
                    }
                }
            }
        }
        displaced: Transition {  // the rows below make room; one still coming in comes all the way
            NumberAnimation { property: "y"; duration: Theme.move.normal; easing.type: Easing.OutCubic }
            NumberAnimation { property: "opacity"; to: 1; duration: Theme.move.fast }
            NumberAnimation { property: "x"; to: 0; duration: Theme.move.fast }
        }
        Rectangle {  // the open file's dot on the rail
            id: railDot
            objectName: "railDot"
            property bool placed: false  // set the moment after it shows: it does not fly in from the top
            z: 2
            visible: Projects.openRow >= 0
            width: 6
            height: width
            radius: width / 2
            color: Theme.p.accent
            x: tree.rail(Projects.openDepth) - width / 2
            y: Projects.openRow * 26 + 13 - height / 2
            Behavior on y {
                enabled: railDot.placed && !Theme.still
                SpringAnimation { spring: Theme.spring.soft.spring; damping: Theme.spring.soft.damping; epsilon: 0.25 }
            }
            Behavior on x {
                enabled: railDot.placed && !Theme.still
                SpringAnimation { spring: Theme.spring.soft.spring; damping: Theme.spring.soft.damping; epsilon: 0.25 }
            }
            onVisibleChanged: {
                placed = false
                if (visible)
                    Qt.callLater(() => railDot.placed = railDot.visible)
            }
            Component.onCompleted: if (visible) Qt.callLater(() => railDot.placed = railDot.visible)
        }
        delegate: AbstractButton {
            id: node
            objectName: "treeRow_" + path
            required property int index
            required property string name
            required property string path
            required property int depth
            required property bool dir
            required property bool open
            required property string status
            required property bool secret
            required property int above
            readonly property bool selected: !dir && Projects.openPath === path
            readonly property int indent: 10 + depth * 14
            // how much of its piece of the rail lies above the open file's dot: drawn darker
            readonly property real dark: Math.max(0, Math.min(height, tree.dotAt - y))
            width: tree.width
            height: 26
            hoverEnabled: true
            onClicked: dir ? Projects.toggleDir(index) : Projects.openFile(path, false)
            background: Item {
                Rectangle {
                    anchors.fill: parent
                    radius: Theme.radius.sm
                    color: node.selected ? Theme.p.item_selected : (node.hovered ? Theme.p.item_hover : "transparent")
                }
                RailPiece {
                    objectName: "railPiece"
                    from: tree.rail(node.above < 0 ? node.depth : node.above)
                    to: tree.rail(node.depth)
                    ink: Theme.p.hairline_strong
                }
                RailPiece {  // above the open file's dot: darker
                    objectName: "railDark"
                    visible: node.dark > 0
                    from: tree.rail(node.above < 0 ? node.depth : node.above)
                    to: tree.rail(node.depth)
                    end: node.dark
                    ink: Theme.p.text_soft
                }
            }
            contentItem: Item {
                Icon {
                    x: node.indent
                    visible: node.dir
                    anchors.verticalCenter: parent.verticalCenter
                    name: node.open ? "chevron-down" : "chevron-right"
                    size: 12
                    tint: Theme.p.faint
                }
                Icon {
                    x: node.indent + 14
                    anchors.verticalCenter: parent.verticalCenter
                    name: node.dir ? "folder" : node.secret ? "lock" : "file"
                    size: 14
                    tint: node.secret ? Theme.p.warn : node.dir ? Theme.p.muted : Theme.p.faint
                }
                Text {
                    x: node.indent + 34
                    width: parent.width - x - 22
                    anchors.verticalCenter: parent.verticalCenter
                    text: node.name
                    elide: Text.ElideMiddle
                    color: node.status && node.status !== "•" ? mark.colour
                           : node.selected ? Theme.p.text : Theme.p.text_soft
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                    font.strikeout: node.status === "D"
                }
                GitMark {
                    id: mark
                    mark: node.status
                    anchors.right: parent.right
                    anchors.rightMargin: 8
                    anchors.verticalCenter: parent.verticalCenter
                }
            }
            ToolTip.visible: hovered && (name.length > 28 || secret)
            ToolTip.delay: 700
            ToolTip.text: secret ? qsTr("%1 — секретный файл: моделям не показывается").arg(path) : path
        }
    }

    Text {
        visible: Projects.currentId === ""
        x: 18
        y: picker.height + 16
        width: parent.width - 36
        wrapMode: Text.Wrap
        text: qsTr("Проект — папка с кодом: её файлы, поиск по ним, git, процессы и порты, терминалы.")
        color: Theme.p.faint
        lineHeight: 1.3
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.sm
    }

    Connections {
        target: Projects
        function onProjectChanged() { searchField.text = "" }
    }
}
