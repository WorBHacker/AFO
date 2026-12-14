import QtQuick
import QtQuick.Controls.Basic

// Over the composer of a chat with a goal (D44, 11.3): what the goal is, how it stands, the turn and the limits, what
// the last check found; the criteria with ticks, what is missing and the judge's word unfold below. «Пауза»,
// «Продолжить» (at the limit - with higher limits), «Снять»; a met goal - «Скрыть».
// The bar takes `room` at most (the window gives it so the conversation keeps its own, 2026-11-27): the line with
// the buttons stays, the rest scrolls; why the goal waits or stands is said whole, over as many lines as it takes.
Rectangle {
    id: bar
    objectName: "goalBar"
    readonly property color tone: Goal.status === "active" ? Theme.p.accent
                                  : Goal.status === "achieved" ? Theme.p.ok
                                  : Goal.status === "paused" ? Theme.p.faint : Theme.p.warn
    property real room: 100000
    height: Math.max(head.y + head.height + 20, Math.min(rest.y + body.implicitHeight + 8, room))
    color: Theme.p.card
    border.color: Theme.p.hairline
    clip: true

    Item {
        id: head
        x: 16
        y: 8
        width: parent.width - 32
        height: 30
        Icon {
            id: mark
            name: "target"
            size: 16
            tint: bar.tone
            anchors.verticalCenter: parent.verticalCenter
        }
        Text {
            id: what
            objectName: "goalWhat"
            x: mark.width + 10
            width: Math.max(0, Math.min(implicitWidth, parent.width - x - state.width - buttons.width - 24))
            anchors.verticalCenter: parent.verticalCenter
            text: qsTr("Цель: %1").arg(Goal.objective)
            textFormat: Text.PlainText
            elide: Text.ElideRight
            color: Theme.p.text
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.md
            font.weight: Font.DemiBold
        }
        Rectangle {
            id: state
            objectName: "goalState"
            x: what.x + what.width + 10
            anchors.verticalCenter: parent.verticalCenter
            width: stateText.implicitWidth + 16
            height: 20
            radius: height / 2
            color: "transparent"
            border.color: bar.tone
            Text {
                id: stateText
                anchors.centerIn: parent
                text: Goal.statusText
                textFormat: Text.PlainText
                color: bar.tone
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.xs
            }
        }
        Row {
            id: buttons
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            spacing: Theme.gap.xs
            PlainButton {
                objectName: "goalResume"
                visible: ["paused", "blocked", "budget"].indexOf(Goal.status) >= 0
                implicitHeight: 26
                iconName: "play"
                text: Goal.status === "budget" ? qsTr("Продолжить с запасом") : qsTr("Продолжить")
                onClicked: Goal.resume()
                ToolTip.visible: hovered
                ToolTip.delay: 600
                ToolTip.text: Goal.status === "budget" ? qsTr("Пределы поднимутся на половину, и работа пойдёт дальше")
                                                       : qsTr("Следующий ход начнётся сейчас")
            }
            IconButton {
                objectName: "goalPause"
                visible: Goal.status === "active"
                iconName: "pause"
                tip: qsTr("Пауза: идущий ход доработает, следующий не начнётся")
                onClicked: Goal.pause()
            }
            IconButton {
                objectName: "goalClear"
                visible: Goal.status !== "achieved"
                iconName: "close"
                tip: qsTr("Снять цель")
                onClicked: Goal.clear()
            }
            PlainButton {
                objectName: "goalDismiss"
                visible: Goal.status === "achieved"
                implicitHeight: 26
                text: qsTr("Скрыть")
                onClicked: Goal.dismiss()
            }
            IconButton {
                objectName: "goalDetails"
                iconName: Goal.expanded ? "chevron-down" : "chevron-right"
                tip: Goal.expanded ? qsTr("Свернуть") : qsTr("Критерии, чего не хватает, слово проверяющей модели")
                onClicked: Goal.toggle()
            }
        }
    }

    // the line and what unfolds: scrolled when the bar has no room for all of it
    Flickable {
        id: rest
        objectName: "goalScroll"
        x: head.x
        y: head.y + head.height + 4
        width: head.width
        height: Math.max(0, bar.height - y - 8)
        contentWidth: width
        contentHeight: body.implicitHeight
        interactive: contentHeight > height + 1
        boundsBehavior: Flickable.StopAtBounds
        clip: true
        ScrollBar.vertical: ThinScrollBar { policy: rest.interactive ? ScrollBar.AsNeeded : ScrollBar.AlwaysOff }

        Column {
            id: body
            x: mark.width + 10
            width: rest.width - x - 10
            spacing: Theme.gap.xs

            Text {
                objectName: "goalLine"
                width: parent.width
                wrapMode: Text.Wrap
                text: Goal.progress + "  ·  " + Goal.lastCheck + (Goal.detail ? " — " + Goal.detail : "")
                      + (Goal.waitingWords ? qsTr("  ·  уточнений ждут: %1").arg(Goal.waitingWords) : "")
                textFormat: Text.PlainText
                color: Theme.p.faint
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.sm
            }
            // ВО14: the last check lost tests and the goal stands over it - the user may accept the change
            Column {
                objectName: "goalTestsLost"
                visible: Goal.testsLost.length > 0
                width: parent.width
                spacing: Theme.gap.xs
                Text {
                    width: parent.width
                    wrapMode: Text.Wrap
                    text: qsTr("Проверка считает тесты потерянными: %1").arg(Goal.testsLost.join("; "))
                    textFormat: Text.PlainText
                    color: Theme.p.text_soft
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                }
                PlainButton {
                    objectName: "goalAcceptTests"
                    iconName: "check"
                    text: qsTr("Принять изменения тестов")
                    onClicked: Goal.acceptTests()
                    ToolTip.visible: hovered
                    ToolTip.delay: 600
                    ToolTip.text: qsTr("Если тесты убраны по делу: считать их от нынешних файлов и продолжить цель")
                }
            }
            Column {
                objectName: "goalDetailsBody"
                visible: Goal.expanded
                width: parent.width
                spacing: Theme.gap.xs
                topPadding: 6
                // the stages (11.5): done ticked with the worker's line, the one at work marked; the rest edited here
                Repeater {
                    model: Goal.stages
                    delegate: Row {
                        required property var modelData
                        spacing: Theme.gap.md
                        width: parent.width
                        Icon {
                            name: modelData.done ? "check" : modelData.current ? "chevron-right" : "dots"
                            size: 13
                            tint: modelData.done ? Theme.p.ok : modelData.current ? Theme.p.accent : Theme.p.faint
                            anchors.verticalCenter: parent.verticalCenter
                        }
                        Text {
                            width: parent.width - 24
                            wrapMode: Text.Wrap
                            text: modelData.text + (modelData.summary ? " — " + modelData.summary : "")
                            textFormat: Text.PlainText
                            color: modelData.current ? Theme.p.text : Theme.p.text_soft
                            font.family: Theme.uiFont
                            font.pixelSize: Theme.font.sm
                        }
                    }
                }
                Row {
                    visible: Goal.stages.length > 0 && !stageEditor.visible
                    spacing: Theme.gap.md
                    PlainButton {
                        objectName: "goalEditStages"
                        iconName: "edit"
                        text: qsTr("Изменить этапы")
                        onClicked: { stageText.text = Goal.pendingStages; stageEditor.visible = true; stageText.forceActiveFocus() }
                    }
                }
                Column {
                    id: stageEditor
                    objectName: "goalStageEditor"
                    visible: false
                    width: parent.width
                    spacing: Theme.gap.sm
                    Rectangle {
                        width: parent.width
                        height: Math.min(140, Math.max(56, stageText.implicitHeight + 8))
                        radius: Theme.radius.md
                        color: Theme.p.card
                        border.color: stageText.activeFocus ? Theme.p.accent : Theme.p.hairline_strong
                        ScrollView {  // a long list of stages scrolls inside its box
                            objectName: "goalStageScroll"
                            anchors.fill: parent
                            anchors.margins: 1
                            clip: true
                            ScrollBar.vertical: ThinScrollBar {}
                            TextArea {
                                id: stageText
                                objectName: "goalStageText"
                                wrapMode: TextEdit.Wrap
                                color: Theme.p.text
                                font.family: Theme.uiFont
                                font.pixelSize: Theme.font.sm
                                placeholderText: qsTr("этапы, что ещё не готовы, — по одному на строку")
                                background: null
                            }
                        }
                    }
                    Row {
                        spacing: Theme.gap.md
                        PlainButton {
                            objectName: "goalSaveStages"
                            kind: "primary"
                            iconName: "check"
                            text: qsTr("Сохранить этапы")
                            onClicked: { Goal.saveStages(stageText.text); stageEditor.visible = false }
                        }
                        PlainButton {
                            text: qsTr("Отмена")
                            onClicked: stageEditor.visible = false
                        }
                    }
                }
                Repeater {
                    model: Goal.criteria
                    delegate: Row {
                        required property var modelData
                        spacing: Theme.gap.md
                        width: parent.width
                        Icon {
                            name: modelData.met ? "check" : "close"
                            size: 13
                            tint: modelData.met ? Theme.p.ok : Theme.p.faint
                            anchors.verticalCenter: parent.verticalCenter
                        }
                        Text {
                            width: parent.width - 24
                            wrapMode: Text.Wrap
                            text: modelData.words ? qsTr("словами: %1").arg(modelData.text) : modelData.text
                            textFormat: Text.PlainText
                            color: Theme.p.text_soft
                            font.family: modelData.words ? Theme.uiFont : Theme.monoFont
                            font.pixelSize: Theme.font.sm
                        }
                    }
                }
                Text {
                    visible: Goal.missing.length > 0
                    width: parent.width
                    wrapMode: Text.Wrap
                    topPadding: 4
                    text: qsTr("Не хватает:\n%1").arg(Goal.missing.map(m => "• " + m).join("\n"))
                    textFormat: Text.PlainText
                    color: Theme.p.text_soft
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                }
                Text {
                    visible: Goal.judgeWord !== ""
                    width: parent.width
                    wrapMode: Text.Wrap
                    text: qsTr("Проверяющая модель: «%1»").arg(Goal.judgeWord)
                    textFormat: Text.PlainText
                    color: Theme.p.text_soft
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                    font.italic: true
                }
            }
        }
    }
}
