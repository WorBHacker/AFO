import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// The models' settings (D39): for the chosen model - shown in the picker or not, its own name, what it can do, its
// prices, the answer's parameters its provider takes (with the presets), the default reasoning depth and a system
// prompt; «Все модели» - the general system prompt, the roles and the file of every model's settings. Save makes a new
// version; an earlier one comes back from the list. A local model's launch has a card of its own, written by its own
// button. Rows and cards as the settings' sections (Design.md, Д2.8а; З40: labels over fields in columns, rows of a
// label and a switch, grey paragraphs, buttons in columns - and the settings' search found nothing inside): each
// setting a SettingRow, its name on the left and its control on the right, so the search finds it too.
SettingsPage {
    id: sheet
    objectName: "modelsSheet"
    title: qsTr("Настройка моделей")
    iconName: "sliders"

    function openFor(modelId) { ModelSetup.open(modelId); open() }
    // the line under the input (stage 40): the model's settings, at its context - llama-swap's launch of a local
    // model, the window the hub takes for any other; once the sheet knows which it is
    property bool revealContext: false
    property string contextShown: ""  // the field it was shown at (the tests read it)
    function openAtContext(modelId) { contextShown = ""; revealContext = true; openFor(modelId) }
    function showContextIfAsked() {
        if (!revealContext || !opened || !ModelSetup.contextPlace) return
        revealContext = false
        const launch = ModelSetup.contextPlace === "launch"
        const place = launch ? (launchContext.visible ? launchContext : launchSection) : capabilityContext
        Qt.callLater(() => {
            sheet.reveal(place)
            const field = place === launchSection ? null : place.field
            if (field) field.forceActiveFocus()
            contextShown = field ? field.objectName : "launchSection"
        })
    }
    onShown: showContextIfAsked()
    Connections {
        target: ModelSetup
        function onChanged() { sheet.showContextIfAsked() }
    }
    property bool budgetsShown: false  // «Для опытных»: the budgets' rows, opened by their own row
    FontMetrics { id: hintWords; font.family: Theme.uiFont; font.pixelSize: Theme.font.sm }  // a row's line

    // a field of the draft takes it when the draft changes - not the one being typed in, unless the draft was replaced
    // (another model, «Отменить», a preset): bound to the draft, a field took back what was being typed at every
    // signal of the sheet - a check, a probe, the tuning (the settings' audit, beside Н28)
    component DraftText: Connections {
        required property Item input
        required property string fieldId
        function fill(whole) {
            if (whole || !input.activeFocus)
                input.text = ModelSetup.draft[fieldId] || ""
        }
        target: ModelSetup
        function onFieldsChanged(whole) { fill(whole) }
        Component.onCompleted: fill(true)
    }
    // a field of the launch draft, as DraftText (step О7 а: bound to the draft, it took back a number being typed at
    // every signal of the sheet's)
    component LaunchText: Connections {
        required property Item input
        required property string fieldId
        function fill(whole) {
            if (whole || !input.activeFocus)
                input.text = ModelSetup.launchDraft[fieldId] || ""
        }
        target: ModelSetup
        function onLaunchFieldsChanged(whole) { fill(whole) }
        Component.onCompleted: fill(true)
    }
    // a setting typed in: its name on the left, the field on the right (its name stays when a value is typed), the
    // value from the draft
    component FieldRow: SettingRow {
        id: fieldRow
        property string fieldId
        property string placeholder
        property real fieldWidth: 120
        property alias field: input
        Field {
            id: input
            objectName: "field_" + fieldRow.fieldId
            width: fieldRow.fieldWidth
            placeholderText: fieldRow.placeholder
            onEditingFinished: ModelSetup.setField(fieldRow.fieldId, text)
        }
        DraftText { input: input; fieldId: fieldRow.fieldId }
    }
    // a launch setting of llama-swap's config: the same row, its value from the launch draft
    component LaunchRow: SettingRow {
        id: launchRow
        property string fieldId
        property string placeholder
        property alias field: launchInput
        Field {
            id: launchInput
            objectName: "launch_" + launchRow.fieldId
            width: 120
            placeholderText: launchRow.placeholder
            onEditingFinished: ModelSetup.setLaunch(launchRow.fieldId, text)
        }
        LaunchText { input: launchInput; fieldId: launchRow.fieldId }
    }
    // what a button set going or what came of it, under the row it belongs to: the words whole, wrapped - a row with no
    // name of its own, seen while it says something; the dots of a wait while its words end in «…». `detail`
    // (DirectorIssues 193б): the hub's own words of a refusal the line says plainly, the engine's file by its name -
    // under «Подробнее» after the line
    component Said: SettingRow {
        id: said
        property string text
        property string lineName
        property string detail
        property bool detailShown: false
        property color tone: Theme.p.text_soft
        property int size: Theme.font.md
        below: true
        visible: text !== ""
        onDetailChanged: detailShown = false
        Column {
            width: parent.width
            spacing: Theme.gap.xxs
            Text {
                objectName: said.lineName
                width: parent.width
                wrapMode: Text.Wrap
                text: said.text
                leftPadding: saidDots.room
                WaitDots { id: saidDots }
                color: said.tone
                font.family: Theme.uiFont
                font.pixelSize: said.size
            }
            MoreLink {  // the mouse's and the keys' (Д4.6б)
                objectName: "saidMore"
                visible: said.detail !== ""
                open: said.detailShown
                onToggled: said.detailShown = !said.detailShown
            }
            Text {
                objectName: "saidMoreText"
                visible: said.detailShown && said.detail !== ""
                width: parent.width
                wrapMode: Text.Wrap
                text: said.detail
                color: Theme.p.muted
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.sm
                lineHeight: 1.15
            }
        }
    }
    component Prompt: Rectangle {
        id: prompt
        property string fieldId
        property string hint
        height: 110
        radius: Theme.radius.md
        color: Theme.p.card
        border.color: area.activeFocus ? Theme.p.accent : Theme.p.hairline_strong
        ScrollView {
            anchors.fill: parent
            TextArea {
                id: area
                objectName: "area_" + prompt.fieldId
                placeholderText: prompt.hint
                placeholderTextColor: Theme.p.faint
                wrapMode: TextArea.Wrap
                selectByMouse: true
                color: Theme.p.text
                selectionColor: Theme.p.selection
                selectedTextColor: Theme.p.text
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.md
                padding: 10
                background: null
                onEditingFinished: ModelSetup.setField(prompt.fieldId, text)
            }
        }
        DraftText { input: area; fieldId: prompt.fieldId }
    }

    // ---------- which model ----------
    SettingCard {
        SettingRow {
            title: qsTr("Модель")
            hint: ModelSetup.subtitle
            more: ModelSetup.subtitleMore  // its id, not in the line (DirectorIssues 193)
            PlainButton {
                id: chooser
                objectName: "chooseModelToSet"
                maxWidth: Math.round(sheet.width * 0.45)
                iconName: ModelSetup.general ? "layers" : "cpu"
                text: ModelSetup.title + "  ▾"
                onClicked: { menu.anchor = chooser; menu.open() }
            }
        }
        // a slow hub: the sheet says it reads the model, not an empty silence (0.1.15 step 8б)
        SettingRow {
            visible: ModelSetup.loading
            titleName: "modelLoading"
            title: qsTr("Читаю настройки модели…")
            waiting: true
        }
    }
    MenuPopup {
        id: menu
        menuWidth: 460
        items: ModelSetup.choices
        onChosen: (id) => ModelSetup.open(id)
        below: true
    }

    // ---------- the general row ----------
    Column {
        visible: ModelSetup.general
        width: parent.width
        spacing: Theme.gap.xl
        SettingCard {
            SettingRow {
                title: qsTr("Общий системный промпт")
                hint: qsTr("Каждая модель хаба получает его первым")
                more: qsTr("Этот промпт получает каждая модель хаба — в чатах, у агентов, в прокси OpenAI. После него идут промпт модели, инструкции чата и роль агента.")
                below: true
                Prompt { width: parent.width; fieldId: "system_prompt"; hint: qsTr("Например: «Отвечай по-русски, коротко; код — с пояснением в одну строку»") }
            }
        }
        SettingCard {
            title: qsTr("Роли — какая модель что делает")
            Repeater {
                model: ModelSetup.roleRows
                delegate: SettingRow {
                    id: role
                    required property var modelData
                    title: modelData.name
                    // (Н4) the model chosen is not trained for the role: said in its line, in the colour of a warning -
                    // the choice stays; the role's own word and the whole warning under «Подробнее»
                    hint: modelData.warning || modelData.hint
                    hintName: modelData.warning ? "roleWarning_" + modelData.id : "rowHint"
                    warn: !!modelData.warning
                    // a word longer than its line: the whole of it under «Подробнее», not only its start with «…»
                    more: modelData.warning ? modelData.warning + "\n\n" + modelData.hint
                          : hintWords.advanceWidth(modelData.hint) > width - 48 - roleButton.width ? modelData.hint : ""
                    PlainButton {
                        id: roleButton
                        objectName: "role_" + role.modelData.id
                        implicitWidth: 240
                        iconName: role.modelData.model ? "cpu" : ""
                        text: role.modelData.modelName
                        onClicked: { roleMenu.role = role.modelData.id; roleMenu.anchor = roleButton; roleMenu.open() }
                    }
                }
            }
        }
        SettingCard {
            SettingRow {
                title: qsTr("Сохранить настройки всех моделей в файл")
                hint: qsTr("Общий промпт, роли и настройки каждой модели")
                PlainButton {
                    objectName: "exportModelSettings"
                    enabled: !ModelSetup.pending.exportTo
                    iconName: "external"
                    text: qsTr("Сохранить…")
                    onClicked: exportDialog.open()
                }
            }
            SettingRow {
                title: qsTr("Загрузить настройки моделей из файла")
                hint: qsTr("Каждой модели этого хаба — новая версия настроек")
                PlainButton {
                    objectName: "importModelSettings"
                    enabled: !ModelSetup.pending.importFrom
                    iconName: "folder"
                    text: qsTr("Загрузить…")
                    onClicked: importDialog.open()
                }
            }
            Said {
                lineName: "pendingFileText"
                text: ModelSetup.pending.exportTo || ModelSetup.pending.importFrom || ""
                tone: Theme.p.muted
                size: Theme.font.sm
            }
        }
    }
    FileDialog {
        id: exportDialog
        title: qsTr("Сохранить настройки моделей")
        fileMode: FileDialog.SaveFile
        defaultSuffix: "json"
        nameFilters: [qsTr("Настройки моделей (*.json)")]
        onAccepted: ModelSetup.exportTo(selectedFile.toString())
    }
    FileDialog {
        id: importDialog
        title: qsTr("Загрузить настройки моделей")
        fileMode: FileDialog.OpenFile
        nameFilters: [qsTr("Настройки моделей (*.json)")]
        onAccepted: ModelSetup.importFrom(selectedFile.toString())
    }
    MenuPopup {
        id: roleMenu
        property string role
        menuWidth: 340
        items: ModelSetup.roleChoices
        onChosen: (id) => ModelSetup.setRole(role, id)
    }

    // ---------- a model ----------
    Column {
        visible: !ModelSetup.general
        width: parent.width
        spacing: Theme.gap.xl

        SettingCard {
            title: qsTr("В выборе модели")
            SettingRow {
                title: qsTr("Показывать в списке моделей")
                hint: qsTr("Скрытой нет в выборе модели")
                Segmented {
                    objectName: "modelShown"
                    options: [{ id: "shown", name: qsTr("Показывать") }, { id: "hidden", name: qsTr("Скрыть") }]
                    value: ModelSetup.draft.hidden ? "hidden" : "shown"
                    onPicked: (id) => ModelSetup.setFlag("hidden", id === "hidden")
                }
            }
            FieldRow {
                title: qsTr("Своё имя")
                hint: qsTr("Так модель называется в окне")
                fieldId: "name"
                placeholder: qsTr("как у поставщика")
                fieldWidth: 240
            }
            SettingRow {  // 25.5: the user's word on its Russian - the advice and the cards' writer pass it by
                title: qsTr("Русский язык")
                hint: qsTr("С ошибками — хаб не советует её для чатов")
                more: qsTr("С ошибками — хаб не советует её для чатов и не берёт для карточек проектов")
                Segmented {
                    objectName: "modelRussian"
                    options: [{ id: "good", name: qsTr("По-русски пишет хорошо") },
                              { id: "weak", name: qsTr("С ошибками") }]
                    value: ModelSetup.draft.weak_russian ? "weak" : "good"
                    onPicked: (id) => ModelSetup.setFlag("weak_russian", id === "weak")
                }
            }
        }

        SettingCard {
            title: qsTr("Возможности — если поставщик сообщает неверно")
            FieldRow {
                id: capabilityContext
                title: qsTr("Контекст, токенов")
                hint: qsTr("Сколько разговора модель помнит")
                fieldId: "context"
                placeholder: qsTr("как у поставщика")
                fieldWidth: 160
            }
            SettingRow {
                title: qsTr("Инструменты")
                hint: qsTr("Умеет ли модель вызывать инструменты")
                Segmented {
                    objectName: "modelTools"
                    options: [{ id: "", name: qsTr("как есть") }, { id: "yes", name: qsTr("да") }, { id: "no", name: qsTr("нет") }]
                    value: ModelSetup.draft.tools || ""
                    onPicked: (id) => ModelSetup.setField("tools", id)
                }
            }
            // («Стабилизация» portion 9, step 5) whether it really calls them: one short request
            SettingRow {
                visible: ModelSetup.local
                title: qsTr("Проба инструментов")
                hint: qsTr("Один короткий запрос: вызовет ли модель инструмент сама")
                PlainButton {
                    objectName: "probeTools"
                    enabled: !ModelSetup.probing
                    iconName: "bolt"
                    text: qsTr("Проверить вызовом")
                    onClicked: ModelSetup.probeTools()
                }
            }
            Said {
                visible: ModelSetup.local && text !== ""
                lineName: "toolsProbe"
                text: ModelSetup.toolsProbe
                tone: ModelSetup.probeFailed ? Theme.p.error : Theme.p.faint
                size: Theme.font.sm
            }
            SettingRow {
                title: qsTr("Картинки (зрение)")
                hint: qsTr("Понимает ли модель картинки")
                Segmented {
                    objectName: "modelVision"
                    options: [{ id: "", name: qsTr("как есть") }, { id: "yes", name: qsTr("да") }, { id: "no", name: qsTr("нет") }]
                    value: ModelSetup.draft.vision || ""
                    onPicked: (id) => ModelSetup.setField("vision", id)
                }
            }
        }

        SettingCard {
            visible: !ModelSetup.local && ModelSetup.priceFields.length > 0
            title: qsTr("Цены, $ за 1 млн токенов — свои вместо поставщика (с датой)")
            Repeater {
                model: ModelSetup.priceFields
                delegate: FieldRow {
                    required property var modelData
                    title: modelData.name
                    hint: modelData.hint
                    fieldId: modelData.id
                }
            }
        }

        SettingCard {
            title: qsTr("Параметры ответа")
            SettingRow {
                visible: ModelSetup.accepts.length === 0
                title: qsTr("Поставщик этой модели не принимает параметров ответа — хаб их не отправит.")
            }
            SettingRow {
                visible: ModelSetup.accepts.indexOf("temperature") >= 0  // the presets are temperatures and samplers
                title: qsTr("Заготовка")
                hint: qsTr("Температура и выборка одним щелчком")
                Segmented {
                    objectName: "modelPreset"
                    options: ModelSetup.presets
                    value: ModelSetup.draft.preset || ""
                    onPicked: (id) => ModelSetup.applyPreset(id)
                }
            }
            Repeater {
                model: ModelSetup.numberFields
                delegate: FieldRow {
                    required property var modelData
                    title: modelData.name
                    hint: modelData.hint
                    fieldId: modelData.id
                }
            }
            SettingRow {
                visible: ModelSetup.accepts.indexOf("stop") >= 0
                title: qsTr("Стоп-последовательности")
                hint: qsTr("По одной на строку, до 4")
                below: true
                Prompt { width: parent.width; height: 64; fieldId: "stop"; hint: qsTr("Модель останавливается, дойдя до любой из них") }
            }
            SettingRow {
                visible: ModelSetup.accepts.indexOf("thinking") >= 0
                title: qsTr("Размышления")
                hint: qsTr("Думает ли модель перед ответом")
                Segmented {
                    objectName: "modelThinking"
                    options: [{ id: "", name: qsTr("как у модели") }, { id: "on", name: qsTr("включены") }, { id: "off", name: qsTr("выключены") }]
                    value: ModelSetup.draft.thinking || ""
                    onPicked: (id) => ModelSetup.setField("thinking", id)
                }
            }
            // a Strata model whose abliteration is a vector applied while it runs: switched per answer (2026-10-28)
            SettingRow {
                visible: ModelSetup.accepts.indexOf("refusal_vector") >= 0
                title: qsTr("Снятие отказов (abliterated)")
                hint: qsTr("Strata убирает у модели отказы отвечать")
                more: qsTr("Strata накладывает на модель вектор, который убирает отказы отвечать. Выключено — обычная модель, как её выпустили: на некоторые темы может отказаться. «Как у модели» — включено. Модель не перезагружается; у новой задачи агента можно выбрать своё.")
                Segmented {
                    objectName: "modelRefusalVector"
                    options: [{ id: "", name: qsTr("как у модели") }, { id: "on", name: qsTr("включено") }, { id: "off", name: qsTr("выключено") }]
                    value: ModelSetup.draft.refusal_vector || ""
                    onPicked: (id) => ModelSetup.setField("refusal_vector", id)
                }
            }
            SettingRow {
                title: qsTr("Глубина размышлений, когда выбираете эту модель")
                below: true
                Segmented {
                    objectName: "modelEffort"
                    width: parent.width
                    options: ModelSetup.efforts
                    value: ModelSetup.draft.effort || ""
                    onPicked: (id) => ModelSetup.setField("effort", id)
                }
            }
        }

        SettingCard {
            SettingRow {
                title: qsTr("Системный промпт модели")
                hint: qsTr("Идёт после общего промпта и перед инструкциями чата")
                below: true
                Prompt { width: parent.width; fieldId: "system_prompt"; hint: qsTr("Например: «Отвечай по-русски, коротко; код — с пояснением в одну строку»") }
            }
        }

        // ---------- for the experienced: how much context the model gets ----------
        SettingCard {
            SettingRow {
                title: qsTr("Для опытных: бюджеты контекста и порции инструментов")
                hint: qsTr("Пусто — как у всех моделей")
                more: qsTr("Сколько контекста модель получает с каждым сообщением и сколько отдают за раз её инструменты. Пусто — как у всех моделей; облачным больше — дороже каждый шаг.")
                PlainButton {
                    objectName: "budgetsToggle"
                    kind: "quiet"
                    text: sheet.budgetsShown ? qsTr("Скрыть") : qsTr("Показать")
                    onClicked: sheet.budgetsShown = !sheet.budgetsShown
                }
            }
            Column {
                objectName: "budgetFields"
                visible: sheet.budgetsShown
                width: parent.width
                topPadding: 1  // its first row stands under the one above: the hairline between them
                Repeater {
                    model: ModelSetup.budgetFields
                    delegate: FieldRow {
                        required property var modelData
                        title: modelData.name
                        hint: modelData.hint
                        fieldId: modelData.id
                    }
                }
            }
        }
    }

    // ---------- saving, checking ----------
    SettingCard {
        Said {
            lineName: "modelSettingsError"
            text: ModelSetup.error
            tone: Theme.p.error
        }
        SettingRow {
            title: qsTr("Сохранить изменения")
            hint: ModelSetup.dirty ? qsTr("Есть несохранённые изменения") : qsTr("Каждое сохранение — новая версия")
            Row {
                spacing: Theme.gap.md
                PlainButton {
                    visible: ModelSetup.dirty
                    text: qsTr("Отменить изменения")
                    onClicked: ModelSetup.discard()
                }
                PlainButton {
                    objectName: "saveModelSettings"
                    kind: "primary"
                    iconName: "check"
                    // not read: the fields are not this model's settings (the settings' audit, Н24)
                    enabled: ModelSetup.dirty && !ModelSetup.loading && !ModelSetup.pending.save && !ModelSetup.unread
                    text: qsTr("Сохранить")
                    onClicked: ModelSetup.save()
                }
            }
        }
        Said {
            lineName: "pendingSaveText"
            text: ModelSetup.pending.save || ModelSetup.pending.revert || ""
            tone: Theme.p.muted
            size: Theme.font.sm
        }
        SettingRow {
            visible: !ModelSetup.general
            title: qsTr("Проверить модель")
            hint: qsTr("Короткий вопрос: ответит ли и как быстро")
            PlainButton {
                objectName: "checkModel"
                enabled: !ModelSetup.checking
                iconName: "bolt"
                text: ModelSetup.dirty ? qsTr("Проверить (сохранённые)") : qsTr("Проверить")
                onClicked: ModelSetup.check()
            }
        }
        Said {
            lineName: "modelCheck"
            text: ModelSetup.checkText
            detail: ModelSetup.checkMore
            tone: ModelSetup.checkFailed ? Theme.p.error : Theme.p.text_soft
        }
    }

    // ---------- how llama-swap starts it (local models): written by its own button, not by «Сохранить» ----------
    Column {
        id: launchSection
        objectName: "launchSection"
        visible: ModelSetup.launch.engine !== undefined
        width: parent.width
        spacing: Theme.gap.xl
        // the name the error texts lead to («Настройка моделей → Запуск модели», common/plain_errors.py); the
        // program's name is not the person's word (DirectorIssues 193)
        SettingCard {
            title: qsTr("Запуск модели")
            SettingRow {
                visible: ModelSetup.launch.engine === "strata" && !ModelSetup.launch.strata
                title: qsTr("Запускается через Strata")
                hint: qsTr("Её настройки меняет сама Strata, здесь — только выгрузка")
                more: qsTr("Запускается через Strata по профилю %1 — его настройки меняет сама Strata. Здесь — только выгрузка по времени.").arg(ModelSetup.launch.profile || "")
            }
            // 45.1в: a model AFO installed through its own Strata - Strata prepares it again with these
            Column {
                objectName: "strataSettings"
                visible: ModelSetup.launch.strata === true
                width: parent.width
                topPadding: y > 0 ? 1 : 0  // a row above it: the hairline between them
                SettingRow {
                    title: qsTr("Контекст, токенов")
                    hint: qsTr("Сколько разговора модель помнит")
                    Segmented {
                        objectName: "strata_context"
                        options: ModelSetup.strataChoices.context || []
                        value: ModelSetup.strataDraft.context || ""
                        onPicked: (id) => ModelSetup.setStrata("context", id)
                    }
                }
                SettingRow {
                    title: qsTr("Память разговора")
                    hint: qsTr("Сжатая берёт меньше видеопамяти")
                    below: true
                    Segmented {
                        objectName: "strata_kv"
                        width: parent.width
                        options: ModelSetup.strataChoices.kv || []
                        value: ModelSetup.strataDraft.kv || ""
                        onPicked: (id) => ModelSetup.setStrata("kv", id)
                    }
                }
                SettingRow {
                    title: qsTr("Запросов сразу")
                    hint: qsTr("Сколько ответов модель пишет одновременно")
                    Segmented {
                        objectName: "strata_parallel"
                        options: ModelSetup.strataChoices.parallel || []
                        value: ModelSetup.strataDraft.parallel || ""
                        onPicked: (id) => ModelSetup.setStrata("parallel", id)
                    }
                }
                SettingRow {
                    title: qsTr("Угадывание вперёд")
                    hint: qsTr("Модель угадывает слова наперёд — ответ быстрее")
                    Segmented {
                        objectName: "strata_drafting"
                        options: ModelSetup.strataChoices.drafting || []
                        value: ModelSetup.strataDraft.drafting || ""
                        onPicked: (id) => ModelSetup.setStrata("drafting", id)
                    }
                }
                SettingRow {
                    title: qsTr("Подготовить с этими настройками")
                    hint: qsTr("Strata проверит запуск; не запустится — вернёт прежние")
                    more: qsTr("Установлена AFO через Strata. Strata подготовит модель заново с этими настройками и проверит запуск; если не запустится — вернёт прежние.")
                    PlainButton {
                        objectName: "saveStrata"
                        iconName: "check"
                        enabled: ModelSetup.strataDirty && !ModelSetup.launchBusy
                        text: qsTr("Подготовить заново")
                        onClicked: ModelSetup.saveStrata()
                    }
                }
            }
            Said {  // a block the window does not edit: a one-line command, or one the hub cannot read
                lineName: "launchProblem"
                text: ModelSetup.launch.problem || ""
                detail: ModelSetup.launch.problemMore || ""  // the file's name, the hub's words (193б)
                tone: Theme.p.warn
                size: Theme.font.sm
            }
            SettingRow {
                visible: ModelSetup.launch.editable === true
                title: qsTr("Файл модели")
                hint: (ModelSetup.launch.file || "") + (ModelSetup.launch.mmproj ? qsTr(" · с проектором картинок") : "")
            }
            SettingRow {
                visible: ModelSetup.launch.editable === true
                title: qsTr("Заготовка запуска")
                // a Mac's chip (M2.2): its graphics, in the shared memory
                hint: ModelSetup.launch.unified ? qsTr("Больше памяти разговора — больше общей памяти")
                                                : qsTr("Больше памяти разговора — больше видеопамяти")
                more: ModelSetup.launch.unified ? qsTr("Быстрее — модель помнит последние ~16 тыс. токенов разговора; Баланс — ~32 тыс.; Качественнее — до ~64 тыс. и кэш без сжатия, но больше памяти. На графику чипа ляжет столько модели, сколько поместится. Ниже — точные настройки и оценка, поместится ли.")
                                                : qsTr("Быстрее — модель помнит последние ~16 тыс. токенов разговора; Баланс — ~32 тыс.; Качественнее — до ~64 тыс. и кэш без сжатия, но больше видеопамяти. На видеокарту ляжет столько модели, сколько поместится. Ниже — точные настройки и оценка, поместится ли.")
                Segmented {
                    objectName: "launchPreset"
                    options: [{ id: "fast", name: qsTr("Быстрее") }, { id: "balanced", name: qsTr("Баланс") },
                              { id: "quality", name: qsTr("Качественнее") }]
                    value: ModelSetup.launchPreset
                    onPicked: (id) => ModelSetup.applyLaunchPreset(id)
                }
            }
            SettingRow {  // portion 8, step 7: a model set by the old «Быстрее» (8 thousand) matches none of the three now
                objectName: "launchOldFast"
                visible: ModelSetup.launch.editable === true && ModelSetup.launchOldFast
                title: qsTr("Сейчас — прежнее «Быстрее»: 8 тыс. контекста. Новое «Быстрее» — 16 тыс.")
                PlainButton {
                    objectName: "launchNewFast"
                    enabled: !ModelSetup.launchBusy
                    text: qsTr("Поставить новое")
                    onClicked: ModelSetup.takeNewFast()
                }
            }
            Said {  // 0.1.15: whether the model with these settings fits the graphics card, in plain words
                visible: ModelSetup.launch.editable === true && text !== ""
                lineName: "launchVerdict"
                text: ModelSetup.launchVerdict
                tone: ModelSetup.launchVerdictTone === "error" ? Theme.p.error : ModelSetup.launchVerdictTone === "warn" ? Theme.p.warn : ModelSetup.launchVerdictTone === "ok" ? Theme.p.ok : Theme.p.text_soft
            }
            LaunchRow {
                id: launchContext
                visible: ModelSetup.launch.editable === true
                title: qsTr("Контекст, токенов")
                hint: qsTr("Сколько разговора модель помнит")
                fieldId: "context"
                placeholder: qsTr("например 32768")
            }
            LaunchRow {
                visible: ModelSetup.launch.editable === true
                title: qsTr("Параллельных запросов")
                hint: qsTr("Сколько ответов модель пишет одновременно")
                fieldId: "parallel"
                placeholder: "1"
            }
            SettingRow {
                visible: ModelSetup.launch.editable === true
                title: "Flash attention"
                hint: ModelSetup.launch.unified ? qsTr("Ускоряет ответ и бережёт память") : qsTr("Ускоряет ответ и бережёт видеопамять")
                Segmented {
                    objectName: "launchFlash"
                    options: [{ id: "on", name: qsTr("вкл") }, { id: "off", name: qsTr("выкл") }, { id: "auto", name: qsTr("авто") }]
                    value: ModelSetup.launchDraft.flash_attn || "auto"
                    onPicked: (id) => ModelSetup.setLaunch("flash_attn", id)
                }
            }
            SettingRow {
                visible: ModelSetup.launch.editable === true
                title: ModelSetup.launch.unified ? qsTr("Слои на графике") : qsTr("Слои на видеокарте")
                hint: ModelSetup.launch.unified ? qsTr("Сколько модели держать на графике чипа") : qsTr("Сколько модели держать в видеопамяти")
                Row {
                    spacing: Theme.gap.md
                    Segmented {
                        objectName: "launchLayers"
                        anchors.verticalCenter: parent.verticalCenter
                        options: [{ id: "all", name: qsTr("все") }, { id: "auto", name: qsTr("сколько поместится") }, { id: "n", name: qsTr("число") }]
                        value: ModelSetup.launchDraft.gpu_mode || "all"
                        onPicked: (id) => ModelSetup.setLaunch("gpu_mode", id)
                    }
                    Field {
                        id: gpuLayers
                        visible: ModelSetup.launchDraft.gpu_mode === "n"
                        width: 90
                        placeholderText: qsTr("слоёв")
                        onEditingFinished: ModelSetup.setLaunch("gpu_n", text)
                        LaunchText { input: gpuLayers; fieldId: "gpu_n" }
                    }
                }
            }
            SettingRow {
                visible: ModelSetup.launch.editable === true
                title: qsTr("Сжатие KV-кэша")
                hint: ModelSetup.launch.unified ? qsTr("Сильнее — меньше памяти на разговор") : qsTr("Сильнее — меньше видеопамяти на разговор")
                Segmented {
                    objectName: "launchCache"
                    options: ModelSetup.cacheChoices
                    value: ModelSetup.launchDraft.cache_type || "f16"
                    onPicked: (id) => ModelSetup.setLaunch("cache_type", id)
                }
            }
            // a Mixture-of-Experts model's experts (44.5): on the card, those of the first N layers in RAM, or all in
            // RAM with a cache of them on the card; not on a Mac's chip (M2.2) - the RAM is its graphics' memory too
            SettingRow {
                objectName: "launchExperts"
                visible: ModelSetup.launch.editable === true && ModelSetup.launchDraft.moe_mode !== undefined
                         && !ModelSetup.launch.unified
                title: qsTr("Эксперты MoE")
                hint: qsTr("Где лежат эксперты модели")
                below: true
                Flow {
                    width: parent.width
                    spacing: Theme.gap.md
                    Segmented {
                        objectName: "launchMoe"
                        options: [{ id: "card", name: qsTr("на видеокарте") }, { id: "n", name: qsTr("первых слоёв — в ОЗУ") }, { id: "ram", name: qsTr("все в ОЗУ") }]
                        value: ModelSetup.launchDraft.moe_mode || "card"
                        onPicked: (id) => ModelSetup.setLaunch("moe_mode", id)
                    }
                    Field {
                        id: moeLayers
                        visible: ModelSetup.launchDraft.moe_mode === "n"
                        width: 90
                        placeholderText: qsTr("слоёв")
                        onEditingFinished: ModelSetup.setLaunch("moe_n", text)
                        LaunchText { input: moeLayers; fieldId: "moe_n" }
                    }
                    Field {
                        id: moeCache
                        visible: ModelSetup.launchDraft.moe_mode === "ram"
                        width: 170
                        placeholderText: qsTr("кэш на видеокарте, МБ")
                        onEditingFinished: ModelSetup.setLaunch("moe_cache", text)
                        LaunchText { input: moeCache; fieldId: "moe_cache" }
                    }
                }
            }
            LaunchRow {
                title: qsTr("Выгружать без запросов, мин")
                hint: qsTr("0 — никогда")
                fieldId: "ttl_min"
            }
            Said {
                lineName: "launchEstimate"
                text: ModelSetup.launchEstimate
                tone: ModelSetup.launchEstimateTone === "error" ? Theme.p.error : ModelSetup.launchEstimateTone === "warn" ? Theme.p.warn : Theme.p.text_soft
            }
            SettingRow {
                title: qsTr("Записать настройки запуска")
                hint: qsTr("Прежние остаются копией")
                PlainButton {
                    objectName: "saveLaunch"
                    iconName: "check"
                    enabled: ModelSetup.launchDirty && !ModelSetup.launchBusy
                    text: qsTr("Записать")
                    onClicked: ModelSetup.saveLaunch()
                }
            }
            SettingRow {
                title: qsTr("Пробный запуск")
                hint: qsTr("Модель загрузится с этими настройками и ответит на короткий вопрос")
                PlainButton {
                    objectName: "trialLaunch"
                    enabled: !ModelSetup.launchBusy
                    iconName: "bolt"
                    text: qsTr("Проверить запуск")
                    onClicked: ModelSetup.trialLaunch()
                }
            }
            Said {
                lineName: "launchStatus"
                text: ModelSetup.launchStatus
                detail: ModelSetup.launchMore
                tone: ModelSetup.launchFailed ? Theme.p.error : Theme.p.text_soft
                size: Theme.font.sm
            }
        }
        // launch settings by measurement (15.2): llama-bench of the same build, the fastest written and checked
        Column {
            objectName: "tuneSection"
            visible: ModelSetup.launch.editable === true
            width: parent.width
            spacing: Theme.gap.xl
            SettingCard {
                title: qsTr("Подбор по замерам")
                SettingRow {
                    title: qsTr("Подобрать для этой модели")
                    hint: qsTr("Хаб меряет скорость и записывает самые быстрые настройки")
                    Row {
                        spacing: Theme.gap.md
                        PlainButton {
                            objectName: "tuneCancel"
                            visible: ModelSetup.tuneBusy
                            enabled: !ModelSetup.pending.tuneCancel
                            text: qsTr("Остановить")
                            onClicked: ModelSetup.tuneCancel()
                        }
                        PlainButton {
                            objectName: "tuneModel"
                            enabled: !ModelSetup.tuneBusy && !ModelSetup.launchDirty && !ModelSetup.pending.tune
                            iconName: "activity"
                            text: qsTr("Подобрать по замерам")
                            onClicked: ModelSetup.tune()
                        }
                    }
                }
                Said {
                    lineName: "tuneText"
                    text: ModelSetup.tuneText
                    detail: ModelSetup.tuneMore
                    tone: ModelSetup.tuneTone === "error" ? Theme.p.error : ModelSetup.tuneTone === "ok" ? Theme.p.ok : Theme.p.text_soft
                }
                Said {
                    lineName: "moeText"
                    text: ModelSetup.moeText
                    detail: ModelSetup.moeMore
                    tone: ModelSetup.moeTone === "error" ? Theme.p.error : ModelSetup.moeTone === "ok" ? Theme.p.ok : Theme.p.text_soft
                }
                SettingRow {
                    title: qsTr("Подобрать для всех моделей")
                    hint: qsTr("Одну за другой, по очереди")
                    PlainButton {
                        objectName: "tuneAll"
                        enabled: !ModelSetup.tuneBusy && !ModelSetup.pending.tuneAll
                        text: qsTr("Для всех моделей")
                        onClicked: ModelSetup.tuneAll()
                    }
                }
                SettingRow {
                    title: qsTr("Подбирать сами")
                    hint: qsTr("После установки модели и обновления движка")
                    OnOff {
                        objectName: "tuneAuto"
                        enabled: !ModelSetup.pending.tuneAuto
                        Accessible.name: qsTr("Подбирать сами")
                        checked: ModelSetup.tuneAuto
                        onSwitched: (on) => ModelSetup.setTuneAuto(on)
                    }
                }
            }
            // guessing ahead (42.6): what the model runs with and what it gave; «Ускорить» - its draft model and the
            // measuring at once
            SettingCard {
                title: qsTr("Угадывание вперёд")
                SettingRow {
                    title: qsTr("Ускорение")
                    hint: qsTr("Модель угадывает слова наперёд — ответ быстрее")
                    Row {
                        spacing: Theme.gap.md
                        PlainButton {
                            objectName: "speedOff"
                            visible: ModelSetup.specOn
                            enabled: !ModelSetup.tuneBusy && !ModelSetup.launchDirty && !ModelSetup.pending.speedOff
                            text: qsTr("Снять ускорение")
                            onClicked: ModelSetup.speedOff()
                        }
                        PlainButton {
                            objectName: "speedUp"
                            enabled: !ModelSetup.tuneBusy && !ModelSetup.speedBusy && !ModelSetup.launchDirty
                                     && !ModelSetup.pending.speedUp
                            iconName: "bolt"
                            text: qsTr("Ускорить")
                            onClicked: ModelSetup.speedUp()
                        }
                    }
                }
                Said {
                    lineName: "specText"
                    text: ModelSetup.specText
                    detail: ModelSetup.specMore
                    tone: ModelSetup.specTone === "error" ? Theme.p.error : ModelSetup.specTone === "ok" ? Theme.p.ok : Theme.p.text_soft
                }
            }
            // what the tuning's buttons asked of the hub, at once (0.1.15 step 8б)
            Text {
                objectName: "pendingText"
                visible: text !== ""
                width: parent.width
                wrapMode: Text.Wrap
                text: ModelSetup.pendingText
                leftPadding: pendingDots.room
                WaitDots { id: pendingDots }
                color: Theme.p.text_soft
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.sm
            }
        }
    }

    // ---------- the versions saved ----------
    SettingCard {
        objectName: "modelVersions"
        visible: ModelSetup.history.length > 0
        title: qsTr("Версии")
        Repeater {
            model: ModelSetup.history
            delegate: SettingRow {
                id: version
                required property var modelData
                title: qsTr("Версия %1").arg(modelData.version) + (modelData.current ? qsTr(" · сейчас") : "")
                hint: modelData.when + " · " + modelData.what
                PlainButton {
                    visible: !version.modelData.current
                    enabled: !ModelSetup.pending.revert
                    text: qsTr("Вернуть")
                    onClicked: ModelSetup.revert(version.modelData.version)
                }
            }
        }
    }
}
