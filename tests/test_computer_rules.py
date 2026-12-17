"""The rules of computer control (stage 9.6, D41) without a window: what the agent may press is decided by the real
code of `hub/computer.py` (`Computer.handle` down to the question to the person and to the place of the click), and
what the screen says is given as data - the allowed window, the elements under a point, the element with the focus,
where the window stands now. Nothing here reads or touches a real window, moves the mouse or presses a key: the
functions that would are replaced by ones that write down what they were asked to do, and the one under them all
(`_send`, Windows' SendInput, a Mac's posted events) fails the test if it is ever reached. The rules are one for both
systems (the macOS plan, M5.1): these tests run on Windows and on a Mac, each with its own layer under the rules. The
live window is `tests/test_computer.py`, not run on the person's computer."""

import asyncio
import sys
from types import SimpleNamespace

import pytest

from hub import computer as pc
from hub import programs, store
from hub.db import Database, migrate
from hub.events import EventBus

pytestmark = pytest.mark.skipif(sys.platform not in ("win32", "darwin"), reason="the layers are Windows' and a Mac's")

NO = "not done: the user said no"


def element(role, name="", password=False):
    return {"role": role, "name": name, "password": password}


def focus(role, name="", value=None, text=False, password=False):
    return {"role": role, "name": name, "value": value, "text": text, "password": password}


class Screen:
    """What the screen says, in place of the UI Automation thread: the elements under each point of the window, the
    element with the focus. An element here takes no pattern of its own - a click on it is a real one."""

    def __init__(self):
        self.points: dict[tuple[int, int], list | None] = {}
        self.focus: dict | None = None

    async def run(self, fn, *args):
        return fn(*args)

    def at_point(self, hwnd, x, y):
        return self.points.get((x, y), [])

    def focused_field(self, hwnd):
        return self.focus

    def focused_is_password(self):
        return False

    def act(self, item, action, text, direction, amount):
        return ""

    def keeps(self, item):
        return item["keeps"]

    def focus_into(self, item):
        return True

    def close(self):
        pass


@pytest.fixture
def desk(tmp_path, monkeypatch):
    """A Computer with an allowed window given as data, and what it asked and did written down."""
    db = Database(tmp_path / "hub.db")
    db.call(migrate)
    computer = pc.Computer(db, EventBus(db), tmp_path / "computer", watch_person=False)
    run = db.call(lambda c: store.create_conversation(c, kind="agent_run", title="Тест"))
    window = {"id": 7, "title": "Форма", "program": "Notes", "program_id": "p-notes", "pid": 0,
              "rect": (100, 100, 800, 600)}  # fmt: skip
    asked, done = [], []
    # where the window stands now and which window is under a point of it: itself, until a test says otherwise
    now = {"rect": window["rect"], "over": {"id": 7, "exe": "", "aumid": "", "ours": False}}
    desk = SimpleNamespace(computer=computer, db=db, run=run, window=window, asked=asked, done=done, screen=Screen(),
                           answer=lambda tool, shown: NO, now=now)  # fmt: skip

    async def the_window(hwnd, run_id=""):
        return dict(window)

    async def ask(tool, shown, cover):
        asked.append((tool, shown["element"], cover))
        return desk.answer(tool, shown)

    def act(**args):
        call = {"name": "screen_act", "input": {"window": 7, **args}}
        return asyncio.run(computer.handle(run, call, asyncio.Event(), ask))

    def never(*_args):
        raise AssertionError("a test of the rules reached real input")

    computer.window = the_window
    computer._uia = desk.screen
    desk.act = act
    monkeypatch.setattr(pc, "_send", never)
    monkeypatch.setattr(pc, "bring_to_front", lambda hwnd: True)
    monkeypatch.setattr(pc, "click_at", lambda x, y: done.append(("click", x, y)))
    monkeypatch.setattr(pc, "press", lambda codes: done.append(("press", codes)))
    monkeypatch.setattr(pc, "type_text", lambda text: done.append(("type", text)))
    monkeypatch.setattr(pc, "wheel", lambda steps, horizontal=False: done.append(("wheel", steps)))
    monkeypatch.setattr(pc, "window_rect", lambda hwnd: now["rect"])
    monkeypatch.setattr(pc, "window_under", lambda x, y: now["over"], raising=False)
    monkeypatch.setattr(pc, "visible_rect", lambda hwnd: window["rect"])
    monkeypatch.setattr(pc, "snapshot", lambda hwnd: b"\x89PNG")
    yield desk
    computer.close()
    db.close()


def test_a_click_at_a_point_is_judged_by_what_is_under_it(desk):
    """The audit of internal errors, ВО58: a click on the element «Отправить» was asked every time and one on
    «Оплатить» refused, but the same click by `x`, `y` was any action in the program - covered "for this task", not
    asked at all in «Авто». Now the elements under the point are judged as a click on them; where UI Automation
    names nothing there, the click is asked every time."""
    pane = element("pane")
    desk.screen.points = {
        (50, 40): [pane, element("button", "Отправить")],
        (50, 80): [pane, element("group", "Заказ"), element("button", "Оплатить"), element("text", "Оплатить")],
        (50, 120): [pane, element("edit", "Код", password=True)],
        (50, 160): [pane, element("button", "Сохранить"), element("text", "Сохранить")],
        (50, 200): [pane, element("group"), element("image")],  # something drawn: nothing says what
        (50, 240): None,  # the tree too large to go through
        (50, 280): [element("document", "Оплата заказа"), element("link", "Назад")],  # a page's title is not judged
    }
    said = {at: desk.act(action="click", x=at[0], y=at[1]) for at in desk.screen.points}
    assert desk.asked == [
        ("screen_send", "Отправить", False),
        ("screen_act", "Сохранить", True),
        ("screen_send", "точка 50, 200 — что под ней, не видно", False),
        ("screen_send", "точка 50, 240 — что под ней, не видно", False),
        ("screen_act", "Назад", True),
    ]
    assert said[(50, 80)][1] and "payments, purchases and accepting terms are the user's" in said[(50, 80)][0]
    assert said[(50, 120)] == ("not done: a password field is the user's (D41) - ask the user to fill it in", True)
    assert all(failed for _said, failed in said.values()) and desk.done == []  # the person said no: nothing pressed
    said, failed = desk.act(action="click", x="сюда", y=5)
    assert failed and said.startswith("click: x and y are whole numbers")


def test_enter_and_space_are_judged_by_what_has_the_focus(desk):
    """ВО58: Enter was a send only in a field with text - Enter or Space on the button «Отправить» or «Оплатить»
    was any action in the program. Now the element with the focus, of any kind, is judged as a click on it."""
    cases = [
        ("enter", focus("button", "Отправить")),
        ("space", focus("button", "Отправить")),
        ("shift+enter", focus("button", "Отправить")),  # a new line in a field, a press on a button
        ("space", focus("button", "Сохранить")),
        ("enter", focus("checkbox", "Принимаю условия")),
        ("space", focus("button", "Оплатить")),
        ("enter", focus("edit", "Пароль", password=True)),
        ("space", None),  # the focus is not in the window: where the key goes is not seen
        ("space", focus("edit", "Сообщение", value="Привет", text=True)),  # a space typed into a field
        ("enter", focus("edit", "Номер карты", value="", text=True)),
        ("ctrl+s", focus("button", "Отправить")),  # presses nothing: any other keys, as before
    ]
    said = []
    for keys, focused in cases:
        desk.screen.focus = focused
        said.append(desk.act(action="keys", keys=keys))
    assert desk.asked == [
        ("screen_send", "Отправить", False),
        ("screen_send", "Отправить", False),
        ("screen_send", "Отправить", False),
        ("screen_act", "Сохранить", True),
        ("screen_send", "окно не впереди — куда уйдёт пробел, не видно", False),
        ("screen_act", "", True),
        ("screen_act", "", True),
    ]
    for at in (4, 5, 9):
        assert said[at][1] and "payments, purchases and accepting terms are the user's" in said[at][0], cases[at]
    assert said[6] == ("not done: a password field is the user's (D41) - ask the user to fill it in", True)
    assert all(failed for _said, failed in said) and desk.done == []


def test_a_real_click_lands_where_the_window_stands_after_the_card(desk):
    """The audit of internal errors, ВО67: the window's place was read before the approval card, the card may wait
    for the person for minutes, and the real click went to the old place - into whatever stood there by then. Now
    the place is read again right before the click: a window moved meanwhile is followed; one resized, covered by a
    window of another program or of AFO itself, or with something else under the point than the person was asked
    about - refused, nothing clicked."""
    exe = "C:\\Programs\\Notes\\notes.exe"

    def add(conn):
        found, _new = programs.add_manual(conn, exe, "Notes", "2026-11-30T00:00:00Z")
        programs.decide(conn, found["id"], "allow", "app", "2026-11-30T00:00:00Z")
        return found["id"]

    desk.window["program_id"] = desk.db.call(add)
    itself = {"id": 7, "exe": exe, "aumid": "", "ours": False}
    save = [element("pane"), element("button", "Сохранить")]

    def click(after, **args):
        """One real click, the person's «yes» on its card; `after`: what changed while the card waited."""
        desk.done.clear()
        desk.now.update(rect=desk.window["rect"], over=itself)
        desk.screen.points = {(50, 40): save}

        def answer(tool, shown):
            after()
            return None

        desk.answer = answer
        return desk.act(action="click", **args)

    said, failed = click(lambda: desk.now.update(rect=(400, 300, 800, 600)), x=50, y=40)  # dragged aside
    assert not failed and said.startswith("clicked at 50,40") and desk.done == [("click", 450, 340)]
    other = {"id": 99, "exe": "C:\\Other\\other.exe", "aumid": "", "ours": False}
    refused = {
        "another program's window over the point": lambda: desk.now.update(over=other),
        "AFO's own window over the point": lambda: desk.now.update(over={**itself, "id": 98, "ours": True}),
        "no window at the point: off the screen": lambda: desk.now.update(over=None),
        "resized": lambda: desk.now.update(rect=(100, 100, 500, 400)),
        "another element under the point": lambda: desk.screen.points.update({(50, 40): [element("button", "Иное")]}),
    }
    for what, after in refused.items():
        said, failed = click(after, x=50, y=40)
        assert failed and "the window is covered there or is not as it was" in said and desk.done == [], what
    said, failed = click(lambda: desk.now.update(over={**itself, "id": 98}), x=50, y=40)  # the program's own menu
    assert not failed and desk.done == [("click", 150, 140)]
    # an element that takes no pattern is clicked for real, in the middle of its place: the same place read again
    button = {"role": "button", "name": "Сохранить", "password": False, "element": object(), "place": (40, 30, 20, 20)}
    desk.computer._looks[(desk.run, 7)] = [button]
    said, failed = click(lambda: desk.now.update(rect=(400, 300, 800, 600)), element=1)
    assert not failed and desk.done == [("click", 450, 340)]
    said, failed = click(refused["another program's window over the point"], element=1)
    assert failed and "the window is covered there" in said and desk.done == []
    rows = desk.db.call(lambda c: pc.journal(c, desk.run))
    assert [r["action"].get("element_name") for r in rows] == ["Сохранить"] * 3  # a click at a point names it too


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' keys")
def test_keys_that_leave_the_program_are_refused_however_they_are_written():
    """The audit of internal errors, ВО66: the ban on the keys that leave the program compared the names as typed,
    in their order - `ctrl+esc` and `alt+tab` were refused while `ctrl+escape`, `control+esc`, `tab+alt`,
    `shift+alt+tab`, `ctrl+shift+esc` and `ctrl+alt+tab` went through. Now the keys are compared by what they are:
    one name for each key, any order, and nothing held besides lifts a ban."""
    leaving = [
        "ctrl+esc", "alt+tab", "alt+esc", "alt+shift+tab", "win+r", "win",  # refused before too
        "ctrl+escape", "control+esc", "tab+alt", "shift+alt+tab", "ctrl+shift+esc", "ctrl+alt+tab",  # the finding's
        "Control + Escape", "escape+control", "esc+alt", "alt+escape", "escape+shift+control", "tab+shift+alt",
        "alt+ctrl+shift+tab", "ctrl+alt+esc", "alt+tab+a", "r+win", "ctrl+lwin+d", "shift+rwin+s", "meta+e",
        "super+l", "windows+d", "cmd+tab",
    ]  # fmt: skip
    passed = []
    for keys in leaving:
        try:
            pc.parse_keys(keys)
        except pc.ScreenError:
            continue
        passed.append(keys)
    assert passed == []
    for keys in leaving:
        with pytest.raises(pc.ScreenError, match="leaves the program"):
            pc.parse_keys(keys)
    # what stays in the program is pressed as before, by any spelling of a key
    assert pc.parse_keys("Ctrl+Shift+S") == pc.parse_keys("control + shift + s") == [0x11, 0x10, ord("S")]
    assert pc.parse_keys("escape") == pc.parse_keys("esc") == [0x1B] and pc.parse_keys("return") == [0x0D]
    assert pc.parse_keys("del") == pc.parse_keys("delete") == [0x2E] and pc.parse_keys("shift+tab") == [0x10, 0x09]
    assert pc.parse_keys("ctrl+tab") == [0x11, 0x09] and pc.parse_keys("alt+f4") == [0x12, 0x73]
    for bad, said in (("ctrl+щ", "unknown key"), ("ctrl+menu", "unknown key"), ("", "a combination")):
        with pytest.raises(pc.ScreenError, match=said):
            pc.parse_keys(bad)
    # Enter that sends is Enter by any name, in any order; with Shift it is a new line
    assert pc.enter_only("enter") and pc.enter_only("Control+Return") and pc.enter_only("enter+ctrl")
    assert not pc.enter_only("shift+enter") and not pc.enter_only("ctrl+s") and not pc.enter_only("")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' window under a point; a Mac's - M5.2")
def test_no_window_is_under_a_point_off_every_screen():
    """The real question to Windows behind `window_under` (a point far outside every screen: no window is read)."""
    assert pc.window_under(-30000, -30000) is None


def test_the_keyboard_adds_to_a_text_of_many_lines_and_a_line_break_is_never_enter(desk):
    """The macOS plan, M5.4и (the user, 2026-12-08: «Вставка в многострочном»): text an element did not take by its own
    way goes in with the keyboard - all of the field was selected first, and a document was wiped by one `type`. A text
    of many lines is added to at its caret now; a field of one line is replaced, as before. And a line break in the
    text was typed as a character, which a chat takes for Enter (Qt's field, 2026-12-13: what stood before it was sent,
    the person never asked): it goes as Shift+Enter, a new line - wherever the text is typed."""
    select_all, new_line = ("press", pc.parse_keys(pc.SELECT_ALL)), ("press", pc.parse_keys("shift+enter"))
    place = (10, 10, 300, 100)
    desk.computer._looks[(desk.run, 7)] = [
        {"role": "edit", "name": "Заметка", "password": False, "element": None, "place": place, "keeps": True},
        {"role": "edit", "name": "Имя", "password": False, "element": None, "place": place, "keeps": False},
    ]
    desk.answer = lambda tool, shown: None
    said, failed = desk.act(action="type", element=1, text="раз\nдва\r\n\nтри")
    assert desk.done == [("type", "раз"), new_line, ("type", "два"), new_line, new_line, ("type", "три")]
    assert not failed and said.startswith("typed at the caret of [1] «Заметка» with the keyboard"), said
    assert "the rest of its text stays" in said and pc.SELECT_ALL in said, said
    desk.done.clear()
    said, failed = desk.act(action="type", element=2, text="Анна")
    assert desk.done == [select_all, ("type", "Анна")] and not failed and "caret" not in said, said
    desk.done.clear()
    said, failed = desk.act(action="type", text="раз\nдва")  # where the focus is: a chat's field, it may be
    assert desk.done == [("type", "раз"), new_line, ("type", "два")] and not failed, said
    desk.done.clear()
    said, failed = desk.act(action="type", element=1, text="")  # it used to empty the field
    assert failed and desk.done == [] and pc.SELECT_ALL in said, said


@pytest.mark.skipif(sys.platform != "darwin", reason="a Mac's keys")
def test_a_macs_keys_that_leave_the_program_are_refused_however_they_are_written():
    """The macOS plan, M5.1: on a Mac Cmd is the program's own modifier (Cmd+S saves, Cmd+Q quits it, as Alt+F4 on
    Windows) - what leaves the program is the switcher (Cmd+Tab), Spotlight (Cmd+Space), Force Quit (Cmd+Opt+Esc),
    Mission Control and the Spaces (Ctrl+arrows), locking the screen (Ctrl+Cmd+Q), logging out (Cmd+Shift+Q): refused
    by what the keys are, as on Windows - any spelling of a key (the Windows key is Cmd), any order, anything held
    besides. The codes are a Mac's virtual keys (kVK_*: the place of a key, whatever the layout)."""
    leaving = [
        "cmd+tab", "command+tab", "tab+cmd", "meta+tab", "win+tab", "super+tab", "Cmd + Tab", "cmd+shift+tab",
        "cmd+space", "space+command", "cmd+option+esc", "cmd+alt+escape", "opt+cmd+esc", "escape+option+command",
        "ctrl+up", "control+down", "ctrl+left", "ctrl+right", "right+ctrl", "ctrl+shift+right", "ctrl+cmd+q",
        "cmd+control+q", "cmd+shift+q", "shift+command+q", "cmd+option+shift+q",
    ]  # fmt: skip
    passed = []
    for keys in leaving:
        try:
            pc.parse_keys(keys)
        except pc.ScreenError:
            continue
        passed.append(keys)
    assert passed == []
    for keys in leaving:
        with pytest.raises(pc.ScreenError, match="leaves the program"):
            pc.parse_keys(keys)
    # the program's own keys, by any spelling: Command 0x37, Shift 0x38, Option 0x3A, Control 0x3B
    assert pc.parse_keys("Cmd+S") == pc.parse_keys("command + s") == pc.parse_keys("win+s") == [0x37, 0x01]
    assert pc.parse_keys("cmd+shift+z") == [0x37, 0x38, 0x06] and pc.parse_keys("cmd+q") == [0x37, 0x0C]
    assert pc.parse_keys("alt+left") == pc.parse_keys("option+left") == pc.parse_keys("opt+left") == [0x3A, 0x7B]
    assert pc.parse_keys("ctrl+a") == pc.parse_keys("control+a") == [0x3B, 0x00]
    assert pc.parse_keys("escape") == pc.parse_keys("esc") == [0x35] and pc.parse_keys("return") == [0x24]
    assert pc.parse_keys("backspace") == [0x33] and pc.parse_keys("delete") == pc.parse_keys("del") == [0x75]
    assert pc.parse_keys("tab") == [0x30] and pc.parse_keys("space") == [0x31] and pc.parse_keys("f5") == [0x60]
    assert pc.parse_keys("cmd+1") == [0x37, 0x12] and pc.parse_keys("pagedown") == [0x79]
    for bad, said in (("cmd+щ", "unknown key"), ("insert", "unknown key"), ("", "a combination")):
        with pytest.raises(pc.ScreenError, match=said):
            pc.parse_keys(bad)
    # Enter that sends: by any name, with Ctrl or Cmd (a Mac's chats send with Cmd+Enter); with Shift - a new line
    assert pc.enter_only("enter") and pc.enter_only("Command+Return") and pc.enter_only("enter+ctrl")
    assert not pc.enter_only("shift+enter") and not pc.enter_only("cmd+s") and not pc.enter_only("")
    assert pc.enter_or_space("cmd+return") == "enter" and pc.enter_or_space("option+space") == "space"
    assert pc.SELECT_ALL == "cmd+a"  # what clears a field before typing into it: a Mac's Select All


def test_the_window_asks_the_hub_what_the_desktop_needs_only_on_a_mac():
    """M5.3б: Windows needs no permission for the agent at the desktop - the window shows none (its sheet as it was);
    a Mac names its two. Only AFO's window may ask: another client is refused."""
    from starlette.testclient import TestClient

    from common.paths import data_paths
    from hub.server import create_app
    from hub.settings import HubSettings

    app = create_app(HubSettings(paths=data_paths(), llama_swap_url="http://127.0.0.1:9", status_interval_s=0,
                                 process_interval_s=0))  # fmt: skip
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        assert client.get("/v1/computer/access").status_code in (401, 403)  # no token: not the window
        client.headers["Authorization"] = "Bearer " + (data_paths().tokens / "app.token").read_text(encoding="utf-8")
        answer = client.get("/v1/computer/access").json()
        if sys.platform == "darwin":
            assert answer["needed"] is True and len(answer["permissions"]) == 2
        else:
            assert answer == {"needed": False, "permissions": []}
            assert client.post("/v1/computer/access/accessibility").status_code == 404
