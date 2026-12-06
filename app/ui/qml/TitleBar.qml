import QtQuick
import QtQuick.Controls.Basic

// The window's own title bar: the chat's title (or the project's, with its git state), the command search, the
// feed, the window buttons. Drag it to move the window, double-click to maximize.
Item {
    id: bar
    signal searchRequested()
    signal feedRequested()
    signal approvalsRequested()
    signal agentsRequested()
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
        x: 24
        width: Math.max(0, search.x - 48)
        anchors.verticalCenter: parent.verticalCenter
        spacing: Theme.gap.hair
        Text {
            width: parent.width
            text: App.showProjectChat ? App.currentTitle
                  : App.mode === "projects" ? (Projects.currentName || qsTr("Проекты"))
                  : App.mode === "agent" ? (Autonomy.task.goal || qsTr("Автономный агент"))
                  : App.mode === "studio" ? qsTr("Студия") : App.currentTitle
            elide: Text.ElideRight
            color: Theme.p.text
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.lg
            font.weight: Font.DemiBold
        }
        Text {
            width: parent.width
            visible: text !== ""
            text: App.mode === "agent" ? (Autonomy.task.statusLabel ? Autonomy.task.statusLabel + (Autonomy.task.progress ? qsTr(" · шаги %1").arg(Autonomy.task.progress) : "") : qsTr("новая задача"))
                  : App.showProjectChat ? [Projects.currentName, App.currentMeta].filter(s => !!s).join(" · ")
                  : App.mode === "studio" ? qsTr("картинки и видео — локальными моделями")
                  : App.mode !== "projects" ? App.currentMeta
                  : Projects.currentId ? [Projects.git.summary, Projects.processesSummary].filter(s => !!s).join(" · ") : ""
            elide: Text.ElideRight
            color: Theme.p.faint
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
        }
    }

    AbstractButton {
        id: search
        objectName: "titleSearch"
        // centred in the bar, as long as the buttons on the right leave room for that
        x: Math.min((parent.width - width) / 2, buttons.x - width - 12)
        anchors.verticalCenter: parent.verticalCenter
        width: Math.min(360, parent.width - 520)
        height: 32
        hoverEnabled: true
        onClicked: bar.searchRequested()
        background: Rectangle {
            radius: Theme.radius.md
            color: Theme.p.card
            border.color: search.hovered ? Theme.p.hairline_strong : Theme.p.hairline
        }
        contentItem: Item {
            Row {
                x: 10
                anchors.verticalCenter: parent.verticalCenter
                spacing: Theme.gap.md
                Icon { name: "search"; size: 15; anchors.verticalCenter: parent.verticalCenter }
                Text {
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
    }

    Row {
        id: buttons
        objectName: "titleButtons"
        anchors.right: parent.right
        anchors.rightMargin: 4
        anchors.verticalCenter: parent.verticalCenter
        spacing: Theme.gap.xxs
        IconButton {
            id: approvals
            objectName: "approvalsButton"
            visible: Approvals.count > 0 || Approvals.blockedCount > 0
            iconName: "shield"
            implicitWidth: 38
            tint: Approvals.count > 0 ? Theme.p.warn : Theme.p.muted
            tip: Approvals.count > 0 ? qsTr("Ждут подтверждения: %1 — кто ждёт (Ctrl+Shift+A)").arg(Approvals.count)
                                     : qsTr("Недавно заблокировано: %1 (Ctrl+Shift+A)").arg(Approvals.blockedCount)
            onClicked: bar.approvalsRequested()
            Rectangle {
                visible: Approvals.count > 0
                x: parent.width - width - 4
                y: 5
                width: Math.max(16, count.implicitWidth + 8)
                height: 16
                radius: height / 2
                color: Theme.p.warn
                Text {
                    id: count
                    anchors.centerIn: parent
                    text: Approvals.count
                    color: Theme.p.on_accent
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.xs
                    font.weight: Font.DemiBold
                }
            }
        }
        IconButton { objectName: "provingButton"; iconName: "flask"; implicitWidth: 38; tip: qsTr("Полигон: задания и экзамен моделей"); onClicked: Proving.open() }
        IconButton { objectName: "agentsButton"; iconName: "agent"; implicitWidth: 38; tip: qsTr("Агенты (Ctrl+Shift+G)"); onClicked: bar.agentsRequested() }
        IconButton { iconName: "activity"; implicitWidth: 38; tip: qsTr("Лента событий (Ctrl+E)"); onClicked: bar.feedRequested() }
        Rectangle { width: 1; height: 18; color: Theme.p.hairline; anchors.verticalCenter: parent.verticalCenter }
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

    Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Theme.p.hairline }
}
