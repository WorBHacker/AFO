import QtQuick
import QtQuick.Controls.Basic

// The list under the title bar's capsule (Design.md, Д3.2): all that Activity gathered, by sections - «Ждут вас»,
// «Идёт», «Расходы» - a row leading to where it is seen (Activity.run); at the bottom what the title bar's marks were:
// «Подтверждения» (and what was blocked lately), «Лента событий», «Агенты», «Полигон».
Popup {
    id: list
    objectName: "activityList"
    property Item anchor  // the capsule: the list stands under its middle

    function openUnder(item) { anchor = item; open() }
    function go(action) { list.close(); Activity.run(action) }

    parent: Overlay.overlay
    width: Math.min(440, (parent ? parent.width : 960) - 32)
    x: {
        if (!anchor || !parent)
            return 0
        const middle = anchor.mapToItem(parent, anchor.width / 2, 0).x
        return Math.round(Math.max(16, Math.min(middle - width / 2, parent.width - width - 16)))
    }
    y: anchor && parent ? Math.round(anchor.mapToItem(parent, 0, anchor.height).y + 8) : 56
    height: Math.min(implicitHeight, (parent ? parent.height : 800) - y - 24)
    padding: 6
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
    enter: Transition { NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Theme.move.normal } }
    exit: Transition { NumberAnimation { property: "opacity"; from: 1; to: 0; duration: Theme.move.fast } }

    background: Rectangle {
        radius: Theme.radius.lg
        color: Theme.p.popup
        border.color: Theme.p.hairline_strong
        SoftShadow {}
    }

    // a row: a mark, its words and under them how it goes; a thin line for how far; «Продолжить» where it gives back
    component Line: AbstractButton {
        id: line
        property string iconName
        property string note
        property string tone
        property real percent: -1
        property string hint  // a key, on the right
        property string act  // a word on the right, in the accent
        implicitHeight: words.height + 14
        hoverEnabled: true
        background: Rectangle {
            radius: Theme.radius.md
            color: line.enabled && line.hovered ? Theme.p.item_hover : "transparent"
        }
        contentItem: Item {
            Icon {
                id: mark
                x: 10
                y: 9
                name: line.iconName
                size: 14
                tint: line.tone === "warn" ? Theme.p.warn : line.tone === "error" ? Theme.p.error : Theme.p.muted
            }
            Column {
                id: words
                x: 32
                width: parent.width - x - (side.visible ? side.width + 18 : 10)
                anchors.verticalCenter: parent.verticalCenter
                spacing: Theme.gap.xxs
                Text {
                    width: parent.width
                    elide: Text.ElideRight
                    text: line.text
                    color: line.tone === "warn" ? Theme.p.warn : line.tone === "error" ? Theme.p.error : Theme.p.text
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                }
                Text {
                    visible: text !== ""
                    width: parent.width
                    elide: Text.ElideRight
                    text: line.note
                    color: Theme.p.muted
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                }
                Rectangle {
                    visible: line.percent >= 0
                    width: parent.width
                    height: 3
                    radius: height / 2
                    color: Theme.p.hairline
                    Rectangle {
                        width: parent.width * Math.max(0, Math.min(1, line.percent / 100))
                        height: parent.height
                        radius: height / 2
                        color: Theme.p.accent
                    }
                }
            }
            Item {
                id: side
                visible: line.hint !== "" || line.act !== ""
                width: line.act !== "" ? act.implicitWidth : key.width
                height: parent.height
                anchors.right: parent.right
                anchors.rightMargin: 8
                Kbd { id: key; visible: line.hint !== ""; text: line.hint; anchors.verticalCenter: parent.verticalCenter }
                Text {
                    id: act
                    visible: line.act !== ""
                    text: line.act
                    color: Theme.p.accent
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                    font.weight: Font.DemiBold
                    anchors.verticalCenter: parent.verticalCenter
                }
            }
        }
    }

    contentItem: Flickable {
        implicitHeight: column.height
        contentHeight: column.height
        boundsBehavior: Flickable.StopAtBounds
        clip: true
        ScrollBar.vertical: ThinScrollBar {}
        Column {
            id: column
            width: parent.width
            spacing: Theme.gap.xxs
            Repeater {
                model: Activity.rows
                delegate: Column {
                    id: entry
                    required property var modelData
                    required property int index
                    width: column.width
                    Text {  // the section's name, over its first row
                        visible: entry.index === 0 || Activity.rows[entry.index - 1].section !== entry.modelData.section
                        width: parent.width
                        leftPadding: 10
                        topPadding: entry.index === 0 ? 4 : 10
                        bottomPadding: 4
                        text: entry.modelData.section
                        color: Theme.p.faint
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.sm
                        font.weight: Font.DemiBold
                    }
                    Line {
                        objectName: "activity-" + entry.modelData.key
                        width: parent.width
                        enabled: entry.modelData.action !== ""
                        iconName: entry.modelData.icon
                        text: entry.modelData.text
                        note: entry.modelData.note
                        tone: entry.modelData.tone
                        percent: entry.modelData.percent
                        act: entry.modelData.action === "continue" ? qsTr("Продолжить") : ""
                        onClicked: list.go(entry.modelData.action)
                    }
                }
            }
            Rectangle { width: parent.width; height: 1; color: Theme.p.hairline }
            Line {
                objectName: "activityApprovals"
                width: parent.width
                iconName: "shield"
                text: qsTr("Подтверждения")
                note: Approvals.blockedCount > 0 ? qsTr("недавно заблокировано: %1").arg(Approvals.blockedCount) : ""
                hint: "Ctrl Shift A"
                onClicked: list.go("approvals")
            }
            Line {
                objectName: "activityFeed"
                width: parent.width
                iconName: "activity"
                text: qsTr("Лента событий")
                hint: "Ctrl E"
                onClicked: list.go("feed")
            }
            Line {
                objectName: "activityAgents"
                width: parent.width
                iconName: "agent"
                text: qsTr("Агенты")
                hint: "Ctrl Shift G"
                onClicked: list.go("agents")
            }
            Line {
                objectName: "activityProving"
                width: parent.width
                iconName: "flask"
                text: qsTr("Полигон: задания и экзамен моделей")
                onClicked: list.go("proving")
            }
        }
    }
}
