import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// (90.5) «Персонажи» (app/ui/personas_view.py): characters with a portrait, a nature, a greeting, a voice and a memory
// of their own; a card of the common format shown whole before it is kept; «Поговорить» - a new chat with one.
WindowSheet {
    id: sheet
    objectName: "personaSheet"
    title: qsTr("Персонажи")
    iconName: "agent"
    wide: true
    property string editing: ""  // the persona being changed; "" - a new one
    property string removing: ""  // the persona asked to be deleted: and its memory?
    onAboutToShow: Personas.load()

    function edit(p) {
        sheet.editing = p ? p.id : ""
        personaName.text = p ? p.name : ""
        personaNature.text = p ? p.nature : ""
        personaGreeting.text = p ? p.greeting : ""
        rememberTick.checked = p ? p.remember : true
    }

    SettingCard {
        objectName: "personaForm"
        title: sheet.editing ? qsTr("Изменить персонажа") : qsTr("Новый персонаж")
        SettingRow {
            below: true
            hint: Personas.cloudNote
            Column {
                width: parent.width
                spacing: Theme.gap.sm
                Field { id: personaName; objectName: "personaName"; width: Math.min(parent.width, 320); placeholderText: qsTr("Имя") }
                TextArea {
                    id: personaNature
                    objectName: "personaNature"
                    width: parent.width
                    height: 90
                    wrapMode: TextEdit.Wrap
                    placeholderText: qsTr("Характер")
                    // the app's field (Field.qml), in lines: a bare TextArea had no ground and no line - the sheet's
                    // biggest field stood as empty space, its word «Характер» nearly unseen (Д16.5)
                    padding: 10
                    color: Theme.p.text
                    placeholderTextColor: Theme.p.faint
                    selectionColor: Theme.p.selection
                    selectedTextColor: Theme.p.text
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                    background: Rectangle {
                        radius: Theme.radius.md
                        color: Theme.p.card
                        border.color: personaNature.activeFocus ? Theme.p.accent : Theme.p.hairline_strong
                    }
                }
                Field { id: personaGreeting; objectName: "personaGreeting"; width: parent.width; placeholderText: qsTr("Приветствие") }
                Tick {
                    id: rememberTick
                    width: parent.width
                    checked: true
                    text: qsTr("Помнить наши разговоры")
                    onSwitched: checked = !checked
                }
                Flow {
                    width: parent.width
                    spacing: Theme.gap.sm
                    PlainButton {
                        objectName: "personaSave"
                        kind: "primary"
                        text: qsTr("Сохранить персонажа")
                        enabled: personaName.text.trim() !== ""
                        onClicked: {
                            Personas.save(sheet.editing, personaName.text, personaNature.text, personaGreeting.text,
                                          rememberTick.checked)
                            sheet.edit(null)
                        }
                    }
                    PlainButton { text: qsTr("Загрузить карточку…"); onClicked: cardDialog.open() }
                }
            }
        }
    }

    SettingCard {  // (90.6) a card loaded: shown whole before it is kept
        objectName: "personaCard"
        title: qsTr("Карточка: %1").arg(Personas.card.name || "")
        visible: !!Personas.card.name
        Text {
            x: 16
            width: parent ? parent.width - 32 : 400
            wrapMode: Text.Wrap
            textFormat: Text.PlainText
            text: (Personas.card.nature || "") + "\n\n" + qsTr("Приветствие") + ": " + (Personas.card.greeting || "")
            color: Theme.p.text
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
        }
        Repeater {
            model: Personas.card.warnings || []
            delegate: Text {
                required property var modelData
                x: 16
                text: "⚠ " + modelData
                color: Theme.p.warn
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.sm
            }
        }
        Row {
            x: 16
            spacing: Theme.gap.md
            PlainButton { objectName: "personaCardKeep"; kind: "primary"; text: qsTr("Сохранить персонажа"); onClicked: Personas.keepCard() }
            PlainButton { text: qsTr("Отмена"); onClicked: Personas.dropCard() }
        }
    }

    SettingCard {  // deleting asks about its memory: gone with it, or kept as the person's own
        objectName: "personaRemove"
        visible: sheet.removing !== ""
        title: qsTr("Удалить и память персонажа?")
        Flow {
            x: 16
            width: parent ? parent.width - 32 : 400
            spacing: Theme.gap.md
            PlainButton {
                text: qsTr("Удалить с памятью")
                onClicked: { Personas.remove(sheet.removing, true); sheet.removing = "" }
            }
            PlainButton {
                text: qsTr("Удалить, память оставить")
                onClicked: { Personas.remove(sheet.removing, false); sheet.removing = "" }
            }
            PlainButton { text: qsTr("Отмена"); onClicked: sheet.removing = "" }
        }
    }
    SettingCard {
        objectName: "personaList"
        title: qsTr("Персонажи")
        visible: Personas.items.length > 0
        Repeater {
            model: Personas.items
            delegate: Row {
                id: row
                required property var modelData
                x: 16
                spacing: Theme.gap.md
                Image {
                    width: 36
                    height: 36
                    visible: !!row.modelData.portraitUrl
                    source: row.modelData.portraitUrl || ""
                    fillMode: Image.PreserveAspectCrop
                    cache: false
                }
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: row.modelData.name
                    color: Theme.p.text
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                }
                PlainButton { objectName: "personaTalk_" + row.modelData.id; text: qsTr("Поговорить"); onClicked: { Personas.talk(row.modelData.id); sheet.close() } }
                PlainButton { text: qsTr("Изменить"); onClicked: sheet.edit(row.modelData) }
                PlainButton { text: qsTr("Портрет…"); onClicked: { portraitDialog.target = row.modelData.id; portraitDialog.open() } }
                PlainButton { text: qsTr("Удалить"); onClicked: sheet.removing = row.modelData.id }
            }
        }
    }

    FileDialog {
        id: cardDialog
        title: qsTr("Карточка персонажа")
        nameFilters: [qsTr("Карточки (*.png *.json)")]
        onAccepted: Personas.loadCard(selectedFile.toString())
    }
    FileDialog {
        id: portraitDialog
        property string target: ""
        title: qsTr("Портрет")
        nameFilters: [qsTr("Картинки (*.png *.jpg *.jpeg)")]
        onAccepted: Personas.setPortrait(target, selectedFile.toString())
    }
}
