import QtQuick
import QtQuick.Controls.Basic

// «Загрузка настроек» (D46, step 13.10): what a settings file would do, part by part, before anything is written.
// A part can be left out; the parts behind the connections' password ask for it here; loading never removes. In rows
// and cards (Design.md, Д2.8): a part is a card - its row with a switch, what it would change listed under it.
SettingsPage {  // a page of the settings window, an arrow back to its section (Д2.4)
    id: sheet
    objectName: "transferSheet"
    title: qsTr("Загрузка настроек")
    iconName: "download"
    onClosed: Transfer.close()

    Connections {
        target: Transfer
        function onFinished() { sheet.backTo.open() }  // back to «Перенос»
    }

    function tone(t) {
        return t === "ok" ? Theme.p.ok : t === "accent" ? Theme.p.accent : t === "warn" ? Theme.p.warn : Theme.p.faint
    }

    // one line of what a part would do: not a setting of its own - the part's row above it is
    component Change: Column {
        id: change
        property var line
        x: 16
        width: parent ? parent.width - 32 : 400
        topPadding: Theme.gap.xxs
        bottomPadding: Theme.gap.xxs
        spacing: Theme.gap.hair
        Text {
            width: parent.width
            wrapMode: Text.WrapAnywhere
            textFormat: Text.PlainText
            text: change.line.what + " — " + change.line.actionText
                  + (change.line.detail ? ": " + change.line.detail : "")
            color: sheet.tone(change.line.tone)
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
        }
        Text {
            visible: change.line.warn !== ""
            width: parent.width
            wrapMode: Text.Wrap
            textFormat: Text.PlainText
            text: "⚠ " + change.line.warn
            color: Theme.p.warn
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
        }
    }

    FoldNote {
        width: parent.width
        text: (Transfer.exportedAt ? qsTr("Файл %1, сохранён %2.").arg(Transfer.fileName).arg(Transfer.exportedAt)
                                   : qsTr("Файл %1.").arg(Transfer.fileName))
              + " " + qsTr("Ниже — что изменится, если загрузить. Загрузка только добавляет и меняет, ничего не удаляет; MCP-серверы и расписания приходят выключенными. Ключей и паролей в файле нет — их вписывают заново.")
        color: Theme.p.text_soft
        pixelSize: Theme.font.md
    }
    Column {  // (80.2) a pack: its name and version, what this computer lacks, from whose hands
        objectName: "transferPack"
        visible: !!Transfer.pack.name
        width: parent.width
        spacing: Theme.gap.xxs
        Text {
            width: parent.width
            wrapMode: Text.Wrap
            text: qsTr("Пакет «%1», версия %2").arg(Transfer.pack.name || "").arg(Transfer.pack.version || "")
            color: Theme.p.text
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.md
            font.weight: Font.DemiBold
        }
        Text {
            visible: !!Transfer.pack.connectorsText
            width: parent.width
            wrapMode: Text.Wrap
            text: qsTr("Нужны подключения: %1").arg(Transfer.pack.connectorsText || "")
            color: Theme.p.warn
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
        }
        Text {
            visible: !!Transfer.pack.modelsText
            width: parent.width
            wrapMode: Text.Wrap
            text: qsTr("Нужны модели: %1").arg(Transfer.pack.modelsText || "")
            color: Theme.p.warn
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
        }
        Text {
            visible: !!Transfer.pack.foreign
            width: parent.width
            wrapMode: Text.Wrap
            text: qsTr("Пакет из чужих рук ставьте как программу: посмотрите, что в нём. Всё придёт выключенным, навыки — чужими.")
            color: Theme.p.warn
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
        }
    }
    Text {
        objectName: "transferError"
        visible: Transfer.error !== ""
        width: parent.width
        wrapMode: Text.Wrap
        text: Transfer.error
        color: Theme.p.error
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.md
    }
    Text {
        visible: Transfer.busy
        text: qsTr("Смотрю, что изменится…")
        leftPadding: transferDots.room
        WaitDots { id: transferDots; kind: "wave"; size: "md" }
        color: Theme.p.muted
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.md
    }

    Repeater {
        model: Transfer.parts
        delegate: SettingCard {
            id: part
            required property var modelData
            SettingRow {
                title: part.modelData.title
                hint: part.modelData.locked ? qsTr("Эта часть — за паролем подключений: без него она не загрузится.")
                                            : part.modelData.counts
                warn: part.modelData.locked
                more: part.modelData.locked ? part.modelData.counts : ""
                OnOff {
                    objectName: "part_" + part.modelData.id
                    Accessible.name: part.modelData.title
                    checked: part.modelData.chosen
                    enabled: !Transfer.busy
                    onSwitched: Transfer.toggle(part.modelData.id)
                }
            }
            Repeater {
                model: part.modelData.items
                delegate: Change {
                    required property var modelData
                    line: modelData
                }
            }
            Item { visible: part.modelData.items.length > 0; width: 1; height: Theme.gap.md }
        }
    }

    SettingCard {
        visible: Transfer.needsPassword
        SettingRow {
            title: qsTr("Пароль подключений")
            hint: qsTr("Откроет части за паролем")
            Row {
                spacing: Theme.gap.md
                Field {
                    id: password
                    objectName: "transferPassword"
                    width: 200
                    echoMode: TextInput.Password
                    placeholderText: qsTr("Пароль подключений")
                    onAccepted: { Transfer.unlock(text); text = "" }
                }
                PlainButton {
                    iconName: "key"
                    text: qsTr("Открыть")
                    enabled: !Transfer.busy
                    anchors.verticalCenter: parent.verticalCenter
                    onClicked: { Transfer.unlock(password.text); password.text = "" }
                }
            }
        }
    }

    // one main button on the page
    Row {
        x: parent.width - width
        spacing: Theme.gap.md
        PlainButton {
            text: qsTr("Отмена")
            onClicked: sheet.backTo.open()
        }
        PlainButton {
            objectName: "transferApply"
            kind: "primary"
            iconName: "download"
            text: qsTr("Загрузить выбранное")
            enabled: !Transfer.busy && Transfer.parts.some(p => p.chosen)
            onClicked: Transfer.apply()
        }
    }
}
