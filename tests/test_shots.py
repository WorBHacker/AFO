"""The shots of the window (tests/shots.py, Design.md Д0.1): the screens come out drawn, without the question that comes
over every mode and without a QML warning; two runs give the same shots point for point, a change is found."""

import sys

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


def test_on_a_mac_the_shots_fake_hub_answers_as_a_macs_hub(qapp, tmp_path):  # noqa: F811
    """Д8.5: the shots' fake hub answered as a Windows machine on a Mac too - its shots never showed the chip's one
    memory, the Mac's words of the model menu or the agent's permissions. On a Mac it answers as a Mac's hub: the
    machine card says the one memory, the model menu «на этом Mac» and «уже в памяти», «Программы для агента» the
    permissions macOS asks for; elsewhere the fake hub is as it was."""
    from PySide6.QtCore import QObject

    from tests.test_ui import item_named

    with shots.steady():
        quick = shots.window(qapp)
        try:
            app = quick.controller
            taking = shots.Shots(quick, tmp_path)
            taking.settle()
            app.openChat("c1")  # as every_popup shoots the popups: over an open chat - its advice in the menu
            taking.settle()
            menu, sheet = (quick.window.findChild(QObject, name) for name in ("modelMenu", "programsSheet"))
            taking.one_popup(menu, "modelMenu")
            said = [(i.get("section") or i["name"], i.get("note", "")) for i in app.pane.pickerItems]
            taking.one_popup(sheet, "programsSheet")
            memory = item_named(quick.window.contentItem(), "machineMemory").property("text")
            if sys.platform != "darwin":
                assert memory == "VRAM 8,0/16,0 ГБ · Память 40/79 ГБ"
                assert ("Coder", "уже в видеопамяти · 102 т/с здесь · бесплатно") in said
                assert ("Локальные · на этой видеокарте", "") in said and not app.programs.accessNeeded
                return
            assert memory == "Память 18/32 ГБ"
            assert ("Coder", "уже в памяти · 102 т/с здесь · бесплатно") in said  # the advice, the hub's words
            assert ("Локальные · на этом Mac", "") in said and ("Coder", "загружена в память") in said
            assert app.programs.accessNeeded and [a["name"] for a in app.programs.access] == [
                "Универсальный доступ", "Запись экрана"]  # fmt: skip
            assert taking.taken == ["p-modelMenu", "p-programsSheet"] and not taking.failed
            assert quick.warnings == []
        finally:
            quick.close()
