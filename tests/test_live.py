"""«Живые элементы» (Design.md, Д10): their drawings as frames (app/ui/live.py), the one clock that steps them, the
moves and springs they take by name."""

import gc
import itertools
import json
import math
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QSize, Qt, QUrl
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app import palette
from app.ui import live
from app.ui.theme import Theme
from common.paths import data_paths
from tests.test_ui import qapp, wait_until  # noqa: F401 - the qapp fixture

RED = "#ff0000"
PROJECT_ROOT = Path(__file__).resolve().parent.parent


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


def test_each_step_of_the_clock_moves_a_drawing_by_the_rates_whole_share_whatever_the_wall_clock_says(qapp):  # noqa: F811
    """Design.md, Д15.19 (the user, 2026-12-12, of the orbs in the Mac's window: «нужно оптимизировать орбитальные
    шары всех видов как будто они дёрганные»). The clock's time is its steps': a step moves it by a second by the
    rate, whole. So a drawing of 30 frames a second shown 30 times a second moves one frame a step, every step, a
    thousand steps on, however near one another or far apart the steps come; shown 15 times a second - two frames;
    at the processor's 12 - two and three by turns. A rate changed, the time goes on from where it stood. The frame
    is read off the time as the window reads it (LiveImage.qml).
    On the code before the time was the wall clock's: a timer of 32-33 ms against frames of 33.3 showed one frame
    twice about every second and now and then jumped over one (measured in the Mac's window on Metal: 8 frames
    twice and one jumped in 6 s) - here, steps one right after another all stood on one frame."""
    clock = live.Live()

    def frames(steps, speed=30):
        shown = []
        for _ in range(steps):
            clock._step()
            shown.append(math.floor(clock.property("time") * speed / 1000 + 0.000001))  # LiveImage.qml's own
        return shown

    def moved(shown):
        return [b - a for a, b in itertools.pairwise(shown)]

    clock.going(30, True)
    at_30 = frames(1000)
    assert moved(at_30) == [1] * 999
    time.sleep(0.12)  # the window stood: the drawing waited with it, and goes on from where it was
    assert frames(1) == [at_30[-1] + 1]
    clock.going(15, True)  # one more element, a slower one: the clock keeps the faster rate
    assert frames(1) == [at_30[-1] + 2]
    clock.going(30, False)  # the field alone, 15 times a second: two frames a step
    before = clock.property("time")
    at_15 = frames(300)
    assert at_15[0] == at_30[-1] + 4 and moved(at_15) == [2] * 299
    assert clock.property("time") == pytest.approx(before + 300 * 1000 / 15)
    clock.going(12, True)
    clock.going(15, False)  # the processor's orb: two and a half frames a step - two and three by turns
    by_turns = moved([at_15[-1], *frames(200)])
    assert set(by_turns) == {2, 3} and all(a + b == 5 for a, b in zip(by_turns[::2], by_turns[1::2], strict=True))
    clock.going(12, False)
    assert not clock._timer.isActive()


CLOCKS_TIMER = """
import sys
from PySide6.QtGui import QGuiApplication
app = QGuiApplication([])
from app.ui import graphics
graphics.use(graphics.Drawing(*{"cpu": ("cpu", -1, ""), "graphics": ("integrated", 0, "")}[sys.argv[1]]))
from app.ui import live
clock = live.Live()
print(clock._timer.timerType().name, clock.fps("orb"), clock.fps("field"))
"""


@pytest.mark.parametrize(
    ("drawn", "said"),
    [
        ("graphics", "PreciseTimer 30 15"),
        ("cpu", "PreciseTimer 12 8" if sys.platform == "win32" else "CoarseTimer 12 8"),
    ],
)
def test_where_graphics_draw_the_window_the_clocks_timer_is_a_precise_one(drawn, said):
    """Д15.19: graphics show 30 of a drawing's frames a second, and a step a few milliseconds early or late is seen
    there - the clock's timer is a precise one (an ordinary one on Windows steps in sixteenths of a second's
    hundred: 31 ms, then 47). Where the processor draws, 8 to 12 times a second, the timer is the one it was: what
    a precise one costs there was not measured. The rates are the place's, as they were.
    On the code before: the ordinary timer everywhere.
    On Windows the processor's clock has a precise timer too (measured there, 2026-12-12; the user, asked: «Да,
    точный»): Windows' ordinary one steps by 15.6 ms - every 93.8 ms for the 83 asked - and with the time being
    the steps' own the orb and the figure went a tenth slower than meant (10.7 steps a second of 12). With a
    precise one: 12.0. On the code before: the ordinary timer where the processor draws, on Windows too."""
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    done = subprocess.run([sys.executable, "-c", CLOCKS_TIMER, drawn], cwd=PROJECT_ROOT, capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=60, env=env)  # fmt: skip
    assert done.returncode == 0, done.stderr[-2000:]
    assert done.stdout.strip().splitlines()[-1] == said


def test_pythons_collector_waits_while_a_frame_is_drawn(qapp):  # noqa: F811
    """Д15.19: the orb makes a point for each of its thousands of particles, and all of them live till the frame's
    end. Python's collector, woken by their number in the middle of the frame, found nothing to take and counted
    each waking - and every few seconds went through all the program's memory for it: the window stood 50 ms, a
    frame and a half of the orb's (measured in the Mac's window: one such stop in 6 s, the step 60 ms long instead
    of 11). While a frame is drawn the collector waits: no waking in six frames of the orb; and it is switched on
    again after - unless it was off before the frame, which a frame does not undo.
    On the code before: the collector woke in every frame."""
    from app.ui.live import frame_image
    from app.ui.theme import load_fonts

    load_fonts()
    two = ("#b8a4e3", "#f3ede2")
    woken = []

    def seen_waking(phase, info):
        if phase == "start":
            woken.append(info["generation"])

    frame_image("orb", 0, 40, two, 300, (20, -1, 1, -1, -1, 0))  # its tables are made once: not the frames' own
    gc.collect()
    gc.callbacks.append(seen_waking)
    try:
        for frame in range(1, 7):
            assert frame_image("orb", 7 * frame, 40, two, 300, (20, -1, 1, -1, -1, 0)).width() == 300
        assert woken == [] and gc.isenabled()
        gc.disable()
        frame_image("orb", 50, 40, two, 300, (20, -1, 1, -1, -1, 0))
        assert not gc.isenabled()
    finally:
        gc.enable()
        gc.callbacks.remove(seen_waking)


def test_the_orb_is_drawn_turning_lit_filled_its_figures_and_mark_of_particles_and_answering_the_mouse(qapp):  # noqa: F811
    """Д10.1, Д10.1б: the orb's frames - a ball of points that turns (its frames differ), lit on one edge in the second
    colour; its percent fills it from the bottom (more of the lower half at 90 than at 10). The percent and the mark
    are its particles (the user's word, «из этих маленьких частиц»): bright points where «45%» and the camera stand,
    still on the ball while they gather; a figure that stays is not gathered anew. Near the cursor the points give way.
    Failed, the points lie at the bottom.
    Д15.7 (the user, 2026-12-10: «при наведение и нажатие оно раскрывается не тому адрессу. при расширение оно как
    будто в рамке»): a press opens the points wider where the cursor is - left of the middle, there and not on the far
    side (the old code threw them out from the ball's middle wherever the cursor was) - and the picture is larger than
    the orb's own square, the orb in its middle: the points a press moves fly past that square and none reaches the
    picture's edge (the old picture was the square: they were cut at it)."""
    from app.ui.live import FAILED, ORB_ROOM, frame_image
    from app.ui.theme import load_fonts

    load_fonts()
    lavender, cream = ("#b8a4e3", "#f3ede2")
    gathered = (20, -1, 1, -1, -1, 0)  # a camera; no mouse
    wide = round(200 * ORB_ROOM)  # the picture of an orb of 200
    edge = (wide - 200) // 2

    def whole(level, more=gathered, frame=0):
        return frame_image("orb", frame, level, (lavender, cream), wide, more)

    def image(level, more=gathered, frame=0):  # the orb's own square, in the picture's middle
        return whole(level, more, frame).copy(edge, edge, 200, 200)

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
    # a press left of the middle (35 of the picture's hundred across: 55 of the square's 200): it opens there, wider
    # than under the cursor alone - and not on the far side
    here, there = (80, 120, 35, 75), (80, 120, 125, 165)
    hovered, pressed = image(45, (20, -1, 1, 35, 50, 0)), image(45, (20, -1, 1, 35, 50, 20))
    assert drawn(pressed, *here) < drawn(hovered, *here) < drawn(shown, *here), "it opens where the cursor is"
    assert drawn(pressed, *here) < drawn(shown, *here) / 3
    assert drawn(pressed, *there) > drawn(shown, *there) * 0.8, "the far side stays"
    # pressed by the ball's edge the points fly past the orb's square - and none is cut: the picture's edge is clear
    flown = whole(45, (20, -1, 1, 28, 50, 20))

    def lit(picture, x, y):
        return picture.pixelColor(x, y).alpha() > 60

    def past(picture):  # left of the orb's own square
        return sum(lit(picture, x, y) for y in range(wide) for x in range(edge))

    assert past(flown) > past(whole(45)) + 20, (past(flown), past(whole(45)))
    rim = [(x, y) for x in range(wide) for y in (0, 1, wide - 2, wide - 1)]
    rim += [(x, y) for y in range(wide) for x in (0, 1, wide - 2, wide - 1)]
    assert not any(lit(flown, x, y) for x, y in rim)
    assert drawn(image(FAILED), 0, 120) == 0 and drawn(image(FAILED), 150, 200) > 200


def test_the_director_shows_its_work_as_the_orb_and_the_studio_one_that_did_not_come_out(qapp):  # noqa: F811
    """Д10.1, the user's word («для видео и картинки… внутри сферы прогресс работы и мелком появляется иконка
    видеокамеры»): «Режиссёр» shooting its scenes - the film's orb in place of the scene: the film's percent in it, the
    camera under it, its particles answering the mouse. The Studio's own work stands as its card now (Д15.8, the user's
    example - the tests below): the orb is not its picture; a work that did not come out is still the orb, settled in
    the error's colour, and why under it; stopped - the scene of what will be again."""
    from app.ui.main import QuickApp
    from tests.test_ui import FakeClient, film_scenes, item_named, send

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        app.setMotion("on")  # the orb moving: «как в системе» on a Windows with its animation off (GitHub) - it stands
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
        wait_until(lambda: item_named(root, "visualCard").property("visible"))
        assert not orb.property("visible") and not orb.property("active") and not scene.property("visible")

        failed = {**video, "status": "failed", "error": "движок упал"}
        app.on_event({"type": "visual.changed", "payload": {"job": failed}})
        wait_until(lambda: orb.property("failed") and orb.property("visible"))
        assert not orb.property("active") and item_named(orb, "orbImage").property("level") == -2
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
        wait_until(lambda: film_orb.property("visible") and film_orb.property("opacity") == 1)
        assert film_orb.property("active") and not item_named(root, "filmScene").property("visible")
        picture = item_named(film_orb, "orbImage")
        assert more(picture)[2] == 1  # the camera, of particles
        assert film_orb.property("percent") == 25 and picture.property("level") == 25
        source = item_named(picture, "liveImage").property("source").toString()
        assert source.startswith("image://live/orb/") and "/25/" in source
        wait_until(lambda: more(picture)[0] == 20)  # gathered
        window.grabWindow()
        middle = film_orb.mapToScene(QPointF(film_orb.property("width") / 2, film_orb.property("height") / 2))
        QTest.mouseMove(window, middle.toPoint())
        wait_until(lambda: more(picture)[3] >= 0)  # the cursor over it, read at the clock's tick
        assert abs(more(picture)[3] - 50) < 5 and abs(more(picture)[4] - 50) < 5
        assert picture.property("fps") == app_live_fps(quick, "orb-touched")
        QTest.mousePress(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, middle.toPoint())
        wait_until(lambda: more(picture)[5] > 10)  # a press throws the particles out
        # Д15.13 (the user, 2026-12-11: «нужен волна… при нажатом куросре когда я буду двигать курсор оно не должно
        # само сброситься»): a wave runs out from where the press was; held, the cursor is followed - on the old
        # code the first move let the particles go
        wait_until(lambda: more(picture)[8] > 0)
        assert abs(more(picture)[6] - 50) < 5 and abs(more(picture)[7] - 50) < 5
        for step in range(1, 5):
            QTest.mouseMove(window, middle.toPoint() + QPoint(10 * step, 8 * step))
        wait_until(lambda: more(picture)[3] > 57)  # the cursor's new place, the button down
        wait_until(lambda: more(picture)[8] == 0, timeout=4)  # the wave has run out
        assert more(picture)[5] > 10, "held and moved: the particles stay open"
        aside = middle.toPoint() + QPoint(40, 32)
        QTest.mouseRelease(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, aside)
        wait_until(lambda: more(picture)[5] == 0, timeout=3)  # and they spring back
        assert quick.warnings == []
    finally:
        app.setMotion("system")
        quick.close()


def test_the_studios_work_is_said_once_while_its_card_stands(qapp):  # noqa: F811
    """Д10.9 (the shots of 2026-12-08, З31): a video made on the empty canvas had its progress said four times - the
    capsule, a line over the canvas, the orb, the queue's card below with the same line. While the work's picture
    stands - its card (Д15.8), the orb before it: no line over the canvas, its step in the words under the card; the
    queue's strip shows only the other jobs - the one on the canvas is the card, and the form's «Стоп» stops it.
    «Режиссёр» the same: its line over the scenes goes into the orb's words."""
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
        card, status = item_named(root, "visualCard"), item_named(root, "visualStatus")
        words, strip = item_named(card, "cardWords"), item_named(root, "visualQueue")

        view.draw()
        wait_until(lambda: not app.bg.busy and client.visual_calls)
        video = {**client.visual_jobs_list[0], "status": "running"}
        app.on_event({"type": "visual.changed", "payload": {"job": video}})
        wait_until(lambda: card.property("visible"))
        assert words.property("text") == "Снимаю видео — это минута или больше…"  # no step yet: what it does
        assert not item_named(root, "visualCanvasText").property("visible")  # said once: by the card
        app.on_event({"type": "visual.progress", "payload": {"id": video["id"], "step": 9, "steps": 20,
                                                              "seconds": 90.0, "preview": ""}})  # fmt: skip
        wait_until(lambda: card.property("percent") == 45)
        assert view.statusText == "снимаю: шаг 9 из 20"  # the line is still there for a picture being shown
        assert not status.property("visible")
        assert words.property("text") == "Снимаю: шаг 9 из 20"
        assert strip.property("count") == 0 and not strip.property("visible")

        view.draw()  # another one into the queue: the strip shows it, and only it
        wait_until(lambda: not app.bg.busy and len(client.visual_calls) == 2)
        wait_until(lambda: strip.property("count") == 1)
        assert [q["id"] for q in view.queue if not q["shown"]] == [client.visual_jobs_list[0]["id"]]

        films = app.film_view  # «Режиссёр» shooting: its line over the scenes said what the orb says
        films.setKind("director")
        lamp = client.new_film({"idea": "Ролик о латунной лампе", "seconds": 15})["film"]
        films.load()
        wait_until(lambda: not app.bg.busy and films.hasFilm)
        send(app, "film.changed", {"film": {**lamp, "status": "filming", "updated_at": "2026-12-08T10:00:00.000Z",
                                            "scenes": film_scenes("done", "filming", "new", "new")}})  # fmt: skip
        wait_until(lambda: not app.bg.busy and films.state == "filming")
        film_orb, film_status = item_named(root, "filmOrb"), item_named(root, "filmStatus")
        wait_until(lambda: film_orb.property("visible") and film_orb.property("active"))
        assert films.statusText.startswith("снимаю сцену 2 из 4")
        assert not film_status.property("visible")
        said = item_named(root, "filmCanvasText").property("text")
        assert said == "С" + films.statusText[1:]  # under the orb, not «Здесь появится снятая сцена…»
        cards = item_named(root, "filmScenes")
        assert cards.property("y") == film_status.property("y") + 16  # gone up into its place (was 16 lower)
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
    from tests.test_ui import VOICE, FakeClient, click, item_named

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
        wait_until(lambda: not app.bg.busy and client.part_calls[-1] == ("sound", VOICE, False))
        app.on_event({"type": "sound.changed", "payload": client.sound()})
        client.sound_state["parts"][0].update(got=client.sound_state["parts"][0]["total"] // 2)
        app.on_event({"type": "sound.changed", "payload": client.sound()})
        wait_until(lambda: get.property("text") == "Скачивается" and get.property("percent") == 50)
        stop = item_named(get, "audioStopPart")
        wait_until(lambda: stop.isVisible() and stop.property("scale") > 0.99)
        click(window, stop)
        wait_until(lambda: not app.bg.busy and ("stop", VOICE) in client.sound_calls)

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

        app.set_tray(True)  # the offscreen platform has no tray: as on the desktop (hidden with none, AFO quits)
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


def test_the_dots_of_a_wait_are_the_example_s_bubble_pendulum_and_lava_lamp_in_the_wheel_s_colours(qapp):  # noqa: F811
    """Д10.3б (the user's example of a dot-matrix loader, frame by frame; their choice: its colours): soft dots in the
    wheel's colours. «ring», its bubble: twenty dots round a rounded square, the colours going round after a bright
    spark with a short dim gap behind it, the middle empty; «wave», its pendulum wave: seven columns, all on the bottom
    row as the loop begins, then each swinging a little quicker than the one before - waves; «lava», its lava lamp: a
    column four dots wide, a pink drop and an orange one rising and sinking. Every frame of a loop differs, and they
    come round: drawn once."""
    from app import palette

    wheel = palette.DARK.rainbow
    colours = (*wheel, palette.DARK.text)

    def frame(kind, f, side=70):
        return live.frame_image(f"dots-{kind}", f, -1, colours, side)

    def dots(image):
        """Each place of the 7 x 7 matrix: its colour in its middle."""
        pitch = image.width() / 7
        return {(c, r): image.pixelColor(int((c + 0.5) * pitch), int((r + 0.5) * pitch))
                for c in range(7) for r in range(7)}  # fmt: skip

    def near(colour, wanted, by=40):
        want = QColor(wanted)
        return colour.alpha() > 200 and max(abs(colour.red() - want.red()), abs(colour.green() - want.green()),
                                            abs(colour.blue() - want.blue())) < by  # fmt: skip

    for kind, frames in (("ring", 20), ("wave", 96), ("lava", 48)):
        drawing = live.DRAWINGS[f"dots-{kind}"]
        assert drawing.cached and drawing.frames == frames and drawing.speed == 11  # its step ~90 ms
        assert len({bytes(frame(kind, f, 28).constBits()) for f in range(frames)}) == frames, kind
        assert frame(kind, 3).cacheKey() == frame(kind, 3 + frames).cacheKey()  # come round: from memory

    ring = dots(frame("ring", 0))
    assert ring[(3, 3)].alpha() == 0 and ring[(0, 0)].alpha() == 0  # the middle empty, the corners cut
    hues = {n for n, wanted in enumerate(wheel) for colour in ring.values() if near(colour, wanted)}
    assert len(hues) >= 6  # the wheel's colours round the ring
    sparks = [next(p for p, c in dots(frame("ring", f)).items() if near(c, palette.DARK.text, 20)) for f in (0, 5, 10)]
    assert len(set(sparks)) == 3 and all(0 in p or 6 in p for p in sparks)  # the spark goes round the edge
    assert ring[(0, 1)].alpha() < 120 and ring[(0, 2)].alpha() < 120  # the dim gap behind it (it runs clockwise)

    def rows(f):  # the row of each column's brightest dot
        found = dots(frame("wave", f))
        return [max(range(7), key=lambda r, c=c: (found[(c, r)].alpha(), r)) for c in range(7)]

    assert rows(0) == [6] * 7  # a line on the bottom row as the loop begins
    assert len(set(rows(30))) >= 4  # then waves
    standing = rows(live.DRAWINGS["dots-wave"].still)  # less motion asked: an arc, not the flat line
    assert len(set(standing)) >= 3 and 6 not in standing[2:5]
    lit = dots(frame("wave", 30))
    assert {n for n, wanted in enumerate(wheel) for colour in lit.values() if near(colour, wanted, 60)} >= {0, 4}

    def lava(f):  # its column four dots wide in the middle: dots between the matrix's places
        image = frame("lava", f)
        pitch = image.width() / 7
        places = itertools.product(range(4), range(7))
        found = {(c, r): image.pixelColor(int((c + 2) * pitch), int((r + 0.5) * pitch)) for c, r in places}
        return {p: c for p, c in found.items() if c.alpha() > 200}

    assert lava(0) and lava(0) != lava(24)  # the drops have moved
    assert dots(frame("lava", 0))[(0, 3)].alpha() == 0  # nothing beside the column
    pink, orange = wheel[0], wheel[1]
    assert any(near(c, pink, 60) for c in lava(0).values()) and any(near(c, orange, 60) for c in lava(0).values())


def test_a_wait_shows_its_dots_before_its_words_in_a_button_and_in_a_line(qapp):  # noqa: F811
    """Д10.3: a button that waits («Проверяю…») has the dots in its icon's place - made only while it waits; a line
    whose words end in «…» has them before its first line, its words moved aside, and none when it says something
    else; in an empty place the large dots stand over the words, in the middle. Hidden, they ask for no frame; less
    motion - they stand."""
    from app.ui.main import QuickApp
    from tests.test_ui import item_named

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, window, clock = quick.controller, quick.window, quick.live
        app.setMotion("on")
        window.show()
        column = made(quick, '''Column {
            property bool busy: false
            x: 40; y: 200; width: 400
            PlainButton { objectName: "waitButton"; iconName: "refresh"; busy: parent.busy
                          text: parent.busy ? "Проверяю…" : "Проверить" }
            Text { objectName: "waitLine"; text: parent.busy ? "Сохраняю…" : "Сохранено"; leftPadding: lineDots.room
                   font.pixelSize: Theme.font.sm; WaitDots { id: lineDots; objectName: "lineDots" } }
            Text { objectName: "waitEmpty"; width: 400; horizontalAlignment: Text.AlignHCenter; text: "Ищу программы…"
                   topPadding: emptyDots.room
                   WaitDots { id: emptyDots; objectName: "emptyDots"; kind: "wave"; size: "lg"; above: true
                              visible: parent.parent.busy } }
            SettingRow { title: "Читаю подключения…"; titleName: "waitRowTitle"; waiting: parent.busy }
        }''')  # fmt: skip
        window.grabWindow()
        button, line, empty = (item_named(column, n) for n in ("waitButton", "waitLine", "waitEmpty"))
        line_dots, empty_dots = item_named(column, "lineDots"), item_named(column, "emptyDots")
        loader = item_named(button, "busyDots")
        assert loader.property("item") is None  # not waiting: nothing made
        assert not line_dots.isVisible() and line.property("leftPadding") == 0
        assert not empty_dots.isVisible() and empty.property("topPadding") == 0
        row_title = item_named(column, "waitRowTitle")
        assert row_title.property("leftPadding") == 0  # a settings row that waits: its dots made only then
        assert item_named(line_dots, "liveImage").property("source").toString() == ""  # hidden: no frame asked

        column.setProperty("busy", True)
        window.grabWindow()
        dots = loader.property("item")
        assert dots is not None and dots.isVisible() and dots.property("picture") == "dots-ring"
        assert dots.property("width") == 16 and button.property("implicitWidth") > dots.property("width") + 50
        wait_until(lambda: clock._timer.isActive() and dots.property("going"))
        assert line_dots.isVisible() and line.property("leftPadding") == 12 + 8  # the dots and a gap before the words
        assert line_dots.property("x") == 0 and 0 <= line_dots.property("y") <= 4
        assert empty_dots.isVisible() and empty.property("topPadding") == 32 + 8
        assert row_title.property("leftPadding") == 16 + 8
        assert empty_dots.property("x") == (400 - 32) / 2 and empty_dots.property("picture") == "dots-wave"
        assert item_named(line_dots, "liveImage").property("source").toString().startswith("image://live/dots-ring/")

        app.setMotion("off")  # less motion: they stand
        wait_until(lambda: not clock._timer.isActive())
        assert dots.property("frame") == 0
        app.setMotion("on")
        column.setProperty("busy", False)  # done: the words alone again
        assert loader.property("item") is None and line.property("leftPadding") == 0
        assert row_title.property("leftPadding") == 0
        wait_until(lambda: not clock._timer.isActive())
        assert quick.warnings == []
    finally:
        app.setMotion("system")
        quick.close()


def test_the_programs_sheet_says_its_search_with_the_dots(qapp):  # noqa: F811
    """Д10.3 in a real place: «Найти новые» while the hub looks for programs - the button says «Ищу…» with the wave
    in its icon's place, and the line under the list «Ищу программы…» has the dots before it; found, both go."""
    from app.ui.main import QuickApp
    from tests.test_ui import FakeClient, item_named

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, window = quick.controller, quick.window
        client = FakeClient()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        window.show()
        app.openUi("programs")
        sheet = window.findChild(QObject, "programsSheet")
        wait_until(lambda: sheet.property("opened"))
        scan = item_named(sheet, "programsScan")
        status = item_named(sheet, "programsStatusDots")
        assert item_named(scan, "busyDots").property("item") is None and not status.isVisible()
        app.programs.scan()
        wait_until(lambda: ("scan",) in client.program_calls)
        window.grabWindow()
        dots = item_named(scan, "busyDots").property("item")
        assert scan.property("text") == "Ищу…" and dots is not None and dots.property("picture") == "dots-wave"
        assert status.isVisible() and status.property("line").property("text") == "Ищу программы…"
        app.programs._show({"programs": client.program_list, "scanning": False})  # the hub has looked
        assert item_named(scan, "busyDots").property("item") is None and not status.isVisible()
        assert quick.warnings == []
    finally:
        quick.close()


def test_every_waiting_word_of_the_window_has_its_dots():
    """Д10.3, variant А: every word of a wait in the window's QML - «Проверяю…», «Читаю…», «Ищу…» (its first word
    a verb of «I do», its end «…») - has the dots by it: a button's `busy`, a line's WaitDots, a row's `waiting`; or
    a scene of Д5 or the orb (they stay, the user's word)."""
    import re

    from app.ui.main import QML_DIR

    word = re.compile(r'qsTr\("([А-ЯЁ][а-яё]*[юу])\b[^"]*…"\)')
    dots = re.compile(r"\bbusy:|WaitDots|waiting:|\bScene\b|WorkOrb|visualOrb")
    missing = []
    for path in sorted(QML_DIR.glob("*.qml")):
        lines = path.read_text(encoding="utf-8").split("\n")
        for i, line in enumerate(lines):
            for found in word.finditer(line):
                near = "\n".join(lines[max(0, i - 12) : i + 12])
                if not dots.search(near):
                    missing.append(f"{path.name}:{i + 1} {found.group(0)}")
    assert missing == []


def test_the_trees_rail_is_one_path_that_bends_where_a_row_lies_deeper_or_shallower():
    """Д15.8 (the user, 2026-12-10: «у линий в папках почему есть точки»): the rail was a piece a row, and where two
    pieces of the see-through line met they overlapped - a dot at every joint. It is one path now, made from the
    rows' depths: rows of one depth are one straight line, a row deeper or shallower than the one above bends it;
    its strong part is the same path cut at a height - on a bend, on the curve itself. The dot stands at the row of
    a path - or, the row hidden in a closed folder or gone, at the nearest folder seen above. Д15.10 (the user,
    2026-12-11: «начни исправление мелочи» - the bends were shorter than their example's): a bend is twenty points
    long, half above the rows' joint and half under it - it was the row's first eight -, and a row's middle, where
    the dot stands, is on the straight."""
    from app.ui import project_rows as rows

    depths = [0, 1, 1, 0]
    assert (rows.RAIL_ROW, rows.rail_x(0), rows.rail_x(1)) == (26, 4, 18)
    assert (rows.RAIL_BEND, rows.RAIL_BEND < rows.RAIL_ROW) == (20, True)  # two bends never meet
    assert rows.rail_path(depths) == "M 4 0 V 16 C 4 26 18 26 18 36 V 68 C 18 78 4 78 4 88 V 104"
    assert rows.rail_path([0, 0, 0]) == "M 4 0 V 78"  # no joints to show
    assert rows.rail_path([]) == "" and rows.rail_path(depths, 0) == ""
    assert rows.rail_path(depths, 13) == "M 4 0 V 13"
    assert rows.rail_path(depths, 39) == "M 4 0 V 16 C 4 26 18 26 18 36 V 39"
    assert rows.rail_path(depths, 26) == "M 4 0 V 16 C 4 21 7.5 23.5 11 26"  # half the bend: the curve's own half
    assert rows.rail_path(depths, 16) == "M 4 0 V 16"  # where a bend begins: none of it yet
    assert rows.rail_path(depths, 5000) == rows.rail_path(depths)
    assert [rows.rail_at(depths, y) for y in (13, 39, 65, 91, 1000)] == [4, 18, 18, 4, 4] and rows.rail_at([], 5) == 4
    assert rows.rail_at(depths, 26) == pytest.approx(11, abs=0.01) and 4 < rows.rail_at(depths, 20) < 11
    assert 11 < rows.rail_at(depths, 32) < 18 and 4 < rows.rail_at(depths, 84) < 11 < rows.rail_at(depths, 72) < 18
    assert [rows.rail_at([0, 1, 2, 0], 26 * row + 13) for row in range(4)] == [4, 18, 32, 4]  # the dot's places

    tree = [{"path": "src"}, {"path": "src/app.py"}, {"path": "README.md"}]
    assert rows.rail_row(tree, "src/app.py") == 1 and rows.rail_row(tree, "README.md") == 2
    assert rows.rail_row(tree, "src/deep/x.txt") == 0  # its folders closed or gone: the nearest one seen
    assert rows.rail_row(tree, "gone.txt") == -1 and rows.rail_row(tree, "") == -1


def test_the_trees_rail_is_strong_down_to_the_row_clicked_last_with_one_dot_there(qapp):  # noqa: F811
    """Д15.8 (the user, 2026-12-10, with their example: «у линий в папках почему есть точки нужно быть так чтобы оно
    показывало прогресс типа где последний раз нажал пользователь»): one line down the tree's left, no dot at the
    rows' joints; strong from the tree's top to the row the person clicked last - a folder opened or closed as well as
    a file opened -, one dot there, faint below; it bends where the rows go deeper and back. Another row clicked - the
    dot and the strong part glide there along the line; less motion - at once. Nothing clicked - the file shown (from
    the last time), in a closed folder - that folder's row; the row gone - the folder that held it; nothing - the
    faint line alone. On the old code: a piece a row with a brighter dot at each joint, the dot only at an open file's
    row, a folder's click moved nothing."""
    from app.ui import project_rows
    from app.ui.main import QuickApp
    from tests.test_ui import FakeClient, click, item_named

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, window = quick.controller, quick.window
        app.setMotion("on")
        app.attach(FakeClient(), start_events=False)
        wait_until(lambda: not app.bg.busy)
        app.setMode("projects")
        window.show()
        window.requestActivate()
        projects = app.projects
        projects.openProject("p1")
        wait_until(lambda: len(projects.tree.rows) == 3)
        tree = window.findChild(QObject, "projectTree")
        line, dot = item_named(tree, "railLine"), item_named(tree, "railDot")
        rows_room, soft = tree.property("contentItem"), QColor(app.theme.p["text_soft"])

        def row(index):
            return item_named(tree, "treeRow_" + projects.tree.rows[index]["path"])

        def ink(shot, x, y):  # a point of the rows' room: x from the tree's left, y from its first row's top
            place = rows_room.mapToScene(QPointF(x, y + tree.property("originY")))
            return shot.pixelColor(int(place.x()), int(place.y()))

        def lift(shot, x, y, beside=8):  # how much brighter than the row's ground beside it (the ground slopes)
            return sum(ink(shot, x, y).getRgb()[:3]) - sum(ink(shot, beside, y).getRgb()[:3])

        def came():  # its rows came in (they come one after another, a little from the right) and stand
            items = [row(i) for i in range(len(projects.tree.rows))]
            return all(i is not None and i.property("opacity") == 1 and i.property("x") == 0 for i in items)

        def rests(index, depth):  # the dot's middle on the rail, at the middle of that row's height
            at, middle = row(index), dot.mapToScene(QPointF(3, 3))
            want = at.mapToScene(QPointF(project_rows.rail_x(depth), 13)) if at is not None else None
            return want is not None and (middle.x(), middle.y()) == (want.x(), want.y())

        # nothing clicked, no file: the faint line alone - one line, the same at the rows' joints as between them
        wait_until(came)
        assert projects.railRow == -1 and not dot.isVisible()
        assert line is not None and item_named(row(0), "railPiece") is None and row(0).height() == project_rows.RAIL_ROW
        assert line.parentItem() == rows_room == dot.parentItem()  # they scroll with the rows
        shot = window.grabWindow()
        for x in (3, 4):  # two points wide, on whole points
            lifts = [lift(shot, x, y) for y in range(3 * 26)]
            assert min(lifts) >= 60 and max(lifts) - min(lifts) <= 4, (x, lifts)  # a joint was a brighter dot: +80
        assert abs(lift(shot, 2, 40)) <= 4 and abs(lift(shot, 5, 40)) <= 4

        # a file shown, not by a click (as the window brings back the one of the last time), its folder closed: the
        # dot on the folder's row
        projects._load_file("src/app.py", False)
        wait_until(lambda: projects.openPath == "src/app.py" and projects.railRow == 0 and dot.isVisible())
        wait_until(lambda: rests(0, 0))
        shot = window.grabWindow()
        assert ink(shot, 3, 5) == soft == ink(shot, 4, 5) and ink(shot, 3, 22) != soft  # strong down to the dot

        click(window, row(0))  # «src» opened by a click: the dot stays on it, its rows come in
        wait_until(lambda: len(projects.tree.rows) == 5 and projects.railRow == 0)
        wait_until(lambda: came() and rests(0, 0))

        went = []
        dot.yChanged.connect(lambda: went.append(dot.property("y")))
        click(window, row(2))  # src/app.py, a level deeper: the dot glides there, not at once
        wait_until(lambda: projects.railRow == 2 and rests(2, 1))
        assert any(13 < y < 2 * 26 + 13 - 3 - 1 for y in went), went
        shot = window.grabWindow()
        assert ink(shot, 3, 10) == soft == ink(shot, 4, 10)  # strong from the top
        for x in (17, 18):  # at the deeper rows' place (the bend ends ten points under the joint), a joint too
            assert {ink(shot, x, y).rgba() for y in range(26 + 11, 2 * 26 + 8)} == {soft.rgba()}, x
        assert ink(shot, 16, 46) != soft and ink(shot, 19, 46) != soft  # two points wide, whole
        assert ink(shot, 3, 46) != soft and ink(shot, 4, 46) != soft  # it bent to the deeper rows' place: not here
        # under the dot the line goes on faint, yet seen against the ground - along the bend back to the shallower
        # rows' place (Д15.10: the bend begins three points under the dot's middle); at the joint it is halfway
        ground = ink(shot, 26, 3 * 26 + 1)
        below = max((ink(shot, x, 3 * 26 + 1) for x in range(7, 16)), key=lambda seen: seen.lightness())
        assert below.lightness() < soft.lightness() - 60
        assert below.lightness() - ground.lightness() >= 8, (below.name(), ground.name())
        assert ink(shot, 3, 3 * 26 + 1) == ink(shot, 18, 3 * 26 + 1) == ground  # neither place: between them
        assert lift(shot, 3, 3 * 26 + 20) >= 60 and lift(shot, 4, 3 * 26 + 20) >= 60  # and back left, faint
        assert ink(shot, 4, 3 * 26 + 20) != soft

        was = dot.mapToScene(QPointF(3, 3)).y()
        tree.setProperty("contentY", 20)  # the tree scrolled: the line and its dot go with the rows
        window.grabWindow()
        assert dot.mapToScene(QPointF(3, 3)).y() == was - 20 and rests(2, 1)
        assert line.mapToScene(QPointF(0, 0)).y() == row(0).mapToScene(QPointF(0, 0)).y()
        tree.setProperty("contentY", 0)
        window.grabWindow()

        click(window, row(1))  # a folder is a row clicked as well: «src/deep» opened - the dot goes up to it
        wait_until(lambda: len(projects.tree.rows) == 6 and projects.railRow == 1 and rests(1, 1))

        at = projects.tree.find("src/deep")  # gone from the disk with what it held: the folder that held it
        projects.tree.remove(at, 2)
        wait_until(lambda: len(projects.tree.rows) == 4 and projects.railRow == 0 and rests(0, 0))

        click(window, row(3))  # README.md, then it is gone too - and no folder above it: the faint line alone
        wait_until(lambda: projects.railRow == 3 and rests(3, 0))
        projects.tree.remove(3)
        wait_until(lambda: projects.railRow == -1 and not dot.isVisible())
        shot = window.grabWindow()
        assert ink(shot, 3, 5) != soft and ink(shot, 4, 5) != soft and lift(shot, 4, 5) >= 60  # the faint line

        wait_until(lambda: dot.property("at") == 0)  # hidden, it went back to the tree's top
        app.setMotion("off")  # less motion: there at once
        went.clear()
        click(window, row(2))  # logo.png
        wait_until(lambda: projects.railRow == 2 and dot.isVisible())
        assert rests(2, 0) and len(went) == 1, went
        assert quick.warnings == []
    finally:
        app.setMotion("system")
        quick.close()


def test_the_glowing_figure_is_the_user_s_cube_in_its_mirror_tunnel_breathing_far_and_near(qapp):  # noqa: F811
    """Д10.5в (the user's own figure - their prism-tunnel.js and SPEC.md - moved to frames the processor draws): a
    wireframe cube, 8 vertices and 12 edges, and four echoes behind it, each farther, smaller and dimmer. It breathes
    between far (nearly face-on: nested squares, the echoes) and near (nearly corner-on: one large «Y», the echoes
    faded) in 9 s - held 3.3 s, eased over 1.2 s. Its light warm in its middle, fading to nothing by the square's edge:
    no dark square over the frame it lies on. The loop of 126 s comes round without a jump; less motion - deep in the
    far phase. Its frames are not kept."""
    from app import palette

    side, colours = 300, (palette.DARK.text, *palette.DARK.prism)
    drawing = live.DRAWINGS["figure"]
    assert (drawing.frames, drawing.speed, drawing.cached) == (3780, 30, False)
    assert drawing.still * 1000 / drawing.speed == 1600 and live._nearness(1600) == 0
    assert len(live.CUBE) == 8 and len(live.CUBE_EDGES) == 12
    assert [live._nearness(ms) for ms in (0, 3300, 4500, 7800, 9000, 126_000)] == [0, 0, 1, 1, 0, 0]
    assert 0 < live._nearness(3900) < 1 and 0 < live._nearness(8400) < 1

    def reach(layer, middle):  # how far its farthest vertex lies from the middle
        return max(math.dist(v.toTuple(), middle.toTuple()) for v in layer.vertices)

    def front(layer, middle):  # how near its nearest vertex
        return min(math.dist(v.toTuple(), middle.toTuple()) for v in layer.vertices)

    n, middle, far = live._cube(1600, side)
    assert n == 0 and len(far) == 5
    sizes = [reach(layer, middle) for layer in far]
    assert all(b < a * 0.85 for a, b in itertools.pairwise(sizes))  # each echo farther and smaller ...
    assert all(b.alpha < a.alpha for a, b in itertools.pairwise(far))  # ... and dimmer
    assert front(far[0], middle) > side * 0.07  # nearly face-on: its vertices round the middle, none in it
    n, middle, near = live._cube(5500, side)
    assert n == 1
    assert reach(near[0], middle) > sizes[0] * 1.2  # near: the form comes at the eye
    assert front(near[0], middle) < side * 0.055  # corner-on: its front vertex in the middle, a «Y»
    assert all(layer.alpha < 0.11 for layer in near[1:])  # the echoes faded (theirs: to 0.15)
    last = live._cube((drawing.frames - 1) * 1000 / drawing.speed, side)[2][0]
    first = live._cube(0, side)[2][0]
    assert max(math.dist(a.toTuple(), b.toTuple()) for a, b in zip(first.vertices, last.vertices, strict=True)) < 3

    def image(ms):
        return live.frame_image("figure", round(ms * drawing.speed / 1000), -1, colours, side)

    def cream(picture):
        every = (picture.pixelColor(x, y) for y in range(0, side, 2) for x in range(0, side, 2))
        return sum(c.alpha() > 200 and c.red() > 220 and c.green() > 210 and c.blue() > 190 for c in every)

    tunnel, form = image(1600), image(5500)
    assert cream(tunnel) > 40 and cream(form) > 40  # the lines in cream
    assert bytes(image(1633).constBits()) != bytes(tunnel.constBits())  # it turns
    glow = form.pixelColor(round(middle.x()) + side // 8, round(middle.y()) + side // 8)
    assert glow.red() > glow.blue() + 40 and glow.alpha() > 60  # near: a warm core
    for picture in (tunnel, form):  # by the square's edge, nothing
        assert max(picture.pixelColor(x, y).alpha() for x, y in ((0, 0), (side - 1, 0), (0, side - 1))) == 0
        assert max(picture.pixelColor(side // 2, y).alpha() for y in (0, side - 1)) < 8


def test_the_cube_turns_its_front_after_the_mouse_and_comes_near_when_pressed(qapp):  # noqa: F811
    """Design.md, Д15.7 (the user, 2026-12-10: «у куба нет интерактивности»; their own files of the cube answer no
    mouse - their answer to the question how it should: it turns after the mouse). The cube turns its front face to
    where the cursor is - right of the middle: to the right, under it: down -, shifts a little that way, and held down
    it comes near (the form at the eye, whatever its phase); its echoes turn a little less each - they trail. A large
    figure in the window follows the mouse softly and springs back when it is let go; a mark of 22 points beside a
    line of words does not. On the old code the cube takes no word of the mouse."""
    from app import palette
    from app.ui.main import QuickApp
    from tests.test_ui import item_named

    side, far_ms = 300, 1600

    def lead(layer):  # how far its front face's middle lies from its back face's: across, down
        xs, ys = [v.x() for v in layer.vertices], [v.y() for v in layer.vertices]
        return sum(xs[:4]) / 4 - sum(xs[4:]) / 4, sum(ys[:4]) / 4 - sum(ys[4:]) / 4

    n, middle, rest = live._cube(far_ms, side)
    assert n == 0 and all(len(layer.vertices) == 8 for layer in rest)
    _n, right_middle, right = live._cube(far_ms, side, lean=(1.0, 0.0))
    _n, low_middle, low = live._cube(far_ms, side, lean=(0.0, 1.0))
    assert lead(right[0])[0] > lead(rest[0])[0] + side * 0.04  # its front to the right
    assert lead(low[0])[1] > lead(rest[0])[1] + side * 0.03  # its front down
    assert right_middle.x() > middle.x() + 3 and low_middle.y() > middle.y() + 3
    turned = [lead(a)[0] - lead(b)[0] for a, b in zip(right, rest, strict=True)]
    assert turned[0] > 0 and turned[-1] / turned[0] < 0.75  # the last echo turns less than the cube: it trails
    assert live._cube(far_ms, side, pressed=1.0)[0] == 1 and 0 < live._cube(far_ms, side, pressed=0.5)[0] < 1

    colours = (palette.DARK.text, *palette.DARK.prism)
    frame = round(far_ms * live.DRAWINGS["figure"].speed / 1000)
    plain = live.frame_image("figure", frame, -1, colours, 180)
    assert bytes(live.frame_image("figure", frame, -1, colours, 180, (0, 0, 0)).constBits()) == bytes(plain.constBits())
    for more in ((100, 0, 0), (0, -100, 0), (0, 0, 20)):
        assert bytes(live.frame_image("figure", frame, -1, colours, 180, more).constBits()) != bytes(plain.constBits())

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, window = quick.controller, quick.window
        app.setMotion("on")
        window.show()
        box = made(quick, """Item {
            x: 300; y: 300; width: 400; height: 240
            GlowFigure { objectName: "large"; width: 200; height: 200 }
            GlowFigure { objectName: "mark"; x: 260; width: 22; height: 22 }
        }""")  # fmt: skip
        box.setZ(1000)  # over the window's own items: the mouse is its
        window.grabWindow()
        large, mark = (box.findChild(QObject, name) for name in ("large", "mark"))
        assert list(large.property("more").toVariant()) == [0, 0, 0] and not mark.property("more").toVariant()
        wait_until(lambda: large.property("scale") == 1)  # it has come in
        at = large.mapToScene(QPointF(180, 100)).toPoint()  # right of its middle
        QTest.mouseMove(window, QPoint(20, 20))
        QTest.mouseMove(window, at)
        wait_until(lambda: large.property("leanX") > 0.7, timeout=3)
        across, _down, _held = large.property("more").toVariant()
        assert across > 70 and abs(large.property("leanY")) < 0.2
        assert "/-1/" in item_named(large, "liveImage").property("source").toString()
        QTest.mousePress(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at)
        wait_until(lambda: list(large.property("more").toVariant())[2] > 10)  # held down: it comes near
        QTest.mouseRelease(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at)
        QTest.mouseMove(window, QPoint(20, 20))
        wait_until(lambda: list(large.property("more").toVariant()) == [0, 0, 0], timeout=4)  # let go: back
        app.setMotion("off")  # less motion: it answers nothing
        QTest.mouseMove(window, at)
        QTest.qWait(200)
        assert not large.property("touched") and not large.property("more").toVariant()
        assert quick.warnings == []
    finally:
        app.setMotion("system")
        quick.close()


def test_the_lines_the_window_draws_itself_are_smoothed_where_graphics_draw_it():
    """The user, 2026-12-10, of the player's seek line with its wave: «не плавная… как будто низко разрешение кривая»
    - on a 2560×1440 screen at 100 %. Drawn by graphics, the shapes' plain renderer smooths nothing: a curve stands in
    steps. Every shape of the window asks for the curve renderer: the seek line's wave, the tree's rail, a file's
    page, a tick's check."""
    import re

    from app.ui.main import QML_DIR

    for path in sorted(QML_DIR.glob("*.qml")):
        source = path.read_text(encoding="utf-8")
        for found in re.finditer(r"^( *)(?:component \w+: )?Shape \{", source, re.MULTILINE):
            block = source[found.end() :]
            closing = re.search(rf"^{found.group(1)}\}}", block, re.MULTILINE)
            assert "preferredRendererType: Shape.CurveRenderer" in block[: closing.start()], path.name


def test_what_is_made_again_has_the_glowing_figure_over_it(qapp):  # noqa: F811
    """Д10.5: the Studio's video being improved - the player dims, the figure over it, both gone when it is done; a
    scene of «Режиссёр» being shot (or shot again) - the figure over its card's frame, the old frame dim; a film's
    improved video going - the figure before its words."""
    from app.ui.main import QuickApp
    from tests.test_ui import COLOURS, FakeClient, animated_clip, film_scenes, item_named, mjpeg_mp4, send

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, window = quick.controller, quick.window
        app.setMotion("on")  # the figure going: «как в системе» on a Windows with its animation off (GitHub) - it rests
        client = FakeClient()
        client.visual_videos = [{"model_id": "wan", "name": "Wan2.2 TI2V 5B Turbo", "tier": "video", "size": 832,
                                 "steps": 4, "cfg": 1.0, "modes": ["text"]}]  # fmt: skip
        for program in client.program_list:
            program["fresh"] = False
        clip = app.paths.media / "2026-12" / "f1.webp"
        clip.parent.mkdir(parents=True, exist_ok=True)
        clip.write_bytes(animated_clip(COLOURS))
        client.visual_mp4 = lambda job_id: mjpeg_mp4(COLOURS)
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view = app.visual_view
        view.open("лиса бежит")
        app.openUi("draw")
        wait_until(lambda: not app.bg.busy and view.hasVideo)
        window.show()
        done = {"id": "f1", "kind": "video", "prompt": "лиса бежит", "model_id": "wan", "status": "done",
                "seconds": 9.0, "width": 32, "height": 32, "frames": 12, "fps": 8, "seed": 1, "error": "",
                "file": "2026-12/f1.webp", "updated_at": "2026-12-08T10:00:00.000Z"}  # fmt: skip
        app.on_event({"type": "visual.changed", "payload": {"job": done}})
        view.pick("f1")
        root = window.contentItem()
        player, figure = item_named(root, "visualVideo"), item_named(root, "visualFigure")
        wait_until(lambda: player.isVisible() and not app.bg.busy)
        assert not figure.isVisible() and player.property("opacity") == 1 and not view.improvingShown

        better = {"id": "b1", "kind": "video", "prompt": "лиса бежит", "model_id": "wan", "status": "running",
                  "enhance": {"job": "f1", "size": 2}, "file": "",
                  "updated_at": "2026-12-08T10:01:00.000Z"}  # fmt: skip
        view.queued(better)  # «Улучшить…» of the video shown: the job goes into the queue, the video stays
        assert view.improvingShown
        wait_until(lambda: figure.isVisible() and player.property("opacity") < 0.4)
        assert item_named(figure, "liveImage").property("source").toString().startswith("image://live/figure/")
        assert figure.property("going")
        wait_until(lambda: figure.property("opacity") == 1 and figure.property("scale") == 1)  # came in (Д10.5в)
        assert len(item_named(figure, "liveImage").property("source").toString().split("?")[1].split("-")) == 6
        finished = {**better, "status": "done", "updated_at": "2026-12-08T10:02:00.000Z"}
        app.on_event({"type": "visual.changed", "payload": {"job": finished}})
        wait_until(lambda: not figure.isVisible() and player.property("opacity") == 1)

        films = app.film_view
        films.setKind("director")
        lamp = client.new_film({"idea": "Ролик о латунной лампе", "seconds": 15})["film"]
        films.load()
        wait_until(lambda: not app.bg.busy and films.hasFilm)
        improving = {"id": "b2", "kind": "video", "prompt": "лампа", "model_id": "wan", "status": "running",
                     "film_id": lamp["id"], "enhance": {"film": lamp["id"]}, "file": ""}  # fmt: skip
        send(app, "film.changed", {"film": {**lamp, "status": "filming", "updated_at": "2026-12-08T10:03:00.000Z",
                                            "scenes": film_scenes("done", "filming", "new", "new"),
                                            "improved": [improving]}})  # fmt: skip
        wait_until(lambda: not app.bg.busy and films.state == "filming")
        window.grabWindow()
        shot, waiting = item_named(root, "filmFigure_2"), item_named(root, "filmFigure_1")
        wait_until(lambda: shot.isVisible())
        assert not waiting.isVisible()  # the scene filmed already has no figure
        assert item_named(root, "filmImprovedFigure_b2").isVisible()
        text = item_named(root, "filmImprovedText_b2")
        assert text.property("x") >= 22  # its words after the figure
        assert quick.warnings == []
    finally:
        app.setMotion("system")
        quick.close()


def test_the_seek_line_squeezes_at_its_head_when_paused_and_opens_when_played(qapp):  # noqa: F811
    """Д10.6 (the user's example, a progress bar that squeezes when it is paused, «что-то похожее нужно сделать для
    перемотки»): playing, the part played is the accent's, its head straight; paused, it turns text_soft and a wave
    rises at the head, squeezes and springs back into a small bend that stays; played again, the bend opens and
    smooths out. Held, the head is squeezed. Less motion: only the colour. The video's and the sound's seek lines are
    this one, going while their player plays."""
    from app.ui.main import QuickApp
    from tests.test_ui import item_named

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, window = quick.controller, quick.window
        app.setMotion("on")
        window.show()
        box = made(quick, """Item {
            x: 40; y: 300; width: 400; height: 40
            Item { id: player; property bool held: false; property real position: 4000; property real duration: 10000
                   property bool seekable: true; property bool loud: false; function toggle() { held = !held }
                   function seek(ms) { position = ms } }
            VideoControls { objectName: "controls"; width: 400; target: player; prefix: "test" }
        }""")  # fmt: skip
        window.grabWindow()
        seek = item_named(box, "testSeek")
        accent, soft = QColor(app.theme.p["accent"]), QColor(app.theme.p["text_soft"])
        assert seek.property("going") and QColor(seek.property("shownInk")) == accent
        assert seek.property("bendHeight") == 0  # playing: its head straight

        item_named(box, "controls").property("target").setProperty("held", True)  # paused
        assert not seek.property("going")
        rest_height, rest_width = seek.property("restHeight"), seek.property("restWidth")
        played = item_named(box, "seekPlayed")
        highest, narrowest, leaned = 0.0, 100.0, 0.0
        end = time.monotonic() + 2.5
        while time.monotonic() < end:
            QApplication.processEvents()
            highest = max(highest, seek.property("bendHeight"))
            narrowest = min(narrowest, seek.property("bendWidth"))
            leaned = max(leaned, played.property("lean"))
        assert highest > rest_height * 1.2  # it rose past where it stays
        assert narrowest < rest_width * 0.6 and leaned > 2  # and squeezed past its width: the line all but looped
        assert abs(seek.property("bendHeight") - rest_height) < 0.1
        assert abs(seek.property("bendWidth") - rest_width) < 0.1 and played.property("lean") < 1
        assert QColor(seek.property("shownInk")) == soft  # it sprang back: a narrow high wave stands
        assert rest_height >= 5  # high enough to be seen: a hump and a dip of a line 2 points thick

        held = seek.mapToScene(QPointF(seek.property("head"), seek.property("height") / 2)).toPoint()
        QTest.mousePress(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, held)
        wait_until(lambda: seek.property("pressed") and seek.property("bendWidth") < 8)  # held: squeezed
        QTest.mouseRelease(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, held)
        item_named(box, "controls").property("target").setProperty("held", False)  # played again
        wait_until(lambda: abs(seek.property("bendHeight")) < 0.1 and seek.property("bendWidth") > 2.5 * rest_width,
                   timeout=3)  # fmt: skip
        wait_until(lambda: QColor(seek.property("shownInk")) == accent)  # the bend opened and smoothed out

        wait_until(lambda: seek.property("bendHeight") == 0)  # the spring at rest
        app.setMotion("off")  # less motion: no wave, only the colour
        item_named(box, "controls").property("target").setProperty("held", True)
        end = time.monotonic() + 0.5
        while time.monotonic() < end:
            QApplication.processEvents()
            assert seek.property("bendHeight") == 0
        assert quick.warnings == []
    finally:
        app.setMotion("system")
        quick.close()


def test_the_sound_s_seek_line_is_the_same_standing_while_its_player_is_silent(qapp):  # noqa: F811
    """Д10.6: the sound's player of «Аудио» has the same seek line: silent, it stands, its head bent."""
    from app.ui.main import QuickApp
    from tests.test_ui import item_named

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, window = quick.controller, quick.window
        app.setMotion("on")
        window.show()
        player = made(quick, "AudioPlayer { x: 40; y: 300; width: 400 }")
        seek = item_named(player, "audioSeek")
        assert seek.property("going") is False and seek.property("bendHeight") == seek.property("restHeight")
        assert QColor(seek.property("shownInk")) == QColor(app.theme.p["text_soft"])
        assert quick.warnings == []
    finally:
        app.setMotion("system")
        quick.close()


class Unreadable:
    """A Mac's file that does not read: a Mac has no hold of another program that keeps a file from being read (a
    lock there is a word between programs, not a wall) - this user is given no right to read it; `kill` gives the
    right back, as a holder that lets the file go."""

    def __init__(self, path):
        self.path = path
        path.chmod(0)

    def kill(self):
        self.path.chmod(0o644)

    def wait(self):
        return 0


def held_open(path):
    """A file another program holds open and shares with no one (an editor, a sync tool can): a real PowerShell. A
    Mac's (Unreadable): one this user may not read."""
    import os
    import subprocess

    if sys.platform == "darwin":
        return Unreadable(path)
    script = "$f = [System.IO.File]::Open($env:HELD, 'Open', 'ReadWrite', 'None'); 'held'; Start-Sleep -Seconds 60"
    holder = subprocess.Popen(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                              env={**os.environ, "HELD": str(path)}, stdout=subprocess.PIPE, text=True,
                              creationflags=subprocess.CREATE_NO_WINDOW)  # fmt: skip
    assert holder.stdout.readline().strip() == "held"
    return holder


def test_files_going_with_a_message_are_read_each_in_its_row(qapp, tmp_path):  # noqa: F811
    """Д10.7 (the user's example of an upload, its rows and their states): a file chosen is a row at once - its icon
    with its own kind written on it, its name - and is read in a thread of its own: how far and the seconds left, a
    line the width of the row that fades once it is read, a ✓ by its name; one another program holds says why in red,
    its line red, and is read again on «прочитать снова»; one over 20 MB says so and does not go; under the rows how
    many are still read and how much of them, then how many are ready; «Очистить» takes away those that will not go."""
    from PySide6.QtCore import QMetaObject

    from app.ui.chat_pane import MAX_FILE_BYTES, file_size
    from app.ui.main import QuickApp
    from tests.test_ui import FakeClient, click, item_named, opened

    notes, big, held, film = (tmp_path / n for n in ("notes.md", "фильм.mp4", "таблица.xlsx", "сцена.mov"))
    notes.write_bytes(b"# Notes\n" * 1000)
    held.write_bytes(b"x" * 3000)
    film.write_bytes(b"\x89PNG\r\n\x1a\n" + bytes((2 << 20) - 8))  # a picture by its start: what is neither says so
    with big.open("wb") as handle:
        handle.truncate(MAX_FILE_BYTES + 1)
    holder = held_open(held)
    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, window = quick.controller, quick.window
        root = window.contentItem()
        client = FakeClient()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        opened(app)
        window.show()
        app.pane.attachFiles([notes.as_uri(), str(big), str(held)])
        assert [a["phase"] for a in app.pane.attachments] == ["reading", "big", "reading"]  # rows at once, read after
        assert app.pane.attachSummary.startswith("Читаю 2 из 3 · ")  # the too large one is not read
        wait_until(lambda: [a["phase"] for a in app.pane.attachments] == ["ready", "big", "failed"])
        wait_until(lambda: item_named(root, "attachmentLine_0").property("opacity") == 0)  # read: its line fades
        assert item_named(root, "attachmentNote_0").property("text") == file_size(notes.stat().st_size)
        assert item_named(root, "attachmentNote_1").property("text") == "больше 20 МБ — не отправится"
        assert item_named(root, "attachmentNote_2").property("text").startswith("не прочитался: ")
        assert QColor(item_named(root, "attachmentNote_2").property("color")) == QColor(app.theme.p["error"])
        assert item_named(root, "attachmentLine_2").property("opacity") == 1
        assert QColor(item_named(root, "attachmentFill_2").property("color")) == QColor(app.theme.p["error"])
        assert not item_named(root, "retryAttachment_0").property("visible")
        kinds = [item_named(root, f"attachmentIcon_{n}").property("kind") for n in range(3)]
        assert kinds == ["MD", "MP4", "XLSX"]  # one icon, the file's own kind written on it
        assert item_named(root, "attachmentDone_0").property("visible")  # read: ✓ by its name
        assert not item_named(root, "attachmentDone_2").property("visible")
        assert app.pane.attachSummary == "1 из 3 готовы" and item_named(root, "clearUnsent").property("visible")
        assert item_named(root, "attachTrouble").property("visible")

        holder.kill()  # the other program let it go
        holder.wait()
        click(window, item_named(root, "retryAttachment_2"))  # «прочитать снова»
        wait_until(lambda: [a["phase"] for a in app.pane.attachments] == ["ready", "big", "ready"])
        assert app.pane.attachSummary == "2 из 3 готовы"
        click(window, item_named(root, "clearUnsent"))
        assert [a["name"] for a in app.pane.attachments] == ["notes.md", "таблица.xlsx"]
        assert app.pane.attachSummary == ""

        app.pane.attachFiles([str(film)])  # how far it is read: in its row and under the rows, before it is all read
        key = app.pane.attachments[2]["key"]
        app.pane._reader.read.emit(key, 1 << 20, "")  # the reader's word of a megabyte, before its thread's words come
        QMetaObject.invokeMethod(item_named(root, "attachmentRows"), "forceLayout")  # its row made, events not run
        note = f"{file_size(1 << 20)} из {file_size(2 << 20)}"
        assert app.pane.attachments[2]["note"] == note and app.pane.attachments[2]["percent"] == 50
        assert item_named(root, "attachmentNote_2").property("text") == note
        assert app.pane.attachSummary == f"Читаю 1 из 3 · {note}"  # of those still read
        wait_until(lambda: app.pane.attachments[2]["phase"] == "ready")
        began = time.monotonic() - 2  # read a quarter in two seconds: six more to go, at that pace
        entry, said = {"size": 4 << 20, "got": 1 << 20, "began": began}, f"{file_size(1 << 20)} из {file_size(4 << 20)}"
        assert type(app.pane)._reading_note(entry) == said + " · 6 с"
        assert type(app.pane)._reading_note({**entry, "got": (4 << 20) - 1000}).endswith(" · почти готово")
        assert type(app.pane)._reading_note({**entry, "began": time.monotonic()}) == said  # its pace not known yet

        app.pane.attachFiles([str(big)])  # too large: it stays out of the message
        app.pane.send("")
        wait_until(lambda: not app.bg.busy and client.sent)
        assert [f["name"] for f in client.files_sent] == ["notes.md", "таблица.xlsx", "сцена.mov"]
        assert app.pane.attachments == []
        for _ in range(10):
            qapp.processEvents()
        assert quick.warnings == []
    finally:
        holder.kill()
        quick.close()


# Qt marks a drag event made by hand old (it has no other way to make one): the window takes it as a person's
@pytest.mark.filterwarnings("ignore:Function.*QDragEnterEvent:DeprecationWarning")
def test_files_dragged_over_the_composer_show_where_to_let_them_go(qapp, tmp_path):  # noqa: F811
    """Д10.7: files dragged over the composer - the place to let them go over it: an arrow up, two files fanned out
    behind it on a spring (±14°), «Отпустите — файлов: 2»; gone when they leave or are let go (then they are its
    files). At rest the composer is as it was. Less motion: the files stand straight. Real drag events, in the
    window."""
    from PySide6.QtCore import QMimeData
    from PySide6.QtGui import QDragEnterEvent, QDragLeaveEvent, QDropEvent, QGuiApplication

    from app.ui.main import QuickApp
    from tests.test_ui import FakeClient, item_named, opened

    first, second = tmp_path / "a.txt", tmp_path / "b.png"
    first.write_bytes(b"a")
    second.write_bytes(b"b")
    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, window = quick.controller, quick.window
        root = window.contentItem()
        app.attach(FakeClient(), start_events=False)
        wait_until(lambda: not app.bg.busy)
        opened(app)
        app.setMotion("on")
        window.show()
        zone, field = item_named(root, "dropZone"), item_named(root, "composerInput")
        cards = [item_named(root, f"dropCard_{n}") for n in (0, 1)]
        assert zone.property("opacity") == 0 and not zone.property("visible")
        data = QMimeData()
        data.setUrls([QUrl.fromLocalFile(str(first)), QUrl.fromLocalFile(str(second))])
        window.grabWindow()
        point = field.mapToScene(QPointF(field.width() / 2, field.height() / 2)).toPoint()
        copy, left, none = Qt.DropAction.CopyAction, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier

        def enter():
            QGuiApplication.sendEvent(window, QDragEnterEvent(point, copy, data, left, none))

        enter()
        wait_until(lambda: zone.property("opacity") == 1)
        assert item_named(root, "dropWords").property("text") == "Отпустите — файлов: 2"
        assert [card.property("kind") for card in cards] == ["TXT", "PNG"]  # the dragged files' own kinds
        fanned = (-14, 14)
        wait_until(lambda: all(abs(c.property("rotation") - at) < 0.2 for c, at in zip(cards, fanned, strict=True)))
        QGuiApplication.sendEvent(window, QDragLeaveEvent())
        wait_until(lambda: not zone.property("visible"))
        wait_until(lambda: abs(cards[0].property("rotation")) < 0.2)

        enter()
        QGuiApplication.sendEvent(window, QDropEvent(QPointF(point), copy, data, left, none))
        assert [a["name"] for a in app.pane.attachments] == ["a.txt", "b.png"]
        wait_until(lambda: not zone.property("visible"))

        def settled():  # the last fan's spring, still running when less motion comes, at rest - not crossing nought
            before = [card.property("rotation") for card in cards]
            for _ in range(5):
                qapp.processEvents()
                time.sleep(0.02)
            return all(abs(c.property("rotation")) < 0.01 and abs(c.property("rotation") - b) < 0.001
                       for c, b in zip(cards, before, strict=True))  # fmt: skip

        app.setMotion("off")  # less motion: the place shows, the files in it stand straight
        enter()
        wait_until(lambda: zone.property("opacity") == 1)
        wait_until(settled)
        for _ in range(20):
            qapp.processEvents()
        assert all(abs(card.property("rotation")) < 0.01 for card in cards)
        QGuiApplication.sendEvent(window, QDragLeaveEvent())
        for _ in range(10):
            qapp.processEvents()
        assert quick.warnings == []
    finally:
        app.setMotion("system")
        quick.close()


def test_the_living_elements_draw_their_frames_at_the_screen_s_pixels_and_the_glow_breathes_on_the_clock(qapp):  # noqa: F811
    """Д10.8 (the measure on the user's computer: the orb 13 % of a core, the figure 7 %, the breathing button 6 %): a
    living drawing's frames are asked for at the screen's pixels - at twice them, on a 1x screen, every frame of the
    orb and the figure was four times what the screen shows; the dots keep twice (their grid is counted in pixels,
    their frames are drawn once). The glow of a button whose work has no percent breathes on the one clock at 12 a
    second - its own animation stepped the window at the screen's 60."""
    from app.ui.main import QuickApp
    from tests.test_ui import item_named

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, window = quick.controller, quick.window
        app.setMotion("on")
        window.show()
        density = window.screen().devicePixelRatio()
        box = made(quick, """Item {
            x: 20; y: 200; width: 900; height: 500
            WorkOrb { objectName: "orb"; size: 420; active: true; percent: 45; video: true }
            GlowFigure { objectName: "figure"; x: 440; width: 360; height: 360 }
            DotLoader { objectName: "dots"; x: 440; y: 380; kind: "lava"; size: "lg" }
        }""")  # fmt: skip
        window.grabWindow()
        # the orb's picture is larger than its square - room for the points the mouse moves (live.ORB_ROOM, Д15.7).
        # Qt asks the provider for `sourceSize` times the screen's pixels to a point: that product is the frame's side
        for name, side in (("orb", 420 * live.ORB_ROOM * density), ("figure", 360 * density), ("dots", 64)):
            image = item_named(item_named(box, name), "liveImage")
            wait_until(lambda image=image: image.property("implicitWidth") > 0)  # its frame came
            assert image.property("sourceSize").toTuple() == (round(side / density), round(side / density)), name
            assert image.property("implicitWidth") * density == round(side), name  # the frame drawn at that size

        box.setProperty("visible", False)  # hidden: they stand (the orb's own `visible` is a binding of its own)
        clock = quick.live
        wait_until(lambda: not clock._timer.isActive())
        button = made(quick, 'ProgressButton { x: 40; y: 300; word: "Скачать"; goingWord: "Скачивается" }')
        button.setProperty("phase", "going")  # no percent known: it breathes
        wait_until(lambda: clock._timer.isActive())
        assert clock._timer.interval() == round(1000 / live.RATES["breath"][0])
        glow = item_named(button, "progressGlow")
        seen = set()
        end = time.monotonic() + 1.4
        while time.monotonic() < end:
            qapp.processEvents()
            seen.add(round(glow.property("opacity"), 2))
            time.sleep(0.01)
        assert min(seen) < 0.45 and max(seen) > 0.9  # it breathes, 0.35 to 1 and back
        assert len(seen) <= 1.4 * live.RATES["breath"][0] + 3  # stepped by the clock, not at every frame
        button.setProperty("percent", 40)  # a percent: no breathing, the clock stands
        wait_until(lambda: not clock._timer.isActive())
        assert glow.property("opacity") == 1
        for _ in range(10):
            qapp.processEvents()
        assert quick.warnings == []
    finally:
        app.setMotion("system")
        quick.close()


SCALED = """
import json, os, sys, time
from PySide6.QtCore import QObject, QUrl
from PySide6.QtQml import QQmlComponent
from PySide6.QtWidgets import QApplication
from app.ui import live

asked = {}
painted = live._paint

def noted(name, frame, level, colours, side, more, tall=0):
    made = painted(name, frame, level, colours, side, more, tall)
    asked[name] = [side, tall, list(more), made.width(), made.height()]
    return made

live._paint = noted
app = QApplication(sys.argv[:1])
from app.ui.main import QML_DIR, QuickApp
from common.paths import data_paths
quick = QuickApp(app, data_paths().ensure(), connect=False)
quick.controller.setMotion("on")
quick.window.show()
QML = '''Item {
    width: 1000; height: 700
    StudioField { objectName: "field"; width: 900; height: 600; shown: true }
    WorkOrb { objectName: "orb"; x: 20; y: 20; size: 200; active: true; percent: 45; video: true }
    GlowFigure { objectName: "figure"; x: 440; width: 180; height: 180 }
    DotLoader { objectName: "dots"; x: 440; y: 380; kind: "lava"; size: "lg" }
}'''
component = QQmlComponent(quick.engine)
component.setData(f'import QtQuick; import "{QUrl.fromLocalFile(str(QML_DIR)).toString()}"; {QML}'.encode(), QUrl())
box = component.create()
assert box is not None, component.errors()
box.setParentItem(quick.window.contentItem())
said = {"scale": quick.window.devicePixelRatio(), "items": {}}
end = time.monotonic() + 20
while time.monotonic() < end and not {"field", "orb", "figure", "dots-lava"} <= set(asked):
    app.processEvents()
    quick.window.grabWindow()
    time.sleep(0.02)
for name in ("field", "orb", "figure", "dots"):
    image = box.findChild(QObject, name).findChild(QObject, "liveImage")
    holder = image.parentItem()
    side, tall, more, wide, high = asked[holder.property("picture")]
    said["items"][name] = {"points": [holder.width(), holder.height()], "asked": [side, tall], "more": more,
                           "given": [wide, high],
                           "implicit": [image.property("implicitWidth"), image.property("implicitHeight")]}
said["warnings"] = [str(w) for w in quick.warnings]
print(json.dumps(said))
sys.stdout.flush()
os._exit(0)
"""


@pytest.mark.parametrize("scale", [2, 1.5])
def test_on_a_screen_of_more_pixels_to_a_point_a_living_picture_is_its_own_points_drawn_finer(scale):
    """The user, 2026-12-11, of the Mac's window: «все элементы орбитальных шаров овальные не так как оригинал».
    Qt asks an image provider for `sourceSize` times the screen's pixels to a point by itself, and LiveImage named
    that size in pixels already: on a Mac's screen (two to a point) a frame was asked at four times its points, at
    Windows' 150 % - at two and a quarter. The field and the card's dots count their canvas from the picture's size:
    they drew a canvas twice as wide as the item (every particle half its size, four times as many), and what was
    over 2048 pixels was cut each way on its own - an oval. Now a frame is asked at the screen's pixels once: in a
    window of its own on such a screen the field's canvas is its item's points, the ball's, the figure's and the
    dots' frames are as many pixels as they are shown at, and each lies on its item point for point."""
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_SCALE_FACTOR=str(scale))
    done = subprocess.run([sys.executable, "-c", SCALED], cwd=PROJECT_ROOT, env=env, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=120)  # fmt: skip
    assert done.returncode == 0, done.stderr[-3000:]
    said = json.loads(done.stdout.strip().splitlines()[-1])
    assert said["scale"] == scale and said["warnings"] == [], said
    field, orb, figure, dots = (said["items"][name] for name in ("field", "orb", "figure", "dots"))
    assert field["points"] == [900, 600] and field["asked"] == [900 * scale, 600 * scale], field
    assert field["more"][3] == 100 * scale  # the pixels to a point the drawing is told: its canvas is 900 by 600
    assert orb["asked"][0] == 200 * live.ORB_ROOM * scale and figure["asked"][0] == 180 * scale, (orb, figure)
    assert abs(dots["asked"][0] - 64) <= 1, dots  # the dots keep two pixels to a point of theirs on any screen
    for name, item in said["items"].items():
        assert item["given"][0] == item["asked"][0], (name, item)  # none of them over the largest: as asked
        if name != "dots":  # at the screen's pixels: point for point on its item (the dots' pixels are their own)
            assert all(abs(a - b) <= 1 for a, b in zip(item["implicit"], item["points"], strict=True)), (name, item)


def lit_in(picture, x0: int, y0: int, x1: int, y1: int, over: int = 40) -> int:
    """How many of a picture's points in a box have something drawn."""
    return sum(picture.pixelColor(x, y).alpha() > over for y in range(y0, y1) for x in range(x0, x1))


def test_the_field_is_the_orb_s_points_over_a_whole_canvas_drifting_and_answering_the_mouse(qapp):  # noqa: F811
    """Design.md, Д15.8, the user's word («если в студии пусто то должно быть частицы как у орбитальный шары но оно
    должно покрывать весь окно студии и должно быть интерактивным, но иконк не должно исчезнуть»): the drawing "field"
    is the canvas's own shape, not a square; its points stand over the whole of it, drift, and come round; round the
    mark and the words in the middle there are none, by the edges they fade; near the cursor they give way, a press
    opens them wider."""
    from app.ui.live import FIELD_LOOP, field_drift, field_turn, frame_image

    wide, tall = 660, 440
    lavender, cream = "#b8a4e3", "#f3ede2"

    def image(frame=0, more=()):
        return frame_image("field", frame, -1, (lavender, cream), wide, more, tall)

    rest = image()
    assert (rest.width(), rest.height()) == (wide, tall)  # a wide drawing: as wide and as tall as asked
    for column in range(3):  # over the whole canvas: each ninth of it has its points
        for row in range(3):
            box = (column * wide // 3 + 4, row * tall // 3 + 4, (column + 1) * wide // 3 - 4, (row + 1) * tall // 3 - 4)
            assert lit_in(rest, *box) > 12, (column, row)
    assert bytes(image().constBits()) == bytes(rest.constBits())  # a frame is the same picture each time it is asked
    assert bytes(image(90).constBits()) != bytes(rest.constBits())  # three seconds on: they have drifted
    assert all(field_drift(i, FIELD_LOOP) == field_drift(i, 0) for i in range(2))  # the loop's end is its start
    assert all(field_turn(i, FIELD_LOOP) == field_turn(i, 0) for i in range(2))
    assert field_turn(0, 300)[0] > 0 > field_turn(1, 300)[0]  # the two discs turn against one another

    # round the mark and the words - nothing; by the canvas's edge - nothing
    calm = image(0, (-1, -1, 0, 100, 500, 500, 180, 220))
    middle = (wide // 2 - 50, tall // 2 - 40, wide // 2 + 50, tall // 2 + 40)
    assert lit_in(rest, *middle) > 6 and lit_in(calm, *middle) == 0
    assert lit_in(rest, 0, 0, wide, 3) == 0 and lit_in(rest, 0, tall - 3, wide, tall) == 0
    assert lit_in(rest, 0, 0, 3, tall) == 0 and lit_in(rest, wide - 3, 0, wide, tall) == 0

    # the mouse: a point of the field under the cursor gives way - its place is clear; a press clears far more
    at = next((x, y) for y in range(110, 200) for x in range(150, 260) if rest.pixelColor(x, y).alpha() > 120)
    aim = (round(1000 * at[0] / wide), round(1000 * at[1] / tall))

    def round_it(picture, reach):
        return lit_in(picture, at[0] - reach, at[1] - reach, at[0] + reach, at[1] + reach)

    hover, pressed = image(0, (*aim, 0, 100)), image(0, (*aim, 20, 100))
    assert round_it(rest, 12) > 0 and round_it(hover, 12) == 0
    assert round_it(hover, 45) > 10 and round_it(pressed, 45) == 0  # thrown wide from where the cursor is
    far = (wide - 200, tall - 160, wide - 40, tall - 40)  # away from the cursor nothing has moved
    assert bytes(pressed.copy(*far[:2], 160, 120).constBits()) == bytes(rest.copy(*far[:2], 160, 120).constBits())
    # at twice the screen's pixels the same canvas: twice as wide a picture, the points where they were
    twice = frame_image("field", 0, -1, (lavender, cream), 2 * wide, (-1, -1, 0, 200), 2 * tall)
    assert (twice.width(), twice.height()) == (2 * wide, 2 * tall)
    assert lit_in(twice, 2 * at[0] - 2, 2 * at[1] - 2, 2 * at[0] + 3, 2 * at[1] + 3, over=90) > 2


def test_a_picture_too_large_is_the_drawing_asked_for_held_smaller_not_cut_one_way(qapp):  # noqa: F811
    """The user, 2026-12-11, of the Mac's window: «все элементы орбитальных шаров овальные не так как оригинал».
    A picture's width and its height were each cut at 2048 pixels on their own. On a Mac's screen - two pixels to a
    point - the empty Studio's field is wider than that in an ordinary window (1096 points, 2192 pixels) and not as
    tall: its picture came 2048 wide, drawn for a canvas of 1024 points, and was stretched across the item - every
    particle, the wave's ring, the ball the field falls into were wider than tall. Now a picture too large is the
    drawing asked for, held smaller with its proportions kept: laid on its item it is stretched alike both ways,
    and the canvas is the one asked for, point for point."""
    from app.ui.live import LiveProvider, frame_image

    lavender, cream = "#b8a4e3", "#f3ede2"
    colours = f"?{lavender[1:]}-{cream[1:]}"
    provider = LiveProvider()
    wide, tall = 1096, 840  # the field of a window 1440 points wide, in points

    def asked(density):
        numbers = (-1, -1, 0, density)
        return f"field/0/-1{''.join(f'/{n}' for n in numbers)}{colours}"

    got = provider.requestImage(asked(200), QSize(), QSize(2 * wide, 2 * tall))  # at a Mac's two pixels to a point
    assert max(got.width(), got.height()) == 2048  # no larger than the largest
    assert abs(got.width() / got.height() - wide / tall) < 0.002  # and as wide to its height as its item
    # the canvas it shows is the one asked for: where the field has a point at one pixel to a point, it has it here
    plain = frame_image("field", 0, -1, (lavender, cream), wide, (-1, -1, 0, 100), tall)
    assert (plain.width(), plain.height()) == (wide, tall)  # under the largest: as wide and as tall as asked
    points: list[tuple[int, int]] = []  # forty of its points in the right half, apart from one another
    for y in range(60, tall - 60, 2):
        for x in range(wide // 2, wide - 60):
            if plain.pixelColor(x, y).alpha() > 150 and all(abs(x - a) + abs(y - b) > 12 for a, b in points[-6:]):
                points.append((x, y))
        if len(points) >= 40:
            break
    assert len(points) >= 40
    across, down = got.width() / wide, got.height() / tall
    there = [lit_in(got, round(x * across) - 3, round(y * down) - 3, round(x * across) + 4, round(y * down) + 4,
                    over=90) > 2 for x, y in points]  # fmt: skip
    assert sum(there) >= 38, sum(there)  # the old cut's picture - a narrower canvas, stretched - had 2 of the 40
    # the dots of a picture being made count their canvas the same way: a wide card of a large window on such a screen
    across, down = 1536, 864
    card = frame_image("dither", 0, -1, (cream,), across, (500, 500, 100, 16), down)
    large = frame_image("dither", 0, -1, (cream,), 2 * across, (500, 500, 200, 16), 2 * down)
    assert large.size() == QSize(2048, 1152)
    dots: list[tuple[int, int]] = []  # its swollen dots round the point, apart from one another
    for y in range(40, down - 40, 3):
        for x in range(40, across - 40):
            if card.pixelColor(x, y).alpha() > 200 and all(abs(x - a) + abs(y - b) > 30 for a, b in dots[-8:]):
                dots.append((x, y))
    assert len(dots) >= 12  # each is where it was (the old cut's picture, 2048 by 2048: none of them)
    assert all(large.pixelColor(round(x * 2048 / across), round(y * 1152 / down)).alpha() > 150 for x, y in dots)
    # a square drawing too large is square still, and one under the largest is as large as asked
    ball = provider.requestImage(f"orb/0/40{colours}", QSize(), QSize(2400, 2400))
    assert (ball.width(), ball.height()) == (2048, 2048)
    assert provider.requestImage(asked(200), QSize(), QSize(1800, 1400)).size() == QSize(1800, 1400)


def test_a_press_sends_a_wave_through_the_field_and_over_the_orb(qapp):  # noqa: F811
    """Design.md, Д15.13 (the user, 2026-12-11: «при нажатие оно просто расходится вокруг курсора и всё нужен волна»):
    a press sends a wave out from where it was - two rings, the second behind the first and weaker, running to the
    canvas's farthest corner, quick at first, dying away as they spread. The points a ring passes are lifted outward
    and lie brighter; the rest of the field is as it was, point for point. No wave while the field falls into the
    work's ball; the orb's points are lifted the same way."""
    from app.ui.live import FIELD_WAVE_BAND, FIELD_WAVE_NEXT, FIELD_WAVE_PUSH, frame_image, wave_ring

    assert wave_ring(0, 500, 40) == (0, 40) and wave_ring(1, 500, 40) == (500, 0)
    radii = [wave_ring(at / 10, 500, 40)[0] for at in range(11)]
    lifts = [wave_ring(at / 10, 500, 40)[1] for at in range(11)]
    assert radii == sorted(radii) and lifts == sorted(lifts, reverse=True)
    assert radii[3] - radii[2] > radii[9] - radii[8]  # quick at first, slowing

    wide, tall = 660, 440
    lavender, cream = "#b8a4e3", "#f3ede2"
    press = (300, 450)  # thousandths of the canvas
    here = (wide * press[0] / 1000, tall * press[1] / 1000)

    def image(wave=0, fallen=0):
        return frame_image("field", 0, -1, (lavender, cream), wide, (-1, -1, 0, 100, 0, 0, 0, 0, fallen, 500, 500, 100,
                                                                     *press, wave), tall)  # fmt: skip

    rest = image()
    same = lambda one, other: bytes(one.constBits()) == bytes(other.constBits())  # noqa: E731
    assert same(image(100), rest)  # the wave has run out: the field as it was
    span = max(((x - here[0]) ** 2 + (y - here[1]) ** 2) ** 0.5 for x in (0, wide) for y in (0, tall)) + FIELD_WAVE_BAND

    def changed(going):
        """Points of the picture that are not as at rest: on the wave's rings, and off them."""
        first, push = wave_ring(going / 100, span, FIELD_WAVE_PUSH)
        rings = [r for r in (first, first - FIELD_WAVE_NEXT) if r > 0]
        picture = image(going)  # held while its bytes are read: they are the picture's own
        waved, plain = bytes(picture.constBits()), bytes(rest.constBits())
        on = off = 0
        for y in range(tall):
            for x in range(wide):
                at = 4 * (y * wide + x)
                if waved[at : at + 4] == plain[at : at + 4]:
                    continue
                far = ((x - here[0]) ** 2 + (y - here[1]) ** 2) ** 0.5
                if any(r - FIELD_WAVE_BAND - 6 < far < r + FIELD_WAVE_BAND + push + 6 for r in rings):
                    on += 1
                else:
                    off += 1
        return on, off, rings

    on, off, rings = changed(30)
    assert len(rings) == 2 and on > 300 and off == 0, (on, off, rings)  # both rings on the canvas, nothing else moved
    later, off_later, rings_later = changed(60)
    assert rings_later[0] > rings[0] + 80 and later > 100 and off_later == 0, (later, off_later, rings_later)
    # the points high on a ring are drawn brighter and larger: the field with a wave in it holds more light
    light = lambda picture: sum(bytes(picture.constBits())[3::4])  # noqa: E731
    assert light(image(15)) > 1.05 * light(rest)
    # falling into the work's ball the field makes no wave
    assert same(image(30, fallen=50), image(0, fallen=50))

    def orb(wave):
        return frame_image("orb", 30, 40, (lavender, cream), 300, (20, -1, 1, 38, 45, 0, 38, 45, wave))

    assert not same(orb(40), orb(0))  # over the ball too
    assert same(orb(100), orb(0))


def test_the_dots_of_a_picture_being_made_are_the_example_s_grid_swelling_round_a_point(qapp):  # noqa: F811
    """Design.md, Д15.8, the user's example («Image Generation» of BeUI, MIT - its arithmetic): the drawing "dither" is
    a grid of small faint dots ten points apart in the card's own shape; round the point the dots are larger, brighter
    and pushed outward - the nearest the most, none past 0.38 of the card's smaller side; the point elsewhere - the
    swell is there; the card's rounded corners cut the dots."""
    from app.ui.live import DITHER_FAINT, DITHER_GAP, DITHER_PUSH, DITHER_REACH, dither_felt, frame_image

    wide, tall = 300, 200
    reach = DITHER_REACH * tall

    def image(x=500, y=500, corner=0, density=100):
        return frame_image("dither", 0, -1, ("#f3ede2",), wide * density // 100, (x, y, density, corner),
                           tall * density // 100)  # fmt: skip

    def light(picture, x, y, reach=3):  # the light of what is drawn round a place
        box = [(i, j) for j in range(y - reach, y + reach) for i in range(x - reach, x + reach)]
        return sum(picture.pixelColor(i, j).alpha() for i, j in box)

    card = image()
    assert (card.width(), card.height()) == (wide, tall)
    assert (DITHER_GAP, DITHER_PUSH) == (10, 9) and abs(reach - 76) < 0.01
    assert dither_felt(0, reach) == 1 and dither_felt(reach, reach) == 0 and dither_felt(2 * reach, reach) == 0
    # far from the point: a faint dot at every tenth point, nothing between them
    one = light(card, 20, 20)
    assert 20 < one < 255 * DITHER_FAINT * 2.5 and light(card, 25, 25, 2) == 0
    assert abs(light(card, 40, 180) - one) <= 2 and abs(light(card, 280, 30) - one) <= 2
    # near it: the dot thirty points to the right of the point is pushed out - some four points - and far brighter
    felt = dither_felt(30, reach)
    out = round(180 + felt * felt * DITHER_PUSH)
    assert out == 184 and light(card, out, 100) > 8 * one
    assert light(card, 180, 100, 1) == 0  # it left its place
    assert light(card, 150, 100) > light(card, out, 100)  # the dot at the point itself: the largest, where it was
    # the point elsewhere: the swell is there, and the middle is as the rest
    left = image(x=200)  # 60 points from the left edge
    assert light(left, 60, 100, 30) > 3 * light(card, 60, 100, 30)
    assert light(left, 240, 100, 30) < light(card, 150, 100, 30) / 3
    # the card's corners cut the dots; twice the screen's pixels - the same card, twice as large
    assert light(image(corner=40), 10, 10) == 0 and light(card, 10, 10) > 0
    twice = image(density=200)
    assert (twice.width(), twice.height()) == (2 * wide, 2 * tall)
    assert light(twice, 2 * out, 200, 6) > 3 * light(card, out, 100)


def test_the_empty_studio_lies_under_the_orb_s_particles_and_they_answer_the_mouse(qapp):  # noqa: F811
    """Design.md, Д15.8, the user's word: while nothing is on the Studio's canvas - by hand, the sound's, the
    director's - the particles lie over the whole of its centre, behind the mark and the words, which stay; they go on
    the clock and answer the mouse (the cursor read at the clock's tick, a press thrown and sprung back); a work begun
    - they are gone; less motion - they stand and the mouse moves nothing."""
    from app.ui.main import QuickApp
    from tests.test_ui import FakeClient, item_named, item_saying

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        app.setMotion("on")
        client = FakeClient()
        client.visual_videos = [{"model_id": "wan", "name": "Wan2.2 TI2V 5B Turbo", "tier": "video", "size": 832,
                                 "steps": 4, "cfg": 1.0, "modes": ["text"]}]  # fmt: skip
        for program in client.program_list:
            program["fresh"] = False
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view, window, clock = app.visual_view, quick.window, quick.live
        app.openUi("draw")
        wait_until(lambda: not app.bg.busy and view.hasModels and view.hasVideo)
        window.resize(1280, 860)
        window.show()
        window.requestActivate()  # it goes in the window the person works in: in another program - it stands
        wait_until(window.isActive)
        root = window.contentItem()
        studio, field = item_named(root, "studioView"), item_named(root, "studioField")
        wait_until(lambda: field.property("visible") and field.property("opacity") == 1)
        picture = item_named(field, "fieldImage")
        window.grabWindow()
        assert (field.width(), field.height()) == (studio.width(), studio.height())  # the whole of the Studio's centre
        assert picture.property("picture") == "field" and picture.property("going")
        assert item_named(picture, "liveImage").property("source").toString().startswith("image://live/field/")
        assert clock._timer.isActive() and clock._timer.interval() == round(1000 / live.RATES["field"][0])
        # the mark and the words stand as they were, and the particles keep off them: the calm place is theirs
        scene, words = item_named(root, "visualScene"), item_saying(studio, "Здесь появится картинка")
        assert scene.property("visible") and words is not None
        said = more(picture)
        at = words.mapToItem(field, QPointF(words.width() / 2, 0))
        assert said[:3] == [-1, -1, 0] and abs(said[4] - 1000 * at.x() / field.width()) < 2
        assert said[6] * field.width() / 1000 > words.property("contentWidth") / 2 + 60 and said[7] > 0

        # the mouse: the cursor's place at the clock's tick, oftener while it moves; a press thrown, then sprung back
        spot = field.mapToScene(QPointF(field.width() * 0.3, field.height() * 0.25)).toPoint()
        QTest.mouseMove(window, spot + QPoint(6, 6))
        QTest.mouseMove(window, spot)
        # the place is read at the clock's tick: one falling between the two moves reads the first of them, six
        # points off - the bound's very edge (GitHub's Mac, 2026-12-12: 307, 258) -, the next one reads the spot
        wait_until(lambda: abs(more(picture)[0] - 300) < 8 and abs(more(picture)[1] - 250) < 8)
        assert picture.property("fps") == app_live_fps(quick, "field-touched")
        QTest.mousePress(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, spot)
        wait_until(lambda: more(picture)[2] > 10)
        # Д15.13 (the user, 2026-12-11: «при нажатие оно просто расходится вокруг курсора и всё нужен волна… и при
        # нажатом куросре когда я буду двигать курсор оно не должно само сброситься как сейчас»): the press sends a
        # wave from where it was; held, the particles stay open round the cursor wherever it goes - on the old
        # code the first move let them go
        wait_until(lambda: more(picture)[14] > 0)
        assert abs(more(picture)[12] - 300) < 8 and abs(more(picture)[13] - 250) < 8
        assert picture.property("fps") == app_live_fps(quick, "field-touched")
        for step in range(1, 7):
            QTest.mouseMove(window, spot + QPoint(40 * step, 20 * step))
        there = round(1000 * (field.width() * 0.3 + 240) / field.width())
        wait_until(lambda: abs(more(picture)[0] - there) < 8)  # the cursor's new place, the button down
        wait_until(lambda: more(picture)[14] == 0, timeout=4)  # the wave has run out
        assert more(picture)[2] > 10, "held and moved: the particles stay open"
        assert abs(more(picture)[12] - 300) < 8  # the wave began where the press was, not where the cursor went
        QTest.mouseRelease(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, spot + QPoint(240, 120))
        wait_until(lambda: more(picture)[2] == 0, timeout=3)
        wait_until(lambda: picture.property("fps") == app_live_fps(quick, "field"), timeout=4)  # the cursor rests

        view.pickMode("audio")  # the sound's empty stage, and the director's: the same particles
        wait_until(lambda: not app.bg.busy)
        window.grabWindow()
        assert field.property("shown") and item_named(root, "audioScene").property("visible")
        view.pickMode("picture")
        app.film_view.setKind("director")
        wait_until(lambda: not app.bg.busy and item_named(root, "filmScene").property("visible"))
        window.grabWindow()
        assert field.property("shown")
        film_words = item_named(root, "filmCanvasText")
        assert more(picture)[6] * field.width() / 1000 > film_words.property("contentWidth") / 2 + 60
        app.film_view.setKind("hand")
        wait_until(lambda: field.property("shown"))

        app.setMotion("off")  # less motion: it stands on its frame, the mouse moves nothing
        wait_until(lambda: not picture.property("going"))
        QTest.mouseMove(window, spot + QPoint(20, 20))
        for _ in range(20):
            QApplication.processEvents()
        assert field.property("visible") and picture.property("frame") == 0 and more(picture)[:3] == [-1, -1, 0]
        app.setMotion("on")

        view.open("рыжая лиса")  # a work begun: the canvas is the work's, the particles gone
        view.draw()
        wait_until(lambda: not app.bg.busy and client.visual_calls)
        wait_until(lambda: not field.property("shown") and not field.property("visible"), timeout=3)
        assert not picture.property("going")
        assert quick.warnings == []
    finally:
        app.setMotion("system")
        quick.close()


def test_a_picture_being_made_stands_as_a_card_of_dots_with_its_size_its_words_and_what_there_is_of_it(qapp):  # noqa: F811
    """Design.md, Д15.8, the user's example («анимация для генерации видео нужно так сделать как последний два фото»):
    while the Studio makes a picture or a video its canvas holds the card - a grid of dots in the frame's own shape,
    the frame's size in a chip, under it the turning mark, the work's words, its percent and the description in
    quotes; the point the dots swell round wanders and follows the mouse. Its last part: the preview under the dots,
    the dots fainter, «Довожу детали». Done: the card goes and the picture stands. It did not come out: the card is
    gone at once, the Studio's own failed look in its place. The orb is «Режиссёр»'s."""
    import base64

    from app.ui.main import QuickApp
    from tests.test_ui import PICTURE, FakeClient, item_named, item_saying, send

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        app.setMotion("on")
        client = FakeClient()
        client.visual_videos = [{"model_id": "wan", "name": "Wan2.2 TI2V 5B Turbo", "tier": "video", "size": 832,
                                 "steps": 4, "cfg": 1.0, "modes": ["text"]}]  # fmt: skip
        for program in client.program_list:
            program["fresh"] = False
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view, window, clock = app.visual_view, quick.window, quick.live
        view.open("рыжая  лиса\nв снегу")
        app.openUi("draw")
        wait_until(lambda: not app.bg.busy and view.hasModels and view.hasVideo)
        window.resize(1280, 860)
        window.show()
        root = window.contentItem()
        card, orb = item_named(root, "visualCard"), item_named(root, "visualOrb")
        assert not card.property("visible") and item_named(root, "visualScene").property("visible")

        view.draw()
        wait_until(lambda: not app.bg.busy and client.visual_calls)
        job = {**client.visual_jobs_list[0], "status": "running", "updated_at": "2026-12-10T10:00:01.000Z"}
        send(app, "visual.changed", {"job": job})
        wait_until(lambda: card.property("visible") and card.property("opacity") == 1, timeout=3)
        window.grabWindow()
        assert card.property("active") and not orb.property("visible")
        assert not item_named(root, "visualScene").property("visible")
        assert not item_named(root, "visualCanvasText").property("visible")  # the card says the work's words
        assert not item_named(root, "visualStatus").property("visible")
        tile, dots = item_named(card, "cardTile"), item_named(card, "cardDots")
        assert tile.width() == tile.height() == card.property("room") > 150  # 1024 by 1024: a square
        assert item_saying(card, "1024 × 1024") is not None
        assert item_named(card, "cardWords").property("text") == "Загружаю модель…"
        assert item_named(card, "cardPrompt").property("text") == "«рыжая лиса в снегу»"  # one line
        assert item_named(card, "cardPercent").property("text") == ""  # no percent said yet
        assert dots.property("picture") == "dither" and dots.property("going") and dots.property("opacity") == 1
        assert item_named(dots, "liveImage").property("source").toString().startswith("image://live/dither/")
        assert clock._timer.isActive() and clock._timer.interval() == round(1000 / live.RATES["dither"][0])
        # the point wanders by itself, and follows the mouse over the card
        began = more(dots)[:2]
        wait_until(lambda: more(dots)[:2] != began)
        assert all(300 < n < 700 for n in more(dots)[:2])  # round the middle
        spot = tile.mapToScene(QPointF(tile.width() * 0.2, tile.height() * 0.8)).toPoint()
        QTest.mouseMove(window, spot + QPoint(4, 4))
        QTest.mouseMove(window, spot)
        wait_until(lambda: abs(more(dots)[0] - 200) < 30 and abs(more(dots)[1] - 800) < 30, timeout=4)
        QTest.mouseMove(window, QPoint(5, 5))

        # its last part: what there is of the picture under the dots, the dots fainter
        step = {"id": job["id"], "step": 3, "steps": 4, "preview": base64.b64encode(PICTURE).decode()}
        send(app, "visual.progress", step)
        wait_until(lambda: card.property("refining"))
        preview = item_named(card, "cardPreview")
        assert preview.property("source").toString().startswith("image://pictures/preview/")
        assert item_named(root, "visualPicture").property("source").toString() == ""  # not the tile's: the card's
        wait_until(lambda: preview.property("opacity") == 0.62 and dots.property("opacity") == 0.48, timeout=3)
        # (Д15.10; the user, 2026-12-11: «начни исправление мелочи») the preview's corners are rounded, as the card's:
        # just inside its corner the card's own colour stands, not the picture's - it stood square (the old code:
        # the picture at all four points); further in, the picture
        shot, tone = window.grabWindow(), QColor(app.theme.p["card"])
        corner = tile.mapToScene(QPointF(0, 0)).toPoint()

        def off(x, y):  # how far the point's colour is from the card's
            seen = shot.pixelColor(corner.x() + x, corner.y() + y)
            return max(abs(seen.red() - tone.red()), abs(seen.green() - tone.green()), abs(seen.blue() - tone.blue()))

        assert item_named(card, "cardPreviewFrame").property("visible")
        assert sum(off(x, y) <= 6 for x, y in ((5, 5), (6, 5), (5, 6), (6, 6))) >= 3, "the corner is the card's"
        assert sum(off(x, y) > 12 for x, y in ((24, 24), (30, 24), (24, 30), (36, 36))) >= 3, "the picture, further in"
        assert item_named(card, "cardWords").property("text") == "Довожу детали: шаг 3 из 4"
        assert item_named(card, "cardPercent").property("text") == "75 %"
        assert view.statusText == "рисую: шаг 3 из 4"  # the capsule's and the queue's words are as they were

        send(app, "visual.changed", {"job": {**job, "status": "done", "seconds": 4.5, "file": "2026-12/v1.png",
                                             "updated_at": "2026-12-10T10:00:09.000Z"}})  # fmt: skip
        wait_until(lambda: not app.bg.busy and view.done)
        made_picture = item_named(root, "visualPicture")
        wait_until(lambda: not card.property("visible") and made_picture.property("opacity") == 1, timeout=3)
        assert made_picture.property("source").toString() == f"image://pictures/job/{job['id']}"
        assert not dots.property("going")

        # a video: the card in its frame's shape; with nothing to show under the dots they stay whole
        view.setMode("video")
        view.draw()
        wait_until(lambda: not app.bg.busy and len(client.visual_calls) == 2)
        video = {**client.visual_jobs_list[0], "status": "running", "updated_at": "2026-12-10T10:01:01.000Z"}
        send(app, "visual.changed", {"job": video})
        wait_until(lambda: card.property("visible") and card.property("opacity") == 1, timeout=3)
        window.grabWindow()
        assert abs(tile.width() / tile.height() - 832 / 480) < 0.02 and tile.width() == card.property("room")
        assert item_saying(card, "832 × 480") is not None
        assert item_named(card, "cardWords").property("text") == "Снимаю видео — это минута или больше…"
        send(app, "visual.progress", {"id": video["id"], "step": 16, "steps": 20, "seconds": 80.0, "preview": ""})
        wait_until(lambda: card.property("refining"))
        assert item_named(card, "cardWords").property("text") == "Довожу детали: шаг 16 из 20"
        assert item_named(card, "cardPercent").property("text") == "80 %" and dots.property("opacity") == 1

        send(app, "visual.changed", {"job": {**video, "status": "failed", "error": "движок упал",
                                             "updated_at": "2026-12-10T10:01:09.000Z"}})  # fmt: skip
        wait_until(lambda: orb.property("failed"))
        assert not card.property("visible")  # at once: the failed look stands in its place
        wait_until(lambda: orb.property("visible") and item_named(root, "visualCanvasText").property("visible"))
        assert item_named(root, "visualCanvasText").property("text").endswith("движок упал")
        assert quick.warnings == []
    finally:
        app.setMotion("system")
        quick.close()


def test_the_field_falls_together_into_the_ball_where_the_work_will_stand(qapp):  # noqa: F811
    """Design.md, Д15.9 (the user, 2026-12-11: «при нажатие на снимать видео или типа того оно просто исчезает и вместо
    него появится сам орбитальный шар нужно сделать более красиво при нажатие на снимать его нужно все частицы в поле
    нужно сжимать на орбитальный шар»). The field's drawing is told how far it has fallen and the ball it falls into:
    not fallen - its points lie over the whole canvas; fallen whole - every one of them is in the ball, none outside
    it; halfway - between the two. On the old code the fall's numbers change nothing."""
    wide, tall, middle, radius = 900, 600, (450, 270), 90

    def far(fallen: int) -> tuple[float, int]:
        """The lit point farthest from the ball's middle, and how many are lit."""
        said = (-1, -1, 0, 100, 500, 500, 0, 0, fallen, 500, 450, 100)  # the ball: the middle of 900 x 600, 90 points
        picture = live.frame_image("field", 30, -1, ("#b8a4e3", "#f3ede2"), wide, said, tall)
        reach, count = 0.0, 0
        for y in range(0, tall, 2):
            for x in range(0, wide, 2):
                if picture.pixelColor(x, y).alpha() > 60:
                    count += 1
                    reach = max(reach, math.hypot(x - middle[0], y - middle[1]))
        return reach, count

    whole, halfway, ball = far(0), far(50), far(100)
    assert whole[0] > 400 and whole[1] > 100, whole  # over the whole canvas
    assert ball[0] <= radius + 3 and ball[1] > 100, ball  # all of it in the ball
    assert radius + 40 < halfway[0] < whole[0] - 40, (whole, halfway, ball)


def test_a_work_begun_the_studios_particles_fall_into_a_ball_and_the_card_comes_out_of_it(qapp):  # noqa: F811
    """Д15.9, in the window: the Studio empty, its particles over the canvas; a picture asked for - the field does not
    go out: it falls together (`gather` 0 → 1, said to its drawing with the ball's place and size) where the card will
    stand, the mark, the words and the card itself out of the way meanwhile; then the card comes and the field is
    gone. The work stopped with nothing made - the particles fly back out of the ball. Less motion: no fall, the card
    at once. On the old code the field has no fall: it fades and the card stands at once."""
    from app.ui.main import QuickApp
    from tests.test_ui import FakeClient, item_named, send

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        app.setMotion("on")
        client = FakeClient()
        for program in client.program_list:
            program["fresh"] = False
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view, window = app.visual_view, quick.window
        view.open("рыжая лиса")
        app.openUi("draw")
        wait_until(lambda: not app.bg.busy and view.hasModels)
        window.resize(1280, 860)
        window.show()
        window.requestActivate()
        wait_until(window.isActive)
        root = window.contentItem()
        field, card = item_named(root, "studioField"), item_named(root, "visualCard")
        picture = item_named(field, "fieldImage")
        wait_until(lambda: field.property("visible") and field.property("opacity") == 1)
        assert field.property("gather") == 0 and not field.property("falling") and more(picture)[8] == 0

        view.draw()
        wait_until(lambda: not app.bg.busy and client.visual_calls)
        job = {**client.visual_jobs_list[0], "status": "running", "updated_at": "2026-12-11T10:00:01.000Z"}
        send(app, "visual.changed", {"job": job})
        wait_until(lambda: field.property("falling"))
        seen, end = [], time.monotonic() + 4
        while time.monotonic() < end:
            QApplication.processEvents()
            if not field.property("falling"):
                break
            seen.append((field.property("gather"), more(picture)[8], card.property("visible"),
                         field.property("opacity"), item_named(root, "visualScene").property("visible"),
                         item_named(root, "visualCanvasText").property("visible")))  # fmt: skip
            time.sleep(0.005)
        gathers = [one[0] for one in seen]
        assert gathers == sorted(gathers) and gathers[0] < 0.3 and field.property("gather") == 1, gathers[::10]
        assert max(one[1] for one in seen) >= 90, "its drawing is told how far it has fallen"
        assert not any(one[2] or one[4] or one[5] for one in seen), "the card, the mark and the words wait for the ball"
        assert all(one[3] > 0.9 for one in seen[3:]), "it does not go out on its way"
        for name in ("visualScene", "visualCanvasText", "visualStatus"):  # nor in the moment before the card is seen
            assert not item_named(root, name).property("visible"), name
        said = more(picture)
        at = card.mapToItem(field, QPointF(card.width() / 2, 0))  # under the card's own middle, a ball of its size
        assert abs(said[9] * field.width() / 1000 - at.x()) < 3 and 250 < said[10] < 750 and said[11] > 20, said
        wait_until(lambda: card.property("visible") and card.property("opacity") == 1, timeout=3)
        wait_until(lambda: not field.property("visible"), timeout=3)
        assert not picture.property("going")

        # stopped, nothing made: the canvas is empty again - out of the ball
        send(app, "visual.changed", {"job": {**job, "status": "cancelled", "updated_at": "2026-12-11T10:00:05.000Z"}})
        wait_until(lambda: field.property("shown") and field.property("gather") < 1, timeout=3)
        wait_until(lambda: field.property("gather") == 0 and field.property("opacity") == 1, timeout=4)
        assert not field.property("falling")

        app.setMotion("off")  # less motion: nothing falls, the card at once
        view.draw()
        wait_until(lambda: not app.bg.busy and len(client.visual_calls) == 2)
        again = {**client.visual_jobs_list[0], "status": "running", "updated_at": "2026-12-11T10:01:01.000Z"}
        send(app, "visual.changed", {"job": again})
        wait_until(lambda: card.property("active"))
        for _ in range(20):
            QApplication.processEvents()
        assert not field.property("falling") and field.property("gather") == 0
        assert quick.warnings == []
    finally:
        app.setMotion("system")
        quick.close()


def test_a_film_begun_the_studios_particles_fall_into_the_films_orb_and_it_comes_out_of_them(qapp):  # noqa: F811
    """Д15.9, «Режиссёр» (the user: «при нажатие на снимать видео… вместо него появится сам орбитальный шар… все частицы
    в поле нужно сжимать на орбитальный шар»): a film's scenes begin to be shot over the empty canvas - the orb does
    not stand there at once: the Studio's particles fall together where its ball will be (its middle, its radius), the
    projector out of the way and the film's words already said under it; the orb waits for them and comes out of
    them as they close; then the orb stands and the field is gone. On the old code the orb stands at once."""
    from app.ui.main import QuickApp
    from tests.test_ui import FakeClient, film_scenes, item_named, send

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        app.setMotion("on")
        client = FakeClient()
        client.visual_videos = [{"model_id": "wan", "name": "Wan2.2 TI2V 5B Turbo", "tier": "video", "size": 832,
                                 "steps": 4, "cfg": 1.0, "modes": ["text"]}]  # fmt: skip
        for program in client.program_list:
            program["fresh"] = False
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        view, window, films = app.visual_view, quick.window, app.film_view
        app.openUi("draw")
        wait_until(lambda: not app.bg.busy and view.hasModels and view.hasVideo)
        window.resize(1280, 860)
        window.show()
        window.requestActivate()
        wait_until(window.isActive)
        root = window.contentItem()
        films.setKind("director")
        lamp = client.new_film({"idea": "Ролик о латунной лампе", "seconds": 15})["film"]
        films.load()
        wait_until(lambda: not app.bg.busy and films.hasFilm)
        field, orb = item_named(root, "studioField"), item_named(root, "filmOrb")
        picture, scene = item_named(field, "fieldImage"), item_named(root, "filmScene")
        wait_until(lambda: field.property("visible") and field.property("opacity") == 1)
        assert scene.property("visible") and scene.property("opacity") == 1 and not orb.property("visible")

        send(app, "film.changed", {"film": {**lamp, "status": "filming", "updated_at": "2026-12-11T10:00:00.000Z",
                                            "scenes": film_scenes("filming", "new", "new", "new")}})  # fmt: skip
        wait_until(lambda: field.property("falling"))
        far, close, end = [], [], time.monotonic() + 4
        while time.monotonic() < end:
            QApplication.processEvents()
            if not field.property("falling"):
                break
            seen = (
                field.property("gather"),
                orb.property("active"),
                orb.property("opacity"),
                scene.property("opacity"),
                item_named(root, "filmStatus").property("visible"),
                item_named(root, "filmCanvasText").property("text"),
                field.property("opacity"),
            )
            (far if seen[0] < 0.55 else close).append(seen)
            time.sleep(0.005)
        assert len(far) > 5 and len(close) > 3, (len(far), len(close))
        assert not any(one[1] or one[2] > 0 for one in far), "the orb waits for the particles"
        assert all(one[3] == 0 and not one[4] for one in far + close), "the projector and the line over the scenes"
        assert all(one[5].startswith("Снимаю сцену 1 из 4") for one in far + close), far[0][5]
        assert all(one[6] > 0.9 for one in far + close), "the field does not go out on its way"
        assert close[-1][1] and close[-1][2] > 0, "it comes out of them as they close"
        # where they fall: the orb's own ball - its middle, 0.36 of its square (live.ORB_RADIUS of its picture)
        said = more(picture)
        at = orb.mapToItem(field, QPointF(orb.width() / 2, orb.height() / 2))
        assert abs(said[9] * field.width() / 1000 - at.x()) < 3 and abs(said[10] * field.height() / 1000 - at.y()) < 3
        assert abs(said[11] * field.width() / 1000 - live.ORB_RADIUS * live.ORB_ROOM * orb.width()) < 1, said
        wait_until(lambda: orb.property("opacity") == 1 and not field.property("visible"), timeout=4)
        assert not picture.property("going")

        app.setMotion("off")  # less motion: nothing falls - the orb stands at once, as it did
        send(app, "film.changed", {"film": {**lamp, "status": "ready", "updated_at": "2026-12-11T10:00:05.000Z",
                                            "scenes": film_scenes("new", "new", "new", "new")}})  # fmt: skip
        wait_until(lambda: not app.bg.busy and films.state != "filming" and not orb.property("visible"), timeout=4)
        send(app, "film.changed", {"film": {**lamp, "status": "filming", "updated_at": "2026-12-11T10:00:09.000Z",
                                            "scenes": film_scenes("filming", "new", "new", "new")}})  # fmt: skip
        wait_until(lambda: orb.property("active"))
        assert not field.property("falling") and field.property("gather") == 0
        assert quick.warnings == []
    finally:
        app.setMotion("system")
        quick.close()
