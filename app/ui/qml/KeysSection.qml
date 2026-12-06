import QtQuick
import QtQuick.Controls.Basic

// The user's own API keys for the agent's web requests (9.4b), in Connections: each tied to its site and header. The
// hub adds a key to the requests to its site only; the model never sees it.
Column {
    id: section
    objectName: "keysSection"
    spacing: Theme.gap.md
    readonly property bool unlocked: Services.state === "open"

    function clear() { value.text = "" }  // the sheet closed: a key typed and not saved goes (Н33)

    component Note: Text {
        width: parent.width
        wrapMode: Text.Wrap
        color: Theme.p.muted
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.sm
    }

    Rectangle { width: parent.width; height: 1; color: Theme.p.hairline }
    SectionTitle { text: qsTr("Ключи API для агента") }
    Note {
        text: qsTr("Для сервисов, к которым агент обращается сам (погода, задачи, CRM): ключ уходит только на свой сайт в указанном заголовке, модель его не видит, а сайт, который вернул бы ключ в ответе, его не покажет.")
    }
    Repeater {
        model: AgentKeys.items
        delegate: Row {
            required property var modelData
            width: section.width
            spacing: Theme.gap.md
            Rectangle {
                width: 7; height: 7; radius: height / 2
                color: modelData.set ? Theme.p.ok : Theme.p.faint
                anchors.verticalCenter: parent.verticalCenter
            }
            Text {
                width: parent.width - 120
                elide: Text.ElideRight
                text: modelData.name + " · " + modelData.host + " · " + modelData.note
                color: Theme.p.text_soft
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.md
                anchors.verticalCenter: parent.verticalCenter
            }
            PlainButton {
                visible: section.unlocked
                kind: "danger"
                iconName: "trash"
                text: qsTr("Удалить")
                onClicked: AgentKeys.remove(modelData.name)
            }
        }
    }
    Flow {
        visible: section.unlocked
        width: parent.width
        spacing: Theme.gap.sm
        Field { id: name; objectName: "keyName"; width: 120; placeholderText: qsTr("Имя: weather") }
        Field { id: host; objectName: "keyHost"; width: 200; placeholderText: qsTr("Сайт: api.weather.example") }
        Field { id: header; width: 130; placeholderText: "Authorization" }
        Field { id: prefix; width: 80; text: "Bearer " }
        Field { id: value; objectName: "keyValue"; width: 220; echoMode: TextInput.Password; placeholderText: qsTr("Ключ") }
        PlainButton {
            objectName: "keySave"
            kind: "primary"
            text: qsTr("Сохранить ключ")
            enabled: name.text.trim() !== "" && host.text.trim() !== ""
            onClicked: AgentKeys.save(name.text, host.text, header.text, prefix.text, value.text)
        }
    }
    // the key's field empties when the hub has it: a refused save keeps the key typed (Н34)
    Connections { target: AgentKeys; function onSaved() { value.text = "" } }
    Text {
        visible: AgentKeys.error !== ""
        width: parent.width
        wrapMode: Text.Wrap
        text: AgentKeys.error
        color: Theme.p.error
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.sm
    }
}
