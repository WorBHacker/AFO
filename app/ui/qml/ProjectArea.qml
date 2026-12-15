import QtQuick

// (66.7) A place's project: its overview or a file (ProjectView), its terminals under it. Made for the place in a QML
// context of its own (app/ui/areas.py), where `Projects` is the place's open project and `Editor` its view of the
// window's editor: two projects side by side, or two files of one. The terminals' panel stands in the area of the
// project the window serves - the active one in «Проекты»: a terminal is shown in one place.
Item {
    id: place
    objectName: "projectPlace"
    anchors.fill: parent
    signal addRequested()
    signal settingsRequested()
    signal cardEditRequested(string text, bool draft)
    signal exportRequested(Item anchor)
    property alias editorHost: projectView.editorHost

    ProjectView {
        id: projectView
        width: parent.width
        height: parent.height - (terminalPanel.visible ? terminalPanel.height : 0)
        onAddRequested: place.addRequested()
        onSettingsRequested: place.settingsRequested()
        onCardEditRequested: (text, draft) => place.cardEditRequested(text, draft)
        onExportRequested: (anchor) => place.exportRequested(anchor)
    }
    TerminalPanel {
        id: terminalPanel
        visible: Projects === App.servedProjects && Projects.currentId !== "" && Terminals.panelOpen
        anchors.bottom: parent.bottom
        width: parent.width
        height: Math.min(Terminals.panelHeight, parent.height - 160)
    }
}
