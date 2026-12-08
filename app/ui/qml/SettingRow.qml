import QtQuick
import QtQuick.Controls.Basic

// One setting, one look (Design.md, Д2.2): its name on the left, its control on the right, one line under the name
// says what it does; a longer word waits under «Подробнее». Rows stand in a SettingCard, a hairline between them.
// `below`: a control too wide for the right (a list, a path, several buttons) stands under the words, the row's width.
// `warn`: the line under the name is a warning. The settings' search reads `title`, `hint` and `more` (Д2.6).
// `titleName`, `hintName`: the objectNames of the two lines, where something else looks for them by name.
Item {
    id: row
    property string title
    property string hint
    property string more
    property bool warn: false
    property bool below: false
    property bool moreShown: false
    property bool lit: false  // the settings' search led here (Д2.6): the row glows for a moment
    property bool waiting: false  // its title says a wait («Читаю подключения…»): the dots before it (Д10.3)
    property string titleName: "rowTitle"
    property string hintName: "rowHint"
    default property alias control: slot.data
    readonly property bool settingRow: true

    width: parent ? parent.width : 400
    implicitHeight: below ? words.height + slot.height + 34 : Math.max(52, Math.max(words.height, slot.height) + 24)
    height: implicitHeight

    Rectangle {  // found by the search: a soft light that fades
        objectName: "rowLit"
        anchors.fill: parent
        anchors.margins: 4
        radius: Theme.radius.md
        color: Theme.p.item_selected
        opacity: row.lit ? 1 : 0
        Behavior on opacity { NumberAnimation { duration: Theme.move.slow; easing.type: Easing.OutCubic } }
    }
    Timer { running: row.lit; interval: 1200; onTriggered: row.lit = false }
    Rectangle {  // the hairline between this row and the one above
        visible: row.y > 0
        x: 16
        width: parent.width - 32
        height: 1
        color: Theme.p.hairline
    }
    Column {
        id: words
        x: 16
        y: row.below ? 12 : Math.round((row.height - height) / 2)
        width: row.below || slot.width === 0 ? row.width - 32 : Math.max(80, row.width - 48 - slot.width)
        spacing: Theme.gap.xxs
        Text {
            objectName: row.titleName
            width: parent.width
            visible: text !== ""
            wrapMode: Text.Wrap
            text: row.title
            color: Theme.p.text
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.md
            leftPadding: titleDots.item ? titleDots.item.room : 0
            Loader {  // made only while the row waits: the settings have many rows
                id: titleDots
                active: row.waiting
                sourceComponent: WaitDots { line: titleDots.parent; visible: true; size: "md" }
            }
        }
        Item {
            width: parent.width
            height: hintLine.height
            visible: row.hint !== "" || row.more !== ""
            Text {
                id: hintLine
                objectName: row.hintName
                width: Math.min(implicitWidth, parent.width - (moreLink.visible ? moreLink.width + 8 : 0))
                elide: Text.ElideRight
                maximumLineCount: 1
                text: row.hint
                color: row.warn ? Theme.p.warn : Theme.p.muted
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.sm
            }
            Text {
                id: moreLink
                objectName: "rowMore"
                x: row.hint !== "" ? hintLine.width + 8 : 0
                visible: row.more !== ""
                text: row.moreShown ? qsTr("Скрыть") : qsTr("Подробнее")
                color: moreMouse.containsMouse ? Theme.p.accent_hover : Theme.p.link
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.sm
                MouseArea {
                    id: moreMouse
                    anchors.fill: parent
                    anchors.margins: -4
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: row.moreShown = !row.moreShown
                }
            }
        }
        Text {
            objectName: "rowMoreText"
            width: parent.width
            visible: row.moreShown
            topPadding: 4
            wrapMode: Text.Wrap
            text: row.more
            color: Theme.p.muted
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
            lineHeight: 1.15
        }
    }
    Item {
        id: slot
        objectName: "rowControl"
        x: row.below ? 16 : row.width - 16 - width
        y: row.below ? words.y + words.height + 10 : Math.round((row.height - height) / 2)
        width: row.below ? row.width - 32 : childrenRect.width
        height: childrenRect.height
    }
}
