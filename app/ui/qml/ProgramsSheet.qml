import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// The programs of this computer and what the autonomous agent may control (D43): search, a filter by decision, and
// per program "allowed" / "denied" (choosing the chosen one again takes the decision back). Not decided: the agent
// asks before it opens one; in «Полный» (D56) it controls any program that is not denied.
SettingsPage {  // a page of the settings window, an arrow back to its section (Д2.4)
    id: sheet
    objectName: "programsSheet"
    title: qsTr("Программы для агента")
    iconName: "shield"
    onAboutToShow: Programs.load()

    Text {
        width: parent.width
        wrapMode: Text.Wrap
        text: qsTr("Разрешённой программой автономный агент управляет сам, запрещённую не трогает. Не решённую он откроет, только спросив вас, а в режиме «Полный» управляет любой, кроме запрещённых. Хаб сам находит программы из меню «Пуск» и Microsoft Store и спрашивает о каждой новой.")
        color: Theme.p.text_soft
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.md
        lineHeight: 1.3
    }

    Row {
        width: parent.width
        spacing: Theme.gap.md
        Field {
            id: search
            objectName: "programSearch"
            width: parent.width - scanButton.width - addButton.width - 16
            height: 32
            placeholderText: qsTr("Поиск программы")
            onTextEdited: Programs.setQuery(text)
        }
        PlainButton {
            id: scanButton
            objectName: "programsScan"
            iconName: "refresh"
            text: Programs.scanning ? qsTr("Ищу…") : qsTr("Найти новые")
            busy: Programs.scanning
            busyKind: "wave"
            enabled: !Programs.scanning
            onClicked: Programs.scan()
        }
        PlainButton {
            id: addButton
            iconName: "plus"
            text: qsTr("Добавить .exe…")
            onClicked: exeDialog.open()
        }
    }

    Segmented {
        width: parent.width
        options: Programs.filters
        value: Programs.view
        onPicked: (id) => Programs.setView(id)
    }

    Text {
        width: parent.width
        wrapMode: Text.Wrap
        text: Programs.status
        leftPadding: statusDots.room
        WaitDots { id: statusDots; objectName: "programsStatusDots"; kind: "wave" }
        color: Theme.p.faint
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.sm
    }

    Text {
        visible: Programs.empty
        width: parent.width
        topPadding: 16 + programsDots.room
        horizontalAlignment: Text.AlignHCenter
        text: Programs.scanning ? qsTr("Ищу программы…") : qsTr("Здесь ничего нет")
        WaitDots { id: programsDots; kind: "wave"; size: "lg"; above: true; visible: Programs.scanning }
        color: Theme.p.faint
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.md
    }

    // a list of a few hundred programs: only the rows in view exist
    ListView {
        id: list
        objectName: "programList"
        width: parent.width
        height: Math.max(160, sheet.height - 60 - y - 36)
        clip: true
        model: Programs.rowModel
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ThinScrollBar {}
        delegate: Item {
            id: row
            required property string id
            required property string name
            required property string detail
            required property string path
            required property string decision
            required property bool fresh
            required property bool removed
            required property bool manual
            width: list.width
            height: 58
            opacity: removed ? 0.6 : 1

            Rectangle {
                anchors.fill: parent
                anchors.bottomMargin: 2
                radius: Theme.radius.md
                color: hover.hovered ? Theme.p.item_hover : "transparent"
                HoverHandler { id: hover }
            }
            Column {
                x: 10
                width: parent.width - choice.width - (remove.visible ? remove.width + 6 : 0) - 30
                anchors.verticalCenter: parent.verticalCenter
                spacing: Theme.gap.hair
                Row {
                    width: parent.width
                    spacing: Theme.gap.sm
                    Text {
                        width: Math.min(implicitWidth, parent.width - (newMark.visible ? newMark.width + 6 : 0))
                        text: row.name
                        elide: Text.ElideRight
                        color: Theme.p.text
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.md
                        font.weight: Font.DemiBold
                    }
                    Text {
                        id: newMark
                        visible: row.fresh
                        text: qsTr("новая")
                        color: Theme.p.accent
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.xs
                        anchors.verticalCenter: parent.verticalCenter
                    }
                }
                Text {
                    width: parent.width
                    visible: text !== ""
                    text: row.detail
                    elide: Text.ElideRight
                    color: Theme.p.muted
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                }
                Text {
                    width: parent.width
                    text: row.path
                    elide: Text.ElideMiddle
                    color: Theme.p.faint
                    font.family: Theme.monoFont
                    font.pixelSize: Theme.font.xs
                }
            }
            Segmented {
                id: choice
                anchors.right: remove.visible ? remove.left : parent.right
                anchors.rightMargin: remove.visible ? 6 : 8
                anchors.verticalCenter: parent.verticalCenter
                width: 220
                options: [{ id: "allow", name: qsTr("Разрешена") }, { id: "deny", name: qsTr("Запрещена") }]
                value: row.decision
                onPicked: (id) => Programs.decide(row.id, id === row.decision ? "" : id)
            }
            IconButton {
                id: remove
                visible: row.manual
                anchors.right: parent.right
                anchors.rightMargin: 4
                anchors.verticalCenter: parent.verticalCenter
                iconName: "trash"
                tip: qsTr("Убрать из списка (добавлена вручную)")
                onClicked: Programs.removeProgram(row.id)
            }
        }
    }

    FileDialog {
        id: exeDialog
        title: qsTr("Программа для агента")
        nameFilters: [qsTr("Программы (*.exe)")]
        onAccepted: Programs.addProgram(selectedFile.toString())
    }
}
