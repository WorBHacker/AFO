import QtQuick
import QtQuick.Controls.Basic

// The window's own title bar: the chat's title (or the project's, with its git state); in the middle the capsule of
// what AFO is doing (Design.md, Д3.2: the shield, the flask, the robot and the feed's mark went into its list); the
// command search and the window buttons on the right - a Mac's are its traffic lights over the navigator (Д8.2). Drag it to move the window, double-click to maximize.
Item {
    id: bar
    signal searchRequested()
    signal activityRequested()
    readonly property Item capsule: capsule
    // (66.2) chats side by side: each says its own title in its head, the bar none of them
    readonly property bool split: Panes.count > 1  // (66.5) every mode: each area says its own in its head
    height: 52

    // the window through the bar: a handler is not an Item, its own Window.window is null
    DragHandler { target: null; onActiveChanged: if (active) bar.Window.window.startSystemMove() }
    TapHandler { onDoubleTapped: bar.toggleMaximized() }

    function toggleMaximized() {
        const w = Window.window
        if (w.visibility === Window.Maximized) w.showNormal()
        else w.showMaximized()
    }

    Column {
        objectName: "titleWords"
        x: 24
        width: Math.max(0, capsule.x - 40)
        anchors.verticalCenter: parent.verticalCenter
        spacing: Theme.gap.hair
        Text {
            width: parent.width
            text: bar.split ? (App.mode === "projects" ? Projects.currentName : "")
                  : App.showProjectChat ? Chat.currentTitle
                  : App.mode === "projects" ? (Projects.currentName || qsTr("Проекты"))
                  : App.mode === "agent" ? (Autonomy.task.goal || qsTr("Автономный агент"))
                  : App.mode === "studio" ? qsTr("Студия") : Chat.currentTitle
            textFormat: Text.PlainText
            elide: Text.ElideRight
            color: Theme.p.text
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.lg
            font.weight: Font.DemiBold
        }
        Text {
            width: parent.width
            visible: text !== ""
            text: bar.split && App.mode !== "projects" ? ""
                  : App.mode === "agent" ? (Autonomy.task.statusLabel ? Autonomy.task.statusLabel + (Autonomy.task.progress ? qsTr(" · шаги %1").arg(Autonomy.task.progress) : "") : qsTr("новая задача"))
                  : App.showProjectChat ? (bar.split ? "" : [Projects.currentName, Chat.currentMeta].filter(s => !!s).join(" · "))
                  // the audio tab makes sound, not pictures (Д16.3)
                  : App.mode === "studio" ? (Visual.mode === "audio" ? qsTr("голос, музыка и звуки — локальными моделями") : qsTr("картинки и видео — локальными моделями"))
                  : App.mode !== "projects" ? (bar.split ? "" : Chat.currentMeta)
                  // the overview says git and the processes itself (Д4.3: the line repeated them); a file - its path
                  : !Projects.currentId ? "" : Projects.file.path ? [Projects.file.path, Projects.git.summary].filter(s => !!s).join(" · ")
                  : qsTr("обзор проекта")
            textFormat: Text.PlainText
            elide: Text.ElideRight
            color: Theme.p.faint
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
        }
    }

    ActivityCapsule {
        id: capsule
        // in the middle of the bar, as long as the search on the right leaves room for that; the title gives way first
        width: Math.round(Math.max(180, Math.min(380, parent.width * 0.36)))
        x: Math.round(Math.min((parent.width - width) / 2, search.x - width - 12))
        anchors.verticalCenter: parent.verticalCenter
        onClicked: bar.activityRequested()
    }

    AbstractButton {
        id: search
        objectName: "titleSearch"
        // by the window buttons; a narrow bar - its mark alone
        readonly property bool roomy: parent.width >= 760
        anchors.right: buttons.visible ? buttons.left : parent.right
        anchors.rightMargin: buttons.visible ? 8 : 16
        anchors.verticalCenter: parent.verticalCenter
        width: roomy ? 220 : 36
        height: 32
        hoverEnabled: true
        onClicked: bar.searchRequested()
        background: ButtonGlass { hovered: search.hovered; down: search.down }  // glass, a capsule (Д15.8)
        contentItem: Item {
            Row {
                x: 10
                anchors.verticalCenter: parent.verticalCenter
                spacing: Theme.gap.md
                Icon { name: "search"; size: 15; anchors.verticalCenter: parent.verticalCenter }
                Text {
                    visible: search.roomy
                    width: Math.max(0, Math.min(implicitWidth, search.width - 41 - (hint.visible ? hint.width + 6 : 0)))
                    elide: Text.ElideRight
                    text: qsTr("Поиск и команды")
                    color: Theme.p.faint
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                    anchors.verticalCenter: parent.verticalCenter
                }
            }
            Kbd { id: hint; visible: search.width >= 190; text: "Ctrl K"; anchors.right: parent.right; anchors.rightMargin: 6; anchors.verticalCenter: parent.verticalCenter }
        }
        ToolTip.visible: hovered && !roomy
        ToolTip.delay: 600
        ToolTip.text: Theme.keys(qsTr("Поиск и команды (Ctrl+K)"))
    }

    Row {
        id: buttons
        objectName: "titleButtons"
        visible: Qt.platform.os !== "osx"  // a Mac's are AppKit's traffic lights, on the left (Д8.2)
        anchors.right: parent.right
        anchors.rightMargin: 4
        anchors.verticalCenter: parent.verticalCenter
        spacing: Theme.gap.xxs
        IconButton { iconName: "min"; implicitWidth: 42; tip: qsTr("Свернуть", "window"); onClicked: Window.window.showMinimized() }
        IconButton {
            iconName: "max"
            implicitWidth: 42
            tip: Window.window && Window.window.visibility === Window.Maximized ? qsTr("Восстановить") : qsTr("Развернуть")
            onClicked: bar.toggleMaximized()
        }
        IconButton {
            iconName: "close"
            implicitWidth: 42
            tip: qsTr("Закрыть (хаб продолжит работать)")
            hoverColour: "#c42b1c"
            hoverTint: "#ffffff"
            onClicked: Window.window.close()
        }
    }
}
