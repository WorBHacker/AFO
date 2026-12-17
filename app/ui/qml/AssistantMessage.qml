import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// An answer: who answered, the reasoning accordion, a status line (model loading), what it looked at with the
// hub's tools, the text and code, a footer.
Column {
    id: answer
    property var row: ({})  // read as row?.x: while a delegate is torn down, its row is null for a moment
    property int rowIndex: -1
    // an answer of calls alone has nothing to copy: the button put an empty line and said «Скопировано» (Ч62)
    readonly property bool copyable: !answer.row?.streaming && (answer.row?.markdown || "").trim() !== ""
    property bool onScreen: true  // its row on the chat's screen (ChatView): its videos play only then
    spacing: Theme.gap.xl
    // the chat's row now shows another answer (ChatView.reuseItems): its pieces are kept where they match, so
    // their selection, a code block's sideways scroll and «Скопировано» are cleared
    function reused() {
        for (let i = 0; i < parts.count; ++i) {
            const piece = parts.itemAt(i)
            if (piece && piece.item && piece.item.reused)
                piece.item.reused()
        }
    }

    Row {
        spacing: Theme.gap.md
        Rectangle {
            width: 22; height: 22; radius: Theme.radius.md
            color: answer.row?.local ? Theme.p.item_selected : Theme.p.accent
            Icon {
                anchors.centerIn: parent
                name: answer.row?.local ? "cpu" : "sparkle"
                size: 13
                tint: answer.row?.local ? Theme.p.text_soft : Theme.p.on_accent
            }
        }
        Text {
            objectName: "answerAuthor"
            width: Math.max(0, Math.min(implicitWidth, answer.width - 30 - (answering.visible ? answering.implicitWidth + 8 : 0)
                                                       - (copyStep.visible ? copyStep.width + 8 : 0)))
            elide: Text.ElideRight
            text: answer.row?.author || ""
            textFormat: Text.PlainText
            color: Theme.p.text
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.md
            font.weight: Font.DemiBold
            anchors.verticalCenter: parent.verticalCenter
        }
        Text {
            id: answering
            visible: !!answer.row?.streaming
            text: qsTr("· отвечает")
            color: Theme.p.muted
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.md
            anchors.verticalCenter: parent.verticalCenter
        }
        // an answer with no caption - a step of Claude Code's, a service that counts no tokens - is copied too (Ч62)
        CopyAnswer {
            id: copyStep
            objectName: "copyStep"
            visible: answer.copyable && !answer.row?.footer
            words: answer.row?.markdown || ""
        }
    }

    Row {
        visible: !!answer.row?.notice
        width: parent.width
        spacing: Theme.gap.md
        Scene {  // «Загрузка модели»: the kettle comes to the boil (Д5.2)
            id: kettle
            objectName: "loadingScene"
            visible: !!answer.row?.loading
            running: visible
            drawing: "kettle"
            size: 16
        }
        Text {
            width: parent.width - (kettle.visible ? kettle.width + parent.spacing : 0)
                   - (askOther.visible ? askOther.width + parent.spacing : 0)
            wrapMode: Text.Wrap
            text: answer.row?.notice || ""
            textFormat: Text.PlainText
            color: Theme.p.faint
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
        }
        PlainButton {  // (82.3) «Авто» chose: the same question to another model, beside this answer (81.1)
            id: askOther
            objectName: "askOther"
            visible: !!answer.row?.auto && !answer.row?.streaming
            text: qsTr("Переспросить у другой")
            onClicked: councilButton.clicked()
        }
    }

    Thinking {
        visible: !!answer.row?.thinking
        width: answer.width
        info: answer.row?.thinking || ({})
        rowIndex: answer.rowIndex
    }

    ToolCalls {
        visible: !!answer.row?.tools && answer.row?.tools.length > 0
        width: answer.width
        tools: answer.row?.tools || []
        rowIndex: answer.rowIndex
        onScreen: answer.onScreen
    }

    // The pieces live in a ListModel that changes only where the answer did: while an answer streams, its new
    // text re-renders the last piece alone. A Repeater over the plain list would rebuild every piece on each tick.
    // While it streams its prose is a piece a paragraph (rows.live_segments, Д9.3): the column's gap between two
    // pieces (Theme.gap.xl) is rich text's own between two paragraphs, so they stand as in the answer's one piece.
    property var segments: answer.row?.segments || []
    onSegmentsChanged: syncSegments()
    Component.onCompleted: syncSegments()
    function syncSegments() {
        const list = answer.segments
        for (let i = 0; i < list.length; ++i) {
            const piece = list[i]
            if (i >= pieces.count) {
                pieces.append(piece)
                continue
            }
            const old = pieces.get(i)
            if (old.kind !== piece.kind || old.html !== piece.html || old.code !== piece.code || old.lang !== piece.lang)
                pieces.set(i, piece)
        }
        if (pieces.count > list.length)
            pieces.remove(list.length, pieces.count - list.length)
    }
    ListModel { id: pieces }

    Repeater {
        id: parts
        model: pieces
        delegate: Loader {
            required property string kind
            required property string lang
            required property string html
            required property string code
            width: answer.width
            sourceComponent: kind === "code" ? codeSegment : proseSegment
            onLoaded: item.info = Qt.binding(() => ({ kind, lang, html, code }))
        }
    }
    Component { id: proseSegment; Prose { width: parent ? parent.width : 0 } }
    Component { id: codeSegment; CodeBlock { width: parent ? parent.width : 0 } }

    component CopyAnswer: IconButton {
        property string words
        iconName: "copy"
        tint: Theme.p.faint
        implicitWidth: 22
        implicitHeight: 22
        tip: qsTr("Копировать ответ")
        anchors.verticalCenter: parent ? parent.verticalCenter : undefined
        onClicked: App.copy(words)
    }

    Row {
        visible: !answer.row?.streaming && !!answer.row?.footer
        spacing: Theme.gap.md
        Text {
            objectName: "answerFooter"
            width: Math.max(0, Math.min(implicitWidth, answer.width - 60 - (goOn.visible ? goOn.width + 8 : 0)))
            wrapMode: Text.Wrap  // its counts, its cost and why it was cut: whole, not ended with «…» (Ч77)
            text: answer.row?.footer || ""
            textFormat: Text.PlainText
            color: Theme.p.faint
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
            anchors.verticalCenter: parent.verticalCenter
        }
        CopyAnswer { objectName: "copyAnswer"; visible: answer.copyable; words: answer.row?.markdown || "" }
        IconButton {  // (72.4) the answer becomes a canvas of its chat, beside the conversation
            objectName: "toCanvas"
            visible: answer.copyable
            iconName: "file"
            tint: Theme.p.faint
            implicitWidth: 22
            implicitHeight: 22
            tip: qsTr("В холст")
            anchors.verticalCenter: parent.verticalCenter
            onClicked: ChatCanvas.fromAnswer(answer.row?.markdown || "")
        }
        IconButton {  // (74.4) the answer read aloud, sentence after sentence; the bar over the chat stops it
            objectName: "readAnswer"
            visible: answer.copyable
            iconName: "sound"
            tint: Theme.p.faint
            implicitWidth: 22
            implicitHeight: 22
            tip: qsTr("Прочитать")
            anchors.verticalCenter: parent.verticalCenter
            onClicked: Speech.read(answer.row?.markdown || "", Chat.currentId)
        }
        IconButton {  // (73.5) the answer as a file: Word, PDF, Markdown - Excel too when it holds a table
            id: exportButton
            objectName: "exportAnswer"
            visible: answer.copyable
            iconName: "download"
            tint: Theme.p.faint
            implicitWidth: 22
            implicitHeight: 22
            tip: qsTr("Скачать как…")
            anchors.verticalCenter: parent.verticalCenter
            onClicked: {
                exportParts.active = true  // made at the first press: not for every answer of the chat
                exportParts.item.menu.anchor = exportButton
                exportParts.item.menu.open()
            }
            Loader {
                id: exportParts
                active: false
                sourceComponent: Item {
                    id: exportPart
                    property alias menu: exportMenu
                    property string kind: ""
                    readonly property string words: answer.row?.markdown || ""
                    MenuPopup {
                        id: exportMenu
                        objectName: "exportMenu"
                        menuWidth: 220
                        items: [{ id: "docx", icon: "file", name: qsTr("Документ Word") },
                                { id: "pdf", icon: "file", name: qsTr("PDF") },
                                { id: "md", icon: "file", name: qsTr("Markdown") }]
                               .concat(/(^|\n)\s*\|.*\|/.test(exportPart.words)
                                       ? [{ id: "xlsx", icon: "file", name: qsTr("Таблица Excel") }] : [])
                        onChosen: (id) => {
                            exportPart.kind = id
                            exportDialog.selectedFile = Chat.exportTarget(exportPart.words, id)
                            exportDialog.open()
                        }
                    }
                    FileDialog {
                        id: exportDialog
                        title: qsTr("Скачать как…")
                        fileMode: FileDialog.SaveFile
                        onAccepted: Chat.exportAnswer(answer.row?.key || "", exportPart.kind, selectedFile.toString())
                    }
                }
            }
        }
        IconButton {  // (81.4) «Спросить ещё у…»: another model answers the same question, beside this answer
            id: councilButton
            objectName: "askCouncil"
            visible: answer.copyable && (answer.row?.key || "").startsWith("m")
            iconName: "agent"
            tint: Theme.p.faint
            implicitWidth: 22
            implicitHeight: 22
            tip: qsTr("Спросить ещё у…")
            anchors.verticalCenter: parent.verticalCenter
            onClicked: {
                councilParts.active = true
                councilParts.item.menu.anchor = councilButton
                councilParts.item.menu.open()
            }
            Loader {
                id: councilParts
                active: false
                sourceComponent: Item {
                    property alias menu: councilMenu
                    MenuPopup {
                        id: councilMenu
                        objectName: "councilMenu"
                        menuWidth: 260
                        items: Council.models.map(m => ({ id: m.id, icon: m.cloud ? "cloud" : "cpu", name: m.name }))
                        onChosen: (id) => Council.ask(answer.row?.key || "", id)
                    }
                }
            }
        }
        // the server broke the answer off (Э2): its model writes it on, here in the same answer
        PlainButton {
            id: goOn
            objectName: "continueAnswer"
            visible: !!answer.row?.broken && !Chat.busyNow
            iconName: "send"
            text: qsTr("Продолжить")
            anchors.verticalCenter: parent.verticalCenter
            onClicked: Chat.continueAnswer()
        }
    }
    // (81.4) the answer's council: the other models' answers as tabs, how each goes, «Стоп», «Сводка»
    Column {
        id: council
        objectName: "councilBlock"
        readonly property var entry: Council.all[(answer.row?.key || "").replace(/^m/, "")] || ({})
        readonly property var answers: entry.answers || []
        property int tab: 0
        visible: answers.length > 0
        width: parent.width
        spacing: Theme.gap.sm
        Component.onCompleted: Council.follow(Chat.currentId)
        Row {
            spacing: Theme.gap.xs
            Text {
                anchors.verticalCenter: parent.verticalCenter
                text: qsTr("Совет")
                color: Theme.p.faint
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.xs
                font.weight: Font.DemiBold
            }
            Repeater {
                model: council.answers
                delegate: Chip {
                    required property var modelData
                    required property int index
                    objectName: "councilTab_" + index
                    menu: false
                    active: council.tab === index
                    text: modelData.name + (modelData.statusText ? " · " + modelData.statusText : "")
                    onClicked: council.tab = index
                }
            }
        }
        Text {
            objectName: "councilText"
            readonly property var shown: council.answers[Math.min(council.tab, council.answers.length - 1)] || ({})
            width: parent.width
            wrapMode: Text.Wrap
            textFormat: Text.MarkdownText
            text: shown.status === "error" ? qsTr("Не ответила: %1").arg(shown.error || "") : (shown.text || "…")
            color: shown.status === "error" ? Theme.p.error : Theme.p.text
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.md
        }
        Row {
            spacing: Theme.gap.md
            PlainButton {
                readonly property var shown: council.answers[Math.min(council.tab, council.answers.length - 1)] || ({})
                visible: shown.status === "running"
                text: qsTr("Стоп")
                onClicked: Council.cancel(shown.id)
            }
            PlainButton {
                objectName: "councilSummary"
                visible: council.answers.some(a => a.status === "done")
                text: qsTr("Сводка")
                onClicked: Council.summarize(answer.row?.key || "")
            }
        }
        Column {  // (81.5) what they agree on, where they differ - by the models' names
            objectName: "councilSummaryText"
            visible: !!council.entry.summary
            width: parent.width
            spacing: Theme.gap.xxs
            Text {
                width: parent.width
                wrapMode: Text.Wrap
                textFormat: Text.PlainText
                text: qsTr("Согласны: %1").arg(((council.entry.summary || {}).agree || []).join("; "))
                color: Theme.p.ok
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.sm
            }
            Text {
                width: parent.width
                wrapMode: Text.Wrap
                textFormat: Text.PlainText
                text: ((council.entry.summary || {}).differ || []).length === 0 ? qsTr("Расхождений нет")
                      : qsTr("Расходятся: %1").arg(((council.entry.summary || {}).differ || []).map(d => d.point + " (" + Object.keys(d.positions || {}).map(k => k + ": " + d.positions[k]).join(", ") + ")").join("; "))
                color: Theme.p.warn
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.sm
            }
        }
    }
}
