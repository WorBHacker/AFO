import QtQuick
import QtQuick.Controls.Basic

// What an answer looked at with the hub's tools: one line per call ("Читаю hub/chat.py"), its state (running, waiting
// for the person, done, failed) and, on a click, what the tool returned - a helper's steps as they go; a picture a call drew (29.6) or a video it filmed (29.8б, on the
// Studio's player since 48.12) - under it, always.
Column {
    id: calls
    property var tools: []
    property int rowIndex: -1
    property bool onScreen: true  // the chat's row is on the screen: a video plays only then
    spacing: Theme.gap.xxs

    // The calls live in a ListModel changed only where the list did: a result arriving or a click on one call
    // does not rebuild the others (each may hold thousands of characters of output).
    onToolsChanged: syncCalls()
    Component.onCompleted: syncCalls()
    function syncCalls() {
        const list = calls.tools
        const roles = ["id", "icon", "label", "project", "status", "summary", "output", "open", "picture", "video", "waits",
                       "fileName", "fileKind", "fileSize", "fileLines", "filePicture"]  // (73.4) a file the call made
        for (let i = 0; i < list.length; ++i) {
            const entry = {}
            for (const role of roles) {
                const value = list[i][role === "status" ? "state" : role]  // `state` is every Item's own property
                entry[role] = role === "open" || role === "waits" ? !!value : String(value ?? "")
            }
            if (i >= entries.count) {
                entries.append(entry)
                continue
            }
            const old = entries.get(i)
            if (roles.some(role => old[role] !== entry[role]))
                entries.set(i, entry)
        }
        if (entries.count > list.length)
            entries.remove(list.length, entries.count - list.length)
    }
    ListModel { id: entries }

    Loader {  // («Стабилизация» portion 7) a picture a call drew, large over the chat - made only while it is open
        id: viewing
        property string picture: ""
        visible: false  // no room in the column: the viewer is the overlay's
        active: picture !== ""
        sourceComponent: PictureViewer {
            picture: viewing.picture
            Component.onCompleted: open()
            onClosed: viewing.picture = ""
        }
    }

    Repeater {
        model: entries
        delegate: Column {
            id: call
            required property int index
            required property string icon
            required property string label
            required property string project
            required property string status
            required property string summary
            required property string output
            required property bool open
            required property string picture
            required property string video
            required property bool waits
            required property string fileName
            required property string fileKind
            required property string fileSize
            required property string fileLines
            required property string filePicture
            readonly property bool going: status === "running"
            width: calls.width
            spacing: Theme.gap.xs

            AbstractButton {
                id: line
                width: parent.width
                height: 28
                hoverEnabled: true
                // one at work opens once it has something to show: a helper's steps come as it takes them (Ч52)
                enabled: !call.going || call.output !== ""
                onClicked: Chat.toggleTool(calls.rowIndex, call.index)
                background: Rectangle { radius: Theme.radius.md; color: line.hovered ? Theme.p.item_hover : "transparent" }
                contentItem: Item {
                    // a search going - the flashlight, a command - the fire in the hearth (Design.md, Д5.2)
                    readonly property string scene: !call.going || call.waits ? ""
                                                    : call.icon === "search" ? "flashlight"
                                                    : call.icon === "terminal" ? "fireplace" : ""
                    Icon {
                        x: 6
                        visible: parent.scene === ""
                        anchors.verticalCenter: parent.verticalCenter
                        name: call.waits ? "shield" : call.icon
                        size: 14
                        tint: call.waits ? Theme.p.warn : Theme.p.muted
                    }
                    Scene {
                        objectName: "toolScene"
                        x: 5
                        visible: parent.scene !== ""
                        running: visible
                        drawing: parent.scene || "flashlight"
                        size: 16
                        icon: call.icon
                        anchors.verticalCenter: parent.verticalCenter
                    }
                    Text {
                        id: label
                        objectName: "toolLabel"
                        x: 28
                        width: Math.max(0, Math.min(implicitWidth, parent.width - x - 40))
                        elide: Text.ElideRight
                        anchors.verticalCenter: parent.verticalCenter
                        text: call.label
                        textFormat: Text.PlainText
                        color: Theme.p.text_soft
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.md
                    }
                    Text {
                        x: label.x + label.width + 8
                        width: Math.max(0, parent.width - x - 40)
                        anchors.verticalCenter: parent.verticalCenter
                        text: call.waits ? qsTr("ждёт вашего ответа") : call.going ? (call.summary || "…") : call.summary
                        textFormat: Text.PlainText
                        elide: Text.ElideRight
                        color: call.status === "error" ? Theme.p.error : call.waits ? Theme.p.warn : Theme.p.faint
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.sm
                    }
                    Icon {
                        anchors.right: parent.right
                        anchors.rightMargin: 8
                        anchors.verticalCenter: parent.verticalCenter
                        visible: line.enabled
                        name: call.status === "error" ? "close" : call.open ? "chevron-down" : call.going ? "chevron-right" : "check"
                        size: 13
                        tint: call.status === "error" ? Theme.p.error : call.going ? Theme.p.faint : Theme.p.ok
                    }
                }
                ToolTip.visible: hovered && call.project !== ""
                ToolTip.delay: 800
                ToolTip.text: qsTr("Проект: %1 · щелчок — что вернул инструмент").arg(call.project)
            }

            Image {
                objectName: "toolPicture"
                visible: call.picture !== ""
                x: 28
                width: Math.min(420, parent.width - 28)
                height: implicitWidth > 0 ? width * implicitHeight / implicitWidth : 120
                // («Стабилизация», portion 5) read at the size it is shown at most - not its whole size
                sourceSize.width: Math.ceil(420 * Screen.devicePixelRatio)
                source: call.picture
                asynchronous: true  // the provider asks the hub the first time: not on the window's thread
                fillMode: Image.PreserveAspectFit
                MouseArea {  // (portion 7) large in the chat; «Нарисовать по ней» (29.6б) is a button there
                    id: pictureMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: viewing.picture = call.picture
                }
                ToolTip.visible: pictureMouse.containsMouse
                ToolTip.delay: 600
                ToolTip.text: qsTr("Щелчок — открыть крупно")
            }

            FileCard {  // (73.4) a file the call made: open it, show it in its folder, save it elsewhere
                visible: call.fileName !== ""
                x: 28
                width: Math.min(420, parent.width - 28)
                height: visible ? implicitHeight : 0
                name: call.fileName
                kind: call.fileKind
                size: call.fileSize
                lines: call.fileLines
                picture: call.filePicture
                actions: Chat
            }

            Item {  // a video a call filmed (29.8б, 48.12): the chat's copy on the Studio's player - no frame kept
                id: clip
                objectName: "toolVideo"
                visible: call.video !== ""
                x: 28
                width: Math.min(420, parent.width - 28)
                height: visible ? clipPlayer.height + 4 + clipControls.height : 0
                readonly property var made: call.video !== "" ? (Visual.chatVideos[call.video] || ({})) : ({})
                // as it comes, too: a call drawn while it worked has its video only once it is filmed (Ч51)
                readonly property string film: call.video
                onFilmChanged: if (film !== "") Visual.showVideo(film)
                Component.onCompleted: if (film !== "") Visual.showVideo(film)
                VideoPlayer {
                    id: clipPlayer
                    objectName: "toolVideoPlayer"
                    width: parent.width
                    height: frame.width > 0 ? width * frame.height / frame.width : 120  // its frame's shape
                    source: visible ? (clip.made.mp4 || "") : ""  // the chat hidden: the clip let go
                    fallback: call.video !== "" ? Visual.blobUrl(call.video) : ""
                    inSight: calls.onScreen  // scrolled away: paused, its place kept
                }
                VideoControls {
                    id: clipControls
                    prefix: "toolVideo"
                    target: clipPlayer
                    note: clip.made.note || ""
                    y: clipPlayer.height + 4
                    width: parent.width
                }
            }

            Rectangle {
                visible: !!call.open
                x: 28
                width: parent.width - 28
                height: Math.min(260, output.implicitHeight + 16)
                radius: Theme.radius.md
                color: Theme.p.code_bg
                border.color: Theme.p.hairline
                Flickable {
                    id: scroller
                    anchors.fill: parent
                    anchors.margins: 8
                    contentWidth: output.width
                    contentHeight: output.implicitHeight
                    clip: true
                    boundsBehavior: Flickable.StopAtBounds
                    ScrollBar.vertical: ThinScrollBar {}
                    ScrollBar.horizontal: ThinScrollBar {}
                    TextEdit {
                        id: output
                        width: Math.max(implicitWidth, scroller.width)
                        readOnly: true
                        selectByMouse: true
                        textFormat: TextEdit.PlainText
                        wrapMode: TextEdit.NoWrap
                        text: call.open ? call.output : ""  // a folded result is not laid out at all
                        color: Theme.p.text_soft
                        selectionColor: Theme.p.selection
                        selectedTextColor: Theme.p.text
                        font.family: Theme.monoFont
                        font.pixelSize: Theme.font.sm
                    }
                }
            }
        }
    }
}
