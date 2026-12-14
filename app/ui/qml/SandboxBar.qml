import QtQuick
import QtQuick.Controls.Basic

// Over the composer of a «Песочница» chat (D17, 9.4b): how many files the model changed in its copy of the project,
// and the way to them; over a coordinator's run - what its tasks changed in theirs (16.2).
Rectangle {
    id: bar
    objectName: "sandboxBar"
    signal reviewRequested()
    height: 36
    color: Theme.p.card
    border.color: Theme.p.hairline

    Row {
        x: 16
        width: parent.width - 32
        anchors.verticalCenter: parent.verticalCenter
        spacing: Theme.gap.lg
        Icon { name: "branch"; size: 15; tint: Theme.p.accent; anchors.verticalCenter: parent.verticalCenter }
        Text {
            width: parent.width - review.width - 40
            elide: Text.ElideRight
            text: Sandbox.summary
            textFormat: Text.PlainText
            color: Theme.p.text_soft
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
            anchors.verticalCenter: parent.verticalCenter
        }
        PlainButton {
            id: review
            objectName: "sandboxReview"
            visible: Sandbox.count > 0 || Sandbox.taskCount > 0 || Sandbox.hiddenCount > 0
            text: qsTr("Посмотреть правки")
            anchors.verticalCenter: parent.verticalCenter
            onClicked: bar.reviewRequested()
        }
    }
}
