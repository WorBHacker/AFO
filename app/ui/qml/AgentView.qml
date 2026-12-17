import QtQuick
import QtQuick.Controls.Basic

// The Agent mode's main area (D40), as a chat (2026-10-28): the input at the bottom (AgentComposer) takes a new
// task's goal or, while a task runs, a word to the agent. Above it: with no task open, «what should the agent do?»
// with templates; the open task - its goal as the user's message, the plan as it goes, the agent's questions and the
// user's answers, the user's own plan, the report. Its approvals come as the card over this view, as in a chat (D38).
Item {
    id: view
    objectName: "agentView"
    readonly property var task: Autonomy.task
    readonly property bool open: Autonomy.selectedId !== ""
    property bool editing: false
    property bool follow: true  // the thread keeps its end in sight until the user scrolls up
    property real reserveTop: 0  // the approval card's room over the view
    onOpenChanged: { editing = false; follow = true }

    component Label: Text {
        color: Theme.p.faint
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.sm
        font.weight: Font.DemiBold
    }
    component Area: Rectangle {
        id: box
        property alias text: input.text
        property string hint
        property string name
        height: 96
        radius: Theme.radius.md
        color: Theme.p.card
        border.color: input.activeFocus ? Theme.p.accent : Theme.p.hairline_strong
        ScrollView {
            anchors.fill: parent
            TextArea {
                id: input
                objectName: box.name
                placeholderText: box.hint
                placeholderTextColor: Theme.p.faint
                wrapMode: TextArea.Wrap
                selectByMouse: true
                color: Theme.p.text
                selectionColor: Theme.p.selection
                selectedTextColor: Theme.p.text
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.md
                padding: 10
                background: null
            }
        }
    }
    // the user's words: a card on the right, as in a chat
    component Said: Item {
        id: said
        property string text
        property string note
        width: parent ? parent.width : 400
        height: bubble.height
        Rectangle {
            id: bubble
            anchors.right: parent.right
            width: Math.min(said.width * 0.8, Math.max(saidText.implicitWidth, saidNote.implicitWidth) + 32)
            height: saidBody.height + 24
            radius: Theme.radius.lg
            color: Theme.p.card
            border.color: Theme.p.hairline
            Column {
                id: saidBody
                x: 16
                y: 12
                width: parent.width - 32
                spacing: Theme.gap.xs
                TextEdit {
                    id: saidText
                    width: Math.min(said.width * 0.8 - 32, implicitWidth)
                    readOnly: true
                    selectByMouse: true
                    textFormat: TextEdit.PlainText
                    wrapMode: TextEdit.Wrap
                    text: said.text
                    color: Theme.p.text
                    selectionColor: Theme.p.selection
                    selectedTextColor: Theme.p.text
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.lg
                }
                Text {
                    id: saidNote
                    visible: said.note !== ""
                    width: Math.min(said.width * 0.8 - 32, implicitWidth)
                    wrapMode: Text.Wrap
                    text: said.note
                    color: Theme.p.faint
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                }
            }
        }
    }
    // the agent's words: on the left, after its mark; a framed card when it needs the user (a question, the report)
    component Told: Item {
        id: told
        property string text
        property string title
        property bool framed: false
        property bool waiting: false  // its title says a wait («Составляю план…»): the dots in its mark's place (Д10.3)
        property color line: Theme.p.hairline_strong
        default property alias extra: toldExtra.data
        width: parent ? parent.width : 400
        height: Math.max(26, toldBody.height + (framed ? 24 : 0))
        Rectangle {
            anchors.fill: parent
            radius: Theme.radius.lg
            visible: told.framed
            color: Theme.p.card
            border.color: told.line
        }
        Icon {
            x: told.framed ? 12 : 0
            y: told.framed ? 13 : 1
            visible: !told.waiting
            name: "agent"
            size: 17
            tint: Theme.p.accent
        }
        DotLoader {
            objectName: "toldDots"
            x: told.framed ? 12 : 0
            y: told.framed ? 14 : 2
            visible: told.waiting
            kind: "lava"
            size: "md"
        }
        Column {
            id: toldBody
            x: told.framed ? 40 : 28
            y: told.framed ? 12 : 0
            width: parent.width - x - (told.framed ? 14 : 0)
            spacing: Theme.gap.sm
            Text {
                visible: told.title !== ""
                width: parent.width
                wrapMode: Text.Wrap
                text: told.title
                color: Theme.p.text
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.lg
                font.weight: Font.DemiBold
            }
            TextEdit {
                visible: told.text !== ""
                width: parent.width
                readOnly: true
                selectByMouse: true
                textFormat: TextEdit.PlainText
                wrapMode: TextEdit.Wrap
                text: told.text
                color: Theme.p.text
                selectionColor: Theme.p.selection
                selectedTextColor: Theme.p.text
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.lg
            }
            Column { id: toldExtra; width: parent.width; spacing: Theme.gap.sm }
        }
    }

    Flickable {
        id: flick
        objectName: "agentFlick"
        width: parent.width
        height: parent.height - composer.height
        // the column sits below the approval card's room (reserveTop): its bottom is in reach under the card too
        contentHeight: column.height + 48 + view.reserveTop
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ThinScrollBar {}
        onMovementEnded: view.follow = atYEnd
        onContentHeightChanged: if (view.open && view.follow) contentY = Math.max(0, contentHeight - height)

        Column {
            id: column
            objectName: "agentColumn"
            y: 24 + view.reserveTop
            x: (view.width - width) / 2
            width: Math.min(780, view.width - 48)
            spacing: Theme.gap.xl3

            // ================= no task open: what should the agent do? =================
            Column {
                objectName: "agentForm"
                visible: !view.open
                width: parent.width
                spacing: Theme.gap.xl2

                Item { width: 1; height: Math.max(0, (flick.height - 360) / 3) }
                Icon { name: "agent"; size: 30; tint: Theme.p.accent; anchors.horizontalCenter: parent.horizontalCenter }
                Text {
                    anchors.horizontalCenter: parent.horizontalCenter
                    text: qsTr("Что сделать агенту?")
                    color: Theme.p.text
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.xl5
                    font.weight: Font.Light  // a large heading: Inter's light face (Д1.6)
                }
                Text {
                    width: Math.min(parent.width, 600)
                    anchors.horizontalCenter: parent.horizontalCenter
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.Wrap
                    text: qsTr("Напишите задачу в поле внизу — как человеку. Агент составит план, выполнит шаги, проверит себя и напишет отчёт. Под полем — режим, модель и «Ещё»: проекты, время запуска, ограничения. Нажмите любое, чтобы увидеть, что оно значит.")
                    color: Theme.p.muted
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                    lineHeight: 1.3
                }
                ErrandCards { width: parent.width }  // (75.7) the ready errands
                Flow {
                    width: parent.width
                    spacing: Theme.gap.sm
                    Repeater {
                        model: Autonomy.templates
                        delegate: Chip {
                            required property var modelData
                            iconName: "sparkle"
                            menu: false
                            text: modelData.name
                            onClicked: composer.useTemplate(modelData.id)
                        }
                    }
                }
            }

            // ================= the open task, as a chat =================
            Column {
                objectName: "agentTask"
                visible: view.open
                width: parent.width
                spacing: Theme.gap.xl2

                Said {
                    objectName: "agentTaskGoal"
                    text: view.task.goal || ""
                    note: view.task.doneWhen ? qsTr("Готово, когда: %1").arg(view.task.doneWhen) : ""
                }
                Text {
                    objectName: "agentStatus"
                    width: parent.width
                    wrapMode: Text.Wrap
                    text: [view.task.statusLabel, view.task.autonomy ? qsTr("режим «%1»").arg(view.task.autonomy) : "", view.task.refusal, view.task.meta]
                          .filter(s => !!s).join(" · ")
                    color: view.task.status === "waiting" ? Theme.p.warn : view.task.status === "error" ? Theme.p.error : Theme.p.faint
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                }

                // ---------- the plan ----------
                Told {
                    title: view.task.planVersion ? (view.task.progress ? qsTr("План · версия %1 · сделано %2").arg(view.task.planVersion).arg(view.task.progress)
                                                                       : qsTr("План · версия %1").arg(view.task.planVersion))
                                                 : (view.task.live ? qsTr("Составляю план…") : qsTr("Плана нет"))
                    waiting: !view.task.planVersion && !!view.task.live
                    text: view.task.planReason ? qsTr("Почему новый план: %1").arg(view.task.planReason) : ""
                    Column {
                        objectName: "agentSteps"
                        width: parent.width
                        spacing: Theme.gap.xs
                        Repeater {
                            model: view.task.steps || []
                            delegate: Item {
                                required property var modelData
                                // (66.6) a repeater's row is let go of its parent as its area goes: no width to read then
                                width: parent ? parent.width : 0
                                height: stepBody.height + 10
                                Rectangle {
                                    anchors.fill: parent
                                    radius: Theme.radius.md
                                    color: modelData.status === "running" ? Theme.p.item_selected : "transparent"
                                }
                                Icon {
                                    x: 6
                                    y: 7
                                    name: modelData.icon
                                    size: 15
                                    tint: modelData.status === "done" ? Theme.p.ok : modelData.status === "failed" ? Theme.p.error
                                          : modelData.status === "running" ? Theme.p.accent : Theme.p.faint
                                }
                                Column {
                                    id: stepBody
                                    x: 30
                                    y: 5
                                    width: parent.width - 38
                                    spacing: Theme.gap.xxs
                                    Text {
                                        width: parent.width
                                        wrapMode: Text.Wrap
                                        text: modelData.n + ". " + modelData.title + "  ·  " + modelData.label
                                        color: modelData.status === "pending" ? Theme.p.text_soft : Theme.p.text
                                        font.family: Theme.uiFont
                                        font.pixelSize: Theme.font.md
                                    }
                                    Text {
                                        visible: modelData.check !== "" && modelData.note === ""
                                        width: parent.width
                                        wrapMode: Text.Wrap
                                        text: qsTr("проверка: %1").arg(modelData.check)
                                        color: Theme.p.faint
                                        font.family: Theme.uiFont
                                        font.pixelSize: Theme.font.sm
                                    }
                                    Text {
                                        visible: modelData.note !== ""
                                        width: parent.width
                                        wrapMode: Text.Wrap
                                        text: modelData.note
                                        color: modelData.status === "failed" ? Theme.p.error : Theme.p.muted
                                        font.family: Theme.uiFont
                                        font.pixelSize: Theme.font.sm
                                    }
                                    Text {  // what the step changed, by the hub's diff (25.1)
                                        visible: modelData.files !== ""
                                        width: parent.width
                                        wrapMode: Text.Wrap
                                        text: modelData.files
                                        color: Theme.p.faint
                                        font.family: Theme.uiFont
                                        font.pixelSize: Theme.font.sm
                                    }
                                    Text {
                                        objectName: "agentStepMismatch"
                                        visible: modelData.mismatch !== ""
                                        width: parent.width
                                        wrapMode: Text.Wrap
                                        text: qsTr("Не сходится: %1").arg(modelData.mismatch)
                                        color: Theme.p.warn
                                        font.family: Theme.uiFont
                                        font.pixelSize: Theme.font.sm
                                    }
                                }
                            }
                        }
                    }
                }

                // ---------- the talk: its questions, the user's answers and words on the way ----------
                Repeater {
                    objectName: "agentThread"
                    model: Autonomy.thread
                    delegate: Item {
                        required property var modelData
                        width: parent ? parent.width : 0
                        height: modelData.who === "you" ? youRow.height : agentRow.height
                        Said { id: youRow; visible: modelData.who === "you"; text: modelData.text }
                        Told {
                            id: agentRow
                            visible: modelData.who !== "you"
                            text: modelData.text + (modelData.expired ? qsTr("\n(вопрос снят — ответа не было)") : "")
                        }
                    }
                }
                Told {
                    objectName: "agentQuestion"
                    visible: !!(view.task.question && view.task.question.id)
                    framed: true
                    line: Theme.p.warn
                    title: qsTr("Агент спрашивает")
                    text: (view.task.question || {}).question || ""
                    Flow {
                        width: parent.width
                        spacing: Theme.gap.sm
                        visible: ((view.task.question || {}).options || []).length > 0
                        Repeater {
                            model: (view.task.question || {}).options || []
                            delegate: PlainButton {
                                required property var modelData
                                required property int index
                                objectName: "agentAnswer_" + index
                                text: modelData.label
                                onClicked: Autonomy.answer(view.task.question.id, modelData.label)
                                ToolTip.visible: hovered && !!modelData.description
                                ToolTip.delay: 400
                                ToolTip.text: modelData.description || ""
                            }
                        }
                    }
                    Text {
                        width: parent.width
                        wrapMode: Text.Wrap
                        text: ((view.task.question || {}).options || []).length
                              ? qsTr("Выберите ответ или напишите свой в поле внизу — агент ждёт и продолжит после ответа.")
                              : qsTr("Ответьте в поле внизу — агент ждёт и продолжит после ответа.")
                        color: Theme.p.faint
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.sm
                    }
                }
                Text {  // the usual errors in plain words, what to do; the technical text below, for whoever helps
                    objectName: "taskDetailPlain"
                    visible: !!view.task.detailPlain
                    width: parent.width
                    wrapMode: Text.Wrap
                    text: view.task.detailPlain || ""
                    color: Theme.p.error
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                }
                Text {
                    visible: !!view.task.detail
                    width: parent.width
                    wrapMode: Text.Wrap
                    text: view.task.detail || ""
                    color: view.task.detailPlain ? Theme.p.faint : Theme.p.error
                    font.family: Theme.uiFont
                    font.pixelSize: view.task.detailPlain ? Theme.font.sm : Theme.font.md
                }

                // ---------- the user's own plan ----------
                Column {
                    visible: view.editing
                    width: parent.width
                    spacing: Theme.gap.md
                    Label { text: qsTr("Свой план: шаг на строку, «что сделать — как проверить»") }
                    Area { id: planEditor; width: parent.width; height: 140; name: "agentPlanEditor" }
                    Field { id: planReason; width: parent.width; placeholderText: qsTr("Почему (агент прочтёт)") }
                    Row {
                        spacing: Theme.gap.md
                        PlainButton {
                            objectName: "agentPlanSave"
                            kind: "primary"
                            iconName: "check"
                            text: qsTr("Отдать агенту")
                            onClicked: { Autonomy.editPlan(planEditor.text, planReason.text); view.editing = false }
                        }
                        PlainButton { text: qsTr("Отмена"); onClicked: view.editing = false }
                    }
                }

                // ---------- the report ----------
                Told {
                    objectName: "agentReport"
                    visible: !!(view.task.report && view.task.report.summary)
                    framed: true
                    line: (view.task.report || {}).goalMet ? Theme.p.ok : Theme.p.hairline_strong
                    title: qsTr("Отчёт · %1").arg((view.task.report || {}).verdict || "")
                    text: (view.task.report || {}).summary || ""
                    Repeater {
                        model: [{ name: qsTr("Сделано"), items: (view.task.report || {}).done || [] },
                                { name: qsTr("Не сделано"), items: (view.task.report || {}).notDone || [] },
                                { name: qsTr("Файлы"), items: (view.task.report || {}).files || [] },
                                { name: qsTr("Изменено на деле"), items: (view.task.report || {}).changed || [] }]
                        delegate: Text {
                            required property var modelData
                            visible: modelData.items.length > 0
                            width: parent ? parent.width : 0
                            wrapMode: Text.Wrap
                            text: modelData.name + ": " + modelData.items.join("; ")
                            color: Theme.p.text_soft
                            font.family: Theme.uiFont
                            font.pixelSize: Theme.font.sm
                        }
                    }
                    Repeater {  // (73.7) the files the task made: a card each - open, show in the folder, save
                        model: (view.task.report || {}).made || []
                        delegate: FileCard {
                            required property var modelData
                            width: Math.min(420, parent ? parent.width : 0)
                            name: modelData.name
                            kind: modelData.kind
                            size: modelData.size
                            lines: modelData.lines
                            picture: modelData.picture
                            actions: Autonomy
                        }
                    }
                    Repeater {  // the report's words against the run's diff (25.1)
                        objectName: "agentReportMismatch"
                        model: [{ name: qsTr("Нарушено условие"), items: (view.task.report || {}).broken || [] },
                                { name: qsTr("Нет в отчёте"), items: (view.task.report || {}).unlisted || [] },
                                { name: qsTr("В отчёте, но не менялись"), items: (view.task.report || {}).unchanged || [] }]
                        delegate: Text {
                            required property var modelData
                            visible: modelData.items.length > 0
                            width: parent ? parent.width : 0
                            wrapMode: Text.Wrap
                            text: modelData.name + ": " + modelData.items.join("; ")
                            color: Theme.p.warn
                            font.family: Theme.uiFont
                            font.pixelSize: Theme.font.sm
                        }
                    }
                    Row {
                        spacing: Theme.gap.md
                        PlainButton {
                            objectName: "agentKeepSkill"
                            visible: !!(view.task.report || {}).goalMet
                            iconName: "check"
                            text: qsTr("Сохранить как навык")
                            onClicked: Memory.keepSkill(view.task.id, view.task.goal)
                        }
                        PlainButton {  // (75.5) the task as an errand: started by the button, a schedule can follow
                            objectName: "agentKeepErrand"
                            iconName: "bolt"
                            text: qsTr("Сохранить как дело")
                            onClicked: Autonomy.saveAsErrand(view.task.id)
                        }
                    }
                }
                Text {
                    visible: !view.task.live
                    width: parent.width
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.Wrap
                    text: qsTr("Задача закончена. Новую можно написать в поле внизу.")
                    color: Theme.p.faint
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                }
            }

            // ---------- a new task's «when», by time or on an event ----------
            Rectangle {
                visible: !Autonomy.running && Schedules.draft.when !== "now"
                width: parent.width
                height: schedule.height + 28
                radius: Theme.radius.lg
                color: Theme.p.card
                border.color: Theme.p.hairline
                SchedulePanel {
                    id: schedule
                    x: 14
                    y: 14
                    width: parent.width - 28
                    chooser: false
                }
            }
            Text {
                objectName: "agentError"
                visible: text !== ""
                width: parent.width
                wrapMode: Text.Wrap
                text: Autonomy.error
                color: Theme.p.error
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.md
            }
        }
    }

    AgentComposer {
        id: composer
        anchors.bottom: parent.bottom
        width: parent.width
        height: implicitHeight
        onEditPlanRequested: { planEditor.text = view.task.planText; view.editing = true }
    }
}
