import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// «Улучшить ролик» (54.6): a video of the Studio's or a film's joined one - twice as large (fast or with details)
// and/or 60 frames a second or slowed; (56) only the object clicked on a frame of it, the rest dark; (58) the object
// clicked or the background drawn anew by the words, or the edges drawn to another format - «Быстрее» or
// «Тщательнее», the person's choice, with what each costs; (57) «Губы» - the mouth of the face made to say the
// video's own sound or a voice's file; (59) «Перерисовать всё» - the whole video by its depth and the words, no
// frame to click; «Камера» - the video filmed anew by another camera's move. What it takes -
// the parts - is fetched here, each by a click; «Улучшить» sends it to the Studio's queue, where it goes on as a
// video does. `prefix` names its parts: one sheet in the Studio, one in «Режиссёр». Taller than the window - it
// scrolls.
Popup {
    id: sheet
    property string prefix: "improve"

    parent: Overlay.overlay
    anchors.centerIn: parent
    width: Math.min(Theme.window.normal, parent ? parent.width - 40 : 560)  // the usual window (Д3.4)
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

    component Label: Text {
        color: Theme.p.muted
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.sm
        font.weight: Font.DemiBold
    }
    component Note: Text {
        width: sheet.availableWidth
        wrapMode: Text.Wrap
        color: Theme.p.faint
        font.family: Theme.uiFont
        font.pixelSize: Theme.font.sm
        lineHeight: 1.25
    }

    contentItem: Flickable {
        implicitHeight: body.height
        contentHeight: body.height
        interactive: contentHeight > height
        clip: interactive
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ThinScrollBar {}

        Column {
            id: body
            width: parent.width
            spacing: Theme.gap.lg
            Text {
                text: qsTr("Улучшить ролик")
                color: Theme.p.text
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.xl
                font.weight: Font.DemiBold
            }
            Text {
                objectName: sheet.prefix + "Title"
                width: sheet.availableWidth
                elide: Text.ElideRight
                text: Improve.title
                color: Theme.p.text_soft
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.sm
            }
            Label { text: qsTr("Размер") }
            Segmented {
                objectName: sheet.prefix + "Size"
                options: Improve.sizes
                value: Improve.size
                onPicked: (id) => Improve.setSize(id)
            }
            Label { text: qsTr("Движение") }
            Segmented {
                objectName: sheet.prefix + "Motion"
                options: Improve.motions
                value: Improve.motion
                onPicked: (id) => Improve.setMotion(id)
            }
            // (63.3а) a slowed video: without its sound, or the sound stretched with it
            Label {
                visible: Improve.slowed
                text: qsTr("Звук замедленного ролика")
            }
            Segmented {
                objectName: sheet.prefix + "SlowSound"
                visible: Improve.slowed
                options: Improve.slowSounds
                value: Improve.slowSound
                onPicked: (id) => Improve.setSlowSound(id)
            }
            // (57) the mouth to a voice: the video's own sound, or a file of this computer
            Label { text: qsTr("Губы") }
            Segmented {
                objectName: sheet.prefix + "Lips"
                options: Improve.lipsChoices
                value: Improve.lips
                // a voice chosen before stays («Другой файл…» changes it): the dialog only when there is none
                onPicked: (id) => id === "file" && !Improve.hasVoice ? voiceDialog.open() : Improve.setLips(id)
            }
            Row {
                visible: Improve.voiceName !== ""
                spacing: Theme.gap.md
                Text {
                    objectName: sheet.prefix + "VoiceName"
                    anchors.verticalCenter: parent.verticalCenter
                    width: Math.min(implicitWidth, sheet.availableWidth - otherVoice.width - 8)
                    elide: Text.ElideMiddle
                    text: qsTr("Голос: %1").arg(Improve.voiceName)
                    color: Theme.p.text_soft
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                }
                PlainButton {
                    id: otherVoice
                    objectName: sheet.prefix + "OtherVoice"
                    text: qsTr("Другой файл…")
                    onClicked: voiceDialog.open()
                }
            }
            FileDialog {
                id: voiceDialog
                title: qsTr("Файл с голосом")
                fileMode: FileDialog.OpenFile
                nameFilters: [qsTr("Звук (*.mp3 *.wav *.m4a *.aac *.flac *.ogg *.opus)")]
                onAccepted: Improve.chooseVoice(selectedFile.toString())
            }
            // (59) the video filmed anew by another camera's move - a video of the Studio's: a film has cuts
            Label {
                visible: Improve.canCamera
                text: qsTr("Камера")
            }
            Segmented {
                objectName: sheet.prefix + "Camera"
                visible: Improve.canCamera
                width: sheet.availableWidth  // ten moves: in rows
                options: Improve.cameras
                value: Improve.camera
                onPicked: (id) => Improve.setCamera(id)
            }
            // (63.3з) how far of its way the move goes: the less the camera moves, the less is made up
            Label {
                visible: Improve.camera !== ""
                text: qsTr("Насколько")
            }
            Segmented {
                objectName: sheet.prefix + "CameraAmount"
                visible: Improve.camera !== ""
                options: Improve.cameraAmounts
                value: Improve.cameraAmount
                onPicked: (id) => Improve.setCameraAmount(id)
            }
            Note {
                objectName: sheet.prefix + "CameraAmountNote"
                visible: Improve.camera !== ""
                text: qsTr("Сколько своего пути пройдёт камера за весь ролик. Чем меньше движение, тем меньше придётся дорисовывать того, чего не было в кадре.")
            }
            Label { text: qsTr("Предмет") }
            Segmented {
                objectName: sheet.prefix + "Subject"
                width: sheet.availableWidth  // (59) five of them: the last goes to a second row
                options: Improve.subjects
                value: Improve.subject
                onPicked: (id) => Improve.setSubject(id)
            }
            // (56) the frame the object is clicked on: its point marked; another moment of the video by the slider
            Rectangle {
                objectName: sheet.prefix + "Pick"
                visible: Improve.clicks
                width: sheet.availableWidth
                height: 180
                radius: Theme.radius.md
                color: Theme.p.code_bg
                border.color: Theme.p.hairline
                Image {
                    id: shot
                    objectName: sheet.prefix + "Frame"
                    anchors.fill: parent
                    anchors.margins: 1
                    fillMode: Image.PreserveAspectFit
                    source: Improve.frame
                    cache: false
                }
                MouseArea {
                    id: clickable
                    objectName: sheet.prefix + "FrameClick"
                    x: shot.x + (shot.width - shot.paintedWidth) / 2
                    y: shot.y + (shot.height - shot.paintedHeight) / 2
                    width: shot.paintedWidth
                    height: shot.paintedHeight
                    enabled: shot.status === Image.Ready
                    cursorShape: Qt.CrossCursor
                    onClicked: (mouse) => Improve.pick(mouse.x / width, mouse.y / height)
                }
                Rectangle {
                    objectName: sheet.prefix + "Dot"
                    visible: Improve.picked && shot.status === Image.Ready
                    x: clickable.x + Improve.pointX * clickable.width - width / 2
                    y: clickable.y + Improve.pointY * clickable.height - height / 2
                    width: 14
                    height: 14
                    radius: height / 2
                    color: Theme.p.accent
                    border.color: "white"
                    border.width: 2
                }
                Repeater {  // (63.3в) the further clicks: what is added - as the first one; what is taken away - red
                    model: Improve.clicks ? Improve.morePoints : []
                    delegate: Rectangle {
                        id: mark
                        required property var modelData
                        required property int index
                        objectName: sheet.prefix + "MoreDot_" + mark.index
                        visible: shot.status === Image.Ready
                        x: clickable.x + mark.modelData.x * clickable.width - width / 2
                        y: clickable.y + mark.modelData.y * clickable.height - height / 2
                        width: 12
                        height: 12
                        radius: height / 2
                        color: mark.modelData.keep ? Theme.p.accent : Theme.p.error
                        border.color: "white"
                        border.width: 2
                    }
                }
                Text {
                    objectName: sheet.prefix + "FrameNote"
                    anchors.centerIn: parent
                    width: parent.width - 24
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.Wrap
                    visible: text !== ""
                    text: Improve.frameNote
                    leftPadding: frameDots.room
                    WaitDots { id: frameDots }
                    color: Theme.p.text_soft
                    style: Text.Outline
                    styleColor: Theme.p.code_bg
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                }
            }
            GlassSlider {
                id: moment
                objectName: sheet.prefix + "Moment"
                visible: Improve.clicks
                width: sheet.availableWidth
                from: 0
                to: 1
                // (problem 335) where the person moved it, kept until Improve has it: the bound value read again in
                // between - any change of the sheet's, the outline of a click coming back - set the knob back, and
                // the frame was asked of the old moment (it was not asked at all: the same moment)
                property real wanted: -1
                value: wanted >= 0 ? wanted : Improve.moment
                onMoved: { wanted = value; settle.restart() }
                Timer {  // the frame asked once the slider stops, not at each step of its way
                    id: settle
                    interval: 250
                    onTriggered: { Improve.setMoment(moment.wanted); moment.wanted = -1 }
                }
            }
            // (63.3в) once something is picked: what the next click on the frame does
            Label {
                visible: Improve.clicks && Improve.picked
                text: qsTr("Следующий щелчок")
            }
            Segmented {
                objectName: sheet.prefix + "ClickMode"
                visible: Improve.clicks && Improve.picked
                options: Improve.clickModes
                value: Improve.clickMode
                onPicked: (id) => Improve.setClickMode(id)
            }
            Note {
                objectName: sheet.prefix + "PickHint"
                visible: Improve.clicks
                text: Improve.pickHint
            }
            Note {  // (63.3б) what the click picks, shown on the frame before the video is made
                objectName: sheet.prefix + "OutlineNote"
                // (problem 335) its room kept from the first: it came in when the hub's look at the click did -
                // seconds after the click - and everything under it, «Улучшить» too, went a line down under the mouse
                visible: Improve.clicks
                opacity: Improve.outlined ? 1 : 0
                text: qsTr("Светлым на кадре осталось то, что выделится на всём ролике. Не то — щёлкните по-другому.")
            }
            // (63.3е) «Перерисовать всё»: what it draws by - the depth of a frame from the video's middle, shown
            // before the video is made
            Rectangle {
                objectName: sheet.prefix + "Depth"
                visible: Improve.depthFrame !== "" || Improve.depthNote !== ""
                width: sheet.availableWidth
                height: 180
                radius: Theme.radius.md
                color: Theme.p.code_bg
                border.color: Theme.p.hairline
                Image {
                    objectName: sheet.prefix + "DepthFrame"
                    anchors.fill: parent
                    anchors.margins: 1
                    fillMode: Image.PreserveAspectFit
                    source: Improve.depthFrame
                    cache: false
                }
                Text {
                    objectName: sheet.prefix + "DepthNote"
                    anchors.centerIn: parent
                    width: parent.width - 24
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.Wrap
                    visible: text !== ""
                    text: Improve.depthNote
                    color: Theme.p.text_soft
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                }
            }
            Note {
                objectName: sheet.prefix + "DepthHint"
                visible: Improve.depthFrame !== ""
                text: qsTr("Так модель видит кадр из середины ролика: светлое — близко, тёмное — далеко. По этим очертаниям она и нарисует новый ролик.")
            }
            // (58) the edges drawn to another format - for the whole frame only
            Label {
                visible: Improve.subject === ""
                text: qsTr("Формат")
            }
            Segmented {
                objectName: sheet.prefix + "Format"
                visible: Improve.subject === ""
                options: Improve.formats
                value: Improve.format
                onPicked: (id) => Improve.setFormat(id)
            }
            // (58) what VACE draws, and how fast - the person's choice
            Field {
                objectName: sheet.prefix + "Words"
                visible: Improve.drawing
                width: sheet.availableWidth
                maximumLength: 500
                placeholderText: Improve.wordsHint
                text: Improve.words
                onTextEdited: Improve.setWords(text)
            }
            Note {  // (63.3е) what the words of «Перерисовать всё» can do, and what they cannot
                objectName: sheet.prefix + "MotionHint"
                visible: Improve.subject === "motion"
                text: qsTr("Опишите, чем станет то, что уже есть в кадре: рука, чайник, кружка… Модель рисует по очертаниям — чего в кадре нет, того в новом ролике не появится.")
            }
            // (63.3г) «Заменить предмет»: a sample picture of what it becomes - beside the words
            Flow {
                visible: Improve.subject === "object"
                width: sheet.availableWidth
                spacing: Theme.gap.md
                Text {
                    objectName: sheet.prefix + "SampleName"
                    visible: Improve.sampleName !== ""
                    height: sampleChoose.height
                    verticalAlignment: Text.AlignVCenter
                    width: Math.min(implicitWidth, sheet.availableWidth)
                    elide: Text.ElideMiddle
                    text: qsTr("Образец: %1").arg(Improve.sampleName)
                    color: Theme.p.text_soft
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                }
                PlainButton {
                    id: sampleChoose
                    objectName: sheet.prefix + "Sample"
                    iconName: "image"
                    text: Improve.sampleName === "" ? qsTr("Фото-образец…") : qsTr("Другое фото…")
                    onClicked: sampleDialog.open()
                }
                PlainButton {
                    objectName: sheet.prefix + "FilmPhoto"
                    visible: Improve.hasFilmPhoto && Improve.sampleName === ""
                    text: qsTr("Фото товара фильма")
                    onClicked: Improve.useFilmPhoto()
                }
                PlainButton {
                    objectName: sheet.prefix + "NoSample"
                    visible: Improve.sampleName !== ""
                    text: qsTr("Без образца")
                    onClicked: Improve.clearSample()
                }
            }
            FileDialog {
                id: sampleDialog
                title: qsTr("Фото-образец")
                fileMode: FileDialog.OpenFile
                nameFilters: [qsTr("Картинки (*.png *.jpg *.jpeg *.webp)")]
                onAccepted: Improve.chooseSample(selectedFile.toString())
            }
            Label {
                visible: Improve.drawing
                text: qsTr("Скорость")
            }
            Segmented {
                objectName: sheet.prefix + "Speed"
                visible: Improve.drawing
                options: Improve.speeds
                value: Improve.speed
                onPicked: (id) => Improve.setSpeed(id)
            }
            Note {
                objectName: sheet.prefix + "SpeedNote"
                visible: Improve.drawing
                text: Improve.speedNote
            }
            Note {
                objectName: sheet.prefix + "Note"
                text: Improve.note
            }
            Label { text: qsTr("Что для этого нужно") }
            Row {  // (step О6) the parts that did not come: why, and «Повторить»
                visible: Improve.loadError !== ""
                width: sheet.availableWidth
                spacing: Theme.gap.md
                Text {
                    objectName: sheet.prefix + "LoadError"
                    width: parent.width - partsRetry.width - 8
                    anchors.verticalCenter: parent.verticalCenter
                    wrapMode: Text.Wrap
                    text: Improve.loadError
                    color: Theme.p.error
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                }
                PlainButton {
                    id: partsRetry
                    objectName: sheet.prefix + "Retry"
                    iconName: "refresh"
                    text: qsTr("Повторить")
                    onClicked: Improve.load_parts()
                }
            }
            Repeater {
                model: Improve.parts
                delegate: Item {
                    id: part
                    required property var modelData
                    objectName: sheet.prefix + "Part_" + part.modelData.id
                    width: sheet.availableWidth
                    height: 38
                    Column {
                        anchors.verticalCenter: parent.verticalCenter
                        width: parent.width - partDo.width - 12
                        spacing: Theme.gap.xxs
                        Text {
                            width: parent.width
                            elide: Text.ElideRight
                            text: part.modelData.name + " — " + part.modelData.about
                            color: part.modelData.needed ? Theme.p.text : Theme.p.text_soft
                            font.family: Theme.uiFont
                            font.pixelSize: Theme.font.sm
                            font.weight: part.modelData.needed ? Font.DemiBold : Font.Normal
                        }
                        Text {
                            objectName: sheet.prefix + "PartNote_" + part.modelData.id
                            width: parent.width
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
                            objectName: sheet.prefix + "Get_" + part.modelData.id
                            visible: part.modelData.state === "missing"
                            iconName: "download"
                            text: part.modelData.getText
                            onClicked: Improve.getPart(part.modelData.id)
                        }
                        PlainButton {
                            objectName: sheet.prefix + "Stop_" + part.modelData.id
                            visible: part.modelData.state === "loading"
                            kind: "danger"
                            iconName: "stop"
                            text: qsTr("Стоп")
                            onClicked: Improve.stopPart(part.modelData.id)
                        }
                        IconButton {
                            objectName: sheet.prefix + "Remove_" + part.modelData.id
                            visible: part.modelData.state === "ready"
                            iconName: "trash"
                            tip: qsTr("Удалить с диска")
                            onClicked: Improve.removePart(part.modelData.id)
                        }
                    }
                }
            }
            Note {
                text: qsTr("Программы улучшения работают на этом компьютере, ролик в облако не уходит. Каждая скачивается один раз.")
            }
            Text {
                objectName: sheet.prefix + "Need"
                width: sheet.availableWidth
                visible: text !== ""
                wrapMode: Text.Wrap
                text: Improve.need
                color: Theme.p.text_soft
                font.family: Theme.uiFont
                font.pixelSize: Theme.font.sm
            }
            Row {
                anchors.right: parent.right
                spacing: Theme.gap.md
                PlainButton {
                    objectName: sheet.prefix + "Cancel"
                    text: qsTr("Отмена")
                    onClicked: sheet.close()
                }
                PlainButton {
                    objectName: sheet.prefix + "Go"
                    kind: "primary"
                    iconName: "sparkle"
                    enabled: Improve.canStart
                    text: qsTr("Улучшить")
                    onClicked: {
                        Improve.start()
                        sheet.close()
                    }
                }
            }
        }
    }
}
