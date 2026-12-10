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
Flow {
    id: segmented
    property var options: []
    property string value
    property bool quiet: false
    signal picked(string id)
    // laid out anew: where each line of the track starts and ends is read again
    property int laid: 0
    spacing: Theme.gap.xs
    onPositioningComplete: laid++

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
                Rectangle {  // its piece of the track, over the gap to the next option too
                    objectName: "segmentTrack"
                    visible: !segmented.quiet
                    width: parent.width + (option.last ? 0 : segmented.spacing)
                    height: parent.height
                    color: Theme.p.segment_track
                    topLeftRadius: option.first ? Theme.radius.md : 0
                    bottomLeftRadius: option.first ? Theme.radius.md : 0
                    topRightRadius: option.last ? Theme.radius.md : 0
                    bottomRightRadius: option.last ? Theme.radius.md : 0
                }
                Rectangle {  // the chosen one's plate; under the mouse - a lighter ground
                    id: chosenPlate
                    objectName: "segmentPlate"
                    readonly property bool plate: option.chosen && !segmented.quiet
                    anchors.fill: parent
                    anchors.margins: segmented.quiet ? 0 : Theme.gap.xxs
                    radius: Theme.radius.md - (segmented.quiet ? 0 : Theme.gap.xxs)
                    color: plate ? Theme.p.segment_on : option.hovered ? Theme.p.item_hover : "transparent"
                    // the plate is a lit glass drop on the track (Д15.3): lighter at the top than at the bottom
                    gradient: plate ? fill : null
                    border.width: plate ? 1 : 0
                    border.color: Theme.p.hairline_strong
                    Gradient {
                        id: fill
                        GradientStop { position: 0; color: Qt.lighter(chosenPlate.color, 1.1) }
                        GradientStop { position: 1; color: Qt.darker(chosenPlate.color, 1.06) }
                    }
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
