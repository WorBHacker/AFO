import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// The models' settings (D39): for the chosen model - shown in the picker or not, its own name, what it can do, its
// prices, the answer's parameters its provider takes (with the presets), the default reasoning depth and a system
// prompt; «Все модели» - the general system prompt. Save makes a new version; an earlier one comes back from the list.
SettingsPage {  // a page of the settings window, an arrow back to its section (Д2.4)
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

    component Label: Text {
        color: Theme.p.faint
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.sm
        font.weight: Font.DemiBold
    }
    component Note: Text {
        width: parent ? parent.width : 400
        wrapMode: Text.Wrap
        color: Theme.p.muted
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.sm
    }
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
    // a text field with its label over it: the label stays when a value is typed
    component Labelled: Column {
        id: labelled
        property string fieldId
        property string label
        property string hint
        property alias field: input
        width: 170
        spacing: Theme.gap.xs
        Label { text: labelled.label }
        Field {
            id: input
            objectName: "field_" + labelled.fieldId
            width: parent.width
            placeholderText: labelled.hint
            onEditingFinished: ModelSetup.setField(labelled.fieldId, text)
        }
        DraftText { input: input; fieldId: labelled.fieldId }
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
    // a launch setting of llama-swap's config: the same field, its value from the launch draft
    component LaunchField: Column {
        id: launchField
        property string fieldId
        property string label
        property string hint
        property alias field: launchInput
        width: 150
        spacing: Theme.gap.xs
        Label { text: launchField.label }
        Field {
            id: launchInput
            objectName: "launch_" + launchField.fieldId
            width: parent.width
            placeholderText: launchField.hint
            onEditingFinished: ModelSetup.setLaunch(launchField.fieldId, text)
        }
        LaunchText { input: launchInput; fieldId: launchField.fieldId }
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
    Row {
        width: parent.width
        spacing: Theme.gap.lg
        PlainButton {
            id: chooser
            objectName: "chooseModelToSet"
            maxWidth: parent.width * 0.6
            iconName: ModelSetup.general ? "layers" : "cpu"
            text: ModelSetup.title + "  ▾"
            onClicked: { menu.anchor = chooser; menu.open() }
        }
        Text {
            width: parent.width - chooser.width - 10
            anchors.verticalCenter: parent.verticalCenter
            text: ModelSetup.subtitle
            elide: Text.ElideRight
            color: Theme.p.faint
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
        }
    }
    // a slow hub: the sheet says it reads the model, not an empty silence (0.1.15 step 8б)
    Note {
        objectName: "modelLoading"
        visible: ModelSetup.loading
        text: qsTr("Читаю настройки модели…")
        leftPadding: modelDots.room
        WaitDots { id: modelDots }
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
        spacing: Theme.gap.md
        Note { text: qsTr("Этот промпт получает каждая модель хаба — в чатах, у агентов, в прокси OpenAI. После него идут промпт модели, инструкции чата и роль агента.") }
        Prompt { width: parent.width; fieldId: "system_prompt"; hint: qsTr("Например: «Отвечай по-русски, коротко; код — с пояснением в одну строку»") }

        SectionTitle { text: qsTr("Роли — какая модель что делает") }
        Repeater {
            model: ModelSetup.roleRows
            delegate: Item {
                required property var modelData
                width: parent.width
                height: 44
                Column {
                    width: parent.width - roleButton.width - 12
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: Theme.gap.hair
                    Text {
                        width: parent.width
                        elide: Text.ElideRight
                        text: modelData.name
                        color: Theme.p.text
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.md
                    }
                    Text {
                        width: parent.width
                        text: modelData.hint
                        elide: Text.ElideRight
                        color: Theme.p.faint
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.xs
                    }
                }
                PlainButton {
                    id: roleButton
                    objectName: "role_" + modelData.id
                    anchors.right: parent.right
                    anchors.verticalCenter: parent.verticalCenter
                    implicitWidth: 240
                    iconName: modelData.model ? "cpu" : ""
                    text: modelData.modelName
                    onClicked: { roleMenu.role = modelData.id; roleMenu.anchor = roleButton; roleMenu.open() }
                }
            }
        }
    }
    Row {
        visible: ModelSetup.general
        spacing: Theme.gap.md
        PlainButton {
            objectName: "exportModelSettings"
            enabled: !ModelSetup.pending.exportTo
            iconName: "external"
            text: qsTr("Сохранить настройки всех моделей в файл…")
            onClicked: exportDialog.open()
        }
        PlainButton {
            objectName: "importModelSettings"
            enabled: !ModelSetup.pending.importFrom
            iconName: "folder"
            text: qsTr("Загрузить из файла…")
            onClicked: importDialog.open()
        }
    }
    Note {
        objectName: "pendingFileText"
        visible: ModelSetup.general && text !== ""
        text: ModelSetup.pending.exportTo || ModelSetup.pending.importFrom || ""
        leftPadding: fileDots.room
        WaitDots { id: fileDots }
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

        SectionTitle { text: qsTr("В выборе модели") }
        Row {
            spacing: Theme.gap.xl
            Segmented {
                objectName: "modelShown"
                options: [{ id: "shown", name: qsTr("Показывать") }, { id: "hidden", name: qsTr("Скрыть") }]
                value: ModelSetup.draft.hidden ? "hidden" : "shown"
                onPicked: (id) => ModelSetup.setFlag("hidden", id === "hidden")
            }
            Field {
                id: ownName
                objectName: "field_name"
                width: 300
                placeholderText: qsTr("Своё имя (иначе — как у поставщика)")
                onEditingFinished: ModelSetup.setField("name", text)
                DraftText { input: ownName; fieldId: "name" }
            }
        }
        Row {  // 25.5: the user's word on its Russian - the advice and the cards' writer pass it by
            spacing: Theme.gap.xl
            Segmented {
                objectName: "modelRussian"
                options: [{ id: "good", name: qsTr("По-русски пишет хорошо") },
                          { id: "weak", name: qsTr("С ошибками") }]
                value: ModelSetup.draft.weak_russian ? "weak" : "good"
                onPicked: (id) => ModelSetup.setFlag("weak_russian", id === "weak")
            }
            Text {
                anchors.verticalCenter: parent.verticalCenter
                width: 300
                wrapMode: Text.Wrap
                text: qsTr("С ошибками — хаб не советует её для чатов и не берёт для карточек проектов")
                color: Theme.p.faint
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.sm
            }
        }

        SectionTitle { text: qsTr("Возможности — если поставщик сообщает неверно") }
        Flow {
            width: parent.width
            spacing: Theme.gap.xl
            Labelled { id: capabilityContext; fieldId: "context"; label: qsTr("Контекст, токенов"); hint: qsTr("как у поставщика") }
            Column {
                spacing: Theme.gap.xs
                Label { text: qsTr("Инструменты") }
                Segmented {
                    options: [{ id: "", name: qsTr("как есть") }, { id: "yes", name: qsTr("да") }, { id: "no", name: qsTr("нет") }]
                    value: ModelSetup.draft.tools || ""
                    onPicked: (id) => ModelSetup.setField("tools", id)
                }
            }
            Column {  // («Стабилизация» portion 9, step 5) whether it really calls them: one short request
                visible: ModelSetup.local
                spacing: Theme.gap.xs
                width: 340
                PlainButton {
                    objectName: "probeTools"
                    enabled: !ModelSetup.probing
                    iconName: "bolt"
                    text: qsTr("Проверить вызовом")
                    onClicked: ModelSetup.probeTools()
                }
                Text {
                    objectName: "toolsProbe"
                    visible: text !== ""
                    width: parent.width
                    wrapMode: Text.Wrap
                    text: ModelSetup.toolsProbe
                    color: ModelSetup.probeFailed ? Theme.p.error : Theme.p.faint
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                }
            }
            Column {
                spacing: Theme.gap.xs
                Label { text: qsTr("Картинки (зрение)") }
                Segmented {
                    options: [{ id: "", name: qsTr("как есть") }, { id: "yes", name: qsTr("да") }, { id: "no", name: qsTr("нет") }]
                    value: ModelSetup.draft.vision || ""
                    onPicked: (id) => ModelSetup.setField("vision", id)
                }
            }
        }

        SectionTitle { visible: !ModelSetup.local; text: qsTr("Цены, $ за 1 млн токенов — свои вместо поставщика (с датой)") }
        Flow {
            visible: !ModelSetup.local
            width: parent.width
            spacing: Theme.gap.xl
            Repeater {
                model: ModelSetup.priceFields
                delegate: Labelled {
                    required property var modelData
                    width: 150
                    fieldId: modelData.id
                    label: modelData.name
                    hint: modelData.hint
                }
            }
        }

        SectionTitle { text: qsTr("Параметры ответа") }
        Note {
            visible: ModelSetup.accepts.length === 0
            text: qsTr("Поставщик этой модели не принимает параметров ответа — хаб их не отправит.")
        }
        Row {
            visible: ModelSetup.accepts.indexOf("temperature") >= 0  // the presets are temperatures and samplers
            spacing: Theme.gap.lg
            Label { text: qsTr("Заготовка"); anchors.verticalCenter: parent.verticalCenter }
            Segmented {
                objectName: "modelPreset"
                options: ModelSetup.presets
                value: ModelSetup.draft.preset || ""
                onPicked: (id) => ModelSetup.applyPreset(id)
            }
        }
        Flow {
            width: parent.width
            spacing: Theme.gap.xl
            Repeater {
                model: ModelSetup.numberFields
                delegate: Labelled {
                    required property var modelData
                    width: 150
                    fieldId: modelData.id
                    label: modelData.name
                    hint: modelData.hint
                }
            }
        }
        Column {
            visible: ModelSetup.accepts.indexOf("stop") >= 0
            width: parent.width
            spacing: Theme.gap.xs
            Label { text: qsTr("Стоп-последовательности — по одной на строку, до 4") }
            Prompt { width: parent.width; height: 64; fieldId: "stop"; hint: qsTr("Модель останавливается, дойдя до любой из них") }
        }
        Row {
            visible: ModelSetup.accepts.indexOf("thinking") >= 0
            spacing: Theme.gap.lg
            Label { text: qsTr("Размышления"); anchors.verticalCenter: parent.verticalCenter }
            Segmented {
                objectName: "modelThinking"
                options: [{ id: "", name: qsTr("как у модели") }, { id: "on", name: qsTr("включены") }, { id: "off", name: qsTr("выключены") }]
                value: ModelSetup.draft.thinking || ""
                onPicked: (id) => ModelSetup.setField("thinking", id)
            }
        }
        // a Strata model whose abliteration is a vector applied while it runs: switched per answer (2026-10-28)
        Column {
            visible: ModelSetup.accepts.indexOf("refusal_vector") >= 0
            width: parent.width
            spacing: Theme.gap.xs
            Row {
                spacing: Theme.gap.lg
                Label { text: qsTr("Снятие отказов (abliterated)"); anchors.verticalCenter: parent.verticalCenter }
                Segmented {
                    objectName: "modelRefusalVector"
                    options: [{ id: "", name: qsTr("как у модели") }, { id: "on", name: qsTr("включено") }, { id: "off", name: qsTr("выключено") }]
                    value: ModelSetup.draft.refusal_vector || ""
                    onPicked: (id) => ModelSetup.setField("refusal_vector", id)
                }
            }
            Text {
                width: parent.width
                wrapMode: Text.Wrap
                text: qsTr("Strata накладывает на модель вектор, который убирает отказы отвечать. Выключено — обычная модель, как её выпустили: на некоторые темы может отказаться. «Как у модели» — включено. Модель не перезагружается; у новой задачи агента можно выбрать своё.")
                color: Theme.p.faint
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.sm
            }
        }
        Column {
            width: parent.width
            spacing: Theme.gap.xs
            Label { text: qsTr("Глубина размышлений, когда выбираете эту модель") }
            Segmented {
                objectName: "modelEffort"
                width: parent.width
                options: ModelSetup.efforts
                value: ModelSetup.draft.effort || ""
                onPicked: (id) => ModelSetup.setField("effort", id)
            }
        }

        SectionTitle { text: qsTr("Системный промпт модели") }
        Prompt { width: parent.width; fieldId: "system_prompt"; hint: qsTr("Идёт после общего промпта и перед инструкциями чата") }

        // ---------- for the experienced: how much context the model gets ----------
        Text {
            objectName: "budgetsToggle"
            text: "<a href=\"x\">" + (budgets.visible ? "▾ " : "▸ ") + qsTr("Для опытных: бюджеты контекста и порции инструментов") + "</a>"
            textFormat: Text.StyledText
            linkColor: Theme.p.link
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.md
            onLinkActivated: budgets.visible = !budgets.visible
            HoverHandler { cursorShape: Qt.PointingHandCursor }
        }
        Column {
            id: budgets
            objectName: "budgetFields"
            visible: false
            width: parent.width
            spacing: Theme.gap.md
            Note { text: qsTr("Сколько контекста модель получает с каждым сообщением (слои L0–L4) и сколько отдают за раз её инструменты. Пусто — как у всех моделей; облачным больше — дороже каждый шаг.") }
            Flow {
                width: parent.width
                spacing: Theme.gap.xl
                Repeater {
                    model: ModelSetup.budgetFields
                    delegate: Labelled {
                        required property var modelData
                        width: 200
                        fieldId: modelData.id
                        label: modelData.name
                        hint: modelData.hint
                    }
                }
            }
        }

        // ---------- how llama-swap starts it (local models) ----------
        Column {
            id: launchSection
            objectName: "launchSection"
            visible: ModelSetup.launch.engine !== undefined
            width: parent.width
            spacing: Theme.gap.lg
            SectionTitle { text: qsTr("Запуск в llama-swap — config.yaml") }
            Note {
                visible: ModelSetup.launch.engine === "strata" && !ModelSetup.launch.strata
                text: qsTr("Запускается через Strata по профилю %1 — его настройки меняет сама Strata. Здесь — только выгрузка по времени.").arg(ModelSetup.launch.profile || "")
            }
            // 45.1в: a model AFO installed through its own Strata - Strata prepares it again with these
            Column {
                objectName: "strataSettings"
                visible: ModelSetup.launch.strata === true
                width: parent.width
                spacing: Theme.gap.md
                Note {
                    width: parent.width
                    text: qsTr("Установлена AFO через Strata. Strata подготовит модель заново с этими настройками и проверит запуск; если не запустится — вернёт прежние.")
                }
                Row {
                    spacing: Theme.gap.lg
                    Label { width: 150; text: qsTr("Контекст, токенов"); anchors.verticalCenter: parent.verticalCenter }
                    Segmented {
                        objectName: "strata_context"
                        options: ModelSetup.strataChoices.context || []
                        value: ModelSetup.strataDraft.context || ""
                        onPicked: (id) => ModelSetup.setStrata("context", id)
                    }
                }
                Row {
                    spacing: Theme.gap.lg
                    Label { width: 150; text: qsTr("Память разговора"); anchors.verticalCenter: parent.verticalCenter }
                    Segmented {
                        objectName: "strata_kv"
                        options: ModelSetup.strataChoices.kv || []
                        value: ModelSetup.strataDraft.kv || ""
                        onPicked: (id) => ModelSetup.setStrata("kv", id)
                    }
                }
                Row {
                    spacing: Theme.gap.lg
                    Label { width: 150; text: qsTr("Запросов сразу"); anchors.verticalCenter: parent.verticalCenter }
                    Segmented {
                        objectName: "strata_parallel"
                        options: ModelSetup.strataChoices.parallel || []
                        value: ModelSetup.strataDraft.parallel || ""
                        onPicked: (id) => ModelSetup.setStrata("parallel", id)
                    }
                }
                Row {
                    spacing: Theme.gap.lg
                    Label { width: 150; text: qsTr("Угадывание вперёд"); anchors.verticalCenter: parent.verticalCenter }
                    Segmented {
                        objectName: "strata_drafting"
                        options: ModelSetup.strataChoices.drafting || []
                        value: ModelSetup.strataDraft.drafting || ""
                        onPicked: (id) => ModelSetup.setStrata("drafting", id)
                    }
                }
                PlainButton {
                    objectName: "saveStrata"
                    kind: "primary"
                    iconName: "check"
                    enabled: ModelSetup.strataDirty && !ModelSetup.launchBusy
                    text: qsTr("Подготовить заново")
                    onClicked: ModelSetup.saveStrata()
                }
            }
            Note {
                visible: ModelSetup.launch.editable === true
                text: "llama.cpp · " + (ModelSetup.launch.file || "") + (ModelSetup.launch.mmproj ? qsTr(" · с проектором картинок") : "")
            }
            Note {  // a block the window does not edit: a one-line command, or one the hub cannot read
                visible: !!ModelSetup.launch.problem
                text: ModelSetup.launch.problem || ""
            }
            Segmented {
                objectName: "launchPreset"
                visible: ModelSetup.launch.editable === true
                width: parent.width
                options: [{ id: "fast", name: qsTr("Быстрее") }, { id: "balanced", name: qsTr("Баланс") },
                          { id: "quality", name: qsTr("Качественнее") }]
                value: ModelSetup.launchPreset
                onPicked: (id) => ModelSetup.applyLaunchPreset(id)
            }
            Row {  // portion 8, step 7: a model set by the old «Быстрее» (8 thousand) matches none of the three now
                objectName: "launchOldFast"
                visible: ModelSetup.launch.editable === true && ModelSetup.launchOldFast
                width: parent.width
                spacing: Theme.gap.lg
                Text {
                    width: parent.width - newFast.width - parent.spacing
                    anchors.verticalCenter: parent.verticalCenter
                    wrapMode: Text.Wrap
                    text: qsTr("Сейчас — прежнее «Быстрее»: 8 тыс. контекста. Новое «Быстрее» — 16 тыс.")
                    color: Theme.p.text_soft
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                }
                PlainButton {
                    id: newFast
                    objectName: "launchNewFast"
                    enabled: !ModelSetup.launchBusy
                    text: qsTr("Поставить новое")
                    onClicked: ModelSetup.takeNewFast()
                }
            }
            Text {  // 0.1.15: whether the model with these settings fits the graphics card, in plain words
                objectName: "launchVerdict"
                visible: ModelSetup.launch.editable === true && text !== ""
                width: parent.width
                wrapMode: Text.Wrap
                text: ModelSetup.launchVerdict
                color: ModelSetup.launchVerdictTone === "error" ? Theme.p.error : ModelSetup.launchVerdictTone === "warn" ? Theme.p.warn : ModelSetup.launchVerdictTone === "ok" ? Theme.p.ok : Theme.p.text_soft
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.md
            }
            Note {
                visible: ModelSetup.launch.editable === true
                text: qsTr("Быстрее — модель помнит последние ~16 тыс. токенов разговора; Баланс — ~32 тыс.; Качественнее — до ~64 тыс. и кэш без сжатия, но больше видеопамяти. На видеокарту ляжет столько модели, сколько поместится. Ниже — точные настройки и оценка, поместится ли.")
            }
            Flow {
                visible: ModelSetup.launch.editable === true
                width: parent.width
                spacing: Theme.gap.xl
                LaunchField { id: launchContext; fieldId: "context"; label: qsTr("Контекст, токенов"); hint: qsTr("например 32768") }
                LaunchField { fieldId: "parallel"; label: qsTr("Параллельных запросов"); hint: "1" }
                Column {
                    spacing: Theme.gap.xs
                    Label { text: "Flash attention" }
                    Segmented {
                        options: [{ id: "on", name: qsTr("вкл") }, { id: "off", name: qsTr("выкл") }, { id: "auto", name: qsTr("авто") }]
                        value: ModelSetup.launchDraft.flash_attn || "auto"
                        onPicked: (id) => ModelSetup.setLaunch("flash_attn", id)
                    }
                }
            }
            Row {
                visible: ModelSetup.launch.editable === true
                spacing: Theme.gap.lg
                Label { text: qsTr("Слои на видеокарте"); anchors.verticalCenter: parent.verticalCenter }
                Segmented {
                    objectName: "launchLayers"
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
            Row {
                visible: ModelSetup.launch.editable === true
                spacing: Theme.gap.lg
                Label { text: qsTr("Сжатие KV-кэша"); anchors.verticalCenter: parent.verticalCenter }
                Segmented {
                    objectName: "launchCache"
                    options: ModelSetup.cacheChoices
                    value: ModelSetup.launchDraft.cache_type || "f16"
                    onPicked: (id) => ModelSetup.setLaunch("cache_type", id)
                }
            }
            // a Mixture-of-Experts model's experts (44.5): on the card, those of the first N layers in RAM, or all in
            // RAM with a cache of them on the card
            Row {
                objectName: "launchExperts"
                visible: ModelSetup.launch.editable === true && ModelSetup.launchDraft.moe_mode !== undefined
                spacing: Theme.gap.lg
                Label { text: qsTr("Эксперты MoE"); anchors.verticalCenter: parent.verticalCenter }
                Segmented {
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
            LaunchField { fieldId: "ttl_min"; label: qsTr("Выгружать без запросов, мин"); hint: qsTr("0 — никогда"); width: 210 }
            // launch settings by measurement (15.2): llama-bench of the same build, the fastest written and checked
            Column {
                objectName: "tuneSection"
                visible: ModelSetup.launch.editable === true
                width: parent.width
                spacing: Theme.gap.sm
                Label { text: qsTr("Подбор по замерам") }
                Text {
                    objectName: "tuneText"
                    width: parent.width
                    wrapMode: Text.Wrap
                    text: ModelSetup.tuneText
                    leftPadding: tuneDots.room
                    WaitDots { id: tuneDots }
                    color: ModelSetup.tuneTone === "error" ? Theme.p.error : ModelSetup.tuneTone === "ok" ? Theme.p.ok : Theme.p.text_soft
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                }
                Text {
                    objectName: "moeText"
                    visible: text !== ""
                    width: parent.width
                    wrapMode: Text.Wrap
                    text: ModelSetup.moeText
                    color: ModelSetup.moeTone === "error" ? Theme.p.error : ModelSetup.moeTone === "ok" ? Theme.p.ok : Theme.p.text_soft
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                }
                Row {
                    spacing: Theme.gap.md
                    PlainButton {
                        objectName: "tuneModel"
                        enabled: !ModelSetup.tuneBusy && !ModelSetup.launchDirty && !ModelSetup.pending.tune
                        iconName: "activity"
                        text: qsTr("Подобрать по замерам")
                        onClicked: ModelSetup.tune()
                    }
                    PlainButton {
                        objectName: "tuneAll"
                        enabled: !ModelSetup.tuneBusy && !ModelSetup.pending.tuneAll
                        text: qsTr("Для всех моделей")
                        onClicked: ModelSetup.tuneAll()
                    }
                    PlainButton {
                        objectName: "tuneCancel"
                        visible: ModelSetup.tuneBusy
                        enabled: !ModelSetup.pending.tuneCancel
                        text: qsTr("Остановить")
                        onClicked: ModelSetup.tuneCancel()
                    }
                }
                OnOff {
                    objectName: "tuneAuto"
                    maxWidth: parent.width
                    enabled: !ModelSetup.pending.tuneAuto
                    text: qsTr("Подбирать сами — после установки модели и обновления llama.cpp")
                    checked: ModelSetup.tuneAuto
                    onSwitched: (on) => ModelSetup.setTuneAuto(on)
                }
                // guessing ahead (42.6): what the model runs with and what it gave; «Ускорить» - its draft model and
                // the measuring at once
                Label { text: qsTr("Угадывание вперёд") }
                Text {
                    objectName: "specText"
                    width: parent.width
                    wrapMode: Text.Wrap
                    text: ModelSetup.specText
                    leftPadding: specDots.room
                    WaitDots { id: specDots }
                    color: ModelSetup.specTone === "error" ? Theme.p.error : ModelSetup.specTone === "ok" ? Theme.p.ok : Theme.p.text_soft
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                }
                Row {
                    spacing: Theme.gap.md
                    PlainButton {
                        objectName: "speedUp"
                        enabled: !ModelSetup.tuneBusy && !ModelSetup.speedBusy && !ModelSetup.launchDirty
                                 && !ModelSetup.pending.speedUp
                        iconName: "bolt"
                        text: qsTr("Ускорить")
                        onClicked: ModelSetup.speedUp()
                    }
                    PlainButton {
                        objectName: "speedOff"
                        visible: ModelSetup.specOn
                        enabled: !ModelSetup.tuneBusy && !ModelSetup.launchDirty && !ModelSetup.pending.speedOff
                        text: qsTr("Снять ускорение")
                        onClicked: ModelSetup.speedOff()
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
            Text {
                objectName: "launchEstimate"
                visible: text !== ""
                width: parent.width
                wrapMode: Text.Wrap
                text: ModelSetup.launchEstimate
                color: ModelSetup.launchEstimateTone === "error" ? Theme.p.error : ModelSetup.launchEstimateTone === "warn" ? Theme.p.warn : Theme.p.text_soft
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.md
            }
            Row {
                spacing: Theme.gap.md
                PlainButton {
                    objectName: "saveLaunch"
                    kind: "primary"
                    iconName: "check"
                    enabled: ModelSetup.launchDirty && !ModelSetup.launchBusy
                    text: qsTr("Записать в config.yaml")
                    onClicked: ModelSetup.saveLaunch()
                }
                PlainButton {
                    objectName: "trialLaunch"
                    enabled: !ModelSetup.launchBusy
                    iconName: "bolt"
                    text: qsTr("Проверить запуск")
                    onClicked: ModelSetup.trialLaunch()
                }
            }
            Text {
                objectName: "launchStatus"
                visible: text !== ""
                width: parent.width
                wrapMode: Text.Wrap
                text: ModelSetup.launchStatus
                leftPadding: launchDots.room
                WaitDots { id: launchDots }
                color: ModelSetup.launchFailed ? Theme.p.error : Theme.p.text_soft
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.sm
            }
        }
    }

    // ---------- saving, checking ----------
    Text {
        objectName: "modelSettingsError"
        visible: text !== ""
        width: parent.width
        wrapMode: Text.Wrap
        text: ModelSetup.error
        color: Theme.p.error
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.md
    }
    Row {
        spacing: Theme.gap.md
        PlainButton {
            objectName: "saveModelSettings"
            kind: "primary"
            iconName: "check"
            // not read: the fields are not this model's settings (the settings' audit, Н24)
            enabled: ModelSetup.dirty && !ModelSetup.loading && !ModelSetup.pending.save && !ModelSetup.unread
            text: qsTr("Сохранить")
            onClicked: ModelSetup.save()
        }
        PlainButton {
            visible: ModelSetup.dirty
            text: qsTr("Отменить изменения")
            onClicked: ModelSetup.discard()
        }
        PlainButton {
            objectName: "checkModel"
            visible: !ModelSetup.general
            enabled: !ModelSetup.checking
            iconName: "bolt"
            text: ModelSetup.dirty ? qsTr("Проверить (сохранённые)") : qsTr("Проверить")
            onClicked: ModelSetup.check()
        }
    }
    Note {
        objectName: "pendingSaveText"
        visible: text !== ""
        text: ModelSetup.pending.save || ModelSetup.pending.revert || ""
        leftPadding: saveDots.room
        WaitDots { id: saveDots }
    }
    Text {
        objectName: "modelCheck"
        visible: text !== ""
        width: parent.width
        wrapMode: Text.Wrap
        text: ModelSetup.checkText
        color: ModelSetup.checkFailed ? Theme.p.error : Theme.p.text_soft
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.md
    }

    SectionTitle { visible: ModelSetup.history.length > 0; text: qsTr("Версии") }
    Column {
        objectName: "modelVersions"
        width: parent.width
        spacing: Theme.gap.xxs
        Repeater {
            model: ModelSetup.history
            delegate: Item {
                required property var modelData
                width: parent.width
                height: 32
                Text {
                    width: parent.width - back.width - 10
                    anchors.verticalCenter: parent.verticalCenter
                    text: "v" + modelData.version + " · " + modelData.when + " · " + modelData.what
                          + (modelData.current ? qsTr(" · сейчас") : "")
                    elide: Text.ElideRight
                    color: modelData.current ? Theme.p.text : Theme.p.muted
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                }
                PlainButton {
                    id: back
                    visible: !modelData.current
                    anchors.right: parent.right
                    anchors.verticalCenter: parent.verticalCenter
                    implicitHeight: 26
                    enabled: !ModelSetup.pending.revert
                    text: qsTr("Вернуть")
                    onClicked: ModelSetup.revert(modelData.version)
                }
            }
        }
    }
}
