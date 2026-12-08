"""«Живые элементы» (Design.md, Д10): their drawings as frames (app/ui/live.py), the one clock that steps them, the
moves and springs they take by name."""

import time

import pytest
from PySide6.QtCore import QEvent, QObject, QSize, QUrl
from PySide6.QtGui import QColor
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

    @live.drawing("test-ring", 8, still=3, cached=True)
    def draw(painter, side, frame, level, colours):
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
    assert live.parse("orb/12/40?b8a4e3-f3ede2") == ("orb", 12, 40, ("#b8a4e3", "#f3ede2"))
    assert live.parse("dots/3?") == ("dots", 3, -1, ("#888888",))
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
            f'LiveImage {{ width: 32; height: 32; drawing: "{ring}"; fps: 20; running: true; colours: ["{RED}"] }}'
        )
        component = QQmlComponent(quick.engine)
        component.setData(source.encode(), QUrl())
        element = component.create()
        assert element is not None, component.errors()
        element.setParentItem(window.contentItem())
        wait_until(lambda: clock._timer.isActive() and clock._timer.interval() == 50)
        frames = set()
        end = time.monotonic() + 0.6
        while time.monotonic() < end:
            QApplication.processEvents()
            assert element.property("frame") == (clock.property("time") * 20 // 1000) % 8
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
