import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// The agent's memory (D40, Q24): the facts the hub keeps for good - where each came from and when, personal or not,
// allowed for a cloud model or not - corrected or deleted here; and the skills, plans of finished tasks kept for
// similar goals. Everything stays on this computer. Rows and cards as the settings (Design.md, Д3.7, З39): what the
// memory is - one line and «Подробнее» (a grey paragraph of two lines); a fact to keep - a field with its name over it;
// the facts and the skills - rows of a card each.
WindowSheet {  // a window in the middle (Д3.4)
    id: sheet
    objectName: "memorySheet"
    title: qsTr("Память агента")
    iconName: "layers"
    wide: true
    onAboutToShow: Memory.load()

    component Toggle: AbstractButton {
        id: toggle
        property bool on: false
        property bool warn: false  // on, it says so in the colour of a warning: a personal fact (it was the card's edge)
        implicitHeight: 24
        implicitWidth: label.implicitWidth + 26
        hoverEnabled: true
        background: Rectangle { radius: Theme.radius.md; color: toggle.on ? Theme.p.item_selected : (toggle.hovered ? Theme.p.item_hover : "transparent")
                                border.color: toggle.on ? (toggle.warn ? Theme.p.warn : Theme.p.accent) : Theme.p.hairline }
        contentItem: Text {
            id: label
            text: toggle.text
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
            color: toggle.on ? Theme.p.text : Theme.p.muted
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
        }
    }
    // the hairline over a row of a card but its first (SettingRow's)
    component Hairline: Rectangle {
        visible: !!parent && parent.y > 0
        x: 16
        width: parent ? parent.width - 32 : 0
        height: 1
        color: Theme.p.hairline
    }
    // a card's row that only says something: the empty list
    component Said: Item {
        property alias text: note.text
        width: parent ? parent.width : 400
        height: Math.max(48, note.height + 24)
        Hairline {}
        FoldNote { id: note; x: 16; y: Math.round((parent.height - height) / 2); width: parent.width - 32; color: Theme.p.muted; pixelSize: Theme.font.md }
    }

    FoldNote {
        objectName: "memoryAbout"
        color: Theme.p.muted
        text: qsTr("Агент запоминает факты сам; каждый виден здесь — исправьте или удалите, если неверно. Личные данные (контакты, адреса, телефоны) он сохраняет только с вашего разрешения и никогда не отдаёт облачной модели. Всё хранится на этом компьютере.")
    }
    Field {  // a search: its mark says so when it holds words
        objectName: "memorySearch"
        width: parent.width
        leftPadding: 34
        placeholderText: qsTr("Найти в памяти")
        onTextEdited: Memory.search(text)
        Icon { x: 12; anchors.verticalCenter: parent.verticalCenter; name: "search"; size: 15; tint: Theme.p.muted }
    }

    // ---------- the facts ----------
    SettingCard {
        objectName: "memoryFacts"
        title: qsTr("Факты")
        SettingRow {
            title: qsTr("Записать самому")  // «самим» read oddly; the goal sheet says «Заполнить самому» (Д16.3)
            hint: Qt.platform.os === "osx" ? qsTr("Например, «отчёты — в папку ~/Отчёты»") : qsTr("Например, «отчёты — в папку D:\\Отчёты»")
            below: true
            Item {
                width: parent.width
                height: newFact.height
                Field {
                    id: newFact
                    objectName: "memoryNewFact"
                    width: parent.width - addButton.width - Theme.gap.md
                    placeholderText: qsTr("Что запомнить — Enter")
                    onAccepted: if (addButton.enabled) addButton.clicked()
                    // (step О9) emptied once the hub has kept what it held - a refused fact keeps its words
                    Connections {
                        target: Memory
                        function onFactKept(fact) {
                            if (newFact.text.trim() === fact)
                                newFact.text = ""
                        }
                    }
                }
                PlainButton {
                    id: addButton
                    objectName: "memoryAdd"
                    anchors.right: parent.right
                    enabled: newFact.text.trim() !== ""
                    iconName: "plus"
                    text: qsTr("Запомнить")
                    onClicked: Memory.addFact(newFact.text, "", false)
                }
            }
        }
        Said {
            visible: Memory.facts.length === 0
            text: Memory.query ? qsTr("Ничего не найдено.") : qsTr("Пока ничего не запомнено.")
        }
        Repeater {
            model: Memory.facts
            delegate: Item {
                id: factRow
                required property var modelData
                property bool editing: false
                width: parent ? parent.width : 400
                height: factBody.height + 24
                Hairline {}
                Column {
                    id: factBody
                    x: 16
                    y: 12
                    width: parent.width - 40 - trash.width
                    spacing: Theme.gap.sm
                    Text {
                        visible: !factRow.editing
                        width: parent.width
                        wrapMode: Text.Wrap
                        text: factRow.modelData.text
                        color: Theme.p.text
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.md
                        TapHandler { onDoubleTapped: { factEdit.text = factRow.modelData.text; factRow.editing = true } }
                    }
                    Field {
                        id: factEdit
                        visible: factRow.editing
                        width: parent.width
                        onAccepted: { Memory.saveFact(factRow.modelData.id, text); factRow.editing = false }
                        onEditingFinished: factRow.editing = false
                    }
                    Row {
                        spacing: Theme.gap.sm
                        Text {
                            width: Math.max(0, Math.min(implicitWidth, 260))
                            elide: Text.ElideRight
                            text: factRow.modelData.meta
                            color: Theme.p.faint
                            font.family: Theme.uiFont
                            font.pixelSize: Theme.font.xs
                            anchors.verticalCenter: parent.verticalCenter
                        }
                        Toggle {
                            text: qsTr("личное")
                            on: factRow.modelData.personal
                            warn: true
                            onClicked: Memory.setFlag(factRow.modelData.id, "personal", !on)
                        }
                        Toggle {
                            visible: !factRow.modelData.personal
                            text: qsTr("облачной модели можно")
                            on: factRow.modelData.cloudOk
                            onClicked: Memory.setFlag(factRow.modelData.id, "cloud_ok", !on)
                        }
                        Toggle {
                            text: qsTr("изменить")
                            onClicked: { factEdit.text = factRow.modelData.text; factRow.editing = true; factEdit.forceActiveFocus() }
                        }
                    }
                }
                IconButton {
                    id: trash
                    anchors.right: parent.right
                    anchors.rightMargin: 10
                    y: 8
                    iconName: "trash"
                    tip: qsTr("Забыть")
                    onClicked: Memory.deleteFact(factRow.modelData.id)
                }
            }
        }
    }

    // ---------- the skills ----------
    SettingCard {
        objectName: "memorySkills"
        title: qsTr("Навыки")
        Said {
            visible: Memory.skills.length === 0
            text: qsTr("Пока нет. Когда задача агента достигнет цели, в её отчёте будет «Сохранить как навык»: похожая цель получит этот план подсказкой.")
        }
        Item {  // inside the card's edge, as its rows are: alone first in it, it stood on the card's top line (Д16.5)
            width: parent.width
            height: skillFromFolder.height + 20
            PlainButton {  // (75.2) a folder with SKILL.md: shown first, then installed
                id: skillFromFolder
                objectName: "skillFromFolder"
                x: 16
                y: 10
                iconName: "folder-plus"
                text: qsTr("Добавить навык из папки…")
                onClicked: skillFolder.open()
            }
        }
        Repeater {
            model: Memory.skills
            delegate: Item {
                id: skillRow
                required property var modelData
                width: parent ? parent.width : 400
                height: skillBody.height + 24
                Hairline {}
                Column {
                    id: skillBody
                    x: 16
                    y: 12
                    width: parent.width - 72
                    spacing: Theme.gap.xs
                    Text {
                        width: parent.width
                        wrapMode: Text.Wrap
                        text: skillRow.modelData.name
                        color: Theme.p.text
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.md
                        font.weight: Font.DemiBold
                    }
                    Text {
                        width: parent.width
                        wrapMode: Text.Wrap
                        text: skillRow.modelData.steps
                        color: Theme.p.text_soft
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.sm
                    }
                    Text {
                        width: parent.width
                        elide: Text.ElideRight
                        text: skillRow.modelData.meta
                        color: Theme.p.faint
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.xs
                    }
                }
                IconButton {
                    anchors.right: parent.right
                    anchors.rightMargin: 10
                    y: 8
                    iconName: "trash"
                    tip: qsTr("Удалить навык")
                    onClicked: Memory.deleteSkill(skillRow.modelData.id)
                }
                IconButton {  // (75.1) an outside skill turned off: no errand's task reads it
                    visible: skillRow.modelData.outside
                    anchors.right: parent.right
                    anchors.rightMargin: 40
                    y: 8
                    iconName: "power"
                    tint: skillRow.modelData.enabled ? Theme.p.ok : Theme.p.faint
                    tip: skillRow.modelData.enabled ? qsTr("Выключить навык") : qsTr("Включить навык")
                    onClicked: Memory.setSkillEnabled(skillRow.modelData.id, !skillRow.modelData.enabled)
                }
            }
        }
    }
    FolderDialog {
        id: skillFolder
        title: qsTr("Папка навыка — в ней файл SKILL.md")
        onAccepted: Memory.previewSkill(selectedFolder.toString())
    }
    SkillPreview {}
}
