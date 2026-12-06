"""The shots of the window (tests/shots.py, Design.md Д0.1): the screens come out drawn, without the question that comes
over every mode and without a QML warning; two runs give the same shots point for point, a change is found."""

from PySide6.QtGui import QImage

from common.paths import DATA_DIR_ENV
from tests import shots
from tests.test_ui import qapp  # noqa: F401 - the fixture


def colours(path):
    """How many different colours a grid of points over the picture has: one or two - nothing drawn."""
    image = QImage(str(path))
    return len({image.pixel(x, y) for x in range(0, image.width(), 12) for y in range(0, image.height(), 12)})


def test_the_screens_come_out_drawn_without_the_question_over_them_and_without_a_warning(qapp, tmp_path):  # noqa: F811
    with shots.steady():
        quick = shots.window(qapp)
        try:
            taking = shots.Shots(quick, tmp_path)
            taking.settle()
            question = next(p for p in taking.popups() if p.objectName() == "newProgramPopup")
            assert question.property("opened"), "the fake hub's fresh program should bring the question up"
            taking.chats()
            assert not question.property("opened")
            taking.agent()
            assert taking.taken == ["01-chats-new", "02-chats-open", "07-agent"]
            assert not taking.failed
            for name in taking.taken:
                image = QImage(str(tmp_path / f"{name}.png"))
                assert (image.width(), image.height()) == shots.SIZE
                assert colours(tmp_path / f"{name}.png") > 20, name
            assert quick.warnings == []
        finally:
            quick.close()


def run(qapp, folder, theme):  # noqa: F811
    """One run of the chat's shots, as `python -m tests.shots` does it: a new window on a data folder of its own."""
    with shots.steady():
        quick = shots.window(qapp)
        try:
            quick.controller.setTheme(theme)
            taking = shots.Shots(quick, folder)
            taking.settle()
            taking.chats()
        finally:
            quick.controller.setTheme("dark")
            quick.close()


def test_two_runs_give_the_same_shots_and_a_change_is_found(qapp, tmp_path, monkeypatch):  # noqa: F811
    for name, theme in (("before", "dark"), ("again", "dark"), ("light", "light")):
        monkeypatch.setenv(DATA_DIR_ENV, str(tmp_path / f"data-{name}"))
        run(qapp, tmp_path / name, theme)
    assert shots.compare(tmp_path / "before", tmp_path / "again") == []
    found = shots.compare(tmp_path / "before", tmp_path / "light")
    assert [line.split(":")[0] for line in found] == ["01-chats-new", "02-chats-open"]
    assert all("points differ" in line for line in found)
    assert (tmp_path / "light" / "diff" / "02-chats-open.png").exists()
