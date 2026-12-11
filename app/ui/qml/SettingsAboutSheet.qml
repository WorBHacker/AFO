import QtQuick
import QtQuick.Controls.Basic

// Settings → «О программе»: the version, and AFO's own updates (10.4d) - the newest release on GitHub, downloaded on
// a click, installed after a question.
SettingsPage {
    id: sheet
    objectName: "settingsAbout"
    title: qsTr("О программе")
    iconName: "sparkle"
    navName: "settings_about"
    warn: Release.canDownload || Release.canInstall  // a newer AFO

    SettingCard {
        SettingRow {
            title: qsTr("AFO %1").arg(App.version)
            // a Mac: no word here - its chip's graphics draws by default, and what draws is said once, in «Вид →
            // Отрисовка» (Д8.3)
            hint: Qt.platform.os === "osx" ? "" : qsTr("Окно рисует процессор, видеопамять остаётся моделям")
        }
        SettingRow {
            below: true
            title: qsTr("Обновления")
            Column {
                width: parent.width
                spacing: Theme.gap.md
                Text {
                    objectName: "releaseText"
                    visible: text !== ""
                    width: parent.width
                    wrapMode: Text.Wrap
                    text: Release.text
                    color: Release.failed ? Theme.p.warn : Theme.p.text_soft
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.md
                }
                Text {
                    visible: text !== ""
                    width: parent.width
                    wrapMode: Text.Wrap
                    text: Release.note
                    color: Theme.p.muted
                    font.family: Theme.uiFont
                    font.pixelSize: Theme.font.sm
                }
                Flow {
                    width: parent.width
                    spacing: Theme.gap.md
                    // said while the hub asks GitHub, and off: one check at a time (the settings' audit, Н17)
                    PlainButton {
                        objectName: "releaseCheck"
                        visible: !Release.busy
                        enabled: !Release.checking
                        iconName: "refresh"
                        text: Release.checking ? qsTr("Проверяю…") : qsTr("Проверить обновления")
                        busy: Release.checking
                        onClicked: Release.check()
                    }
                    // the download is in the button itself (Д10.2): its word, its glow, the «×» that stops it
                    ProgressButton {
                        id: releaseDownload
                        objectName: "releaseDownload"
                        visible: Release.canDownload || Release.downloading || lingering
                        phase: Release.downloading ? "going" : Release.failed ? "failed" : "idle"
                        finished: Release.canInstall
                        percent: Release.downloading && Release.progress > 0 ? Release.progress * 100 : -1
                        iconName: "download"
                        word: qsTr("Скачать AFO %1").arg(Release.latest)
                        goingWord: qsTr("Скачивается AFO %1").arg(Release.latest)
                        cancelName: "releaseStop"
                        cancelTip: qsTr("Остановить загрузку")
                        onStarted: Release.download()
                        onRetried: Release.download()
                        onCancelled: Release.cancel()
                    }
                    PlainButton {
                        objectName: "releaseInstall"
                        visible: Release.canInstall && !releaseDownload.lingering
                        kind: "primary"
                        iconName: "sparkle"
                        text: qsTr("Установить и перезапустить…")
                        onClicked: Release.install()
                    }
                    PlainButton {
                        visible: Release.notesUrl !== ""
                        iconName: "external"
                        text: qsTr("Что нового")
                        onClicked: App.openLink(Release.notesUrl)
                    }
                }
            }
        }
        // off and switched off until the hub has said (the settings' audit, Н18: «вкл» shown with no hub)
        SettingRow {
            title: qsTr("Проверять обновления сами")
            hint: qsTr("Хаб смотрит раз в 12 часов, нет ли новой AFO")  // hub/release.py CHECK_EVERY_S
            OnOff {
                objectName: "releaseAuto"
                enabled: Release.known
                Accessible.name: qsTr("Проверять обновления сами")
                checked: Release.known && Release.auto
                onSwitched: (on) => Release.setAuto(on)
            }
        }
    }
}
