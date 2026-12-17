import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// (72.3) The chat's canvas (app/ui/canvas_view.py, `ChatCanvas` - its place's; `Canvas` is QtQuick's own type): a document beside the conversation, or
// the area's tab «Холст» where the area is narrow (ChatArea.qml). The text is changed by hand - a pause saves it as a
// version; «Просмотр» draws it as an answer is drawn; a selection is rewritten by the chat's model («Изменить
// выделенное»), its replacement compared with it under «Принять» / «Отклонить»; «Версии» lists them, compares two and
// brings one back. The field takes the text only when it comes anew (`ChatCanvas.textReplaced`): bound, every save would
// put the cursor back to the start.
Rectangle {
    id: panel
    objectName: "canvasPanel"
    property bool beside: true  // beside the conversation: a hairline on its left
    color: Theme.p.window
    clip: true

    Rectangle {
        visible: panel.beside
        width: 1
        height: parent.height
        color: Theme.p.hairline
    }

    Column {
        id: head
        x: 16
        y: 12
        width: parent.width - 28
        spacing: Theme.gap.xs
        Item {
            width: parent.width
            height: 30
            Column {
                width: Math.max(0, tools.x - 8)
                anchors.verticalCenter: parent.verticalCenter
                Text {
                    objectName: "canvasTitle"
                    width: parent.width
                    text: ChatCanvas.hasCanvas ? ChatCanvas.title : qsTr("Холст")
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    color: Theme.p.text
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                    font.weight: Font.DemiBold
                }
                Text {
                    objectName: "canvasStatus"
                    visible: text !== ""
                    width: parent.width
                    text: ChatCanvas.status
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    color: Theme.p.faint
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.xs
                }
            }
            Row {
                id: tools
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                spacing: Theme.gap.xs
                IconButton {
                    id: listButton
                    objectName: "canvasList"
                    visible: ChatCanvas.canvases.length > 1
                    iconName: "layers"
                    tip: qsTr("Другие холсты этого чата")
                    onClicked: { canvasMenu.anchor = listButton; canvasMenu.open() }
                }
                IconButton {
                    objectName: "canvasPreview"
                    visible: ChatCanvas.hasCanvas && ChatCanvas.kind !== "table" && !ChatCanvas.versionsOpen
                    iconName: ChatCanvas.preview ? "edit" : "outline"
                    tip: ChatCanvas.preview ? qsTr("Править текст") : qsTr("Просмотр")
                    onClicked: ChatCanvas.setPreview(!ChatCanvas.preview)
                }
                IconButton {
                    objectName: "canvasVersions"
                    visible: ChatCanvas.hasCanvas
                    iconName: "history"
                    tip: qsTr("Версии")
                    onClicked: ChatCanvas.versionsOpen ? ChatCanvas.closeVersions() : ChatCanvas.openVersions()
                }
                IconButton {
                    id: moreButton
                    objectName: "canvasMore"
                    iconName: "dots"
                    tip: qsTr("Ещё")
                    onClicked: { moreMenu.anchor = moreButton; moreMenu.open() }
                }
                IconButton {
                    objectName: "canvasClose"
                    visible: panel.beside
                    iconName: "close"
                    tip: qsTr("Спрятать холст")
                    onClicked: ChatCanvas.close()
                }
            }
        }
        Text {
            objectName: "canvasError"
            visible: ChatCanvas.error !== ""
            width: parent.width
            wrapMode: Text.Wrap
            text: ChatCanvas.error
            textFormat: Text.PlainText
            color: Theme.p.error
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
        }
        PlainButton {
            objectName: "canvasReread"
            visible: ChatCanvas.stale
            iconName: "refresh"
            text: qsTr("Перечитать")
            onClicked: ChatCanvas.reread()
        }
    }

    // ---------- nothing yet ----------
    Column {
        objectName: "canvasEmpty"
        visible: !ChatCanvas.hasCanvas
        x: 16
        y: head.y + head.height + 24
        width: parent.width - 32
        spacing: Theme.gap.md
        Text {
            width: parent.width
            wrapMode: Text.Wrap
            text: qsTr("В холсте пока ничего нет. Нажмите «В холст» под ответом модели — или начните новый документ.")
            color: Theme.p.text_soft
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.md
        }
        PlainButton {
            objectName: "canvasNew"
            kind: "primary"
            iconName: "plus"
            text: qsTr("Новый документ")
            onClicked: ChatCanvas.create()
        }
    }

    // ---------- the text ----------
    Rectangle {
        id: page
        objectName: "canvasPage"
        visible: ChatCanvas.hasCanvas && !ChatCanvas.versionsOpen
        x: 12
        y: head.y + head.height + 8
        width: parent.width - 24
        height: Math.max(0, parent.height - y - foot.height - 16)
        radius: Theme.radius.md
        color: Theme.p.card
        border.color: editor.activeFocus ? Theme.p.accent : Theme.p.hairline_strong
        ScrollView {
            id: writing
            visible: !ChatCanvas.preview && !panel.tabled
            anchors.fill: parent
            anchors.margins: 2
            ScrollBar.vertical: ThinScrollBar {}
            TextArea {
                id: editor
                objectName: "canvasEditor"
                wrapMode: TextArea.Wrap
                selectByMouse: true
                persistentSelection: true  // the selection stays while the instruction is typed below
                color: Theme.p.text
                selectionColor: Theme.p.selection
                selectedTextColor: Theme.p.text
                font.family: ChatCanvas.kind === "text" ? Theme.uiFont : Theme.monoFont
                font.pixelSize: Theme.font.md
                padding: 12
                background: null
                readOnly: ChatCanvas.pending || ChatCanvas.busy && ChatCanvas.pending
                onTextChanged: if (!panel.filling) ChatCanvas.edited(text)
            }
        }
        CanvasTable {  // (72.8) a table: its cells
            visible: panel.tabled
            anchors.fill: parent
            anchors.margins: 2
        }
        Image {  // (72.9) a drawing: «Просмотр» shows it as drawn, cleaned of what would run or fetch
            objectName: "canvasDrawing"
            visible: ChatCanvas.preview && ChatCanvas.kind === "svg"
            anchors.fill: parent
            anchors.margins: 12
            source: visible ? ChatCanvas.svgUrl : ""
            sourceSize: Qt.size(Math.max(16, width), Math.max(16, height))
            fillMode: Image.PreserveAspectFit
            cache: false
            asynchronous: true
        }
        Column {  // (72.10) a page: its picture without the internet, and the person's browser with it
            objectName: "canvasPageView"
            visible: ChatCanvas.preview && ChatCanvas.kind === "html"
            anchors.fill: parent
            anchors.margins: 12
            spacing: Theme.gap.sm
            PlainButton {
                objectName: "canvasBrowser"
                iconName: "external"
                text: qsTr("Открыть в браузере")
                onClicked: ChatCanvas.openInBrowser()
            }
            Image {
                objectName: "canvasPicture"
                visible: ChatCanvas.pictureUrl !== ""
                width: parent.width
                height: Math.max(0, parent.height - y)
                source: ChatCanvas.pictureUrl
                fillMode: Image.PreserveAspectFit
                horizontalAlignment: Image.AlignLeft
                verticalAlignment: Image.AlignTop
                cache: false
            }
        }
        Flickable {
            objectName: "canvasPreviewView"
            visible: ChatCanvas.preview && ChatCanvas.kind === "text"
            anchors.fill: parent
            anchors.margins: 12
            contentHeight: shown.height
            clip: true
            ScrollBar.vertical: ThinScrollBar {}
            Column {
                id: shown
                width: parent.width
                spacing: Theme.gap.xl
                Repeater {
                    model: ChatCanvas.segments
                    delegate: Loader {
                        required property var modelData
                        width: shown.width
                        sourceComponent: modelData.kind === "code" ? codePiece : prosePiece
                        onLoaded: item.info = modelData
                    }
                }
            }
        }
    }
    Component { id: prosePiece; Prose { width: parent ? parent.width : 0 } }
    Component { id: codePiece; CodeBlock { width: parent ? parent.width : 0 } }
    property bool filling: false  // the field takes a text that came anew: not a hand's edit
    readonly property bool tabled: ChatCanvas.kind === "table" && ChatCanvas.tableColumns > 0  // (72.8)
    Connections {
        target: ChatCanvas
        function onTextReplaced() {
            panel.filling = true
            editor.text = ChatCanvas.text
            panel.filling = false
        }
    }
    Component.onCompleted: { filling = true; editor.text = ChatCanvas.text; filling = false }

    // ---------- versions ----------
    Column {
        objectName: "canvasVersionsView"
        visible: ChatCanvas.hasCanvas && ChatCanvas.versionsOpen
        x: 12
        y: head.y + head.height + 8
        width: parent.width - 24
        height: Math.max(0, parent.height - y - 12)
        spacing: Theme.gap.sm
        ListView {
            id: versionList
            width: parent.width
            height: ChatCanvas.compareLines.length > 0 ? Math.min(contentHeight, parent.height * 0.4) : parent.height
            clip: true
            model: ChatCanvas.versions
            spacing: Theme.gap.xxs
            ScrollBar.vertical: ThinScrollBar {}
            delegate: Rectangle {
                id: versionRow
                required property var modelData
                width: versionList.width
                height: 46
                radius: Theme.radius.md
                color: modelData.live ? Theme.p.item_selected : (hover.hovered ? Theme.p.item_hover : "transparent")
                HoverHandler { id: hover }
                Column {
                    x: 10
                    width: parent.width - actions.width - 24
                    anchors.verticalCenter: parent.verticalCenter
                    Text {
                        width: parent.width
                        text: versionRow.modelData.label + (versionRow.modelData.live ? qsTr(" · сейчас") : "")
                        elide: Text.ElideRight
                        color: Theme.p.text
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.md
                    }
                    Text {
                        width: parent.width
                        text: versionRow.modelData.note
                        textFormat: Text.PlainText
                        elide: Text.ElideRight
                        color: Theme.p.faint
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.xs
                    }
                }
                Row {
                    id: actions
                    visible: !versionRow.modelData.live
                    anchors.right: parent.right
                    anchors.rightMargin: 6
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: Theme.gap.xs
                    PlainButton {
                        objectName: "canvasCompare"
                        text: qsTr("Сравнить")
                        onClicked: ChatCanvas.compare(versionRow.modelData.number, 0)
                    }
                    PlainButton {
                        objectName: "canvasRestore"
                        text: qsTr("Вернуть эту версию")
                        enabled: !ChatCanvas.busy
                        onClicked: ChatCanvas.restore(versionRow.modelData.number)
                    }
                }
            }
        }
        Text {
            visible: ChatCanvas.compareTitle !== ""
            text: ChatCanvas.compareTitle
            color: Theme.p.text_soft
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
            font.weight: Font.DemiBold
        }
        DiffLines {
            objectName: "canvasCompareLines"
            visible: ChatCanvas.compareLines.length > 0
            width: parent.width
            height: Math.max(0, parent.height - versionList.height - 40)
            lines: ChatCanvas.compareLines
        }
    }

    // ---------- a selection rewritten ----------
    Column {
        id: foot
        visible: ChatCanvas.hasCanvas && !ChatCanvas.versionsOpen && !ChatCanvas.preview && ChatCanvas.kind === "text"
        x: 12
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 12
        width: parent.width - 24
        spacing: Theme.gap.sm
        height: visible ? implicitHeight : 0
        Column {
            objectName: "canvasPending"
            visible: ChatCanvas.pending
            width: parent.width
            spacing: Theme.gap.sm
            Text {
                width: parent.width
                text: ChatCanvas.pendingNote
                textFormat: Text.PlainText
                elide: Text.ElideRight
                color: Theme.p.text_soft
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.sm
            }
            DiffLines {
                width: parent.width
                height: Math.min(contentHeight, 180)
                lines: ChatCanvas.pendingLines
            }
            Row {
                spacing: Theme.gap.md
                PlainButton {
                    objectName: "canvasAccept"
                    kind: "primary"
                    iconName: "check"
                    text: qsTr("Принять")
                    enabled: !ChatCanvas.busy
                    onClicked: ChatCanvas.accept()
                }
                PlainButton {
                    objectName: "canvasDecline"
                    text: qsTr("Отклонить")
                    onClicked: ChatCanvas.decline()
                }
            }
        }
        Row {
            visible: !ChatCanvas.pending
            width: parent.width
            spacing: Theme.gap.md
            Field {
                id: instruction
                objectName: "canvasInstruction"
                width: parent.width - change.width - parent.spacing
                placeholderText: qsTr("Что сделать с выделенным: короче, проще, по-английски…")
                onAccepted: if (change.enabled) change.clicked()
            }
            PlainButton {
                id: change
                objectName: "canvasRewrite"
                iconName: "sparkle"
                text: qsTr("Изменить выделенное")
                enabled: !ChatCanvas.busy && editor.selectedText !== "" && instruction.text.trim() !== ""
                onClicked: {
                    ChatCanvas.rewrite(editor.selectionStart, editor.selectionEnd, instruction.text)
                    instruction.text = ""
                }
            }
        }
    }

    MenuPopup {
        id: canvasMenu
        menuWidth: 300
        items: ChatCanvas.canvases
        onChosen: (id) => ChatCanvas.choose(id)
    }
    MenuPopup {
        id: moreMenu
        menuWidth: 260
        items: ChatCanvas.hasCanvas
               ? [{ id: "new", icon: "plus", name: qsTr("Новый документ") }]
                 .concat(ChatCanvas.exportKinds.length > 0
                         ? [{ id: "export", icon: "download", name: qsTr("Скачать как…") }] : [])
                 .concat([{ id: "remove", icon: "trash", name: qsTr("Удалить холст") }])
               : [{ id: "new", icon: "plus", name: qsTr("Новый документ") }]
        onChosen: (id) => {
            if (id === "remove") ChatCanvas.remove()
            else if (id === "export") { exportMenu.anchor = moreButton; exportMenu.open() }
            else ChatCanvas.create()
        }
    }
    MenuPopup {  // (73.6) the canvas as a file: a document - Word, PDF, Markdown; a table - Excel first
        id: exportMenu
        objectName: "canvasExportMenu"
        menuWidth: 220
        items: ChatCanvas.exportKinds
        onChosen: (id) => {
            exportDialog.kind = id
            exportDialog.selectedFile = ChatCanvas.exportTarget(id)
            exportDialog.open()
        }
    }
    FileDialog {
        id: exportDialog
        property string kind: ""
        title: qsTr("Скачать как…")
        fileMode: FileDialog.SaveFile
        onAccepted: ChatCanvas.exportAs(kind, selectedFile.toString())
    }

    // lines compared: «+» new, «−» gone, «…» the same lines between
    component DiffLines: ListView {
        property var lines: []
        clip: true
        model: lines
        ScrollBar.vertical: ThinScrollBar {}
        delegate: Text {
            required property var modelData
            width: ListView.view ? ListView.view.width : 0
            wrapMode: Text.Wrap
            text: (modelData.mark === "+" ? "+ " : modelData.mark === "-" ? "− " : "  ") + modelData.text
            textFormat: Text.PlainText
            color: modelData.mark === "+" ? Theme.p.ok : modelData.mark === "-" ? Theme.p.error
                   : modelData.mark === "@" ? Theme.p.faint : Theme.p.text_soft
            font.family: Theme.monoFont
            font.pixelSize: Theme.font.sm
        }
    }
}
