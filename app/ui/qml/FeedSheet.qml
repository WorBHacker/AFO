import QtQuick
import QtQuick.Controls.Basic

// The feed (D29): what happened - projects, terminals, ports, git, answers, budgets, the hub - newest first, by day,
// with a filter by kind. New events join at the top while the window runs. In cards as the settings (Design.md, Д3.7б,
// З39): a day is a card with the day over it, its events rows - the mark, what happened in one line and where under
// it, the time on the right; the filter stays a row of choices on its track (Д1.8).
WindowSheet {  // a window in the middle (Д3.4)
    id: sheet
    objectName: "feedSheet"
    title: qsTr("Лента событий")
    iconName: "activity"
    onAboutToShow: Feed.load()
    // the rows exist only while the sheet shows: a closed sheet rebuilt them all on every event the hub stored
    readonly property var rows: sheet.visible ? Feed.items : []
    // the rows by day: a day's heading, then its events
    readonly property var days: {
        const out = []
        for (const row of sheet.rows) {
            if (row.section)
                out.push({ title: row.section, events: [] })
            else {
                if (out.length === 0)
                    out.push({ title: "", events: [] })
                out[out.length - 1].events.push(row)
            }
        }
        return out
    }

    // an event: its mark, what happened and where, the time on the right - a row of a day's card
    component EventRow: Item {
        id: row
        required property var modelData
        width: parent ? parent.width : 400
        height: Math.max(52, texts.height + 20)
        Rectangle {  // the hairline between this row and the one above
            visible: row.y > 0
            x: 16
            width: parent.width - 32
            height: 1
            color: Theme.p.hairline
        }
        Icon {
            x: 16
            anchors.verticalCenter: parent.verticalCenter
            name: row.modelData.icon || "dots"
            size: 15
            tint: row.modelData.level === "error" ? Theme.p.error
                  : row.modelData.level === "warn" ? Theme.p.warn : Theme.p.muted
        }
        Column {
            id: texts
            x: 42
            anchors.verticalCenter: parent.verticalCenter
            width: parent.width - x - when.width - 28
            spacing: Theme.gap.xxs
            Text {
                width: parent.width
                text: row.modelData.title || ""
                elide: Text.ElideRight
                color: row.modelData.level === "error" ? Theme.p.error : Theme.p.text
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.md
            }
            Text {
                width: parent.width
                visible: text !== ""
                text: [row.modelData.project, row.modelData.detail].filter(s => !!s).join(" · ")
                elide: Text.ElideRight
                color: Theme.p.muted
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.sm
            }
        }
        Text {
            id: when
            anchors.right: parent.right
            anchors.rightMargin: 16
            anchors.verticalCenter: parent.verticalCenter
            text: row.modelData.time || ""
            color: Theme.p.muted
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
        }
    }

    Segmented {
        width: parent.width
        options: Feed.groups
        value: Feed.group
        onPicked: (id) => Feed.setGroup(id)
    }

    // nothing yet: the word in the middle (Design.md, «Правила минимализма», 6)
    Text {
        visible: sheet.rows.length === 0
        topPadding: 24
        bottomPadding: 24
        width: parent.width
        horizontalAlignment: Text.AlignHCenter
        text: qsTr("Здесь пока ничего нет")
        color: Theme.p.muted
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.md
    }

    Column {
        objectName: "feedItems"
        width: parent.width
        spacing: Theme.gap.xl
        Repeater {
            model: sheet.days
            delegate: SettingCard {
                id: day
                required property var modelData
                title: modelData.title
                Repeater {
                    model: day.modelData.events
                    delegate: EventRow {}
                }
            }
        }
    }

    PlainButton {
        visible: Feed.more
        anchors.horizontalCenter: parent.horizontalCenter
        text: qsTr("Показать ещё")
        onClicked: Feed.loadMore()
    }
}
