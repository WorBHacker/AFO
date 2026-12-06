"""A Mac's side of computer control (the macOS plan, M5): the real Mac is asked - nothing here stands in for it. The
agent's tools must say in words what a Mac lacks (the permission AFO is given in System Settings, named as that Mac's
System Settings names it), never end in an error of Windows' functions the Mac does not have; with the permission, they
see a real program's window - the agent's own test window (tests/fake_app_window.py), started as a process."""

import asyncio
import os
import plistlib
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

from hub import computer as pc
from hub import store
from hub.db import Database, migrate
from hub.events import EventBus

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="a Mac's side")
WINDOW = Path(__file__).with_name("fake_app_window.py")
PRIVACY = Path("/System/Library/ExtensionKit/Extensions/SecurityPrivacyExtension.appex/Contents/Resources")


def trusted() -> bool:
    from hub import computer_mac as mac

    return sys.platform == "darwin" and mac.trusted()


# what only a Mac that gives this process «Accessibility» shows: the test run's terminal is the program asked of
with_access = pytest.mark.skipif(not trusted(), reason="the Mac gives this process no «Accessibility» permission")


def wait(check, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        found = check()
        if found:
            return found
        time.sleep(0.2)
    raise AssertionError("not in time")


@pytest.fixture
def mac_window(tmp_path):
    """The agent's own test window, a real Qt program of its own; listed by the Mac's side of the layer."""
    log = tmp_path / "window.log"
    title = f"Тестовое окно агента {os.getpid()}-{time.monotonic_ns() % 10**6}"
    env = {k: v for k, v in os.environ.items() if k != "QT_QPA_PLATFORM"}  # test_ui's offscreen: no real window
    proc = subprocess.Popen([sys.executable, str(WINDOW), str(log), title], env=env)
    try:
        wait(lambda: log.exists() and "ready" in log.read_text("utf-8"), timeout=30)
        window = wait(lambda: next((w for w in pc.top_windows() if w["title"] == title), None))

        def settled():  # a new window takes its size a moment after it is shown
            nonlocal window
            time.sleep(0.3)
            now = next((w for w in pc.top_windows() if w["title"] == title), None)
            window, same = now, now is not None and now["rect"] == window["rect"]
            return same

        wait(settled)
        yield {"log": log, "title": title, "window": window, "pid": proc.pid}
    finally:
        proc.terminate()
        proc.wait(10)


async def no_question(tool, shown, cover):
    raise AssertionError("nothing is asked of the person before the Mac answers what it lacks")


def test_the_agents_tools_say_what_a_mac_lacks_in_words(tmp_path):
    """M5.1: on a Mac the agent's tools ended in «the window changed or closed (AttributeError)» - Win32's functions
    are not there, and the model was told a window had closed. Now every tool goes to the Mac's side of the layer:
    without «Accessibility» (AXIsProcessTrusted, asked of the real Mac) the words name the permission and where the
    user gives it; with it (M5.2), the windows are listed - of allowed programs only, as on Windows."""
    from hub import computer_mac as mac

    db = Database(tmp_path / "hub.db")
    db.call(migrate)
    computer = pc.Computer(db, EventBus(db), tmp_path / "computer", watch_person=False)
    run = db.call(lambda c: store.create_conversation(c, kind="agent_run", title="Тест"))
    calls = [
        {"name": "screen_windows", "input": {}},
        {"name": "screen_look", "input": {"window": 1}},
        {"name": "screen_act", "input": {"window": 1, "action": "click", "x": 5, "y": 5}},
        {"name": "screen_act", "input": {"window": 1, "action": "keys", "keys": "cmd+s"}},
    ]
    try:
        allowed = mac.trusted()
        assert isinstance(allowed, bool)
        for call in calls:
            said, failed = asyncio.run(computer.handle(run, call, asyncio.Event(), no_question))
            assert "AttributeError" not in said and "Error" not in said, (call, said)
            if not allowed:
                assert failed and said == mac.no_accessibility(), call
            elif call["name"] == "screen_windows":  # no program is allowed in this new catalog: none of its windows
                assert not failed and said.startswith("No window of a program you may control is open"), said
            else:
                assert failed and said.startswith("no window 1 of a program you may control"), (call, said)
    finally:
        computer.close()
        db.close()


def test_the_persons_last_input_is_read_from_the_mac():
    """«The person first» (D41) on a Mac: how long ago anyone last touched the mouse or the keys - Quartz's own count
    (CGEventSourceSecondsSinceLastEventType). It runs as a clock, step for step with the HID system's (ioreg's
    HIDIdleTime): not equal to it - on GitHub's Mac the two stood 7.5 s apart, the HID system's count is also reset by
    what only says a user is there (a power assertion) - but a second later both are a second older. Someone touching
    the Mac in that second resets a count: then it is read again."""
    import time

    from hub import computer_mac as mac

    def hid_ms() -> int:
        out = subprocess.run(["ioreg", "-c", "IOHIDSystem", "-d", "4"], capture_output=True, text=True,
                             check=True).stdout  # fmt: skip
        return int(re.search(r'"HIDIdleTime" = (\d+)', out).group(1)) // 1_000_000

    assert pc.last_input_ms is mac.last_input_ms
    for _ in range(5):
        ours, hid = mac.last_input_ms(), hid_ms()
        assert isinstance(ours, int) and ours >= 0
        time.sleep(1.0)
        now = [mac.last_input_ms(), hid_ms()]
        if min(now) >= 1_000:  # nobody touched the Mac in that second: both counts went on
            steps = [now[0] - ours, now[1] - hid]
            assert all(900 <= step <= 1_600 for step in steps), steps
            return
    assert max(now) < 1_600, now  # the person kept at it all the while: both counts saw them a moment ago


def test_the_permission_is_named_as_this_macs_system_settings_name_it():
    """M5.2: macOS 27 renamed «Accessibility» to «Device Control and Data Access» - the agent sent the user to a
    setting their Mac does not show (the user, 2026-12-06: «нет такого настройки»). The words take the names from the
    Mac's System Settings itself (the Privacy pane's own tables), in English and in the user's language."""
    from hub import computer_mac as mac

    def named(table: str, key: str, lang: str) -> str:
        return plistlib.loads((PRIVACY / table).read_bytes())[lang][key].replace("\xa0", " ")

    words = mac.no_accessibility()
    assert words.startswith("not done: ") and words.endswith("then try again")
    english = named("InfoPlist.loctable", "CFBundleDisplayName", "en") + " → "
    english += named("Localizable.loctable", "ACCESSIBILITY", "en")
    assert f"System Settings → {english}" in words
    out = subprocess.run(["defaults", "read", "-g", "AppleLanguages"], capture_output=True, text=True).stdout
    first = (re.findall(r'"?([A-Za-z]{2,3})[-_"\n,]', out) or ["en"])[0]
    table = plistlib.loads((PRIVACY / "Localizable.loctable").read_bytes())
    if first != "en" and first in table:  # the user's own: as their System Settings shows it
        assert named("Localizable.loctable", "ACCESSIBILITY", first) in words
        assert named("InfoPlist.loctable", "CFBundleDisplayName", first) in words
    assert "\xa0" not in words


@with_access
def test_a_macs_windows_are_listed_with_their_titles_and_places(mac_window):
    """M5.2: the windows, front first, as Windows' list has them - an id (the Mac's window number), the title (the
    Accessibility API: the window list gives titles only with «Screen Recording»), the process, its program's file and
    bundle id, the place on the screen in points; the window a click at a point goes to."""
    window = mac_window["window"]
    assert window["pid"] == mac_window["pid"] and isinstance(window["id"], int) and window["id"] > 0
    assert Path(window["exe"]).resolve() == Path(sys.executable).resolve()
    assert window["aumid"] == "" and window["minimized"] is False  # a bare python: no bundle
    x, y, w, h = window["rect"]
    assert w == 360 and h >= 560  # the content asked for, and the title bar above it
    assert pc.window_rect(window["id"]) == (x, y, w, h) == pc.visible_rect(window["id"])
    listed = pc.top_windows()
    assert [entry["id"] for entry in listed].count(window["id"]) == 1
    assert all(entry["title"] for entry in listed)
    under = pc.window_under(x + w // 2, y + 10)  # its title bar: it stays on top of the person's windows
    assert under == {"id": window["id"], "exe": window["exe"], "aumid": "", "ours": False}
    assert pc.window_under(-100_000, -100_000) is None
    with pytest.raises(pc.ScreenError):
        pc.window_rect(2**31 - 7)  # no such window


@with_access
def test_a_macs_window_is_read_as_a_tree_of_elements(mac_window):
    """M5.2: the window's elements through the Accessibility API, in UI Automation's words (one tree text for both):
    the fields, the password field as a password - its text never read -, the choice, the buttons, the chat list; the
    history scrolled out of sight is counted, not listed. What is at a point is found down the same tree."""
    window = mac_window["window"]
    uia = pc.Uia()
    try:
        items, hidden = asyncio.run(uia.run(uia.elements, window["id"], None))
        named = {(i["role"], i["name"]): i for i in items}
        assert ("edit", "Имя") in named and not named[("edit", "Имя")]["password"]
        secret = named[("edit", "Пароль")]
        assert secret["password"] and secret["value"] is None
        assert named[("checkbox", "Запомнить")]["toggled"] is False
        for button in ("Сохранить", "Отправить"):
            assert named[("button", button)]["enabled"]
        assert ("list", "Чаты") in named and ("listitem", "Behruz Bro") in named
        assert ("text", "строка 1") in named and ("text", "строка 300") not in named and hidden > 200
        _x, _y, w, h = window["rect"]
        for item in items:
            ix, iy, iw, ih = item["place"]
            assert -1 <= ix < w and -1 <= iy < h and iw >= 0 and ih >= 0, item
        text = pc.tree_text({**window, "program": "Python (тест)"}, items, hidden)
        assert "Сохранить" in text and "секрет-123" not in text
        bx, by, bw, bh = named[("button", "Сохранить")]["place"]
        found = asyncio.run(uia.run(uia.at_point, window["id"], bx + bw // 2, by + bh // 2))
        assert {"role": "button", "name": "Сохранить", "password": False} in found
        part, _hidden = asyncio.run(uia.run(uia.elements, window["id"], named[("list", "Чаты")]))
        assert {i["name"] for i in part} >= {"Behruz Bro", "Бехруз Каримов", "Asadullo Aka"}
        assert ("button", "Сохранить") not in {(i["role"], i["name"]) for i in part}
        with pytest.raises(pc.ScreenError):
            asyncio.run(uia.run(uia.at_point, window["id"], w + 5, 5))
        assert isinstance(asyncio.run(uia.run(uia.focused_is_password)), bool)
    finally:
        uia.close()


def front_program() -> str:
    """The program in front of the person (its process's serial number, as the Mac keeps it)."""
    return subprocess.run(["lsappinfo", "front"], capture_output=True, text=True, check=True).stdout.strip()


@with_access
def test_a_macs_elements_act_by_their_own_actions_not_the_persons_mouse(mac_window):
    """M5.2б: the elements' own actions - pressed (AXPress), a field's text set, a choice toggled, a row selected, the
    focus put into a field - as UI Automation's patterns on Windows: the person's mouse does not move, their program
    keeps the front and their keys. The test window writes what was done; what an element cannot do is '' (the
    layer above then uses real input, or says it cannot)."""
    window = mac_window["window"]
    uia = pc.Uia()

    def run(fn, *args):
        return asyncio.run(uia.run(fn, *args))

    def look():
        items, _hidden = run(uia.elements, window["id"], None)
        return {(i["role"], i["name"]): i for i in items}

    before = front_program()
    try:
        named = look()
        assert run(uia.act, named[("edit", "Имя")], "type", "Бехруз", "", 1) == "typed"
        assert run(uia.act, named[("checkbox", "Запомнить")], "toggle", "", "", 1) == "toggled: on"
        assert run(uia.act, named[("button", "Сохранить")], "click", "", "", 1) == "clicked"
        wait(lambda: "save name=Бехруз remember=True" in mac_window["log"].read_text("utf-8"))
        named = look()
        assert named[("checkbox", "Запомнить")]["toggled"] is True  # the label «Состояние» says its name, as on Windows
        # Qt's list takes a press of its row's cell and chooses nothing, nor says what is chosen: not «selected»
        # (on Windows its row is chosen by UI Automation; a Mac's click on it goes by real input)
        assert run(uia.act, named[("listitem", "Бехруз Каримов")], "select", "", "", 1) == ""
        assert run(uia.act, named[("button", "Отправить")], "toggle", "", "", 1) == ""  # a button has no choice
        assert run(uia.act, named[("text", "Имя")], "type", "нельзя", "", 1) == ""  # a label takes no text
        # Qt gives the focus to a field only in its window in front - and the person's program keeps the front: not
        # there, said so (the layer above puts the focus after bringing the window in front - real input, M5.2б)
        assert run(uia.focus_into, named[("edit", "Сообщение")]) is False
        field = run(uia.focused_field, window["id"])
        assert field is None or (field["role"], field["text"]) == ("window", False), field
        assert "send" not in mac_window["log"].read_text("utf-8")  # nothing pressed but what was asked
        assert front_program() == before  # the person's program kept the front all along
    finally:
        uia.close()


@with_access
def test_the_agent_sees_an_allowed_programs_window_on_a_mac(tmp_path, mac_window):
    """M5.2в, the whole way through the agent's own tools: once its program is allowed (here by hand, by its
    executable - a bare python, as Windows' test allows python.exe), the test window is in screen_windows and
    screen_look reads it - the password field said to be one, its text not there."""
    from hub import programs

    db = Database(tmp_path / "hub.db")
    db.call(migrate)
    computer = pc.Computer(db, EventBus(db), tmp_path / "computer", watch_person=False)
    run = db.call(lambda c: store.create_conversation(c, kind="agent_run", title="Тест"))

    def allow(conn):
        found, _new = programs.add_manual(conn, mac_window["window"]["exe"], "Python (тест)", "2026-12-06T00:00:00Z")
        programs.decide(conn, found["id"], "allow", "app", "2026-12-06T00:00:00Z")

    async def go(name, **args):
        return await computer.handle(run, {"name": name, "input": args}, asyncio.Event(), no_question)

    try:
        said, failed = asyncio.run(go("screen_windows"))
        assert not failed and mac_window["title"] not in said  # not allowed yet: not seen
        db.call(allow)
        said, failed = asyncio.run(go("screen_windows"))
        window = mac_window["window"]["id"]
        assert not failed and f"- {window}: «{mac_window['title']}» - Python (тест)" in said, said
        looked, failed = asyncio.run(go("screen_look", window=window))
        assert not failed and "Сохранить" in looked and "Пароль" in looked and "секрет-123" not in looked, looked
    finally:
        computer.close()
        db.close()
