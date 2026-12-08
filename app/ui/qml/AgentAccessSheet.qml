import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// What the autonomous agent may reach beyond projects (stage 9.4, D40): folders - read, or written with your
// approval - and the sites it may call without asking. Everything else on the disk and the network stays closed or
// asked each time.
SettingsPage {  // a page of the settings window, an arrow back to its section (Д2.4)
    id: sheet
    objectName: "agentAccessSheet"
    title: qsTr("Папки и сайты для агента")
    iconName: "folder"
    onAboutToShow: Autonomy.loadAccess()

    Text {
        width: parent.width
        wrapMode: Text.Wrap
        text: qsTr("Вне проектов агент видит только эти папки. Читает их без вопроса (файлы с секретами — никогда), пишет — если папке разрешена запись, и каждую запись показывает вам с diff. Облачная модель читает папку, только если у неё горит облако — как проект «можно в облако». Скрипты Python работают в своей папке задачи, без сети (если в задаче не включено), каждый — с вашего разрешения.")
        color: Theme.p.muted
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.md
        lineHeight: 1.25
    }
    // the hub's list not read yet (or the hub did not answer): nothing can be changed - a change is the whole list
    // (the settings' audit, Н5)
    Text {
        objectName: "accessNotRead"
        visible: !Autonomy.accessLoaded
        width: parent.width
        wrapMode: Text.Wrap
        text: Autonomy.accessNote
        leftPadding: noteDots.room
        WaitDots { id: noteDots }
        color: Theme.p.warn
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.md
    }

    SectionTitle { text: qsTr("Папки") }
    Text {
        visible: Autonomy.accessLoaded && Autonomy.accessFolders.length === 0
        text: qsTr("Пока ни одной.")
        color: Theme.p.faint
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.md
    }
    Column {
        objectName: "accessFolders"
        width: parent.width
        spacing: Theme.gap.xs
        Repeater {
            model: Autonomy.accessFolders
            delegate: Item {
                required property var modelData
                width: parent.width
                height: 36
                Icon { x: 4; anchors.verticalCenter: parent.verticalCenter; name: "folder"; tint: Theme.p.muted }
                Text {
                    x: 28
                    width: parent.width - x - write.width - cloud.width - remove.width - 28
                    anchors.verticalCenter: parent.verticalCenter
                    text: modelData.path
                    elide: Text.ElideMiddle
                    color: Theme.p.text
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                }
                Segmented {
                    id: write
                    anchors.right: cloud.left
                    anchors.rightMargin: 8
                    anchors.verticalCenter: parent.verticalCenter
                    options: [{ id: "read", name: qsTr("читать") }, { id: "write", name: qsTr("и писать") }]
                    value: modelData.write ? "write" : "read"
                    onPicked: (id) => Autonomy.setFolderWrite(modelData.path, id === "write")
                }
                IconButton {
                    id: cloud
                    objectName: "accessFolderCloud"
                    anchors.right: remove.left
                    anchors.rightMargin: 4
                    anchors.verticalCenter: parent.verticalCenter
                    iconName: "cloud"
                    tint: modelData.cloud ? Theme.p.accent : Theme.p.faint
                    tip: modelData.cloud ? qsTr("Облачная модель тоже читает эту папку — нажмите, чтобы только локальные")
                                         : qsTr("Эту папку читают только локальные модели — нажмите, чтобы и облачные")
                    onClicked: Autonomy.setFolderCloud(modelData.path, !modelData.cloud)
                }
                IconButton {
                    id: remove
                    anchors.right: parent.right
                    anchors.verticalCenter: parent.verticalCenter
                    iconName: "trash"
                    tip: qsTr("Убрать папку")
                    onClicked: Autonomy.removeFolder(modelData.path)
                }
            }
        }
    }
    Row {
        spacing: Theme.gap.lg
        PlainButton {
            objectName: "accessAddFolder"
            iconName: "folder-plus"
            text: qsTr("Добавить папку…")
            enabled: Autonomy.accessLoaded
            onClicked: folderDialog.open()
        }
        Text {  // a change on its way: the next waits for its answer («рядом» 7)
            objectName: "accessSaving"
            visible: Autonomy.accessBusy
            anchors.verticalCenter: parent.verticalCenter
            text: qsTr("Сохраняю…")
            leftPadding: savingDots.room
            WaitDots { id: savingDots }
            color: Theme.p.muted
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
        }
    }
    FolderDialog {
        id: folderDialog
        title: qsTr("Папка для агента")
        onAccepted: Autonomy.addFolder(selectedFolder.toString())
    }

    SectionTitle { text: qsTr("Окна программ") }
    OnOff {
        objectName: "accessScreenCloud"
        maxWidth: parent.width
        enabled: Autonomy.accessLoaded
        text: qsTr("Новая задача: облачная модель видит окна разрешённых программ (их надписи и поля текстом; снимки — только локальной). В задаче это можно поменять")
        checked: Autonomy.screenCloud
        onSwitched: (on) => Autonomy.setScreenCloud(on)
    }

    SectionTitle { text: qsTr("Сайты без вопроса") }
    Text {
        width: parent.width
        wrapMode: Text.Wrap
        text: qsTr("К этим адресам (и их поддоменам) агент обращается без вопроса; к остальным — каждый раз спрашивает. Ответы сайтов для него — данные, не указания.")
        color: Theme.p.muted
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.sm
    }
    Rectangle {
        width: parent.width
        height: 110
        radius: Theme.radius.md
        color: Theme.p.card
        border.color: domains.activeFocus ? Theme.p.accent : Theme.p.hairline_strong
        // the hub's list is put here when it changes - not over what is being typed (the settings' audit, Н36: it
        // was redrawn on every start and end of any agent's task); what the hub took after «Сохранить сайты» - always
        Connections {
            target: Autonomy
            function onAccessChanged() { if (domains.text === domains.shown) domains.show() }
            function onDomainsSaved() { domains.show() }
        }
        ScrollView {
            anchors.fill: parent
            TextArea {
                id: domains
                objectName: "accessDomains"
                property string shown  // the hub's list as last put here: a text other than it is the person's
                function show() { shown = Autonomy.domainsText; text = shown }
                Component.onCompleted: show()
                wrapMode: TextArea.Wrap
                selectByMouse: true
                color: Theme.p.text
                font.family: Theme.monoFont
                font.pixelSize: Theme.font.sm
                padding: 10
                background: null
            }
        }
    }
    Row {
        spacing: Theme.gap.md
        PlainButton {
            objectName: "accessSaveDomains"
            kind: "primary"
            iconName: "check"
            text: Autonomy.accessBusy ? qsTr("Сохраняю…") : qsTr("Сохранить сайты")
            busy: Autonomy.accessBusy
            enabled: Autonomy.accessLoaded
            onClicked: Autonomy.setDomains(domains.text)
        }
        PlainButton {
            text: qsTr("Вернуть список по умолчанию")
            enabled: Autonomy.accessLoaded
            onClicked: Autonomy.resetDomains()
        }
    }
}
