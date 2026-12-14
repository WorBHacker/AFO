import QtQuick
import QtQuick.Controls.Basic

// One choice out of a few (Design.md, Д1.8): the options lie on one track, the chosen one is a light plate on it, the
// others are words without frames of their own - as a choice in Xcode (З33: a row of three or four frames, the chosen
// one only lavender-edged on nearly the same tone, four such rows one under another). A row that wraps has a track for
// each of its lines. `quiet` - a filter under a page's tabs: words alone, the chosen one lavender (two levels, two
// looks). options [{id, name}, a `tip` if it has one - said on hover, the button's words muted], `value` is the chosen
// id. A click only says `picked`: the owner changes what `value` is bound to (or, keeping the choice itself, sets
// `value`). Writing `value` here would cut the owner's binding - the program's own change of the choice would no
// longer show (the fix after 0.1.15: «Поиск» stayed lit over «Подборка»).
// Д15.8 (the user, 2026-12-10: «нужно сделать так чтобы при нажатие на другой кнопку оно плавно перетекало как вода а не
// резкий телепортатция»): the row has ONE plate, and it flows to the option chosen - the end of it that is ahead runs
// first, the end behind catches up, so on its way the plate is stretched towards the new choice and draws in there.
// Each option had a plate of its own that came and went at once. Laid out anew (the window's width, other words) the
// plate stands where its option is, at once; so it does with less motion asked, and when the choice is on another line.
// The options are laid out by a row of their own inside (a row that lays its children out hides one of no size, and
// would give the plate a place among the options): as wide as its options in one line, unless its owner gives it less.
Item {
    id: segmented
    property var options: []
    property string value
    property bool quiet: false
    signal picked(string id)
    // laid out anew: where each line of the track starts and ends is read again
    property int laid: 0
    readonly property real spacing: Theme.gap.xs
    // its options in one line
    readonly property real natural: {
        let wide = 0
        for (let i = 0; i < optionList.count; i++) {
            const one = optionList.itemAt(i)
            wide += (one ? one.implicitWidth : 0) + (i > 0 ? spacing : 0)
        }
        return wide
    }
    implicitWidth: natural
    implicitHeight: row.implicitHeight
    onValueChanged: plate.follow(true)
    Component.onCompleted: plate.follow(false)

    // the track and the plate lie under the options' words
    Item {
        id: under
        Repeater {  // an option's piece of the track, over the gap to the next option too: the track is a capsule
            model: segmented.quiet ? 0 : optionList.count
            delegate: Rectangle {
                required property int index
                readonly property Item option: segmented.laid >= 0 ? optionList.itemAt(index) : null
                objectName: "segmentTrack"
                visible: option !== null
                x: option ? option.x : 0
                y: option ? option.y : 0
                width: option ? option.width + (option.last ? 0 : segmented.spacing) : 0
                height: option ? option.height : 0
                color: Theme.p.segment_track
                topLeftRadius: option && option.first ? height / 2 : 0
                bottomLeftRadius: option && option.first ? height / 2 : 0
                topRightRadius: option && option.last ? height / 2 : 0
                bottomRightRadius: option && option.last ? height / 2 : 0
            }
        }
        Bead {  // the chosen one's plate: a bead of glass on the track (Д15.3, Д15.7), lighter at its top
            id: plate
            objectName: "segmentPlate"
            readonly property real inset: Theme.gap.xxs
            property Item option: null  // the one it stands on, or is on its way to
            readonly property bool plate: option !== null && !segmented.quiet
            property real leftEdge: 0
            property real rightEdge: 0
            visible: option !== null  // nothing chosen: no plate (`plate` here is this item itself, not its property)
            x: leftEdge
            width: Math.max(0, rightEdge - leftEdge)
            fill: Qt.lighter(Theme.p.segment_on, 1.1)
            low: Qt.darker(Theme.p.segment_on, 1.06)
            edge: Theme.p.hairline_strong
            lit: option !== null && option.hovered

            // to the option chosen now: flowing when the choice itself changed (`chosenAnew`), at once otherwise
            function follow(chosenAnew) {
                let chosen = null
                for (let i = 0; i < optionList.count; i++) {
                    const one = optionList.itemAt(i)
                    // by the value itself: told of a new value, the options' own `chosen` are not yet read anew
                    if (one && one.modelData.id === segmented.value)
                        chosen = one
                }
                const before = option
                option = chosen
                if (!chosen)
                    return
                const left = chosen.x + inset, right = chosen.x + chosen.width - inset
                const flows = chosenAnew && before !== null && before !== chosen && !Theme.still && !segmented.quiet
                              && Math.abs(before.y - chosen.y) < 1 && width > 0
                y = chosen.y + inset
                height = chosen.height - 2 * inset
                if (!flows) {
                    if (ahead.running || behind.running) {  // on its way, and the row was laid out anew: on to the end
                        ahead.to = ahead.property === "rightEdge" ? right : left
                        behind.to = behind.property === "rightEdge" ? right : left
                        return
                    }
                    leftEdge = left
                    rightEdge = right
                    return
                }
                const toTheRight = left > leftEdge
                ahead.stop()
                behind.stop()
                ahead.property = toTheRight ? "rightEdge" : "leftEdge"
                ahead.to = toTheRight ? right : left
                behind.property = toTheRight ? "leftEdge" : "rightEdge"
                behind.to = toTheRight ? left : right
                ahead.start()
                behind.start()
            }
            NumberAnimation { id: ahead; target: plate; duration: Theme.move.normal; easing.type: Easing.OutCubic }
            NumberAnimation { id: behind; target: plate; duration: Theme.move.slow; easing.type: Easing.InOutCubic }
        }
    }

    Flow {
        id: row
        width: parent.width
        spacing: segmented.spacing
        onPositioningComplete: { segmented.laid++; plate.follow(false) }
        Repeater {
            id: optionList
            model: segmented.options
            delegate: AbstractButton {
                id: option
                required property var modelData
                required property int index
                readonly property bool chosen: modelData.id === segmented.value
                readonly property bool first: segmented.laid >= 0 && x < 1
                readonly property bool last: {
                    const next = segmented.laid >= 0 && index + 1 < optionList.count ? optionList.itemAt(index + 1) : null
                    return !next || next.x < 1
                }
                implicitHeight: 30
                implicitWidth: Math.ceil(label.implicitWidth) + 22  // whole points: no seam between pieces of the track
                hoverEnabled: true
                onClicked: segmented.picked(modelData.id)
                ToolTip.visible: hovered && !!option.modelData.tip
                ToolTip.delay: 500
                ToolTip.text: option.modelData.tip || ""
                background: Item {
                    Bead {  // under the mouse - a lighter ground; the chosen one has the row's plate under it
                        objectName: "segmentHover"
                        readonly property color tone: option.hovered && (segmented.quiet || !option.chosen)
                                                      ? Theme.p.item_hover : "transparent"
                        anchors.fill: parent
                        anchors.margins: segmented.quiet ? 0 : Theme.gap.xxs
                        fill: tone
                        low: tone
                        lit: option.hovered
                    }
                }
                contentItem: Text {
                    id: label
                    text: option.modelData.name
                    color: segmented.quiet ? (option.chosen ? Theme.p.accent : Theme.p.text_soft)
                           : option.chosen ? Theme.p.text : option.modelData.tip ? Theme.p.muted : Theme.p.text_soft
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
            }
        }
    }
}
