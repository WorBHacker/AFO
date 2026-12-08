import QtQuick
import QtQuick.Controls.Basic

// The proving ground and the models' exam (D45, 12.2): the tasks - «Попробовать» with the chat's model opens the
// run's chat; the tries; the exam - models and tasks chosen, the judge or not, its progress and its table
// «tasks × models» (a cell opens that run's chat). Rows and cards as the settings (Design.md, Д3.7, З39): what the
// ground is - one line and «Подробнее» (a grey paragraph); the tasks, the tries and the past exams are rows of cards;
// one main button, «Начать экзамен» (the exam shown was a second one).
WindowSheet {  // a window in the middle (Д3.4)
    id: sheet
    objectName: "provingSheet"
    title: qsTr("Полигон")
    iconName: "flask"
    wide: true

    component Line: Text {
        color: Theme.p.text
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.md
    }
    // a card's heading that holds a name from the data: as SettingCard's own, cut at the window's edge
    component Heading: Text {
        width: parent ? parent.width : implicitWidth
        leftPadding: 4
        elide: Text.ElideRight
        color: Theme.p.faint
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.sm
        font.weight: Font.DemiBold
    }
    // the hairline over a row of a card but its first (SettingRow's); `row` - the row, where it is not the parent
    component Hairline: Rectangle {
        property Item row: parent
        visible: !!row && row.y > 0
        x: 16
        width: parent ? parent.width - 32 : 0
        height: 1
        color: Theme.p.hairline
    }
    component Tick: AbstractButton {
        id: tick
        property bool on: false
        implicitHeight: 28
        readonly property real room: parent && parent.width > 0 ? parent.width : Infinity
        implicitWidth: tickRow.implicitWidth + 8
        hoverEnabled: true
        contentItem: Row {
            id: tickRow
            spacing: Theme.gap.md
            Rectangle {
                width: 16
                height: 16
                radius: Theme.radius.sm
                anchors.verticalCenter: parent.verticalCenter
                color: tick.on ? Theme.p.accent : "transparent"
                border.color: tick.on ? Theme.p.accent : Theme.p.hairline_strong
                Icon { anchors.centerIn: parent; visible: tick.on; name: "check"; size: 12; tint: Theme.p.on_accent }
            }
            Text {
                width: Math.max(0, Math.min(implicitWidth, tick.room - 32))
                elide: Text.ElideRight
                text: tick.text
                color: Theme.p.text
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.md
                anchors.verticalCenter: parent.verticalCenter
            }
        }
    }

    FoldNote {
        objectName: "provingAbout"
        color: Theme.p.muted
        text: qsTr("Готовые задания на свежей копии учебного проекта: модель работает в режиме «Цель» и может там всё, а хаб проверяет результат — в том числе скрытыми проверками, которых модель не видит. Свои проекты не трогаются.")
    }

    // ---------- the tasks ----------
    Column {
        width: parent.width
        spacing: Theme.gap.sm
        Heading { text: qsTr("Задания — пробует «%1» (модель чата)").arg(Proving.workerName) }
        SettingCard {
            visible: Proving.tasks.length > 0
            Repeater {
                model: Proving.tasks
                // a task: its title, how hard, its limits and checks; under it one line of what it is - the rest
                // under «Подробнее»; «Попробовать» on the right
                delegate: Item {
                    id: taskRow
                    required property var modelData
                    width: parent ? parent.width : 400
                    height: Math.max(52, taskWords.height + 24)
                    Hairline {}
                    Column {
                        id: taskWords
                        x: 16
                        y: Math.round((taskRow.height - height) / 2)
                        width: taskRow.width - 48 - tryButton.width
                        spacing: Theme.gap.xxs
                        Item {
                            width: parent.width
                            height: taskTitle.height
                            Line {
                                id: taskTitle
                                width: Math.min(implicitWidth, parent.width)
                                elide: Text.ElideRight
                                text: taskRow.modelData.title
                            }
                            Text {
                                id: taskLevel
                                x: taskTitle.width + Theme.gap.md
                                width: Math.max(0, Math.min(implicitWidth, parent.width - x))
                                anchors.baseline: taskTitle.baseline
                                elide: Text.ElideRight
                                text: taskRow.modelData.level
                                color: taskRow.modelData.grade === "hard" ? Theme.p.warn : Theme.p.muted
                                font.family: Theme.uiFont
                                font.pixelSize: Theme.font.sm
                            }
                            Text {
                                x: taskLevel.x + taskLevel.width + Theme.gap.md
                                width: Math.max(0, parent.width - x)
                                anchors.baseline: taskTitle.baseline
                                elide: Text.ElideRight
                                text: taskRow.modelData.limit + " · " + taskRow.modelData.checks
                                color: Theme.p.faint
                                font.family: Theme.uiFont
                                font.pixelSize: Theme.font.sm
                            }
                        }
                        FoldNote { color: Theme.p.muted; text: taskRow.modelData.about }
                    }
                    PlainButton {
                        id: tryButton
                        objectName: "provingTry_" + taskRow.modelData.id
                        anchors.right: parent.right
                        anchors.rightMargin: 16
                        anchors.verticalCenter: parent.verticalCenter
                        iconName: "play"
                        text: qsTr("Попробовать")
                        enabled: !Proving.busy
                        onClicked: { sheet.close(); Proving.tryTask(taskRow.modelData.id) }
                    }
                }
            }
        }
    }

    // ---------- the tries ----------
    SettingCard {
        visible: Proving.tries.length > 0
        title: qsTr("Пробы")
        Repeater {
            model: Proving.tries
            delegate: Item {
                id: tryRow
                required property var modelData
                width: parent ? parent.width : 400
                height: 48
                Hairline {}
                Line {
                    x: 16
                    width: parent.width - 48 - tryButtons.width
                    anchors.verticalCenter: parent.verticalCenter
                    elide: Text.ElideRight
                    text: tryRow.modelData.title + " · " + tryRow.modelData.model + " — " + tryRow.modelData.state
                    color: tryRow.modelData.status === "passed" ? Theme.p.ok : tryRow.modelData.status === "failed" ? Theme.p.warn : Theme.p.text
                }
                Row {
                    id: tryButtons
                    anchors.right: parent.right
                    anchors.rightMargin: 12
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: Theme.gap.xs
                    PlainButton { implicitHeight: 28; text: qsTr("Ход работы"); onClicked: { sheet.close(); Proving.openRun(tryRow.modelData.conversation) } }
                    IconButton { iconName: "trash"; tip: qsTr("Удалить пробу вместе с копией"); onClicked: Proving.deleteRun(tryRow.modelData.id) }
                }
            }
        }
    }

    // ---------- the exam ----------
    SettingCard {
        title: qsTr("Экзамен моделей")
        SettingRow {
            title: qsTr("Модели")
            hint: qsTr("Отмеченные проходят отмеченные задания по очереди, каждое — на своей свежей копии")
            below: true
            Column {
                width: parent.width
                spacing: Theme.gap.xs
                Flow {
                    width: parent.width
                    spacing: Theme.gap.lg
                    Repeater {
                        model: Proving.models
                        delegate: Tick {
                            required property var modelData
                            objectName: "examModel_" + index
                            required property int index
                            on: modelData.chosen
                            text: modelData.name
                            onClicked: Proving.toggleModel(modelData.id)
                            ToolTip.visible: hovered
                            ToolTip.delay: 600
                            ToolTip.text: modelData.note
                        }
                    }
                }
                Tick {
                    objectName: "examJudge"
                    on: Proving.judge
                    text: qsTr("Проверяющая модель тоже (роль «Проверка цели»)")
                    onClicked: Proving.setJudge(!Proving.judge)
                }
            }
        }
        SettingRow {
            title: qsTr("Задания")
            hint: qsTr("Сдано — цель достигнута и все скрытые проверки прошли")
            below: true
            Flow {
                width: parent.width
                spacing: Theme.gap.lg
                Repeater {
                    model: Proving.tasks
                    delegate: Tick {
                        required property var modelData
                        on: modelData.chosen
                        text: modelData.title
                        onClicked: Proving.toggleTask(modelData.id)
                    }
                }
            }
        }
    }
    Row {
        spacing: Theme.gap.lg
        PlainButton {
            objectName: "examStart"
            kind: "primary"
            iconName: "play"
            text: qsTr("Начать экзамен")
            enabled: !Proving.busy && !Proving.examGoing
            onClicked: Proving.startExam()
        }
        PlainButton {
            objectName: "examStop"
            visible: Proving.examGoing
            kind: "danger"
            text: qsTr("Остановить")
            onClicked: Proving.stopExam()
        }
    }

    // ---------- the table ----------
    Column {
        id: examTable
        objectName: "examTable"
        visible: Proving.exam.id !== undefined
        width: parent.width
        spacing: Theme.gap.md
        Row {
            spacing: Theme.gap.lg
            Line { text: qsTr("Экзамен %1").arg(Proving.exam.when || ""); font.weight: Font.DemiBold }
            Text {
                text: Proving.exam.state || ""
                color: Proving.exam.status === "running" ? Theme.p.accent : Theme.p.faint
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.sm
                anchors.verticalCenter: parent.verticalCenter
            }
        }
        Flickable {
            width: parent.width
            height: grid.height
            contentWidth: grid.width
            flickableDirection: Flickable.HorizontalFlick
            clip: true
            ScrollBar.horizontal: ThinScrollBar {}
            Column {
                id: grid
                spacing: Theme.gap.xxs
                Row {
                    spacing: Theme.gap.xxs
                    Item { width: 190; height: 44 }
                    Repeater {
                        model: Proving.exam.heads || []
                        delegate: Rectangle {
                            required property var modelData
                            width: 170
                            height: 44
                            radius: Theme.radius.sm
                            color: Theme.p.item_hover
                            Column {
                                x: 8
                                anchors.verticalCenter: parent.verticalCenter
                                width: parent.width - 16
                                Text { width: parent.width; elide: Text.ElideRight; text: modelData.name; color: Theme.p.text; font.family: Theme.uiFont; font.pixelSize: Theme.font.sm; font.weight: Font.DemiBold }
                                Text { text: modelData.score + " · " + modelData.spent; color: Theme.p.text_soft; font.family: Theme.uiFont; font.pixelSize: Theme.font.xs }
                            }
                        }
                    }
                }
                Repeater {
                    model: Proving.exam.rows || []
                    delegate: Row {
                        required property var modelData
                        spacing: Theme.gap.xxs
                        Rectangle {
                            width: 190
                            height: 44
                            radius: Theme.radius.sm
                            color: Theme.p.card
                            Text { x: 8; width: parent.width - 16; anchors.verticalCenter: parent.verticalCenter; elide: Text.ElideRight; text: modelData.title; color: Theme.p.text; font.family: Theme.uiFont; font.pixelSize: Theme.font.sm }
                        }
                        Repeater {
                            model: modelData.cells
                            delegate: AbstractButton {
                                id: box
                                required property var modelData
                                width: 170
                                height: 44
                                hoverEnabled: true
                                enabled: modelData.conversation !== ""
                                onClicked: { sheet.close(); Proving.openRun(modelData.conversation) }
                                background: Rectangle {
                                    radius: Theme.radius.sm
                                    color: box.hovered ? Theme.p.item_hover : Theme.p.card
                                    border.color: box.modelData.status === "passed" ? Theme.p.ok
                                                  : box.modelData.status === "failed" ? Theme.p.warn : Theme.p.hairline
                                }
                                contentItem: Row {
                                    leftPadding: 8
                                    spacing: Theme.gap.sm
                                    Text {
                                        text: box.modelData.mark
                                        anchors.verticalCenter: parent.verticalCenter
                                        color: box.modelData.status === "passed" ? Theme.p.ok : Theme.p.warn
                                        font.family: Theme.uiFont
                                        font.pixelSize: Theme.font.lg
                                    }
                                    Text {
                                        width: 136
                                        anchors.verticalCenter: parent.verticalCenter
                                        wrapMode: Text.Wrap
                                        maximumLineCount: 2
                                        elide: Text.ElideRight
                                        text: box.modelData.text
                                        color: Theme.p.text_soft
                                        font.family: Theme.uiFont
                                        font.pixelSize: Theme.font.xs
                                    }
                                }
                                ToolTip.visible: hovered && box.modelData.why !== ""
                                ToolTip.delay: 300
                                ToolTip.text: qsTr("%1\nЩелчок — ход работы").arg(box.modelData.why)
                            }
                        }
                    }
                }
            }
        }
        // why a run did not pass, without hovering a cell; a line opens that run's chat
        Repeater {
            model: Proving.exam.fails || []
            delegate: AbstractButton {
                id: fail
                required property var modelData
                width: parent.width
                implicitHeight: failText.implicitHeight + 6
                hoverEnabled: true
                enabled: modelData.conversation !== ""
                onClicked: { sheet.close(); Proving.openRun(modelData.conversation) }
                contentItem: Text {
                    id: failText
                    wrapMode: Text.Wrap
                    textFormat: Text.PlainText
                    text: "✗ " + fail.modelData.text + " — " + fail.modelData.why
                    color: fail.hovered ? Theme.p.text : Theme.p.text_soft
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                }
            }
        }
        // the exams made, one of them shown: rows of a card, the shown one marked - each was a button, the shown one
        // a main one (a second main button in the window)
        SettingCard {
            visible: Proving.exams.length > 1
            title: qsTr("Все экзамены")
            Repeater {
                model: Proving.exams.length > 1 ? Proving.exams : []
                delegate: AbstractButton {
                    id: pastExam
                    required property var modelData
                    width: parent ? parent.width : 400
                    implicitHeight: 40
                    padding: 0
                    hoverEnabled: true
                    text: modelData.name
                    onClicked: Proving.showExam(modelData.id)
                    Accessible.checkable: true
                    Accessible.checked: modelData.selected
                    background: Item {
                        Hairline { row: pastExam }
                        Rectangle {
                            anchors.fill: parent
                            anchors.margins: Theme.gap.xs
                            radius: Theme.radius.md
                            color: pastExam.hovered ? Theme.p.item_hover : "transparent"
                        }
                    }
                    contentItem: Item {
                        Icon {
                            x: 16
                            anchors.verticalCenter: parent.verticalCenter
                            visible: pastExam.modelData.selected
                            name: "check"
                            size: 14
                            tint: Theme.p.accent
                        }
                        Text {
                            x: 40
                            width: parent.width - 56
                            anchors.verticalCenter: parent.verticalCenter
                            elide: Text.ElideRight
                            text: pastExam.modelData.name
                            color: pastExam.modelData.selected ? Theme.p.text : Theme.p.text_soft
                            font.family: Theme.uiFont
                            font.pixelSize: Theme.font.md
                        }
                    }
                }
            }
        }
        PlainButton {
            visible: Proving.exam.status !== "running"
            kind: "danger"
            iconName: "trash"
            text: qsTr("Удалить этот экзамен")
            onClicked: Proving.deleteExam()
        }
    }

    Connections {
        target: Proving
        function onOpenRequested() { sheet.open() }
        function onExamShown() { Qt.callLater(() => sheet.reveal(examTable)) }
    }
}
