import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// The programs of this computer and what the autonomous agent may control (D43): search, a filter by decision, and
// per program "allowed" / "denied" (choosing the chosen one again takes the decision back). Not decided: the agent
// asks before it opens one; in «Полный» (D56) it controls any program that is not denied. In rows and cards
// (Design.md, Д2.8, З40): the introduction is a line with «Подробнее»; a program is a row - its name on the left, its
// choice on the right, the line under the name what is known of it, its file under «Подробнее»; the settings' search
// finds a program by its name.
// On a Mac, first the Mac's own two permissions in its words, each a row with «Разрешить» while not given (M5.3б).
SettingsPage {  // a page of the settings window, an arrow back to its section (Д2.4)
    id: sheet
    objectName: "programsSheet"
    title: qsTr("Программы для агента")
    iconName: "shield"
    onAboutToShow: { Programs.load(); Programs.loadAccess() }

    // back from the Mac's settings: what it allows now
    Connections {
        target: Qt.application
        function onStateChanged() {
            if (sheet.current && Qt.application.state === Qt.ApplicationActive)
                Programs.loadAccess()
        }
    }

    FoldNote {
        objectName: "programsIntro"
        text: Qt.platform.os === "osx"
              ? qsTr("Разрешённой программой автономный агент управляет сам, запрещённую не трогает. Не решённую он откроет, только спросив вас, а в режиме «Полный» управляет любой, кроме запрещённых. Хаб сам находит программы в папках «Программы» и спрашивает о каждой новой.")
              : qsTr("Разрешённой программой автономный агент управляет сам, запрещённую не трогает. Не решённую он откроет, только спросив вас, а в режиме «Полный» управляет любой, кроме запрещённых. Хаб сам находит программы из меню «Пуск» и Microsoft Store и спрашивает о каждой новой.")
        color: Theme.p.muted
    }

    // a Mac's own two permissions for the agent (M5.3б): where in the Mac's settings they are, then a row each - its
    // name, what it is now (a warning while not given) and «Разрешить»; Windows has none, the block is not there
    Column {
        id: access
        objectName: "computerAccess"
        visible: Programs.accessNeeded
        width: parent.width
        spacing: Theme.gap.sm
        FoldNote {
            objectName: "computerAccessIntro"
            width: parent.width
            text: Programs.accessIntro
            color: Theme.p.text
        }
        SettingCard {
            Repeater {
                model: Programs.access
                delegate: SettingRow {
                    id: permission
                    required property var modelData
                    title: permission.modelData.name
                    hint: permission.modelData.note
                    warn: !permission.modelData.given
                    PlainButton {
                        objectName: "allowAccess"
                        visible: !permission.modelData.given
                        text: qsTr("Разрешить")
                        onClicked: Programs.askAccess(permission.modelData.kind)
                    }
                }
            }
        }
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
            hint: Qt.platform.os === "osx" ? qsTr("Если поиск её не нашёл: укажите её программу .app")
                                           : qsTr("Если поиск её не нашёл: укажите её файл .exe")
            PlainButton {
                objectName: "programsAdd"
                iconName: "plus"
                text: Qt.platform.os === "osx" ? qsTr("Добавить .app…") : qsTr("Добавить .exe…")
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
        objectName: "programDialog"
        title: qsTr("Программа для агента")
        nameFilters: Qt.platform.os === "osx" ? [qsTr("Программы (*.app)")] : [qsTr("Программы (*.exe)")]
        currentFolder: Qt.platform.os === "osx" ? "file:///Applications" : ""
        onAccepted: Programs.addProgram(selectedFile.toString())
    }
}
