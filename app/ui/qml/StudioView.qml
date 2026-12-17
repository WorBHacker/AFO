import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// «Студия» (48.7а, the user's word 2026-11-15): pictures and videos on a screen of their own - the fourth mode of the
// sidebar. Left: what to make - the description, picture or video, the shape, how long, «Быстрее ↔ Качественнее», a
// picture to start from, «Нарисовать»/«Снять видео»; the centre: the picture or the video as it comes, and what to do
// with it; below: the latest. The chip «Нарисовать» in the chat's input and a chat's picture open it (29.5, 29.6б).
// With a video model here (50.9): «Вручную | Режиссёр» at the top - by hand, as above, or a film of scenes
// (DirectorView). The form, and «Вручную | Режиссёр» over it, stand in the navigator (Design.md, Д4.1: it was empty,
// the form a second column beside it): the Studio draws them there, over the room the navigator leaves (`side`) - the
// form's menus, file dialogs and names stay the Studio's. The centre is the work's, all of it.
// (66.8) Each area of the Studio has its own (StudioArea.qml): `Visual` is its place's form and canvas. «Режиссёр» is
// one - its film is everyone's (`Films`) - and is shown in one area at a time, as «Аудио» is.
Item {
    id: studio
    objectName: "studioView"
    // the navigator's empty room, in the Studio's own points (Main.qml); the form under «Вручную | Режиссёр»
    property rect side: Qt.rect(0, 0, 0, 0)
    readonly property rect form: Qt.rect(side.x, side.y + kindBar.height, side.width, side.height - kindBar.height)
    readonly property bool byHand: Visual.kind !== "director"  // (66.8) its own area's choice
    // a picture to start from, in use: «По картинке», or a video's first frame unless the video is by words (48.7б)
    readonly property bool fromPicture: Visual.hasSource && (Visual.mode !== "video" || Visual.videoMode !== "text")
    property bool tuneOpen: false  // «Настройки модели» unfolded (portion 5)
    readonly property bool audio: Visual.mode === "audio"  // «Аудио» (portion 5): AudioView, the left and the centre
    onVisibleChanged: if (visible) { Visual.load(); Audio.load() }

    // one of the model's own settings: saved when typed out (Enter, or the focus gone); while typed the hub's value
    // does not come over it - the Studio's events change `Visual` often; another model chosen meanwhile - its own
    // shown, what was typed not given to it
    component TuneField: Field {
        id: tuneField
        property string key
        readonly property string model: Visual.tuning.model || ""
        width: parent ? parent.width : 120
        onEditingFinished: Visual.setTuning(key, text)
        onAccepted: focus = false  // Enter: done - what is kept shown
        onModelChanged: text = Visual.tuning[key] || ""
        Binding on text {
            value: Visual.tuning[tuneField.key] || ""
            when: !tuneField.activeFocus
            restoreMode: Binding.RestoreNone
        }
    }

    component Note: Text {
        width: parent ? parent.width : 300
        wrapMode: Text.Wrap
        color: Theme.p.text_soft
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.sm
        lineHeight: 1.25
    }
    component Label: Text {
        color: Theme.p.muted
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.sm
        font.weight: Font.DemiBold
    }
    // a name and its row: the name close to it, farther from what stands above (Design.md, Д1.8)
    component Named: Column {
        width: parent ? parent.width : 0
        spacing: Theme.gap.sm
    }

    FileDialog {
        id: sourceDialog
        title: qsTr("Картинка-образец")
        fileMode: FileDialog.OpenFile
        nameFilters: [qsTr("Картинки (*.png *.jpg *.jpeg *.webp *.bmp)")]
        onAccepted: Visual.chooseSource(selectedFile.toString())
    }

    FileDialog {
        id: lastDialog  // a video's last frame (48.7б)
        title: qsTr("Последний кадр")
        fileMode: FileDialog.OpenFile
        nameFilters: [qsTr("Картинки (*.png *.jpg *.jpeg *.webp *.bmp)")]
        onAccepted: Visual.chooseLast(selectedFile.toString())
    }

    MenuPopup {  // «Аудио»: the voice that reads (portion 5)
        id: voiceMenu
        menuWidth: 300
        below: true
        items: Audio.voiceChoices
        onChosen: (id) => Audio.setVoice(id)
    }
    MenuPopup {  // (64.1) «Аудио»: the model that makes it
        id: audioModelMenu
        objectName: "audioModelMenu"
        menuWidth: 360
        below: true
        wrapNotes: true
        items: Audio.modelChoices
        onChosen: (id) => Audio.setModel(id)
    }

    FileDialog {
        id: audioSaveDialog
        title: qsTr("Сохранить звук")
        fileMode: FileDialog.SaveFile
        nameFilters: [qsTr("Звук WAV (*.wav)")]
        defaultSuffix: "wav"
        onAccepted: Audio.saveAs(selectedFile.toString())
    }

    MenuPopup {  // the model (48.7б): «Авто» or one installed
        id: modelMenu
        menuWidth: 340
        below: true
        wrapNotes: true
        items: Visual.modelChoices
        onChosen: (id) => Visual.setModel(id)
    }

    FileDialog {
        id: saveDialog
        title: Visual.videoFile !== "" ? qsTr("Сохранить видео") : qsTr("Сохранить картинку")
        fileMode: FileDialog.SaveFile
        // a video: MP4 (made by ffmpeg in the hub, 29.8в) or the engine's WebP as it is; with sound (52.5) - MP4
        nameFilters: Visual.videoFile === "" ? [qsTr("Картинка PNG (*.png)")]
                     : Visual.videoLoud ? [qsTr("Видео MP4 (*.mp4)")]
                                        : [qsTr("Видео MP4 (*.mp4)"), qsTr("Видео WebP (*.webp)")]
        defaultSuffix: Visual.videoFile === "" ? "png"
                                                 : (selectedNameFilter.extensions.length > 0
                                                    ? selectedNameFilter.extensions[0] : "mp4")
        onAccepted: Visual.saveAs(selectedFile.toString())
    }

    ImproveSheet {  // 54.6: «Улучшить…» of the video shown
        id: improveSheet
        objectName: "improveSheet"
        prefix: "improve"
    }

    Item {  // 50.9: by hand, or the director's film - at the top of the navigator's room (Д4.1)
        id: kindBar
        visible: Films.available
        x: studio.side.x
        y: studio.side.y
        width: studio.side.width
        height: visible ? 40 : 0
        Segmented {
            objectName: "studioKind"
            x: 12
            width: parent.width - 24
            options: Films.kinds
            value: Visual.kind
            onPicked: (id) => Visual.setKind(id)
        }
    }
    DirectorView {
        id: filmSide
        visible: studio.visible && !studio.byHand
        // its orb comes out of the Studio's particles as they close on their ball (Д15.9)
        held: studioField.falling && studioField.gather < 0.6
        width: parent.width
        height: parent.height
        side: studio.form
    }

    // (Design.md, Д15.8; the user, 2026-12-10) while nothing is on the canvas - by hand, the sound's, the director's -
    // the orb's particles lie over the whole of the Studio's centre, behind its mark and its words, and answer the
    // mouse; they fade round the mark and the words, which stay as they are
    StudioField {
        id: studioField
        objectName: "studioField"
        z: -1
        anchors.fill: parent
        shown: studio.visible && (!studio.byHand ? filmSide.idle
                                  : studio.audio ? audioStage.empty
                                                 : Visual.hasModels && canvas.empty && !Visual.busy && Visual.failure === "")
        // the mark and the words: their middle, half their width and a margin
        readonly property real most: width / 2 - 24
        calm: !studio.byHand ? Qt.rect(filmSide.idleAt.x, filmSide.idleAt.y, Math.min(filmSide.idleWide / 2 + 80, most), 120)
              : studio.audio ? Qt.rect(width / 2, audioTop.y + audioTop.height / 2,
                                       Math.min(audioSaid.contentWidth / 2 + 80, most), 120)
                             : Qt.rect(canvas.x + canvas.width / 2, canvas.y - stageFlick.contentY + canvas.height / 2,
                                       Math.min(canvasWords.contentWidth / 2 + 80, most), 120)
        // the work begins: the particles fall together into a ball where its card - or the film's orb - will
        // stand, and that comes out of the ball (Д15.9)
        working: studio.visible && (!studio.byHand ? filmSide.working
                                    : !studio.audio && Visual.busy && Visual.failure === "" && canvas.empty)
        // (the centre scrolled in a low area: where the canvas is seen)
        ball: !studio.byHand ? filmSide.workAt  // the card's tile: over the words under it
                             : Qt.point(canvas.x + canvas.width / 2, canvas.y - stageFlick.contentY
                                        + (canvas.height - workCard.height + workCard.cardHeight) / 2)
        ballRadius: !studio.byHand ? filmSide.workRadius : 0.38 * Math.min(workCard.cardWidth, workCard.cardHeight)
    }

    // no model yet: where to get one - for pictures, for video (the fix after 0.1.15: the Studio films too); each
    // button takes the install sheet to its own place, whatever it was left on
    Column {
        visible: Visual.loaded && !Visual.hasModels && !studio.audio
        anchors.centerIn: parent
        width: Math.min(460, parent.width - 48)
        spacing: Theme.gap.xl
        Note { text: qsTr("Моделей для картинок и видео ещё нет. AFO подберёт модель под этот компьютер и поставит вместе с движком — одной кнопкой.") }
        Flow {
            width: parent.width
            spacing: Theme.gap.md
            PlainButton {
                objectName: "visualInstall"
                kind: "primary"
                iconName: "download"
                text: qsTr("Поставить модель картинок")
                onClicked: Installer.offer("image")  // «Подборка», «Рисовать»
            }
            PlainButton {
                objectName: "visualInstallVideo"
                iconName: "download"
                text: qsTr("Поставить модель для видео")
                onClicked: Installer.offer("video")  // «Подборка», the checked video model's card
            }
            PlainButton {  // (portion 5) sound needs no picture or video model
                objectName: "visualAudio"
                iconName: "play"
                text: qsTr("Аудио: голос, музыка, звуки")
                onClicked: Visual.setMode("audio")
            }
        }
        Text {
            objectName: "visualMoreVideo"
            visible: !Visual.onChip  // a Mac's chip (M3.1): Wan2.2-TI2V-5B alone films there
            text: "<a href=\"x\">" + qsTr("Другие модели для видео") + "</a>"
            textFormat: Text.StyledText
            linkColor: Theme.p.link
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.md
            onLinkActivated: Installer.offer("moreVideo")  // «Поиск», «Видео», «Поместится в видеопамять»
            HoverHandler { cursorShape: Qt.PointingHandCursor }
        }
    }

    // the hub did not give the Studio's models (the Studio's audit, А1: an empty screen with no word): why, and
    // «Повторить» - before the first answer neither the columns nor «Моделей ещё нет» are shown
    Column {
        visible: !Visual.loaded && Visual.loadError !== ""
        anchors.centerIn: parent
        width: Math.min(460, parent.width - 48)
        spacing: Theme.gap.xl
        Note { objectName: "visualLoadError"; text: Visual.loadError; color: Theme.p.error }
        PlainButton {
            objectName: "visualReload"
            iconName: "refresh"
            text: qsTr("Повторить")
            onClicked: { Visual.load(); Audio.load() }
        }
    }

    // what to make - in the navigator (Д4.1); with no model for pictures and videos yet, the kinds and a word on where
    // the models are got
    Item {
        id: settings
        objectName: "studioForm"
        visible: studio.byHand && (Visual.loaded || Visual.hasModels || studio.audio)
        x: studio.form.x
        y: studio.form.y
        width: studio.form.width
        height: studio.form.height
        // its bar stands in a lane of its own, right of the fields, and the form goes out softly at the edge it
        // scrolls under (as the film's form, DirectorView.qml; Д15.7)
        Flickable {
            id: formFlick
            objectName: "formFlick"
            x: 12
            y: 4
            width: parent.width - 14
            height: formActions.y - y - 10
            contentHeight: column.height + 8
            clip: true
            layer.enabled: Theme.effects
            layer.effect: EdgeFade { scrolled: formFlick }
            EdgeShade { parent: formFlick; scrolled: formFlick; tone: onPanel }  // the processor's (Д15.8)
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ThinScrollBar {}  // it scrolls, and says so (З25)
            Column {
                id: column
                width: parent.width - 10
                spacing: Theme.gap.xl
                Label { text: qsTr("Что сделать") }
                // (Д16.5) the kind first, in one place on each tab: under the picture's text it rose by that text's height
                // on «Аудио», which has none - the switch just pressed went from under the cursor
                Segmented {  // 29.8б; always (2026-11-27): a kind without a model offers one
                    objectName: "visualMode"
                    width: parent.width
                    options: Visual.modes
                    value: Visual.mode
                    onPicked: (id) => Visual.pickMode(id)
                }
                Rectangle {
                    visible: !studio.audio && Visual.hasModels
                    width: parent.width
                    height: 120
                    radius: Theme.radius.md
                    color: Theme.p.card
                    border.color: promptArea.activeFocus ? Theme.p.accent : Theme.p.hairline_strong
                    ScrollView {
                        anchors.fill: parent
                        anchors.margins: 2
                        TextArea {
                            id: promptArea
                            objectName: "visualPrompt"
                            text: Visual.prompt
                            wrapMode: TextEdit.Wrap
                            // the video tab asks what to film: it asked «Что нарисовать?» there too (Д16.3)
                            placeholderText: Visual.mode === "video" ? qsTr("Что снять? Например: волны набегают на берег на закате, камера медленно отъезжает")
                                                                     : qsTr("Что нарисовать? Например: рыжая лиса в снегу на рассвете, фотография")
                            placeholderTextColor: Theme.p.faint
                            color: Theme.p.text
                            font.family: Theme.uiFont
                            font.pixelSize: Theme.font.md
                            background: null
                            onTextChanged: if (text !== Visual.prompt) Visual.setPrompt(text)
                            Keys.onReturnPressed: (event) => {
                                if (event.modifiers & Qt.ShiftModifier) { event.accepted = false; return }
                                Visual.draw()
                            }
                        }
                    }
                }
                Note {  // no model for pictures and videos: the buttons that get one are in the middle
                    objectName: "visualNoModel"
                    visible: Visual.loaded && !studio.audio && !Visual.hasModels
                    text: qsTr("Модели для картинок и видео ещё нет — её ставят кнопкой посередине. Для звука модель не нужна: «Аудио».")
                }
                // «Аудио» («Стабилизация», portion 5): a voice by a text, music, a sound - each a file of its own
                Column {
                    objectName: "audioSide"
                    visible: studio.audio
                    width: parent.width
                    spacing: Theme.gap.xl
                    PlainButton {  // (86.4) a long recording made text with times - and subtitles
                        objectName: "audioTranscribe"
                        iconName: "mic"  // speech heard, not played: the microphone's, as dictation's (Д16.5)
                        text: qsTr("Расшифровать запись…")
                        onClicked: App.openUi("transcripts")
                    }
                    PlainButton {  // (88.3) a voice of one's own, beside the built-in ones
                        objectName: "audioOwnVoice"
                        iconName: "mic"
                        text: qsTr("Свой голос…")
                        onClicked: App.openUi("own-voice")
                    }
                    PlainButton {  // (87.6) a video of one's own given subtitles and a voice in another language
                        objectName: "audioDub"
                        iconName: "play"
                        text: qsTr("Перевести ролик…")
                        onClicked: App.openUi("dubs")
                    }
                    Segmented {
                        objectName: "audioKind"
                        options: Audio.kinds
                        value: Audio.kind
                        onPicked: (id) => Audio.setKind(id)
                    }
                    Rectangle {
                        width: parent.width
                        height: 120
                        radius: Theme.radius.md
                        color: Theme.p.card
                        border.color: audioWords.activeFocus ? Theme.p.accent : Theme.p.hairline_strong
                        ScrollView {
                            anchors.fill: parent
                            anchors.margins: 2
                            TextArea {
                                id: audioWords
                                objectName: "audioWords"
                                text: Audio.words
                                wrapMode: TextEdit.Wrap
                                placeholderText: Audio.hint
                                placeholderTextColor: Theme.p.faint
                                color: Theme.p.text
                                font.family: Theme.uiFont
                                font.pixelSize: Theme.font.md
                                background: null
                                onTextChanged: if (text !== Audio.words) Audio.setWords(text)
                            }
                        }
                    }
                    Chip {
                        id: voiceChip
                        objectName: "audioVoice"
                        visible: Audio.kind === "voice" && Audio.voiceName !== ""
                        iconName: "chat"
                        text: qsTr("Голос: %1").arg(Audio.voiceName)
                        onClicked: { voiceMenu.anchor = voiceChip; voiceMenu.open() }
                    }
                    Chip {
                        id: audioModelChip
                        objectName: "audioModel"
                        visible: Audio.modelName !== ""
                        iconName: "sparkle"
                        text: qsTr("Модель: %1").arg(Audio.modelName)
                        onClicked: { audioModelMenu.anchor = audioModelChip; audioModelMenu.open() }
                    }
                    Segmented {
                        objectName: "audioLength"
                        visible: Audio.kind !== "voice"
                        options: Audio.lengths
                        value: Audio.length
                        onPicked: (id) => Audio.setLength(id)
                    }
                    // the part this kind needs - fetched here as in «Звук фильма…»; why it did not come - a line of its
                    // own in the colour of an error, and the button says «Повторить» (Д4.1, З27: it was said in grey
                    // at the end of the note, beside «Скачать»)
                    Note {
                        objectName: "audioPartNote"
                        visible: Audio.part.state !== undefined && Audio.part.state !== "ready"
                        text: Theme.unbroken(Audio.part.state === "loading"  // «2,6 ГБ» on one line (Д16.2)
                              ? qsTr("Скачивается «%1»: %2 %").arg(Audio.part.name).arg(Audio.part.percent)
                              : qsTr("Для этого нужна модель «%1» — %2 ГБ, один раз.").arg(Audio.part.name)
                                    .arg(Audio.part.size))
                    }
                    Note {
                        objectName: "audioPartError"
                        visible: Audio.part.state === "missing" && !!Audio.part.error
                        text: Audio.part.error || ""
                        color: Theme.p.error
                    }
                    ProgressButton {  // the part's download in the button itself (Д10.2); its «×» stops it
                        objectName: "audioGetPart"
                        visible: Audio.part.state === "missing" || Audio.part.state === "loading" || lingering
                        kind: "plain"
                        phase: Audio.part.state === "loading" ? "going" : Audio.part.error ? "failed" : "idle"
                        finished: Audio.part.state === "ready"
                        percent: Audio.part.state === "loading" ? Audio.part.percent : -1
                        iconName: "download"
                        word: qsTr("Скачать")
                        goingWord: qsTr("Скачивается")
                        cancelName: "audioStopPart"
                        onStarted: Audio.getPart()
                        onRetried: Audio.getPart()
                        onCancelled: Audio.stopPart()
                    }
                }
                Column {  // pictures and videos, by hand
                    visible: !studio.audio && Visual.hasModels
                    width: parent.width
                    spacing: Theme.gap.xl
                    Chip {  // 48.7б: «Авто» or one of those installed
                        id: modelChip
                        objectName: "visualModel"
                        iconName: "sparkle"
                        text: qsTr("Модель: %1").arg(Visual.modelName)
                        onClicked: { modelMenu.anchor = modelChip; modelMenu.open() }
                    }
                    // each choice named over it, as «Режиссёр» names its own (Design.md, Д4.1б: the rows stood unnamed);
                    // the name close to its row, farther from the one above (Д1.8)
                    Named {
                        visible: Visual.mode === "video" && Visual.videoModes.length > 1
                        Label { text: qsTr("Основа") }
                        Segmented {  // 48.7б: by words, by a picture, by two frames - as the model films
                            objectName: "visualVideoMode"
                            options: Visual.videoModes
                            value: Visual.videoMode
                            onPicked: (id) => Visual.setVideoMode(id)
                        }
                    }
                    Named {
                        visible: !studio.fromPicture  // from a picture: its shape
                        Label { text: qsTr("Форма кадра") }
                        Segmented {
                            objectName: "visualShape"
                            options: Visual.shapes
                            value: Visual.shape
                            onPicked: (id) => Visual.setShape(id)
                        }
                    }
                    Named {
                        visible: Visual.mode === "video"
                        Label { text: qsTr("Длина") }
                        Segmented {
                            objectName: "visualLength"
                            options: Visual.lengths
                            value: Visual.length
                            onPicked: (id) => Visual.setLength(id)
                        }
                    }
                    OnOff {  // 52.5: a model that films with sound
                        id: soundSwitch
                        objectName: "visualSound"
                        visible: Visual.canSound
                        text: qsTr("Со звуком")
                        checked: Visual.sound
                        onSwitched: (on) => Visual.setSound(on)
                    }
                    Rectangle {
                        width: parent.width
                        height: 34
                        radius: Theme.radius.md
                        visible: Visual.canSound && Visual.sound
                        color: Theme.p.card
                        border.color: soundWords.activeFocus ? Theme.p.accent : Theme.p.hairline_strong
                        TextField {
                            id: soundWords
                            objectName: "visualSoundWords"
                            anchors.fill: parent
                            anchors.margins: 2
                            text: Visual.soundWords
                            placeholderText: qsTr("Звук: что слышно? Например: шум дождя, проезжает машина")
                            placeholderTextColor: Theme.p.faint
                            color: Theme.p.text
                            font.family: Theme.uiFont
                            font.pixelSize: Theme.font.md
                            background: null
                            onTextChanged: if (text !== Visual.soundWords) Visual.setSoundWords(text)
                        }
                    }
                    Named {
                        visible: Visual.choice
                        Label { text: qsTr("Качество") }
                        Segmented {
                            objectName: "visualQuality"
                            options: Visual.qualities
                            value: Visual.quality
                            onPicked: (id) => Visual.setQuality(id)
                        }
                    }
                    // «Настройки модели» («Стабилизация», portion 5; the user's complaint 13): the model's own steps,
                    // «сила подсказки», negative and seed - an empty field: as it was installed; «Как было» - all of them
                    PlainButton {
                        objectName: "visualTuneToggle"
                        visible: Visual.tuning.model !== undefined
                        iconName: studio.tuneOpen ? "chevron-down" : "chevron-right"
                        text: Visual.tuning.own ? qsTr("Настройки модели: свои") : qsTr("Настройки модели")
                        onClicked: studio.tuneOpen = !studio.tuneOpen
                    }
                    Column {
                        id: tune
                        objectName: "visualTune"
                        width: parent.width
                        spacing: Theme.gap.sm
                        visible: studio.tuneOpen && Visual.tuning.model !== undefined
                        Note { text: qsTr("Для модели %1. Пустое поле — как при установке.").arg(Visual.tuning.name || "") }
                        Row {
                            width: parent.width
                            spacing: Theme.gap.md
                            Column {
                                width: (parent.width - 8) / 2
                                spacing: Theme.gap.xs
                                Label { text: qsTr("Шаги") }
                                TuneField {
                                    objectName: "visualSteps"
                                    key: "steps"
                                    placeholderText: Visual.tuning.stepsHint || ""
                                    inputMethodHints: Qt.ImhDigitsOnly
                                }
                            }
                            Column {
                                width: (parent.width - 8) / 2
                                spacing: Theme.gap.xs
                                Label { text: qsTr("Сила подсказки") }
                                TuneField {
                                    objectName: "visualCfg"
                                    key: "cfg"
                                    placeholderText: Visual.tuning.cfgHint || ""
                                    inputMethodHints: Qt.ImhFormattedNumbersOnly
                                }
                            }
                        }
                        Label { text: qsTr("Чего не должно быть") }
                        TuneField {
                            objectName: "visualNegative"
                            key: "negative"
                            placeholderText: qsTr("Например: размыто, лишние пальцы, надписи")
                        }
                        Label { text: qsTr("Зерно") }
                        TuneField {
                            objectName: "visualSeed"
                            key: "seed"
                            placeholderText: qsTr("Пусто — каждый раз новое")
                            inputMethodHints: Qt.ImhDigitsOnly
                        }
                        // (63.4в) what the model is made for - what its install says -, and the person's own
                        // values far from that, in the colour of a warning: said, not forbidden
                        Note {
                            objectName: "visualTuneMade"
                            visible: text !== ""
                            text: Visual.tuning.madeFor || ""
                            color: Theme.p.faint
                        }
                        Note {
                            objectName: "visualTuneFar"
                            visible: text !== ""
                            text: Visual.tuning.far || ""
                            color: Theme.p.warn
                        }
                        PlainButton {
                            objectName: "visualTuneReset"
                            visible: Visual.tuning.own === true
                            iconName: "refresh"
                            text: qsTr("Как было")
                            onClicked: Visual.resetTuning()
                        }
                    }
                    PlainButton {
                        objectName: "visualFromFile"
                        visible: !Visual.hasSource && (Visual.mode !== "video" || Visual.videoMode !== "text")
                        iconName: "image"
                        text: Visual.mode === "video" ? qsTr("Первый кадр…") : qsTr("По картинке…")
                        onClicked: sourceDialog.open()
                    }
                    PlainButton {  // (63.5) the same from a cloud by its share link, or any picture by its address
                        objectName: "visualSourceLinkButton"
                        visible: !Visual.hasSource && (Visual.mode !== "video" || Visual.videoMode !== "text")
                        kind: "quiet"
                        iconName: "link"
                        maxWidth: parent.width
                        busy: Visual.sourceComing !== ""
                        enabled: !busy
                        text: busy ? Visual.sourceComing : qsTr("Картинка по ссылке…")
                        onClicked: visualSourceLink.openUp()
                        LinkDialog {
                            id: visualSourceLink
                            objectName: "visualSourceLink"
                            heading: qsTr("Картинка по ссылке")
                            onTaken: (link) => Visual.sourceByLink(link)
                        }
                    }
                    // «По картинке» (29.6б): the source and how much to change it
                    Row {
                        objectName: "visualSource"
                        visible: studio.fromPicture
                        spacing: Theme.gap.lg
                        Rectangle {
                            width: 64
                            height: 64
                            radius: Theme.radius.md
                            color: Theme.p.card
                            border.color: Theme.p.hairline
                            Image {
                                anchors.fill: parent
                                anchors.margins: 3
                                source: Visual.sourceSource
                                sourceSize.width: 128
                                sourceSize.height: 128
                                fillMode: Image.PreserveAspectCrop
                                asynchronous: true
                            }
                        }
                        Column {
                            spacing: Theme.gap.sm
                            anchors.verticalCenter: parent.verticalCenter
                            Text {
                                text: Visual.mode === "video" ? qsTr("Первый кадр") : qsTr("По картинке — насколько менять:")
                                color: Theme.p.text_soft
                                font.family: Theme.uiFont
                                font.pixelSize: Theme.font.sm
                            }
                            Segmented {
                                objectName: "visualStrength"
                                visible: Visual.mode !== "video"  // a video's first frame is kept as it is
                                options: Visual.strengths
                                value: Visual.strength
                                onPicked: (id) => Visual.setStrength(id)
                            }
                            PlainButton {
                                iconName: "close"
                                text: Visual.mode === "video" ? qsTr("Без кадра") : qsTr("Без образца")
                                onClicked: Visual.clearSource()
                            }
                        }
                    }
                    // 48.7б: a video between two frames - its last one
                    PlainButton {
                        objectName: "visualLastFromFile"
                        visible: Visual.mode === "video" && Visual.videoMode === "frames" && !Visual.hasLast
                        iconName: "image"
                        text: qsTr("Последний кадр…")
                        onClicked: lastDialog.open()
                    }
                    Row {
                        objectName: "visualLast"
                        visible: Visual.mode === "video" && Visual.videoMode === "frames" && Visual.hasLast
                        spacing: Theme.gap.lg
                        Rectangle {
                            width: 64
                            height: 64
                            radius: Theme.radius.md
                            color: Theme.p.card
                            border.color: Theme.p.hairline
                            Image {
                                anchors.fill: parent
                                anchors.margins: 3
                                source: Visual.lastSource
                                sourceSize.width: 128
                                sourceSize.height: 128
                                fillMode: Image.PreserveAspectCrop
                                asynchronous: true
                            }
                        }
                        Column {
                            spacing: Theme.gap.sm
                            anchors.verticalCenter: parent.verticalCenter
                            Text {
                                text: qsTr("Последний кадр")
                                color: Theme.p.text_soft
                                font.family: Theme.uiFont
                                font.pixelSize: Theme.font.sm
                            }
                            PlainButton {
                                iconName: "close"
                                text: qsTr("Без последнего")
                                onClicked: Visual.clearLast()
                            }
                        }
                    }
                    Note { text: Visual.modelText; color: Theme.p.faint; visible: text !== "" }
                }
            }
        }
        // the main button under the form, always in sight - the form scrolls above it (Д4.1: in the navigator of a
        // window 560 high, «Нарисовать» went below the fold)
        Column {
            id: formActions
            x: 12
            y: parent.height - height - 4
            width: parent.width - 24
            spacing: Theme.gap.md
            PlainButton {
                objectName: "audioMake"
                visible: studio.audio
                width: parent.width
                kind: "primary"
                iconName: "play"
                enabled: Audio.part.state === "ready"
                waitsFor: audioWords
                text: Audio.makeText
                onClicked: Audio.make()
            }
            PlainButton {
                objectName: "visualDraw"
                visible: !studio.audio && Visual.hasModels
                width: parent.width
                kind: Visual.busy ? "danger" : "primary"
                iconName: Visual.busy ? "stop" : Visual.mode === "video" ? "video" : "image"  // a film's own (Д16.5)
                waitsFor: Visual.busy ? null : promptArea
                text: Visual.busy ? qsTr("Стоп") : (Visual.mode === "video" ? qsTr("Снять видео") : qsTr("Нарисовать"))
                onClicked: Visual.busy ? Visual.stop() : Visual.draw()
            }
            PlainButton {  // 48.7в: one drawn - the next into the hub's queue, the canvas kept
                objectName: "visualEnqueue"
                visible: !studio.audio && Visual.busy
                width: parent.width
                iconName: "plus"
                enabled: promptArea.text.trim() !== ""
                text: qsTr("В очередь")
                onClicked: Visual.draw()
            }
        }
    }

    // the centre: the picture or the video, and what to do with it; below - the latest. («Стабилизация» from 66.8, the
    // picture of 900×560) Two Studios one under the other have some 210 points each: the canvas got 72, and the work's
    // card - 160 at the least, its words under it - went over the area's head and under the queue's strip. The canvas
    // keeps its card's room now, and the centre scrolls, as the form beside it does; at its full height nothing does
    Flickable {
        id: stageFlick
        objectName: "stageFlick"
        visible: Visual.hasModels && studio.byHand && !studio.audio
        width: parent.width
        height: parent.height
        contentWidth: width
        contentHeight: stage.height
        interactive: contentHeight > height + 0.5
        clip: interactive  // the full height: drawn as it was, the card's swell not cut
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ThinScrollBar {}  // it scrolls, and says so (З25)
    }
    Item {
        id: stage
        parent: stageFlick.contentItem
        // under the canvas: the work's buttons, the video's controls, the queue's strip, «Последние», the margins
        readonly property real below: actions.height + latest.height + queueStrip.height
                                      + (player.visible ? player.height + 8 : 0) + 36
        width: stageFlick.width
        height: Math.max(stageFlick.height, canvas.y + canvas.least + below)

        Text {
            objectName: "visualStatus"
            x: 20
            y: 14
            width: parent.width - 40
            // the card of the work says it, or the orb of one that did not come out (Design.md, Д10.9, Д15.8) - by
            // what the orb is told, not by what is seen of it: it comes in over a moment, and the line with the
            // reason cut showed for that moment (a whole run under load caught it)
            visible: text !== "" && !visualOrb.visible && !visualOrb.failed && !workCard.visible && !workCard.active
                     && !studioField.falling
            text: Visual.statusText
            elide: Text.ElideRight
            color: Visual.statusTone === "error" ? Theme.p.error : Theme.p.text_soft  // by the job's state (step О6)
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
        }
        Rectangle {  // the work's line: the card says it while the card is shown (Д15.8)
            visible: Visual.busy && !workCard.active && !studioField.falling
            x: 20
            y: 34
            width: parent.width - 40
            height: 3
            radius: height / 2
            color: Theme.p.hairline
            Rectangle {
                width: parent.width * Visual.percent / 100
                height: parent.height
                radius: height / 2
                color: Theme.p.accent
            }
        }
        // the tile is the frame of a picture or a video; with neither, no tile (Д4.1, З24: an empty one the size of
        // the screen, bright white in the light theme) - a mark and a line in the middle
        Rectangle {
            id: canvas
            objectName: "visualCanvas"
            // nothing made is shown: none yet, or one is being made - its preview is the card's (Д15.8), not the tile's
            readonly property bool empty: Visual.videoFile === "" && (Visual.busy || Visual.pictureSource === "")
            // its least: the work's card at its least with its words, or the orb that did not come out with why - the
            // scene and its words need less; a margin round them
            readonly property real least: 16 + Math.max(160 + workCard.under, 160 + Theme.gap.lg + canvasWords.height)
            x: 20
            y: 46
            width: parent.width - 40
            height: parent.height - y - stage.below
            radius: Theme.radius.lg
            color: empty ? "transparent" : Theme.p.card
            border.color: empty ? "transparent" : Theme.p.hairline
            VideoPlayer {  // a video (29.8б, 48.12): its MP4, the hub's WebP until that is made
                id: video
                objectName: "visualVideo"
                anchors.fill: parent
                anchors.margins: 8
                visible: Visual.videoFile !== ""
                opacity: Visual.improvingShown ? 0.35 : 1  // being improved: dim, the figure over it (Д10.5)
                Behavior on opacity { NumberAnimation { duration: Theme.move.slow } }
                source: visible ? Visual.videoMp4 : ""  // the Studio hidden, or «Режиссёр» shown: the clip let go
                fallback: Visual.videoFile
            }
            GlowFigure {  // the video shown being improved (Design.md, Д10.5): over the dimmed player
                objectName: "visualFigure"
                z: 1
                anchors.centerIn: parent
                width: Math.round(Math.min(parent.width, parent.height) * 0.5)
                height: width
                visible: Visual.improvingShown && Visual.videoFile !== ""
            }
            Image {
                id: madePicture
                objectName: "visualPicture"
                anchors.fill: parent
                anchors.margins: 8
                source: Visual.busy ? "" : Visual.pictureSource  // one being made: its preview is under the card's dots
                fillMode: Image.PreserveAspectFit
                asynchronous: true
                cache: false
                smooth: true
                mipmap: true
                // it comes into sight from under the card's dots as they fade (Д15.8, the user's example): sharp, a
                // touch larger at first
                readonly property bool come: status === Image.Ready
                opacity: come ? 1 : 0
                scale: come || Theme.still ? 1 : 1.015
                Behavior on opacity {
                    NumberAnimation {
                        duration: Theme.move.reveal; easing.type: Easing.BezierSpline; easing.bezierCurve: workCard.easeOut
                    }
                }
                Behavior on scale {
                    NumberAnimation {
                        duration: Theme.move.reveal; easing.type: Easing.BezierSpline; easing.bezierCurve: workCard.easeOut
                    }
                }
            }
            // the empty canvas says what it waits for - or why the job on it did not come out, whole and wrapped (the
            // Studio's audit, Б19: the status line above is one line and cuts the reason)
            Column {
                anchors.centerIn: parent
                width: parent.width - 48
                visible: canvas.empty || visualOrb.visible || workCard.visible  // done: the card fades over the picture
                spacing: Theme.gap.lg
                // the work on the canvas (Design.md, Д15.8; the user's example, 2026-12-10): its card - a grid of dots
                // in the frame's shape, the frame's size, its words and its percent under it, what there is of the
                // picture under the dots in its last part. In place of the orb (Д10.1), which stays «Режиссёр»'s
                WorkCard {
                    id: workCard
                    objectName: "visualCard"
                    anchors.horizontalCenter: parent.horizontalCenter
                    room: Math.round(Math.max(160, Math.min(420, canvas.width * 0.6, canvas.height * 0.56)))
                    // the Studio's particles are falling together where it will stand: it comes out of their ball
                    active: Visual.busy && Visual.failure === "" && canvas.empty && !studioField.falling
                    gone: Visual.failure !== ""
                    refining: Visual.refining
                    preview: Visual.busy ? Visual.pictureSource : ""
                    frameWidth: Visual.shownWidth
                    frameHeight: Visual.shownHeight
                    percent: Visual.percent > 0 ? Visual.percent : -1
                    words: Visual.workWords
                    prompt: Visual.shownPrompt
                }
                // it did not come out: the orb's points settled at the bottom, in the error's colour (Д10.1) - why,
                // under it
                WorkOrb {
                    id: visualOrb
                    objectName: "visualOrb"
                    anchors.horizontalCenter: parent.horizontalCenter
                    size: Math.round(Math.max(160, Math.min(420, canvas.width * 0.6, canvas.height * 0.62)))
                    failed: Visual.failure !== "" && canvas.empty
                    video: Visual.shownVideo
                }
                Scene {  // what will be (Design.md, Д5.2): one large scene on the screen; the work's is the card
                    objectName: "visualScene"
                    // not for the moment between the particles' ball and the card that comes out of it either
                    visible: canvas.empty && !visualOrb.visible && !workCard.visible && !workCard.active
                             && !studioField.falling
                    anchors.horizontalCenter: parent.horizontalCenter
                    size: 64
                    drawing: Visual.failure !== "" ? "candle-out"
                          : Visual.busy ? (Visual.shownVideo ? "projector" : "kettle")
                          : Visual.mode === "video" ? "projector" : "brush"
                    running: Visual.busy && Visual.failure === ""
                    icon: Visual.mode === "video" ? "play" : "image"
                    tint: Theme.p.faint
                    live: Visual.failure !== "" ? Theme.p.error : Theme.p.accent
                }
                Text {  // the work's words are the card's (Д15.8): these say what will be, or why it did not come out
                    id: canvasWords
                    objectName: "visualCanvasText"
                    visible: canvas.empty && !workCard.visible && !workCard.active && !studioField.falling
                    width: parent.width
                    wrapMode: Text.Wrap
                    horizontalAlignment: Text.AlignHCenter
                    textFormat: Text.PlainText
                    text: Visual.failure !== "" ? Visual.failure
                          : Visual.busy ? Visual.workWords  // its step once known (Д10.9), else what it does
                                      : (Visual.mode === "video" ? qsTr("Здесь появится видео") : qsTr("Здесь появится картинка"))
                    color: Visual.failure !== "" ? Theme.p.error : Theme.p.faint
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                    lineHeight: 1.25
                }
            }
        }
        // 48.7г, 48.12: the video's own controls - pause, the time to go to, its time; (52.5) its sound
        VideoControls {
            id: player
            objectName: "visualPlayer"
            prefix: "visual"
            target: video
            note: Visual.videoNote
            x: 20
            width: parent.width - 40
            anchors.top: canvas.bottom
            anchors.topMargin: 8
            visible: Visual.videoFile !== ""
        }
        Flow {  // a narrow centre: the buttons go on a second row
            id: actions
            x: 20
            width: parent.width - 40
            anchors.top: player.visible ? player.bottom : canvas.bottom
            anchors.topMargin: 10
            spacing: Theme.gap.md
            visible: Visual.done || Visual.failed
            PlainButton {  // (2026-11-27) the one that did not come out - «хаб перезапускался», the engine refused
                objectName: "visualRetry"
                visible: Visual.failed
                iconName: "refresh"
                text: qsTr("Повторить")
                onClicked: Visual.retry()
            }
            PlainButton {
                objectName: "visualAgain"
                visible: Visual.done
                iconName: "refresh"
                text: qsTr("Ещё вариант")
                onClicked: Visual.again()
            }
            PlainButton {
                objectName: "visualFromThis"
                visible: Visual.done && Visual.videoFile === ""
                iconName: "image"
                text: qsTr("По этой картинке")
                onClicked: Visual.fromThis()
            }
            PlainButton {
                objectName: "visualImprove"  // 54.6: twice as large, 60 a second, slowed - a new video beside
                visible: Visual.done && Visual.videoFile !== ""
                iconName: "sparkle"
                text: qsTr("Улучшить…")
                onClicked: {
                    Improve.openStudio()
                    improveSheet.open()
                }
            }
            PlainButton {
                objectName: "visualSave"
                visible: Visual.done
                iconName: "download"
                text: qsTr("Сохранить как…")
                onClicked: saveDialog.open()
            }
            PlainButton {
                visible: Visual.done
                iconName: "folder"
                text: qsTr("Папка с картинками")
                onClicked: Visual.openFolder()
            }
            PlainButton {  // (2026-11-25) for good, asked first
                objectName: "visualDelete"
                visible: Visual.done
                iconName: "trash"
                text: qsTr("Удалить")
                onClicked: Visual.remove("")
            }
        }
        // 48.7в: the jobs going on - each how far it is, ✕ to cancel. Rows of a model (the Studio's audit, Б19): a
        // list given anew at each step of a job took the strip back to its start. Not the one on the canvas (Д10.9):
        // the canvas says it
        ListView {
            id: queueStrip
            objectName: "visualQueue"
            x: 20
            anchors.bottom: latest.top
            anchors.bottomMargin: latest.visible ? 10 : 0
            width: parent.width - 40
            height: count > 0 ? 56 : 0
            visible: count > 0
            orientation: ListView.Horizontal
            spacing: Theme.gap.md
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            model: Visual.queueRows
            delegate: Rectangle {
                id: queued
                required property string key  // the job's id
                required property string kind
                required property string prompt
                required property string words
                required property real percent
                width: 240
                height: 56
                radius: Theme.radius.md
                color: Theme.p.card
                border.color: Theme.p.hairline
                Icon {
                    x: 10
                    y: 10
                    name: queued.kind === "video" ? "play" : "image"
                    size: 14
                }
                Text {
                    x: 32
                    y: 8
                    width: parent.width - 32 - 34
                    text: queued.prompt
                    elide: Text.ElideRight
                    color: Theme.p.text
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                }
                Text {
                    x: 32
                    y: 26
                    width: parent.width - 32 - 34
                    text: queued.words
                    elide: Text.ElideRight
                    color: Theme.p.faint
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.xs
                }
                Rectangle {
                    x: 10
                    anchors.bottom: parent.bottom
                    anchors.bottomMargin: 6
                    width: parent.width - 20
                    height: 2
                    radius: height / 2
                    color: Theme.p.hairline
                    Rectangle {
                        width: parent.width * queued.percent / 100
                        height: parent.height
                        radius: height / 2
                        color: Theme.p.accent
                    }
                }
                IconButton {
                    objectName: "visualCancel_" + queued.key
                    anchors.right: parent.right
                    anchors.rightMargin: 6
                    y: 6
                    iconName: "close"
                    tip: qsTr("Отменить")
                    onClicked: Visual.cancelJob(queued.key)
                }
            }
        }
        Column {
            id: latest
            // (step О6) the latest jobs that did not come say why, with «Повторить», above the strip's place
            readonly property bool shown: recentStrip.count > 0 || Visual.gallery !== "all"
            x: 20
            anchors.bottom: parent.bottom
            anchors.bottomMargin: 12
            width: parent.width - 40
            height: (shown ? 124 : 0) + (Visual.listError !== "" ? listProblem.height + (shown ? 6 : 0) : 0)
            spacing: Theme.gap.sm
            visible: height > 0
            Row {
                id: listProblem
                visible: Visual.listError !== ""
                width: parent.width
                height: 32
                spacing: Theme.gap.md
                Text {
                    objectName: "visualListError"
                    width: parent.width - listRetry.width - 8
                    anchors.verticalCenter: parent.verticalCenter
                    text: Visual.listError
                    elide: Text.ElideRight
                    color: Theme.p.error
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                }
                PlainButton {
                    id: listRetry
                    objectName: "visualListRetry"
                    iconName: "refresh"
                    text: qsTr("Повторить")
                    onClicked: Visual.load()
                }
            }
            Row {
                visible: latest.shown
                spacing: Theme.gap.xl
                Label { text: qsTr("Последние"); anchors.verticalCenter: parent.verticalCenter }
                Segmented {  // 48.7в: all, pictures or videos
                    objectName: "visualGallery"
                    options: Visual.galleryFilters
                    value: Visual.gallery
                    onPicked: (id) => Visual.setGallery(id)
                }
            }
            ListView {  // rows of a model, as the queue's strip (the Studio's audit, Б19)
                id: recentStrip
                objectName: "visualRecent"
                visible: latest.shown
                width: parent.width
                height: 84
                orientation: ListView.Horizontal
                spacing: Theme.gap.md
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                model: Visual.recentRows
                delegate: Rectangle {
                    id: thumb
                    required property string key  // the job's id
                    required property string prompt
                    required property string source
                    required property bool chosen
                    required property bool video
                    width: 84
                    height: 84
                    radius: Theme.radius.md
                    color: Theme.p.card
                    border.color: thumb.chosen ? Theme.p.accent : Theme.p.hairline
                    Image {
                        anchors.fill: parent
                        anchors.margins: 3
                        source: thumb.source
                        sourceSize.width: 160
                        sourceSize.height: 160
                        fillMode: Image.PreserveAspectCrop
                        asynchronous: true
                    }
                    Rectangle {  // a video: its first frame, marked
                        visible: thumb.video
                        x: 6
                        y: 6
                        width: 20
                        height: 20
                        radius: height / 2
                        color: Theme.p.window
                        opacity: 0.85
                        Icon { anchors.centerIn: parent; name: "play"; size: 12; tint: Theme.p.text }
                    }
                    MouseArea {
                        id: thumbMouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: Visual.pick(thumb.key)
                    }
                    HoverHandler { id: thumbHover }  // the mouse over the thumbnail or its ✕
                    IconButton {  // (2026-11-25) deleted for good, asked first
                        objectName: "visualDelete_" + thumb.key
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 3
                        visible: thumbHover.hovered
                        iconName: "close"
                        tip: qsTr("Удалить")
                        onClicked: Visual.remove(thumb.key)
                    }
                    ToolTip.visible: thumbMouse.containsMouse
                    ToolTip.delay: 600
                    ToolTip.text: thumb.prompt
                }
            }
        }
    }

    // «Аудио» (portion 5): the piece in the player and «Сохранить как…»; below - the latest pieces
    Item {
        id: audioStage
        objectName: "audioStage"
        visible: studio.audio && studio.byHand
        width: parent.width
        height: parent.height
        // nothing made yet: a mark and the line in the middle (Д4.1, З24: one line in the top left corner)
        readonly property bool empty: audioList.count === 0 && Audio.playing === "" && Audio.loadError === ""

        // ▶ of a piece in the list: into the player, and played - the player itself is silent until asked (the
        // Studio's audit, Б19). Here, not in the row: choosing a piece makes the list anew, and the row that was
        // clicked is gone before its own handler could go on to the player
        function listen(id) {
            if (Audio.pick(id)) audioPlayer.play()
        }

        Column {
            id: audioTop
            x: 20
            y: audioStage.empty ? Math.round((parent.height - height) / 2) : 14
            width: parent.width - 40
            spacing: Theme.gap.xl
            Scene {  // nothing made yet: the record, standing (Design.md, Д5.2)
                objectName: "audioScene"
                visible: audioStage.empty
                anchors.horizontalCenter: parent.horizontalCenter
                drawing: "record"
                size: 64
                icon: "play"
                tint: Theme.p.faint
            }
            Text {
                id: audioSaid
                objectName: "audioPlaying"
                width: parent.width
                wrapMode: Text.Wrap
                maximumLineCount: 3
                elide: Text.ElideRight
                horizontalAlignment: audioStage.empty ? Text.AlignHCenter : Text.AlignLeft
                text: Audio.playingWords !== "" ? Audio.playingWords
                      : audioList.count > 0 ? qsTr("Нажмите ▶ у звука в списке, чтобы послушать.")
                      : qsTr("Здесь будут голос, музыка и звуки, которые вы сделаете, — каждый отдельным файлом.")
                color: Audio.playingWords !== "" ? Theme.p.text : audioStage.empty ? Theme.p.faint : Theme.p.text_soft
                font.family: Theme.uiFont
                font.pixelSize: audioStage.empty ? Theme.font.md : Theme.font.lg
            }
            Row {
                width: parent.width
                spacing: Theme.gap.lg
                visible: Audio.playing !== ""
                AudioPlayer {
                    id: audioPlayer
                    objectName: "audioPlayer"
                    width: parent.width - audioSave.width - 10
                    source: Audio.playing
                }
                PlainButton {
                    id: audioSave
                    objectName: "audioSave"
                    iconName: "download"
                    text: qsTr("Сохранить как…")
                    onClicked: audioSaveDialog.open()
                }
            }
            Row {  // (step О6) the pieces or the parts that did not come: why, and «Повторить»
                visible: Audio.loadError !== ""
                width: parent.width
                spacing: Theme.gap.md
                Text {
                    objectName: "audioLoadError"
                    width: parent.width - audioRetry.width - 8
                    anchors.verticalCenter: parent.verticalCenter
                    wrapMode: Text.Wrap
                    text: Audio.loadError
                    color: Theme.p.error
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                }
                PlainButton {
                    id: audioRetry
                    objectName: "audioRetry"
                    iconName: "refresh"
                    text: qsTr("Повторить")
                    onClicked: Audio.load()
                }
            }
            Label { text: qsTr("Сделанные звуки"); visible: audioList.count > 0 }
        }
        ListView {
            id: audioList
            objectName: "audioList"
            x: 20
            y: audioTop.y + audioTop.height + 8
            width: parent.width - 40
            height: parent.height - y - 12
            clip: true
            spacing: Theme.gap.xs
            boundsBehavior: Flickable.StopAtBounds
            model: Audio.pieceModel
            delegate: Rectangle {
                id: piece
                required property var row
                objectName: "audioPiece_" + piece.row.id
                width: ListView.view.width
                height: 50
                radius: Theme.radius.md
                color: piece.row.chosen ? Theme.p.selection : pieceHover.hovered ? Theme.p.item_hover : "transparent"
                HoverHandler { id: pieceHover }
                Column {
                    x: 12
                    anchors.verticalCenter: parent.verticalCenter
                    width: parent.width - 24 - pieceButtons.width
                    spacing: Theme.gap.xxs
                    Text {
                        width: parent.width
                        elide: Text.ElideRight
                        text: piece.row.words
                        color: Theme.p.text
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.md
                    }
                    Text {
                        width: parent.width
                        elide: Text.ElideRight
                        text: [piece.row.kind, piece.row.voice, piece.row.model, piece.row.note]
                              .filter((part) => part !== "").join(" · ")
                        color: piece.row.status === "failed" || piece.row.gone ? Theme.p.error
                                                                                           : Theme.p.muted
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.sm
                    }
                }
                Row {
                    id: pieceButtons
                    anchors.right: parent.right
                    anchors.rightMargin: 8
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: Theme.gap.xs
                    IconButton {
                        objectName: "audioPlay_" + piece.row.id
                        visible: piece.row.done
                        iconName: "play"
                        tip: qsTr("Слушать")
                        onClicked: audioStage.listen(piece.row.id)
                    }
                    IconButton {
                        objectName: "audioCancel_" + piece.row.id
                        visible: piece.row.going
                        iconName: "close"
                        tip: qsTr("Остановить")
                        onClicked: Audio.cancel(piece.row.id)
                    }
                    IconButton {
                        objectName: "audioDelete_" + piece.row.id
                        visible: !piece.row.going
                        iconName: "trash"
                        tip: qsTr("Удалить")
                        onClicked: Audio.remove(piece.row.id)
                    }
                }
            }
        }
    }
}
