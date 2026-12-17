import QtQuick
import QtQuick.Controls.Basic

// (76.9) The catalog of connections (app/ui/connectors_view.py): a card each - what it is, its version and licence,
// what it needs; «Подключить» (the calendar with its private link, «Git» with its folder), «Отключить»; a personal
// one kept from cloud models; an outside server's writing turned on.
Column {
    id: catalog
    objectName: "connectorCards"
    spacing: Theme.gap.sm

    Text {
        visible: Connectors.note !== ""
        width: parent.width
        wrapMode: Text.Wrap
        text: Connectors.note
        color: Connectors.noteOk ? Theme.p.ok : Theme.p.error
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.sm
    }
    Repeater {
        model: Connectors.items
        delegate: Rectangle {
            id: entry
            required property var modelData
            objectName: "connector_" + modelData.id
            width: catalog.width
            height: body.implicitHeight + 20
            radius: Theme.radius.md
            color: "transparent"
            border.color: Theme.p.hairline
            enabled: Connectors.busy === "" || Connectors.busy === modelData.id
            Column {
                id: body
                x: 10
                y: 10
                width: parent.width - 20
                spacing: Theme.gap.xs
                Row {
                    spacing: Theme.gap.sm
                    Rectangle {
                        width: 7
                        height: 7
                        radius: height / 2
                        anchors.verticalCenter: parent.verticalCenter
                        color: entry.modelData.connected ? Theme.p.ok : Theme.p.faint
                    }
                    Text {
                        text: entry.modelData.name
                        color: Theme.p.text
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.md
                        font.weight: Font.DemiBold
                    }
                    Text {
                        text: entry.modelData.stateText
                        anchors.verticalCenter: parent.verticalCenter
                        color: entry.modelData.connected ? Theme.p.ok : (entry.modelData.ready ? Theme.p.muted : Theme.p.warn)
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.sm
                    }
                }
                Text {
                    width: parent.width
                    wrapMode: Text.Wrap
                    text: entry.modelData.about
                    color: Theme.p.text_soft
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                }
                Text {
                    visible: entry.modelData.meta !== ""
                    text: entry.modelData.meta
                    color: Theme.p.faint
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.xs
                }
                Text {  // an outside server's command, whole: what will run on this computer
                    visible: entry.modelData.outside
                    width: parent.width
                    wrapMode: Text.WrapAnywhere
                    text: entry.modelData.command
                    color: Theme.p.muted
                    font.family: Theme.monoFont
                    font.pixelSize: Theme.font.xs
                }
                Field {
                    id: value
                    objectName: "connectorValue_" + entry.modelData.id
                    visible: !entry.modelData.connected && (entry.modelData.needsLink || entry.modelData.needsFolder)
                    width: parent.width
                    placeholderText: entry.modelData.needsLink ? qsTr("Закрытая ссылка календаря (iCal)")
                                                               : qsTr("Папка репозитория Git")
                }
                Row {
                    spacing: Theme.gap.md
                    PlainButton {
                        objectName: "connectorConnect_" + entry.modelData.id
                        visible: !entry.modelData.connected && (entry.modelData.kind === "mcp" || entry.modelData.needsLink)
                        enabled: entry.modelData.ready || entry.modelData.needsLink
                        kind: "primary"
                        busy: Connectors.busy === entry.modelData.id  // the wait's dots by its word (Д10.3)
                        text: Connectors.busy === entry.modelData.id ? qsTr("Подключаю…") : qsTr("Подключить")
                        onClicked: Connectors.connect(entry.modelData.id, entry.modelData.needsLink ? value.text : "",
                                                      entry.modelData.needsFolder ? value.text : "")
                    }
                    PlainButton {
                        objectName: "connectorDisconnect_" + entry.modelData.id
                        visible: entry.modelData.connected && (entry.modelData.kind === "mcp" || entry.modelData.needsLink)
                        text: qsTr("Отключить")
                        onClicked: Connectors.disconnect(entry.modelData.id)
                    }
                }
                Row {  // (78.3) the agent's browser's own profile: the person signs in, or it is cleared
                    visible: entry.modelData.id === "browser" && entry.modelData.connected
                    spacing: Theme.gap.md
                    PlainButton {
                        objectName: "browserLogin"
                        text: qsTr("Войти самому")
                        onClicked: Connectors.loginBrowser()
                    }
                    PlainButton {
                        objectName: "browserClear"
                        text: qsTr("Очистить профиль")
                        onClicked: Connectors.clearBrowser()
                    }
                }
                Text {
                    visible: entry.modelData.id === "browser"
                    width: parent.width
                    wrapMode: Text.Wrap
                    text: qsTr("Оплату и пароли вводите сами: агент такие поля не заполняет")
                    color: Theme.p.faint
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.xs
                }
                OnOff {
                    objectName: "connectorCloud_" + entry.modelData.id
                    visible: entry.modelData.personal && entry.modelData.connected
                    text: qsTr("Не отдавать облачным моделям")
                    checked: !entry.modelData.cloud
                    onSwitched: (on) => Connectors.setCloud(entry.modelData.id, !on)
                }
                OnOff {
                    objectName: "connectorWriting_" + entry.modelData.id
                    visible: entry.modelData.outside && entry.modelData.connected
                    text: qsTr("Разрешить запись")
                    checked: !!entry.modelData.writing
                    onSwitched: (on) => Connectors.setWriting(entry.modelData.id, on)
                }
            }
        }
    }
}
