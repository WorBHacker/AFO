import QtQuick
import QtQuick.Controls.Basic

// The context inspector (D22): what the hub gives the model about this chat's projects - each block with its size
// and text - and what the next messages will carry: the map and the live state on or off, pinned files. A chat with no
// project has its own instructions and the way it answers here, and nothing about projects (Ч42).
Sheet {
    id: sheet
    readonly property bool projects: Chat.chatProjects.length > 0
    objectName: "contextSheet"
    title: projects ? qsTr("Контекст чата") : qsTr("Указания чата")
    iconName: projects ? "layers" : "edit"
    onAboutToShow: Chat.loadContext()

    Text {
        width: parent.width
        wrapMode: Text.Wrap
        lineHeight: 1.3
        text: !sheet.projects ? qsTr("Что модель помнит весь этот чат. Изменения действуют со следующего сообщения.")
              : qsTr("Что хаб сообщает модели о проектах этого чата. Изменения действуют со следующего сообщения: отправленное остаётся в беседе как было — так модель и её кэш видят одно и то же начало.")
        textFormat: Text.PlainText
        color: Theme.p.muted
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.sm
    }

    Text {
        visible: sheet.projects
        text: Chat.contextTokens > 0 ? qsTr("В беседе ≈ %1 токенов контекста").arg(Chat.contextTokens) : qsTr("Контекста пока нет: он появится с первым сообщением")
        textFormat: Text.PlainText
        color: Theme.p.text
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.md
        font.weight: Font.DemiBold
    }

    SectionTitle { visible: sheet.projects; text: qsTr("Что идёт со следующими сообщениями") }
    Row {
        visible: sheet.projects
        spacing: Theme.gap.md
        OnOff {
            objectName: "contextMap"
            text: qsTr("Карта проектов")
            checked: !!Chat.contextSettings.map
            onSwitched: (on) => Chat.setContextLayer("map", on)
        }
        OnOff {
            objectName: "contextLive"
            text: qsTr("Что происходит сейчас")
            checked: !!Chat.contextSettings.live
            onSwitched: (on) => Chat.setContextLayer("live", on)
        }
    }
    // which projects the map tells the model of («Стабилизация», portion 5: not every project of AFO)
    Column {
        objectName: "contextMapProjects"
        visible: sheet.projects && !!Chat.contextSettings.map && Chat.contextMapRows.length > 0
        width: parent.width
        spacing: Theme.gap.xxs
        Text {
            width: parent.width
            wrapMode: Text.Wrap
            lineHeight: 1.3
            text: Chat.contextSettings.map_chosen ? qsTr("На карте — проекты, которые вы отметили.")
                  : qsTr("На карте — проекты этого чата и связанные с ними. Отметьте другие, если они касаются чата.")
            textFormat: Text.PlainText
            color: Theme.p.muted
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
        }
        Repeater {
            model: Chat.contextMapRows
            delegate: Tick {  // a project on or off the map: its name, what it is to the chat
                required property var modelData
                objectName: "mapProject_" + modelData.name
                width: parent ? parent.width : implicitWidth
                checked: modelData.on
                text: modelData.name
                note: modelData.note
                onSwitched: Chat.toggleMapProject(modelData.id)
            }
        }
        PlainButton {
            objectName: "mapDefault"
            visible: !!Chat.contextSettings.map_chosen
            text: qsTr("Как по умолчанию")
            onClicked: Chat.resetMapProjects()
        }
    }

    // (76.7) the connections this chat may use: one turned off - its tools are refused here
    SectionTitle { visible: Chat.chatConnectors.length > 0; text: qsTr("Подключения этого чата") }
    Column {
        objectName: "chatConnectors"
        visible: Chat.chatConnectors.length > 0
        width: parent.width
        spacing: Theme.gap.xxs
        Repeater {
            model: Chat.chatConnectors
            delegate: Tick {
                required property var modelData
                objectName: "chatConnector_" + modelData.id
                width: parent ? parent.width : implicitWidth
                checked: modelData.on
                text: modelData.name
                note: modelData.cloud ? "" : qsTr("закрыто для облачных моделей")
                onSwitched: Chat.setChatConnector(modelData.id, !modelData.on)
            }
        }
    }

    // (83.5) «Фильтр личного»: names, addresses, phones, numbers out of what goes to a cloud model
    SectionTitle { text: qsTr("Скрывать личное перед облаком") }
    Segmented {
        objectName: "personalSwitch"
        width: parent.width
        // the default named as the other defaults of these settings are - «Как в настройках» (Д16.3)
        options: [{ id: "all", name: Chat.personal.all ? qsTr("Как в настройках: да") : qsTr("Как в настройках: нет") },
                  { id: "on", name: qsTr("Да") }, { id: "off", name: qsTr("Нет") }]
        value: Chat.personal.own === true ? "on" : Chat.personal.own === false ? "off" : "all"
        onPicked: (id) => Chat.setChatPersonal(id)
    }
    Text {
        width: parent.width
        wrapMode: Text.Wrap
        text: qsTr("Имена, адреса, телефоны, почта и номера уходят облачной модели метками, таблица замен остаётся здесь. Фильтр находит не всё: проверьте, что ушло. Картинки не проверяются; Claude Code и Codex читают файлы сами.")
              + (Chat.personal.finder ? "" : "\n" + qsTr("Имена не скрываются: нет локальной модели."))  // its own line (Д16.3)
        textFormat: Text.PlainText
        color: Theme.p.muted
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.sm
    }
    Row {
        spacing: Theme.gap.sm
        Field { id: hideField; objectName: "hideAlso"; width: 220; placeholderText: qsTr("Скрыть ещё это") }
        PlainButton { text: qsTr("Скрыть"); onClicked: { Chat.hideAlso(hideField.text); hideField.text = "" } }
    }
    Column {  // (83.4) «Что ушло в облако»: the last message's request as it went, and what each label stands for
        objectName: "personalSent"
        visible: !!Chat.personal.sent
        width: parent.width
        spacing: Theme.gap.xxs
        Text {
            text: qsTr("Что ушло в облако")
            color: Theme.p.text
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.md
            font.weight: Font.DemiBold
        }
        Text {
            width: parent.width
            wrapMode: Text.WrapAnywhere
            maximumLineCount: 8
            elide: Text.ElideRight
            text: (Chat.personal.sent || {}).text || ""
            textFormat: Text.PlainText
            color: Theme.p.text_soft
            font.family: Theme.monoFont
            font.pixelSize: Theme.font.sm
        }
        Repeater {
            model: (Chat.personal.sent || {}).labels || []
            delegate: Row {
                required property var modelData
                spacing: Theme.gap.sm
                Text {
                    textFormat: Text.PlainText
                    text: modelData.label + " — " + modelData.value
                    color: Theme.p.muted
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                }
                PlainButton { text: qsTr("Не скрывать"); onClicked: Chat.letGo(modelData.value) }
            }
        }
    }

    SectionTitle { visible: sheet.projects; text: qsTr("Права модели в этом чате") }
    Segmented {
        visible: sheet.projects
        objectName: "chatMode"
        width: parent.width
        options: [{ id: "read_only", name: qsTr("Только чтение") }, { id: "ask", name: qsTr("Спрашивать") },
                  { id: "sandbox", name: qsTr("Песочница") }, { id: "trusted", name: qsTr("Доверенный") }]
        value: Chat.contextSettings.mode || "ask"
        onPicked: (id) => Chat.setChatMode(id)
    }
    Text {
        visible: sheet.projects
        width: parent.width
        wrapMode: Text.Wrap
        text: Chat.contextSettings.mode === "read_only" ? qsTr("Модель только читает: правки файлов она предложит словами.")
              : Chat.contextSettings.mode === "trusted" ? qsTr("Модель правит файлы и запускает команды в прикреплённых проектах без вопроса. Удаление и необратимое не делает, пока вы не разрешите. Каждую правку можно откатить в обзоре проекта.")
              : Chat.contextSettings.mode === "sandbox" ? qsTr("Модель правит без вопроса, но не сам проект, а его копию — от последнего коммита, на своей ветке. Потом вы смотрите изменения и применяете их к проекту или отбрасываете. Нужен git-проект.")
              : qsTr("Каждую правку файла модель показывает карточкой над чатом с diff и ждёт ответа.")
        textFormat: Text.PlainText
        color: Theme.p.muted
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.sm
    }

    SectionTitle { text: qsTr("Указания этого чата") }  // as the sheet is named, «Указания чата» (Д16.3)
    Rectangle {
        width: parent.width
        height: 96
        radius: Theme.radius.md
        color: Theme.p.card
        border.color: chatInstructions.activeFocus ? Theme.p.accent : Theme.p.hairline_strong
        ScrollView {
            anchors.fill: parent
            TextArea {
                id: chatInstructions
                objectName: "chatInstructions"
                placeholderText: qsTr("Только для этого чата — после общего промпта и промпта модели. Например: «пиши тесты на pytest»")
                placeholderTextColor: Theme.p.faint
                text: Chat.contextSettings.instructions || ""
                wrapMode: TextArea.Wrap
                selectByMouse: true
                color: Theme.p.text
                selectionColor: Theme.p.selection
                selectedTextColor: Theme.p.text
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.md
                padding: 10
                background: null
                onEditingFinished: Chat.setChatInstructions(text)
            }
        }
    }
    Flow {  // (80.1) the named instruction presets: one put in the chat's instructions; the text kept as one
        objectName: "instructionPresets"
        width: parent.width
        spacing: Theme.gap.xs
        Repeater {
            model: Chat.instructionPresets
            delegate: Chip {
                required property var modelData
                menu: false
                text: modelData.name
                onClicked: { chatInstructions.text = modelData.text; Chat.setChatInstructions(modelData.text) }
            }
        }
        PlainButton {
            objectName: "savePreset"
            visible: chatInstructions.text.trim() !== ""
            text: qsTr("Сохранить как заготовку")
            onClicked: Chat.savePreset(chatInstructions.text)
        }
    }
    Text {
        width: parent.width
        wrapMode: Text.Wrap
        text: qsTr("Ответ в этом чате")
        color: Theme.p.faint
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.sm
        font.weight: Font.DemiBold
    }
    Segmented {
        objectName: "chatPreset"
        width: parent.width
        options: [{ id: "", name: qsTr("Как у модели") }, { id: "precise", name: qsTr("Точно") }, { id: "balanced", name: qsTr("Баланс") },
                  { id: "creative", name: qsTr("Творчески") }]
        value: Chat.contextSettings.preset || ""
        onPicked: (id) => Chat.setChatPreset(id)
    }

    SectionTitle { visible: sheet.projects; text: qsTr("Закреплённые файлы") }
    Text {
        visible: sheet.projects && (!Chat.contextSettings.pinned || Chat.contextSettings.pinned.length === 0)
        width: parent.width
        wrapMode: Text.Wrap
        text: qsTr("Нет. Закрепить файл — кнопка со скрепкой в просмотре файла проекта: его начало (до 200 строк) будет в контексте, и снова — когда файл изменится.")
        color: Theme.p.faint
        lineHeight: 1.3
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.sm
    }
    Repeater {
        model: Chat.contextSettings.pinned || []
        delegate: Item {
            id: pin
            required property var modelData
            required property int index
            width: parent ? parent.width : 0
            height: 30
            Icon { anchors.verticalCenter: parent.verticalCenter; name: "pin"; size: 14; tint: Theme.p.muted }
            Text {
                x: 22
                anchors.verticalCenter: parent.verticalCenter
                width: Math.max(0, parent.width - x - 36)
                elide: Text.ElideMiddle
                text: pin.modelData.name
                textFormat: Text.PlainText
                color: Theme.p.text_soft
                font.family: Theme.monoFont
                font.pixelSize: Theme.font.sm
            }
            IconButton {
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                implicitWidth: 24
                implicitHeight: 24
                iconName: "close"
                tip: qsTr("Открепить")
                onClicked: Chat.unpinFile(pin.index)
            }
        }
    }

    SectionTitle { visible: sheet.projects || Chat.contextBlocks.length > 0; text: qsTr("Что модель уже получила") }
    Repeater {
        model: Chat.contextBlocks
        delegate: Column {
            id: block
            required property var modelData
            required property int index
            width: parent ? parent.width : 0
            spacing: Theme.gap.xs
            AbstractButton {
                id: head
                width: parent.width
                height: 32
                hoverEnabled: true
                onClicked: Chat.toggleContextBlock(block.index)
                background: Rectangle { radius: Theme.radius.md; color: head.hovered ? Theme.p.item_hover : "transparent" }
                contentItem: Item {
                    Icon {
                        x: 6
                        anchors.verticalCenter: parent.verticalCenter
                        name: block.modelData.open ? "chevron-down" : "chevron-right"
                        size: 13
                        tint: Theme.p.faint
                    }
                    Text {
                        x: 26
                        width: Math.max(0, Math.min(implicitWidth, parent.width - x - 130))
                        elide: Text.ElideRight
                        anchors.verticalCenter: parent.verticalCenter
                        text: block.modelData.label + (block.modelData.local ? qsTr("  · только локальным моделям") : "")
                        textFormat: Text.PlainText
                        color: Theme.p.text
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.md
                    }
                    Text {
                        anchors.right: parent.right
                        anchors.rightMargin: 8
                        anchors.verticalCenter: parent.verticalCenter
                        text: qsTr("≈ %1 ток.").arg(block.modelData.tokens) + (block.modelData.sent > 1 ? " · ×" + block.modelData.sent : "")
                        textFormat: Text.PlainText
                        color: Theme.p.faint
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.sm
                    }
                }
            }
            Rectangle {
                visible: !!block.modelData.open
                width: parent.width
                height: Math.min(320, text.implicitHeight + 16)
                radius: Theme.radius.md
                color: Theme.p.code_bg
                border.color: Theme.p.hairline
                Flickable {
                    id: scroller
                    anchors.fill: parent
                    anchors.margins: 8
                    contentWidth: text.width
                    contentHeight: text.implicitHeight
                    clip: true
                    boundsBehavior: Flickable.StopAtBounds
                    ScrollBar.vertical: ThinScrollBar {}
                    ScrollBar.horizontal: ThinScrollBar {}
                    TextEdit {
                        id: text
                        width: Math.max(implicitWidth, scroller.width)
                        readOnly: true
                        selectByMouse: true
                        textFormat: TextEdit.PlainText
                        wrapMode: TextEdit.NoWrap
                        text: block.modelData.text
                        color: Theme.p.text_soft
                        selectionColor: Theme.p.selection
                        selectedTextColor: Theme.p.text
                        font.family: Theme.monoFont
                        font.pixelSize: Theme.font.sm
                    }
                }
            }
        }
    }
}
