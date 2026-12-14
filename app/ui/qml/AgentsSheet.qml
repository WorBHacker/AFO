import QtQuick
import QtQuick.Controls.Basic

// The hub's own agents (D16): profiles - who the agent is and what it may do - a task for the chosen one, and the
// latest runs. A run is a conversation: "Открыть" shows it in the chat view; its approvals come to the queue.
// Rows and cards as the settings (Design.md, Д3.7, З39): every field has its name on its left or over it - typed,
// «Шагов» and «Минут» were «20» and «15» with no name, theirs only grey inside the field; one main button, «Запустить»,
// with the task over the agent's own rows, where the window opens - «Сохранить» is an ordinary one under them.
WindowSheet {  // a window in the middle (Д3.4)
    id: sheet
    objectName: "agentsSheet"
    title: qsTr("Агенты")
    iconName: "agent"
    wide: true
    onAboutToShow: Agents.load()

    // a run as a row of the card of runs (Д3.7): a hairline over it but the first, its mark and words on the left,
    // its acts on the right - as a setting's row
    component RunRow: Item {
        id: run
        required property var modelData
        width: parent ? parent.width : 400
        height: 52
        HoverHandler { id: runHover }
        Rectangle {
            anchors.fill: parent
            anchors.margins: Theme.gap.xs
            radius: Theme.radius.md
            color: runHover.hovered ? Theme.p.item_hover : "transparent"
        }
        Rectangle { visible: run.y > 0; x: 16; width: parent.width - 32; height: 1; color: Theme.p.hairline }
        Icon {
            x: 16
            anchors.verticalCenter: parent.verticalCenter
            name: run.modelData.icon
            size: 15
            tint: run.modelData.level === "error" ? Theme.p.error : run.modelData.level === "warn" ? Theme.p.warn : Theme.p.text_soft
        }
        Column {
            x: 42
            width: parent.width - x - actions.width - 28
            anchors.verticalCenter: parent.verticalCenter
            spacing: Theme.gap.xxs
            Text {
                width: parent.width
                text: run.modelData.task
                elide: Text.ElideRight
                color: Theme.p.text
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.md
            }
            Text {
                width: parent.width
                text: run.modelData.status + " · " + run.modelData.note
                elide: Text.ElideRight
                color: run.modelData.level === "error" ? Theme.p.error : Theme.p.muted
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.sm
            }
        }
        Row {
            id: actions
            anchors.right: parent.right
            anchors.rightMargin: 16
            anchors.verticalCenter: parent.verticalCenter
            spacing: Theme.gap.xs
            PlainButton {
                visible: run.modelData.active
                implicitHeight: 28
                text: qsTr("Остановить")
                onClicked: Agents.cancelRun(run.modelData.id)
            }
            PlainButton {
                implicitHeight: 28
                text: qsTr("Открыть")
                onClicked: { Agents.openRun(run.modelData.id); sheet.close() }
            }
        }
    }

    // ---------- the profiles ----------
    Flow {
        width: parent.width
        spacing: Theme.gap.sm
        Repeater {
            model: Agents.profiles
            delegate: Chip {
                required property var modelData
                iconName: "agent"
                menu: false
                text: modelData.name
                active: modelData.selected
                onClicked: Agents.editProfile(modelData.id)
            }
        }
        PlainButton { objectName: "newAgent"; iconName: "plus"; text: qsTr("Новый агент"); onClicked: Agents.newProfile() }
    }

    // ---------- a task: the window's main act ----------
    SettingCard {
        SettingRow {
            title: Agents.draft.saved ? qsTr("Задача для «%1»").arg(Agents.draft.name) : qsTr("Сохраните агента, чтобы дать ему задачу")
            hint: Agents.draft.saved && Agents.estimate !== "" ? qsTr("Цена задачи: %1").arg(Agents.estimate) : ""
            hintName: "agentEstimate"
            below: true
            Item {
                width: parent.width
                height: task.height
                Field {
                    id: task
                    objectName: "profileTask"
                    enabled: Agents.draft.saved
                    width: parent.width - go.width - Theme.gap.md
                    placeholderText: qsTr("Что сделать — Enter")
                    onAccepted: { if (Agents.startRun(text)) text = "" }  // not given (unsaved edits): the task stays
                }
                PlainButton {
                    id: go
                    anchors.right: parent.right
                    kind: "primary"
                    iconName: "send"
                    text: qsTr("Запустить")
                    enabled: Agents.draft.saved
                    waitsFor: task
                    onClicked: { if (Agents.startRun(task.text)) task.text = "" }
                }
            }
        }
    }

    // ---------- runs ----------
    SettingCard {
        objectName: "agentRuns"
        visible: Agents.runs.length > 0
        title: qsTr("Прогоны")
        Repeater {
            model: Agents.runs
            delegate: RunRow {}
        }
    }

    // ---------- the draft: who the agent is ----------
    SettingCard {
        title: Agents.draft.saved ? qsTr("Агент · версия %1").arg(Agents.draft.version) : qsTr("Новый агент")
        SettingRow {
            title: qsTr("Имя")
            Field {
                objectName: "agentName"
                width: 360
                placeholderText: qsTr("Например, «Ревьюер» или «Чинильщик тестов»")
                text: Agents.draft.name || ""
                onEditingFinished: Agents.setField("name", text)
            }
        }
        SettingRow {
            title: qsTr("Роль")
            hint: qsTr("Что агент делает и как")
            below: true
            Rectangle {
                width: parent.width
                height: 120
                radius: Theme.radius.md
                color: Theme.p.card
                border.color: instructions.activeFocus ? Theme.p.accent : Theme.p.hairline_strong
                ScrollView {
                    anchors.fill: parent
                    TextArea {
                        id: instructions
                        objectName: "agentInstructions"
                        placeholderText: qsTr("Например, «читаешь код, правишь по одному файлу, после правки запускаешь тесты»")
                        placeholderTextColor: Theme.p.faint
                        text: Agents.draft.instructions || ""
                        wrapMode: TextArea.Wrap
                        selectByMouse: true
                        color: Theme.p.text
                        selectionColor: Theme.p.selection
                        selectedTextColor: Theme.p.text
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.md
                        padding: 10
                        background: null
                        onEditingFinished: Agents.setField("instructions", text)
                    }
                }
            }
        }
        SettingRow {
            title: qsTr("Модель")
            PlainButton {
                id: modelButton
                objectName: "agentModel"
                maxWidth: 300
                iconName: "cpu"
                text: Agents.draft.modelName
                onClicked: { modelMenu.anchor = modelButton; modelMenu.open() }
            }
        }
        SettingRow {
            title: qsTr("Права")
            hint: qsTr("Спрашивать ли вас перед правкой файла и командой")
            Segmented {
                options: [{ id: "read_only", name: qsTr("Только чтение") }, { id: "ask", name: qsTr("Спрашивать") },
                          { id: "trusted", name: qsTr("Доверенный") }]
                value: Agents.draft.mode || "ask"
                onPicked: (id) => Agents.setField("mode", id)
            }
        }
        SettingRow {
            title: qsTr("Инструменты")
            hint: qsTr("Что агенту можно делать")
            below: true
            Flow {
                width: parent.width
                spacing: Theme.gap.xxs
                Repeater {
                    model: Agents.toolChoices
                    delegate: OnOff {
                        required property var modelData
                        objectName: "agentTool_" + modelData.id
                        maxWidth: parent ? parent.width : Infinity
                        text: modelData.name
                        checked: modelData.selected
                        onSwitched: Agents.toggleTool(modelData.id)
                    }
                }
            }
        }
        SettingRow {
            title: qsTr("Проекты")
            hint: qsTr("Где агенту можно работать")
            below: true
            Flow {
                width: parent.width
                spacing: Theme.gap.xxs
                Repeater {
                    model: Agents.projectChoices
                    delegate: Tick {  // some of the projects: a tick, as the projects on a chat's map (Д0.3в)
                        required property var modelData
                        objectName: "agentProject_" + modelData.id
                        maxWidth: parent ? parent.width : Infinity
                        text: modelData.name
                        checked: modelData.selected
                        onSwitched: Agents.toggleProject(modelData.id)
                    }
                }
            }
        }
    }
    MenuPopup {
        id: modelMenu
        menuWidth: 430
        items: Agents.modelChoices
        onChosen: (id) => Agents.setField("model_id", id)
    }

    // a task's bounds: each number with its name on the left (З39: typed, they were «20» and «15» with no name)
    SettingCard {
        title: qsTr("Пределы одной задачи")
        SettingRow {
            title: qsTr("Шагов, не больше")
            hint: qsTr("От 1 до 200")
            Field {
                objectName: "profileSteps"
                width: 96
                text: Agents.draft.max_steps !== undefined ? String(Agents.draft.max_steps) : ""
                onEditingFinished: Agents.setField("max_steps", text)
            }
        }
        SettingRow {
            title: qsTr("Минут, не больше")
            hint: qsTr("От 1 до 1440 — сутки")
            Field {
                objectName: "profileMinutes"
                width: 96
                text: Agents.draft.max_minutes !== undefined ? String(Agents.draft.max_minutes) : ""
                onEditingFinished: Agents.setField("max_minutes", text)
            }
        }
        SettingRow {
            title: qsTr("Бюджет задачи, $")
            hint: qsTr("Для платных моделей; пусто — действуют только общие бюджеты")
            Field {
                objectName: "profileBudget"
                width: 96
                placeholderText: qsTr("нет")
                text: Agents.draft.budget || ""
                onEditingFinished: Agents.setField("budget", text)
            }
        }
    }
    Row {
        spacing: Theme.gap.md
        PlainButton { objectName: "saveAgent"; iconName: "check"; text: qsTr("Сохранить"); onClicked: Agents.save() }
        PlainButton {
            visible: Agents.draft.saved
            kind: "danger"
            iconName: "trash"
            text: qsTr("Удалить")
            onClicked: Agents.deleteProfile()
        }
    }
}
