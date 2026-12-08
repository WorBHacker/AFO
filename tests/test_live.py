"""«Живые элементы» (Design.md, Д10): their drawings as frames (app/ui/live.py), the one clock that steps them, the
moves and springs they take by name."""

import time

import pytest
from PySide6.QtCore import QEvent, QObject, QPointF, QSize, Qt, QUrl
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app import palette
from app.ui import live
from app.ui.theme import Theme
from common.paths import data_paths
from tests.test_ui import qapp, wait_until  # noqa: F401 - the qapp fixture

RED = "#ff0000"


@pytest.fixture
def ring():
    """A drawing of this test: a dot going round a ring of eight places, resting on the fourth."""

    @live.drawing("test-ring", 8, still=3, cached=True, speed=20)
    def draw(painter, side, frame, level, colours, more):
        painter.setPen(QColor(0, 0, 0, 0))
        painter.setBrush(colours[0])
        painter.drawEllipse(int(side * frame / 8), 0, side // 8, side // 8)

    yield "test-ring"
    live.DRAWINGS.pop("test-ring", None)
    live._kept.cache_clear()


def seen(image, colour=RED) -> int:
    want = QColor(colour)
    return sum(
        image.pixelColor(x, y).alpha() > 200 and image.pixelColor(x, y).red() == want.red()
        for y in range(image.height())
        for x in range(image.width())
    )


def test_a_living_elements_move_and_spring_are_names_and_stand_still_where_less_motion_is_asked(qapp):  # noqa: F811
    """Д10.0: a word changed letter by letter 330 ms, the step between letters or rows 30; springs by name - none of
    them a number in a screen. Less motion asked: the moves are 0."""
    moving, still = Theme("dark", "on"), Theme("dark", "off")
    assert (moving.move.property("morph"), moving.move.property("stagger")) == (330, 30)
    assert (still.move.property("morph"), still.move.property("stagger")) == (0, 0)
    assert set(moving.property("spring")) == {"soft", "bouncy"} == set(palette.SPRINGS)
    assert all({"spring", "damping"} == set(s) for s in moving.property("spring").values())


def test_a_drawing_is_served_as_frames_and_one_that_comes_round_is_drawn_once(qapp, ring):  # noqa: F811
    assert live.parse("orb/12/40?b8a4e3-f3ede2") == ("orb", 12, 40, ("#b8a4e3", "#f3ede2"), ())
    assert live.parse("dots/3?") == ("dots", 3, -1, ("#888888",), ())
    assert live.parse("orb/1/-1/20/-1/x?ffffff") == ("orb", 1, -1, ("#ffffff",), (20, -1, -1))  # the drawing's own
    provider = live.LiveProvider()
    first = provider.requestImage(f"{ring}/2?ff0000", QSize(), QSize(64, 64))
    assert (first.width(), first.height()) == (64, 64) and seen(first) > 20
    other = provider.requestImage(f"{ring}/5?ff0000", QSize(), QSize(64, 64))
    assert other.pixelColor(8 * 2 + 4, 4) != other.pixelColor(8 * 5 + 4, 4)  # the dot has gone on
    assert provider.requestImage(f"{ring}/10?ff0000", QSize(), QSize(64, 64)).cacheKey() == first.cacheKey()
    nothing = provider.requestImage("no-such/1?ff0000", QSize(), QSize(32, 32))
    assert seen(nothing) == 0 and nothing.width() == 32  # a name not known: an empty square, not a fall


def test_the_clock_steps_at_the_highest_rate_asked_and_stands_when_nothing_goes(qapp):  # noqa: F811
    clock = live.Live()
    assert not clock._timer.isActive()
    clock.going(11, True)
    assert clock._timer.isActive() and clock._timer.interval() == 91
    clock.going(30, True)  # the orb on graphics as well: the faster rate
    assert clock._timer.interval() == 33
    before = clock.property("time")
    end = time.monotonic() + 0.3
    while time.monotonic() < end:
        QApplication.processEvents()
    assert clock.property("time") > before + 150  # milliseconds of the clock
    clock.going(30, False)
    assert clock._timer.interval() == 91
    clock.going(11, False)
    assert not clock._timer.isActive()
    clock.going(11, False)  # told twice: it stays standing, no rate below nothing
    clock.going(12, True)
    assert clock._timer.interval() == 83
    assert (clock.fps("orb"), clock.fps("figure"), clock.fps("dots")) == (12, 10, 11)  # the processor draws here


def test_the_orb_is_drawn_turning_lit_filled_its_figures_and_mark_of_particles_and_answering_the_mouse(qapp):  # noqa: F811
    """Д10.1, Д10.1б: the orb's frames - a ball of points that turns (its frames differ), lit on one edge in the second
    colour; its percent fills it from the bottom (more of the lower half at 90 than at 10). The percent and the mark
    are its particles (the user's word, «из этих маленьких частиц»): bright points where «45%» and the camera stand,
    still on the ball while they gather; a figure that stays is not gathered anew. Near the cursor the points give way;
    a press throws them out past the ball. Failed, the points lie at the bottom."""
    from app.ui.live import FAILED, frame_image
    from app.ui.theme import load_fonts

    load_fonts()
    lavender, cream = ("#b8a4e3", "#f3ede2")
    gathered = (20, -1, 1, -1, -1, 0)  # a camera; no mouse

    def image(level, more=gathered, frame=0):
        return frame_image("orb", frame, level, (lavender, cream), 200, more)

    def drawn(picture, top, bottom, left=0, right=200):
        return sum(picture.pixelColor(x, y).alpha() > 60 for y in range(top, bottom) for x in range(left, right, 2))

    def bright(picture, top, bottom, left=0, right=200):
        seen = (picture.pixelColor(x, y) for y in range(top, bottom) for x in range(left, right))
        return sum(c.alpha() > 200 and c.red() > 225 and c.green() > 215 for c in seen)

    turning = {bytes(frame_image("orb", f, 40, (lavender, cream), 120, gathered).constBits()) for f in (0, 30, 60)}
    assert len(turning) == 3
    assert drawn(image(90), 125, 170) > drawn(image(10), 125, 170) * 1.3  # filled from the bottom
    lit = image(40)
    assert bright(lit, 60, 140, 28, 60) > 0  # the left edge, lit in cream

    figures, mark = (78, 102, 60, 140), (118, 145, 82, 120)  # where «45%» and the camera under it stand
    shown, nothing = image(45), image(-1, (20, -1, 0, -1, -1, 0))
    assert bright(shown, *figures) > 3 * bright(nothing, *figures) + 20  # the figures, of bright particles
    assert bright(shown, *mark) > 3 * bright(image(45, (20, -1, 0, -1, -1, 0)), *mark) + 10  # the camera
    coming = image(45, (0, -1, 1, -1, -1, 0))  # just begun: its particles still on the ball
    assert bright(coming, *figures) < bright(shown, *figures) / 2
    staying = image(46, (0, 45, 1, -1, -1, 0))  # 45 → 46: «4» and «%» stay, «6» gathers
    assert bright(staying, 78, 102, 60, 85) > bright(coming, 78, 102, 60, 85) * 2

    near = (90, 110, 90, 110)  # round the middle
    touched = image(45, (20, -1, 1, 50, 50, 0))
    assert drawn(touched, *near) < drawn(shown, *near) / 2  # under the cursor the points have given way
    thrown = image(45, (20, -1, 1, -1, -1, 20))
    beyond = sum(drawn(p, 0, 12) + drawn(p, 188, 200) for p in (thrown,))
    assert beyond > sum(drawn(p, 0, 12) + drawn(p, 188, 200) for p in (shown,)) + 30  # thrown out past the ball
    assert drawn(image(FAILED), 0, 120) == 0 and drawn(image(FAILED), 150, 200) > 200


def test_the_studio_and_the_director_show_the_work_as_the_orb_with_its_percent_and_its_mark(qapp):  # noqa: F811
    """Д10.1, the user's word («для видео и картинки… внутри сферы прогресс работы и мелком появляется иконка
    видеокамеры»): while a video is made on the Studio's empty canvas, the orb stands in place of the scene - its
    percent in it, the camera under it, the line over the canvas gone into it; a model loading, no percent. It did not
    come out: the orb settles in the error's colour. Done: it goes. «Режиссёр» shooting its scenes: the film's orb."""
    from app.ui.main import QuickApp
    from tests.test_ui import FakeClient, film_scenes, item_named, send

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        client.visual_videos = [{"model_id": "wan", "name": "Wan2.2 TI2V 5B Turbo", "tier": "video", "size": 832,
                                 "steps": 4, "cfg": 1.0, "modes": ["text"]}]  # fmt: skip
        for program in client.program_list:
            program["fresh"] = False
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view, window = app.visual_view, quick.window
        view.open("рыжая лиса")
        app.openUi("draw")
        wait_until(lambda: not app.bg.busy and view.hasModels and view.hasVideo)
        view.setMode("video")
        window.show()
        root = window.contentItem()
        orb, scene = item_named(root, "visualOrb"), item_named(root, "visualScene")
        assert not orb.property("visible") and scene.property("visible")  # nothing goes: the scene of what will be

        view.draw()
        wait_until(lambda: not app.bg.busy and client.visual_calls)
        video = {**client.visual_jobs_list[0], "status": "running"}
        app.on_event({"type": "visual.changed", "payload": {"job": video}})
        wait_until(lambda: orb.property("visible") and orb.property("opacity") == 1)
        assert orb.property("active") and not scene.property("visible")
        picture = item_named(orb, "orbImage")
        assert orb.property("percent") == -1 and picture.property("level") == -1  # loading: no percent
        assert more(picture)[2] == 1  # the camera, of particles
        source = item_named(picture, "liveImage").property("source").toString()
        assert source.startswith("image://live/orb/") and "/-1/" in source
        app.on_event({"type": "visual.progress", "payload": {"id": video["id"], "step": 3, "steps": 20,
                                                              "seconds": 30.0, "preview": ""}})  # fmt: skip
        wait_until(lambda: picture.property("level") == 15 and more(picture)[0] == 20)  # gathered
        app.on_event({"type": "visual.progress", "payload": {"id": video["id"], "step": 4, "steps": 20,
                                                              "seconds": 40.0, "preview": ""}})  # fmt: skip
        wait_until(lambda: picture.property("level") == 20)
        assert orb.property("before") == 15  # its figures that stay, stay
        window.grabWindow()
        middle = orb.mapToScene(QPointF(orb.property("width") / 2, orb.property("height") / 2))
        QTest.mouseMove(window, middle.toPoint())
        wait_until(lambda: more(picture)[3] >= 0)  # the cursor over it, read at the clock's tick
        assert abs(more(picture)[3] - 50) < 5 and abs(more(picture)[4] - 50) < 5
        assert picture.property("fps") == app_live_fps(quick, "orb-touched")
        QTest.mousePress(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, middle.toPoint())
        wait_until(lambda: more(picture)[5] > 10)  # a press throws the particles out
        QTest.mouseRelease(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, middle.toPoint())
        wait_until(lambda: more(picture)[5] == 0, timeout=3)  # and they spring back

        failed = {**video, "status": "failed", "error": "движок упал"}
        app.on_event({"type": "visual.changed", "payload": {"job": failed}})
        wait_until(lambda: orb.property("failed") and not orb.property("active"))
        assert orb.property("visible") and item_named(orb, "orbImage").property("level") == -2
        assert item_named(root, "visualCanvasText").property("text").endswith("движок упал")
        app.on_event({"type": "visual.changed", "payload": {"job": {**video, "status": "cancelled"}}})
        wait_until(lambda: not orb.property("visible") and scene.property("visible"))  # it went: the scene again

        films = app.film_view
        films.setKind("director")
        lamp = client.new_film({"idea": "Ролик о латунной лампе", "seconds": 15})["film"]
        films.load()
        wait_until(lambda: not app.bg.busy and films.hasFilm)
        send(app, "film.changed", {"film": {**lamp, "status": "filming", "updated_at": "2026-12-08T10:00:00.000Z",
                                            "scenes": film_scenes("done", "filming", "new", "new")}})  # fmt: skip
        wait_until(lambda: not app.bg.busy and films.state == "filming")
        film_orb = item_named(root, "filmOrb")
        wait_until(lambda: film_orb.property("visible") and film_orb.property("active"))
        assert not item_named(root, "filmScene").property("visible")
        assert more(item_named(film_orb, "orbImage"))[2] == 1  # the camera
        assert film_orb.property("percent") == 25 and item_named(film_orb, "orbImage").property("level") == 25
        assert quick.warnings == []
    finally:
        quick.close()


def app_live_fps(quick, name: str) -> int:
    return quick.live.fps(name)


def more(item) -> list:
    """A LiveImage's own numbers (a QML array comes to Python as a QJSValue)."""
    value = item.property("more")
    return value.toVariant() if hasattr(value, "toVariant") else list(value)


def made(quick, source: str):
    """A QML item of the window's engine (its Theme, its Live), put into the window."""
    from PySide6.QtQml import QQmlComponent

    from app.ui.main import QML_DIR

    component = QQmlComponent(quick.engine)
    component.setData(
        f'import QtQuick\nimport "{QUrl.fromLocalFile(str(QML_DIR)).toString()}"\n{source}'.encode(), QUrl()
    )
    item = component.create()
    assert item is not None, component.errors()
    item.setParentItem(quick.window.contentItem())
    MADE.append(component)  # gone with its component: kept while the test runs
    return item


MADE: list = []


def test_a_progress_button_says_its_work_in_itself_and_its_cross_stops_it(qapp):  # noqa: F811
    """Д10.2 (the user's example «Micro progress button»): a click - its word changes letter by letter, the letters
    both words begin with staying; going, a glow inside it as far as the work has come and a round «×» beside it that
    stops it (Esc as well); paused - the glow in the warning's colour, «Пауза»; done - «Готово ✓» for a moment, the
    «×» gone; failed - «Повторить», and a click asks again."""
    from app.ui.main import QuickApp
    from tests.test_ui import click, item_named

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, window = quick.controller, quick.window
        app.setMotion("on")
        window.show()
        button = made(quick, 'ProgressButton { x: 40; y: 300; word: "Скачать"; goingWord: "Скачивается"; '
                             'cancelName: "testStop"; property string said; onStarted: said += "start "; '
                             'onCancelled: said += "stop "; onRetried: said += "again " }')  # fmt: skip
        window.grabWindow()
        morph, cross = item_named(button, "progressWord"), item_named(button, "testStop")
        assert button.property("text") == "Скачать" and not cross.isVisible()
        click(window, button)
        assert button.property("said") == "start "
        button.setProperty("phase", "going")
        button.setProperty("percent", 40)
        assert button.property("text") == "Скачивается"
        assert (morph.property("kept"), morph.property("gone")) == (4, "ать")  # «Скач» stays, «ать» melts
        wait_until(lambda: cross.isVisible() and cross.property("scale") > 0.99)
        glow = item_named(button, "progressGlow")
        wait_until(lambda: abs(glow.property("width") - 0.4 * button.property("capsuleWidth")) < 1.5)
        assert QColor(button.property("glowColour")) == QColor(app.theme.p["accent"])
        click(window, cross)
        assert button.property("said") == "start stop "
        button.forceActiveFocus()
        QTest.keyClick(window, Qt.Key.Key_Escape)
        assert button.property("said") == "start stop stop "

        button.setProperty("phase", "paused")
        assert button.property("text") == "Пауза" and QColor(button.property("glowColour")) == QColor(
            app.theme.p["warn"]
        )
        button.setProperty("phase", "going")
        button.setProperty("finished", True)  # it came out: «Готово ✓», the glow to the edge, the cross goes
        assert button.property("lingering") and button.property("text") == "Готово ✓"
        wait_until(lambda: not cross.isVisible())
        wait_until(lambda: not button.property("lingering"), timeout=3)
        button.setProperty("phase", "failed")
        assert button.property("text") == "Повторить"
        click(window, button)
        assert button.property("said").endswith("again ")

        app.setMotion("off")  # less motion: the new word at once, nothing melting
        button.setProperty("phase", "idle")
        assert morph.property("gone") == "" and morph.property("kept") == len("Скачать")
        assert quick.warnings == []
    finally:
        app.setMotion("system")
        quick.close()


def test_a_part_of_sound_is_fetched_and_stopped_in_its_button(qapp):  # noqa: F811
    """Д10.2 in the Studio's «Аудио»: the part this kind needs - «Скачать» is the button that then says
    «Скачивается», its glow as far as the part has come; its «×» stops it (it was a second button, «Стоп»); come, it
    says «Готово ✓» a moment and goes."""
    from PySide6.QtCore import QObject

    from app.ui.main import QuickApp
    from tests.test_ui import FakeClient, click, item_named

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, window = quick.controller, quick.window
        client = FakeClient()
        for one in client.program_list:
            one["fresh"] = False
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view = app.visual_view
        app.openUi("draw")
        window.resize(1400, 900)
        window.show()
        studio = window.findChild(QObject, "studioView")
        wait_until(lambda: studio.property("visible") and not app.bg.busy and view.hasModels)
        view.pickMode("audio")
        wait_until(lambda: view.mode == "audio" and not app.bg.busy)
        window.grabWindow()
        get = item_named(studio, "audioGetPart")
        assert get.isVisible() and get.property("text") == "Скачать"
        click(window, get)
        wait_until(lambda: not app.bg.busy and client.part_calls[-1] == ("sound", "voice", False))
        app.on_event({"type": "sound.changed", "payload": client.sound()})
        client.sound_state["parts"][0].update(got=client.sound_state["parts"][0]["total"] // 2)
        app.on_event({"type": "sound.changed", "payload": client.sound()})
        wait_until(lambda: get.property("text") == "Скачивается" and get.property("percent") == 50)
        stop = item_named(get, "audioStopPart")
        wait_until(lambda: stop.isVisible() and stop.property("scale") > 0.99)
        click(window, stop)
        wait_until(lambda: not app.bg.busy and ("stop", "voice") in client.sound_calls)

        client.install_sound("voice")  # again, and it comes
        app.on_event({"type": "sound.changed", "payload": client.sound()})
        wait_until(lambda: get.property("phase") == "going")
        client.sound_state["parts"][0].update(state="ready")
        app.on_event({"type": "sound.changed", "payload": client.sound()})
        wait_until(lambda: get.property("text") == "Готово ✓")
        wait_until(lambda: not get.isVisible(), timeout=3)
        assert quick.warnings == []
    finally:
        quick.close()


def test_a_living_drawing_in_the_window_goes_on_the_clock_and_rests_unseen_or_still(qapp, ring):  # noqa: F811
    """LiveImage.qml: going and seen, it shows the frame of the clock's time at its rate and the clock steps; the
    window hidden, the element not shown, less motion asked - it rests on its frame and the clock stands."""
    from PySide6.QtQml import QQmlComponent

    from app.ui.main import QML_DIR, QuickApp

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, window, clock = quick.controller, quick.window, quick.live
        app.setMotion("on")
        window.show()
        source = (
            f'import QtQuick\nimport "{QUrl.fromLocalFile(str(QML_DIR)).toString()}"\n'
            f'LiveImage {{ width: 32; height: 32; picture: "{ring}"; fps: 25; running: true; colours: ["{RED}"] }}'
        )
        component = QQmlComponent(quick.engine)
        component.setData(source.encode(), QUrl())
        element = component.create()
        assert element is not None, component.errors()
        element.setParentItem(window.contentItem())
        wait_until(lambda: clock._timer.isActive() and clock._timer.interval() == 40)  # at its 25 a second
        frames = set()
        end = time.monotonic() + 0.6
        while time.monotonic() < end:
            QApplication.processEvents()
            assert element.property("frame") == (clock.property("time") * 20 // 1000) % 8  # its own speed
            frames.add(element.property("frame"))
        assert len(frames) > 3
        picture = element.findChild(QObject, "liveImage")
        assert picture.property("source").toString().startswith(f"image://live/{ring}/")

        window.hide()  # in the tray: it rests, the clock stands
        wait_until(lambda: not clock._timer.isActive())
        assert element.property("frame") == 3
        window.show()
        wait_until(lambda: clock._timer.isActive())
        element.setProperty("visible", False)
        wait_until(lambda: not clock._timer.isActive())
        element.setProperty("visible", True)
        wait_until(lambda: clock._timer.isActive())
        app.setMotion("off")  # less motion: it rests
        wait_until(lambda: not clock._timer.isActive())
        assert element.property("frame") == 3
        app.setMotion("on")
        wait_until(lambda: clock._timer.isActive())
        element.deleteLater()  # gone: the clock is told
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        wait_until(lambda: not clock._timer.isActive())
        assert quick.warnings == []
    finally:
        app.setMotion("system")
        quick.close()
