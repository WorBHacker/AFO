import QtQuick

// (66.8) A place's Studio: its form and its canvas (StudioView), made for the place in a QML context of its own
// (app/ui/areas.py), where `Visual` is the place's: two Studios side by side, each its own description and its own
// picture or video on its canvas; the queue, the models and «Последние» are everyone's. «Режиссёр», «Аудио» and a job
// on a canvas are shown in one area at a time. It stands in the host of its place's area (PaneArea.qml) while that
// shows the Studio.
Item {
    id: place
    objectName: "studioPlace"
    anchors.fill: parent
    // the navigator's empty room, in the area's points (PaneArea.navigatorRoom): alone in the work area the form stands
    // there (Д4.1), in the Studio's own points; (66.5) beside another area - in a column of its own at the area's left
    property rect room: Qt.rect(0, 0, 0, 0)
    readonly property bool alone: App.paneCount === 1
    readonly property int column: 280  // the Studio's narrowest navigator (controller.MODE_SIDEBAR)

    StudioView {  // 48.7а: pictures and videos
        x: place.alone ? 0 : place.column
        width: parent.width - x
        height: parent.height
        side: place.alone ? place.room : Qt.rect(-place.column, 0, place.column, height)
    }
}
