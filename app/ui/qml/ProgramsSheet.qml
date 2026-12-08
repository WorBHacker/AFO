import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// The programs of this computer and what the autonomous agent may control (D43): search, a filter by decision, and
// per program "allowed" / "denied" (choosing the chosen one again takes the decision back). Not decided: the agent
// asks before it opens one; in «Полный» (D56) it controls any program that is not denied. In rows and cards
// (Design.md, Д2.8, З40): the introduction is a line with «Подробнее»; a program is a row - its name on the left, its
// choice on the right, the line under the name what is known of it, its file under «Подробнее»; the settings' search
// finds a program by its name.
SettingsPage {  // a page of the settings window, an arrow back to its section (Д2.4)
    id: sheet
    objectName: "programsSheet"
    title: qsTr("Программы для агента")
    iconName: "shield"
    onAboutToShow: Programs.load()

    FoldNote {
        objectName: "programsIntro"
        text: qsTr("Разрешённой программой автономный агент управляет сам, запрещённую не трогает. Не решённую он откроет, только спросив вас, а в режиме «Полный» управляет любой, кроме запрещённых. Хаб сам находит программы из меню «Пуск» и Microsoft Store и спрашивает о каждой новой.")
        color: Theme.p.muted
    }

    SettingCard {
        SettingRow {
            title: qsTr("Найти новые программы")
            hint: qsTr("Хаб находит их сам и спрашивает о каждой новой")
            PlainButton {
                objectName: "programsScan"
                kind: "primary"
                iconName: "refresh"
                text: Programs.scanning ? qsTr("Ищу…") : qsTr("Найти новые")
                busy: Programs.scanning
                busyKind: "wave"
                enabled: !Programs.scanning
                onClicked: Programs.scan()
            }
        }
        SettingRow {
            title: qsTr("Добавить вручную")
            hint: qsTr("Если поиск её не нашёл: укажите её файл .exe")
            PlainButton {
                iconName: "plus"
                text: qsTr("Добавить .exe…")
                onClicked: exeDialog.open()
            }
        }
    }

    // the filter by decision: a track over the list (Д1.8)
    Segmented {
        objectName: "programFilter"
        width: parent.width
        options: Programs.filters
        value: Programs.view
        onPicked: (id) => Programs.setView(id)
    }

    // what the hub's look said: a line, the rest under «Подробнее»; while it looks - its words with the dots (Д10.3)
    Item {
        width: parent.width
        height: Programs.scanning ? statusLine.height : statusNote.height
        FoldNote {
            id: statusNote
            objectName: "programsStatus"
            visible: !Programs.scanning
            text: Programs.status
        }
        Text {
            id: statusLine
            visible: Programs.scanning
            width: parent.width
            elide: Text.ElideRight
            text: Programs.status
            leftPadding: statusDots.room
            WaitDots { id: statusDots; objectName: "programsStatusDots"; kind: "wave" }
            color: Theme.p.faint
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
        }
    }

    SettingCard {
        id: listCard
        SettingRow {
            id: searchRow
            title: qsTr("Найти в списке")
            Field {
                objectName: "programSearch"
                width: 220
                placeholderText: qsTr("Поиск программы")
                onTextEdited: Programs.setQuery(text)
            }
        }
        Rectangle {  // the hairline under the search: the list's first row has none of its own
            x: 16
            width: parent.width - 32
            height: 1
            color: Theme.p.hairline
        }
        // a list of a few hundred programs: only the rows in view exist. As tall as its rows, at most what the
        // tallest settings window leaves it - not the window's height now, which follows the page (Д2.7)
        ListView {
            id: list
            objectName: "programList"
            width: parent.width
            height: Math.min(contentHeight, Math.max(180, (sheet.window ? sheet.window.tallest : 720) - 92 - listCard.y
                                                          - searchRow.height - 1))
            clip: true
            model: Programs.rowModel
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ThinScrollBar {}
            delegate: SettingRow {
                id: program
                required property string id
                required property string name
                required property string detail
                required property string path
                required property string decision
                required property bool fresh
                required property bool removed
                required property bool manual
                width: list.width
                title: name
                hint: detail
                warn: removed  // «не найдена на компьютере» in its line
                more: path
                Row {
                    spacing: Theme.gap.md
                    Text {
                        visible: program.fresh
                        anchors.verticalCenter: parent.verticalCenter
                        text: qsTr("новая")
                        color: Theme.p.accent
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.sm
                    }
                    Segmented {
                        objectName: "programChoice"
                        anchors.verticalCenter: parent.verticalCenter
                        options: [{ id: "allow", name: qsTr("Разрешена") }, { id: "deny", name: qsTr("Запрещена") }]
                        value: program.decision
                        onPicked: (id) => Programs.decide(program.id, id === program.decision ? "" : id)
                    }
                    PlainButton {  // only a program added by hand leaves the list
                        objectName: "programRemove"
                        visible: program.manual
                        anchors.verticalCenter: parent.verticalCenter
                        kind: "quiet"
                        text: qsTr("Убрать")
                        onClicked: Programs.removeProgram(program.id)
                    }
                }
            }
        }
        Text {  // nothing in the list: in the middle, the large dots over the words while the hub looks
            visible: Programs.empty
            width: parent.width
            topPadding: Theme.gap.xl3 + programsDots.room
            bottomPadding: Theme.gap.xl3
            horizontalAlignment: Text.AlignHCenter
            text: Programs.scanning ? qsTr("Ищу программы…") : qsTr("Здесь ничего нет")
            WaitDots { id: programsDots; kind: "wave"; size: "lg"; above: true; visible: Programs.scanning }
            color: Theme.p.faint
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.md
        }
    }

    FileDialog {
        id: exeDialog
        title: qsTr("Программа для агента")
        nameFilters: [qsTr("Программы (*.exe)")]
        onAccepted: Programs.addProgram(selectedFile.toString())
    }
}
