import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// What the autonomous agent may reach beyond projects (stage 9.4, D40): folders - read, or written with your
// approval - and the sites it may call without asking. Everything else on the disk and the network stays closed or
// asked each time. In rows and cards (Design.md, Д2.8, З40): the introduction is a line with «Подробнее»; a folder is
// a row - its path on the left, its access on the right; the sites - a named field in a row of their own: the list is
// typed, and what is typed stays while the hub's copy changes (the settings' audit, Н36).
SettingsPage {  // a page of the settings window, an arrow back to its section (Д2.4)
    id: sheet
    objectName: "agentAccessSheet"
    title: qsTr("Папки и сайты для агента")
    iconName: "folder"
    onAboutToShow: Autonomy.loadAccess()

    FoldNote {
        objectName: "accessIntro"
        text: qsTr("Вне проектов агент видит только эти папки. Читает их без вопроса (файлы с секретами — никогда), пишет — если папке разрешена запись, и каждую запись показывает вам с diff. Облачная модель читает папку, только если у неё горит облако — как проект «можно в облако». Скрипты Python работают в своей папке задачи, без сети (если в задаче не включено), каждый — с вашего разрешения.")
        color: Theme.p.muted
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

    SettingCard {
        objectName: "accessFolders"
        title: qsTr("Папки")
        Repeater {
            model: Autonomy.accessFolders
            delegate: SettingRow {
                required property var modelData
                title: modelData.path
                hint: modelData.cloud ? qsTr("Локальные и облачные модели") : qsTr("Только локальные модели")
                Row {
                    spacing: Theme.gap.md
                    Segmented {
                        objectName: "accessFolderWrite"
                        anchors.verticalCenter: parent.verticalCenter
                        options: [{ id: "read", name: qsTr("читать") }, { id: "write", name: qsTr("и писать") }]
                        value: modelData.write ? "write" : "read"
                        onPicked: (id) => Autonomy.setFolderWrite(modelData.path, id === "write")
                    }
                    OnOff {
                        objectName: "accessFolderCloud"
                        anchors.verticalCenter: parent.verticalCenter
                        text: qsTr("Облако")
                        checked: !!modelData.cloud
                        onSwitched: (on) => Autonomy.setFolderCloud(modelData.path, on)
                    }
                    PlainButton {
                        objectName: "accessFolderRemove"
                        anchors.verticalCenter: parent.verticalCenter
                        kind: "quiet"
                        text: qsTr("Убрать")
                        onClicked: Autonomy.removeFolder(modelData.path)
                    }
                }
            }
        }
        Text {
            visible: Autonomy.accessLoaded && Autonomy.accessFolders.length === 0
            width: parent.width
            height: 52
            leftPadding: Theme.gap.xl3
            verticalAlignment: Text.AlignVCenter
            text: qsTr("Пока ни одной.")
            color: Theme.p.faint
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.md
        }
        SettingRow {
            title: qsTr("Новая папка")
            hint: qsTr("Сначала агент её только читает")
            Row {
                spacing: Theme.gap.lg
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
                PlainButton {
                    objectName: "accessAddFolder"
                    anchors.verticalCenter: parent.verticalCenter
                    iconName: "folder-plus"
                    text: qsTr("Добавить папку…")
                    enabled: Autonomy.accessLoaded
                    onClicked: folderDialog.open()
                }
            }
        }
    }
    FolderDialog {
        id: folderDialog
        title: qsTr("Папка для агента")
        onAccepted: Autonomy.addFolder(selectedFolder.toString())
    }

    SettingCard {
        title: qsTr("Окна программ")
        SettingRow {
            title: qsTr("Видны облачной модели")
            hint: qsTr("Окна разрешённых программ, в новых задачах")
            more: qsTr("Новая задача: облачная модель видит окна разрешённых программ (их надписи и поля текстом; снимки — только локальной). В задаче это можно поменять")
            OnOff {
                objectName: "accessScreenCloud"
                Accessible.name: qsTr("Видны облачной модели")
                enabled: Autonomy.accessLoaded
                checked: Autonomy.screenCloud
                onSwitched: (on) => Autonomy.setScreenCloud(on)
            }
        }
    }

    SettingCard {
        title: qsTr("Сайты без вопроса")
        SettingRow {
            below: true
            title: qsTr("Адреса сайтов")
            hint: qsTr("По одному в строке; их поддомены — тоже")
            more: qsTr("К этим адресам (и их поддоменам) агент обращается без вопроса; к остальным — каждый раз спрашивает. Ответы сайтов для него — данные, не указания.")
            Column {
                width: parent.width
                spacing: Theme.gap.md
                Rectangle {
                    width: parent.width
                    height: 110
                    radius: Theme.radius.md
                    color: Theme.p.card
                    border.color: domains.activeFocus ? Theme.p.accent : Theme.p.hairline_strong
                    // the hub's list is put here when it changes - not over what is being typed (the settings' audit,
                    // Н36: it was redrawn on every start and end of any agent's task); what the hub took after
                    // «Сохранить сайты» - always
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
                        kind: "quiet"
                        text: qsTr("Вернуть список по умолчанию")
                        enabled: Autonomy.accessLoaded
                        onClicked: Autonomy.resetDomains()
                    }
                }
            }
        }
    }
}
