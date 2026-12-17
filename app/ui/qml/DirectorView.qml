import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// «Режиссёр» (stage 50.9): a film of scenes, in the Studio beside «Вручную». Left: (64.12) is it heard and in what
// language - asked first -, the length in seconds, the product's photo, the idea, what the director advises, the shape,
// «Собрать сценарий»; the centre: the scenes' cards - the clip's first frame, what happens,
// «Изменить», «Переснять» -, the player (a scene's clip or the joined film), «Снять всё», «Собрать ролик». The hub
// makes the film (hub/director.py); Films (app/ui/film_view.py) asks and shows. (53.6) «Звук фильма…»: the sheet of
// the sound added at the join - the narrator, the music, the parts of the engine of sound. The form stands in the
// navigator (Design.md, Д4.1): `side` is its room there, in the director's own points (StudioView); the centre is the
// scenes'.
Item {
    id: director
    objectName: "directorView"
    property rect side: Qt.rect(0, 0, 0, 0)
    // (Design.md, Д15.8) nothing on its canvas - no clip shown, no scenes being shot: the Studio's particles lie behind
    // it then, fading round the mark and the words in the canvas's middle
    readonly property bool idle: !video.visible && !filmOrb.visible && !working
    readonly property point idleAt: Qt.point(canvas.x + canvas.width / 2, canvas.y + canvas.height / 2)
    readonly property real idleWide: canvasWords.contentWidth  // its words' own width: the particles keep off them
    // a film being shot, no clip on the canvas: its orb takes the canvas - the Studio's particles fall together
    // where the orb's ball will be (Д15.9: `workAt` - over the words under it, `workRadius` - the ball's own), and
    // the orb waits for them (`held`, the Studio's word) and comes out of them
    readonly property bool working: Films.state === "filming" && !video.visible
    property bool held: false
    readonly property bool orbed: working || filmOrb.visible  // the orb says the work, or is about to
    readonly property point workAt: Qt.point(canvas.x + canvas.width / 2,
                                             canvas.y + (canvas.height - Theme.gap.lg - canvasWords.height) / 2)
    readonly property real workRadius: filmOrb.size * 0.36
    onVisibleChanged: if (visible) Films.load()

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
    // a name and what it names: the name close to it, farther from what stands above (Design.md, Д1.8)
    component Named: Column {
        width: parent ? parent.width : 0
        spacing: Theme.gap.sm
    }
    component Area: Rectangle {  // a text of several lines
        id: area
        property alias text: edit.text
        property alias placeholder: edit.placeholderText
        property alias edit: edit
        radius: Theme.radius.md
        color: Theme.p.card
        border.color: edit.activeFocus ? Theme.p.accent : Theme.p.hairline_strong
        ScrollView {
            anchors.fill: parent
            anchors.margins: 2
            TextArea {
                id: edit
                wrapMode: TextEdit.Wrap
                placeholderTextColor: Theme.p.faint
                color: Theme.p.text
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.md
                background: null
            }
        }
    }

    FileDialog {
        id: photoDialog
        title: qsTr("Фото товара")
        fileMode: FileDialog.OpenFile
        nameFilters: [qsTr("Картинки (*.png *.jpg *.jpeg *.webp *.bmp)")]
        onAccepted: Films.choosePhoto(selectedFile.toString())
    }
    FileDialog {
        id: saveDialog
        title: qsTr("Сохранить ролик")
        fileMode: FileDialog.SaveFile
        nameFilters: [qsTr("Видео MP4 (*.mp4)")]
        defaultSuffix: "mp4"
        onAccepted: Films.saveAs(selectedFile.toString())
    }
    MenuPopup {  // the films: a new one, then the newest first
        id: filmMenu
        menuWidth: 340
        below: true
        items: Films.filmChoices
        onChosen: (id) => Films.pick(id)
    }
    MenuPopup {  // «Сценарий пишет»: the role's model, or another
        id: directorMenu
        objectName: "filmDirectorMenu"
        menuWidth: 360
        below: true
        wrapNotes: true
        items: Films.directorItems
        onChosen: (id) => Films.setDirector(id)
    }
    FileDialog {  // 53.6: the user's own music
        id: musicDialog
        title: qsTr("Файл музыки")
        fileMode: FileDialog.OpenFile
        nameFilters: [qsTr("Звук (*.mp3 *.wav *.m4a *.aac *.flac *.ogg *.opus)")]
        onAccepted: Films.chooseMusic(selectedFile.toString())
    }
    MenuPopup {  // 53.6: the narrator's voices, «Без диктора» first
        id: voiceMenu
        objectName: "voiceMenu"
        menuWidth: 300
        below: true
        items: Films.voiceChoices
        onChosen: (id) => Films.setVoice(id)
    }
    MenuPopup {  // 64.11: the languages the narrator may read in, the idea's own first
        id: languageMenu
        objectName: "languageMenu"
        menuWidth: 300
        below: true
        items: Films.languageChoices
        onChosen: (id) => Films.setNarratorLanguage(id)
    }

    // (63.2а) a level of the film's mix: its name, the slider - whole dB around the usual level -, the level in
    // words. The hub is told once the slider rests, not at each step of its way
    component Level: Row {
        id: level
        property string name: ""
        property real db: 0
        property alias slider: levelSlider
        signal chosen(real db)
        spacing: Theme.gap.lg
        Text {
            anchors.verticalCenter: parent.verticalCenter
            width: 96
            elide: Text.ElideRight
            text: level.name
            color: Theme.p.text
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
        }
        GlassSlider {
            id: levelSlider
            anchors.verticalCenter: parent.verticalCenter
            width: Math.max(80, level.width - 96 - 132 - 2 * level.spacing)
            from: -12
            to: 12
            stepSize: 1
            snapMode: Slider.SnapAlways
            // (problem 335) where the person moved it, kept until the film says the new level: the bound value
            // read again in between - an event of the film's - set the knob back, and the old level was chosen
            property bool moving: false
            property real moved: 0
            value: moving ? moved : level.db
            Accessible.name: level.name
            onMoved: { moved = value; moving = true; levelRests.restart() }
            Timer {
                id: levelRests
                interval: 300
                onTriggered: { level.chosen(levelSlider.moved); levelHeld.restart() }
            }
            Timer {  // the hub's answer is in by then: the film's own level again, the new one or - refused - the old
                id: levelHeld
                interval: 3000
                onTriggered: levelSlider.moving = false
            }
        }
        Text {
            anchors.verticalCenter: parent.verticalCenter
            width: 132
            elide: Text.ElideRight
            text: Films.levelText(levelSlider.value)
            color: Theme.p.text_soft
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
        }
    }

    // 53.6: the sound added to the film when it is joined - the narrator, the music - and the parts of the engine
    // of sound that make it: each fetched once, by a click here. What is chosen goes to the hub at once; the
    // music's description - when the sheet closes.
    Popup {
        id: soundSheet
        objectName: "soundSheet"

        function openUp() {
            musicWords.text = Films.musicWords
            bedWords.text = Films.bedWords
            open()
        }

        parent: Overlay.overlay
        anchors.centerIn: parent
        width: Math.min(560, parent ? parent.width - 40 : 560)
        height: Math.min(implicitHeight, parent ? parent.height - 40 : implicitHeight)
        padding: 20
        modal: true
        focus: true
        closePolicy: Popup.CloseOnEscape
        onClosed: {
            Films.setMusicWords(musicWords.text)
            Films.setBedWords(bedWords.text)
        }
        Overlay.modal: Rectangle { color: Theme.p.scrim }
        background: Rectangle {
            radius: Theme.radius.xl
            color: Theme.p.popup
            border.color: Theme.p.hairline_strong
            SoftShadow {}
        }
        // (63.2а) taller than the window - it scrolls, as «Улучшить ролик» does
        contentItem: Item {
            implicitHeight: soundBody.height + soundDoneRow.height + Theme.gap.lg
            Flickable {
                id: soundFlick
                objectName: "soundFlick"
                width: parent.width
                height: parent.height - soundDoneRow.height - Theme.gap.lg
                contentHeight: soundBody.height
                interactive: contentHeight > height
                clip: interactive
                boundsBehavior: Flickable.StopAtBounds
                layer.enabled: Theme.effects && interactive  // goes out softly at the edge it scrolls under (Д16.2)
                layer.effect: EdgeFade { scrolled: soundFlick }
                EdgeShade { parent: soundFlick; scrolled: soundFlick; tone: Theme.p.popup }
                ScrollBar.vertical: ThinScrollBar {}

                Column {
                    id: soundBody
                    width: parent.width
                    spacing: Theme.gap.lg
                    Text {
                        text: qsTr("Звук фильма")
                        color: Theme.p.text
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.xl
                        font.weight: Font.DemiBold
                    }
                    Label { text: qsTr("Диктор") }
                    Chip {
                        id: voiceChip
                        objectName: "filmVoice"
                        text: Films.voiceName
                        enabled: !Films.busy
                        onClicked: { voiceMenu.anchor = voiceChip; voiceMenu.open() }
                    }
                    AudioPlayer {  // (63.2б) the voice heard at once: the clip it reads by, some ten seconds of it
                        objectName: "filmVoiceSample"
                        visible: Films.voiceSample !== ""
                        width: soundSheet.availableWidth
                        source: Films.voiceSample
                    }
                    Note {
                        width: soundSheet.availableWidth
                        text: qsTr("Текст диктора пишет режиссёр вместе со сценарием — по реплике на сцену. У готового сценария впишите реплики сами («Изменить» у сцены) или перепишите сценарий.")
                        color: Theme.p.faint
                    }
                    // (63.2в) the narrator's pace: its lines go slower or faster than the voice reads, its pitch the same
                    Label { text: qsTr("Темп диктора"); visible: tempoSwitch.visible }
                    Segmented {
                        id: tempoSwitch
                        objectName: "filmTempo"
                        visible: Films.voice !== ""
                        width: soundSheet.availableWidth
                        enabled: !Films.busy
                        options: Films.tempos
                        value: Films.tempo
                        onPicked: (id) => Films.setTempo(id)
                    }
                    // (64.7) and its tone: read so by a voice that was taught it
                    Label { text: qsTr("Тон диктора"); visible: toneSwitch.visible }
                    Segmented {
                        id: toneSwitch
                        objectName: "filmTone"
                        visible: Films.voice !== "" && Films.tones.length > 0
                        width: soundSheet.availableWidth
                        enabled: !Films.busy
                        options: Films.tones
                        value: Films.tone
                        onPicked: (id) => Films.setTone(id)
                    }
                    Note {
                        objectName: "filmToneNote"
                        visible: text !== ""
                        width: soundSheet.availableWidth
                        text: Films.toneNote
                        color: Theme.p.faint
                    }
                    OnOff {  // (63.2з) the narrator's lines drawn into the picture, each phrase while it is said
                        objectName: "filmSubtitles"
                        visible: Films.voice !== ""
                        text: qsTr("Субтитры")
                        enabled: !Films.busy
                        checked: Films.subtitles
                        onSwitched: (on) => Films.setSubtitles(on)
                    }
                    Note {
                        visible: Films.voice !== "" && Films.subtitles
                        width: soundSheet.availableWidth
                        text: qsTr("Слова диктора появятся внизу кадра, пока он их говорит, — прямо в картинке ролика: их увидят в любом плеере и мессенджере. Нажмите «Собрать ролик».")
                        color: Theme.p.faint
                    }
                    Label { text: qsTr("Музыка") }
                    Segmented {
                        objectName: "filmMusic"
                        width: soundSheet.availableWidth
                        enabled: !Films.busy
                        options: Films.musics
                        value: Films.music
                        onPicked: (id) => {
                            if (id === "file" && !Films.hasMusicFile)
                                musicDialog.open()
                            else
                                Films.setMusic(id)
                        }
                    }
                    Area {
                        id: musicWords
                        edit.objectName: "filmMusicWords"
                        visible: Films.music === "made"
                        enabled: !Films.busy
                        width: soundSheet.availableWidth
                        height: 48
                        placeholder: Films.translates ? qsTr("Какая музыка: спокойное тёплое пианино, медленно. Пусто — режиссёр предложит сам вместе со сценарием")
                                                      : qsTr("Какая музыка, по-английски: calm warm piano, slow. Пусто — режиссёр предложит сам вместе со сценарием")
                    }
                    Row {  // (63.2б) the music made now and heard, before the film is joined
                        visible: Films.music === "made"
                        spacing: Theme.gap.lg
                        PlainButton {
                            id: tuneButton
                            objectName: "filmTune"
                            anchors.verticalCenter: parent.verticalCenter
                            enabled: Films.tuneMaking || Films.canTune
                            kind: Films.tuneMaking ? "danger" : "plain"
                            iconName: Films.tuneMaking ? "stop" : "play"
                            text: Films.tuneMaking ? qsTr("Стоп") : qsTr("Сделать и послушать")
                            onClicked: Films.tuneMaking ? Films.stop() : Films.tune(musicWords.text)
                        }
                        Text {
                            objectName: "filmTuneNote"
                            anchors.verticalCenter: parent.verticalCenter
                            width: Math.max(0, soundSheet.availableWidth - tuneButton.width - parent.spacing)
                            elide: Text.ElideRight
                            text: Films.tuneNote
                            color: Theme.p.faint
                            font.family: Theme.uiFont
                            font.pixelSize: Theme.font.sm
                        }
                    }
                    AudioPlayer {
                        objectName: "filmTunePlayer"
                        visible: Films.music === "made" && Films.tuneSource !== ""
                        width: soundSheet.availableWidth
                        source: Films.tuneSource
                    }
                    Row {
                        visible: Films.music === "file"
                        spacing: Theme.gap.lg
                        Text {
                            objectName: "filmMusicFile"
                            anchors.verticalCenter: parent.verticalCenter
                            width: Math.min(implicitWidth, soundSheet.availableWidth - 170)
                            elide: Text.ElideMiddle
                            text: Films.musicFileName
                            color: Theme.p.text_soft
                            font.family: Theme.uiFont
                            font.pixelSize: Theme.font.sm
                        }
                        PlainButton {
                            objectName: "filmMusicOther"
                            enabled: !Films.busy
                            text: qsTr("Другой файл…")
                            onClicked: musicDialog.open()
                        }
                    }
                    PlainButton {  // (63.5) the film's own music from a cloud by its share link, or by any address of one
                        objectName: "filmMusicLinkButton"
                        kind: "quiet"
                        iconName: "link"
                        maxWidth: soundSheet.availableWidth
                        busy: Films.linkComing !== ""
                        enabled: !busy && !Films.busy
                        text: busy ? Films.linkComing : qsTr("Музыка по ссылке…")
                        onClicked: filmMusicLink.openUp()
                        LinkDialog {
                            id: filmMusicLink
                            objectName: "filmMusicLink"
                            heading: qsTr("Своя музыка по ссылке")
                            onTaken: (link) => Films.byLink("music", link)
                        }
                    }
                    Note {
                        width: soundSheet.availableWidth
                        text: qsTr("Музыка идёт под всем роликом и становится тише, пока говорит диктор. Свой файл короче ролика повторяется.")
                        color: Theme.p.faint
                    }
                    // (63.2ж) one sound of the surroundings under the whole film, as the music is
                    Label { text: qsTr("Фон") }
                    Area {
                        id: bedWords
                        edit.objectName: "filmBedWords"
                        enabled: !Films.busy
                        width: soundSheet.availableWidth
                        height: 48
                        placeholder: Films.translates ? qsTr("Что слышно вокруг весь ролик: ровный дождь на улице. Пусто — без фона")
                                                      : qsTr("Что слышно вокруг весь ролик, по-английски: steady rain on a street. Пусто — без фона")
                    }
                    Note {
                        width: soundSheet.availableWidth
                        text: qsTr("Один звук места — дождь, улица, лес — идёт под всеми сценами, чтобы он не пропадал от сцены к сцене. Нужна часть «Звуки сцен».")
                        color: Theme.p.faint
                    }
                    // (63.2а) how loud the music and the scenes' sounds are in the joined film
                    Label { text: qsTr("Громкость в ролике") }
                    Level {
                        objectName: "filmMusicLevel"
                        slider.objectName: "filmMusicDb"
                        width: soundSheet.availableWidth
                        enabled: !Films.busy
                        name: qsTr("Музыка")
                        db: Films.musicDb
                        onChosen: (db) => Films.setMusicDb(db)
                    }
                    Level {
                        objectName: "filmEffectsLevel"
                        slider.objectName: "filmEffectsDb"
                        width: soundSheet.availableWidth
                        enabled: !Films.busy
                        name: qsTr("Звуки сцен")
                        db: Films.effectsDb
                        onChosen: (db) => Films.setEffectsDb(db)
                    }
                    Note {
                        width: soundSheet.availableWidth
                        text: qsTr("Диктор всегда слышнее остального. Сделанный звук остаётся — после перемены нажмите «Собрать ролик»: он только сведётся заново, это секунды.")
                        color: Theme.p.faint
                    }
                    Label { text: qsTr("Что для этого нужно") }
                    Repeater {
                        model: Films.soundParts
                        delegate: Item {
                            id: part
                            required property var modelData
                            objectName: "soundPart_" + part.modelData.id
                            width: soundSheet.availableWidth
                            height: Math.max(38, partWords.height + 6)
                            Column {
                                id: partWords
                                anchors.verticalCenter: parent.verticalCenter
                                width: parent.width - partDo.width - 12
                                spacing: Theme.gap.xxs
                                Text {  // whole, in two lines: cut, «…слышит, те ли сло…» said nothing (Д16.2)
                                    width: parent.width
                                    wrapMode: Text.Wrap
                                    maximumLineCount: 3
                                    elide: Text.ElideRight
                                    text: Theme.unbroken(part.modelData.name + " — " + part.modelData.about)
                                    color: Theme.p.text
                                    font.family: Theme.uiFont
                                    font.pixelSize: Theme.font.sm
                                }
                                Text {
                                    objectName: "soundNote_" + part.modelData.id
                                    width: parent.width
                                    wrapMode: Text.Wrap
                                    maximumLineCount: 2
                                    elide: Text.ElideRight
                                    text: part.modelData.note
                                    color: part.modelData.failed ? Theme.p.error : Theme.p.faint
                                    font.family: Theme.uiFont
                                    font.pixelSize: Theme.font.xs
                                }
                            }
                            Row {
                                id: partDo
                                anchors.right: parent.right
                                anchors.verticalCenter: parent.verticalCenter
                                PlainButton {
                                    objectName: "soundGet_" + part.modelData.id
                                    visible: part.modelData.state === "missing"
                                    iconName: "download"
                                    text: part.modelData.getText
                                    onClicked: Films.getSound(part.modelData.model)
                                }
                                PlainButton {
                                    objectName: "soundStop_" + part.modelData.id
                                    visible: part.modelData.state === "loading"
                                    kind: "danger"
                                    iconName: "stop"
                                    text: qsTr("Стоп")
                                    onClicked: Films.stopSound(part.modelData.model)
                                }
                                IconButton {
                                    objectName: "soundRemove_" + part.modelData.id
                                    visible: part.modelData.state === "ready"
                                    iconName: "trash"
                                    tip: qsTr("Удалить с диска")
                                    enabled: !Films.busy
                                    onClicked: Films.removeSound(part.modelData.model)
                                }
                            }
                        }
                    }
                    Note {
                        width: soundSheet.availableWidth
                        visible: !Films.soundEngine
                        text: qsTr("С первой частью скачается и сама программа звука audio.cpp — до 1 ГБ. Звук делается на этом компьютере, в облако ничего не уходит.")
                        color: Theme.p.faint
                    }
                }
            }
            // «Готово» under what scrolls, always in sight (Д16.2): at the end of the column it stood below the
            // sheet's edge, under a row cut in half
            Row {
                id: soundDoneRow
                anchors.right: parent.right
                anchors.bottom: parent.bottom
                PlainButton {
                    objectName: "soundDone"
                    kind: "primary"
                    text: qsTr("Готово")
                    onClicked: soundSheet.close()
                }
            }
        }
    }

    // 64.1: which model films the scenes, reads the narrator's lines, makes the music and the scenes' sounds. «Авто» or
    // one of those there are: a model on this computer is chosen by a click at once, another has «Скачать» first
    Popup {
        id: modelsSheet
        objectName: "filmModelsSheet"
        parent: Overlay.overlay
        anchors.centerIn: parent
        width: Math.min(560, parent ? parent.width - 40 : 560)
        height: Math.min(implicitHeight, parent ? parent.height - 40 : implicitHeight)
        padding: 20
        modal: true
        focus: true
        closePolicy: Popup.CloseOnEscape
        Overlay.modal: Rectangle { color: Theme.p.scrim }
        background: Rectangle {
            radius: Theme.radius.xl
            color: Theme.p.popup
            border.color: Theme.p.hairline_strong
            SoftShadow {}
        }
        contentItem: Flickable {
            implicitHeight: modelsBody.height
            contentHeight: modelsBody.height
            interactive: contentHeight > height
            clip: interactive
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ThinScrollBar {}

            Column {
                id: modelsBody
                width: parent.width
                spacing: Theme.gap.lg
                Text {
                    text: qsTr("Модели фильма")
                    color: Theme.p.text
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.xl
                    font.weight: Font.DemiBold
                }
                Segmented {
                    objectName: "filmModelPart"
                    width: modelsSheet.availableWidth
                    options: Films.modelParts
                    value: Films.modelPart
                    onPicked: (id) => Films.showModels(id)
                }
                Note {
                    width: modelsSheet.availableWidth
                    text: Films.modelPartNote
                    color: Theme.p.faint
                }
                Column {
                    width: modelsSheet.availableWidth
                    spacing: Theme.gap.xxs
                    Repeater {
                        model: Films.modelRows
                        delegate: AbstractButton {
                            id: choice
                            required property var row
                            readonly property string key: choice.row.id === "" ? "auto" : choice.row.id
                            readonly property bool offers: choice.row.can && !Films.busy
                            objectName: "filmModel_" + choice.key
                            width: modelsSheet.availableWidth
                            height: choiceWords.height + 2 * Theme.gap.md
                            hoverEnabled: true
                            onClicked: if (choice.offers) Films.pickModel(choice.row.id)
                            Accessible.role: Accessible.RadioButton
                            Accessible.name: choice.row.name
                            Accessible.checkable: true
                            Accessible.checked: choice.row.chosen
                            background: Rectangle {
                                radius: Theme.radius.md
                                color: choice.row.chosen ? Theme.p.item_selected
                                     : choice.hovered && choice.offers ? Theme.p.item_hover : "transparent"
                            }
                            contentItem: Item {
                                Icon {
                                    objectName: "filmModelMark_" + choice.key
                                    visible: choice.row.chosen
                                    x: Theme.gap.md
                                    anchors.verticalCenter: parent.verticalCenter
                                    name: "check"
                                    size: 15
                                }
                                Column {
                                    id: choiceWords
                                    x: 34
                                    width: parent.width - x - choiceDo.width - 2 * Theme.gap.md
                                    anchors.verticalCenter: parent.verticalCenter
                                    spacing: Theme.gap.xxs
                                    Text {
                                        width: parent.width
                                        elide: Text.ElideRight
                                        text: choice.row.name
                                        color: choice.row.can ? Theme.p.text : Theme.p.text_soft
                                        font.family: Theme.uiFont
                                        font.pixelSize: Theme.font.md
                                    }
                                    Text {
                                        width: parent.width
                                        wrapMode: Text.Wrap
                                        text: choice.row.about
                                        color: Theme.p.text_soft
                                        font.family: Theme.uiFont
                                        font.pixelSize: Theme.font.sm
                                    }
                                    Text {
                                        objectName: "filmModelNote_" + choice.key
                                        width: parent.width
                                        wrapMode: Text.Wrap
                                        text: choice.row.note
                                        color: choice.row.failed ? Theme.p.error : Theme.p.faint
                                        font.family: Theme.uiFont
                                        font.pixelSize: Theme.font.xs
                                    }
                                }
                                Row {
                                    id: choiceDo
                                    anchors.right: parent.right
                                    anchors.rightMargin: Theme.gap.md
                                    anchors.verticalCenter: parent.verticalCenter
                                    PlainButton {
                                        objectName: "filmModelGet_" + choice.key
                                        visible: choice.row.state === "missing"
                                        iconName: "download"
                                        text: choice.row.getText
                                        onClicked: Films.getSound(choice.row.id)
                                    }
                                    PlainButton {
                                        objectName: "filmModelStop_" + choice.key
                                        visible: choice.row.state === "loading"
                                        kind: "danger"
                                        iconName: "stop"
                                        text: qsTr("Стоп")
                                        onClicked: Films.stopSound(choice.row.id)
                                    }
                                }
                            }
                        }
                    }
                }
                Note {
                    width: modelsSheet.availableWidth
                    visible: Films.modelPart !== "video" && !Films.soundEngine
                    text: qsTr("С первой моделью звука скачается и сама программа звука audio.cpp — до 1 ГБ. Звук делается на этом компьютере, в облако ничего не уходит.")
                    color: Theme.p.faint
                }
                Item {
                    width: modelsSheet.availableWidth
                    height: modelsDone.height
                    PlainButton {
                        objectName: "filmMoreModels"
                        visible: Films.modelPart === "video"
                        text: qsTr("Поставить другую…")
                        onClicked: { modelsSheet.close(); Films.moreModels() }
                    }
                    PlainButton {
                        id: modelsDone
                        objectName: "filmModelsDone"
                        anchors.right: parent.right
                        kind: "primary"
                        text: qsTr("Готово")
                        onClicked: modelsSheet.close()
                    }
                }
            }
        }
    }

    ImproveSheet {  // 54.6: «Улучшить…» of the joined film
        id: improveSheet
        objectName: "filmImproveSheet"
        prefix: "filmImprove"
    }

    // a scene changed by hand: what happens (the person's language), the description the video model films by, how
    // the scene begins, its length
    Popup {
        id: sceneSheet
        objectName: "sceneSheet"
        property int n: 0
        property string mode: ""
        property string length: ""
        property var modes: []
        property var takes: []  // 63.1а: the scene's takes, and which of them it has
        property string take: ""
        property string chosen: ""  // the take just chosen here, until the hub says the scene is it
        property string proposed: ""  // 63.1б: the description the look proposed for a scene written by hand
        property string said: ""  // (63.2в) the scene's line as the hub keeps it

        function openFor(card) {
            n = card.n
            mode = card.mode
            length = card.length
            takes = card.takes
            take = card.take
            chosen = ""
            proposed = card.proposed
            sceneWish.text = ""
            sceneScroll.contentY = 0
            modes = Films.sceneModes(card.n)
            sceneWords.text = card.words
            scenePrompt.text = card.prompt
            sceneSound.text = card.sound
            sceneSay.text = card.say
            said = card.say
            sceneSpeaks.checked = card.speaks
            open()
        }
        // 63.1а: another take chosen in the open sheet - the scene is that take now. What is the take's own comes
        // with it - the description it was filmed from, what the look proposed; what the person has typed or
        // switched in the sheet meanwhile stays theirs
        Connections {
            target: Films
            enabled: sceneSheet.opened && sceneSheet.chosen !== ""
            function onScenesChanged() {
                const card = Films.scenes.find((c) => c.n === sceneSheet.n)
                if (card && card.take === sceneSheet.chosen) {
                    sceneSheet.chosen = ""
                    sceneSheet.takes = card.takes
                    sceneSheet.proposed = card.proposed
                    scenePrompt.text = card.prompt
                }
            }
        }

        parent: Overlay.overlay
        anchors.centerIn: parent
        width: Math.min(560, parent ? parent.width - 40 : 560)
        padding: 20
        modal: true
        focus: true
        closePolicy: Popup.CloseOnEscape
        Overlay.modal: Rectangle { color: Theme.p.scrim }
        background: Rectangle {
            radius: Theme.radius.xl
            color: Theme.p.popup
            border.color: Theme.p.hairline_strong
            SoftShadow {}
        }
        contentItem: Column {
            spacing: Theme.gap.lg
            Text {
                text: qsTr("Сцена %1").arg(sceneSheet.n)
                color: Theme.p.text
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.xl
                font.weight: Font.DemiBold
            }
            // (63.1) the scene's fields scroll when they are taller than the window - a film with sound, a narrator,
            // takes and a wish no longer fits it; the sheet's name and its buttons stay where they are
            Flickable {
                id: sceneScroll
                objectName: "sceneScroll"
                width: sceneSheet.availableWidth
                height: Math.min(sceneFields.height,
                                 Math.max(160, (sceneSheet.parent ? sceneSheet.parent.height : 720) - 190))
                contentHeight: sceneFields.height
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: ThinScrollBar {}
            Column {
                id: sceneFields
                width: sceneScroll.width
                spacing: Theme.gap.lg
            Label { text: qsTr("Дубли"); visible: sceneTakes.visible }
            Segmented {  // 63.1а: another take chosen is the scene's clip, with the description it was filmed from
                id: sceneTakes
                objectName: "sceneTakes"
                visible: sceneSheet.takes.length > 1
                width: sceneSheet.availableWidth
                options: sceneSheet.takes
                value: sceneSheet.take
                onPicked: (id) => {
                    if (id === sceneSheet.take)
                        return
                    sceneSheet.take = id  // lit at once; the sheet takes the take's own description when it comes
                    sceneSheet.chosen = id
                    Films.chooseTake(sceneSheet.n, id)
                }
            }
            Note {
                visible: sceneTakes.visible
                width: sceneSheet.availableWidth
                text: qsTr("Сцена останется с выбранным дублем и его описанием. Сцены, которые её продолжают, нужно будет переснять.")
                color: Theme.p.faint
            }
            Label { text: qsTr("Что происходит") }
            Area {
                id: sceneWords
                edit.objectName: "sceneWords"
                width: sceneSheet.availableWidth
                height: 64
            }
            Label { text: qsTr("Описание для модели видео (по-английски)") }
            Area {
                id: scenePrompt
                edit.objectName: "scenePrompt"
                width: sceneSheet.availableWidth
                height: 150
            }
            Note {  // 64.0д: how long it is, how long the video model wants it
                objectName: "scenePromptNote"
                visible: text !== ""
                width: sceneSheet.availableWidth
                text: sceneSheet.opened ? Films.promptNote(sceneSheet.n, scenePrompt.text, sceneSheet.mode) : ""
                color: Theme.p.faint
            }
            Note {  // 63.1б: the description is the person's own - what the look would film by is said, not done
                id: sceneProposed
                objectName: "sceneProposed"
                visible: sceneSheet.proposed !== ""
                width: sceneSheet.availableWidth
                text: qsTr("Вы писали описание сами, поэтому проверка его не меняла. Она предлагает: %1").arg(sceneSheet.proposed)
            }
            PlainButton {
                objectName: "sceneShootProposed"
                visible: sceneProposed.visible
                text: qsTr("Переснять по описанию режиссёра")
                onClicked: {
                    Films.shootProposed(sceneSheet.n)
                    sceneSheet.close()
                }
            }
            Label { text: qsTr("Изменить словами") }
            Row {  // 63.1д: what to change, in the person's own language - the director writes the description anew
                width: sceneSheet.availableWidth
                spacing: Theme.gap.md
                Area {
                    id: sceneWish
                    edit.objectName: "sceneWish"
                    width: parent.width - sceneRewrite.width - parent.spacing
                    height: 40
                    placeholder: qsTr("Что изменить — режиссёр сам перепишет описание")
                }
                PlainButton {
                    id: sceneRewrite
                    objectName: "sceneRewrite"
                    anchors.verticalCenter: sceneWish.verticalCenter
                    text: qsTr("Переписать")
                    enabled: sceneWish.text.trim() !== ""
                    onClicked: {
                        Films.rewriteScene(sceneSheet.n, sceneWish.text)
                        sceneSheet.close()
                    }
                }
            }
            Label {
                objectName: "sceneSoundLabel"
                text: Films.soundTranslates ? qsTr("Звук: что слышно") : qsTr("Звук: что слышно (по-английски)")
                visible: sceneSound.visible
            }
            Area {  // 52.6: a film with sound
                id: sceneSound
                edit.objectName: "sceneSound"
                visible: Films.canSound && Films.sound
                width: sceneSheet.availableWidth
                height: 48
            }
            Label {
                text: sceneSpeaks.checked ? qsTr("Реплика: что говорит человек в кадре")
                                          : qsTr("Диктор: что говорит за кадром")
                visible: sceneSay.visible
            }
            Area {  // 53.6: a film with a narrator
                id: sceneSay
                edit.objectName: "sceneSay"
                visible: Films.voice !== ""
                width: sceneSheet.availableWidth
                height: 48
                placeholder: qsTr("Пусто — диктор в этой сцене молчит. Около 11 знаков на секунду сцены")
            }
            Note {  // (63.2г) a line longer than its scene - said here, before the film is joined
                objectName: "sceneSayNote"
                visible: sceneSay.visible && text !== ""
                width: sceneSheet.availableWidth
                text: sceneSheet.opened ? Films.sayNote(sceneSheet.n, sceneSay.text, sceneSheet.length,
                                                        sceneSpeaks.checked) : ""
                color: Theme.p.warn
            }
            PlainButton {  // (63.2в) the line as it is kept, read once more - another reading at the next join
                objectName: "sceneSayAgain"
                visible: sceneSay.visible && sceneSheet.said !== ""
                enabled: !Films.busy && sceneSay.text.trim() === sceneSheet.said
                text: qsTr("Озвучить заново")
                onClicked: Films.sayAgain(sceneSheet.n)
            }
            OnOff {  // 57.4: the line said by the person in the frame - «Губы под голос» when the film is joined
                id: sceneSpeaks
                objectName: "sceneSpeaks"
                visible: sceneSay.visible
                text: qsTr("Говорит в кадре")
                onSwitched: (on) => checked = on  // the scene's form keeps it until «Сохранить»
            }
            Note {
                visible: sceneSpeaks.visible && sceneSpeaks.checked
                width: sceneSheet.availableWidth
                text: qsTr("При сборке ролика рот человека в кадре задвигается под реплику — голосом диктора. Нужно одно лицо в кадре и часть «Губы под голос» («Улучшить ролик» → «Скачать»); это несколько минут на сцену.")
                color: Theme.p.faint
            }
            Label { text: qsTr("Как начинается") }
            Segmented {
                objectName: "sceneMode"
                width: sceneSheet.availableWidth
                options: sceneSheet.modes
                value: sceneSheet.mode
                onPicked: (id) => sceneSheet.mode = id
            }
            Label { text: qsTr("Длина") }
            Segmented {
                objectName: "sceneLength"
                width: sceneSheet.availableWidth
                options: Films.sceneLengths
                value: sceneSheet.length
                onPicked: (id) => sceneSheet.length = id
            }
            Note {
                width: sceneSheet.availableWidth
                text: qsTr("Изменилось описание, звук, начало или длина — сцену нужно переснять, а с ней и те, что её продолжают. Реплика диктора пересъёмки не требует — только «Собрать ролик» заново.")
                color: Theme.p.faint
            }
            }  // sceneFields
            }  // sceneScroll
            Row {
                anchors.right: parent.right
                spacing: Theme.gap.md
                PlainButton { objectName: "sceneCancel"; text: qsTr("Отмена"); onClicked: sceneSheet.close() }
                PlainButton {
                    objectName: "sceneSave"
                    kind: "primary"
                    text: qsTr("Сохранить")
                    waitsFor: scenePrompt.edit
                    onClicked: {
                        Films.saveScene(sceneSheet.n, sceneWords.text, scenePrompt.text, sceneSheet.mode,
                                        sceneSheet.length, sceneSound.text, sceneSay.text, sceneSpeaks.checked)
                        sceneSheet.close()
                    }
                }
            }
        }
    }

    // what the film is about - in the navigator (Д4.1); it scrolls, and its bar says so (З25: the last button was cut
    // with no sign of more)
    Item {
        id: settings
        objectName: "filmForm"
        x: director.side.x
        y: director.side.y
        width: director.side.width
        height: director.side.height
        // its bar stands in a lane of its own, right of the fields - it lay over their right ends -, and the form goes
        // out softly under the choice above it and at the bottom (the user, 2026-12-10: «не правильный боковой панел
        // перекрутка не правильно сложано», «нужно плавный уход в верх а не резкий»; EdgeFade.qml)
        Flickable {
            id: filmFlick
            objectName: "filmFlick"
            x: 12
            y: 4
            width: parent.width - 14
            height: writeBar.y - y - Theme.gap.md
            contentHeight: column.height + 8
            clip: true
            layer.enabled: Theme.effects
            layer.effect: EdgeFade { scrolled: filmFlick }
            EdgeShade { parent: filmFlick; scrolled: filmFlick; tone: onPanel }  // the processor's (Д15.8)
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ThinScrollBar {}
            Column {
                id: column
                readonly property bool ready: Films.canWrite  // asked once a letter typed, by two buttons
                width: parent.width - 10
                spacing: Theme.gap.xl
                Column {  // (step О6) the films or the parts of sound that did not come: why, and «Повторить»
                    visible: Films.loadError !== ""
                    width: parent.width
                    spacing: Theme.gap.sm
                    Text {
                        objectName: "filmLoadError"
                        width: parent.width
                        wrapMode: Text.Wrap
                        text: Films.loadError
                        color: Theme.p.error
                        font.family: Theme.uiFont
                        font.pixelSize: Theme.font.sm
                    }
                    PlainButton {
                        objectName: "filmRetry"
                        iconName: "refresh"
                        text: qsTr("Повторить")
                        onClicked: Films.load()
                    }
                }
                Chip {
                    id: filmChip
                    objectName: "filmChoice"
                    visible: Films.filmChoices.length > 1
                    iconName: "layers"
                    text: qsTr("Ролик: %1").arg(Films.filmName)
                    enabled: !Films.busy
                    onClicked: { filmMenu.anchor = filmChip; filmMenu.open() }
                }
                // (64.12; the user, 2026-12-14: «первым пунктом нужно спросить нужен ли звук и на каком языке») the film's
                // first question: what is heard in it, and the narrator's language; what of the engine of sound it needs
                Named {
                    Label { text: qsTr("Нужен ли звук?") }
                    Segmented {
                        objectName: "filmSoundAnswer"
                        width: parent.width
                        enabled: !Films.busy
                        options: Films.soundAnswers
                        value: Films.soundAnswer
                        onPicked: (id) => Films.setSoundAnswer(id)
                    }
                    Note {
                        objectName: "filmSoundAnswerNote"
                        text: Films.soundAnswerNote
                        color: Films.soundAnswer === "" ? Theme.p.text_soft : Theme.p.faint
                    }
                }
                Named {  // 64.11: whatever the idea is written in - the film for another country
                    visible: Films.soundAnswer === "voice" && Films.languageChoices.length > 0
                    Label { text: qsTr("На каком языке говорит диктор") }
                    Chip {
                        id: languageChip
                        objectName: "filmLanguage"
                        text: Films.languageName
                        enabled: !Films.busy
                        onClicked: { languageMenu.anchor = languageChip; languageMenu.open() }
                    }
                    Note {
                        objectName: "filmLanguageNote"
                        visible: text !== ""
                        text: Films.languageNote !== "" ? Films.languageNote
                              : Films.hasScenes ? qsTr("Готовые реплики режиссёр сам переведёт на выбранный язык, прежние сохранятся: выберите прошлый язык — и они вернутся.") : ""
                        color: Theme.p.faint
                    }
                }
                Named {
                    visible: Films.soundAnswer === "voice"
                    Label { text: qsTr("Голос диктора") }
                    Chip {
                        id: narratorChip
                        objectName: "filmNarrator"
                        text: Films.voiceName
                        enabled: !Films.busy
                        onClicked: { voiceMenu.anchor = narratorChip; voiceMenu.open() }
                    }
                }
                Repeater {  // the parts this film's sound is made by that are not on this computer yet
                    model: Films.soundNeeds
                    delegate: Column {
                        id: need
                        required property var modelData
                        objectName: "filmNeeds_" + need.modelData.id
                        width: column.width
                        spacing: Theme.gap.xs
                        Note {
                            text: need.modelData.name + " · " + need.modelData.note
                            color: need.modelData.failed ? Theme.p.error : Theme.p.faint
                        }
                        PlainButton {
                            objectName: "filmGet_" + need.modelData.id
                            maxWidth: column.width
                            kind: need.modelData.state === "loading" ? "danger" : "plain"
                            iconName: need.modelData.state === "loading" ? "stop" : "download"
                            text: need.modelData.state === "loading" ? qsTr("Стоп") : need.modelData.getText
                            onClicked: need.modelData.state === "loading" ? Films.stopSound(need.modelData.model)
                                                                          : Films.getSound(need.modelData.model)
                        }
                    }
                }
                OnOff {  // 52.6: the scenes' own sounds - the video model films them, or the engine of sound makes them
                    id: filmSound
                    objectName: "filmSound"
                    visible: Films.canSound && (Films.soundAnswer === "voice" || Films.soundAnswer === "sounds")
                    text: qsTr("Звуки сцен")
                    enabled: !Films.busy
                    checked: Films.sound
                    onSwitched: (on) => Films.setSound(on)
                }
                FoldNote {
                    visible: filmSound.visible
                    text: Films.soundNote
                }
                Named {  // 53.6: the narrator's manner, the music, the levels, the parts of the engine of sound
                    visible: Films.soundAnswer === "voice" || Films.soundAnswer === "sounds"
                    PlainButton {
                        objectName: "filmAdded"
                        text: qsTr("Звук фильма…")
                        onClicked: soundSheet.openUp()
                    }
                    Note {
                        objectName: "filmAddedText"
                        text: Films.addedText
                        color: Theme.p.faint
                    }
                }
                // (64.12: «длительность ролика индивидуально а не через выбор») any number of seconds, typed
                Named {
                    Label { text: qsTr("Длительность, секунд") }
                    Row {
                        spacing: Theme.gap.sm
                        Field {
                            id: filmLength
                            objectName: "filmLength"
                            width: 92
                            enabled: !Films.busy
                            horizontalAlignment: TextInput.AlignHCenter
                            inputMethodHints: Qt.ImhDigitsOnly
                            maximumLength: 4
                            validator: RegularExpressionValidator { regularExpression: /[0-9]*/ }
                            text: Films.length
                            placeholderText: qsTr("авто")
                            Accessible.name: qsTr("Длительность, секунд")
                            onTextChanged: if (text !== Films.length) Films.setLength(text)
                            Keys.onUpPressed: Films.stepLength(1)
                            Keys.onDownPressed: Films.stepLength(-1)
                        }
                        IconButton {
                            objectName: "filmShorter"
                            anchors.verticalCenter: parent.verticalCenter
                            enabled: !Films.busy
                            iconName: "min"
                            tip: qsTr("На секунду короче")
                            onClicked: Films.stepLength(-1)
                        }
                        IconButton {
                            objectName: "filmLonger"
                            anchors.verticalCenter: parent.verticalCenter
                            enabled: !Films.busy
                            iconName: "plus"
                            tip: qsTr("На секунду длиннее")
                            onClicked: Films.stepLength(1)
                        }
                    }
                    Note {
                        objectName: "filmLengthNote"
                        text: Films.lengthNote
                        color: Films.lengthWrong ? Theme.p.error : Theme.p.faint
                    }
                }
                Named {
                    Label { text: qsTr("Фото товара") }
                    PlainButton {
                        objectName: "filmPhoto"
                        visible: !Films.hasPhoto
                        iconName: "image"
                        text: qsTr("Выбрать фото…")
                        onClicked: photoDialog.open()
                    }
                    PlainButton {  // (63.5) the photo from a cloud by its share link, or by any address of a picture
                        objectName: "filmPhotoLinkButton"
                        visible: !Films.hasPhoto
                        kind: "quiet"
                        iconName: "link"
                        maxWidth: parent.width
                        busy: Films.linkComing !== ""
                        enabled: !busy
                        text: busy ? Films.linkComing : qsTr("Фото по ссылке…")
                        onClicked: filmPhotoLink.openUp()
                        LinkDialog {
                            id: filmPhotoLink
                            objectName: "filmPhotoLink"
                            heading: qsTr("Фото товара по ссылке")
                            onTaken: (link) => Films.byLink("photo", link)
                        }
                    }
                    Row {
                        objectName: "filmPhotoShown"
                        visible: Films.hasPhoto
                        spacing: Theme.gap.lg
                        Rectangle {
                            width: 96
                            height: 96
                            radius: Theme.radius.md
                            color: Theme.p.card
                            border.color: Theme.p.hairline
                            Image {  // (problem 268) the whole photo; what the film's frame has no room for is dimmed
                                id: filmPhotoPicture
                                objectName: "filmPhotoPicture"
                                readonly property real goesW: Math.min(paintedWidth, paintedHeight * Films.photoFrame)
                                readonly property real goesH: Math.min(paintedHeight, paintedWidth / Films.photoFrame)
                                readonly property real lost: paintedWidth > 0 && paintedHeight > 0
                                    ? 1 - goesW * goesH / (paintedWidth * paintedHeight) : 0
                                anchors.fill: parent
                                anchors.margins: 3
                                source: Films.photoSource
                                sourceSize.width: 192
                                sourceSize.height: 192
                                fillMode: Image.PreserveAspectFit
                                asynchronous: true
                                cache: false
                                Repeater {
                                    model: filmPhotoPicture.lost > 0.02 ? 2 : 0  // the sides, or the top and the bottom
                                    Rectangle {
                                        readonly property bool sides: filmPhotoPicture.goesW < filmPhotoPicture.paintedWidth
                                        readonly property real x0: (filmPhotoPicture.width - filmPhotoPicture.paintedWidth) / 2
                                        readonly property real y0: (filmPhotoPicture.height - filmPhotoPicture.paintedHeight) / 2
                                        width: sides ? (filmPhotoPicture.paintedWidth - filmPhotoPicture.goesW) / 2 : filmPhotoPicture.paintedWidth
                                        height: sides ? filmPhotoPicture.paintedHeight : (filmPhotoPicture.paintedHeight - filmPhotoPicture.goesH) / 2
                                        x: x0 + (sides && index === 1 ? filmPhotoPicture.paintedWidth - width : 0)
                                        y: y0 + (!sides && index === 1 ? filmPhotoPicture.paintedHeight - height : 0)
                                        color: "#000000"
                                        opacity: 0.65
                                    }
                                }
                            }
                        }
                        Column {
                            spacing: Theme.gap.sm
                            anchors.verticalCenter: parent.verticalCenter
                            PlainButton { iconName: "image"; text: qsTr("Другое…"); onClicked: photoDialog.open() }
                            PlainButton {
                                objectName: "filmNoPhoto"
                                iconName: "close"
                                text: qsTr("Без фото")
                                onClicked: Films.clearPhoto()
                            }
                        }
                    }
                    Note {
                        objectName: "filmPhotoCut"
                        visible: Films.hasPhoto && filmPhotoPicture.lost > 0.1
                        width: parent.width
                        text: qsTr("Затемнённое в ролик не войдёт: кадр другой формы. Если там важное — выберите другую форму ролика или другое фото.")
                        color: Theme.p.faint
                    }
                }
                Named {
                    Label { text: qsTr("Идея ролика") }
                    Area {
                        id: idea
                        edit.objectName: "filmIdea"
                        width: parent.width
                        height: 120
                        text: Films.idea
                        placeholder: qsTr("О чём ролик? Например: латунная лампа на рабочем столе, уютный вечер, тёплый свет")
                        edit.onTextChanged: if (idea.text !== Films.idea) Films.setIdea(idea.text)
                    }
                    Note {
                        text: qsTr("Назовите, кто или что в кадре, где это, какой свет и настроение: остальное режиссёр придумает сам.")
                        color: Theme.p.faint
                    }
                }
                // (64.12: «добавить предложение через модель режиссёра о длительность и другие аспекты») how the director
                // would make the film: a row for each thing, taken by a click; nothing is changed by itself
                Named {
                    PlainButton {
                        objectName: "filmAdvise"
                        maxWidth: parent.width
                        kind: Films.advising ? "danger" : "plain"
                        iconName: Films.advising ? "stop" : "sparkle"
                        enabled: Films.advising || column.ready
                        text: Films.advising ? qsTr("Стоп") : Films.adviseText
                        onClicked: Films.advising ? Films.stop() : Films.advise()
                    }
                    Note {
                        objectName: "filmAdviseNote"
                        visible: Films.advice.length === 0
                        text: Films.advising ? Films.statusText
                              : Films.needText !== "" ? Films.needText
                              : qsTr("Режиссёр подскажет длительность, форму кадра, голос и музыку, дополнит идею — и скажет почему. Возьмёте, что понравится.")
                        color: Theme.p.faint
                    }
                    Repeater {
                        model: Films.advice
                        delegate: Rectangle {
                            id: said
                            required property var modelData
                            objectName: "filmAdvice_" + said.modelData.id
                            width: column.width
                            height: saidBody.height + 2 * Theme.gap.lg
                            radius: Theme.radius.md
                            color: Theme.p.card
                            border.color: Theme.p.hairline
                            Column {
                                id: saidBody
                                x: Theme.gap.lg
                                y: Theme.gap.lg
                                width: parent.width - 2 * Theme.gap.lg
                                spacing: Theme.gap.xs
                                Label { text: said.modelData.name; visible: !said.modelData.taken }
                                Text {
                                    visible: !said.modelData.taken
                                    width: parent.width
                                    wrapMode: Text.Wrap
                                    text: said.modelData.value
                                    color: Theme.p.text
                                    font.family: Theme.uiFont
                                    font.pixelSize: Theme.font.md
                                }
                                Note {
                                    visible: said.modelData.why !== "" && !said.modelData.taken
                                    text: said.modelData.why
                                    color: Theme.p.faint
                                }
                                PlainButton {
                                    objectName: "filmTake_" + said.modelData.id
                                    visible: !said.modelData.taken
                                    enabled: !Films.busy
                                    text: qsTr("Принять")
                                    onClicked: Films.takeAdvice(said.modelData.id)
                                }
                                Row {  // taken: a line is enough
                                    objectName: "filmTaken_" + said.modelData.id
                                    visible: said.modelData.taken
                                    width: parent.width
                                    spacing: Theme.gap.sm
                                    Icon { name: "check"; size: 14; anchors.verticalCenter: parent.verticalCenter }
                                    Note {
                                        width: parent.width - 14 - parent.spacing
                                        wrapMode: Text.NoWrap
                                        elide: Text.ElideRight
                                        text: said.modelData.name + ": " + said.modelData.value
                                        color: Theme.p.faint
                                    }
                                }
                            }
                        }
                    }
                    PlainButton {
                        objectName: "filmTakeAll"
                        visible: Films.advice.length > 1 && Films.adviceLeft
                        enabled: !Films.busy
                        iconName: "check"
                        text: qsTr("Принять всё")
                        onClicked: Films.takeAdvice("")
                    }
                }
                Named {  // 64.0д: what the director keeps the same in every scene; the person may change it
                    visible: Films.hasAppearance
                    Label { text: qsTr("Облик ролика (по-английски)") }
                    Area {
                        id: appearance
                        edit.objectName: "filmAppearance"
                        width: parent.width
                        height: 96
                        text: Films.appearance
                        edit.readOnly: Films.busy
                        edit.onTextChanged: if (appearance.text !== Films.appearance) Films.setAppearance(appearance.text)
                    }
                    Note {
                        text: qsTr("Герой, место и свет — одни на все сцены. Новый облик войдёт в сцены, которые снимаются после этого.")
                        color: Theme.p.faint
                    }
                    PlainButton {
                        objectName: "filmAppearanceSave"
                        visible: Films.appearanceTyped
                        enabled: !Films.busy
                        text: qsTr("Сохранить облик")
                        onClicked: Films.saveAppearance()
                    }
                }
                Named {
                    Label { text: qsTr("Форма кадра") }  // as the hand form's (Д4.1б): «Кадр» there is a way to film
                    Segmented {
                        objectName: "filmShape"
                        width: parent.width
                        options: Films.shapes
                        value: Films.shape
                        onPicked: (id) => Films.setShape(id)
                    }
                }
                Named {
                    Label { text: qsTr("Сценарий пишет") }
                    Chip {  // «Стабилизация» 2026-11-27: the model was chosen only in «Модели» → «Роли»
                        id: directorChip
                        objectName: "filmDirector"
                        iconName: "sparkle"
                        text: Films.directorName
                        enabled: !Films.busy
                        onClicked: { directorMenu.anchor = directorChip; directorMenu.open() }
                    }
                    PlainButton {  // 64.1: what films it, reads, makes the music and the sounds
                        objectName: "filmModels"
                        text: qsTr("Модели фильма…")
                        onClicked: modelsSheet.open()
                    }
                    Note {
                        objectName: "filmModelsText"
                        text: Films.modelsText
                        color: Theme.p.faint
                    }
                }
                FoldNote {  // a line to a whole word, «Подробнее» - the rest right here (Design.md, Д4.6)
                    objectName: "filmDirectorNote"
                    text: Films.directorNote
                }
                OnOff {
                    id: checks
                    objectName: "filmChecks"
                    text: qsTr("Проверять сцены")
                    enabled: !Films.busy
                    checked: Films.checks
                    onSwitched: (on) => Films.setChecks(on)
                }
                Segmented {  // 63.1г: a bad take is filmed anew - or only marked, and nothing is filmed twice
                    objectName: "filmRetakes"
                    visible: Films.checks
                    enabled: !Films.busy
                    options: Films.retakeChoices
                    value: Films.retakes
                    onPicked: (id) => Films.setRetakes(id)
                }
                Note {  // what the retakes cost: how many there were and how long they took
                    objectName: "filmChecksTime"
                    visible: Films.checks && text !== ""
                    text: Films.checksTime
                    color: Theme.p.faint
                }
                FoldNote {
                    objectName: "filmChecksNote"
                    text: qsTr("Режиссёр смотрит шесть кадров каждой снятой сцены и фото товара. Брак — товар не тот, нет движения, искажения, ушёл цвет — переснимается с исправленным описанием, не больше двух раз. «Только отмечать» — режиссёр говорит, что не так, и ничего не переснимает. Облачной модели кадры уходят в облако.")
                }
                Label { text: qsTr("Стыки сцен"); visible: Films.hasScenes }
                Segmented {
                    objectName: "filmJoint"
                    visible: Films.hasScenes
                    width: parent.width
                    options: Films.joints
                    value: Films.joint
                    onPicked: (id) => Films.setJoint(id)
                }
                Label { text: qsTr("После сборки"); visible: filmAfter.visible }
                Segmented {  // 63.1к: the joined film improved by itself - twice as large, smoother, or both
                    id: filmAfter
                    objectName: "filmAfter"
                    visible: Films.hasScenes && Films.hasFilm
                    enabled: !Films.busy
                    width: parent.width
                    options: Films.afterChoices
                    value: Films.after
                    onPicked: (id) => Films.setAfter(id)
                }
                Note {
                    visible: filmAfter.visible && Films.after !== ""
                    text: qsTr("Собранный ролик сам уйдёт в «Улучшить…» и встанет в очередь «Студии». Нужны части «Улучшить ролик».")
                    color: Theme.p.faint
                }
                PlainButton {
                    objectName: "filmDelete"
                    visible: Films.hasFilm
                    enabled: !Films.busy
                    iconName: "trash"
                    text: qsTr("Удалить ролик")
                    onClicked: Films.remove()
                }
            }
        }
        // «Собрать сценарий» under the form, always in sight, as «Нарисовать» is in the manual tabs (Д16.2): in the
        // middle of the form it stood below the fold of a window 900 high, while the centre told to press it
        Column {
            id: writeBar
            objectName: "filmWriteBar"
            x: 12
            y: parent.height - height - 4
            width: parent.width - 24
            spacing: Theme.gap.sm
            PlainButton {
                objectName: "filmWrite"
                width: parent.width
                kind: Films.state === "writing" ? "danger" : "primary"
                iconName: Films.state === "writing" ? "stop" : "sparkle"
                enabled: Films.state === "writing" || column.ready
                text: Films.state === "writing" ? qsTr("Стоп") : Films.writeText
                onClicked: Films.state === "writing" ? Films.stop() : Films.write()
            }
            Note {  // (64.12) why it may not be pressed yet
                objectName: "filmNeed"
                width: parent.width
                visible: text !== "" && Films.state !== "writing"
                text: Films.needText
            }
        }
    }

    // the centre: the scenes, the player, what to do
    Item {
        id: stage
        width: parent.width
        height: parent.height

        // up to three lines (step О6: one line cut a film's error - the hub's words, a path); the progress and the
        // scenes go below it, where one line put them before. While the orb stands its words say it, under the orb
        // (Design.md, Д10.9): the scenes go up into its place
        Text {
            id: filmStatus
            objectName: "filmStatus"
            readonly property real below: y + (visible ? Math.max(height, 16) : 0)
            x: 20
            y: 14
            width: parent.width - 40
            visible: text !== "" && !director.orbed
            text: Films.statusText
            wrapMode: Text.Wrap
            maximumLineCount: 3
            elide: Text.ElideRight
            color: Films.failed ? Theme.p.error : Theme.p.text_soft
            font.family: Theme.uiFont
            font.pixelSize: Theme.font.sm
        }
        Rectangle {  // the shooting's line: in the orb while the orb is shown (Д10.1), here over a clip
            visible: Films.state === "filming" && !director.working
            x: 20
            y: filmStatus.below + 4
            width: parent.width - 40
            height: 3
            radius: height / 2
            color: Theme.p.hairline
            Rectangle {
                width: parent.width * Films.percent / 100
                height: parent.height
                radius: height / 2
                color: Theme.p.accent
            }
        }
        ListView {
            id: cards
            objectName: "filmScenes"
            x: 20
            y: filmStatus.below + 16
            width: parent.width - 40
            height: Films.hasScenes ? (Films.anyHeard ? 228 : 212) : 0
            visible: Films.hasScenes
            orientation: ListView.Horizontal
            spacing: Theme.gap.md
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            model: Films.scenes
            delegate: Rectangle {
                id: card
                required property var modelData
                objectName: "filmCard_" + card.modelData.n
                width: 220
                height: Films.anyHeard ? 220 : 204
                radius: Theme.radius.md
                color: Theme.p.card
                border.color: Films.shownScene === card.modelData.n ? Theme.p.accent : Theme.p.hairline
                Rectangle {  // the clip's first frame; a click plays the clip
                    id: frame
                    x: 8
                    y: 8
                    width: parent.width - 16
                    height: 84
                    radius: Theme.radius.sm
                    color: Theme.p.window
                    clip: true
                    Image {
                        anchors.fill: parent
                        visible: card.modelData.thumb !== ""
                        opacity: card.modelData.status === "filming" ? 0.35 : 1  // being shot again: dim (Д10.5)
                        source: card.modelData.thumb
                        sourceSize.width: 408
                        sourceSize.height: 168
                        fillMode: Image.PreserveAspectCrop
                        asynchronous: true
                    }
                    Icon {
                        anchors.centerIn: parent
                        visible: card.modelData.thumb === "" && card.modelData.status !== "filming"
                        name: "image"
                        size: 20
                        tint: Theme.p.faint
                    }
                    GlowFigure {  // the scene being shot, or shot again (Design.md, Д10.5): over its old frame
                        objectName: "filmFigure_" + card.modelData.n
                        anchors.centerIn: parent
                        width: parent.height - 4
                        height: width
                        visible: card.modelData.status === "filming"
                    }
                    MouseArea {
                        objectName: "filmShow_" + card.modelData.n
                        anchors.fill: parent
                        enabled: card.modelData.filmed
                        cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
                        onClicked: Films.show(card.modelData.n)
                    }
                }
                Text {
                    x: 10
                    y: 98
                    width: parent.width - 20
                    text: card.modelData.title
                    elide: Text.ElideRight
                    color: Theme.p.muted
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.xs
                    font.weight: Font.DemiBold
                }
                Text {
                    x: 10
                    y: 116
                    width: parent.width - 20
                    height: 34
                    text: card.modelData.words
                    wrapMode: Text.Wrap
                    maximumLineCount: 2
                    elide: Text.ElideRight
                    color: Theme.p.text
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                }
                Text {
                    x: 10
                    y: 152
                    width: parent.width - 20
                    text: card.modelData.statusText
                    elide: Text.ElideRight
                    color: card.modelData.failed ? Theme.p.error : Theme.p.faint
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.xs
                    ToolTip.visible: statusMouse.containsMouse && truncated
                    ToolTip.text: text
                    MouseArea { id: statusMouse; anchors.fill: parent; hoverEnabled: true; acceptedButtons: Qt.NoButton }
                }
                Text {  // 53.15: what the listener heard in the scene's sound - its own, or the made one
                    objectName: "filmHeard_" + card.modelData.n
                    x: 10
                    y: 168
                    width: parent.width - 20
                    visible: card.modelData.heard !== ""
                    text: card.modelData.heard
                    elide: Text.ElideRight
                    color: card.modelData.heardBad ? Theme.p.error : Theme.p.faint
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.xs
                    ToolTip.visible: heardMouse.containsMouse
                    ToolTip.text: card.modelData.heardHint
                    MouseArea { id: heardMouse; anchors.fill: parent; hoverEnabled: true; acceptedButtons: Qt.NoButton }
                }
                Row {
                    x: 6
                    y: Films.anyHeard ? 184 : 168
                    spacing: Theme.gap.xxs
                    IconButton {
                        objectName: "filmEdit_" + card.modelData.n
                        iconName: "edit"
                        tip: qsTr("Изменить")
                        enabled: !Films.busy
                        onClicked: sceneSheet.openFor(card.modelData)
                    }
                    IconButton {
                        objectName: "filmShoot_" + card.modelData.n
                        iconName: "refresh"
                        tip: card.modelData.shootText
                        enabled: !Films.busy
                        onClicked: Films.shootScene(card.modelData.n)
                    }
                    IconButton {  // 63.1в: the director looks at the take as it lies - nothing is filmed anew
                        objectName: "filmLook_" + card.modelData.n
                        iconName: "shield"
                        tip: qsTr("Проверить сцену: режиссёр посмотрит дубль и скажет, годится ли он. Пересъёмки не будет")
                        visible: card.modelData.filmed && card.modelData.status === "done"
                        enabled: !Films.busy
                        onClicked: Films.lookScene(card.modelData.n)
                    }
                }
            }
        }
        Rectangle {
            id: canvas
            x: 20
            anchors.top: cards.bottom
            anchors.topMargin: cards.visible ? 4 : 0
            width: parent.width - 40
            height: parent.height - y - actions.height - (player.visible ? player.height + 8 : 0)
                    - (improvedList.visible ? improvedList.height + 10 : 0) - 36
            radius: Theme.radius.lg
            // the tile frames a clip; with none, a line in the middle and no tile (Д4.1, as «Вручную»)
            color: video.visible ? Theme.p.card : "transparent"
            border.color: video.visible ? Theme.p.hairline : "transparent"
            VideoPlayer {
                id: video
                objectName: "filmVideo"
                anchors.fill: parent
                anchors.margins: 8
                visible: Films.playSource !== "" || Films.playFallback !== ""
                source: director.visible ? Films.playSource : ""  // «Режиссёр» hidden: the clip let go
                fallback: Films.playFallback
            }
            Column {
                anchors.centerIn: parent
                width: parent.width - 40
                visible: !video.visible || filmOrb.visible
                spacing: Theme.gap.lg
                WorkOrb {  // the scenes being shot (Design.md, Д10.1): the film's percent in it, the camera
                    id: filmOrb
                    objectName: "filmOrb"
                    anchors.horizontalCenter: parent.horizontalCenter
                    size: Math.round(Math.max(160, Math.min(420, canvas.width * 0.6, canvas.height * 0.62)))
                    active: director.working && !director.held
                    percent: Films.percent > 0 ? Films.percent : -1
                    video: true
                }
                Scene {  // the projector - its reels turn while the script is written (Design.md, Д5.2)
                    objectName: "filmScene"
                    visible: !filmOrb.visible
                    opacity: director.working ? 0 : 1  // the orb's place, kept while the particles fall into it
                    anchors.horizontalCenter: parent.horizontalCenter
                    drawing: "projector"
                    size: 64
                    running: Films.busy
                    icon: "play"
                    tint: Theme.p.faint
                }
                Text {
                    id: canvasWords
                    objectName: "filmCanvasText"
                    visible: !video.visible
                    width: parent.width
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.Wrap
                    // shooting: the film's words, which stood over the scenes (Д10.9) - the scene, its step, the time
                    text: director.orbed && Films.statusText !== ""
                          ? Films.statusText.charAt(0).toUpperCase() + Films.statusText.slice(1)
                          : Films.hasScenes ? qsTr("Здесь появится снятая сцена, а потом и весь ролик")
                                          : qsTr("Опишите идею ролика и нажмите «Собрать сценарий» — режиссёр разложит его на сцены")
                    color: Theme.p.faint
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                }
            }
        }
        VideoControls {
            id: player
            objectName: "filmPlayer"
            prefix: "film"
            target: video
            note: Films.playNote
            x: 20
            width: parent.width - 40
            anchors.top: canvas.bottom
            anchors.topMargin: 8
            visible: video.visible
        }
        Flow {
            id: actions
            x: 20
            width: parent.width - 40
            anchors.top: player.visible ? player.bottom : canvas.bottom
            anchors.topMargin: 10
            spacing: Theme.gap.md
            visible: Films.hasScenes
            PlainButton {
                objectName: "filmShootAll"
                kind: Films.state === "filming" ? "danger" : "primary"
                iconName: Films.state === "filming" ? "stop" : "play"
                enabled: Films.state === "filming" || Films.canShoot
                text: Films.state === "filming" ? qsTr("Стоп") : Films.shootText
                onClicked: Films.state === "filming" ? Films.stop() : Films.shoot()
            }
            PlainButton {
                id: joinButton
                objectName: "filmJoin"
                // 53.6: a film with added sound is joined for minutes - its sound is made first; «Стоп» stops that;
                // (step О6, the hub's С8) a join with none stops too
                readonly property bool stops: Films.state === "joining"
                kind: stops ? "danger" : "plain"
                iconName: stops ? "stop" : "layers"
                enabled: stops || Films.canJoin
                text: stops ? qsTr("Стоп") : Films.joined ? qsTr("Собрать заново") : qsTr("Собрать ролик")
                onClicked: stops ? Films.stop() : Films.join()
            }
            PlainButton {
                objectName: "filmWhole"
                visible: Films.joined && Films.shownScene !== 0
                iconName: "play"
                text: qsTr("Весь ролик")
                onClicked: Films.show(0)
            }
            PlainButton {
                objectName: "filmSave"
                visible: Films.joined
                iconName: "download"
                text: qsTr("Сохранить как…")
                onClicked: saveDialog.open()
            }
            PlainButton {
                objectName: "filmImprove"  // 54.6: twice as large, 60 a second, slowed - a video of its own
                visible: Films.joined
                enabled: !Films.busy
                iconName: "sparkle"
                text: qsTr("Улучшить…")
                onClicked: {
                    Improve.openFilm()
                    improveSheet.open()
                }
            }
        }
        // 54.6: the film's video improved - each as the Studio's queue has it: how far, ✕; done - to the Studio.
        // («доделки» П13) four rows in sight, the rest scrolled to: many of them grew up over the video and the scenes
        Flickable {
            id: improvedList
            objectName: "filmImprovedList"
            x: 20
            width: parent.width - 40
            height: Math.min(improvedColumn.height, 4 * 28 + 3 * 6)
            anchors.top: actions.bottom
            anchors.topMargin: visible ? 10 : 0
            visible: improvedRows.count > 0
            contentHeight: improvedColumn.height
            interactive: contentHeight > height
            clip: interactive
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ThinScrollBar {}
            Column {
                id: improvedColumn
                // the scroll bar beside the rows' buttons, not over them
                width: improvedList.width - (improvedList.interactive ? 12 : 0)
                spacing: Theme.gap.sm
                Repeater {
                    id: improvedRows
                    model: Films.improvedModel
                    delegate: Item {
                        id: better
                        required property var row
                        objectName: "filmImproved_" + better.row.id
                        width: improvedColumn.width
                        height: 28
                        GlowFigure {  // being improved (Design.md, Д10.5): the figure before its words
                            objectName: "filmImprovedFigure_" + better.row.id
                            anchors.verticalCenter: parent.verticalCenter
                            width: 22
                            height: width
                            visible: better.row.going
                        }
                        Text {
                            objectName: "filmImprovedText_" + better.row.id
                            anchors.verticalCenter: parent.verticalCenter
                            x: better.row.going ? 28 : 0
                            width: parent.width - betterDo.width - 12 - x
                            elide: Text.ElideRight
                            text: better.row.what + " — " + better.row.state
                            color: better.row.failed ? Theme.p.error : Theme.p.text_soft
                            font.family: Theme.uiFont
                            font.pixelSize: Theme.font.sm
                        }
                        Rectangle {
                            visible: better.row.going
                            anchors.bottom: parent.bottom
                            width: parent.width - betterDo.width - 12
                            height: 2
                            radius: height / 2
                            color: Theme.p.hairline
                            Rectangle {
                                width: parent.width * better.row.percent / 100
                                height: parent.height
                                radius: height / 2
                                color: Theme.p.accent
                            }
                        }
                        Row {
                            id: betterDo
                            anchors.right: parent.right
                            anchors.verticalCenter: parent.verticalCenter
                            PlainButton {
                                objectName: "filmImprovedOpen_" + better.row.id
                                visible: better.row.done
                                iconName: "play"
                                text: qsTr("Открыть в «Студии»")
                                onClicked: Films.openImproved(better.row.id)
                            }
                            IconButton {
                                objectName: "filmImprovedCancel_" + better.row.id
                                visible: better.row.going
                                iconName: "close"
                                tip: qsTr("Отменить")
                                onClicked: Visual.cancelJob(better.row.id)
                            }
                        }
                    }
                }
            }
        }
    }
}
