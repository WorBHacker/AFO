import QtQuick
import QtQuick.Controls.Basic

// (77.6) The chat's research (app/ui/research_view.py): its plan of questions - changed before «Начать», which is the
// one permission for all its searches and pages -, how far it went, its sources, «Стоп», a report from what was found,
// «Открыть отчёт» (the canvas).
Rectangle {
    id: card
    objectName: "researchCard"
    readonly property var r: Research.all[Chat.currentId] || ({})
    property var questions: []
    visible: !!r.id
    implicitHeight: body.implicitHeight + 24
    radius: Theme.radius.lg
    color: Theme.p.popup
    border.color: Theme.p.hairline
    onRChanged: if (r.id && (!r.editable || questions.length === 0 || questions.join("\n") !== (r.plan || []).join("\n") && !editing)) questions = (r.plan || []).slice()
    property bool editing: false
    Component.onCompleted: Research.follow(Chat.currentId)
    Connections {
        target: Chat
        function onCurrentChanged() { Research.follow(Chat.currentId); card.editing = false }
    }

    Column {
        id: body
        x: 12
        y: 12
        width: parent.width - 24
        spacing: Theme.gap.sm
        Row {
            spacing: Theme.gap.sm
            width: parent.width
            Text {
                width: parent.width - status.width - Theme.gap.sm
                elide: Text.ElideRight
                text: qsTr("Исследование: %1").arg(card.r.topic || "")
                color: Theme.p.text
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.md
                font.weight: Font.DemiBold
            }
            Text {
                id: status
                objectName: "researchStatus"
                text: card.r.statusText || ""
                color: card.r.status === "error" ? Theme.p.error : card.r.status === "done" ? Theme.p.ok : Theme.p.muted
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.sm
            }
        }
        Text {
            visible: !!card.r.detail
            width: parent.width
            wrapMode: Text.Wrap
            text: card.r.detail || ""
            color: Theme.p.warn
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
        }
        Text {
            visible: !!card.r.editable
            text: qsTr("План вопросов")
            color: Theme.p.faint
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.xs
            font.weight: Font.DemiBold
        }
        Repeater {
            model: card.r.editable ? card.questions.length : 0
            delegate: Row {
                required property int index
                spacing: Theme.gap.xs
                width: body.width
                Field {
                    objectName: "researchQuestion_" + index
                    width: parent.width - 32 - Theme.gap.xs
                    text: card.questions[index] || ""
                    onTextEdited: { card.editing = true; const q = card.questions.slice(); q[index] = text; card.questions = q }
                }
                IconButton {
                    iconName: "close"
                    tip: qsTr("Убрать вопрос")
                    enabled: card.questions.length > 1
                    onClicked: { card.editing = true; const q = card.questions.slice(); q.splice(index, 1); card.questions = q }
                }
            }
        }
        Row {
            visible: !!card.r.editable
            spacing: Theme.gap.md
            PlainButton {
                objectName: "researchAdd"
                iconName: "plus"
                text: qsTr("Добавить вопрос")
                enabled: card.questions.length < 8
                onClicked: { card.editing = true; card.questions = card.questions.concat([""]) }
            }
            Text {
                anchors.verticalCenter: parent.verticalCenter
                text: card.r.limitsText || ""
                color: Theme.p.faint
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.xs
            }
        }
        Text {
            visible: card.r.status === "running" || card.r.status === "writing"
            objectName: "researchPages"
            width: parent.width
            elide: Text.ElideRight
            text: card.r.pagesText + (Research.doing[card.r.id] ? " · " + Research.doing[card.r.id] : "")
            color: Theme.p.text_soft
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
        }
        Column {  // the sources read: each with how many facts it gave
            visible: (card.r.shownSources || []).length > 0
            width: parent.width
            spacing: Theme.gap.xxs
            Text {
                text: qsTr("Источники")
                color: Theme.p.faint
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.xs
                font.weight: Font.DemiBold
            }
            Repeater {
                model: (card.r.shownSources || []).slice(0, 6)
                delegate: Text {
                    required property var modelData
                    width: body.width
                    elide: Text.ElideRight
                    text: modelData.title + " · " + (modelData.error ? qsTr("не прочитано") : qsTr("фактов: %1").arg(modelData.facts))
                    color: modelData.error ? Theme.p.faint : Theme.p.link
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: Controller.openLink(parent.modelData.url)
                    }
                }
            }
        }
        Row {
            spacing: Theme.gap.md
            PlainButton {
                objectName: "researchStart"
                visible: card.r.status === "draft" || card.r.status === "stopped" || card.r.status === "error"
                kind: "primary"
                iconName: "play"
                text: card.r.status === "draft" ? qsTr("Начать") : qsTr("Продолжить")
                onClicked: { card.editing = false; Research.start(card.r.id, card.questions) }
            }
            PlainButton {
                objectName: "researchStop"
                visible: card.r.status === "running"
                iconName: "stop"
                text: qsTr("Стоп")
                onClicked: Research.stop(card.r.id)
            }
            PlainButton {
                objectName: "researchReport"
                visible: card.r.status === "stopped" && card.r.facts > 0
                text: qsTr("Отчёт по найденному")
                onClicked: Research.report(card.r.id)
            }
            PlainButton {
                objectName: "researchOpen"
                visible: card.r.status === "done" && !!card.r.canvas_id
                kind: "primary"
                iconName: "file"
                text: qsTr("Открыть отчёт")
                onClicked: Research.openReport(Chat.currentId)
            }
        }
    }
}
