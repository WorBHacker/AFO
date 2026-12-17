import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// (84.5) «База знаний» (app/ui/knowledge_view.py): the person's folders of documents, read page by page and watched;
// for each - how far it is read, «Можно облачным моделям», «Пауза», «Перечитать», «Убрать», «Спросить по папке» (a new
// chat: the knowledge base's tools come only to a new one).
WindowSheet {
    id: sheet
    objectName: "knowledgeSheet"
    title: qsTr("База знаний")
    iconName: "folder"
    onAboutToShow: Knowledge.load()

    FoldNote {
        text: qsTr("Папка документов, которую модель читает по страницам: PDF, Word, PowerPoint, Excel и тексты. Ответ называет файл и страницу — щелчок по ссылке открывает её. Новые и изменённые файлы подхватываются сами. Облачным моделям папка закрыта, пока вы не разрешите.")
        color: Theme.p.muted
    }
    PlainButton {
        objectName: "knowledgeAdd"
        kind: Knowledge.folders.length === 0 ? "primary" : "plain"
        iconName: "folder-plus"
        text: qsTr("Подключить папку")
        onClicked: folderDialog.open()
    }

    SettingCard {
        objectName: "knowledgeFolders"
        title: qsTr("Папки")
        visible: Knowledge.folders.length > 0
        Repeater {
            model: Knowledge.folders
            delegate: Column {
                id: row
                required property var modelData
                x: 16
                width: parent ? parent.width - 32 : 400
                spacing: Theme.gap.xxs
                topPadding: Theme.gap.sm
                bottomPadding: Theme.gap.sm
                Text {
                    width: parent.width
                    elide: Text.ElideMiddle
                    text: row.modelData.name + " — " + row.modelData.path
                    color: Theme.p.text
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                    font.weight: Font.DemiBold
                }
                Text {
                    objectName: "knowledgeFacts_" + row.modelData.id
                    width: parent.width
                    wrapMode: Text.Wrap
                    text: [row.modelData.readingText, row.modelData.facts, row.modelData.error].filter(t => !!t).join(" · ")
                    color: row.modelData.error ? Theme.p.error : Theme.p.text_soft
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                }
                Tick {
                    width: parent.width
                    checked: row.modelData.cloud_ok
                    text: qsTr("Можно облачным моделям")
                    onSwitched: Knowledge.setCloud(row.modelData.id, !row.modelData.cloud_ok)
                }
                Row {
                    spacing: Theme.gap.md
                    PlainButton {
                        objectName: "knowledgeAsk_" + row.modelData.id
                        text: qsTr("Спросить по папке")
                        onClicked: { Knowledge.ask(row.modelData.name); sheet.close() }
                    }
                    PlainButton {
                        visible: row.modelData.reading
                        text: row.modelData.paused ? qsTr("Продолжить") : qsTr("Пауза")
                        onClicked: Knowledge.setPaused(row.modelData.id, !row.modelData.paused)
                    }
                    PlainButton {
                        visible: !row.modelData.reading
                        text: qsTr("Перечитать")
                        onClicked: Knowledge.rescan(row.modelData.id)
                    }
                    PlainButton {
                        text: qsTr("Убрать")
                        onClicked: Knowledge.remove(row.modelData.id)
                    }
                }
            }
        }
    }

    FolderDialog {
        id: folderDialog
        title: qsTr("Папка с документами")
        onAccepted: Knowledge.add(selectedFolder.toString())
    }
}
