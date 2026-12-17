import QtQuick
import QtQuick.Controls.Basic

// A page of the settings window (Design.md, Д2.1): what was a sheet sliding in from the right is a page inside the
// window in the middle. It keeps a sheet's ways: `open()` shows the window on it, `close()` closes the window,
// `opened` while it is the page seen, `aboutToShow` as it is about to be seen (its data asked of the hub), `shown` once
// it is (a sheet's `opened` - an item cannot have a signal and a property of one name), `closed` when it is not seen
// any more - another page chosen or the window closed: «Подключения» lock their keys then. `backTo`: the page it was
// opened from - an arrow by the title goes back. `backAct`: a step back inside the page itself (a model's variants
// open in «Установка моделей») - while it is set that one arrow does it, said by `backTip`: no second «Назад» in the
// page. Its content is a column, as a sheet's.
Item {
    id: page
    property string title
    property string iconName
    property var backTo: null
    property var backAct: null
    property string backTip
    // the window's list of sections: the button's name, a dot when something here wants the person
    property string navName
    property bool warn: false
    property var window: null  // set by the window it is put in
    default property alias content: body.data
    // (Д16.2) the page's own closing buttons: under what scrolls, always in sight - at the scroll's end «Позже» and
    // «Готово» of the first run stood cut in half by the window's edge
    property alias footer: foot.data
    readonly property Item contentItem: page
    readonly property bool current: !!window && window.page === page && window.visible
    readonly property bool opened: current && window.opened
    // how tall it would be whole: the window takes it, within its limits (Design.md, Д2.7)
    readonly property real wants: head.height + body.height + 32 + foot.height

    signal aboutToShow()
    signal shown()
    signal closed()

    function open() { if (window) window.show(page) }
    function close() { if (window) window.close() }
    // scrolls the page so that one of its items shows at the top; laid out first, the inner columns before the outer:
    // a page just opened has not been drawn yet (the settings' search, Д2.6)
    function reveal(item) {
        for (let p = item.parent; p; p = p.parent) {
            if (typeof p.forceLayout === "function")
                p.forceLayout()
            if (p === body)
                break
        }
        const y = item.mapToItem(body, 0, 0).y
        flick.contentY = Math.max(0, Math.min(y - 8, flick.contentHeight - flick.height))
    }

    onCurrentChanged: if (current) aboutToShow()
    onOpenedChanged: opened ? shown() : closed()

    anchors.fill: parent
    visible: !!window && (window.page === page || window.probe === page)  // `probe`: the search looks (Д2.6)

    Item {
        id: head
        width: parent.width
        height: 60
        Row {
            id: headRow
            x: page.backTo || page.backAct ? 10 : 24
            anchors.verticalCenter: parent.verticalCenter
            spacing: Theme.gap.lg
            IconButton {
                objectName: "sheetBack"
                visible: !!page.backTo || !!page.backAct
                iconName: "back"
                tip: page.backAct ? page.backTip : qsTr("Назад: %1").arg(page.backTo ? page.backTo.title : "")
                anchors.verticalCenter: parent.verticalCenter
                onClicked: page.backAct ? page.backAct() : page.backTo.open()
            }
            Icon { name: page.iconName; size: 18; tint: Theme.p.text; anchors.verticalCenter: parent.verticalCenter }
            Text {
                width: Math.max(0, Math.min(implicitWidth, closeButton.x - headRow.x - x - 8))
                elide: Text.ElideRight
                text: page.title
                color: Theme.p.text
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.xl
                font.weight: Font.DemiBold
                anchors.verticalCenter: parent.verticalCenter
            }
        }
        IconButton {
            id: closeButton
            objectName: "sheetClose"
            iconName: "close"
            tip: qsTr("Закрыть (Esc)")
            anchors.right: parent.right
            anchors.rightMargin: 14
            anchors.verticalCenter: parent.verticalCenter
            onClicked: page.close()
        }
    }
    Flickable {
        id: flick
        objectName: "sheetFlick"
        y: head.height
        width: parent.width
        height: parent.height - head.height - foot.height
        contentHeight: body.height + 32
        boundsBehavior: Flickable.StopAtBounds
        clip: true
        // what scrolls goes out softly under the title and at the bottom (EdgeFade.qml, Д15.7)
        layer.enabled: Theme.effects
        layer.effect: EdgeFade { scrolled: flick }
        EdgeShade { parent: flick; scrolled: flick; tone: onFrost }  // the processor's (Д15.8)
        ScrollBar.vertical: ThinScrollBar {}
        Column {
            id: body
            x: 24
            width: parent.width - 48
            spacing: Theme.gap.xl
        }
    }
    Column {
        id: foot
        objectName: "sheetFoot"
        x: 24
        y: parent.height - height
        width: parent.width - 48
        topPadding: children.length ? Theme.gap.md : 0
        bottomPadding: children.length ? 16 : 0
    }
}
