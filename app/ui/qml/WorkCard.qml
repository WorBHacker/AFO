import QtQuick

// The card of a picture or a video being made (Design.md, Д15.8; the user's example, 2026-12-10: «я загрузил txt файл
// там есть анимация для генерации видео нужно так сделать как последний два фото» - BeUI's «Image Generation», MIT,
// its arithmetic in app/ui/live.py, "dither"): in the Studio's canvas while the work goes, in place of the orb. A
// rounded card in the frame's own shape (`frameWidth` by `frameHeight`), over it a grid of small dots; round one
// point the dots swell, grow bright and are pushed outward - the point wanders by itself and follows the mouse over
// the card. The frame's size in a chip at the top right. Under the card: a mark of four small squares turning, the
// work's words, its percent at the right; under them the description, in quotes, one line.
// Its last part (`refining`): what there is of the result (`preview`) is seen under the dots, the dots fainter (a
// video has nothing to show till it is whole: its dots stay as they are). Done,
// stopped: it fades, and the picture that has come stands in its place (StudioView). It did not come out: gone at once
// (`gone`) - the Studio's own failed look takes its place. Less motion: the dots stand, the swell in the middle.
Item {
    id: card
    property bool active: false  // the work goes on here
    property bool gone: false  // not to fade: something else stands in its place at once
    property bool refining: false
    property string preview: ""  // what there is of the result: a picture's source
    property int frameWidth: 0  // the frame asked, in pixels; 0 - not known: a square, no chip
    property int frameHeight: 0
    property real percent: -1  // the work's, 0-100; -1 - none said
    property string words: ""
    property string prompt: ""
    property real room: 420  // the longer side of the card at most
    readonly property real shape: frameWidth > 0 && frameHeight > 0 ? frameWidth / frameHeight : 1
    readonly property real cardWidth: Math.round(shape >= 1 ? room : room * shape)
    readonly property real cardHeight: Math.round(shape >= 1 ? room / shape : room)
    // the words under the card and the room between: one line each, whatever the card's size - so the canvas knows
    // the room the card needs at its least (StudioView, «Стабилизация» from 66.8)
    readonly property real under: lines.height + column.spacing
    // the point the dots swell round, in the card's points: it wanders, and follows the mouse; read at the clock's tick
    property point aim: Qt.point(cardWidth / 2, cardHeight / 2)
    // their example's easing: quick out, long to settle
    readonly property var easeOut: [0.16, 1, 0.3, 1, 1, 1]

    width: Math.max(cardWidth, 200)
    height: column.height
    visible: !gone && opacity > 0
    opacity: active ? 1 : 0
    Behavior on opacity {
        NumberAnimation { duration: Theme.move.reveal; easing.type: Easing.BezierSpline; easing.bezierCurve: card.easeOut }
    }
    onActiveChanged: if (active) aim = Qt.point(cardWidth / 2, cardHeight / 2)

    Accessible.role: Accessible.ProgressBar
    Accessible.name: words + (percent >= 0 ? " " + qsTr("%1 %").arg(Math.round(percent)) : "")

    Connections {
        target: Live
        enabled: card.active && !Theme.still
        function onTimeChanged() {  // as their example moves it: a share of the way at each of its 60 frames a second
            const w = card.cardWidth, h = card.cardHeight, t = Live.time
            const to = hover.hovered ? hover.point.position
                                     : Qt.point(w / 2 + Math.sin(t / 1700) * w * 0.12, h / 2 + Math.cos(t / 2100) * h * 0.1)
            const share = 1 - Math.pow(1 - (hover.hovered ? 0.16 : 0.045), 60 / Math.max(1, dots.fps))
            card.aim = Qt.point(card.aim.x + (to.x - card.aim.x) * share, card.aim.y + (to.y - card.aim.y) * share)
        }
    }

    Column {
        id: column
        width: parent.width
        spacing: Theme.gap.xl
        Rectangle {
            id: tile
            objectName: "cardTile"
            anchors.horizontalCenter: parent.horizontalCenter
            width: card.cardWidth
            height: card.cardHeight
            radius: Theme.radius.lg
            color: Theme.p.card
            Image {  // what there is of the result: under the dots, not whole yet
                id: underDots
                objectName: "cardPreview"
                anchors.fill: parent
                anchors.margins: Theme.gap.xs  // inside the card's rounded corners
                clip: true  // it fills the card's shape: what is past it is cut
                source: card.active ? card.preview : ""
                fillMode: Image.PreserveAspectCrop
                asynchronous: true
                cache: false
                smooth: true
                opacity: card.refining && status === Image.Ready ? 0.62 : 0
                Behavior on opacity {
                    NumberAnimation {
                        duration: Theme.move.reveal; easing.type: Easing.BezierSpline; easing.bezierCurve: card.easeOut
                    }
                }
            }
            Rectangle {  // the preview's corners are rounded, as the card's (Д15.10): a frame of the card's own
                // colour over its margin - its inner corners cut the picture's square ones (the processor
                // rounds no picture; the card's colour is whole)
                objectName: "cardPreviewFrame"
                visible: underDots.opacity > 0
                anchors.fill: parent
                radius: tile.radius
                color: "transparent"
                border.width: Theme.gap.xs + 1  // the margin and a point of the picture's edge: no seam
                border.color: tile.color
            }
            LiveImage {
                id: dots
                objectName: "cardDots"
                anchors.fill: parent
                picture: "dither"
                running: card.active
                fps: Live.fps("dither")
                colours: [Theme.p.text]
                // fainter over what there is of the result; with nothing to see under them (a video), whole
                opacity: card.refining && underDots.status === Image.Ready ? 0.48 : 1
                Behavior on opacity {
                    NumberAnimation {
                        duration: Theme.move.reveal; easing.type: Easing.BezierSpline; easing.bezierCurve: card.easeOut
                    }
                }
                more: [Theme.still ? 500 : 1000 * card.aim.x / Math.max(1, card.cardWidth),
                       Theme.still ? 500 : 1000 * card.aim.y / Math.max(1, card.cardHeight),
                       Math.round(density * 100), tile.radius]
            }
            Rectangle {  // the frame's size
                objectName: "cardSize"
                visible: card.frameWidth > 0 && card.frameHeight > 0
                anchors.top: parent.top
                anchors.right: parent.right
                anchors.margins: Theme.gap.md
                width: sizeWords.implicitWidth + 2 * Theme.gap.md
                height: sizeWords.implicitHeight + Theme.gap.xs
                radius: height / 2
                color: Qt.alpha(Theme.p.window, 0.75)
                Text {
                    id: sizeWords
                    anchors.centerIn: parent
                    text: qsTr("%1 × %2").arg(card.frameWidth).arg(card.frameHeight)
                    color: Theme.p.text_soft
                    font.family: Theme.monoFont
                    font.pixelSize: Theme.font.xs
                }
            }
            HoverHandler { id: hover; enabled: card.active && !Theme.still }
        }
        Column {
            id: lines
            anchors.horizontalCenter: parent.horizontalCenter
            width: Math.max(card.cardWidth, 200)
            spacing: Theme.gap.xxs
            Item {
                width: parent.width
                height: Math.max(mark.height, said.height)
                Item {  // the mark: four small squares, two of them fainter, turning
                    id: mark
                    objectName: "cardMark"
                    anchors.verticalCenter: parent.verticalCenter
                    width: 14
                    height: 14
                    // a turn in 2.4 seconds, slow at its ends and quick in the middle; at the clock's tick
                    readonly property real turn: (Live.time % 2400) / 2400
                    rotation: card.active && !Theme.still
                              ? 360 * (turn < 0.5 ? 8 * Math.pow(turn, 4) : 1 - 8 * Math.pow(1 - turn, 4)) : 0
                    Repeater {
                        model: 4
                        Rectangle {
                            required property int index
                            x: index % 2 ? 8 : 2
                            y: index > 1 ? 8 : 2
                            width: 4
                            height: 4
                            radius: Theme.gap.hair
                            color: Theme.p.text
                            opacity: index === 0 || index === 3 ? 1 : 0.55
                        }
                    }
                }
                Text {
                    id: said
                    objectName: "cardWords"
                    anchors.left: mark.right
                    anchors.leftMargin: Theme.gap.md
                    anchors.right: share.left
                    anchors.rightMargin: Theme.gap.md
                    anchors.verticalCenter: parent.verticalCenter
                    text: card.words
                    elide: Text.ElideRight
                    textFormat: Text.PlainText
                    color: Theme.p.text
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.lg
                    font.weight: Font.Medium
                }
                Text {
                    id: share
                    objectName: "cardPercent"
                    anchors.right: parent.right
                    anchors.verticalCenter: parent.verticalCenter
                    text: card.percent >= 0 ? qsTr("%1 %").arg(Math.round(card.percent)) : ""  // none said: no room taken
                    color: Theme.p.text_soft
                    font.family: Theme.monoFont
                    font.pixelSize: Theme.font.sm
                }
            }
            Text {
                objectName: "cardPrompt"
                visible: card.prompt !== ""
                width: parent.width
                text: qsTr("«%1»").arg(card.prompt.replace(/\s+/g, " "))
                elide: Text.ElideRight
                maximumLineCount: 1
                textFormat: Text.PlainText
                color: Theme.p.muted
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.sm
            }
        }
    }
}
