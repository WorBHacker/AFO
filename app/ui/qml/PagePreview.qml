import QtQuick
import QtQuick.Controls.Basic

// (84.6) A page of the knowledge base, opened from a model's «(file, p. N)»: a PDF's page drawn, the text of the rest,
// and «Открыть файл» (app/ui/knowledge_view.py).
WindowSheet {
    id: sheet
    objectName: "pagePreview"
    title: Knowledge.page.title || qsTr("Страница")
    iconName: "file"

    Image {
        objectName: "pagePicture"
        visible: !!Knowledge.page.pictureUrl
        width: parent.width
        fillMode: Image.PreserveAspectFit
        asynchronous: true
        cache: false
        source: Knowledge.page.pictureUrl || ""
    }
    Text {
        objectName: "pageText"
        visible: !Knowledge.page.pictureUrl
        width: parent.width
        wrapMode: Text.Wrap
        textFormat: Text.PlainText
        text: Knowledge.page.text || ""
        color: Theme.p.text
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.md
    }
    Row {
        spacing: Theme.gap.md
        PlainButton {
            objectName: "pageOpenFile"
            iconName: "file"
            text: qsTr("Открыть файл")
            onClicked: Knowledge.openFile()
        }
        Text {
            anchors.verticalCenter: parent.verticalCenter
            text: Knowledge.page.folder ? qsTr("Папка «%1»").arg(Knowledge.page.folder) : ""
            color: Theme.p.muted
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
        }
    }
}
