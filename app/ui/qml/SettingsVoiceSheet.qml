import QtQuick
import QtQuick.Controls.Basic

// Settings → «Голос» (68.6): dictation. The key held in any program and how it is held - the window's own
// (app/ui/dictation.py, app.ini; a Mac's keys come with 68.8): «Изменить…», and the next keys pressed are the new one,
// heard at once or refused in words. The language it is heard in and the recogniser that hears it - «Скачать» when it
// is not on this computer -, and the person's own words: what the recogniser writes for a word and how it is to be
// written (app/ui/voice_view.py; the hub keeps them and changes each phrase it hears). The chat's microphone hears the
// same language and the same words.
SettingsPage {
    id: sheet
    objectName: "settingsVoice"
    title: qsTr("Голос")
    iconName: "mic"
    navName: "settings_voice"
    warn: Dictation.available && Dictation.keyLost && !Dictation.catching  // the section's dot: the key is not heard
    onShown: Voice.load()
    onClosed: Dictation.stopCatching()

    SettingCard {
        title: qsTr("Диктовка")
        SettingRow {
            visible: Dictation.available
            title: qsTr("Клавиша диктовки")
            hintName: "dictationKeyHint"
            hint: Dictation.catching ? qsTr("Нажмите новое сочетание клавиш — Esc оставит прежнее")
                  : Dictation.keyNote !== "" ? Dictation.keyNote
                  : Dictation.mode === "hold" ? qsTr("Держите её в любой программе и говорите — текст встанет туда, где курсор")
                  : qsTr("Нажмите её в любой программе, скажите и нажмите ещё раз — текст встанет туда, где курсор")
            warn: !Dictation.catching && Dictation.keyNote !== ""
            more: qsTr("Сочетание — это одна или несколько клавиш Ctrl, Alt, Shift, Win и ещё одна: буква, цифра, F1–F24, пробел, Insert, Home, End, PageUp, PageDown или Pause. Если сочетание занято другой программой, AFO так и скажет и оставит прежнее. На раскладках с клавишей AltGr сочетание Ctrl+Alt работает как AltGr: если знак, который набирается с AltGr, перестал печататься, выберите другую клавишу.")
            Row {
                spacing: Theme.gap.lg
                Text {
                    objectName: "dictationKeyName"
                    visible: !Dictation.catching
                    anchors.verticalCenter: parent.verticalCenter
                    text: Dictation.key
                    color: Theme.p.text
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                    font.weight: Font.DemiBold
                }
                PlainButton {
                    objectName: "dictationKey"
                    anchors.verticalCenter: parent.verticalCenter
                    kind: Dictation.catching ? "quiet" : "plain"
                    text: Dictation.catching ? qsTr("Отмена") : qsTr("Изменить…")
                    onClicked: Dictation.catching ? Dictation.stopCatching() : Dictation.catchKey()
                }
            }
        }
        SettingRow {
            visible: Dictation.available
            title: qsTr("Как держать клавишу")
            Segmented {
                objectName: "dictationMode"
                options: [{ id: "hold", name: qsTr("Держать и говорить") },
                          { id: "press", name: qsTr("Нажать, сказать, нажать") }]
                value: Dictation.mode
                onPicked: (id) => Dictation.setMode(id)
            }
        }
        SettingRow {  // a Mac: the chat's microphone only, for now
            visible: !Dictation.available
            title: qsTr("Диктовка клавишей в любую программу")
            hint: qsTr("Пока только в Windows. Кнопка микрофона в чате работает и здесь")
        }
        SettingRow {
            id: languageRow
            readonly property var hearer: Voice.hearer
            title: qsTr("Язык диктовки")
            hintName: "dictationLanguageHint"
            hint: !hearer.name ? ""
                  : hearer.error !== "" ? qsTr("%1 не скачалась: %2").arg(hearer.name).arg(hearer.error)
                  : hearer.state === "ready" ? qsTr("Распознаёт %1").arg(hearer.name)
                  : hearer.state === "loading" ? qsTr("%1 скачивается: %2 %").arg(hearer.name).arg(hearer.percent)
                  : qsTr("Нужна модель %1 (%2): она распознаёт этот язык").arg(hearer.name).arg(hearer.size)
            warn: hearer.state === "missing"
            more: qsTr("Речь распознаёт программа на этом компьютере: запись никуда не уходит и удаляется, как только текст готов. Русский распознаёт GigaAM, остальные языки — Qwen3-ASR. «Как язык окна» — диктовка на том языке, на котором открыто окно AFO. Тот же язык слышит кнопка микрофона в чате.")
            Row {
                // its width said outright: a Chip takes its row's width as its room (Chip.qml), and a row as wide as
                // its children left the chip 39 points - its words past it (the window's bounds test)
                width: (modelGet.visible ? modelGet.width + spacing : 0)
                       + Math.min(Math.ceil(chipWords.advanceWidth) + languageChip.around + 2, 340)
                spacing: Theme.gap.md
                TextMetrics { id: chipWords; font.family: Theme.uiFont; font.pixelSize: Theme.font.md; text: Voice.languageName }
                PlainButton {
                    id: modelGet
                    objectName: "dictationModelGet"
                    visible: languageRow.hearer.state === "missing" || languageRow.hearer.state === "loading"
                    anchors.verticalCenter: parent.verticalCenter
                    iconName: languageRow.hearer.state === "loading" ? "stop" : "download"
                    text: languageRow.hearer.state === "loading" ? qsTr("Стоп") : qsTr("Скачать")
                    onClicked: languageRow.hearer.state === "loading" ? Voice.stopModel() : Voice.getModel()
                }
                Chip {
                    id: languageChip
                    objectName: "dictationLanguage"
                    anchors.verticalCenter: parent.verticalCenter
                    text: Voice.languageName
                    enabled: Voice.loaded
                    onClicked: { languageMenu.anchor = languageChip; languageMenu.open() }
                }
            }
        }
    }
    MenuPopup {
        id: languageMenu
        objectName: "dictationLanguageMenu"
        menuWidth: 340
        below: true
        items: Voice.languageChoices
        onChosen: (id) => Voice.setLanguage(id)
    }

    SettingCard {  // (74.8) reading answers aloud
        title: qsTr("Чтение вслух")
        SettingRow {
            title: qsTr("Голос чтения")
            hint: qsTr("Кнопка «Прочитать» под ответом читает его этим голосом")
            more: qsTr("Читает диктор на этом компьютере — та же модель, что озвучивает фильмы. «Авто» — первый голос; язык чтения — язык самого текста. Модель чата при чтении остаётся в памяти: голос встаёт рядом на видеокарте, а если места нет — работает на процессоре.")
            Chip {
                id: readerChip
                objectName: "speechVoice"
                text: Speech.voiceName
                onClicked: { readerMenu.anchor = readerChip; readerMenu.open() }
            }
        }
    }
    MenuPopup {
        id: readerMenu
        objectName: "speechVoiceMenu"
        menuWidth: 300
        below: true
        items: Speech.voiceChoices
        onChosen: (id) => Speech.chooseVoice(id)
    }

    SettingCard {
        title: qsTr("Свои слова")
        SettingRow {
            title: qsTr("Слова, которые распознаются неверно")
            hint: qsTr("Например, «эй эф о» → «AFO»: имена, фамилии, термины")
            more: qsTr("Слева — как программа пишет слово сейчас, справа — как его писать. Слово меняется только целиком и только в этой форме: «фор» не тронет «эйфорию», а «джейсона» — уже другое слово. Большие и маленькие буквы, «е» и «ё», дефис и пробел в услышанном не важны. Свои слова работают и для кнопки микрофона в чате.")
            below: true
            Row {
                id: addRow
                width: parent.width
                spacing: Theme.gap.md
                Field {
                    id: heardField
                    objectName: "ownHeard"
                    width: Math.max(80, (addRow.width - arrow.width - addButton.width - 3 * addRow.spacing) / 2)
                    placeholderText: qsTr("Как слышится")
                    onTextEdited: ownNote.text = ""
                    onAccepted: writtenField.forceActiveFocus()
                }
                Text {
                    id: arrow
                    anchors.verticalCenter: parent.verticalCenter
                    text: "→"  // i18n: keep
                    color: Theme.p.muted
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                }
                Field {
                    id: writtenField
                    objectName: "ownWritten"
                    width: heardField.width
                    placeholderText: qsTr("Как писать")
                    onTextEdited: ownNote.text = ""
                    onAccepted: addButton.add()
                }
                PlainButton {
                    id: addButton
                    objectName: "ownAdd"
                    anchors.verticalCenter: parent.verticalCenter
                    iconName: "plus"
                    text: qsTr("Добавить")
                    enabled: Voice.loaded && heardField.text.trim() !== "" && writtenField.text.trim() !== ""
                    function add() {
                        if (!enabled)
                            return
                        const why = Voice.addWord(heardField.text, writtenField.text)
                        ownNote.text = why
                        if (why === "") {
                            heardField.text = ""
                            writtenField.text = ""
                            heardField.forceActiveFocus()
                        }
                    }
                    onClicked: add()
                }
            }
        }
        Text {  // what is wrong with the word typed: said, and the fields keep it
            id: ownNote
            objectName: "ownNote"
            visible: text !== ""
            width: parent.width
            leftPadding: 16
            rightPadding: 16
            bottomPadding: 12
            wrapMode: Text.Wrap
            color: Theme.p.warn
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
        }
        Repeater {
            model: Voice.words
            delegate: SettingRow {
                id: word
                required property var modelData
                required property int index
                title: modelData.heard + "  →  " + modelData.written
                PlainButton {
                    objectName: "ownRemove"
                    kind: "quiet"
                    text: qsTr("Убрать")
                    onClicked: Voice.removeWord(word.index)
                }
            }
        }
        Text {
            objectName: "ownNone"
            visible: Voice.loaded && Voice.words.length === 0
            width: parent.width
            height: 52
            leftPadding: Theme.gap.xl3
            verticalAlignment: Text.AlignVCenter
            text: qsTr("Своих слов пока нет.")
            color: Theme.p.faint
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.md
        }
    }
}
