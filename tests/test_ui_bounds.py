"""Long words do not break the window (stage 37): a name from the data wraps or ends in «…» inside what holds it."""

import math
import re
import sys
from pathlib import Path

import pytest
from PySide6.QtCore import QMetaObject, QObject, QRectF
from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest

from app.palette import DARK, LIGHT
from common.paths import data_paths
from tests import test_ui as T
from tests.test_ui import FakeClient, item_named, opened, qapp, wait_until  # noqa: F401 - the qapp fixture

LONG = "Автономный агент: открой телеграм и жди ответа от чатов в папке личные " * 3


@pytest.fixture
def quick(qapp):  # noqa: F811
    from app.ui.main import QuickApp

    window = QuickApp(qapp, data_paths().ensure(), connect=False)
    window.controller.attach(FakeClient(), start_events=False)
    wait_until(lambda: not window.controller.bg.busy)
    yield window
    window.close()


def box(item):
    return item.mapRectToScene(QRectF(0, 0, item.width(), item.height()))


def ink(text):
    """Where a Text really paints: its own width, or further when the words do not fit in it."""
    found = box(text)
    found.setWidth(max(found.width(), text.property("paintedWidth")))
    return found


def texts_in(item):
    found = []
    for child in item.childItems():
        if child.isVisible() and child.metaObject().className().startswith("QQuickText"):
            found.append(child)
        found += texts_in(child)
    return found


def open_popup(quick, popup):
    QMetaObject.invokeMethod(popup, "open")
    wait_until(lambda: popup.property("opened"))
    quick.window.grabWindow()


BUTTONS = """import QtQuick
Rectangle {
    width: 760
    height: 72
    color: Theme.p.window
    Row {
        x: 16
        y: 20
        spacing: 16
        PlainButton { objectName: "plain"; text: "Отмена" }
        PlainButton { objectName: "main"; kind: "primary"; text: "Готово" }
        PlainButton { objectName: "quiet"; kind: "quiet"; text: "Подробнее" }
        Chip { objectName: "chip"; text: "Модель" }
        IconButton { objectName: "icon"; iconName: "close" }
        Segmented { options: [{ id: "a", name: "Один" }, { id: "b", name: "Другой" }]; value: "a" }
        ProgressButton { objectName: "work"; kind: "plain"; word: "Скачать"; goingWord: "Скачивается" }
    }
}
"""


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_buttons_are_lit_glass_lighter_at_the_top_than_at_the_bottom(quick, theme):
    """Design.md, Д15.3 (the user's word, 2026-12-10: «все кнопки тоже должен быть из стекла»): a button is a lit glass
    shape - its fill lighter at the top than at the bottom: the ordinary one and the input's chip (see-through over
    what they lie on), the main one (lavender glass), a row of choices' chosen plate, the button with its work
    inside. A quiet one and a mark alone are words and marks at rest - glass only under the mouse, lit evenly. Drawn
    by the processor, as the user's «Авто»: no shader in it. On the old code every fill is one colour, top to bottom."""
    from PySide6.QtCore import QPoint, QUrl
    from PySide6.QtQml import QQmlComponent

    quick.theme.setMode(theme)
    component = QQmlComponent(quick.engine)
    component.setData(BUTTONS.encode(), QUrl.fromLocalFile(str(Path(T.__file__).parent.parent / "app/ui/qml/_.qml")))
    stand = component.create(quick.engine.rootContext())
    assert stand is not None, component.errorString()
    stand.setParentItem(quick.window.contentItem())
    stand.setZ(1000)
    stand.setX(320)
    stand.setY(420)  # under the question about a new program, which stands at the window's top
    QTest.mouseMove(quick.window, QPoint(5, 5))  # off every button
    QGuiApplication.processEvents()

    def ends(item, inset=18, down=3):
        """The fill's lightness near its top and near its bottom, left of its words - past its rounded end: a button
        is a capsule (Д15.7)."""
        shot = quick.window.grabWindow()
        rect = box(item)
        x = round(rect.left() + inset)
        return (shot.pixelColor(x, round(rect.top() + down)).lightness(),
                shot.pixelColor(x, round(rect.bottom() - down)).lightness())  # fmt: skip

    around = quick.window.grabWindow().pixelColor(round(box(stand).left() + 4), round(box(stand).top() + 4)).lightness()
    for name in ("plain", "main", "chip", "work"):
        top, bottom = ends(stand.findChild(QObject, name))
        assert top - bottom >= 2, (name, top, bottom)

    def drawn(item):
        yield item
        for child in item.childItems():
            yield from drawn(child)

    plate = next(i for i in drawn(stand) if i.objectName() == "segmentPlate" and i.property("plate"))
    top, bottom = ends(plate, inset=16)
    assert top - bottom >= 2, ("the chosen plate", top, bottom)
    for name in ("quiet", "icon"):  # at rest - nothing of their own
        assert ends(stand.findChild(QObject, name), inset=3) == (around, around), name
    icon = stand.findChild(QObject, "icon")
    QTest.mouseMove(quick.window, box(icon).center().toPoint())
    wait_until(lambda: icon.property("hovered"))
    top, bottom = ends(icon, inset=3, down=11)  # beside the mark, clear of the rounded corners
    glass = icon.property("background")  # one colour top to bottom; the rim's light is from the upper left (Д15.8)
    assert glass.property("fill") == glass.property("low") and glass.property("fill").alpha() > 0
    assert top >= bottom and top != around, ("a mark under the mouse: glass", top, bottom, around)
    assert quick.warnings == []
    stand.setParentItem(None)
    stand.deleteLater()


def test_the_processor_lights_a_beads_rim_with_a_picture_of_the_shaders_light(quick):
    """The user, 2026-12-10: «В режиме «Процессор» света на кнопках и плавного ухода нет» (Design.md, Д15.8). Drawn by
    the processor a bead of glass has the light on its rim too - a picture of what the shader adds where graphics
    draw (ground.py's bead_light), laid over the button's two colours: its top edge is far brighter than its body and
    brighter than its bottom edge; under the mouse the rim is brighter still. A wide button stretches the picture's
    middle column - one picture for every width of a height. On the old code a button is two colours and a hairline."""
    from PySide6.QtCore import QPoint, QUrl
    from PySide6.QtQml import QQmlComponent, QQmlProperty

    from app.ui import ground

    quick.theme.setMode("dark")
    component = QQmlComponent(quick.engine)
    component.setData(BUTTONS.encode(), QUrl.fromLocalFile(str(Path(T.__file__).parent.parent / "app/ui/qml/_.qml")))
    stand = component.create(quick.engine.rootContext())
    assert stand is not None, component.errorString()
    stand.setParentItem(quick.window.contentItem())
    stand.setZ(1000)
    stand.setX(320)
    stand.setY(420)
    QTest.mouseMove(quick.window, QPoint(5, 5))  # off every button
    QGuiApplication.processEvents()
    plain = stand.findChild(QObject, "plain")

    def rim():
        shot = quick.window.grabWindow()
        rect = box(plain)
        x = round(rect.left()) + 18  # where its straight edges begin, past its rounded end; its word is lower
        top = max(shot.pixelColor(x, round(rect.top()) + dy).lightness() for dy in (0, 1))
        bottom = max(shot.pixelColor(x, round(rect.bottom()) - dy).lightness() for dy in (1, 2))
        return top, shot.pixelColor(x, round(rect.top()) + 6).lightness(), bottom

    wait_until(lambda: rim()[0] > rim()[1] + 40)  # the picture comes a moment after the button
    top, body, bottom = rim()
    assert top >= body + 40 and bottom >= body + 10 and top >= bottom + 15, (top, body, bottom)
    light = item_named(plain, "beadLight")
    assert light is not None and "image://ground/bead/" in light.property("source").toString()
    assert QQmlProperty(light, "border.left").read() > 0, "a wide bead stretches the picture's middle"
    QTest.mouseMove(quick.window, box(plain).center().toPoint())
    wait_until(lambda: plain.property("hovered"))
    wait_until(lambda: rim()[0] > top)
    # the picture is the shader's arithmetic: clear in the middle, lit at the top of its rim, less at the bottom
    made = ground.bead_light(35, 32, 16, False, 50, "ffffff")
    assert made.pixelColor(17, 16).alpha() == 0 and made.pixelColor(17, 0).alpha() > made.pixelColor(17, 31).alpha() > 0
    assert made.pixelColor(0, 0).alpha() == 0, "outside the rounded corner - nothing"
    assert quick.warnings == []
    stand.setParentItem(None)
    stand.deleteLater()


SCROLLED = """import QtQuick
Flickable {
    id: rows
    width: 120
    height: 200
    contentHeight: 800
    clip: true
    Rectangle { width: 120; height: 800; color: "#ffffff" }
    EdgeShade { parent: rows; scrolled: rows; tone: "#000000" }
}
"""


def test_what_scrolls_goes_out_softly_where_the_processor_draws_too(quick):
    """The user, 2026-12-10: «В режиме «Процессор» … плавного ухода нет» (Д15.8). The processor has no layers'
    shaders, so the ground's colour is laid over the edge of what scrolls (EdgeShade.qml): a white list of 800 points
    in a room of 200 over black - at its start its top is whole and its bottom goes out; scrolled on, both go out;
    at its end its bottom is whole. And every area that fades where graphics draw (EdgeFade) has the processor's edge
    too - the conversation and the code among them. On the old code the processor cuts them all straight."""
    from PySide6.QtCore import QUrl
    from PySide6.QtQml import QQmlComponent

    qml = Path(T.__file__).parent.parent / "app/ui/qml"
    component = QQmlComponent(quick.engine)
    component.setData(SCROLLED.encode(), QUrl.fromLocalFile(str(qml / "_.qml")))
    stand = component.create(quick.engine.rootContext())
    assert stand is not None, component.errorString()
    stand.setParentItem(quick.window.contentItem())
    stand.setZ(1000)
    stand.setX(700)
    stand.setY(440)  # clear of the shadow under the request's card at the conversation's top

    def column():
        QGuiApplication.processEvents()
        shot = quick.window.grabWindow()
        return [shot.pixelColor(760, 440 + down).lightness() for down in (2, 100, 198)]

    top, middle, bottom = column()
    assert top == middle == 255 and bottom <= 60, (top, middle, bottom)
    stand.setProperty("contentY", 300)
    top, middle, bottom = column()
    assert top <= 60 and middle == 255 and bottom <= 60, (top, middle, bottom)
    stand.setProperty("contentY", 600)
    top, middle, bottom = column()
    assert top <= 60 and middle == bottom == 255, (top, middle, bottom)
    stand.setParentItem(None)
    stand.deleteLater()
    faded = {}
    for file in sorted(qml.glob("*.qml")):
        source = file.read_text("utf-8")
        areas = set(re.findall(r"layer\.effect: EdgeFade \{ scrolled: (\w+) \}", source))
        if areas and file.name != "EdgeFade.qml":
            faded[file.name] = areas
            assert areas <= set(re.findall(r"EdgeShade \{[^}]*scrolled: (\w+)", source)), file.name
    assert {"ChatView.qml", "CodeView.qml", "CodeEditor.qml", "Sidebar.qml", "SettingsPage.qml"} <= set(faded), faded
    chat = quick.window.findChild(QObject, "chatView")
    assert chat is not None and item_named(chat, "edgeShadeUpper") is not None
    assert quick.warnings == []


CONTROLS = """import QtQuick
Rectangle {
    width: 520
    height: 72
    color: Theme.p.window
    property bool on: false
    property string chosen: "a"
    Row {
        x: 16
        y: 20
        spacing: 24
        OnOff {
            objectName: "switch"
            text: "Звук"
            checked: parent.parent.on
            onSwitched: (now) => parent.parent.on = now
        }
        Segmented {
            objectName: "choice"
            options: [{ id: "a", name: "Один" }, { id: "b", name: "Другой" }, { id: "c", name: "Третий" }]
            value: parent.parent.chosen
            onPicked: (id) => parent.parent.chosen = id
        }
    }
}
"""


def controls(quick):
    """The switch and a row of choices on a stand over the window, under the request's card."""
    from PySide6.QtCore import QPoint, QUrl
    from PySide6.QtQml import QQmlComponent

    component = QQmlComponent(quick.engine)
    component.setData(CONTROLS.encode(), QUrl.fromLocalFile(str(Path(T.__file__).parent.parent / "app/ui/qml/_.qml")))
    stand = component.create(quick.engine.rootContext())
    assert stand is not None, component.errorString()
    stand.setParentItem(quick.window.contentItem())
    stand.setZ(1000)
    stand.setX(320)
    stand.setY(440)
    stand.made_by = component  # kept: what a component made goes with it
    QTest.mouseMove(quick.window, QPoint(5, 5))
    QGuiApplication.processEvents()
    return stand


def watched(item, names, seconds=0.6):
    """What the item's properties were while the window went on drawing for a while."""
    import time

    seen, end = [], time.monotonic() + seconds
    while time.monotonic() < end:
        QGuiApplication.processEvents()
        seen.append(tuple(item.property(name) for name in names))
        time.sleep(0.004)
    return seen


def test_the_switch_is_a_light_drop_of_glass_that_swells_clears_and_runs_to_the_other_end(quick):
    """The user, 2026-12-10: «я сказал все интерактивные кнопки долны быть стклянными» - a picture of the switch, its
    knob dark on the lavender track - and «я загрузил json файл чтобы ты мог сделать переключение как в маке»
    (Design.md, Д15.8). The knob is a light capsule of glass, wider than tall, the same on and off; told to go over
    it swells past the track, clears, runs to the other end and draws in there; held down it is swollen too. With
    less motion asked it stands at its end at once. On the old code the knob that is on is the dark of the window."""
    from PySide6.QtCore import Qt

    quick.theme.setMode("dark")
    stand = controls(quick)
    switch = stand.findChild(QObject, "switch")
    knob, track = item_named(switch, "switchKnob"), item_named(switch, "switchTrack")

    def light():
        QGuiApplication.processEvents()
        return quick.window.grabWindow().pixelColor(box(knob).center().toPoint()).lightness()

    assert knob.width() > knob.height() and knob.height() < track.height(), (knob.width(), knob.height())
    off_at, off_light = box(knob).center().x(), light()
    assert box(track).left() < box(knob).left() and off_at < box(track).center().x()
    still = quick.theme.property("still")
    T.click(quick.window, switch)
    seen = watched(knob, ("height", "swell"))
    wait_until(lambda: knob.property("swell") == 0 and knob.property("place") == 1)
    assert stand.property("on") and box(knob).center().x() > box(track).center().x() > off_at
    assert box(knob).right() < box(track).right()
    assert abs(light() - off_light) <= 12 and off_light >= 170, ("as light on as off", light(), off_light)
    if not still:  # on its way it swelled past the track and cleared
        assert max(height for height, _ in seen) > track.height() and max(swell for _, swell in seen) > 0.8, seen[:5]
    else:
        assert all(height < track.height() for height, _ in seen)
    assert knob.height() < track.height()
    if not still:  # held down - swollen
        at = box(switch).center().toPoint()
        QTest.mousePress(quick.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at)
        wait_until(lambda: knob.property("swell") > 0.9 and knob.height() > track.height())
        QTest.mouseRelease(quick.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at)
        wait_until(lambda: knob.property("swell") == 0 and not stand.property("on"))
    assert quick.warnings == []
    stand.setParentItem(None)
    stand.deleteLater()


def test_a_choices_plate_is_one_and_flows_to_the_option_chosen(quick):
    """The user, 2026-12-10: «есть кнопки который сменяют что-то как в студии вручную и режессёр но там нет анимации
    просто переключение нужно сделать так чтобы при нажатие на другой кнопку оно плавно перетекало как вода а не
    резкий телепортатция» (Д15.8). A row of choices has one plate; another option chosen - the same plate goes there,
    stretched on its way from where it was towards where it goes; with less motion asked it stands there at once.
    On the old code each option has a plate of its own that comes and goes."""
    stand = controls(quick)
    choice = stand.findChild(QObject, "choice")

    def under(item, name):
        return [i for i in item.findChildren(QObject) if i.objectName() == name]

    def option(words):
        return T.item_saying(choice, words).parentItem()

    plates = under(choice, "segmentPlate")
    assert len(plates) == 1 and plates[0].property("plate"), plates
    plate = plates[0]

    def on(words):
        there, mine = box(option(words)), box(plate)
        return abs(mine.left() - there.left() - 2) < 1 and abs(mine.right() - there.right() + 2) < 1

    wait_until(lambda: on("Один"))
    start, wide = box(plate).left(), box(plate).width()
    still = quick.theme.property("still")
    T.click(quick.window, option("Третий"))
    seen = watched(plate, ("x", "width"), 0.7)
    wait_until(lambda: on("Третий"))
    assert stand.property("chosen") == "c" and under(choice, "segmentPlate") == [plate]
    end_wide = box(plate).width()
    if not still:  # on its way: somewhere between, and longer than at either end
        assert any(x > seen[0][0] + 4 and width > max(wide, end_wide) + 8 for x, width in seen), seen[::8]
    else:
        assert all(width <= max(wide, end_wide) + 1 for _, width in seen)
    assert box(plate).left() > start
    T.click(quick.window, option("Другой"))
    wait_until(lambda: on("Другой"))
    assert quick.warnings == []
    stand.setParentItem(None)
    stand.deleteLater()


def test_the_inspector_floats_rounded_a_margin_in_from_the_windows_edges(quick):
    """Д15.10 (the user, 2026-12-11: «тогда начни исправление мелочи» - the first of the three left after their third
    look): the inspector on the right ran down the whole edge of the window, its corners square, beside a side panel
    and a work area that float rounded. It floats too: a margin (the side panel's) in from the window's top, right and
    bottom, the usual width, rounded at all four corners - past a corner's arc the dimmed window, not the panel; its
    content keeps inside it. And where the processor lays the panel's colour over what scrolls out at its bottom
    (EdgeShade), the colour keeps inside the rounded corners - laid square it stood past them as a wedge. On the old
    code the panel starts at the window's very top."""
    from app import palette

    window, app = quick.window, quick.controller
    window.resize(900, 560)  # the narrowest: the chat's context is taller than it and scrolls
    window.show()
    app.openChat("c1")
    settle(quick)
    app.pane.toggleChatProject("p1")  # with a project the chat's context has all its sections (Ч42 of the «Чаты» audit)
    settle(quick)
    margin, radius, normal = palette.GAPS["md"], palette.RADII["xl"], palette.WINDOWS["normal"]
    sheets = {o.metaObject().className().split("_QML")[0]: o
              for o in window.findChildren(QObject) if o.inherits("QQuickDrawer")}  # fmt: skip
    assert sorted(sheets) == ["CardSheet", "ContextSheet", "GoalSheet", "ProjectSheet"]
    panel = QColor(app.theme.p["panel"])

    def off(shot, x, y):
        seen = shot.pixelColor(int(x), int(y))
        return max(abs(seen.red() - panel.red()), abs(seen.green() - panel.green()), abs(seen.blue() - panel.blue()))

    for name, sheet in sheets.items():
        open_popup(quick, sheet)
        settle(quick)
        ground, content = sheet.property("background"), sheet.property("contentItem")
        at, inside = box(ground), box(content)
        assert ground.objectName() == "sheetGround" and ground.property("radius") == radius, name
        assert (at.right(), at.top(), at.bottom()) == (900 - margin, margin, 560 - margin), (name, at)
        assert at.width() == normal and sheet.property("width") == normal + margin, name
        assert at.left() <= inside.left() <= at.left() + 1 and (inside.right(), inside.top(), inside.bottom()) == (
            at.right(), at.top(), at.bottom()), (name, at, inside)  # fmt: skip
        shot = window.grabWindow()
        left, top, right, bottom = at.left(), at.top(), at.right() - 1, at.bottom() - 1
        for x, y, dx, dy in ((left, top, 1, 1), (right, top, -1, 1), (left, bottom, 1, -1), (right, bottom, -1, -1)):
            assert off(shot, x + dx, y + dy) > 8, (name, "past the corner's arc: the window, dimmed", dx, dy)
        assert off(shot, at.left() + 12, at.top() + 12) <= 4, (name, "inside it: the panel")
        if name == "ContextSheet":  # it scrolls here: the colour over its bottom keeps inside the lower corners
            flick = item_named(content, "sheetFlick")
            assert flick.property("contentHeight") > flick.height() + 40 and not app.theme.effects
            lower = item_named(flick, "edgeShadeLower")
            assert lower.property("visible") and lower.height() > 8
            wedge = (int(at.left()) + 3, int(at.bottom()) - 3)  # past the arc, where the colour's band would lie
            begun = shot.pixelColor(*wedge)
            assert off(shot, at.left() + 40, at.bottom() - 2) <= 4, "the band itself: the panel's colour at the bottom"
            flick.setProperty("contentY", flick.property("contentHeight") - flick.height())
            wait_until(lambda band=lower: not band.property("visible"))
            assert window.grabWindow().pixelColor(*wedge) == begun, "no band there: the same point with none"
        QMetaObject.invokeMethod(sheet, "close")
        wait_until(lambda s=sheet: not s.property("visible"))
    assert quick.warnings == []


def test_what_stands_in_the_work_area_ends_with_its_rounded_corners(quick):
    """Д15.8, the user: «область разговора должно быть округлым». A view that paints a ground of its own to its edges
    - a project's file, the terminal under it - stood with square corners over the sheet's round ones. Over each
    corner lies the window's own ground there, cut round, and the sheet's hairline goes over the views: a red sheet
    put into the work area is red inside each corner's rounding and is not seen outside it."""
    from PySide6.QtCore import QUrl
    from PySide6.QtQml import QQmlComponent

    from app.ui import ground

    window = quick.window
    window.show()
    close_popups(window)
    frame = window.findChild(QObject, "workFrame")
    wait_until(
        lambda: len([c for c in frame.parentItem().childItems() if c.objectName().startswith("workCorner-")]) == 4
    )
    component = QQmlComponent(quick.engine)
    component.setData(b'import QtQuick\nRectangle { color: "#ff0000"; z: 1 }', QUrl())
    red = component.create(quick.engine.rootContext())
    red.setParentItem(frame.parentItem())
    for name in ("x", "y", "width", "height"):
        red.setProperty(name, frame.property(name))
    rect, radius = box(frame), frame.property("radius")
    assert radius >= 12
    wait_until(lambda: window.grabWindow().pixelColor(rect.center().toPoint()).red() == 255)

    def reds():
        shot = window.grabWindow()
        near, far = 2, radius * 0.55  # outside the rounding; inside it, on the corner's diagonal
        found = {}
        for name, (sx, sy) in {"tl": (1, 1), "tr": (-1, 1), "bl": (1, -1), "br": (-1, -1)}.items():
            cx = rect.left() if sx > 0 else rect.right() - 1
            cy = rect.top() if sy > 0 else rect.bottom() - 1
            outside = shot.pixelColor(round(cx + sx * near), round(cy + sy * near))
            inside = shot.pixelColor(round(cx + sx * far), round(cy + sy * far))
            found[name] = (outside.red() - outside.green(), inside.red() - inside.green())
        return found

    wait_until(lambda: all(outside < 40 for outside, _ in reds().values()))  # the corners' pictures come a moment later
    for name, (outside, inside) in reds().items():
        assert outside < 40 and inside > 200, (name, outside, inside)
    red.setParentItem(None)
    red.deleteLater()
    cap = ground.corner_ground("dark", 1280, 820, 280, 52, 20, "tl")  # the sheet's top left: its inside is cut out
    assert (cap.width(), cap.height()) == (20, 20)
    assert cap.pixelColor(0, 0).alpha() == 255 and cap.pixelColor(19, 19).alpha() == 0
    assert ground.corner_ground("dark", 1280, 820, 1412, 872, 20, "br").pixelColor(19, 19).alpha() == 255
    assert quick.warnings == []


def test_the_panels_and_the_titles_own_buttons_stand_on_glass_too(quick):
    """The user, 2026-12-10: «я сказал все интерактивные кнопки долны быть стклянными» (Д15.8). The buttons that are no
    PlainButton - the side panel's «Новый чат» and the project's picker, the title's search and its capsule - were
    flat cards; they stand on the same glass as every button: a bead, lighter at its top than at its bottom, a
    hairline round it, lit evenly under the mouse. On the old code their grounds are flat rectangles."""
    window, app = quick.window, quick.controller
    window.show()
    close_popups(window)
    root = window.contentItem()

    def glass(button):
        ground = button.property("background")
        assert ground.property("fill") is not None and ground.property("low") is not None, button.objectName()
        return ground

    new_chat = T.item_saying(root, "Новый чат")
    while new_chat is not None and not new_chat.inherits("QQuickAbstractButton"):
        new_chat = new_chat.parentItem()
    found = {
        "new chat": new_chat,
        "search": item_named(root, "titleSearch"),
        "capsule": item_named(root, "activityCapsule"),
    }
    app.setMode("projects")
    wait_until(lambda: not app.bg.busy and item_named(root, "projectPicker").isVisible())
    found["picker"] = item_named(root, "projectPicker")
    for name, button in found.items():
        assert button is not None, name
        ground = glass(button)
        assert ground.property("fill") != ground.property("low"), (name, "lighter at its top")
        assert ground.property("radius") == ground.height() / 2, (name, "a capsule")
    picker = found["picker"]
    QTest.mouseMove(window, box(picker).center().toPoint())
    wait_until(lambda: picker.property("hovered"))
    assert glass(picker).property("fill") == glass(picker).property("low") and glass(picker).property("lit")
    assert quick.warnings == []


def test_the_inputs_parameters_close_on_a_press_beside_them_inside_the_input_too(quick):
    """The user, 2026-12-10 (the test copy): «при открывание параметры… открывается но не закрывается при нажатие на
    другие места или кнопки кроме окно параметров но закрывается если нажать только кнопку параметры». The chat's
    «Параметры» closed on a press outside the input's card only - a press on the input's own text or on a button
    beside the chip left it open. Now any press beside the panel closes it; the chip that opens it lies beside it too -
    its press closes the panel and the click that ends that press does not open it again; the next click opens."""
    from PySide6.QtCore import Qt

    window = quick.window
    window.show()
    for popup in window.findChildren(QObject):  # the question about a new program stands over the window at first
        if popup.inherits("QQuickPopup") and popup.property("opened"):
            QMetaObject.invokeMethod(popup, "close")
    panel, chip = window.findChild(QObject, "chatParamsPanel"), window.findChild(QObject, "chatParams")
    text = window.findChild(QObject, "composerInput")
    wait_until(lambda: chip.isVisible() and text.isVisible())

    def click(item):
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         box(item).center().toPoint())  # fmt: skip

    click(chip)
    wait_until(lambda: panel.property("opened"))
    click(text)  # the input's own text: inside the card the panel belongs to
    wait_until(lambda: not panel.property("visible"))
    # a press on the chip within 80 ms of the panel's going is taken for the press that sent it away (ComposerPanel).
    # Without motion the panel is gone at once and the test's next press came that soon - a person's does not (CI,
    # where both systems ask for less motion)
    QTest.qWait(100)
    click(chip)
    wait_until(lambda: panel.property("opened"))
    click(chip)  # its own chip: closed, and not opened again by the same click
    wait_until(lambda: not panel.property("visible"))
    QTest.qWait(300)
    assert not panel.property("opened") and not panel.property("visible")
    click(chip)
    wait_until(lambda: panel.property("opened"))
    assert quick.warnings == []


def close_popups(window):
    for popup in window.findChildren(QObject):  # the question about a new program stands over the window at first
        if popup.inherits("QQuickPopup") and popup.property("opened"):
            QMetaObject.invokeMethod(popup, "close")
            wait_until(lambda p=popup: not p.property("visible"))


def test_the_search_windows_chosen_row_is_lit_follows_the_mouse_and_a_click_runs_it(quick):
    """The user, 2026-12-10 (the test copy): «проблемы у окон поиска. перое свечение». Inside a row of the search
    window - a component of its own - the name `palette`, the window's id, meant the row's own palette (every item has
    one): no row was the chosen one as it opened, the mouse over the list lit nothing or every row at once, and a
    click on a row ran nothing (QML: «Property 'run' of object QQuickPalette is not a function»). Now the first row is
    lit as it opens, the mouse moves the choice to the row under it - one row -, and a click runs that row: «Перейти
    к проектам» shows the projects."""
    from PySide6.QtCore import Qt

    window = quick.window
    window.show()
    close_popups(window)
    finder = window.findChild(QObject, "palette")
    open_popup(quick, finder)

    def rows(item=None):
        found = []
        for child in (item or finder.property("contentItem")).childItems():
            if child.property("chosen") is not None and child.property("row") is not None:
                found.append(child)
            found += rows(child)
        return found

    wait_until(lambda: len(rows()) >= 3)
    assert [bool(r.property("chosen")) for r in rows()][:3] == [True, False, False]
    target = next(r for r in rows() if any(t.property("text") == "Перейти к проектам" for t in texts_in(r)))
    QTest.mouseMove(window, box(target).center().toPoint())
    wait_until(lambda: target.property("chosen"))
    assert sum(bool(r.property("chosen")) for r in rows()) == 1  # one row lit: the one under the mouse
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, box(target).center().toPoint())
    wait_until(lambda: not finder.property("visible") and quick.controller.property("mode") == "projects")
    assert quick.warnings == []


def test_the_work_area_is_a_sheet_rounded_at_all_four_corners_a_margin_in_from_the_windows_edges(quick):
    """The user, 2026-12-10: «другие проблемы не решены типа округлость в область чата» - beside the floating side
    panel with its rounded corners the work area was a box with square ones. Then, with its one free corner rounded:
    «эти части тоже должно быть округлыми. короче область разговора должно быть округлым» (Д15.8). It is a sheet
    rounded as the panel is, at all four corners, the panel's margin in from the window's right and bottom edges, a
    hairline round it: on each corner's line a point is lighter than the work area inside. The window's own buttons
    stay in the window's corner. On the old code three corners are square and the sheet runs past the window's edges."""
    window = quick.window
    window.show()
    close_popups(window)
    work, side = window.findChild(QObject, "workArea"), window.findChild(QObject, "sidebar")
    radius, margin = work.property("radius"), side.property("x")
    assert radius == side.property("radius") and radius >= 12 and margin >= 4
    rect = box(work)
    assert rect.right() == window.width() - margin and rect.bottom() == window.height() - margin, rect
    assert rect.bottom() == box(side).bottom(), "it ends where the panel beside it ends"
    shot = window.grabWindow()
    on_line = radius - radius / math.sqrt(2)  # where a corner's line crosses its diagonal
    inside = shot.pixelColor(round(rect.center().x()), round(rect.top() + radius)).lightness()

    def lit(x, y):
        return max(shot.pixelColor(round(x) + dx, round(y) + dy).lightness() for dx in (-1, 0, 1) for dy in (-1, 0, 1))

    corners = {"top left": (rect.left() + on_line, rect.top() + on_line),
               "top right": (rect.right() - 1 - on_line, rect.top() + on_line),
               "bottom left": (rect.left() + on_line, rect.bottom() - 1 - on_line),
               "bottom right": (rect.right() - 1 - on_line, rect.bottom() - 1 - on_line)}  # fmt: skip
    for name, (x, y) in corners.items():
        assert lit(x, y) >= inside + 4, (name, lit(x, y), inside)
    sides = {"top": (rect.left() + 200, rect.top()), "right": (rect.right() - 1, rect.top() + 200),
             "bottom": (rect.left() + 200, rect.bottom() - 1)}  # fmt: skip
    for name, (x, y) in sides.items():
        assert lit(x, y) >= inside + 4, (name, lit(x, y), inside)
    buttons = box(item_named(window.contentItem(), "titleButtons"))
    assert window.width() - buttons.right() < margin, buttons  # not moved in with the sheet


def test_the_place_to_let_files_go_has_a_windows_hairline_and_no_frame_in_the_accent(quick):
    """The user, 2026-12-10: «у загрузки файлов почему-то феолитовая контуры нужно как с другиеми окнами». The place to
    let dragged files go over the input had a frame in the accent, a point and a half thick, over a lavender tint; it
    has a window's hairline now and nothing of the accent but its arrow."""
    window = quick.window
    window.show()
    zone = item_named(window.contentItem(), "dropZone")  # not seen until files are dragged over the input
    accent = QColor(quick.theme.p["accent"])

    def edges(item):
        from PySide6.QtQml import QQmlProperty

        found = []
        if item.metaObject().className().startswith("QQuickRectangle"):
            colour, width = (QQmlProperty(item, "border." + part).read() for part in ("color", "width"))
            if width > 0 and QColor(colour).alpha() > 0:
                found.append((QColor(colour), width))
        for child in item.childItems():
            found += edges(child)
        return found

    assert edges(zone), "its own hairline"
    for colour, width in edges(zone):
        assert colour.rgb() != accent.rgb() and width <= 1, (colour.name(), width)


def test_a_works_glow_stays_inside_the_buttons_rounded_shape(quick):
    """The user, 2026-12-10: «не правльное расприделение заполнение прогресси» - an install just begun: the glow that
    says how far the work has come was a shape of its own, as wide as the work, and stuck out past the button's
    rounded left end. It has the button's own shape now, cut straight at its front: by the left end, outside the
    rounding, the ground shows as beside the button - and inside the rounding the glow is there."""
    from PySide6.QtCore import QUrl
    from PySide6.QtQml import QQmlComponent

    component = QQmlComponent(quick.engine)
    component.setData(
        b"""import QtQuick
Rectangle {
    width: 400; height: 80; color: Theme.p.window
    ProgressButton { objectName: "work"; x: 40; y: 24; kind: "plain"; word: "A"; goingWord: "Install"
                     phase: "going"; percent: 6 }
}""",
        QUrl.fromLocalFile(str(Path(T.__file__).parent.parent / "app/ui/qml/_.qml")),
    )
    stand = component.create(quick.engine.rootContext())
    assert stand is not None, component.errorString()
    stand.setParentItem(quick.window.contentItem())
    stand.setZ(1000)
    stand.setX(320)
    stand.setY(420)
    quick.window.show()
    button = stand.findChild(QObject, "work")
    glow = item_named(button, "progressGlow")
    wait_until(lambda: abs(glow.property("width") - 0.06 * button.property("capsuleWidth")) < 0.5)
    shot = quick.window.grabWindow()
    rect = box(button)
    left, top = round(rect.left()), round(rect.top())
    beside = shot.pixelColor(left - 6, top + 4)
    assert shot.pixelColor(left + 1, top + 4) == beside  # outside the rounded end: no glow
    assert shot.pixelColor(left + 1, top + 28) == beside
    middle = shot.pixelColor(left + 3, top + 16)  # inside it, at the end's middle: the glow over the button's fill
    button.setProperty("percent", 0)
    wait_until(lambda: glow.property("width") < 0.5)
    assert quick.window.grabWindow().pixelColor(left + 3, top + 16) != middle
    assert quick.warnings == []
    stand.setParentItem(None)
    stand.deleteLater()


def test_a_question_keeps_a_long_title_and_its_answers_inside_the_card(quick):
    dialog = quick.window.findChild(QObject, "confirmDialog")
    quick.controller._ask(
        LONG, "Расходы останутся.", "Удалить навсегда и без возврата", lambda *_: None, other="Не сохранять и выйти"
    )
    wait_until(lambda: dialog.property("opened"))
    quick.window.grabWindow()
    card = box(dialog.property("background"))
    found = texts_in(dialog.property("contentItem"))
    assert len(found) == 5  # the title, the text, three answers
    for text in found:
        assert card.contains(ink(text)), text.property("text")[:30]


def test_a_sheets_long_title_stops_before_its_close_button(quick):
    sheet = quick.window.findChild(QObject, "budgetsSheet")  # any sheet (48.7а: «Нарисовать» is a screen now)
    sheet.setProperty("title", LONG)
    open_popup(quick, sheet)
    body = sheet.property("contentItem")
    title = next(t for t in texts_in(body) if t.property("text") == LONG)
    assert title.property("truncated")
    assert ink(title).right() <= box(item_named(body, "sheetClose")).left()


def test_a_chip_with_a_long_name_stays_in_its_row_and_comes_back_when_it_is_short(quick):
    chip = item_named(quick.window.contentItem(), "chatParams")  # a chip of the input's own row (Д4.4)
    chip.setProperty("text", LONG)
    quick.window.grabWindow()
    assert box(chip.parentItem()).contains(box(chip))
    label = texts_in(chip)[0]
    assert label.property("truncated") and box(chip).contains(ink(label))
    chip.setProperty("text", "Да")
    quick.window.grabWindow()
    assert chip.width() < 120 and not label.property("truncated")


def test_a_button_given_a_limit_ends_its_long_label_in_dots(quick):
    opened(quick.controller)
    wait_until(lambda: quick.controller.approvals.count == 1)
    T.card_details(quick.window)  # the answer for the chat is on «Подробнее» (Д4.4)
    quick.window.grabWindow()
    button = item_named(quick.window.contentItem(), "approveChat")
    button.setProperty("text", LONG)
    quick.window.grabWindow()
    assert box(button.parentItem()).contains(box(button))
    label = texts_in(button)[0]
    assert label.property("truncated") and box(button).contains(ink(label))
    assert ink(label).left() >= box(button).left() + 12  # cut, it keeps the button's usual margin


SPACED = " — очень длинное название, которое никто не сокращал и которое никак не помещается в одну строку окна"
SOLID = "-очень_длинное_имя_без_единого_пробела/и/ещё/вложенная/папка/которая/не/переносится/совсем.ext"
SPACED_KEYS = {"title", "name", "label", "goal", "summary", "description", "detail", "text"}
SOLID_KEYS = {"path", "exe", "folder", "command", "cwd", "branch", "root", "file"}
SAME = {"role", "status", "kind", "type", "id", "state"}


def stretch(value, key=None):
    if isinstance(value, dict):
        return {k: stretch(v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [stretch(v, key) for v in value]
    if isinstance(value, str) and value and key not in SAME:
        return value + (SOLID if key in SOLID_KEYS else SPACED if key in SPACED_KEYS else "")
    return value


def plain(value):
    if isinstance(value, str):
        return value.replace(SOLID, "").replace(SPACED, "")
    if isinstance(value, list):
        return [plain(v) for v in value]
    return {k: plain(v) for k, v in value.items()} if isinstance(value, dict) else value


class LongNames:
    """The tests' client, every name and path it hands the window made long."""

    def __init__(self, real):
        object.__setattr__(self, "real", real)

    def __getattr__(self, name):
        found = getattr(self.real, name)
        if not callable(found):
            return found
        return lambda *args, **kwargs: stretch(found(*plain(list(args)), **plain(kwargs)))

    def __setattr__(self, name, value):
        setattr(self.real, name, value)


@pytest.fixture(params=[(1280, 820), (900, 560)], ids=["roomy", "narrowest"])
def long_named(qapp, request):  # noqa: F811
    from app.ui.main import QuickApp

    window = QuickApp(qapp, data_paths().ensure(), connect=False)
    real = T.FakeClient()
    real.run_list = [dict(T.AUTO_RUN), dict(T.RUN)]
    for program in real.program_list:
        program["fresh"] = False  # the question about a new program would cover the screens
    window.controller.attach(LongNames(real), start_events=False)
    wait_until(lambda: not window.controller.bg.busy)
    window.window.resize(*request.param)
    yield window, request.param[0]
    window.close()


def settle(quick):
    wait_until(lambda: not quick.controller.bg.busy)
    QTest.qWait(150)
    quick.window.grabWindow()


def scrolls_sideways(item):
    while item is not None:
        if item.inherits("QQuickFlickable") and item.property("contentWidth") > item.width() + 1:
            return True
        item = item.parentItem()
    return False


def outside(item, right, found):
    if not item.isVisible():
        return found
    is_text = item.metaObject().className().startswith("QQuickText") and item.property("text")
    if is_text and ink(item).right() > right + 1 and not scrolls_sideways(item):
        found.append(item.property("text")[:40])
    for child in item.childItems():
        outside(child, right, found)
    return found


def test_no_long_name_pushes_text_out_of_the_window(long_named):
    quick, width = long_named
    app, root = quick.controller, quick.window.contentItem()

    def show(step):
        step()
        settle(quick)
        assert outside(root, width, []) == []

    show(app.newChat)
    show(lambda: app.openChat("c1"))
    show(lambda: app.openChat("ct"))
    label = item_named(root, "toolLabel")
    assert ink(label).right() <= box(label.parentItem()).right() - 30  # the status icon has its place
    show(lambda: app.setMode("projects"))
    show(lambda: app.projects.openProject("p1"))
    name, ports = item_named(root, "procName"), item_named(root, "procPorts")
    assert ink(name).right() <= box(ports).left()
    show(lambda: app.setMode("agent"))
    show(app.autonomy_view.newTask)
    show(lambda: app.autonomy_view.select("auto1"))


def test_the_machine_at_the_bottom_of_the_navigator_keeps_its_words_inside(long_named):
    """Д3.1: the status bar went; the local model's name gives way beside «Выгрузить», which stays whole; the memory
    under them has the card's whole width."""
    quick, _ = long_named
    root = quick.window.contentItem()
    settle(quick)
    card, button = item_named(root, "loadedModelCard"), item_named(root, "unloadModel")
    assert card.isVisible() and button.isVisible()
    assert ink(item_named(card, "machineModel")).right() <= box(button).left()
    memory = item_named(card, "machineMemory")
    assert box(memory).top() >= box(button).bottom() and ink(memory).right() <= box(card).right() - 8
    assert box(button).right() <= box(card).right()


def test_the_machines_memory_line_is_whole_in_the_narrowest_navigator(qapp):  # noqa: F811
    """Д3.1б (the shots of 2026-12-08, З32): the memory line under the model ended «GPU 5 % · 4…» even at the
    navigator's usual width. Video memory and Windows' memory are said whole in the narrowest navigator, the largest
    numbers too; the graphics' load and heat are in the card's tooltip, with the hub's word on it all."""
    from app.ui.main import QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        app.attach(FakeClient(), start_events=False)
        wait_until(lambda: not app.bg.busy and app.status.get("loaded") == ["coder"])
        full = {**T.STATUS, "gpu": {**T.STATUS["gpu"], "vram_used_mib": 16300, "util_pct": 100, "temp_c": 87},
                "memory": {**T.STATUS["memory"], "commit_used_gib": 127.0, "commit_limit_gib": 128.0}}  # fmt: skip
        T.send(app, "system.status", full)
        quick.window.show()
        card = item_named(quick.window.contentItem(), "loadedModelCard")
        memory = item_named(card, "machineMemory")
        for width in (app.sidebarMin, 264):
            app.set_sidebar_width_of(app.mode, width)
            settle(quick)
            assert item_named(quick.window.contentItem(), "sidebar").width() == width
            said = memory.property("text")
            assert said.startswith("VRAM 15,9/16,0 ГБ") and "127/128 ГБ" in said, said  # Д16.3, Д16.4
            assert not memory.property("truncated"), (width, said)
            assert ink(memory).right() <= box(card).right() - 8 and box(memory).bottom() <= box(card).bottom() - 8
            assert ("\n" in said) == (width == app.sidebarMin)  # narrowest: one under the other; the usual: a line
        assert "100%" in app.status["details"] and "87°C" in app.status["details"]  # the card's tooltip says them
        assert quick.warnings == []
    finally:
        quick.close()


def test_the_search_box_stays_clear_of_the_buttons_in_the_title_bar(long_named):
    """And the capsule (Д3.2) between the title and the search: the long title gives way to it. A Mac (Д8.2): the
    window's buttons are AppKit's, on the left - the search keeps its 16 points from the bar's right edge."""
    quick, _ = long_named
    root = quick.window.contentItem()
    settle(quick)
    search, buttons = item_named(root, "titleSearch"), item_named(root, "titleButtons")
    if sys.platform == "darwin":
        assert not buttons.isVisible() and box(search).right() <= box(search.parentItem()).right() - 16
    else:
        assert buttons.isVisible() and box(search).right() <= box(buttons).left()
    capsule, words = item_named(root, "activityCapsule"), item_named(root, "titleWords")
    assert box(words).right() <= box(capsule).left() and box(capsule).right() <= box(search).left()
    for text in texts_in(words):
        assert ink(text).right() <= box(capsule).left(), text.property("text")
    for text in texts_in(search):
        assert box(search).contains(ink(text)), text.property("text")


def test_no_long_name_runs_past_any_sheet(long_named):
    quick, _ = long_named
    settle(quick)
    # the inspector's drawers and the windows in the middle (Д3.4)
    drawers = [o for o in quick.window.findChildren(QObject) if o.inherits("QQuickDrawer") or o.property("windowSheet")]
    assert len(drawers) > 10
    for sheet in drawers:
        name = sheet.metaObject().className().split("_QML")[0]
        if name == "HistorySheet":  # opened for one file, by the editor
            continue
        open_popup(quick, sheet)
        settle(quick)
        edge = box(sheet.property("background")).right()
        assert outside(sheet.property("contentItem"), edge, []) == [], name
        QMetaObject.invokeMethod(sheet, "close")
        wait_until(lambda s=sheet: not s.property("visible"))
    # the settings' pages - sections and what they lead to (Д2.1, Д2.4) - in the window in the middle
    area = quick.window.findChild(QQuickItem, "settingsArea")
    pages = [p for p in area.childItems() if p.property("navName") is not None]
    assert len(pages) > 14
    for page in pages:
        open_popup(quick, page)
        settle(quick)
        assert outside(page, box(area).right(), []) == [], page.objectName()
    assert quick.warnings == []  # the limits above make no binding loops


def contrast(one, other):
    def light(colour):
        channels = [int(colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b = (v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in channels)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    high, low = sorted((light(one), light(other)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def darker(colour, factor):
    """QML's Qt.darker for a colour of the palette: the pressed main button's ground."""
    found = QColor(colour).darker(round(factor * 100))
    return found.name()


def over(top, under):
    """A colour with its alpha («rgba(r, g, b, a)» or #rrggbb) laid over an opaque one: the colour that is seen."""
    match = re.fullmatch(r"rgba\((\d+),\s*(\d+),\s*(\d+),\s*([\d.]+)\)", top)
    if match:
        rgb, alpha = [int(v) for v in match.groups()[:3]], float(match.group(4))
    else:
        rgb, alpha = QColor(top).getRgb()[:3], 1.0
    below = QColor(under).getRgb()[:3]
    return "#" + "".join(f"{round(a * alpha + b * (1 - alpha)):02x}" for a, b in zip(rgb, below, strict=True))


VIOLETS = ("accent", "accent_fill", "accent_hover", "link", "spot", "spot_rows", "selection", "item_selected",
           "inline_code_bg")  # fmt: skip


@pytest.mark.parametrize("palette", [DARK, LIGHT], ids=["dark", "light"])
def test_every_lavender_and_violet_is_one_of_the_users_pantone_colours(palette):
    """Design.md, Д12 (the user, 2026-12-09: «из этих цветов мы должны брать, а не рандомно»): each lavender and
    violet of the window is one of the twelve Pantone colours of the user's table - as it is, laid see-through (a spot
    of the ground), thinned by the theme's ground or card (a chosen row, the selection, code in a line), or, for the
    light theme's words, 5 % darker. And no other colour of the palette is a violet of its own: a new one comes from
    the set too. On the old colours (#B8A4E3 and the rest, picked by eye) it fails."""
    from app.palette import PANTONE

    def made(colour):
        match = re.fullmatch(r"rgba\((\d+),\s*(\d+),\s*(\d+),\s*[\d.]+\)", colour)
        rgb = "#" + "".join(f"{int(v):02x}" for v in match.groups()) if match else colour.lower()
        for code in PANTONE.values():
            if rgb == code or rgb == darker(code, 1.05):
                return True
            for ground in (palette.window, palette.card):
                if any(rgb == over(f"rgba({int(code[1:3], 16)}, {int(code[3:5], 16)}, {int(code[5:], 16)}, {k / 100})",
                                   ground) for k in range(1, 100)):  # fmt: skip
                    return True
        return False

    for role in VIOLETS:
        assert made(getattr(palette, role)), f"{role} {getattr(palette, role)}: not from the set"
    for role, colour in vars(palette).items():
        if role in VIOLETS or not isinstance(colour, str) or not colour.startswith(("#", "rgba")):
            continue
        hue, saturation = QColor(over(colour, palette.window)).hslHueF(), QColor(colour).hslSaturationF()
        assert not (0.66 <= hue <= 0.86 and saturation >= 0.3), f"{role} {colour}: a violet not from the set"


@pytest.mark.parametrize("palette", [DARK, LIGHT], ids=["dark", "light"])
def test_words_read_on_the_glass_and_the_ground_at_their_spots(palette):
    """Design.md, Д1.2 and Д1.3: the title bar stands on the window's ground and the side panel is glass over it; the
    ground's soft spots are another tone than the window - a word there reads at 4.5:1 at a spot's middle too."""
    spot = over(palette.spot, palette.window)
    grounds = {"ground": palette.window, "spot": spot, "glass": over(palette.glass, palette.window),
               "glass on a spot": over(palette.glass, spot)}  # fmt: skip
    for ink in ("text", "text_soft", "muted", "faint", "link", "accent", "warn", "error", "ok"):
        for name, ground in grounds.items():
            found = contrast(getattr(palette, ink), ground)
            assert found >= 4.5, f"{ink} on {name}: {found:.1f}"
    assert spot != palette.window and over(palette.glass, spot) != spot  # there is a spot, and the glass tints it


@pytest.mark.parametrize("palette", [DARK, LIGHT], ids=["dark", "light"])
def test_words_read_on_the_frozen_glass_whatever_lies_under_it(palette):
    """Design.md, Д1.4: a dialog stands on the window under it, blurred and dimmed (frost_dim), then tinted with the
    popup's colour (frost) - a word on it reads at 4.5:1 over white as over black: a picture in the Studio, a light
    code block, anything."""
    for under in ("#ffffff", "#000000", palette.window, palette.accent):
        ground = over(palette.frost, over(palette.frost_dim, under))
        for ink in ("text", "text_soft", "muted", "faint", "link", "accent", "warn", "error", "ok"):
            found = contrast(getattr(palette, ink), ground)
            assert found >= 4.5, f"{ink} over {under}: {found:.1f}"
    white, black = (over(palette.frost, over(palette.frost_dim, under)) for under in ("#ffffff", "#000000"))
    assert white != black  # what lies under it shows through


@pytest.mark.parametrize("palette", [DARK, LIGHT], ids=["dark", "light"])
def test_every_colour_of_small_text_reads_on_the_surfaces_it_is_drawn_on(palette):
    """4.5:1 on every ground a word stands on (Design.md, Д1.1): a row under the mouse and a chosen one are grounds
    too - the light theme's faint words and links on a chosen row read at 3.9 and 4.1 before «День»."""
    for ink in ("text", "text_soft", "muted", "faint", "link", "accent", "warn", "error", "ok"):
        for surface in ("window", "panel", "popup", "card", "card_hover", "item_selected", "code_bg"):
            found = contrast(getattr(palette, ink), getattr(palette, surface))
            assert found >= 4.5, f"{ink} on {surface}: {found:.1f}"
    for ground in (palette.accent_fill, palette.accent_hover, darker(palette.accent_hover, 1.15)):
        assert contrast(palette.on_accent, ground) >= 4.5, ground


def linear(value):
    return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4


def encoded(value):
    value = min(1.0, max(0.0, value))
    return value * 12.92 if value <= 0.0031308 else 1.055 * value ** (1 / 2.4) - 0.055


def brightness(colour):
    return 0.2126 * colour[0] + 0.7152 * colour[1] + 0.0722 * colour[2]


LIQUID_KNEE = 0.6  # shaders/liquid.frag: how far towards the band's edge the brightness is left as it is


def liquid_band(palette, share):
    """The band the glass's brightness is kept in at a share (LiveGlass.qml, Д15.14): the palette's liquid_band up to
    the usual share, widening from there to its liquid_band_wide at the slider's end."""
    from app.ui.theme import GLASS_DEFAULT, GLASS_MAX

    wider = max(0.0, min(1.0, (100 * share - GLASS_DEFAULT) / (GLASS_MAX - GLASS_DEFAULT)))
    return tuple(a + (b - a) * wider for a, b in zip(palette.liquid_band, palette.liquid_band_wide, strict=True))


def vivid(palette, under):
    """What lies under the glass, as the shader takes it (Д15.14): more colourful by the palette's liquid_vivid, its
    grey kept; 0-1 a channel."""
    seen = [v / 255 for v in under]
    grey = 0.299 * seen[0] + 0.587 * seen[1] + 0.114 * seen[2]
    return [min(1.0, max(0.0, grey + (v - grey) * palette.liquid_vivid)) for v in seen]


def liquid(palette, under, share, top=True):
    """What shaders/liquid.frag draws inside the glass (no nearer its edge than `clear`), over an opaque colour under
    it (r, g, b): the glass's own colour - frost over frost_dim over the window, at its `top` lighter by the palette's
    liquid_sheen - with `share` of what is under it, that drawn more colourful than it is (`vivid`); its brightness,
    in linear light, kept in the band of that share (`liquid_band`) all over the glass - as it is through
    LIQUID_KNEE of the way from the glass's own to the band's edge,
    past that ever slower towards the edge, never past it -, its hue kept as far as that brightness lets. Encoded and
    cut to 0-255, as the window's picture keeps it."""
    own = [v / 255 for v in QColor(over(palette.frost, over(palette.frost_dim, palette.window))).getRgb()[:3]]
    own = [v + (1 - v) * palette.liquid_sheen * (1 if top else 0) for v in own]
    seen = vivid(palette, under)
    glass = [linear(o + (u - o) * share) for o, u in zip(own, seen, strict=True)]
    now, base = brightness(glass), brightness([linear(v) for v in own])
    band = liquid_band(palette, share)
    low, high = min(band[0], base), max(band[1], base)
    room = max(high - base, 0.0001) if now > base else max(base - low, 0.0001)
    way = abs(now - base) / room
    if way > LIQUID_KNEE:
        way = LIQUID_KNEE + (1 - LIQUID_KNEE) * (1 - math.exp(-(way - LIQUID_KNEE) / (1 - LIQUID_KNEE)))
    wanted = base + room * way if now > base else base - room * way
    hue = [(g - now) * min(1.0, wanted / max(now, 0.0001)) for g in glass]
    fits = min(1.0, wanted / max(-min(hue), 0.0001), (1 - wanted) / max(max(hue), 0.0001))
    return "#" + "".join(f"{round(encoded(wanted + h * fits) * 255):02x}" for h in hue)


@pytest.mark.parametrize("palette", [DARK, LIGHT], ids=["dark", "light"])
def test_words_read_on_liquid_glass_at_every_share_whatever_lies_under_it(palette):
    """Design.md, Д13 (the user's word, 2026-12-09: «не настолько прозрачным, чтобы текста не было видно… где-то
    30–40 %», and a slider): drawn by graphics, liquid glass shows `share` of what lies under it - 10 to 60 % - its
    brightness held in the palette's band. Over any colour under it (a 9×9×9 cube), at every share of the slider,
    every colour of words reads at 4.5:1 on it - on the glass, on a row under the mouse, on a chosen row (the
    navigator's chat, Д14), (text, text_soft, muted) on a row of choices. Faint words are not among them: drawn by
    graphics they are drawn as muted (Theme). The glass's own colour lies in the band.
    Д15.7 (the user, 2026-12-10: under the words and icons «какой-то матовое поверхность нужно это убрать нужно сделать
    чистым», «мне не нужно чтобы было прозрачно»): the band holds all over the glass - there is no denser place under
    words, so every point of it is a ground words read on. It still shows what lies under it: white and black under
    it differ at every share - by 15 steps of 255 at the least -, and what is no brighter than the glass's own colour
    by more than LIQUID_KNEE of the way to the band's edge shows as it is.
    Д15.14 (the user, 2026-12-11, the slider at its end: «вообще эффекта стекла не видно цвета обекта под ним»;
    shown the glass three ways over bright colours, they chose the first, «Вариант 1»): what lies under the glass
    is drawn more colourful - a red, a green, a blue thing under it are a red, a green, a blue glass, far apart -,
    and past the usual share the band widens to the slider's end: up to the usual share every colour of words
    reads at 4.5:1 as before; past it - the person's own choice of more see-through - the main words (text,
    text_soft) still do, the muted and the coloured ones read at 3:1 at the least. On the old code: the three
    glasses all but one dark colour."""
    from app.ui.theme import GLASS_DEFAULT

    steps = (0, 32, 64, 96, 128, 160, 192, 224, 255)
    unders = [(r, g, b) for r in steps for g in steps for b in steps]
    low, high = palette.liquid_band
    for top in (True, False):  # the glass's own colour, with its light at the top and without, lies in the band
        own = QColor(liquid(palette, QColor(palette.window).getRgb()[:3], 0, top=top)).getRgb()[:3]
        assert low <= brightness([linear(v / 255) for v in own]) <= high, (top, own)
    for share in range(10, 61, 5):
        for under in unders:
            for top in (True, False):
                ground = liquid(palette, under, share / 100, top=top)
                for ink in ("text", "text_soft", "muted", "link", "accent", "warn", "error", "ok"):
                    rows = {"glass": ground, "a row under the mouse": over(palette.item_hover, ground),
                            "a chosen row": over(palette.item_selected, ground)}  # fmt: skip
                    least = 4.5 if share <= GLASS_DEFAULT or ink in ("text", "text_soft") else 3.0
                    for name, at in rows.items():
                        found = contrast(getattr(palette, ink), at)
                        assert found >= least, f"{ink} on {name} over {under} at {share} %: {found:.2f}"
                for ink in ("text", "text_soft", "muted"):
                    least = 4.5 if share <= GLASS_DEFAULT or ink != "muted" else 3.0
                    found = contrast(getattr(palette, ink), over(palette.segment_track, ground))
                    assert found >= least, f"{ink} on a row of choices over {under} at {share} %: {found:.2f}"

    def apart(share):
        white, black = (QColor(liquid(palette, under, share)) for under in ((255,) * 3, (0,) * 3))
        return white.lightness() - black.lightness()

    assert min(apart(s) for s in (0.1, 0.35, 0.6)) >= 15, [apart(s) for s in (0.1, 0.35, 0.6)]
    # near the glass's own colour what is under it shows as it is: the window's own colour under it, at any share
    plain = QColor(palette.window).getRgb()[:3]
    for share in (0.1, 0.35, 0.6):
        own = [v / 255 for v in QColor(over(palette.frost, over(palette.frost_dim, palette.window))).getRgb()[:3]]
        mixed = [round((o + (u - o) * share) * 255) for o, u in zip(own, vivid(palette, plain), strict=True)]
        shown = QColor(liquid(palette, plain, share, top=False)).getRgb()[:3]
        assert all(abs(a - b) <= 1 for a, b in zip(shown, mixed, strict=True)), (share, shown, mixed)

    # the colour of what lies under the glass is seen (Д15.14): a red, a green and a blue thing under it at the
    # slider's end are three glasses far apart - each strongest in its own channel, well over the other two
    for n, thing in enumerate(((232, 72, 63), (63, 191, 107), (63, 143, 232))):
        shown = QColor(liquid(palette, thing, 0.6, top=False)).getRgb()[:3]
        others = [v for k, v in enumerate(shown) if k != n]
        assert shown[n] - max(others) >= 30, (thing, shown)


# Windows 11's Acrylic as measured on the probe's real screen shots over stripes of six colours (Design.md, Д7.4; the
# fit is 0.6-2.6 of 255 off): under the side panel's tint shows offset + gain * (saturation * behind + (1 -
# saturation) * behind's luminance), per channel, cut to 0-255. Its own tint follows the theme, dark or light
ACRYLIC = {True: ((59.3, 53.1, 50.6), 0.360, 2.35), False: ((140.1, 137.7, 131.8), 0.346, 2.45)}


def acrylic(behind, dark):
    offset, gain, saturation = ACRYLIC[dark]
    luminance = 0.2126 * behind[0] + 0.7152 * behind[1] + 0.0722 * behind[2]
    channels = (min(255, max(0, round(o + gain * (saturation * v + (1 - saturation) * luminance))))
                for o, v in zip(offset, behind, strict=True))  # fmt: skip
    return "#" + "".join(f"{v:02x}" for v in channels)


def tinted(colour, alpha):
    """An opaque colour of the palette as «rgba(…)» with this alpha - the side panel's tint at a share of the slider."""
    r, g, b = QColor(colour).getRgb()[:3]
    return f"rgba({r}, {g}, {b}, {alpha})"


@pytest.mark.parametrize("palette", [DARK, LIGHT], ids=["dark", "light"])
def test_the_side_panel_over_the_desktop_shows_it_and_its_main_words_read(palette):
    """Design.md, Д15.1 (the user's word, 2026-12-10: «из-за фона внизу не видно эффекта… под этой панелью нужно убрать
    фон приложение а сделать пустым»; their answer to the plan's question: «Да, делай»): drawn by graphics on Windows 11
    the side panel is its tint (desk_glass) over Windows' own glass - whatever lies behind the window, blurred - and the
    slider's share of that shows through. The rule that every colour of words reads at 4.5:1 over any colour behind the
    window left 19 % (Д7.4, problem 197) - «эффекта не видно»; the user chose the share. So: over any colour behind (a
    9×9×9 cube) the main words (text) read at 4.5:1 at every share of the slider, on the panel and on a row under the
    mouse; at the usual 35 % the softer ones (text_soft) too, there and on a row of choices, and every other colour of
    words at 3:1 at least. And the desktop shows: white and black behind the window differ on the panel by 25 steps of
    255 at 35 %, by more at 60 % than at 10 %."""
    steps = (0, 32, 64, 96, 128, 160, 192, 224, 255)
    cube = [(r, g, b) for r in steps for g in steps for b in steps]

    def panel(behind, share):
        return over(tinted(palette.desk_glass, 1 - share / 100), acrylic(behind, palette.dark))

    for share in range(10, 61, 5):
        for behind in cube:
            ground = panel(behind, share)
            for name, at in (("the panel", ground), ("a row under the mouse", over(palette.item_hover, ground))):
                found = contrast(palette.text, at)
                assert found >= 4.5, f"text on {name} over {behind} at {share} %: {found:.2f}"
    for behind in cube:
        ground = panel(behind, 35)
        rows = {"the panel": ground, "a row under the mouse": over(palette.item_hover, ground),
                "a row of choices": over(palette.segment_track, ground)}  # fmt: skip
        for name, at in rows.items():
            found = contrast(palette.text_soft, at)
            assert found >= 4.5, f"text_soft on {name} over {behind}: {found:.2f}"
        for ink in ("muted", "link", "accent", "warn", "error", "ok"):
            for name in ("the panel", "a row under the mouse"):
                found = contrast(getattr(palette, ink), rows[name])
                assert found >= 3, f"{ink} on {name} over {behind}: {found:.2f}"

    def apart(share):
        white, black = (QColor(panel(behind, share)).lightness() for behind in ((255,) * 3, (0,) * 3))
        return abs(white - black)

    assert apart(35) >= 25 and apart(60) > apart(35) > apart(10), [apart(s) for s in (10, 35, 60)]


# macOS's own glass under a Mac's side panel (Design.md, Д15.16) as the window server drew it on a Mac with Apple's
# chip, macOS 27.2 (measured 2026-12-11: NSGlassEffectView, regular, dark or light as AFO's theme, under the working
# copy's real window): a window of one plain colour of the screen right behind AFO's, the panel's own tint taken away,
# the picture read at the panel's free spot. Not the active window: 5×5×5 colours behind (each channel 0, 64, 128, 192,
# 255; red the outermost, as six hex digits each), read twice, in both orders. The active one: 3×3×3 (0, 128, 255).
# Between the points - straight lines: thirteen colours read apart lie within 5 of 255 of them. On the first of the
# light theme's passes 21 of the 125 came out about a fifth darker (no channel over 207), on the two later ones not:
# the later ones are here, and the words' rule is counted for a glass a fifth darker too (MAC_GLASS_DIMMED).
MAC_GLASS_STEPS, MAC_GLASS_COARSE, MAC_GLASS_DIMMED = (0, 64, 128, 192, 255), (0, 128, 255), 207 / 255
MAC_GLASS = {
    True: (
        "13131312125911119e1010e20f0fff084a080748480647870545c40443ff007400007137006f6f006da5006ada009000008c27008957"
        "0086860083b3009d00009919009541009169008e8e561010540f54530e98510dd94f0cff4545054343434141804040bb3e3ef4346d00"
        "326a323068682f659c2d63ce2486002283222180501f7d7d1e7aa8169200158e15148a3b138660118383950d0d930c4f910a918e09d1"
        "8c08ff7e40027b3e3e793c79763bb27439e965660063632d6161615e5e935c5cc34e7d004c7a1e4a774a48747445719c398700378311"
        "367f36347c58327878d10909ce084acb078ac806c8c505ffb23b00af3939ac3772a936a9a634de935e00905c288d5a5a8a578a8655b7"
        "74740071711a6e6e436b6b6b686891587c0055780e5375305071504d6e6eff0606ff0545ff0483fc03bff902f9e23600de3434da326b"
        "d631a0d32fd3bb5800b85524b35353b05181ac4eac956c009169168e663d8a63638660867171006e6e0c6a6a2b676748636363"
    ),
    False: (
        "9191918f8fc68d8dfb8b8bff8989ff7cb37c7ab1b178afe676adff74abff67d56765d39c63d1d161cfff5fcdff52f85250f5874ef3bc"
        "4cf1f149efff3dff3d3bff7239ffa737ffdc35ffffc28b8bc089c0be87f5bc84ffba82ffadad76abababa9a9e0a7a7ffa4a4ff98cf61"
        "96cd9694cbcb92c9ff8fc7ff83f14c81ef817fedb67cebeb7ae9ff6eff376cff6c6affa168ffd666fffff38484f182baef80efed7eff"
        "eb7cffdea76fdca5a5daa2dad8a0ffd59effc9c95ac7c78fc5c5c5c2c2fac0c0ffb4eb45b2e97ab0e7b0ade5e5abe3ff9fff319dff66"
        "9bff9b99ffd097ffffff7e7eff7cb3ff7ae8ff78ffff76ffffa069ff9e9eff9cd3ff9affff98fffac354f8c089f6bebef4bcf3f1baff"
        "e5e53fe3e374e1e0a9dedededcdcffd0ff2aceff5fccff95caffcac8fefeff7878ff76adff74e2ff72ffff70ffff9a63ff9898ff96cd"
        "ff94ffff92ffffbc4effba83ffb8b8ffb6edffb4ffffdf39ffdc6effdaa3ffd8d8ffd6ffffff24fefe59fcfc8efafac3f8f8f8"
    ),
}
MAC_GLASS_ACTIVE = {
    True: (
        "1e1e1e1a1aa21717ff017801007373006fe000a400009c45009595991313951095900dff6a6a006565656060c93d8e00398739358080"
        "ff0b0bff0887fe06fec25c00ba5757b352b379790072722e6c6c6c"
    ),
    False: (
        "9595959292ff8e8eff6fe36f6adfdf65dbff39ff3932ffaf2bfffffc8b8bf987f9f583ffd7d761d3d3d3ceceffa3ff249cff9c95ffff"
        "ff7f7fff7befff77ffffca51ffc5c5ffc0ffffff0affff86ffffff"
    ),
}


def _mac_points(digits, steps):
    colours = [tuple(int(digits[i + k : i + k + 2], 16) for k in (0, 2, 4)) for i in range(0, len(digits), 6)]
    return dict(zip([(r, g, b) for r in steps for g in steps for b in steps], colours, strict=True))


def _between(table, steps, behind):
    """A table over a grid of colours, at a colour between its points: straight lines along each of the three."""
    sides = []
    for value in behind:
        low = max(step for step in steps[:-1] if step <= value)
        high = steps[steps.index(low) + 1]
        sides.append(((low, 1 - (value - low) / (high - low)), (high, (value - low) / (high - low))))
    found = [0.0, 0.0, 0.0]
    for r, by_r in sides[0]:
        for g, by_g in sides[1]:
            for b, by_b in sides[2]:
                for k, part in enumerate(table[(r, g, b)]):
                    found[k] += by_r * by_g * by_b * part
    return found


def mac_glass(behind, dark, active=False, dimmed=1.0):
    """What macOS's glass shows under a Mac's side panel over this colour behind the window, as it was measured."""
    still = _mac_points(MAC_GLASS[dark], MAC_GLASS_STEPS)
    found = _between(still, MAC_GLASS_STEPS, behind)
    if active:  # measured at fewer points: what the active window adds to the other at them
        lit = _mac_points(MAC_GLASS_ACTIVE[dark], MAC_GLASS_COARSE)
        more = {at: tuple(a - b for a, b in zip(lit[at], still[at], strict=True)) for at in lit}
        found = [a + b for a, b in zip(found, _between(more, MAC_GLASS_COARSE, behind), strict=True)]
    return "#" + "".join(f"{min(255, max(0, round(v * dimmed))):02x}" for v in found)


@pytest.mark.parametrize("active", [False, True], ids=["not the active window", "the active window"])
@pytest.mark.parametrize("palette", [DARK, LIGHT], ids=["dark", "light"])
def test_a_macs_side_panel_over_macos_own_glass_shows_the_desktop_and_its_words_read(palette, active):
    """Design.md, Д15.16 (the user, 2026-12-11: «где liquid glass оно не работает нужно сделать жидкий стекло через сам
    мак»; of the plan's steps: «Да, шаги 1 и 2»): on a Mac with macOS 26 or later the side panel is its tint
    (desk_glass) over macOS's own glass, and the slider's share of that shows through - Д15.1's layout, the glass
    another. macOS's glass is not Windows' (it keeps the colour of what lies behind almost whole and holds its
    brightness in a narrow band), so Windows' rule is counted over it anew, with the glass as it was measured
    (MAC_GLASS): over any colour behind the window (a 9×9×9 cube) the main words read at 4.5:1 at every share of the
    slider, on the panel and on a row under the mouse; at the usual 35 % the softer ones too, there and on a row of
    choices, and every other colour of words at 3:1 at least; white and black behind the window differ on the panel by
    25 steps of 255 at 35 %, by more at 60 % than at 10 %; a red, a green and a blue thing behind it tint the panel
    each its own way. The words' part holds on a glass a fifth darker too - as the light theme's was once seen.
    That the real window's panel is this table: test_graphics.py, on a real Mac."""
    steps = (0, 32, 64, 96, 128, 160, 192, 224, 255)
    cube = [(r, g, b) for r in steps for g in steps for b in steps]

    def panel(behind, share, dimmed=1.0):
        glass = mac_glass(behind, palette.dark, active, dimmed)
        return over(tinted(palette.desk_glass, 1 - share / 100), glass)

    for dimmed in (1.0, MAC_GLASS_DIMMED):
        for share in range(10, 61, 5):
            for behind in cube:
                ground = panel(behind, share, dimmed)
                for name, at in (("the panel", ground), ("a row under the mouse", over(palette.item_hover, ground))):
                    found = contrast(palette.text, at)
                    assert found >= 4.5, f"text on {name} over {behind} at {share} %, glass x{dimmed:.2f}: {found:.2f}"
        for behind in cube:
            ground = panel(behind, 35, dimmed)
            rows = {"the panel": ground, "a row under the mouse": over(palette.item_hover, ground),
                    "a row of choices": over(palette.segment_track, ground)}  # fmt: skip
            for name, at in rows.items():
                found = contrast(palette.text_soft, at)
                assert found >= 4.5, f"text_soft on {name} over {behind}, glass x{dimmed:.2f}: {found:.2f}"
            for ink in ("muted", "link", "accent", "warn", "error", "ok"):
                for name in ("the panel", "a row under the mouse"):
                    found = contrast(getattr(palette, ink), rows[name])
                    assert found >= 3, f"{ink} on {name} over {behind}, glass x{dimmed:.2f}: {found:.2f}"

    def apart(share):
        white, black = (QColor(panel(behind, share)).lightness() for behind in ((255,) * 3, (0,) * 3))
        return abs(white - black)

    assert apart(35) >= 25 and apart(60) > apart(35) > apart(10), [apart(s) for s in (10, 35, 60)]
    # the colour of what lies behind the window is seen: over a red, a green and a blue thing the panel is strongest
    # in that thing's own channel - by 10 steps at least at the usual share, by more at the slider's end
    for n, thing in enumerate(((232, 72, 63), (63, 191, 107), (63, 143, 232))):
        ahead = []
        for share in (35, 60):
            shown = QColor(panel(thing, share)).getRgb()[:3]
            ahead.append(shown[n] - max(v for k, v in enumerate(shown) if k != n))
        assert ahead[1] > ahead[0] >= 10, (thing, ahead)


@pytest.mark.parametrize("active", [False, True], ids=["not the active window", "the active window"])
@pytest.mark.parametrize("palette", [DARK, LIGHT], ids=["dark", "light"])
def test_words_read_on_a_macs_window_in_the_middle_over_macos_own_glass(palette, active):
    """Design.md, Д15.17 (the user, 2026-12-11: «что насчёт окон в самом ПО у них нет liqiud glass»): on a Mac with
    Liquid Glass a window in the middle - the settings, a question - is the side panel's tint (desk_glass) over
    macOS's own glass, and under that glass lies the window's own picture - anything: a chat, a picture in the
    Studio. The window in the middle dims what is under it (scrim), the glass too, so the tint is thinner by that
    much: the slider's share of the glass shows, as through the panel. Its words keep the side panel's rule
    (Д15.1, Д15.16), counted over the glass as it was measured (MAC_GLASS), with any colour under it (a 9×9×9 cube):
    the main words at 4.5:1 at every share of the slider, on the window's ground and on a row under the mouse; at the
    usual 35 % the softer ones too, there and on a row of choices, and every other colour of words at 3:1 at least.
    A glass button on it (a question's «Отмена») keeps the buttons' rule over the desktop: its words and the softer
    ones at 4.5:1, a «dangerous» one's at 3:1. And what lies under the window shows: white and black under it differ
    on its ground by 25 steps of 255 at 35 %."""
    steps = (0, 32, 64, 96, 128, 160, 192, 224, 255)
    cube = [(r, g, b) for r in steps for g in steps for b in steps]

    veil = float(re.fullmatch(r"rgba\(.*,\s*([\d.]+)\)", palette.scrim).group(1))

    def ground(under, share):  # Frosted.qml: the tint is thinner by what the scrim dims already
        dimmed = over(palette.scrim, mac_glass(under, palette.dark, active))
        return over(tinted(palette.desk_glass, max(0.0, 1 - share / 100 / (1 - veil))), dimmed)

    for share in range(10, 61, 5):
        for under in cube:
            at = ground(under, share)
            for name, lit in (("the ground", at), ("a row under the mouse", over(palette.item_hover, at))):
                found = contrast(palette.text, lit)
                assert found >= 4.5, f"text on {name} over {under} at {share} %: {found:.2f}"
    for under in cube:
        at = ground(under, 35)
        rows = {"the ground": at, "a row under the mouse": over(palette.item_hover, at),
                "a row of choices": over(palette.segment_track, at)}  # fmt: skip
        for name, lit in rows.items():
            found = contrast(palette.text_soft, lit)
            assert found >= 4.5, f"text_soft on {name} over {under}: {found:.2f}"
        for ink in ("muted", "link", "accent", "warn", "error", "ok"):
            for name in ("the ground", "a row under the mouse"):
                found = contrast(getattr(palette, ink), rows[name])
                assert found >= 3, f"{ink} on {name} over {under}: {found:.2f}"
        fills = {"at rest, its top": over(palette.glass_button, at),
                 "at rest, its bottom": over(palette.glass_button_low, at),
                 "under the mouse": over(palette.item_hover, over(palette.glass_button, at))}  # fmt: skip
        for state, fill in fills.items():
            for ink, least in (("text", 4.5), ("text_soft", 4.5), ("error", 3)):
                found = contrast(getattr(palette, ink), fill)
                assert found >= least, f"{ink} on a glass button {state} over {under}: {found:.2f}"
    white, black = (QColor(ground(under, 35)).lightness() for under in ((255,) * 3, (0,) * 3))
    assert abs(white - black) >= 25, (white, black)


@pytest.mark.parametrize("active", [False, True], ids=["not the active window", "the active window"])
@pytest.mark.parametrize("palette", [DARK, LIGHT], ids=["dark", "light"])
def test_words_read_on_a_macs_menu_over_macos_own_glass(palette, active):
    """Design.md, Д15.18 (the user, 2026-12-12: «Да, сделай меню»): on a Mac with Liquid Glass a menu and a list
    under the capsule are the side panel's tint (desk_glass) at the slider's share over macOS's own glass, and under
    that glass lies whatever the menu hangs over - a chat, a picture in the Studio, the side panel with the desktop
    through it: any colour (a 9×9×9 cube). Nothing dims what is under a menu. The side panel's rule (Д15.1, Д15.16)
    is counted for what a menu shows, over the glass as it was measured (MAC_GLASS): the main words at 4.5:1 at every
    share of the slider, on the menu's ground and on a row under the mouse; at the usual 35 % the softer ones too,
    and every other colour of a menu's words - muted, faint, the accent, ok, warn, error - at 3:1 at least, on both.
    The chosen row is a colour of its own, not see-through: every colour of words on it at 4.5:1. And what lies under
    a menu shows: white and black under it differ on its ground by 25 steps of 255 at 35 %.
    The menus' window is never the active one - the glass in it was seen as in a window that is not (the probe,
    2026-12-12: within 4 of 255 of that table); the active window's table is counted all the same."""
    steps = (0, 32, 64, 96, 128, 160, 192, 224, 255)
    cube = [(r, g, b) for r in steps for g in steps for b in steps]

    def ground(under, share):  # MenuPopup.qml, CapsulePopup.qml: the tint alone, at the slider's share
        return over(tinted(palette.desk_glass, 1 - share / 100), mac_glass(under, palette.dark, active))

    for share in range(10, 61, 5):
        for under in cube:
            at = ground(under, share)
            for name, lit in (("the ground", at), ("a row under the mouse", over(palette.item_hover, at))):
                found = contrast(palette.text, lit)
                assert found >= 4.5, f"text on {name} over {under} at {share} %: {found:.2f}"
    for under in cube:
        at = ground(under, 35)
        for name, lit in (("the ground", at), ("a row under the mouse", over(palette.item_hover, at))):
            found = contrast(palette.text_soft, lit)
            assert found >= 4.5, f"text_soft on {name} over {under}: {found:.2f}"
            for ink in ("muted", "faint", "accent", "ok", "warn", "error"):
                found = contrast(getattr(palette, ink), lit)
                assert found >= 3, f"{ink} on {name} over {under}: {found:.2f}"
    for ink in ("text", "text_soft", "faint", "accent", "ok"):
        found = contrast(getattr(palette, ink), palette.item_selected)
        assert found >= 4.5, f"{ink} on the chosen row: {found:.2f}"
    white, black = (QColor(ground(under, 35)).lightness() for under in ((255,) * 3, (0,) * 3))
    assert abs(white - black) >= 25, (white, black)


@pytest.mark.parametrize("palette", [DARK, LIGHT], ids=["dark", "light"])
def test_words_read_on_a_glass_button_on_every_ground(palette):
    """Design.md, Д15.3 (the user's word, 2026-12-10: «все кнопки тоже должен быть из стекла»): a button's see-through
    glass - glass_button at its top, glass_button_low at its bottom - lies over whatever the button lies on: the
    window, a panel, a menu, a card, the side panel's glass, a dialog's frozen glass and liquid glass over white or
    black, the side panel over the desktop at the usual share. Its words - the ordinary button's, the input chip's
    softer ones, a «dangerous» one's - read on both at 4.5:1; under the mouse the glass is lit evenly, its top's fill
    under the row's tint (with the bottom's shade there a «dangerous» one's words fell to 4.3 in «День»), and they read
    there too. Over the desktop the panel's rule holds (Д15.1): the main and the softer words 4.5:1, a «dangerous»
    one's 3:1. The main button's words read on its lavender and on the darker lavender of its bottom: at rest, under
    the mouse, held down. On liquid glass past the usual share (Д15.14: the glass may be brighter there, the
    person's own choice) the same rule as over the desktop: at the slider's end a «dangerous» one's words 3:1."""
    grounds = {"window": palette.window, "panel": palette.panel, "popup": palette.popup, "card": palette.card,
               "glass": over(palette.glass, palette.window)}  # fmt: skip
    for under in ("#ffffff", "#000000"):
        grounds[f"frost over {under}"] = over(palette.frost, over(palette.frost_dim, under))
        behind = QColor(under).getRgb()[:3]
        grounds[f"liquid glass over {under}"] = liquid(palette, behind, 0.35)
        grounds[f"liquid glass at the slider's end over {under}"] = liquid(palette, behind, 0.6)
        grounds[f"the side panel over {under} behind the window"] = over(tinted(palette.desk_glass, 0.65),
                                                                         acrylic(behind, palette.dark))  # fmt: skip
    for name, ground in grounds.items():
        fills = {"at rest, its top": over(palette.glass_button, ground),
                 "at rest, its bottom": over(palette.glass_button_low, ground),
                 "under the mouse": over(palette.item_hover, over(palette.glass_button, ground))}  # fmt: skip
        for state, at in fills.items():
            for ink in ("text", "text_soft", "error"):
                found = contrast(getattr(palette, ink), at)
                weaker = name.startswith(("the side panel over", "liquid glass at the slider's end"))
                least = 3 if ink == "error" and weaker else 4.5
                assert found >= least, f"{ink} on a glass button {state} on {name}: {found:.2f}"
    for fill in (palette.accent_fill, palette.accent_hover, darker(palette.accent_hover, 1.15)):
        for ground in (fill, darker(fill, 1.14)):
            assert contrast(palette.on_accent, ground) >= 4.5, (fill, ground)


@pytest.mark.parametrize("palette", [DARK, LIGHT], ids=["dark", "light"])
def test_a_row_under_the_mouse_is_seen_on_every_ground_and_its_words_read(palette):
    """Design.md, Д1.9 (З43, found 2026-12-08): the row under the mouse was one colour on every ground - in «Ночь»
    `#272231` on a card `#262130`, 1.01:1, not seen; and since Д2.8 and Д3.7 nearly every row lies on a card. Now it is
    a see-through layer over whatever the row lies on: seen on each ground at 1.1:1 at least - the window, a panel, a
    menu, a card, the glass, a dialog's frozen glass over white or black - and its words read on it at 4.5:1. Not on a
    spot's middle: no row lies there (Д1.2б - the ground's own test checks the rows' places)."""
    grounds = {"window": palette.window, "panel": palette.panel, "popup": palette.popup, "card": palette.card,
               "glass": over(palette.glass, palette.window)}  # fmt: skip
    for under in ("#ffffff", "#000000", palette.window, palette.accent):
        grounds[f"frost over {under}"] = over(palette.frost, over(palette.frost_dim, under))
    for name, ground in grounds.items():
        lit = over(palette.item_hover, ground)
        assert contrast(lit, ground) >= 1.1, f"{name}: {contrast(lit, ground):.3f}"
        for ink in ("text", "text_soft", "muted", "faint", "link", "accent", "warn", "error", "ok"):
            found = contrast(getattr(palette, ink), lit)
            assert found >= 4.5, f"{ink} on a lit row on {name}: {found:.2f}"


@pytest.mark.parametrize("palette", [DARK, LIGHT], ids=["dark", "light"])
def test_words_read_on_a_row_of_choices_wherever_it_stands(palette):
    """Design.md, Д1.8: a row of choices is a track a step below its ground, the chosen one a light plate on it. On
    every ground a row stands on - the window, a panel, the glass, a card, a dialog's frozen glass over white or black -
    its words read at 4.5:1 on the track and on the plate, and the plate stands out from the track."""
    spot = over(palette.spot, palette.window)
    grounds = {"window": palette.window, "panel": palette.panel, "popup": palette.popup, "card": palette.card,
               "glass": over(palette.glass, palette.window), "glass on a spot": over(palette.glass, spot),
               "frost over white": over(palette.frost, over(palette.frost_dim, "#ffffff")),
               "frost over black": over(palette.frost, over(palette.frost_dim, "#000000"))}  # fmt: skip
    for name, ground in grounds.items():
        track = over(palette.segment_track, ground)
        for ink in ("text", "text_soft", "muted"):  # the chosen, the others, one with a tip (a filter has no track)
            found = contrast(getattr(palette, ink), track)
            assert found >= 4.5, f"{ink} on the track on {name}: {found:.1f}"
        assert contrast(palette.text, palette.segment_on) >= 4.5
        assert contrast(palette.segment_on, track) >= 1.25, name


def test_a_control_of_qts_own_is_not_left_with_its_colours():
    """Qt's Switch paints its words in the system's colour: near black, unreadable on the dark theme."""
    for path in Path("app/ui/qml").glob("*.qml"):
        source = path.read_text(encoding="utf-8")
        if re.search(r"^\s*Switch \{", source, re.MULTILINE):
            assert "component Switch" in source, path.name


def cut_labels(item, found):
    if item.isVisible():
        if item.metaObject().className().startswith(("PlainButton", "Chip")):
            found += [t.property("text") for t in texts_in(item) if t.property("truncated")]
        for child in item.childItems():
            cut_labels(child, found)
    return found


@pytest.mark.parametrize("size", [(1280, 820), (900, 560)], ids=["roomy", "narrowest"])
def test_ordinary_names_leave_every_button_its_whole_label(quick, size):
    app, root = quick.controller, quick.window.contentItem()
    quick.window.resize(*size)
    for step in (
        app.newChat,
        lambda: app.openChat("c1"),
        lambda: app.setMode("projects"),
        lambda: app.setMode("agent"),
    ):
        step()
        settle(quick)
        assert cut_labels(root, []) == []
    sheets = [o for o in quick.window.findChildren(QObject) if o.inherits("QQuickDrawer") or o.property("windowSheet")]
    for sheet in sheets:  # the inspector's and the windows in the middle (Д3.4)
        if sheet.metaObject().className().startswith("HistorySheet"):
            continue
        open_popup(quick, sheet)
        settle(quick)
        assert cut_labels(sheet.property("contentItem"), []) == [], sheet.metaObject().className()
        QMetaObject.invokeMethod(sheet, "close")
        wait_until(lambda s=sheet: not s.property("visible"))


def test_the_command_palette_ends_inside_the_narrowest_window(quick):
    quick.window.resize(900, 560)
    palette = quick.window.findChild(QObject, "palette")
    open_popup(quick, palette)
    settle(quick)
    assert box(palette.property("background")).bottom() <= 560


def scrolls_down(item):
    while item is not None:
        if item.inherits("QQuickFlickable") and item.property("contentHeight") > item.height() + 1:
            return True
        item = item.parentItem()
    return False


def below(item, bottom, found):
    """Words or a button past the window's bottom edge that nothing scrolls into sight: out of reach."""
    if not item.isVisible() or item.opacity() == 0:
        return found
    name = item.metaObject().className()
    pressed = name.startswith(("PlainButton", "Chip", "IconButton"))
    shown = pressed or (name.startswith("QQuickText") and item.property("text"))
    if shown and box(item).bottom() > bottom + 1 and not scrolls_down(item):
        found.append(item.objectName() or str(item.property("text"))[:40])
    for child in item.childItems():
        below(child, bottom, found)
    return found


@pytest.fixture
def every_kind(qapp):  # noqa: F811
    """The window with a video model too: the Studio's three kinds each have their form."""
    from app.ui.main import QuickApp

    window = QuickApp(qapp, data_paths().ensure(), connect=False)
    client = FakeClient()
    client.visual_videos = [{"model_id": "ltx", "name": "LTX-2.5", "tier": "video", "size": 768, "steps": 8,
                             "cfg": 1.0, "modes": ["text"], "clip": {"fps": 24, "step": 8}}]  # fmt: skip
    for program in client.program_list:
        program["fresh"] = False  # the question about a new program would cover the screens
    window.controller.attach(client, start_events=False)
    wait_until(lambda: not window.controller.bg.busy)
    yield window
    window.close()


def test_every_mode_holds_together_in_the_narrowest_window(every_kind):
    """Design.md, Д4.5 (З15, З19, З21): in the smallest window (900×560) each mode's input and what stands over it do
    not run into each other, no words leave the window, nothing to press lies under its bottom edge out of reach, and
    every button keeps its whole label. Real QML.
    Д15.7 (the user, 2026-12-10, of the film's form: «не правильный боковой панел перекрутка не правильно сложано»): a
    form's scroll bar stands in a lane of its own, right of its fields - it lay over their right ends."""
    from PySide6.QtCore import QPointF

    quick = every_kind
    app, window = quick.controller, quick.window
    root = window.contentItem()
    window.resize(900, 560)
    window.show()
    wait_until(lambda: root.width() == 900 and root.height() == 560)
    settle(quick)
    QTest.qWait(600)  # the window's first moments: the first press goes to the popups' layer

    def whole(where):
        settle(quick)
        assert outside(root, 900, []) == [], where
        assert below(root, 560, []) == [], where
        assert cut_labels(root, []) == [], where

    def top(item):
        return item.mapToItem(root, QPointF(0, 0)).y()

    def bottom(item):
        return item.mapToItem(root, QPointF(0, item.height())).y()

    def lane(flick, where):
        bar = next(c for c in flick.childItems() if c.inherits("QQuickScrollBar"))
        fields = flick.property("contentItem").childItems()[0]
        assert fields.height() > flick.height(), where  # it scrolls here: the bar is in sight
        assert box(bar).left() >= box(fields).right(), where

    # «Чаты»: the approval card ends above the input, folded and opened (З15: it covered the chat and the input)
    opened(app)
    composer, card = item_named(root, "composer"), window.findChild(QObject, "chatApprovalCard")
    wait_until(lambda: card.isVisible() and card.property("height") > 0)
    whole("chats")
    assert bottom(card) <= top(composer)
    card.setProperty("details", True)
    whole("chats, the card opened")
    assert bottom(card) <= top(composer) and item_named(card, "approvalComment").isVisible()
    card.setProperty("details", False)

    # «Проекты»: the overview, then a file - its name whole beside the marks (З19: «src….py» beside seven)
    app.setMode("projects")
    app.projects.openProject("p1")
    whole("the project's overview")
    app.projects.openFile("src/app.py")
    head = item_named(root, "fileHead")
    wait_until(lambda: head.isVisible())
    whole("a file")
    names = [t for t in texts_in(head) if "app.py" in t.property("text")]
    assert names and not any(t.property("truncated") for t in names)

    # «Агент»: a new task - the examples end above the input (З21: they ran into it)
    app.setMode("agent")
    app.autonomy_view.newTask()
    whole("a new task")
    examples, input_ = item_named(root, "agentForm"), item_named(root, "agentComposer")
    assert examples.isVisible() and bottom(examples) <= top(input_)
    app.autonomy_view.select("auto1")
    whole("a task")

    # «Студия»: each kind's form - its main button in sight above the machine's card; then the director's
    app.setMode("studio")
    studio = window.findChild(QObject, "studioView")
    wait_until(lambda: studio.property("visible") and not app.bg.busy)
    machine = item_named(root, "loadedModelCard")
    for kind in ("picture", "video", "audio"):
        app.visual_view.setMode(kind)
        wait_until(lambda k=kind: app.visual_view.mode == k and not app.bg.busy)
        whole(kind)
        form = item_named(studio, "studioForm")
        assert bottom(form) <= top(machine), kind
        lane(item_named(studio, "formFlick"), kind)
    T.click(window, T.item_saying(item_named(studio, "studioKind"), "Режиссёр"))
    director = item_named(studio, "directorView")
    wait_until(lambda: director.isVisible() and not app.bg.busy)
    whole("the director")
    assert bottom(item_named(director, "filmForm")) <= top(machine)
    lane(item_named(director, "filmFlick"), "the director")
    assert quick.warnings == []
