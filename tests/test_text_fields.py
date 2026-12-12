"""`type` into the system's own text fields (the macOS plan, M5.4и), in a real window of another process
(tests/fake_text_window.py): into a text of many lines it goes in at the caret and the rest stays, a field of one line
has its value replaced. The user, 2026-12-08, of a document the agent wiped with one `type` («Привет из AFO.» became
«1»): «Вставка в многострочном». No key is pressed here and nothing is brought in front - on both systems."""

import asyncio
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from hub import computer as pc
from hub import programs, store
from hub.db import Database, migrate
from hub.events import EventBus

WINDOW = Path(__file__).with_name("fake_text_window.py")
MANY = "Привет из AFO.\nВторая строка."
CARET = len("Привет")
pytestmark = pytest.mark.skipif(sys.platform not in ("win32", "darwin"), reason="the layers are Windows' and a Mac's")


@pytest.fixture
def fields():
    """The window's entry in the layer's own list."""
    if sys.platform == "darwin":
        from hub import computer_mac as mac

        if not mac.trusted():
            pytest.skip("the Mac gives this process no «Accessibility» permission")
        if mac.screen_locked():
            pytest.skip("the Mac's screen is locked - the window is checked once the user is back")
    title = f"Поля {os.getpid()}-{time.monotonic_ns() % 10**6}"
    proc = subprocess.Popen([sys.executable, str(WINDOW), title, MANY, str(CARET), "Анна"])
    try:
        end, window = time.monotonic() + 20, None
        while window is None and time.monotonic() < end:
            assert proc.poll() is None, "the window's process ended"
            time.sleep(0.2)
            window = next((w for w in pc.top_windows() if w["title"] == title), None)
        assert window is not None, "the window did not come"
        time.sleep(0.3)  # it takes its place a moment after it is shown
        yield window
    finally:
        proc.terminate()
        proc.wait(10)


def texts(uia, window) -> tuple[list[dict], list[str]]:
    """The three fields as a look has them - the text, the empty one, the line - and what stands in them."""
    items, _hidden = asyncio.run(uia.run(uia.elements, window["id"], None))
    found = [item for item in items if item["role"] in ("edit", "document")]
    assert len(found) == 3, [(i["role"], i["name"], i["value"]) for i in items]
    found.sort(key=lambda item: item["place"][1])
    return found, [(item["value"] or "").replace("\r\n", "\n").replace("\r", "\n") for item in found]


def test_a_text_that_is_kept_is_told_from_an_empty_one_and_a_field_of_one_line(fields):
    """What `type` does goes by it."""
    uia = pc.Uia()
    try:
        found, stands = texts(uia, fields)
        assert stands == [MANY, "", "Анна"]
        assert [asyncio.run(uia.run(uia.keeps, item)) for item in found] == [True, False, False]
    finally:
        uia.close()


def test_the_elements_own_way_never_wipes_a_text_of_many_lines(fields):
    """The field's own way (no keys): a Mac's text view takes the text at its caret; Windows has no such way - its
    only one puts the value in whole, so the text is left as it is and '' asks for the keyboard. An empty text and a
    field of one line take their value whole, as before."""
    uia = pc.Uia()

    def act(item, text):
        return asyncio.run(uia.run(uia.act, item, "type", text))

    try:
        found, _stands = texts(uia, fields)
        said = [act(found[0], ", Бек"), act(found[1], "раз\nдва"), act(found[2], "Борис")]
        whole = "Привет, Бек из AFO.\nВторая строка." if sys.platform == "darwin" else MANY
        assert texts(uia, fields)[1] == [whole, "раз\nдва", "Борис"]
        assert said == [pc.AT_CARET if sys.platform == "darwin" else "", "typed", "typed"]
    finally:
        uia.close()


@pytest.mark.skipif(sys.platform != "darwin", reason="on Windows this goes by real keys: tests/test_computer_rules.py")
def test_the_agent_adds_to_a_document_on_a_mac_and_is_told_the_rest_stays(tmp_path, fields, monkeypatch):
    """The whole way through the agent's tool, the program not brought in front and no key pressed: the text goes in at
    the caret, the next one after it; the words say so and how to replace all of it. No text at all would have emptied
    the document - said in words, nothing is touched."""

    def never(*_args):
        raise AssertionError("real input was asked for")

    monkeypatch.setattr(pc, "_send", never)
    for name in ("bring_to_front", "press", "type_text", "click_at"):
        monkeypatch.setattr(pc, name, never)
    db = Database(tmp_path / "hub.db")
    db.call(migrate)
    computer = pc.Computer(db, EventBus(db), tmp_path / "computer", watch_person=False)
    run = db.call(lambda c: store.create_conversation(c, kind="agent_run", title="Тест"))

    def allow(conn):
        found, _new = programs.add_manual(conn, fields["exe"], "Python (тест)", "2026-12-13T00:00:00Z")
        programs.decide(conn, found["id"], "allow", "app", "2026-12-13T00:00:00Z")

    async def ask(tool, shown, cover):
        return None

    def go(name, **args):
        call = {"name": name, "input": {"window": fields["id"], **args}}
        return asyncio.run(computer.handle(run, call, asyncio.Event(), ask))

    db.call(allow)
    uia = computer._uia_now()
    try:
        looked, failed = go("screen_look")
        assert not failed, looked
        found, _stands = texts(uia, fields)
        items = computer._looks[(run, fields["id"])]
        number = [next(n for n, i in enumerate(items, 1) if i["place"] == field["place"]) for field in found]
        said, failed = go("screen_act", action="type", element=number[0], text=", Бек")
        assert not failed and said.startswith(f"typed at the caret of [{number[0]}]"), said
        assert "the rest of its text stays" in said and "cmd+a" in said, said
        said, failed = go("screen_act", action="type", element=number[0], text="!\nЯ")
        assert not failed and texts(uia, fields)[1][0] == "Привет, Бек!\nЯ из AFO.\nВторая строка.", said
        said, failed = go("screen_act", action="type", element=number[0], text="")
        assert failed and "cmd+a" in said, said
        said, failed = go("screen_act", action="type", element=number[2], text="Борис")
        assert not failed and said.startswith(f"typed [{number[2]}]"), said
        assert texts(uia, fields)[1] == ["Привет, Бек!\nЯ из AFO.\nВторая строка.", "", "Борис"]
    finally:
        computer.close()
        db.close()
