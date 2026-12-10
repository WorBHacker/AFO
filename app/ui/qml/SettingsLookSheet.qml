import QtQuick
import QtQuick.Controls.Basic

// Settings → «Вид» (Д2.3): the window's language (it opens again in it, 10.5), its theme, what draws it (Д6.4: it
// opens again too), how see-through its liquid glass is (Д13), its moves and its «уютные сценки» (Д5.3).
SettingsPage {
    id: sheet
    objectName: "settingsLook"
    title: qsTr("Вид")
    iconName: "sun"
    navName: "settings_look"

    SettingCard {
        // both words, whatever the window's language: whoever cannot read one finds the other (10.5)
        SettingRow {
            title: "Язык · Language"  // i18n: keep
            hint: qsTr("Окно откроется заново на выбранном языке")
            more: qsTr("Разговоры и агенты в хабе продолжат работу, пока окно открывается заново.")
            Segmented {
                objectName: "language"
                options: App.languages
                value: App.language
                onPicked: (id) => App.setLanguage(id)
            }
        }
        SettingRow {
            title: qsTr("Тема")
            Segmented {
                objectName: "theme"
                options: [
                    { id: "system", name: Qt.platform.os === "osx" ? qsTr("Как в системе", "macos") : qsTr("Как в системе") },
                    { id: "light", name: qsTr("Светлая") },
                    { id: "dark", name: qsTr("Тёмная") }
                ]
                value: Theme.mode
                onPicked: (id) => App.setTheme(id)
            }
        }
        // what draws the window (Design.md, Д6): chosen as it starts - another way, and it opens again
        SettingRow {
            title: qsTr("Отрисовка")
            hint: App.renderNow
            // a Mac's ways are «Авто», «Процессор», «Графика чипа» (Д8.3): no screens to look at, no card
            more: Qt.platform.os === "osx" ? qsTr("«Авто» — графика чипа (Metal), а без Metal — процессор. Память у Mac одна: окно на графике моделям не мешает. Окно откроется заново; разговоры и агенты в хабе продолжат работу.")
                                             : qsTr("«Авто» — встроенная графика, если экраны подключены к ней (ноутбук), иначе процессор: видеокарта остаётся моделям. «Видеокарта» прокручивает плавнее, но держит в её памяти около 60–100 МБ. Окно откроется заново; разговоры и агенты в хабе продолжат работу.")
            below: true
            Segmented {
                objectName: "render"
                options: App.renderOptions
                value: App.renderWord
                onPicked: (id) => App.setRender(id)
            }
        }
        // liquid glass's see-through (Design.md, Д13): at once; where words lie on the glass it is as dense as they need
        // whatever the share. Drawn by the processor there is no live glass: the slider rests and says so
        SettingRow {
            title: qsTr("Прозрачность стекла")
            hintName: "glassHint"
            hint: Theme.effects ? qsTr("%1 % — сквозь меню, окна и поле ввода видно то, что под ними").arg(Theme.glass)
                                : qsTr("Только когда окно рисует видеокарта")
            more: qsTr("Стекло меню, окон и поля ввода живое, когда окно рисует видеокарта («Отрисовка → Видеокарта»). За словами и значками оно само становится плотнее — ровно настолько, чтобы их было легко прочитать над любой картинкой.")
            Slider {
                id: glassShare
                objectName: "glass"
                enabled: Theme.effects
                opacity: enabled ? 1 : 0.45
                implicitWidth: 200
                implicitHeight: 28
                from: Theme.glassBounds.from
                to: Theme.glassBounds.to
                stepSize: Theme.glassBounds.step
                snapMode: Slider.SnapAlways
                value: Theme.glass
                onMoved: App.setGlass(Math.round(value))
                Accessible.name: qsTr("Прозрачность стекла")
                background: Item {
                    x: glassShare.leftPadding
                    y: glassShare.topPadding + (glassShare.availableHeight - height) / 2
                    width: glassShare.availableWidth
                    height: 4
                    Rectangle {
                        anchors.fill: parent
                        radius: height / 2
                        color: Theme.p.hairline_strong
                    }
                    Rectangle {
                        width: glassShare.visualPosition * parent.width
                        height: parent.height
                        radius: height / 2
                        color: Theme.p.accent_fill
                    }
                }
                handle: Rectangle {
                    x: glassShare.leftPadding + glassShare.visualPosition * (glassShare.availableWidth - width)
                    y: glassShare.topPadding + (glassShare.availableHeight - height) / 2
                    width: glassShare.pressed || glassShare.hovered ? 16 : 14
                    height: width
                    radius: width / 2
                    color: Theme.dark ? Theme.p.text_soft : Theme.p.segment_on
                    border.color: Theme.p.hairline_strong
                    Behavior on width { NumberAnimation { duration: Theme.move.fast } }
                }
            }
        }
        // less motion (Д1.5) by the person's word: at once, the window is not opened again
        SettingRow {
            title: qsTr("Движение")
            hint: qsTr("Плавные переходы меню и окон")
            more: Qt.platform.os === "osx" ? qsTr("«Как в системе» — как в macOS: «Универсальный доступ → Дисплей → Уменьшить движение».")
                                             : qsTr("«Как в системе» — как в Windows: «Специальные возможности → Визуальные эффекты → Анимация в Windows».")
            Segmented {
                objectName: "motion"
                options: [
                    { id: "system", name: qsTr("Как в системе") },
                    { id: "on", name: qsTr("Есть") },
                    { id: "off", name: qsTr("Нет") }
                ]
                value: Theme.motion
                onPicked: (id) => App.setMotion(id)
            }
        }
        // «уютные сценки» (Д5.3): small drawings of what AFO does; off - the plain marks, at once
        SettingRow {
            title: qsTr("Уютные сценки")
            hint: qsTr("Чашка чая, пока модель отвечает, банка, которая наполняется при скачивании")
            more: qsTr("Маленькие рисунки того, что делает AFO: в капсуле наверху, у «Думает…», на холсте Студии. Выключены — на их местах простые значки. При меньшем движении сценки стоят.")
            OnOff {
                objectName: "scenes"
                Accessible.name: qsTr("Уютные сценки")
                checked: Scenes.shown
                onSwitched: (on) => App.setScenes(on)
            }
        }
    }
}
