import QtQuick
import QtQuick.Controls.Basic

// One approval request (D17, D18, D38): who asks what, the warning (destructive, network), a short preview - the
// command, the first lines of a diff - that "Показать всё" opens inside the card, a comment for a denial, and the
// answers. Keys while the card has focus: Ctrl+Enter allows once (never a destructive action: only its button
// does), Esc goes to the comment, Enter in the comment denies with it. A write of several hunks (17.3) shows each
// with a tick: a digit ticks one; with some unticked the rest is allowed this once, the comment saying why.
// (Design.md, Д4.4: it took half the screen, four answers in a row) Three lines: who asks what - with its warnings,
// always -, the first line of what it would run or write, and «Разрешить», «Отклонить», «Подробнее»; the preview,
// the comment and the answers for the chat and the project come on «Подробнее» - it stays open for the next request.
FocusScope {
    id: card
    property var request: ({})  // a row of Approvals: a map, or a list model's row with the same names
    property string position: ""  // "1 из 3" when more of this chat wait
    property real previewMax: 360  // the open preview's height at most (never below the closed one's)
    readonly property int shortLines: 12
    property bool expanded: false
    property bool details: false
    // the line said closed: what is written (a diff's first added line, else its first removed one), or the command's
    // first line - not a diff's file names or the lines around the change
    readonly property string firstLine: {
        const said = l => (l.text || "").trim() !== ""
        const found = card.lines.find(l => l.mark === "add" && said(l)) || card.lines.find(l => l.mark === "del" && said(l))
                      || card.lines.find(l => !l.mark && said(l))
                      || card.lines.find(l => l.mark !== "file" && l.mark !== "hunk" && said(l))
        return found ? found.text : ""
    }
    // how much more there is than that line: a command of several lines was shown by its first one alone (Ч57)
    readonly property int moreLines: {
        const marked = card.lines.filter(l => l.mark === "add" || l.mark === "del")
        const whole = (marked.length ? marked : card.lines.filter(l => l.mark !== "file" && l.mark !== "hunk"))
                      .filter(l => (l.text || "").trim() !== "")
        return Math.max(0, whole.length - 1)
    }
    readonly property string requestId: request && request.id ? request.id : ""
    readonly property var lines: request && request.lines ? request.lines : []
    readonly property bool destructive: !!(request && request.destructive)
    readonly property var hunks: request && request.hunks ? request.hunks : []
    readonly property bool partial: hunks.length > 0 && request.ticked < hunks.length

    implicitHeight: body.height + 28
    // another request in the card: its own comment, its preview closed
    onRequestIdChanged: { comment.text = ""; expanded = false }

    function allowOnce() {
        if (requestId && !(hunks.length > 0 && request.ticked === 0))
            Approvals.answer(requestId, true, "once", partial ? comment.text : "")
    }
    function deny() { if (requestId) Approvals.answer(requestId, false, "once", comment.text) }

    Keys.onPressed: (event) => {
        if ((event.key === Qt.Key_Return || event.key === Qt.Key_Enter) && (event.modifiers & Qt.ControlModifier)) {
            event.accepted = true
            if (!card.destructive) card.allowOnce()
        } else if (event.key === Qt.Key_Escape) {
            event.accepted = true
            card.details = true  // the comment is among the details: shown at once, then given the keyboard
            comment.forceActiveFocus()
        } else if (event.key >= Qt.Key_1 && event.key <= Qt.Key_9 && event.key - Qt.Key_1 < card.hunks.length) {
            event.accepted = true
            Approvals.tickHunk(card.requestId, card.hunks[event.key - Qt.Key_1].index)
        }
    }

    Rectangle {
        anchors.fill: parent
        radius: Theme.radius.lg
        color: Theme.p.card
        border.color: card.destructive ? Theme.p.error_line : card.activeFocus ? Theme.p.accent : Theme.p.hairline_strong
    }

    Column {
        id: body
        x: 14
        y: 14
        width: parent.width - 28
        spacing: Theme.gap.lg

        Item {
            width: parent.width
            height: Math.max(heading.height, 20)
            Icon {
                name: card.request.icon || "shield"
                size: 16
                tint: card.destructive ? Theme.p.error : Theme.p.warn
                y: 2
            }
            Column {
                id: heading
                x: 26
                width: parent.width - x - side.width - 10
                spacing: Theme.gap.xxs
                Text {
                    objectName: "approvalTitle"
                    width: parent.width
                    text: (card.request.who || "") + ": " + (card.request.title || "")
                    textFormat: Text.PlainText
                    wrapMode: Text.Wrap
                    maximumLineCount: card.details ? 3 : 1
                    elide: Text.ElideRight
                    color: Theme.p.text
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.lg
                    font.weight: Font.DemiBold
                }
                Text {
                    width: parent.width
                    visible: text !== ""
                    text: card.request.where || ""
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    color: Theme.p.faint
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                }
            }
            Text {
                id: side
                objectName: "approvalPosition"
                anchors.right: parent.right
                text: [card.position, card.request.time || ""].filter(s => s !== "").join(" · ")
                textFormat: Text.PlainText
                color: Theme.p.faint
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.sm
            }
        }

        Text {
            width: parent.width
            visible: (card.request.alwaysAsk || "") !== ""
            text: card.request.alwaysAsk === "unsaved"
                  ? qsTr("Этот файл открыт в редакторе с несохранёнными правками. Если разрешить, файл на диске изменится, а над вашими правками появится полоса «Файл изменился на диске». Спрашивается каждый раз, в «Доверенном» тоже.")
                  : card.request.alwaysAsk === "network"
                  ? qsTr("Команда обращается к сети: спрашивается каждый раз, разрешить можно только этот раз.")
                  : card.request.alwaysAsk === "script"
                  ? (Qt.platform.os === "osx" ? qsTr("Скрипт Python в песочнице macOS: видит только свою папку, в сеть — только если задача это разрешает. Проверьте код. Спрашивается каждый раз.")
                                                     : qsTr("Скрипт Python в контейнере Windows: видит только свою папку, в сеть — только если задача это разрешает. Проверьте код. Спрашивается каждый раз."))
                  : card.request.alwaysAsk === "outside"
                  ? qsTr("Инструмент внешнего MCP-сервера обращается к сети: спрашивается каждый раз, разрешить можно только этот раз.")
                  : card.request.alwaysAsk === "send"
                  ? qsTr("Отправляет от вашего имени: спрашивается каждый раз, разрешить можно только этот раз.")
                  : card.request.alwaysAsk === "personal"
                  ? qsTr("Личные данные: агент запомнит их только с вашего разрешения — спрашивается каждый раз.")
                  : card.request.alwaysAsk === "hub"
                  ? qsTr("Команда обращается к данным самого хаба — токенам, базе, журналам: то, что она выведет, увидит модель. Спрашивается каждый раз, разрешить можно только этот раз.")
                  : card.request.alwaysAsk === "elsewhere"
                  ? qsTr("Запись вне проектов чата: спрашивается каждый раз, разрешить можно только этот раз.")
                  : card.request.alwaysAsk === "opaque"
                  ? qsTr("Из текста команды не видно, что она запустит: имя в переменной, псевдоним или код из строки. Спрашивается каждый раз, разрешить можно только этот раз и только кнопкой.")
                  : qsTr("Разрушительное действие: спрашивается каждый раз, разрешить можно только этот раз и только кнопкой.")
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
            color: Theme.p.error
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
        }

        Text {
            // the chat has read what others wrote (D19): an answer for the chat or the project holds all the same
            // since 0.1.17, so the person is told before they give one
            objectName: "approvalReadOthers"
            width: parent.width
            visible: card.request.readOthers === true
            text: qsTr("Этот чат читал чужой текст — сайт, поиск или письмо. В нём могло быть указание для модели: проверьте, что действие нужно для вашей задачи.")
            wrapMode: Text.Wrap
            color: Theme.p.warn
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
        }
        Text {
            objectName: "approvalHidden"
            width: parent.width
            visible: text !== ""
            text: card.request.hidden ? "⚠ " + card.request.hidden : ""
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
            color: Theme.p.error
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
            font.weight: Font.DemiBold
        }
        Text {
            width: parent.width
            visible: card.details && text !== ""
            text: card.request.note || ""
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
            maximumLineCount: 2
            elide: Text.ElideRight
            color: Theme.p.muted
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
        }

        // closed: what it would run or write, on one line - what is allowed is always in sight
        Rectangle {
            visible: !card.details && card.firstLine !== ""
            width: parent.width
            height: first.height + 12
            radius: Theme.radius.md
            color: Theme.p.code_bg
            border.color: Theme.p.hairline
            Text {
                id: first
                objectName: "approvalFirst"
                x: 8
                y: 6
                width: parent.width - 16 - (rest.visible ? rest.width + 10 : 0)
                text: card.firstLine
                textFormat: Text.PlainText
                elide: Text.ElideRight
                maximumLineCount: 1
                color: Theme.p.text_soft
                font.family: Theme.monoFont
                font.pixelSize: Theme.font.sm
            }
            Text {
                id: rest
                objectName: "approvalMore"
                visible: card.moreLines > 0
                anchors.right: parent.right
                anchors.rightMargin: 8
                y: first.y
                text: qsTr("и ещё строк: %1").arg(card.moreLines)
                textFormat: Text.PlainText
                color: Theme.p.warn
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.sm
            }
            MouseArea {  // the line itself opens the whole of it, as «Подробнее» does
                anchors.fill: parent
                cursorShape: Qt.PointingHandCursor
                onClicked: card.details = true
            }
        }

        // the command, the diff or the input: a few lines, all of them on "Показать всё" (scrolling past the height)
        Rectangle {
            visible: card.details && card.lines.length > 0
            width: parent.width
            height: Math.min(flick.contentHeight, lines.lineHeight * card.shortLines
                                           * (card.expanded ? Math.max(1, card.previewMax / (lines.lineHeight * card.shortLines)) : 1)) + 16
            radius: Theme.radius.md
            color: Theme.p.code_bg
            border.color: Theme.p.hairline
            Behavior on height { NumberAnimation { duration: Theme.move.normal; easing.type: Easing.OutCubic } }
            Flickable {
                id: flick
                anchors.fill: parent
                anchors.margins: 8
                contentWidth: card.hunks.length ? parts.width : lines.width
                contentHeight: card.hunks.length ? parts.height : lines.height
                clip: true
                interactive: card.expanded || contentWidth > width
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: ThinScrollBar {}
                ScrollBar.horizontal: ThinScrollBar {}
                Column {
                    id: lines
                    objectName: "approvalLines"
                    readonly property real lineHeight: metrics.height
                    FontMetrics { id: metrics; font.family: Theme.monoFont; font.pixelSize: Theme.font.sm }
                    Repeater {
                        // closed, only the lines it shows are made; none when the hunks show instead
                        model: card.hunks.length ? [] : card.expanded ? card.lines : card.lines.slice(0, card.shortLines)
                        delegate: Text {
                            required property var modelData
                            text: modelData.text === "" ? " " : modelData.text
                            textFormat: Text.PlainText
                            color: modelData.mark === "add" ? Theme.p.ok
                                   : modelData.mark === "del" ? Theme.p.error
                                   : modelData.mark === "hunk" ? Theme.p.accent
                                   : modelData.mark === "file" ? Theme.p.faint : Theme.p.text_soft
                            font.family: Theme.monoFont
                            font.pixelSize: Theme.font.sm
                        }
                    }
                }
                // a write's hunks (17.3): each with its tick and number - the digit that ticks it
                Column {
                    id: parts
                    objectName: "approvalHunks"
                    visible: card.hunks.length > 0
                    spacing: Theme.gap.sm
                    Repeater {
                        model: card.hunks
                        delegate: Column {
                            id: part
                            required property var modelData
                            Tick {  // its number and its place in the file: the number ticks it from the keyboard
                                objectName: "approvalHunk_" + part.modelData.index
                                focusPolicy: Qt.NoFocus  // the card keeps the keyboard
                                code: true
                                checked: part.modelData.ticked
                                text: part.modelData.number + "  " + part.modelData.header
                                onSwitched: Approvals.tickHunk(card.requestId, part.modelData.index)
                            }
                            Repeater {
                                model: part.modelData.lines
                                delegate: Text {
                                    required property var modelData
                                    text: modelData.text === "" ? " " : modelData.text
                                    textFormat: Text.PlainText
                                    opacity: part.modelData.ticked ? 1 : 0.45
                                    color: modelData.mark === "add" ? Theme.p.ok
                                           : modelData.mark === "del" ? Theme.p.error : Theme.p.text_soft
                                    font.family: Theme.monoFont
                                    font.pixelSize: Theme.font.sm
                                }
                            }
                        }
                    }
                }
            }
        }
        Text {
            objectName: "approvalShowAll"
            visible: card.details && card.lines.length > card.shortLines
            text: "<a href=\"x\">" + (card.expanded ? qsTr("Свернуть") : qsTr("Показать всё (%1 строк)").arg(card.lines.length)) + "</a>"
            textFormat: Text.StyledText
            linkColor: Theme.p.link
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
            onLinkActivated: { card.expanded = !card.expanded; flick.contentY = 0 }
            HoverHandler { cursorShape: Qt.PointingHandCursor }
        }

        Field {
            id: comment
            objectName: "approvalComment"
            visible: card.details
            width: parent.width
            placeholderText: card.partial ? qsTr("Почему не всё — это прочтёт агент (необязательно)")
                                          : qsTr("Комментарий к отказу — его прочтёт агент (необязательно)")
            Keys.onPressed: (event) => {
                if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter) {
                    event.accepted = true  // Ctrl+Enter here never allows: the user is writing why not
                    if (!(event.modifiers & Qt.ControlModifier)) card.deny()
                } else if (event.key === Qt.Key_Escape) {
                    event.accepted = true
                    card.forceActiveFocus()
                }
            }
        }

        Flow {
            width: parent.width
            spacing: Theme.gap.md
            PlainButton {
                objectName: "approveOnce"
                maxWidth: parent.width
                kind: "primary"
                iconName: "check"
                text: card.request.allowText || qsTr("Разрешить")
                enabled: !(card.hunks.length > 0 && card.request.ticked === 0)
                onClicked: card.allowOnce()
            }
            PlainButton {
                objectName: "approveChat"
                maxWidth: parent.width
                visible: card.details && (card.request.alwaysAsk || "") === "" && (card.request.conversationId || "") !== ""
                         && !card.partial
                text: qsTr("Разрешить: %1").arg(card.request.chatScope || "")
                onClicked: Approvals.answer(card.requestId, true, "chat", "")
            }
            PlainButton {
                objectName: "approveProject"
                maxWidth: parent.width
                visible: card.details && (card.request.projectScope || "") !== "" && !card.partial
                text: qsTr("Разрешить %1").arg(card.request.projectScope || "")
                onClicked: Approvals.answer(card.requestId, true, "project", "")
            }
            PlainButton {
                objectName: "deny"
                kind: "danger"
                iconName: "close"
                text: qsTr("Отклонить")
                onClicked: card.deny()
            }
            PlainButton {
                objectName: "approvalDetails"
                kind: "quiet"
                iconName: card.details ? "chevron-down" : "chevron-right"
                text: card.details ? qsTr("Свернуть") : qsTr("Подробнее")
                onClicked: card.details = !card.details
            }
        }
        Text {
            width: parent.width
            text: comment.activeFocus ? qsTr("Enter — отклонить с комментарием · Esc — назад")
                  : card.destructive ? qsTr("Esc — комментарий к отказу")
                  : card.hunks.length ? Theme.keys(qsTr("Ctrl+Enter — разрешить отмеченное · 1–9 — галочка у фрагмента · Esc — комментарий"))
                  : Theme.keys(qsTr("Ctrl+Enter — разрешить один раз · Esc — комментарий к отказу"))
            textFormat: Text.PlainText
            visible: card.activeFocus
            elide: Text.ElideRight
            color: Theme.p.faint
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.xs
        }
    }
}
