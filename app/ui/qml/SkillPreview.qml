import QtQuick
import QtQuick.Controls.Basic

// (75.2) A skill's folder shown before it is installed (app/ui/memory_view.py, `Memory.preview`): its name and what it
// is for, every file, which of them are scripts - they never run by themselves -, the characters a person does not
// see; «Установить» copies it, nothing runs.
Popup {
    id: preview
    objectName: "skillPreview"
    readonly property var p: Memory.preview
    modal: true
    anchors.centerIn: Overlay.overlay
    width: Math.min(560, (parent ? parent.width : 600) - 48)
    height: Math.min(body.implicitHeight + 32, (parent ? parent.height : 600) - 48)
    padding: 16
    visible: !!Memory.preview.name
    onClosed: Memory.closePreview()
    background: Rectangle { radius: Theme.radius.lg; color: Theme.p.card; border.color: Theme.p.hairline }

    Flickable {
        anchors.fill: parent
        contentHeight: body.implicitHeight
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ThinScrollBar {}
        Column {
            id: body
            width: parent.width
            spacing: Theme.gap.md
            Text {
                width: parent.width
                wrapMode: Text.Wrap
                text: qsTr("Навык «%1»").arg(preview.p.named || "")
                color: Theme.p.text
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.lg
                font.weight: Font.DemiBold
            }
            Text {
                width: parent.width
                wrapMode: Text.Wrap
                text: preview.p.description || ""
                color: Theme.p.text_soft
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.md
            }
            Text {
                objectName: "skillPreviewScripts"
                visible: (preview.p.scripts || []).length > 0
                width: parent.width
                wrapMode: Text.Wrap
                text: qsTr("В этом навыке есть скрипты: они не запускаются сами. Агент может выполнить скрипт только через «run_python» — с показом кода и вашим разрешением. Скрипты: %1").arg((preview.p.scripts || []).join(", "))
                color: Theme.p.warn
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.sm
            }
            Text {
                objectName: "skillPreviewHidden"
                visible: (preview.p.hidden || []).length > 0
                width: parent.width
                wrapMode: Text.Wrap
                text: qsTr("В файлах есть невидимые знаки — текст может читаться не так, как выглядит: %1").arg((preview.p.hidden || []).map(h => h.path).join(", "))
                color: Theme.p.error
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.sm
            }
            Text {
                text: qsTr("Файлы")
                color: Theme.p.faint
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.xs
                font.weight: Font.DemiBold
            }
            Repeater {
                model: preview.p.files || []
                delegate: Text {
                    required property var modelData
                    width: body.width
                    elide: Text.ElideMiddle
                    text: modelData.path + (modelData.script ? " · " + qsTr("скрипт") : "")
                    color: modelData.script ? Theme.p.warn : Theme.p.text_soft
                    font.family: Theme.monoFont
                    font.pixelSize: Theme.font.sm
                }
            }
            Text {
                text: qsTr("Указания")
                color: Theme.p.faint
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.xs
                font.weight: Font.DemiBold
            }
            Text {
                width: parent.width
                wrapMode: Text.Wrap
                text: preview.p.instructions || ""
                textFormat: Text.PlainText
                maximumLineCount: 40
                elide: Text.ElideRight
                color: Theme.p.text_soft
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.sm
            }
            Row {
                spacing: Theme.gap.md
                PlainButton {
                    objectName: "skillInstall"
                    kind: "primary"
                    iconName: "check"
                    text: qsTr("Установить")
                    onClicked: Memory.installSkill()
                }
                PlainButton { text: qsTr("Отмена"); onClicked: preview.close() }
            }
        }
    }
}
