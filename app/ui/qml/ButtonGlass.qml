import QtQuick

// The glass of a button that is not a PlainButton (Design.md, Д15.8; the user, 2026-12-10: «я сказал все интерактивные
// кнопки долны быть стклянными»): the side panel's «Новый чат» and a project's picker, the title's search and its
// capsule, a tab of the terminal, a small switch of a search, a block of code's «Копировать». They were flat cards and
// flat rows. The same bead as a PlainButton's ordinary kind (Bead.qml): see-through over what it lies on, lighter at
// its top than at its bottom, a hairline round it, its rim lit - brighter under the mouse; under the mouse or held
// down it is lit evenly. `chosen` - a tab that is open, a switch that is on: a lit plate. `quiet` - nothing at rest:
// glass only under the mouse, held down, or chosen; no hairline of its own unless its owner names one (`line`).
Bead {
    property bool hovered: false
    property bool down: false
    property bool chosen: false
    property bool quiet: false
    property color line: quiet ? "transparent" : Theme.p.hairline_strong
    readonly property color tone: down || chosen ? Theme.p.item_selected : hovered ? Theme.p.item_hover : "transparent"
    readonly property bool glass: !quiet || hovered || down || chosen
    readonly property color upper: Qt.tint(Theme.p.glass_button, tone)
    fill: glass ? upper : "transparent"
    low: !glass ? "transparent" : hovered || down || chosen ? upper : Theme.p.glass_button_low
    edge: glass ? line : "transparent"
    lit: hovered
}
