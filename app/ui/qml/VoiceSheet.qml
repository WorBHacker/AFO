import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// (88.3) «Свой голос» (app/ui/own_voices_view.py): the text to read aloud, a recording from the microphone or a file,
// listened to, a name, the tick of consent - and the voice is chosen beside the built-in ones; the own voices below,
// each to listen to and to delete.
WindowSheet {
    id: sheet
    objectName: "voiceSheet"
    title: qsTr("Свой голос")
    iconName: "sound"
    onAboutToShow: OwnVoices.load()

    Connections {
        target: OwnVoices
        function onSaved() { voiceName.text = ""; consentTick.checked = false }
    }

    SettingCard {
        objectName: "voiceNew"
        title: qsTr("Новый голос")
        SettingRow {
            below: true
            hint: qsTr("Прочитайте этот текст")
            more: qsTr("Нужно 10–20 секунд речи, тихая комната, микрофон близко. Голос будет похож, но не неотличим: акцент и тембр зависят от модели. Свои голоса остаются на этом компьютере — в перенос настроек и пакеты не попадают.")
            Column {
                width: parent.width
                spacing: Theme.gap.sm
                Text {
                    width: parent.width
                    wrapMode: Text.Wrap
                    text: OwnVoices.readText
                    color: Theme.p.text
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.lg
                }
                Flow {
                    width: parent.width
                    spacing: Theme.gap.sm
                    PlainButton {
                        objectName: "voiceRecord"
                        iconName: OwnVoices.recordingNow ? "stop" : "mic"  // it records: the microphone's (Д16.5)
                        text: OwnVoices.recordingNow ? qsTr("Стоп") : qsTr("Записать")
                        onClicked: OwnVoices.recordingNow ? OwnVoices.stopRecording() : OwnVoices.record()
                    }
                    PlainButton {
                        objectName: "voiceFile"
                        iconName: "file"
                        text: qsTr("Из файла…")
                        onClicked: recordingDialog.open()
                    }
                }
                AudioPlayer {
                    visible: OwnVoices.recording !== ""
                    source: OwnVoices.recording
                }
                Field {
                    id: voiceName
                    objectName: "voiceName"
                    width: Math.min(parent.width, 280)
                    placeholderText: qsTr("Имя голоса")
                }
                Text {  // the consent's words whole: a tick's name is cut with «…» past its room
                    width: parent.width
                    wrapMode: Text.Wrap
                    text: OwnVoices.consent
                    color: Theme.p.text
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                }
                Tick {
                    id: consentTick
                    objectName: "voiceConsent"
                    text: qsTr("Подтверждаю")
                    onSwitched: (on) => checked = on
                }
                Text {
                    visible: OwnVoices.error !== ""
                    width: parent.width
                    wrapMode: Text.Wrap
                    text: OwnVoices.error
                    color: Theme.p.error
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                }
                PlainButton {
                    objectName: "voiceSave"
                    kind: "primary"
                    text: qsTr("Сохранить голос")
                    enabled: OwnVoices.recording !== "" && consentTick.checked && voiceName.text.trim() !== ""
                             && !OwnVoices.busy
                    onClicked: OwnVoices.save(voiceName.text, consentTick.checked)
                }
            }
        }
    }

    SettingCard {
        objectName: "voiceList"
        title: qsTr("Свои голоса")
        visible: OwnVoices.voices.length > 0
        Repeater {
            model: OwnVoices.voices
            delegate: Row {
                required property var modelData
                x: 16
                spacing: Theme.gap.md
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: modelData.name
                    color: Theme.p.text
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                }
                AudioPlayer { source: modelData.clipUrl }
                PlainButton { text: qsTr("Удалить"); onClicked: OwnVoices.remove(modelData.id) }
            }
        }
    }

    FileDialog {
        id: recordingDialog
        title: qsTr("Запись голоса")
        nameFilters: [qsTr("Звук (*.wav *.mp3 *.m4a *.ogg *.opus *.flac)")]
        onAccepted: OwnVoices.chooseFile(selectedFile.toString())
    }
}
