import QtQuick
import QtQuick.Controls.Basic

// Budgets (D12) as cards with a bar and where the warning starts on it; a form to add or change one. In rows and cards
// as the settings (Design.md, Д3.7б, З39): the introduction and the month's forecast one line each and «Подробнее»; the
// form a card of rows - each field named on its left, the choices on the right; the models of 30 days a card of rows.
WindowSheet {  // a window in the middle (Д3.4)
    id: sheet
    objectName: "budgetsSheet"
    title: qsTr("Бюджеты")
    iconName: "wallet"

    property bool saving: false

    function startNew() {
        form.budgetId = -1
        scopes.value = "total:"
        periods.value = "month"
        soft.text = ""
        hard.text = ""
        actions.value = "ask"
        form.error = ""
        form.visible = true
    }
    function edit(card) {
        form.budgetId = card.id
        scopes.value = card.scopeKey
        periods.value = card.period
        soft.text = card.soft
        hard.text = card.hard
        actions.value = card.action
        form.error = ""
        form.visible = true
    }

    Connections {
        target: App
        function onBudgetError(message) { sheet.saving = false; form.error = message; form.visible = true }
        function onBudgetsChanged() { if (sheet.saving) { sheet.saving = false; form.visible = false } }
    }
    onClosed: form.visible = false
    onAboutToShow: App.loadStats()

    FoldNote {
        text: qsTr("Считаются только платные модели — локальные бесплатны. Порог даёт уведомление; после лимита платный запрос уходит только с вашего подтверждения или не уходит вовсе.")
        color: Theme.p.muted
    }

    Text {  // whole, in two lines if need be: folded to one, its point - the month's end - was cut away (Д16.2)
        objectName: "forecast"
        width: parent.width
        visible: text !== ""
        text: App.forecastText
        wrapMode: Text.Wrap
        lineHeight: 1.25
        color: Theme.p.text_soft
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.md
    }

    Repeater {
        model: App.budgetItems
        delegate: Rectangle {
            id: card
            required property var modelData
            width: parent.width
            height: cardColumn.height + 28
            radius: Theme.radius.lg
            color: Theme.p.card
            border.color: modelData.state === "hard" ? Theme.p.error_line
                          : modelData.state === "soft" ? Theme.p.warn : Theme.p.hairline
            Column {
                id: cardColumn
                x: 16
                y: 14
                width: parent.width - 32
                spacing: Theme.gap.lg
                Item {
                    width: parent.width
                    height: 22
                    Text {
                        width: Math.max(0, Math.min(implicitWidth, parent.width - 170))
                        elide: Text.ElideRight
                        text: card.modelData.title
                        color: Theme.p.text
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.md
                        font.weight: Font.DemiBold
                        anchors.verticalCenter: parent.verticalCenter
                    }
                    Row {
                        anchors.right: parent.right
                        anchors.verticalCenter: parent.verticalCenter
                        spacing: Theme.gap.xxs
                        Rectangle {
                            visible: card.modelData.state !== "ok"
                            height: 20
                            width: badge.implicitWidth + 12
                            radius: Theme.radius.sm
                            color: "transparent"
                            border.color: card.modelData.state === "hard" ? Theme.p.error : Theme.p.warn
                            anchors.verticalCenter: parent.verticalCenter
                            Text {
                                id: badge
                                anchors.centerIn: parent
                                text: card.modelData.state === "hard" ? qsTr("лимит исчерпан") : qsTr("порог пройден")
                                color: card.modelData.state === "hard" ? Theme.p.error : Theme.p.warn
                                font.family: Theme.uiFont
                                font.pixelSize: Theme.font.xs
                            }
                        }
                        IconButton { iconName: "edit"; tip: qsTr("Изменить"); onClicked: sheet.edit(card.modelData) }
                        IconButton { iconName: "trash"; tip: qsTr("Удалить"); onClicked: App.deleteBudget(card.modelData.id) }
                    }
                }
                Row {
                    spacing: Theme.gap.sm
                    Text {
                        text: card.modelData.spent
                        color: Theme.p.text
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.xl4
                        font.weight: Font.DemiBold
                    }
                    Text {
                        text: card.modelData.limit
                        color: Theme.p.muted
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.md
                        anchors.baseline: parent.children[0].baseline
                    }
                }
                Item {
                    width: parent.width
                    height: 6
                    Rectangle { width: parent.width; height: 6; radius: height / 2; color: Theme.p.hairline }
                    Rectangle {
                        width: parent.width * card.modelData.ratio
                        height: 6
                        radius: height / 2
                        color: card.modelData.state === "hard" ? Theme.p.error
                               : card.modelData.state === "soft" ? Theme.p.warn : Theme.p.accent
                    }
                    Rectangle {
                        visible: card.modelData.softAt >= 0
                        x: parent.width * card.modelData.softAt - 1
                        y: -3
                        width: 2
                        height: 12
                        radius: width / 2
                        color: Theme.p.muted
                    }
                }
                Text {
                    width: parent.width
                    elide: Text.ElideRight
                    text: card.modelData.note
                    color: Theme.p.muted
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                }
            }
        }
    }

    // none yet: the word and the one act in the middle (Design.md, «Правила минимализма», 6)
    Text {
        visible: App.budgetItems.length === 0 && !form.visible
        width: parent.width
        topPadding: 8
        horizontalAlignment: Text.AlignHCenter
        text: qsTr("Бюджетов пока нет — платные модели ничем не ограничены.")
        color: Theme.p.muted
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.md
    }

    PlainButton {
        visible: !form.visible
        anchors.horizontalCenter: parent.horizontalCenter
        kind: App.budgetItems.length === 0 ? "primary" : "plain"  // the window's main act while there is none
        iconName: "plus"
        text: qsTr("Добавить бюджет")
        onClicked: sheet.startNew()
    }

    // the form: a card of rows - what it covers, the period, the two limits, what happens after the hard one
    Column {
        id: form
        property int budgetId: -1
        property string error
        visible: false
        width: parent.width
        spacing: Theme.gap.xl

        SettingCard {
            title: form.budgetId >= 0 ? qsTr("Изменить бюджет") : qsTr("Новый бюджет")
            SettingRow {
                id: scopeRow
                title: qsTr("Для чего")
                hint: qsTr("Все платные модели вместе или один поставщик")
                below: App.budgetScopes.length > 2  // the providers that have paid models: a long row under the words
                Segmented {
                    id: scopes
                    objectName: "budgetScope"
                    width: scopeRow.below ? parent.width : undefined  // on the right: as wide as its words
                    options: App.budgetScopes
                    onPicked: (id) => scopes.value = id
                }
            }
            SettingRow {
                title: qsTr("Период")
                hint: qsTr("За какое время копятся расходы")
                Segmented {
                    id: periods
                    objectName: "budgetPeriod"
                    options: App.budgetPeriods
                    onPicked: (id) => periods.value = id
                }
            }
            SettingRow {
                title: qsTr("Предупредить с, $")
                hint: qsTr("С этой суммы придёт уведомление")
                Field {
                    id: soft
                    width: 96
                    placeholderText: qsTr("нет", "no limit")
                    validator: DoubleValidator { bottom: 0 }
                    Accessible.name: qsTr("Предупредить с, $")
                }
            }
            SettingRow {
                title: qsTr("Лимит, $")
                hint: qsTr("Больше за период не тратится без вашего слова")
                Field {
                    id: hard
                    width: 96
                    placeholderText: qsTr("нет", "no limit")
                    validator: DoubleValidator { bottom: 0 }
                    Accessible.name: qsTr("Лимит, $")
                }
            }
            SettingRow {
                visible: hard.text !== ""
                title: qsTr("После лимита")
                hint: qsTr("Что делать с платным запросом сверх лимита")
                Segmented {
                    id: actions
                    objectName: "budgetAction"
                    options: App.budgetActions
                    onPicked: (id) => actions.value = id
                }
            }
        }
        Text {
            visible: form.error !== ""
            width: parent.width
            text: form.error
            wrapMode: Text.Wrap
            color: Theme.p.error
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
        }
        Row {
            anchors.right: parent.right
            spacing: Theme.gap.md
            PlainButton { text: qsTr("Отмена"); onClicked: form.visible = false }
            PlainButton {
                kind: "primary"
                text: qsTr("Сохранить")
                waitsFor: hard.text !== "" ? hard : soft
                onClicked: {
                    sheet.saving = true
                    form.error = ""
                    App.saveBudget(scopes.value, periods.value, soft.text, hard.text, actions.value)
                }
            }
        }
    }

    // what the hub saw of each model in 30 days (D11): money, errors and agent tasks under its name; the speed under
    // «Подробнее» - numbers for whoever looks for them
    SettingCard {  // (82.4) «Авто»'s day: paid cloud models only within it
        objectName: "autoDayCard"
        SettingRow {
            title: qsTr("«Авто» может тратить в день, $")
            hint: App.autoDayText
            Row {
                spacing: Theme.gap.sm
                Field {
                    id: autoDayField
                    objectName: "autoDayField"
                    width: 90
                    text: App.autoDay
                    placeholderText: qsTr("0")
                    onAccepted: App.setAutoDay(text)
                }
                PlainButton {
                    text: qsTr("Сохранить")
                    onClicked: App.setAutoDay(autoDayField.text)
                }
            }
        }
    }
    SettingCard {
        objectName: "modelStats"
        visible: App.statsRows.length > 0
        title: qsTr("Модели за 30 дней")
        Repeater {
            model: App.statsRows
            delegate: SettingRow {
                required property var modelData
                title: modelData.name
                hint: modelData.more
                warn: modelData.warn
                more: modelData.speed
            }
        }
    }
}
