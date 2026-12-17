"""A Mac's side of computer control (the macOS plan, M5): the real Mac is asked - nothing here stands in for it. The
agent's tools must say in words what a Mac lacks (the permission AFO is given in System Settings, named as that Mac's
System Settings names it), never end in an error of Windows' functions the Mac does not have; with the permission, they
see a real program's window - the agent's own test window (tests/fake_app_window.py), started as a process."""

import asyncio
import contextlib
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import psutil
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
def mac_window(tmp_path, request):
    """The agent's own test window, a real Qt program of its own; listed by the Mac's side of the layer. With the
    parameter "keys" - a usual window that takes the front and the keys (real input's tests only); `front`: the
    person's program before it."""
    from hub import computer_mac as mac

    if mac.screen_locked():  # a locked Mac lists no window of the session (M5.4): nothing to see
        pytest.skip("the Mac's screen is locked - the window is checked once the user is back")
    log = tmp_path / "window.log"
    title = f"Тестовое окно агента {os.getpid()}-{time.monotonic_ns() % 10**6}"
    env = {k: v for k, v in os.environ.items() if k != "QT_QPA_PLATFORM"}  # test_ui's offscreen: no real window
    front = front_program()
    proc = subprocess.Popen([sys.executable, str(WINDOW), str(log), title, getattr(request, "param", "")], env=env)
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
        yield {"log": log, "title": title, "window": window, "pid": proc.pid, "front": front}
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
        allowed, locked = mac.trusted(), mac.screen_locked()
        assert isinstance(allowed, bool)
        for call in calls:
            said, failed = asyncio.run(computer.handle(run, call, asyncio.Event(), no_question))
            assert "AttributeError" not in said and "Error" not in said, (call, said)
            if not allowed:
                assert failed and said == mac.no_accessibility(), call
            elif locked:  # the person away (M5.4): the lock screen's window is not the agent's
                assert failed and said == mac.LOCKED_SCREEN, (call, said)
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
    assert under == {"id": window["id"], "exe": window["exe"], "aumid": "", "ours": False}, (under, listed[:3])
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


@with_access
def test_a_window_of_macos_itself_is_never_the_agents(tmp_path):
    """M5.4 on the real Mac: its question about a permission stood among the programs offered to the agent. A part of
    macOS itself with a window of its own - Ticket Viewer here, opened behind the person's program - is listed by the
    Mac, and neither offered by the look nor seen by the agent: not even allowed by hand before M5.4."""
    from hub import computer_mac as mac
    from hub import programs, programs_mac

    if mac.screen_locked():
        pytest.skip("the Mac's screen is locked - the window is checked once the user is back")
    viewer = "/System/Library/CoreServices/Applications/Ticket Viewer.app/Contents/MacOS/Ticket Viewer"

    def running() -> set[int]:
        return {p.pid for p in psutil.process_iter(["exe"]) if p.info["exe"] == viewer}

    before = running()
    db = Database(tmp_path / "hub.db")
    db.call(migrate)
    computer = pc.Computer(db, EventBus(db), tmp_path / "computer", watch_person=False)
    run = db.call(lambda c: store.create_conversation(c, kind="agent_run", title="Тест"))
    subprocess.run(["open", "-g", str(Path(viewer).parents[2])], check=True)  # -g: the person's front stays theirs
    try:
        window = wait(lambda: next((w for w in pc.top_windows() if w["exe"] == viewer), None), timeout=20)
        assert programs_mac.system_part(window["exe"]) and not programs_mac.from_mac_windows([window], [], ["en"])
        assert not [f for f in programs.scan() if f.exe == viewer]

        def allow(conn):  # what a hub before M5.4 let the user do
            found, _new = programs.add_manual(conn, viewer, "Ticket Viewer", "2026-12-07T00:00:00Z")
            programs.decide(conn, found["id"], "allow", "app", "2026-12-07T00:00:00Z")

        db.call(allow)
        said, failed = asyncio.run(computer.handle(run, {"name": "screen_windows", "input": {}}, asyncio.Event(),
                                                   no_question))  # fmt: skip
        assert not failed and f"- {window['id']}:" not in said and "Ticket Viewer" not in said, said
    finally:
        computer.close()
        db.close()
        for pid in running() - before:  # only the one this test started
            with contextlib.suppress(psutil.Error):
                psutil.Process(pid).terminate()


def screen_recording() -> bool:
    """Whether the Mac lets this process see the screen (asked without the Mac's own question)."""
    import ctypes

    cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
    cg.CGPreflightScreenCaptureAccess.restype = ctypes.c_bool
    return sys.platform == "darwin" and bool(cg.CGPreflightScreenCaptureAccess())


@with_access
def test_a_macs_window_snapshot_or_the_permission_it_needs(mac_window):
    """M5.2г: the snapshot of the window after an action (D41) and for the vision model - the Mac's own screencapture
    of that one window. Without «Screen Recording» the words name the permission as the user's Mac names it (the
    Privacy pane's own tables, SCREEN_CAPTURE_HEADER) - the Mac is not asked its question here."""
    from hub import computer_mac as mac

    window = mac_window["window"]
    if not screen_recording():
        with pytest.raises(pc.ScreenError) as refused:
            pc.snapshot(window["id"])
        said = str(refused.value)
        english = plistlib.loads((PRIVACY / "Localizable.loctable").read_bytes())["en"]["SCREEN_CAPTURE_HEADER"]
        assert said.startswith("not done:") and " ".join(english.split()) in said, said
        assert said == mac.no_screen_recording()
        return
    picture = pc.snapshot(window["id"])
    assert picture.startswith(b"\x89PNG\r\n\x1a\n")
    width, height = int.from_bytes(picture[16:20], "big"), int.from_bytes(picture[20:24], "big")
    assert 0 < width <= pc.SNAPSHOT_MAX_SIDE and 0 < height <= pc.SNAPSHOT_MAX_SIDE
    assert abs(width / height - window["rect"][2] / window["rect"][3]) < 0.05  # the window's own shape


@with_access
def test_the_window_in_front_is_read_without_touching_anything():
    """M5.2г: the window in front, by its number - read only (real input goes only into it). The system-wide focus
    goes unanswered while Chrome is in front: then the program whose AXFrontmost is set answers."""
    from hub import computer_mac as mac

    front = pc.foreground()
    assert front == 0 or front in {w["id"] for w in mac._listed(0)}
    if front:
        assert mac._front_pid() == mac._found(front)["pid"]


# real input moves the person's mouse and takes their keyboard: run only when the user says when (M5.2г)
with_input = pytest.mark.skipif(not (trusted() and os.environ.get("AFO_MAC_REAL_INPUT") == "1"),
                                reason="real input: the person's mouse and keys - by the user's word "
                                       "(AFO_MAC_REAL_INPUT=1)")  # fmt: skip


@with_input
def test_a_macs_real_input_goes_into_the_window_in_front(mac_window):
    """M5.2г, by the user's word: the window brought in front (its program made the front one through the
    Accessibility API), a real click into «Имя» (Quartz events at the screen's points), text typed as the keyboard
    would (Unicode, whatever the layout), Cmd+A, a click on «Сохранить» - the test window writes what it got; the
    password field with the focus is seen as one; the wheel scrolls the history. The person's program is given the
    front back after."""
    window = mac_window["window"]
    uia = pc.Uia()
    before = front_program()
    try:
        items, _hidden = asyncio.run(uia.run(uia.elements, window["id"], None))
        place = {(i["role"], i["name"]): i["place"] for i in items}
        assert pc.bring_to_front(window["id"]) is True and pc.foreground() == window["id"]
        x, y, _w, _h = pc.window_rect(window["id"])

        def middle(key):
            px, py, pw, ph = place[key]
            return x + px + pw // 2, y + py + ph // 2

        pc.click_at(*middle(("edit", "Имя")))
        time.sleep(0.3)
        pc.type_text("черновик")
        pc.press(pc.parse_keys(pc.SELECT_ALL))
        pc.type_text("Анна Ё")
        assert asyncio.run(uia.run(uia.focused_field, window["id"]))["value"] == "Анна Ё"
        assert asyncio.run(uia.run(uia.focused_is_password)) is False
        pc.click_at(*middle(("button", "Сохранить")))
        wait(lambda: "save name=Анна Ё remember=False" in mac_window["log"].read_text("utf-8"))
        pc.click_at(*middle(("edit", "Пароль")))
        assert wait(lambda: asyncio.run(uia.run(uia.focused_is_password)))
        pc.click_at(*middle(("text", "строка 1")))

        def rows() -> dict[str, int]:  # Qt gives a scroll area's rows with their true places, not the area itself
            items, _hidden = asyncio.run(uia.run(uia.elements, window["id"], None))
            return {i["name"]: i["place"][1] for i in items if i["role"] == "text" and i["name"].startswith("строка")}

        start = rows()
        pc.wheel(-5)  # down, as Windows' notches below 0
        time.sleep(0.5)
        down = rows()
        shift = {start[n] - down[n] for n in start.keys() & down.keys()}
        assert len(shift) == 1 and shift.pop() >= 100, (start, down)  # the history went down, every row as one
        pc.wheel(5)
        time.sleep(0.5)
        assert rows() == start  # and back up to its top
    finally:
        uia.close()
        subprocess.run(["lsappinfo", "setfront", before.split()[0]], capture_output=True)


@with_input
@pytest.mark.parametrize("mac_window", ["keys"], indirect=True)
def test_typed_text_is_added_to_a_text_of_many_lines_by_real_keys(tmp_path, mac_window):
    """M5.4и, by the user's word: Qt's text of many lines takes no insertion of its own (AXSelectedText is not
    settable there), so `type` goes in with the real keyboard - at the caret, a line break as a new line. What stood in
    the field stays whole: the window itself writes down what it holds when «Сохранить» is pressed."""
    from hub import programs

    db = Database(tmp_path / "hub.db")
    db.call(migrate)
    computer = pc.Computer(db, EventBus(db), tmp_path / "computer", watch_person=False)
    run = db.call(lambda c: store.create_conversation(c, kind="agent_run", title="Тест"))
    window = mac_window["window"]["id"]

    def allow(conn):
        found, _new = programs.add_manual(conn, mac_window["window"]["exe"], "Python (тест)", "2026-12-13T00:00:00Z")
        programs.decide(conn, found["id"], "allow", "app", "2026-12-13T00:00:00Z")

    async def ask(tool, shown, cover):
        return None

    def go(name, **args):
        call = {"name": name, "input": {"window": window, **args}}
        return asyncio.run(computer.handle(run, call, asyncio.Event(), ask))

    def number(role, name):
        items = computer._looks[(run, window)]
        return next(n for n, i in enumerate(items, 1) if (i["role"], i["name"]) == (role, name))

    db.call(allow)
    try:
        go("screen_look")
        said, failed = go("screen_act", action="type", element=number("edit", "Заметка"), text="Привет из AFO.")
        assert not failed and said.startswith("typed ["), said  # empty: its value set, no keys
        said, failed = go("screen_act", action="type", element=number("edit", "Заметка"), text="раз\nдва")
        assert not failed and said.startswith("typed at the caret of") and "with the keyboard" in said, said
        time.sleep(0.5)
        go("screen_act", action="click", element=number("button", "Сохранить"))
        saved = wait(lambda: re.search(r"note='(.*)'", mac_window["log"].read_text("utf-8")))[1]
        assert "раз\\nдва" in saved and saved.replace("раз\\nдва", "") == "Привет из AFO.", saved
    finally:
        computer.close()
        db.close()
        subprocess.run(["lsappinfo", "setfront", mac_window["front"].split()[0]], capture_output=True)


def test_no_real_input_goes_into_a_locked_screen():
    """M5.2г: a locked Mac (the person away) gets no real input - the lock screen's password field would take the
    agent's text. Its lock is read from the Mac's own session (CGSessionCopyCurrentDictionary); locked - every kind of
    input is refused in words before an event is made."""
    import ctypes

    from hub import computer_mac as mac

    cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
    cg.CGSessionCopyCurrentDictionary.restype = ctypes.c_void_p
    locked = bool((mac._py(cg.CGSessionCopyCurrentDictionary(), owned=True) or {}).get("CGSSessionScreenIsLocked"))
    assert mac.screen_locked() is locked
    if not locked:
        return  # unlocked: input goes as it did (the real-input test, by the user's word)
    for send in (lambda: pc.press([pc.VK["esc"]]), lambda: pc.type_text("x"), lambda: pc.click_at(1, 1),
                 lambda: pc.wheel(-1), lambda: pc.bring_to_front(1)):  # fmt: skip
        with pytest.raises(pc.ScreenError) as refused:
            send()
        assert str(refused.value) == mac.LOCKED


@with_access
def test_a_locked_macs_windows_are_not_the_agents(tmp_path):
    """M5.4 (found when the Mac locked during the live check): a locked Mac lists the lock screen's own window
    («Войти», loginwindow) - in «Полный» (any program the user did not deny) the agent would see it and press its
    buttons through the Accessibility API. A locked Mac's windows list says it is locked, the agent's tools say so
    in words; nothing of the lock screen is seen. Checked when the Mac is locked (the person away)."""
    from hub import computer_mac as mac

    if not mac.screen_locked():
        pytest.skip("the Mac's screen is not locked - this is checked when the person is away")
    with pytest.raises(pc.ScreenError) as refused:
        pc.top_windows()
    assert str(refused.value) == mac.LOCKED_SCREEN
    db = Database(tmp_path / "hub.db")
    db.call(migrate)
    computer = pc.Computer(db, EventBus(db), tmp_path / "computer", watch_person=False)
    run = db.call(lambda c: store.create_conversation(c, kind="agent_run", title="Тест"))
    try:
        for name, args in (("screen_windows", {}), ("screen_look", {"window": 1})):
            said, failed = asyncio.run(computer.handle(run, {"name": name, "input": args}, asyncio.Event(),
                                                       no_question))  # fmt: skip
            assert failed and said == mac.LOCKED_SCREEN and "loginwindow" not in said and "Войти" not in said
    finally:
        computer.close()
        db.close()


def test_the_window_is_told_the_macs_permissions_in_the_macs_own_words(monkeypatch):
    """M5.3б: AFO's window shows the two permissions the agent at the desktop needs - each named as this Mac names it
    in its own language (the Privacy pane's own tables), given or not (asked without the Mac's question); «Запись
    экрана» works only once AFO is started again. Asking is the person's click, and only the window's: the Mac's own
    question (it puts AFO in its list), then the setting's pane."""
    from starlette.testclient import TestClient

    from common.paths import data_paths
    from hub import computer_mac as mac
    from hub.server import create_app
    from hub.settings import HubSettings
    from tests.test_programs_mac import user_language

    table = plistlib.loads((PRIVACY / "Localizable.loctable").read_bytes())

    def own(key: str) -> str:
        return " ".join((table.get(user_language(), {}).get(key) or table["en"][key]).split())

    asked = []
    monkeypatch.setattr(mac, "ask_access", asked.append)  # AFO's own step: the Mac's question would show its window
    app = create_app(HubSettings(paths=data_paths(), llama_swap_url="http://127.0.0.1:9", status_interval_s=0,
                                 process_interval_s=0))  # fmt: skip
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        client.headers["Authorization"] = "Bearer " + (data_paths().tokens / "app.token").read_text(encoding="utf-8")
        answer = client.get("/v1/computer/access")
        assert answer.status_code == 200, answer.text
        assert answer.json()["needed"] is True
        kinds = {p["kind"]: p for p in answer.json()["permissions"]}
        assert list(kinds) == ["accessibility", "screen_recording"]
        assert kinds["accessibility"]["given"] is trusted() and kinds["screen_recording"]["given"] is screen_recording()
        assert kinds["accessibility"]["name"] == own("ACCESSIBILITY")
        assert kinds["screen_recording"]["name"] == own("SCREEN_CAPTURE_HEADER")
        assert kinds["accessibility"]["restart"] is False and kinds["screen_recording"]["restart"] is True
        assert client.post("/v1/computer/access/screen_recording").status_code == 204 and asked == ["screen_recording"]
        assert client.post("/v1/computer/access/camera").status_code == 404 and asked == ["screen_recording"]
    assert mac.PANES["accessibility"].endswith("?Privacy_Accessibility")
    assert mac.PANES["screen_recording"].endswith("?Privacy_ScreenCapture")


CHROME_PAGE = """<!doctype html><html><head><title>AFO page {mark}</title></head><body>
<h1>Страница для агента</h1><label>Город <input id="city"></label><button>Найти билет</button></body></html>"""


@with_input  # Chrome's window comes in front of the person's: by the user's word
def test_the_agent_sees_a_chrome_page_as_its_tree(tmp_path):
    """M5.3г: Chrome (Edge, programs on Electron) builds the tree of a page only for one who asks for it (M5.2а: the
    window's 8 empty groups) - the agent's look asks the program once, and the page's field and button are in its
    very first look as any program's. M5.4 (the live check): Chrome refuses `AXManualAccessibility` (Electron's) and
    takes `AXEnhancedUserInterface`, and builds the page's tree about 2 s after it. Chrome with its own empty
    profile, a page of this computer."""
    import http.server
    import threading

    from hub import computer_mac as mac
    from hub import snapshot

    chrome = snapshot.edge()
    if chrome is None:
        pytest.skip("no Edge or Chrome on this Mac")
    if mac.screen_locked():  # a locked session shows no program's windows to the look
        pytest.skip("the Mac's screen is locked - the page is checked once the user is back")
    mark = str(os.getpid())
    body = CHROME_PAGE.format(mark=mark).encode()

    class Page(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Page)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    profile = tmp_path / f"afo-chrome-{mark}"
    browser = subprocess.Popen([str(chrome), f"--user-data-dir={profile}", "--no-first-run",
                                "--no-default-browser-check", "--disable-extensions", "--disable-sync", *snapshot.QUIET,
                                "--new-window", f"http://127.0.0.1:{server.server_address[1]}/"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)  # fmt: skip
    uia = pc.Uia()
    try:
        window = wait(lambda: next((w for w in mac.top_windows() if f"AFO page {mark}" in w["title"]), None), 30)
        assert window["pid"] == browser.pid
        mac._ASKED.pop(browser.pid, None)  # this Chrome: not asked yet

        def look():
            items, _hidden = asyncio.run(uia.run(uia.elements, window["id"], None))
            return {(i["role"], i["name"]) for i in items}

        named = look()  # the first look: the page's tree asked for and waited for
        assert ("button", "Найти билет") in named and ("edit", "Город") in named
        assert browser.pid in mac._ASKED  # asked once: the next look does not ask again
    finally:
        uia.close()
        browser.terminate()
        with contextlib.suppress(subprocess.TimeoutExpired):
            browser.wait(10)
        for left in snapshot._left(profile.name):
            with contextlib.suppress(psutil.Error):
                left.kill()
        server.shutdown()
        server.server_close()


def test_only_a_program_on_chromium_is_asked_for_its_page_tree():
    """M5.4: a program on Chromium (Chrome, Edge, a program on Electron) is known by its own renderer processes - only
    it is asked to build its pages' tree; any other program is not touched (that switch changes how a program runs).
    A real Chrome without a window, and this test's own process."""
    from hub import computer_mac as mac
    from hub import snapshot

    assert mac._chromium(os.getpid()) is False
    assert mac._ask_tree(os.getpid()) is False and os.getpid() not in mac._ASKED
    chrome = snapshot.edge()
    if chrome is None:
        pytest.skip("no Edge or Chrome on this Mac")
    profile = Path(tempfile.mkdtemp(prefix="afo-chrome-"))
    browser = subprocess.Popen([str(chrome), "--headless", f"--user-data-dir={profile}", "--no-first-run",
                                *snapshot.QUIET, "about:blank"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)  # fmt: skip
    try:
        assert wait(lambda: mac._chromium(browser.pid), 30)
    finally:
        browser.terminate()
        with contextlib.suppress(subprocess.TimeoutExpired):
            browser.wait(10)
        for left in snapshot._left(profile.name):
            with contextlib.suppress(psutil.Error):
                left.kill()
        shutil.rmtree(profile, ignore_errors=True)


def _close(window: int) -> None:
    """A window of the test's own closed by its own close button."""
    from hub import computer_mac as mac

    with contextlib.suppress(pc.ScreenError, mac.AXFailed):
        element, _pid = pc.Uia._window(window)
        close = mac._attribute(element, "AXCloseButton")
        if isinstance(close, mac._Ref):
            mac._perform(close, "AXPress")


@with_input  # Finder comes in front for «as List» (Cmd+2): by the user's word
def test_a_mac_programs_own_list_is_clipped_scrolled_and_opened_by_the_agent(tmp_path):
    """M5.4, on a real program of the Mac (Finder's list - an NSOutlineView in an NSScrollView): a row is one line named
    by its cells (their labels and text fields, not five lines with empty names); the rows scrolled out of the list
    are counted, not listed; the list scrolls by its scroll bar where its page scrolling is offered but refused;
    a folder's row opens and closes, said so. A folder of the test's own, its Finder window closed at the end."""
    from hub import computer_mac as mac

    if mac.screen_locked():
        pytest.skip("the Mac's screen is locked - the list is checked once the user is back")
    folder = tmp_path / f"AFO список {os.getpid()}"
    folder.mkdir()
    for n in range(1, 4):
        (folder / f"Папка {n}").mkdir()
        for k in range(1, 4):
            (folder / f"Папка {n}" / f"вложенный {n}-{k}.txt").write_text("x")
    for n in range(1, 81):
        (folder / f"файл {n:02}.txt").write_text("x")
    subprocess.run([mac.OPEN, str(folder)], check=True)
    window = wait(lambda: next((w for w in pc.top_windows() if w["title"] == folder.name), None))
    uia = pc.Uia()
    try:
        assert pc.bring_to_front(window["id"])
        pc.press(pc.parse_keys("cmd+2"))  # «as List»

        def look():
            items, hidden = asyncio.run(uia.run(uia.elements, window["id"], None))
            return [i for i in items if i["role"] == "treeitem" and i["name"].startswith(("Папка", "файл", "влож"))], \
                hidden, items  # fmt: skip

        rows, hidden, items = wait(lambda: (seen := look())[0] and seen)
        names = [r["name"].split(" · ")[0] for r in rows]
        assert names[:4] == ["Папка 1", "Папка 2", "Папка 3", "файл 01.txt"]
        assert " · " in rows[0]["name"]  # its other cells too: the date, the size, the kind
        assert not any(i["role"] == "edit" and i["value"] == "файл 01.txt" for i in items)  # not again under the row
        assert hidden > 0 and len(rows) < 83  # the rest of the list: scrolled out, counted
        listed = next(i for i in items if i["role"] == "pane" and i["place"][0] > 0 and any(
            r["place"][1] >= i["place"][1] for r in rows))  # fmt: skip
        assert all(listed["place"][1] <= r["place"][1] < listed["place"][1] + listed["place"][3] for r in rows)

        assert uia.act(listed, "scroll", direction="down", amount=2) == "scrolled"
        later = wait(lambda: (seen := look()[0]) and seen[0]["name"].split(" · ")[0] != "Папка 1" and seen)
        assert later[0]["name"].startswith("файл")
        top = next(i for i in look()[2] if i["role"] == "pane" and i["place"] == listed["place"])
        assert uia.act(top, "scroll", direction="up", amount=5) == "scrolled"
        rows = wait(lambda: (seen := look()[0]) and seen[0]["name"].startswith("Папка 1") and seen)

        assert uia.act(rows[0], "expand") == "expanded"
        opened = wait(lambda: [r["name"] for r in look()[0] if r["name"].startswith("вложенный 1-")])
        assert [n.split(" · ")[0] for n in opened] == ["вложенный 1-1.txt", "вложенный 1-2.txt", "вложенный 1-3.txt"]
        assert uia.act(look()[0][0], "collapse") == "collapsed"
        wait(lambda: not [r for r in look()[0] if r["name"].startswith("вложенный")])
    finally:
        uia.close()
        _close(window["id"])


@with_input  # TextEdit's window goes full screen - the Mac moves the person to its own desktop: by the user's word
def test_a_window_on_another_desktop_of_the_mac_is_said_so_not_closed(tmp_path):
    """M5.4: a window in full screen is on a desktop (Space) of its own; the windows of the desktop left are not on
    this screen - not listed, as on Windows another virtual desktop's are not. An earlier look's window there is not
    «closed»: the agent is told it is on another desktop. A document and a folder of the test's own; TextEdit quit
    at the end (the test runs only when it is not open - the person's documents are not touched)."""
    from hub import computer_mac as mac

    if mac.screen_locked():
        pytest.skip("the Mac's screen is locked - the desktops are checked once the user is back")
    if any(p.info["name"] == "TextEdit" for p in psutil.process_iter(["name"])):
        pytest.skip("TextEdit is open: the person's documents are not touched")
    folder = tmp_path / f"AFO стол {os.getpid()}"
    folder.mkdir()
    note = tmp_path / f"AFO полный экран {os.getpid()}.txt"
    note.write_text("Окно на весь экран\n")
    subprocess.run([mac.OPEN, str(folder)], check=True)
    desk = wait(lambda: next((w for w in pc.top_windows() if w["title"] == folder.name), None))
    subprocess.run([mac.OPEN, "-a", "TextEdit", str(note)], check=True)
    text = wait(lambda: next((w for w in pc.top_windows() if w["title"].startswith(note.stem)), None))
    element, _pid = pc.Uia._window(text["id"])
    try:
        assert mac._set(element, "AXFullScreen", True)
        wait(lambda: desk["id"] not in {w["id"] for w in pc.top_windows()})
        with pytest.raises(pc.ScreenError, match="on another desktop of the Mac"):
            pc.bring_to_front(desk["id"])
    finally:
        if mac._attribute(element, "AXFullScreen"):
            mac._set(element, "AXFullScreen", False)
            with contextlib.suppress(AssertionError):
                wait(lambda: desk["id"] in {w["id"] for w in pc.top_windows()})
        _close(text["id"])
        _close(desk["id"])
        for proc in psutil.process_iter(["name"]):
            if proc.info["name"] == "TextEdit":
                with contextlib.suppress(psutil.Error):
                    proc.terminate()
