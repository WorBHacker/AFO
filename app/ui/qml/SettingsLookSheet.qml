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
        // whatever the share. The side panel over the desktop too (Д15.1): its main words read at every share. Drawn
        // by the processor there is no live glass: the slider rests and says so
        SettingRow {
            title: qsTr("Прозрачность стекла")
            hintName: "glassHint"
            hint: Theme.effects ? qsTr("%1 % — сквозь стекло видно то, что под ним").arg(Theme.glass)
                                : Qt.platform.os === "osx" ? qsTr("Только когда окно рисует графика чипа")
                                                               : qsTr("Только когда окно рисует видеокарта")
            // a Mac has no card and no Windows 11 under its panel (Д8.3, Д15.11)
            more: Qt.platform.os === "osx" ? qsTr("Стекло панели, меню, окон и поля ввода живое, когда окно рисует графика чипа («Отрисовка → Авто» или «Графика чипа»). Основной текст читается при любой прозрачности.")
                                             : qsTr("Стекло панели, меню, окон и поля ввода живое, когда окно рисует видеокарта («Отрисовка → Видеокарта»). Сквозь левую панель в Windows 11 виден рабочий стол. Основной текст читается при любой прозрачности.")
            GlassSlider {
                objectName: "glass"
                enabled: Theme.effects
                implicitWidth: 200
                from: Theme.glassBounds.from
                to: Theme.glassBounds.to
                stepSize: Theme.glassBounds.step
                snapMode: Slider.SnapAlways
                value: Theme.glass
                onMoved: App.setGlass(Math.round(value))
                Accessible.name: qsTr("Прозрачность стекла")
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
