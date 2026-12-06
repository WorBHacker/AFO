"""A Mac's side of computer control (the macOS plan, M5): the real Mac is asked - nothing here stands in for it. The
agent's tools must say in words what a Mac lacks (the «Accessibility» permission AFO is given in System Settings), never
end in an error of Windows' functions the Mac does not have."""

import asyncio
import re
import subprocess
import sys

import pytest

from hub import computer as pc
from hub import store
from hub.db import Database, migrate
from hub.events import EventBus

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="a Mac's side")


async def no_question(tool, shown, cover):
    raise AssertionError("nothing is asked of the person before the Mac answers what it lacks")


def test_the_agents_tools_say_what_a_mac_lacks_in_words(tmp_path):
    """M5.1: on a Mac the agent's tools ended in «the window changed or closed (AttributeError)» - Win32's functions
    are not there, and the model was told a window had closed. Now every tool goes to the Mac's side of the layer:
    without «Accessibility» (AXIsProcessTrusted, asked of the real Mac) the words name the permission and where the
    user gives it."""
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
        trusted = mac.trusted()
        assert isinstance(trusted, bool)
        for call in calls:
            said, failed = asyncio.run(computer.handle(run, call, asyncio.Event(), no_question))
            assert failed and "AttributeError" not in said and said.startswith("not done:"), (call, said)
            if not trusted:
                assert said == mac.NO_ACCESSIBILITY, call
        assert "System Settings → Privacy & Security → Accessibility" in mac.NO_ACCESSIBILITY
    finally:
        computer.close()
        db.close()


def test_the_persons_last_input_is_read_from_the_mac():
    """«The person first» (D41) on a Mac: how long ago anyone last touched the mouse or the keys - Quartz's own count
    (CGEventSourceSecondsSinceLastEventType), the same the HID system keeps (ioreg's HIDIdleTime)."""
    from hub import computer_mac as mac

    out = subprocess.run(["ioreg", "-c", "IOHIDSystem", "-d", "4"], capture_output=True, text=True, check=True).stdout
    hid_ms = int(re.search(r'"HIDIdleTime" = (\d+)', out).group(1)) // 1_000_000
    ours = mac.last_input_ms()
    assert pc.last_input_ms is mac.last_input_ms and isinstance(ours, int) and ours >= 0
    assert abs(ours - hid_ms) < 5_000, (ours, hid_ms)
