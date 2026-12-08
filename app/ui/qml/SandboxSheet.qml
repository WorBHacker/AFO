import QtQuick
import QtQuick.Controls.Basic

// «Песочница» (D17, 9.4b): what the model changed in its copy of each project - the files and the diff; «Применить»
// puts it onto the project, «Отбросить» throws it away. A coordinator's run (16.2): what each of its tasks changed in
// its own copy, with «Применить всё» / «Отбросить всё». A tick per file (17.1), and per hunk of a changed text file
// (17.4): what is unticked stays in the sandbox. In cards as the settings (Design.md, Д3.7б, З39): a project's changes
// are a card - its name on the left, its acts on the right; the introduction one line and «Подробнее»; one main button
// in the window - «Применить всё» of a coordinator's tasks, or «Применить» while it is the only one; none yet - the word
// in the middle.
WindowSheet {  // a window in the middle (Д3.4)
    id: sheet
    objectName: "sandboxSheet"
    title: qsTr("Правки в песочнице")
    iconName: "branch"
    wide: true
    onAboutToShow: Sandbox.load()

    readonly property bool oneApply: Sandbox.taskCount === 0 && Sandbox.projects.length === 1

    // a tick: all (a check), part (a bar: some hunks of the file), none
    component Tick: AbstractButton {
        id: tick
        property string mark: "all"
        property string label: ""
        implicitHeight: 24
        implicitWidth: Math.min(tickLabel.implicitWidth + 30, parent && parent.width > 0 ? parent.width : Infinity)
        hoverEnabled: true
        enabled: !Sandbox.busy
        background: Rectangle {
            radius: Theme.radius.sm
            color: tick.hovered ? Theme.p.item_hover : "transparent"
        }
        contentItem: Item {
            Rectangle {
                x: 4
                width: 15
                height: 15
                radius: Theme.radius.xs
                anchors.verticalCenter: parent.verticalCenter
                color: tick.mark !== "none" ? Theme.p.item_selected : "transparent"
                border.color: tick.mark !== "none" ? Theme.p.accent : Theme.p.hairline_strong
                Icon {
                    anchors.centerIn: parent
                    visible: tick.mark === "all"
                    name: "check"
                    size: 11
                    tint: Theme.p.accent
                }
                Rectangle {
                    anchors.centerIn: parent
                    visible: tick.mark === "part"
                    width: 8
                    height: 2
                    radius: height / 2
                    color: Theme.p.accent
                }
            }
            Text {
                id: tickLabel
                x: 26
                width: Math.max(0, Math.min(implicitWidth, tick.width - x))
                elide: Text.ElideMiddle
                anchors.verticalCenter: parent.verticalCenter
                text: tick.label
                color: tick.mark !== "none" ? Theme.p.text_soft : Theme.p.faint
                font.family: Theme.monoFont
                font.pixelSize: Theme.font.sm
            }
        }
    }

    // one project's changes, a card: its name on the left (its acts on the right when it is the chat's own), the
    // files, the diff. `main`: its «Применить» is the window's one main button
    component Entry: Rectangle {
        id: entry
        required property var modelData
        property bool own: true
        property bool main: false
        width: parent ? parent.width : 600
        height: inside.height + 28
        radius: Theme.radius.lg
        color: Theme.p.card
        border.color: Theme.p.hairline
        Column {
            id: inside
            x: 16
            y: 14
            width: parent.width - 32
            spacing: Theme.gap.sm
            Item {
                width: parent.width
                height: Math.max(32, acts.height)
                Text {
                    width: Math.max(0, Math.min(implicitWidth, parent.width - (acts.visible ? acts.width + 16 : 0)))
                    elide: Text.ElideRight
                    text: entry.modelData.name
                    color: Theme.p.text
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.lg
                    font.weight: Font.DemiBold
                    anchors.verticalCenter: parent.verticalCenter
                }
                Row {
                    id: acts
                    visible: entry.own
                    anchors.right: parent.right
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: Theme.gap.md
                    PlainButton {
                        objectName: "sandboxApply_" + entry.modelData.id
                        kind: entry.main ? "primary" : "plain"
                        iconName: "check"
                        text: entry.modelData.applyText
                        enabled: !Sandbox.busy && entry.modelData.ticked > 0
                        onClicked: Sandbox.apply(entry.modelData.id)
                    }
                    PlainButton {
                        kind: "danger"
                        iconName: "trash"
                        text: qsTr("Отбросить")
                        enabled: !Sandbox.busy
                        onClicked: Sandbox.discard(entry.modelData.id)
                    }
                }
            }
            Text {
                visible: entry.modelData.error !== ""
                width: parent.width
                wrapMode: Text.Wrap
                text: entry.modelData.error
                color: Theme.p.error
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.sm
            }
            // a tick per file (17.1) over the whole diff - a hub that sends no hunks
            Repeater {
                model: entry.modelData.hunked ? [] : entry.modelData.files
                delegate: Tick {
                    required property var modelData
                    objectName: "sandboxFile_" + modelData.path
                    mark: modelData.ticked ? "all" : "none"
                    label: modelData.label
                    onClicked: Sandbox.tick(modelData.key)
                }
            }
            Rectangle {
                visible: entry.modelData.files.length > 0
                width: parent.width
                height: Math.min(diff.implicitHeight + 16, 420)
                radius: Theme.radius.md
                color: Theme.p.code_bg  // code, a step below the card it is on
                border.color: Theme.p.hairline
                ScrollView {
                    anchors.fill: parent
                    anchors.margins: 8
                    clip: true
                    Column {
                        id: diff
                        spacing: Theme.gap.xxs
                        // each file with its tick, then its hunks - each with a tick when there are two or more (17.4)
                        Repeater {
                            model: entry.modelData.hunked ? entry.modelData.files : []
                            delegate: Column {
                                id: file
                                required property var modelData
                                spacing: Theme.gap.xxs
                                Tick {
                                    objectName: "sandboxFile_" + file.modelData.path
                                    mark: file.modelData.state
                                    label: file.modelData.label
                                    onClicked: Sandbox.tick(file.modelData.key)
                                }
                                Repeater {
                                    model: file.modelData.hunks
                                    delegate: Column {
                                        id: hunk
                                        required property var modelData
                                        x: 22
                                        Tick {
                                            visible: file.modelData.choosable
                                            objectName: file.modelData.choosable
                                                        ? "sandboxHunk_" + file.modelData.path + "_" + hunk.modelData.index : ""
                                            mark: hunk.modelData.ticked ? "all" : "none"
                                            label: hunk.modelData.number + "  " + hunk.modelData.header
                                            onClicked: Sandbox.tickHunk(file.modelData.key, hunk.modelData.index)
                                        }
                                        Repeater {
                                            model: hunk.modelData.lines
                                            delegate: Text {
                                                required property var modelData
                                                text: modelData.text === "" ? " " : modelData.text
                                                textFormat: Text.PlainText
                                                opacity: hunk.modelData.ticked ? 1 : 0.45
                                                color: modelData.mark === "add" ? Theme.p.ok
                                                       : modelData.mark === "del" ? Theme.p.error : Theme.p.text_soft
                                                font.family: Theme.monoFont
                                                font.pixelSize: Theme.font.sm
                                            }
                                        }
                                        Text {
                                            visible: hunk.modelData.more !== ""
                                            text: hunk.modelData.more
                                            color: Theme.p.muted
                                            font.family: Theme.uiFont
                                            font.pixelSize: Theme.font.sm
                                        }
                                    }
                                }
                                Text {
                                    x: 22
                                    visible: file.modelData.hunks.length === 0
                                    text: qsTr("Не текст UTF-8 — переносится целиком.")
                                    color: Theme.p.muted
                                    font.family: Theme.uiFont
                                    font.pixelSize: Theme.font.sm
                                }
                            }
                        }
                        Repeater {
                            model: entry.modelData.hunked ? [] : entry.modelData.lines
                            delegate: Text {
                                required property var modelData
                                text: modelData.text === "" ? " " : modelData.text
                                textFormat: Text.PlainText
                                color: modelData.mark === "add" ? Theme.p.ok : modelData.mark === "del" ? Theme.p.error
                                     : modelData.mark === "hunk" ? Theme.p.accent : Theme.p.text_soft
                                font.family: Theme.monoFont
                                font.pixelSize: Theme.font.sm
                            }
                        }
                    }
                }
            }
            Text {
                objectName: "sandboxMore"
                visible: !entry.modelData.hunked && entry.modelData.more !== ""
                width: parent.width
                wrapMode: Text.Wrap
                text: entry.modelData.more
                color: Theme.p.muted
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.sm
            }
            // what git does not see in the copy (ВО34): in no diff, so it goes onto the project only with its tick
            Text {
                visible: entry.modelData.hidden.length > 0
                width: parent.width
                topPadding: 4
                elide: Text.ElideRight
                text: qsTr("Скрытые от git — попадут в проект, только если их отметить")
                color: Theme.p.faint
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.sm
                font.weight: Font.DemiBold
            }
            Repeater {
                model: entry.modelData.hidden
                delegate: Tick {
                    required property var modelData
                    objectName: "sandboxHidden_" + modelData.path
                    mark: modelData.ticked ? "all" : "none"
                    label: modelData.label
                    onClicked: Sandbox.tick(modelData.key)
                }
            }
        }
    }

    // what the window is, one line; the ticks and the copy's git words under «Подробнее»
    FoldNote {
        visible: Sandbox.taskCount + Sandbox.count + Sandbox.hiddenCount > 0
        color: Theme.p.muted
        text: (Sandbox.taskCount ? qsTr("Подзадачи координатора писали каждая в свою копию проекта. «Применить всё» переносит их правки в проекты в том порядке, в каком шли подзадачи; до этого проекты не меняются.")
                                 : qsTr("Модель писала в отдельную копию проекта. Проект не менялся, пока вы не нажмёте «Применить»."))
              + (Sandbox.count + Sandbox.taskCount > 0 ? " " + qsTr("Снимите галочку с файла или его фрагмента — он останется в песочнице, остальное перенесётся в проект.") : "")
              + " " + qsTr("Копия проекта — git worktree на своей ветке.")
    }
    // none yet: the word in the middle of the window (Design.md, «Правила минимализма», 6)
    Item {
        visible: Sandbox.tasks.length + Sandbox.projects.length === 0
        width: parent.width
        height: 360
        Column {
            anchors.centerIn: parent
            spacing: Theme.gap.lg
            Icon { name: "branch"; size: 28; tint: Theme.p.faint; anchors.horizontalCenter: parent.horizontalCenter }
            Text {
                text: qsTr("Правок пока нет.")
                color: Theme.p.muted
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.md
                anchors.horizontalCenter: parent.horizontalCenter
            }
        }
    }
    Row {
        visible: Sandbox.taskCount > 0
        spacing: Theme.gap.md
        PlainButton {
            objectName: "sandboxApplyAll"
            kind: "primary"
            iconName: "check"
            text: Sandbox.taskApplyText
            enabled: !Sandbox.busy && Sandbox.taskTicked > 0
            onClicked: Sandbox.applyAll()
        }
        PlainButton {
            objectName: "sandboxDiscardAll"
            kind: "danger"
            iconName: "trash"
            text: qsTr("Отбросить всё")
            enabled: !Sandbox.busy
            onClicked: Sandbox.discardAll()
        }
    }
    Repeater {
        model: Sandbox.tasks
        delegate: Entry { own: false }
    }
    Repeater {
        model: Sandbox.projects
        delegate: Entry { main: sheet.oneApply }
    }
}
