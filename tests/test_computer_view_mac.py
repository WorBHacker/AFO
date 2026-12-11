"""M5.3а: the agent's frame and «Стоп» on a Mac, on its real screen - the real ComputerFrame.qml in a process of its
own (`tests/fake_agent_frame.py`) around the agent's own test window (`tests/fake_app_window.py`). What is checked is
the Mac's own word on the windows (AppKit), not Qt's. Nothing here moves the mouse or presses a key, except the stop
key's test - real input, by the user's word (AFO_MAC_REAL_INPUT=1)."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from hub import computer as pc
from tests.test_computer_mac import front_program, trusted, wait, with_access, with_input

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="a Mac's frame and stop key")

ROOT = Path(__file__).resolve().parents[1]
WINDOW = ROOT / "tests" / "fake_app_window.py"
FRAME = ROOT / "tests" / "fake_agent_frame.py"
ALL_DESKTOPS, FULL_SCREEN_TOO = 1 << 0, 1 << 8  # NSWindowCollectionBehaviorCanJoinAllSpaces, ...FullScreenAuxiliary


def started(*args: str) -> subprocess.Popen:
    env = {k: v for k, v in os.environ.items() if k != "QT_QPA_PLATFORM"}  # test_ui's offscreen: no real window
    return subprocess.Popen([sys.executable, *args], env=env)


@pytest.fixture
def agent_frame(tmp_path):
    """The test window, and the agent's frame around it - found by the window server's list (no permission needed)."""
    from hub import computer_mac as mac

    if mac.screen_locked():  # the window server lists no windows of a locked session: nothing to frame
        pytest.skip("the Mac's screen is locked - the frame is checked once the user is back")
    log, state = tmp_path / "window.log", tmp_path / "frame.json"
    window = started(str(WINDOW), str(log), f"Окно под рамкой {os.getpid()}")
    frame = None
    try:
        wait(lambda: log.exists() and "ready" in log.read_text("utf-8"), timeout=30)

        def listed():  # a new window takes its size a moment after it is shown: its place twice the same
            first = next((e for e in mac._listed(mac.ON_SCREEN) if e["pid"] == window.pid and e["layer"] < 20), None)
            time.sleep(0.3)
            again = first and next(iter(mac._listed(mac.ONE_WINDOW, first["id"])), None)
            return again if again and again["rect"] == first["rect"] else None

        found = wait(listed)
        before = front_program()  # with the test window up: what the frame's showing must not change
        frame = started(str(FRAME), str(state), str(found["id"]), *map(str, found["rect"]))

        def read():
            return json.loads(state.read_text("utf-8")) if state.exists() else None

        wait(lambda: (now := read()) and now["frame"].get("visible") and now["bar"].get("visible"), timeout=30)
        yield {"window": found, "pid": window.pid, "read": read, "front": before, "log": log}
    finally:
        for proc in (frame, window):
            if proc is not None:
                proc.terminate()
                proc.wait(10)


def test_the_frame_stays_around_the_window_while_another_program_is_in_front(agent_frame):
    """The frame and the bar are Qt's Tool windows - on a Mac panels that hide whenever their program is not the
    front one, and the agent works with another program in front: they stay; on every desktop, a full-screen
    program's too; the frame lets every click through to the window, the bar takes its «Стоп». Its place is the
    window's in points (a Mac's Qt counts in points too: not halved on Retina). Nothing takes the person's front."""
    x, y, w, h = agent_frame["window"]["rect"]
    now = agent_frame["read"]()
    frame, bar = now["frame"], now["bar"]
    assert frame["rect"] == [x - 4, y - 4, w + 8, h + 8], (frame, agent_frame["window"])
    assert frame["hides"] is False and bar["hides"] is False
    for each in (frame, bar):
        assert each["behavior"] & ALL_DESKTOPS and each["behavior"] & FULL_SCREEN_TOO, each
    assert frame["through"] is True and bar["through"] is False
    assert now["keys"] == "⌃⌥⌘." and now["key"] is True and now["stopped"] == 0  # the stop key on while it acts
    assert front_program() == agent_frame["front"]
    if trusted():  # the window under a point is the window, not the frame over it (a click there is let through)
        assert pc.window_under(x + w // 2, y + h // 2)["id"] == agent_frame["window"]["id"]
        assert pc.window_under(x + w // 2, bar_middle(bar)[1])["id"] == bar["number"]  # the bar is AFO's own


def bar_middle(bar: dict) -> tuple[int, int]:
    bx, by, bw, bh = bar["rect"]
    return bx + bw // 2, by + bh // 2


@with_access
def test_the_frame_goes_with_its_window_minimized_and_the_bar_stays(agent_frame):
    """The person minimizes the window between the agent's steps: no frame around nothing (its place read from the
    window server's list many times a second); the bar and its «Стоп» stay."""
    from hub import computer_mac as mac

    number = agent_frame["window"]["id"]
    element = next(e for n, e, _f in mac._ax_windows(agent_frame["pid"]) if n == number)
    assert mac._set(element, "AXMinimized", True)
    wait(lambda: not agent_frame["read"]()["frame"]["visible"])
    assert agent_frame["read"]()["bar"]["visible"]
    from app.ui import computer_view

    assert computer_view.window_place(number) is None


@with_input
def test_the_stop_key_stops_the_agent_from_any_program(agent_frame):
    """By the user's word: ⌃⌥⌘. pressed (real keys, Quartz) while another program is in front - the agent is stopped
    (the frame's process got the key: the Mac's own hot key, no permission asked)."""
    from hub import computer_mac as mac

    mac.press([mac.VK["ctrl"], mac.VK["option"], mac.VK["cmd"], 0x2F])  # kVK_ANSI_Period
    wait(lambda: agent_frame["read"]()["stopped"] == 1)
    assert front_program() == agent_frame["front"]
