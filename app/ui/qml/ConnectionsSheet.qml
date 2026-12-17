import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// Connections (D13): the hub's API keys, tokens and addresses behind the user's password. Keys go in and never
// come back out - the sheet shows whether one is set and, while open, its last four characters. A key file (Vertex
// AI's service account, stage 30) is chosen on disk. Closing the sheet locks it; ten minutes without a change lock
// it too.
SettingsPage {
    id: sheet
    objectName: "connectionsSheet"
    title: qsTr("Подключения")
    iconName: "key"
    navName: "settings_connections"
    onAboutToShow: { Services.load(); Mcp.load(); Mail.load(); AgentKeys.load(); Connectors.load() }
    onClosed: { Services.lock(); clearTyped() }

    // what was typed and not saved goes with the closed sheet (the settings' audit, Н33): the sheet lives on, hidden,
    // and a key or a password left in a field was back at the next opening
    signal cleared()
    function clearTyped() {
        first.text = ""; again.text = ""; password.text = ""
        oldPassword.text = ""; newPassword.text = ""; newAgain.text = ""
        mailSection.clear(); keysSection.clear(); mcpSection.clear()
        cleared()
    }

    component Note: Text {
        width: parent.width
        wrapMode: Text.Wrap
        color: Theme.p.muted
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.sm
    }

    // where the keys are kept - said under «Подробнее» of the password's row, whatever its state
    readonly property string kept: Qt.platform.os === "osx"
        ? qsTr("Ключи и токены хранятся в Связке ключей и не выходят из хаба: окно видит только, задан ли ключ. Менять их можно по паролю подключений.")
        : qsTr("Ключи и токены хранятся в диспетчере учётных данных Windows и не выходят из хаба: окно видит только, задан ли ключ. Менять их можно по паролю подключений.")
    readonly property string forgot: qsTr("Забыли пароль — в консоли python -m hub connections reset: он сбросится вместе со всеми сохранёнными подключениями, их нужно будет ввести заново.")

    SettingCard {
        // ---------- the first time: a password ----------
        SettingRow {
            visible: Services.state === "new"
            below: true
            title: qsTr("Придумайте пароль подключений")
            hint: qsTr("Не короче 6 символов")
            more: qsTr("Он нужен, чтобы добавить, заменить или удалить ключ и привязать Telegram.") + " " + sheet.kept
            Column {
                width: parent.width
                spacing: Theme.gap.md
                Field {
                    id: first
                    objectName: "newPassword"
                    width: parent.width
                    echoMode: TextInput.Password
                    placeholderText: qsTr("Пароль")
                }
                Field {
                    id: again
                    objectName: "newPasswordAgain"
                    width: parent.width
                    echoMode: TextInput.Password
                    placeholderText: qsTr("Ещё раз")
                    onAccepted: if (create.enabled) create.clicked()  // clicked() itself fires past `enabled` (Н42 d)
                }
                PlainButton {
                    id: create
                    objectName: "createPassword"
                    kind: "primary"
                    iconName: "lock"
                    text: qsTr("Задать пароль")
                    enabled: !Services.busy
                    waitsFor: first
                    onClicked: { Services.createPassword(first.text, again.text); first.text = ""; again.text = "" }
                }
            }
        }

        // ---------- locked ----------
        SettingRow {
            visible: Services.state === "locked"
            below: true
            title: qsTr("Подключения закрыты")
            hint: qsTr("Откройте их паролем, чтобы менять ключи")
            more: sheet.kept + " " + sheet.forgot
            Row {
                width: parent.width
                spacing: Theme.gap.md
                Field {
                    id: password
                    objectName: "unlockPassword"
                    width: parent.width - open.width - 8
                    echoMode: TextInput.Password
                    placeholderText: qsTr("Пароль подключений")
                    onAccepted: if (open.enabled) open.clicked()
                }
                PlainButton {
                    id: open
                    objectName: "unlock"
                    kind: "primary"
                    iconName: "lock"
                    text: qsTr("Открыть")
                    enabled: !Services.busy
                    waitsFor: password
                    onClicked: { Services.unlock(password.text); password.text = "" }
                }
            }
        }

        // ---------- open ----------
        SettingRow {
            visible: Services.state === "open"
            title: qsTr("Открыто")
            hint: qsTr("Закроется через 10 минут без изменений")
            more: sheet.kept
            PlainButton { iconName: "lock"; text: qsTr("Закрыть сейчас"); onClicked: Services.lock() }
        }

        // ---------- the hub has not said yet ----------
        SettingRow {
            visible: Services.state === "loading"
            title: qsTr("Читаю подключения…")
            waiting: true
        }
    }

    Text {
        objectName: "storageWarning"
        visible: Services.storageWarning !== ""
        width: parent.width
        wrapMode: Text.Wrap
        text: Services.storageWarning
        color: Theme.p.error
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.md
    }

    Text {
        objectName: "connectionsError"
        visible: Services.error !== ""
        width: parent.width
        wrapMode: Text.Wrap
        text: Services.error
        color: Theme.p.error
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.md
    }

    // ---------- the subscriptions: no key and no password of the hub's - each is signed in to in its own program ----
    SettingCard {
        objectName: "subscriptionsCard"
        title: qsTr("Подписки")
        Repeater {
            model: Subscriptions.rows.length
            delegate: SettingRow {
                id: plan
                required property int index
                readonly property var row: Subscriptions.rows[index]
                objectName: "subscription_" + row.id
                title: row.title
                hint: row.state
                more: row.more
                Row {
                    spacing: Theme.gap.md
                    PlainButton {
                        objectName: "getProgram_" + plan.row.id
                        visible: !plan.row.ok
                        text: qsTr("Где взять")
                        onClicked: Subscriptions.openSite(plan.row.id)
                    }
                    PlainButton {
                        objectName: "checkProgram_" + plan.row.id
                        iconName: "refresh"
                        text: qsTr("Проверить")
                        enabled: !Subscriptions.busy
                        onClicked: Subscriptions.check(plan.row.id)
                    }
                }
            }
        }
    }

    // ---------- the connections ----------
    // (step О9) rows changed in place, by name: a list handed over whole made every row anew at a row's change, and
    // what was typed in another row's field went
    SettingCard {
        title: qsTr("Ключи и адреса")
        Repeater {
            model: Services.itemModel
            delegate: Column {
                id: entry
                required property var row
                readonly property bool settingRow: true  // the settings' search finds it by its title (Д2.6)
                readonly property string title: row.title || ""
                readonly property string hint: row.purpose || ""
                readonly property string more: ""
                x: 16
                width: (parent ? parent.width : 400) - 32
                spacing: Theme.gap.sm
                topPadding: entry.y > 0 ? 0 : 14  // below the hairline of the one above
                bottomPadding: 14

                Rectangle { visible: entry.y > 0; width: parent.width; height: 1; color: Theme.p.hairline }
                Item { visible: entry.y > 0; width: 1; height: 6 }
                Row {
                    spacing: Theme.gap.md
                    Text {
                        id: entryTitle
                        width: Math.max(0, Math.min(implicitWidth, entry.width * 0.7))
                        elide: Text.ElideRight
                        text: entry.row.title
                        color: Theme.p.text
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.md
                    }
                    Rectangle {
                        width: 7; height: 7; radius: height / 2
                        color: entry.row.set ? Theme.p.ok : Theme.p.faint
                        anchors.verticalCenter: parent.verticalCenter
                    }
                    Text {
                        width: Math.max(0, Math.min(implicitWidth, entry.width - entryTitle.width - 23))
                        elide: Text.ElideRight
                        text: entry.row.status
                        color: Theme.p.text_soft
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.md
                        anchors.verticalCenter: parent.verticalCenter
                    }
                }
                Note { text: entry.row.purpose }
                Text {
                    text: qsTr("Где взять →")
                    color: Theme.p.accent
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: Services.openSite(entry.row.name)
                    }
                }
                PlainButton {
                    objectName: "pickFile_" + entry.row.name
                    visible: Services.state === "open" && entry.row.file
                    kind: "primary"
                    iconName: "folder"
                    text: entry.row.set ? qsTr("Заменить файл ключа…") : qsTr("Выбрать файл ключа…")
                    enabled: !Services.busy
                    onClicked: { keyFile.connection = entry.row.name; keyFile.open() }
                }
                Row {
                    visible: Services.state === "open" && !entry.row.file
                    width: parent.width
                    spacing: Theme.gap.md
                    Field {
                        id: value
                        objectName: "value_" + entry.row.name
                        width: parent.width - save.width - 8
                        echoMode: entry.row.secret ? TextInput.Password : TextInput.Normal
                        placeholderText: entry.row.set ? qsTr("Новое значение, чтобы заменить") : entry.row.hint
                        onAccepted: if (save.enabled) save.clicked()
                        Connections { target: sheet; function onCleared() { value.text = "" } }
                        // emptied when the hub has it: a refused save (the ticket lapsed) keeps the key typed (Н34)
                        Connections {
                            target: Services
                            function onSaved(name) { if (name === entry.row.name) value.text = "" }
                        }
                    }
                    PlainButton {
                        id: save
                        objectName: "save_" + entry.row.name
                        kind: "primary"
                        text: qsTr("Сохранить")
                        enabled: !Services.busy
                        waitsFor: value
                        onClicked: Services.save(entry.row.name, value.text)
                    }
                }
                Flow {
                    visible: Services.state === "open" && entry.row.set
                    width: parent.width
                    spacing: Theme.gap.md
                    PlainButton {
                        iconName: "refresh"
                        text: qsTr("Проверить")
                        enabled: !Services.busy
                        onClicked: Services.check(entry.row.name)
                    }
                    PlainButton {
                        kind: "danger"
                        iconName: "trash"
                        text: qsTr("Удалить")
                        onClicked: Services.remove(entry.row.name)
                    }
                    PlainButton {
                        objectName: "chooseModels"
                        visible: entry.row.choose
                        iconName: "cpu"
                        text: qsTr("Модели…")
                        onClicked: Services.openModels(entry.row.name)
                    }
                    PlainButton {
                        visible: entry.row.telegram
                        iconName: "chat"
                        text: Services.telegramLinked ? qsTr("Привязать другой чат") : qsTr("Привязать чат")
                        onClicked: Services.linkTelegram()
                    }
                    PlainButton {
                        visible: entry.row.telegram && Services.telegramLinked
                        text: qsTr("Отвязать")
                        onClicked: Services.unlinkTelegram()
                    }
                }
                Column {
                    objectName: "modelChooser"
                    visible: Services.state === "open" && Services.choosing === entry.row.name
                    width: parent.width
                    spacing: Theme.gap.sm
                    Field {
                        width: parent.width
                        placeholderText: qsTr("Поиск: например, deepseek, gpt, qwen coder")
                        onTextChanged: Services.filterModels(text)
                    }
                    Note { text: Services.choicesNote; leftPadding: choicesDots.room; WaitDots { id: choicesDots } }
                    Repeater {
                        model: Services.choosing === entry.row.name ? Services.choices : []
                        delegate: AbstractButton {
                            id: choice
                            required property var modelData
                            width: parent ? parent.width : 400
                            implicitHeight: 40
                            hoverEnabled: true
                            onClicked: Services.toggleModel(modelData.id)
                            background: Rectangle { radius: Theme.radius.md; color: choice.hovered ? Theme.p.item_hover : "transparent" }
                            contentItem: Item {
                                Rectangle {
                                    x: 6
                                    width: 14
                                    height: 14
                                    radius: Theme.radius.xs
                                    anchors.verticalCenter: parent.verticalCenter
                                    color: choice.modelData.picked ? Theme.p.accent : "transparent"
                                    border.color: choice.modelData.picked ? Theme.p.accent : Theme.p.hairline_strong
                                    Icon {
                                        anchors.centerIn: parent
                                        visible: choice.modelData.picked
                                        name: "check"
                                        size: 11
                                        tint: Theme.p.on_accent
                                    }
                                }
                                Column {
                                    x: 28
                                    width: parent.width - 32
                                    anchors.verticalCenter: parent.verticalCenter
                                    Text {
                                        width: parent.width
                                        elide: Text.ElideRight
                                        text: choice.modelData.name
                                        color: Theme.p.text
                                        font.family: Theme.uiFont
                                        font.pixelSize: Theme.font.md
                                    }
                                    Text {
                                        width: parent.width
                                        elide: Text.ElideRight
                                        text: choice.modelData.note
                                        color: Theme.p.faint
                                        font.family: Theme.uiFont
                                        font.pixelSize: Theme.font.xs
                                    }
                                }
                            }
                        }
                    }
                    Row {
                        spacing: Theme.gap.md
                        PlainButton {
                            objectName: "saveModels"
                            kind: "primary"
                            text: qsTr("Сохранить выбор (%1)").arg(Services.pickedCount)
                            enabled: !Services.busy
                            onClicked: Services.saveModels()
                        }
                        PlainButton { text: qsTr("Отмена"); onClicked: Services.closeModels() }
                    }
                }
                Text {
                    visible: entry.row.note !== ""
                    width: parent.width
                    wrapMode: Text.Wrap
                    text: entry.row.note
                    leftPadding: entryDots.room
                    WaitDots { id: entryDots }
                    color: entry.row.noteOk ? Theme.p.ok : Theme.p.error
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                }
                Text {
                    visible: entry.row.telegram && (Services.linkCode !== "" || entry.row.set)
                    width: parent.width
                    wrapMode: Text.Wrap
                    textFormat: Text.StyledText
                    text: Services.linkCode !== ""
                          ? qsTr("Отправьте своему боту в Telegram: <b>/link %1</b> — код действует 10 минут").arg(Services.linkCode)
                          : Services.telegramLinked ? qsTr("Чат привязан: подтверждения приходят и на телефон")
                                                       : qsTr("Чат не привязан")
                    color: Theme.p.text_soft
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                }
                // (69.9) what the bot does with a message, and what goes to the phone
                Column {
                    objectName: entry.row.telegram ? "telegramSettings" : ""  // each row has it: the bot's is named
                    visible: entry.row.telegram && Services.state === "open" && Services.telegramLinked
                    width: parent.width
                    spacing: Theme.gap.sm
                    Note {
                        width: parent.width
                        text: qsTr("Обычное сообщение боту — вопрос в чат «Telegram» в AFO. /do и задача — задача агенту: сначала план, его подтверждаете вы. /status, /stop, /tasks — что идёт сейчас.")
                    }
                    Flow {
                        width: parent.width
                        spacing: Theme.gap.md
                        Note { text: qsTr("Отвечает в чате:"); height: telegramModel.height; verticalAlignment: Text.AlignVCenter }
                        PlainButton {
                            id: telegramModel
                            objectName: "telegramModel"
                            iconName: "chat"
                            text: Services.telegramModelName
                            enabled: !Services.busy
                            onClicked: { telegramMenu.which = "model"; telegramMenu.anchor = telegramModel; telegramMenu.open() }
                        }
                    }
                    Flow {
                        width: parent.width
                        spacing: Theme.gap.md
                        Note { text: qsTr("Выполняет задачи /do:"); height: telegramAgent.height; verticalAlignment: Text.AlignVCenter }
                        PlainButton {
                            id: telegramAgent
                            objectName: "telegramAgent"
                            iconName: "agent"
                            text: Services.telegramAgentName
                            enabled: !Services.busy
                            onClicked: { telegramMenu.which = "agent"; telegramMenu.anchor = telegramAgent; telegramMenu.open() }
                        }
                    }
                    OnOff {
                        objectName: "telegramNoticesOnly"
                        text: qsTr("В Telegram только уведомления")
                        maxWidth: parent.width
                        checked: Services.telegramNoticesOnly
                        enabled: !Services.busy
                        onSwitched: (on) => Services.setTelegramNoticesOnly(on)
                    }
                    Note {
                        width: parent.width
                        text: qsTr("Ответы, вопросы агента и отчёты остаются в окне AFO, на телефон приходит только «ответ готов» или «ответьте в окне». В чатах и задачах с закрытым проектом так всегда: сообщения бота лежат на серверах Telegram.")
                    }
                    Text {
                        objectName: "telegramWarning"
                        visible: Services.telegramWarning !== ""
                        width: parent.width
                        wrapMode: Text.Wrap
                        text: Services.telegramWarning
                        color: Theme.p.warn
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.sm
                    }
                    PlainButton {
                        objectName: "openTelegramChat"
                        visible: Services.telegramHasChat
                        iconName: "phone"
                        text: qsTr("Открыть чат «Telegram»")
                        onClicked: Services.openTelegramChat()
                    }
                }
            }
        }
    }

    MenuPopup {  // (69.9) the model of the bot's answers, or of its tasks
        id: telegramMenu
        property string which
        menuWidth: 340
        items: Services.telegramChoices
        onChosen: (id) => which === "agent" ? Services.chooseTelegramAgent(id) : Services.chooseTelegramModel(id)
    }

    FileDialog {
        id: keyFile
        property string connection
        title: qsTr("Файл ключа сервисного аккаунта")
        fileMode: FileDialog.OpenFile
        nameFilters: [qsTr("Файл ключа (*.json)")]
        onAccepted: Services.saveFile(connection, selectedFile.toString())
    }

    // ---------- (76.9) the catalog of connections ----------
    SettingCard {
        objectName: "connectorsCard"
        title: qsTr("Каталог подключений")
        SettingRow {
            below: true
            hint: qsTr("Проверенные подключения: версия закреплена, по умолчанию — только чтение")
            more: qsTr("Почта и календарь видны в обычном чате только локальной модели, пока вы не разрешите иначе. Внешний сервер запускает сам AFO — его команда показана целиком; инструменты записи выключены, пока вы не включите «Разрешить запись», и тогда каждое действие — с вашего подтверждения.")
            ConnectorCards { width: parent.width }
        }
    }

    // ---------- the agent's mailbox (9.4b) ----------
    SettingCard {
        title: qsTr("Почта для агента")
        SettingRow {
            below: true
            hint: qsTr("Агент читает письма и отправляет их только после вашего «да»")
            more: qsTr("Любой ящик по IMAP и SMTP с паролем приложения (его делают в настройках почты: Яндекс, Gmail, Mail.ru, Outlook). Письма читает только локальная модель, а отправку агент каждый раз спрашивает у вас.")
            MailSection { id: mailSection; width: parent.width }
        }
    }

    // ---------- the user's API keys for the agent (9.4b) ----------
    SettingCard {
        title: qsTr("Ключи API для агента")
        SettingRow {
            below: true
            hint: qsTr("Ключ уходит только на свой сайт, модель его не видит")
            more: qsTr("Для сервисов, к которым агент обращается сам (погода, задачи, CRM): ключ уходит только на свой сайт в указанном заголовке, модель его не видит, а сайт, который вернул бы ключ в ответе, его не покажет.")
            KeysSection { id: keysSection; width: parent.width }
        }
    }

    // ---------- outside MCP servers (9.5) ----------
    SettingCard {
        title: qsTr("Серверы MCP")
        SettingRow {
            below: true
            hint: qsTr("Инструменты внешних программ — новым чатам и задачам агента")
            more: qsTr("Внешние серверы MCP дают свои инструменты новым чатам и задачам агента. Сервер — программа, она работает от вашего имени: добавляйте только те, которым доверяете. Что только читает — без вопроса; остальное — через подтверждение, как велит класс действия инструмента.")
            McpSection { id: mcpSection; width: parent.width }
        }
    }

    // ---------- the password itself ----------
    SettingCard {
        visible: Services.state === "open"
        SettingRow {
            below: true
            title: qsTr("Сменить пароль")
            more: sheet.forgot
            Column {
                width: parent.width
                spacing: Theme.gap.md
                Field { id: oldPassword; width: parent.width; echoMode: TextInput.Password; placeholderText: qsTr("Текущий пароль") }
                Field { id: newPassword; width: parent.width; echoMode: TextInput.Password; placeholderText: qsTr("Новый пароль") }
                Field { id: newAgain; width: parent.width; echoMode: TextInput.Password; placeholderText: qsTr("Новый ещё раз") }
                PlainButton {
                    text: qsTr("Сменить пароль")
                    enabled: oldPassword.text !== "" && newPassword.text !== "" && !Services.busy
                    onClicked: {
                        Services.changePassword(oldPassword.text, newPassword.text, newAgain.text)
                        oldPassword.text = ""; newPassword.text = ""; newAgain.text = ""
                    }
                }
            }
        }
    }
}
