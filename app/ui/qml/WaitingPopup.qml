import QtQuick
import QtQuick.Controls.Basic

// Who waits for an answer (D38), under the shield in the title bar: a row per chat or agent run - what it asks, how
// many more, how long it has waited; a row opens that chat with its card (from the projects mode too). A request
// with no chat (an outside MCP client) is answered right here, as a card. Below - «Недавно заблокировано» (0.1.17):
// what «Доверенный» did not do without the person; «Разрешить» lets the model's next same try through, once.
Popup {
    id: popup
    objectName: "approvalsList"
    parent: Overlay.overlay
    width: Math.min(460, (parent ? parent.width : 960) - 32)
    x: parent ? parent.width - width - 12 : 0
    y: 56
    padding: 8
    height: Math.min(implicitHeight, (parent ? parent.height : 800) - y - 40)
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
    onAboutToShow: Approvals.load()  // fresh from the hub, and how long each waits, now
    enter: Transition { NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Theme.move.normal } }
    exit: Transition { NumberAnimation { property: "opacity"; from: 1; to: 0; duration: Theme.move.fast } }

    background: Rectangle {
        radius: Theme.radius.lg
        color: Theme.p.popup
        border.color: Theme.p.hairline_strong
        SoftShadow {}
    }

    contentItem: Flickable {
        implicitHeight: list.height
        contentHeight: list.height
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ThinScrollBar {}

        Column {
            id: list
            width: parent.width
            spacing: Theme.gap.xxs

            Text {
                height: 28
                leftPadding: 10
                bottomPadding: 5
                verticalAlignment: Text.AlignBottom
                text: Approvals.count > 0 ? qsTr("Ждут ответа: %1").arg(Approvals.count) : qsTr("Подтверждения")
                color: Theme.p.faint
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.sm
                font.weight: Font.DemiBold
            }
            Text {
                visible: Approvals.count === 0 && Approvals.blocked.length === 0
                width: parent.width
                padding: 10
                wrapMode: Text.Wrap
                text: qsTr("Никто ничего не ждёт. Когда модель или агент захотят выполнить команду или поправить файл, карточка появится сверху их чата, а капсула посреди заголовка покажет, сколько запросов ждёт.")
                color: Theme.p.faint
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.md
            }

            Repeater {
                model: Approvals.waiting
                delegate: AbstractButton {
                    id: entry
                    required property var modelData
                    objectName: "waiting_" + modelData.conversationId
                    width: list.width
                    height: 54
                    hoverEnabled: true
                    onClicked: { Approvals.openChat(modelData.conversationId); popup.close() }
                    background: Rectangle {
                        radius: Theme.radius.md
                        color: entry.hovered ? Theme.p.item_hover : "transparent"
                    }
                    contentItem: Item {
                        Icon {
                            x: 10
                            anchors.verticalCenter: parent.verticalCenter
                            name: entry.modelData.icon
                            tint: entry.modelData.destructive ? Theme.p.error : Theme.p.warn
                        }
                        Column {
                            x: 38
                            width: parent.width - x - age.width - 16
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: Theme.gap.xxs
                            Text {
                                width: parent.width
                                text: entry.modelData.chat + (entry.modelData.here ? qsTr(" · открыт") : "")
                                elide: Text.ElideRight
                                color: Theme.p.text
                                font.family: Theme.uiFont
                                font.pixelSize: Theme.font.md
                                font.weight: Font.DemiBold
                            }
                            Text {
                                width: parent.width
                                text: [entry.modelData.what, entry.modelData.more].filter(s => s !== "").join(" · ")
                                elide: Text.ElideRight
                                color: Theme.p.muted
                                font.family: Theme.uiFont
                                font.pixelSize: Theme.font.sm
                            }
                        }
                        Text {
                            id: age
                            anchors.right: parent.right
                            anchors.rightMargin: 10
                            anchors.verticalCenter: parent.verticalCenter
                            text: entry.modelData.age
                            color: Theme.p.faint
                            font.family: Theme.uiFont
                            font.pixelSize: Theme.font.sm
                        }
                    }
                }
            }

            Text {
                visible: Approvals.blocked.length > 0
                height: 34
                leftPadding: 10
                bottomPadding: 5
                verticalAlignment: Text.AlignBottom
                text: qsTr("Недавно заблокировано")
                color: Theme.p.faint
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.sm
                font.weight: Font.DemiBold
            }
            Text {
                visible: Approvals.blocked.length > 0
                width: parent.width
                leftPadding: 10
                rightPadding: 10
                bottomPadding: 4
                wrapMode: Text.Wrap
                text: qsTr("Это «Доверенный» не стал делать без вас. «Разрешить» — следующая такая же попытка модели пройдёт один раз.")
                color: Theme.p.faint
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.sm
            }
            Repeater {
                model: Approvals.blocked
                delegate: Item {
                    id: refusal
                    required property var modelData
                    objectName: "blocked_" + modelData.id
                    width: list.width
                    height: 54
                    Icon {
                        x: 10
                        anchors.verticalCenter: parent.verticalCenter
                        name: refusal.modelData.icon
                        tint: Theme.p.muted
                    }
                    Column {
                        x: 38
                        width: parent.width - x - allow.width - 18
                        anchors.verticalCenter: parent.verticalCenter
                        spacing: Theme.gap.xxs
                        Text {
                            width: parent.width
                            text: refusal.modelData.what
                            elide: Text.ElideRight
                            color: Theme.p.text
                            font.family: Theme.monoFont
                            font.pixelSize: Theme.font.sm
                        }
                        Text {
                            objectName: "blockedState"
                            width: parent.width
                            text: [refusal.modelData.chat, refusal.modelData.age, refusal.modelData.stateText].filter(s => s !== "").join(" · ")
                            elide: Text.ElideRight
                            color: Theme.p.muted
                            font.family: Theme.uiFont
                            font.pixelSize: Theme.font.sm
                        }
                    }
                    PlainButton {
                        id: allow
                        objectName: "allowBlocked"
                        anchors.right: parent.right
                        anchors.rightMargin: 8
                        anchors.verticalCenter: parent.verticalCenter
                        visible: refusal.modelData.state === ""
                        width: visible ? implicitWidth : 0
                        text: qsTr("Разрешить")
                        onClicked: Approvals.allowBlocked(refusal.modelData.id)
                    }
                }
            }

            Text {
                visible: Approvals.looseCount > 0
                height: 34
                leftPadding: 10
                bottomPadding: 5
                verticalAlignment: Text.AlignBottom
                text: qsTr("Без чата — внешние клиенты")
                color: Theme.p.faint
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.sm
                font.weight: Font.DemiBold
            }
            Column {
                objectName: "looseApprovals"
                width: parent.width
                spacing: Theme.gap.md
                Repeater {
                    model: Approvals.looseModel
                    delegate: ApprovalCard {
                        required property var model  // one request's fields, kept while other cards come and go
                        width: parent.width
                        height: implicitHeight
                        request: model
                        previewMax: 240
                    }
                }
            }
        }
    }
}
