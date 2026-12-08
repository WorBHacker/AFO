import QtQuick

// A soft shadow without shader effects (the software renderer has none), under the item it is put in: one picture
// (app/ui/ground.py, Д1.3) stretched round it - the nine translucent rounded layers it was before, drawn once and not
// each frame. Its corners are its owner's.
BorderImage {
    readonly property int corner: Math.round(parent && parent.radius !== undefined ? parent.radius : Theme.radius.lg)
    z: -1
    anchors.fill: parent
    // the picture's reach beyond its owner (ground.SHADOW_SIDE, _TOP, _BOTTOM)
    anchors.leftMargin: -18
    anchors.rightMargin: -18
    anchors.topMargin: -12
    anchors.bottomMargin: -24
    border.left: 18 + corner + 2
    border.right: 18 + corner + 2
    border.top: 12 + corner + 2
    border.bottom: 24 + corner + 2
    source: "image://ground/shadow/" + corner + "/" + (Theme.dark ? "dark" : "light")
}
