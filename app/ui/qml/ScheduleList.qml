import QtQuick
import QtQuick.Controls.Basic

// The schedules in the Agent mode's sidebar (9.7): what starts when, the next start in words; run now, on / off,
// remove.
Column {
    id: list
    objectName: "scheduleList"
    spacing: Theme.gap.xxs
    visible: Schedules.items.length > 0

    Text {
        leftPadding: 8
        text: qsTr("Дела")
        color: Theme.p.faint
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.xs
        font.weight: Font.DemiBold
    }
    Repeater {
        model: Schedules.items
        delegate: Item {
            id: row
            required property var modelData
            width: list.width
            implicitHeight: texts.implicitHeight + 12
            HoverHandler { id: hover }
            Rectangle {
                anchors.fill: parent
                radius: Theme.radius.md
                color: hover.hovered ? Theme.p.item_hover : "transparent"
            }
            Column {
                id: texts
                x: 8
                y: 6
                width: parent.width - buttons.width - 20
                Text {
                    width: parent.width
                    elide: Text.ElideRight
                    text: row.modelData.title
                    color: row.modelData.enabled ? Theme.p.text : Theme.p.faint
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                }
                Text {
                    width: parent.width
                    elide: Text.ElideRight
                    text: row.modelData.trigger + " · " + row.modelData.when
                          + (row.modelData.computer ? qsTr(" · с компьютером") : "")
                    color: row.modelData.error !== "" ? Theme.p.error : Theme.p.faint
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.xs
                }
            }
            Row {
                id: buttons
                anchors.right: parent.right
                anchors.rightMargin: 4
                anchors.verticalCenter: parent.verticalCenter
                visible: hover.hovered
                spacing: Theme.gap.xxs
                IconButton {  // (75.4) the errand's blanks: «папка», «тема»...
                    objectName: "errandEdit_" + row.modelData.id
                    visible: row.modelData.params.length > 0
                    iconName: "edit"
                    tip: qsTr("Заполнить дело")
                    onClicked: { blanks.errand = row.modelData; blanks.open() }
                }
                IconButton {
                    objectName: "scheduleRun_" + row.modelData.id
                    iconName: "bolt"
                    tip: qsTr("Запустить сейчас")
                    onClicked: Schedules.runNow(row.modelData.id)
                }
                IconButton {
                    iconName: "power"
                    tip: row.modelData.enabled ? qsTr("Выключить") : qsTr("Включить")
                    onClicked: Schedules.setEnabled(row.modelData.id, !row.modelData.enabled)
                }
                IconButton {
                    iconName: "trash"
                    tip: qsTr("Удалить")
                    onClicked: Schedules.remove(row.modelData.id)
                }
            }
        }
    }
    Popup {  // (75.4) an errand's blanks filled; all of them filled - it is turned on
        id: blanks
        objectName: "errandBlanks"
        property var errand: ({ id: "", title: "", params: [] })
        property var values: ({})
        modal: true
        parent: Overlay.overlay
        anchors.centerIn: parent
        width: 360
        padding: 16
        onOpened: {
            const filled = {}
            for (const p of blanks.errand.params) filled[p.name] = p.value
            blanks.values = filled
        }
        background: Rectangle { radius: Theme.radius.lg; color: Theme.p.card; border.color: Theme.p.hairline }
        Column {
            width: parent.width
            spacing: Theme.gap.md
            Text {
                width: parent.width
                wrapMode: Text.Wrap
                text: blanks.errand.title
                color: Theme.p.text
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.md
                font.weight: Font.DemiBold
            }
            Repeater {
                model: blanks.errand.params
                delegate: Field {
                    required property var modelData
                    width: parent.width
                    placeholderText: modelData.label
                    text: modelData.value
                    onTextChanged: blanks.values[modelData.name] = text
                }
            }
            PlainButton {
                objectName: "errandSave"
                kind: "primary"
                text: qsTr("Сохранить")
                onClicked: { Schedules.setParams(blanks.errand.id, blanks.values); blanks.close() }
            }
        }
    }
}
