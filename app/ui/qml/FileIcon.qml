import QtQuick
import QtQuick.Shapes

// A file's icon (Design.md, Д10.7; the user's example): one page with its corner folded, and on it a small label with
// the file's own kind written in it - «PDF», «PNG», «XLSX», «MP4» - so no picture is kept for each kind. The label's
// colour says the kind's family: a document the error's red, a picture the accent, a table the green of «ok», a video
// or a sound the warning's; any other the muted ink.
Item {
    id: icon
    property string name: ""  // the file's name: its kind is what follows the last dot
    property int size: 32  // its height; the page is narrower
    readonly property string kind: {
        const dot = name.lastIndexOf(".")
        return dot > 0 && dot < name.length - 1 ? name.substring(dot + 1).toUpperCase().substring(0, 4) : ""
    }
    readonly property color ink: kindColour(kind)

    function kindColour(kind) {
        const k = kind.toLowerCase()
        if (["pdf", "doc", "docx", "rtf", "odt", "txt", "md", "epub"].indexOf(k) >= 0)
            return Theme.p.error
        if (["png", "jpg", "jpeg", "gif", "webp", "bmp", "svg", "heic", "tif", "tiff", "ico"].indexOf(k) >= 0)
            return Theme.p.accent
        if (["xls", "xlsx", "csv", "ods", "tsv", "numb"].indexOf(k) >= 0)
            return Theme.p.ok
        if (["ppt", "pptx", "odp", "key"].indexOf(k) >= 0)  // (71.7) a presentation: read since 71.1
            return Theme.p.warn
        if (["mp4", "mov", "mkv", "webm", "avi", "m4v", "mp3", "wav", "m4a", "flac", "ogg", "opus", "aac"].indexOf(k) >= 0)
            return Theme.p.warn
        return Theme.p.muted
    }

    width: Math.round(size * 0.8)
    height: size
    Accessible.ignored: true

    Shape {  // the page: its top right corner folded in
        id: page
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer  // drawn by graphics, its lines smoothed (Д15.7)
        readonly property real fold: icon.width * 0.32
        readonly property real round: Theme.radius.sm
        ShapePath {
            fillColor: Theme.p.card
            strokeColor: Theme.p.hairline_strong
            strokeWidth: 1
            startX: page.round; startY: 0.5
            PathLine { x: icon.width - page.fold; y: 0.5 }
            PathLine { x: icon.width - 0.5; y: page.fold }
            PathLine { x: icon.width - 0.5; y: icon.height - page.round }
            PathQuad { x: icon.width - page.round; y: icon.height - 0.5; controlX: icon.width - 0.5; controlY: icon.height - 0.5 }
            PathLine { x: page.round; y: icon.height - 0.5 }
            PathQuad { x: 0.5; y: icon.height - page.round; controlX: 0.5; controlY: icon.height - 0.5 }
            PathLine { x: 0.5; y: page.round }
            PathQuad { x: page.round; y: 0.5; controlX: 0.5; controlY: 0.5 }
        }
        ShapePath {  // the fold
            fillColor: "transparent"
            strokeColor: Theme.p.hairline_strong
            strokeWidth: 1
            startX: icon.width - page.fold; startY: 0.5
            PathLine { x: icon.width - page.fold; y: page.fold - page.round }
            PathQuad { x: icon.width - page.fold + page.round; y: page.fold; controlX: icon.width - page.fold; controlY: page.fold }
            PathLine { x: icon.width - 0.5; y: page.fold }
        }
    }

    Rectangle {  // the kind, written on the page
        objectName: "fileKind"
        visible: icon.kind !== ""
        x: Math.round(icon.width * 0.12)
        y: Math.round(icon.height * 0.56)
        width: Math.max(kindText.implicitWidth + Theme.gap.xs, icon.width * 0.6)
        height: kindText.implicitHeight + Theme.gap.xxs
        radius: Theme.radius.xs
        color: Qt.alpha(icon.ink, 0.16)
        Text {
            id: kindText
            anchors.centerIn: parent
            text: icon.kind
            color: icon.ink
            font.family: Theme.uiFont
            font.pixelSize: icon.size >= 40 ? Theme.font.xs : Theme.font.xxs
            font.weight: Font.DemiBold
        }
    }
}
