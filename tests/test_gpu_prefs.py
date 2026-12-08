"""Stage 43.5-43.6: Windows' «Графика» setting written for programs, and given back exactly; the graphics adapters and
each program's video memory, as Windows has them. The registry is the real one, in a key of the test's own."""

import contextlib
import sys
import uuid

import pytest

from hub import gpu_prefs
from tests.test_tools import hub  # noqa: F401 - the hub fixture

if sys.platform == "win32":
    import winreg

pytestmark = pytest.mark.skipif(
    sys.platform != "win32",
    reason="Windows' «Графика» and registry; a Mac has no such switch - test_a_mac_has_no_card_to_give_models",
)


@pytest.fixture
def key(monkeypatch):
    """A key of this test's own instead of HKCU\\...\\DirectX\\UserGpuPreferences; gone afterwards."""
    path = rf"Software\AFO-tests\{uuid.uuid4().hex}\UserGpuPreferences"
    monkeypatch.setenv(gpu_prefs.KEY_ENV, path)
    yield path
    parent = path.rsplit("\\", 1)[0]
    for sub in (path, parent, parent.rsplit("\\", 1)[0]):  # the last only when no other test's key is in it
        with contextlib.suppress(OSError):
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, sub)


def test_the_value_keeps_windows_fields():
    """The value is Windows' own: «Key=Value;» fields - only GpuPreference is AFO's to change."""
    assert gpu_prefs.with_preference(None, 1) == "GpuPreference=1;"
    assert gpu_prefs.with_preference("AppStatus=0;", 1) == "AppStatus=0;GpuPreference=1;"
    assert gpu_prefs.with_preference(";SwapEffectUpgradeEnable=1;", 1) == "SwapEffectUpgradeEnable=1;GpuPreference=1;"
    assert gpu_prefs.with_preference("GpuPreference=2;AppStatus=0;", 1) == "GpuPreference=1;AppStatus=0;"
    assert gpu_prefs.with_preference("GpuPreference=1;", None) is None  # nothing left: no value
    assert gpu_prefs.preference("AppStatus=0;GpuPreference=2;") == 2 and gpu_prefs.preference("AppStatus=0;") is None
    assert gpu_prefs.preference(None) is None


def test_programs_go_to_the_integrated_graphics_and_come_back_exactly(key, hub):  # noqa: F811
    """43.5: a program goes to the integrated graphics (GpuPreference=1) - Windows' own fields beside it stay; one the
    person (or Windows) gave a choice is left alone. What was there before AFO is kept in the hub's database; «Вернуть
    как было» gives back exactly that, and only AFO's own values - one the person changed since stays theirs."""
    store = gpu_prefs.Registry()
    store.write(r"C:\Games\game.exe", "AppStatus=0;")  # Windows' own field
    store.write(r"C:\Tools\chosen.exe", "GpuPreference=2;")  # the person's choice
    prefs = gpu_prefs.Prefs(hub.app.state.db, store)

    assert hub.portal.call(prefs.move, r"C:\Apps\app.exe")
    assert hub.portal.call(prefs.move, r"C:\Games\game.exe")
    assert not hub.portal.call(prefs.move, r"C:\Tools\chosen.exe")  # a choice already: not AFO's to change
    assert hub.portal.call(prefs.move, r"C:\Apps\later.exe")
    assert store.read(r"C:\Apps\app.exe") == "GpuPreference=1;"
    assert store.read(r"C:\Games\game.exe") == "AppStatus=0;GpuPreference=1;"
    assert store.read(r"C:\Tools\chosen.exe") == "GpuPreference=2;"
    kept = hub.app.state.db.call(gpu_prefs.load_moved)
    assert kept[r"C:\Games\game.exe"] == {"before": "AppStatus=0;", "wrote": "AppStatus=0;GpuPreference=1;"}
    assert kept[r"C:\Apps\app.exe"] == {"before": None, "wrote": "GpuPreference=1;"}
    assert not hub.portal.call(prefs.move, r"C:\Apps\app.exe")  # moved already: nothing new

    store.write(r"C:\Apps\later.exe", "GpuPreference=2;")  # the person changed it after AFO
    back = hub.portal.call(prefs.give_back)
    assert sorted(back["given_back"]) == [r"C:\Apps\app.exe", r"C:\Games\game.exe"]
    assert back["left"] == [r"C:\Apps\later.exe"]
    assert store.read(r"C:\Apps\app.exe") is None and store.read(r"C:\Games\game.exe") == "AppStatus=0;"
    assert store.read(r"C:\Apps\later.exe") == "GpuPreference=2;" and store.read(r"C:\Tools\chosen.exe") == (
        "GpuPreference=2;")  # fmt: skip
    assert hub.app.state.db.call(gpu_prefs.load_moved) == {}


def test_the_adapters_and_the_programs_video_memory():
    """43.5: the graphics adapters as Windows has them (DXGI): name, maker, LUID, their own memory; which one Windows
    gives a program on «Энергосбережение» and which on «Высокая производительность» - moving programs is worth it only
    when they are two. Each program's video memory on each adapter: Windows' GPU Process Memory counters."""
    adapters = gpu_prefs.adapters()
    assert adapters and all({"name", "vendor", "luid", "dedicated_mib", "outputs"} <= set(a) for a in adapters)
    choice = gpu_prefs.choice()
    assert set(choice) == {"power_saving", "high_performance", "two"}
    assert choice["two"] == (choice["power_saving"]["luid"] != choice["high_performance"]["luid"])
    memory = gpu_prefs.process_memory()
    assert all(isinstance(pid, int) and luid and mib >= 0 for (pid, luid), mib in memory.items())
    big = [a for a in adapters if a["dedicated_mib"] >= 1024 and a["vendor"] != gpu_prefs.MICROSOFT]
    if big:  # a graphics card: Windows' desktop (dwm) holds memory on the adapter that shows it, or another does
        assert any(luid in {a["luid"] for a in adapters} for (_pid, luid) in memory)


def program(exe, name="", mib=50.0, busy_3d=0.0):
    return {"exe": exe, "name": name or exe.rsplit("\\", 1)[-1], "mib": mib, "busy_3d": busy_3d, "pids": [1]}


FACTS = {"choices": {}, "games": {r"e:\games\delta\delta.exe"}, "values": {}, "moved": set(),
         "game_folders": [r"e:\steamlibrary\steamapps\common" + "\\"], "own": [r"d:\afo" + "\\"],
         "windows": r"c:\windows" + "\\"}  # fmt: skip


def test_which_programs_stay_on_the_card(tmp_path):
    """43.6 (the user's word: every program that is not a game): what stays on the graphics card - games (Windows'
    own list of them, the stores' folders, a program busy drawing 3D now), programs that need the card (CUDA, NVENC,
    3D work, AFO's own engines), Windows' own parts, a program with a choice already; the person's choice first."""
    why = gpu_prefs.why_kept
    assert why(program(r"C:\Users\u\AppData\Roaming\Telegram Desktop\Telegram.exe"), FACTS) is None  # it goes
    # the user's word (2026-11-13): VS Code and Claude are never touched - not even by the person's «integrated»
    assert why(program(r"C:\Users\u\AppData\Local\Programs\Microsoft VS Code\Code.exe"), FACTS) == "never"
    assert why(program(r"C:\Users\u\AppData\Local\AnthropicClaude\app-5.1\claude.exe"), FACTS) == "never"
    asked = {**FACTS, "choices": {r"c:\apps\vs code\code.exe": "integrated"}}
    assert why(program(r"C:\Apps\VS Code\Code.exe"), asked) == "never"
    assert why(program(r"C:\Program Files\Microsoft\EdgeWebView\Application\157\msedgewebview2.exe"), FACTS) is None
    assert why(program(r"E:\Games\Delta\delta.exe"), FACTS) == "game"  # Windows knows it as a game
    assert why(program(r"E:\SteamLibrary\steamapps\common\AION2\aion2.exe"), FACTS) == "game"  # a store's folder
    assert why(program(r"E:\Dev\build\Stress.exe", busy_3d=40.0), FACTS) == "game"  # drawing 3D hard now
    assert why(program(r"E:\GameDevelop\atmos\build\Atmos.exe"), FACTS) == "game"  # idle, but its folder says so
    assert why(program(r"E:\X\Binaries\Win64\X-Win64-Shipping.exe"), FACTS) == "game"  # Unreal's build
    unity = tmp_path / "Some" / "Thing.exe"
    unity.parent.mkdir()
    (unity.parent / "UnityPlayer.dll").write_bytes(b"")
    assert why(program(str(unity)), FACTS) == "game"  # Unity's player beside it
    wallpaper = r"E:\SteamLibrary\steamapps\common\wallpaper_engine\wallpaper64.exe"
    assert why(program(wallpaper), FACTS) is None  # Steam's software, not a game
    assert why(program(r"C:\Program Files\obs-studio\bin\64bit\obs64.exe"), FACTS) == "tool"  # NVENC
    assert why(program(r"C:\Program Files\NVIDIA Corporation\NVIDIA App\CEF\NVIDIA Overlay.exe"), FACTS) == "tool"
    assert why(program(r"C:\ComfyUI\python_embeded\python.exe"), FACTS) == "tool"  # CUDA, most likely
    assert why(program(r"D:\AFO\engines\llama.cpp\llama-server.exe"), FACTS) == "tool"
    assert why(program(r"C:\Windows\explorer.exe"), FACTS) == "windows"
    assert why(program(r"C:\Program Files\WindowsApps\Microsoft.WindowsTerminal_1.24\WindowsTerminal.exe"),
               FACTS) == "windows"  # a packaged app: the setting goes by its package, not its file  # fmt: skip
    chosen = {**FACTS, "values": {r"c:\tools\chosen.exe": "GpuPreference=2;", r"e:\x\game.exe": "AppStatus=0;"}}
    assert why(program(r"C:\Tools\chosen.exe"), chosen) == "chosen"
    assert why(program(r"E:\X\game.exe"), chosen) == "game"  # Windows marked it (AppStatus)
    mine = {**FACTS, "choices": {r"c:\apps\keep.exe": "card", r"e:\games\delta\delta.exe": "integrated"}}
    assert why(program(r"C:\Apps\keep.exe"), mine) == "person"
    assert why(program(r"E:\Games\Delta\delta.exe"), mine) is None  # the person moves even a game


def test_the_watcher_moves_programs_on_the_card_and_says_which_wait(key, hub):  # noqa: F811
    """43.6: while «Видеокарта — моделям» is on and there are two adapters, each look at the card moves the programs
    that go (the setting is Windows' own: it holds from their next start - till then they wait); a game stays; the
    switch off moves nothing more and gives nothing back - «Вернуть как было» does; the person's choice of a moved
    program gives that one back at once. AFO's state says what each program is and what the moved ones held."""
    seen = [program(r"C:\Apps\Telegram.exe", "Telegram.exe", 34.0),
            program(r"E:\Games\Delta\delta.exe", "delta.exe", 900.0, busy_3d=60.0)]  # fmt: skip
    watcher = gpu_prefs.Watcher(hub.app.state.db, hub.app.state.bus, gpu_prefs.Prefs(hub.app.state.db),
                                interval_s=0, look=lambda luids: list(seen), facts=lambda: dict(FACTS),
                                choice=lambda: {"two": True, "power_saving": {"name": "Intel"},
                                                "high_performance": {"name": "RTX", "luid": "x", "vendor": 1}},
                                adapters=lambda: [])  # fmt: skip
    state = hub.portal.call(watcher.check)
    assert state["available"] and state["on"] and (state["integrated"], state["card"]) == ("Intel", "RTX")
    rows = {p["exe"]: p for p in state["programs"]}
    assert rows[r"C:\Apps\Telegram.exe"]["where"] == "waits"  # moved, still on the card: a restart frees it
    assert rows[r"E:\Games\Delta\delta.exe"]["where"] == "kept" and rows[r"E:\Games\Delta\delta.exe"]["why"] == "game"
    assert gpu_prefs.Registry().read(r"C:\Apps\Telegram.exe") == "GpuPreference=1;"
    assert gpu_prefs.Registry().read(r"E:\Games\Delta\delta.exe") is None

    seen[:] = [seen[1]]  # Telegram restarted: on the integrated graphics now
    state = hub.portal.call(watcher.check)
    rows = {p["exe"]: p for p in state["programs"]}
    assert rows[r"C:\Apps\Telegram.exe"]["where"] == "moved" and state["freed_mib"] == 34.0

    hub.portal.call(watcher.set_on, False)
    seen.append(program(r"C:\Apps\Notes.exe", "Notes.exe", 144.0))
    state = hub.portal.call(watcher.check)
    assert not state["on"] and gpu_prefs.Registry().read(r"C:\Apps\Notes.exe") is None  # off: nothing more moves
    assert gpu_prefs.Registry().read(r"C:\Apps\Telegram.exe") == "GpuPreference=1;"  # nor given back

    hub.portal.call(watcher.set_on, True)
    hub.portal.call(watcher.choose, r"C:\Apps\Telegram.exe", "card")  # the person: keep it on the card
    assert gpu_prefs.Registry().read(r"C:\Apps\Telegram.exe") is None  # given back at once
    state = hub.portal.call(watcher.check)
    rows = {p["exe"]: p for p in state["programs"]}
    assert rows[r"C:\Apps\Notes.exe"]["where"] == "waits" and rows.get(r"C:\Apps\Telegram.exe", {}).get("why") in (
        None, "person")  # fmt: skip

    back = hub.portal.call(watcher.give_back)
    assert back["given_back"] == [r"C:\Apps\Notes.exe"] and not back["state"]["on"]  # back, and off
    assert gpu_prefs.Registry().read(r"C:\Apps\Notes.exe") is None


TWO = {"two": True, "power_saving": {"name": "Intel"}, "high_performance": {"name": "RTX", "luid": "x", "vendor": 1}}


def watcher_of(hub, look):  # noqa: F811
    """A watcher of two adapters whose look is the test's (`look(luids)` - the programs on the card)."""
    db = hub.app.state.db
    return gpu_prefs.Watcher(db, hub.app.state.bus, gpu_prefs.Prefs(db), interval_s=0, look=look,
                             facts=lambda: dict(FACTS), choice=lambda: TWO, adapters=lambda: [])  # fmt: skip


DYING = """import asyncio, os, sys
from pathlib import Path
from hub import gpu_prefs
from hub.db import Database, migrate


class Dying(gpu_prefs.Registry):
    def write(self, exe, data):
        super().write(exe, data)
        os._exit(9)  # the hub killed right after the value was written


db = Database(Path(sys.argv[1]))
db.call(migrate)
asyncio.run(gpu_prefs.Prefs(db, Dying()).move(sys.argv[2], name="app.exe"))
"""


def test_the_record_comes_before_the_value_and_a_value_not_afos_is_not_shown_as_moved(key, hub, tmp_path):  # noqa: F811
    """The settings' audit (Н45): the registry and the database are two writes. The value went first - a hub killed
    between them left `GpuPreference=1` with no record, which the next look took for a Windows choice: AFO could never
    give it back. The record goes first now. And a moved program the person set to «Высокая производительность» in
    Windows was still shown «на встроенной графике» and its memory counted as freed: such a record is dropped now."""
    import subprocess
    import sys
    from pathlib import Path

    from hub.db import Database

    exe = r"C:\Apps\killed.exe"
    died = subprocess.run([sys.executable, "-c", DYING, str(tmp_path / "other.db"), exe],
                          cwd=Path(__file__).resolve().parents[1], capture_output=True, timeout=60)  # fmt: skip
    assert died.returncode == 9, died.stderr.decode(errors="replace")
    other = Database(tmp_path / "other.db")
    try:
        assert gpu_prefs.Registry().read(exe) == "GpuPreference=1;"
        assert exe in other.call(gpu_prefs.load_moved)  # AFO's own: «Вернуть как было» can give it back
    finally:
        other.close()

    store = gpu_prefs.Registry()
    prefs = gpu_prefs.Prefs(hub.app.state.db, store)
    for moved in (r"C:\Apps\Telegram.exe", r"C:\Apps\Notes.exe"):
        assert hub.portal.call(lambda m=moved: prefs.move(m, name=m.rsplit("\\", 1)[-1], held_mib=100.0))
    store.write(r"C:\Apps\Telegram.exe", "GpuPreference=2;")  # the person, in Windows' «Графика»
    state = hub.portal.call(watcher_of(hub, lambda luids: []).check)
    rows = {p["exe"]: p for p in state["programs"]}
    assert r"C:\Apps\Telegram.exe" not in rows and rows[r"C:\Apps\Notes.exe"]["where"] == "moved"
    assert state["freed_mib"] == 100.0  # Notes' only
    assert list(hub.app.state.db.call(gpu_prefs.load_moved)) == [r"C:\Apps\Notes.exe"]
    assert store.read(r"C:\Apps\Telegram.exe") == "GpuPreference=2;"  # the person's, left as it is


def test_giving_back_looks_at_the_preference_and_keeps_windows_fields(key, hub):  # noqa: F811
    """The settings' audit (Н44): «Вернуть как было» compared the whole value with what AFO wrote - Windows adding a
    field of its own beside AFO's made the program «left»: its record gone, `GpuPreference=1` kept, and AFO could not
    give it back any more. The GpuPreference field decides now; Windows' fields stay as they are."""
    store = gpu_prefs.Registry()
    prefs = gpu_prefs.Prefs(hub.app.state.db, store)
    for exe in (r"C:\Apps\app.exe", r"C:\Apps\one.exe"):
        assert hub.portal.call(prefs.move, exe)
        store.write(exe, "GpuPreference=1;SwapEffectUpgradeEnable=1;")  # Windows' own field beside AFO's
    assert hub.portal.call(prefs.give_back_one, r"C:\Apps\one.exe")
    assert store.read(r"C:\Apps\one.exe") == "SwapEffectUpgradeEnable=1;"
    back = hub.portal.call(prefs.give_back)
    assert r"C:\Apps\app.exe" in back["given_back"] and r"C:\Apps\app.exe" not in back["left"]
    assert store.read(r"C:\Apps\app.exe") == "SwapEffectUpgradeEnable=1;"
    assert hub.app.state.db.call(gpu_prefs.load_moved) == {}


def test_the_persons_integrated_goes_over_a_windows_choice_and_gives_it_back(key, hub):  # noqa: F811
    """The settings' audit (Н43): «Перевести на встроенную» for a program Windows has a choice for already wrote
    nothing and said nothing, and the row read «на видеокарте — переключатель выключен» with the switch on. The click
    is the person's newer word: it goes over that choice, and «Вернуть как было» gives the choice back. The watcher
    alone never goes over one; a move that still cannot be made is «chosen», never «card»."""
    telegram, notes = r"C:\Apps\Telegram.exe", r"C:\Apps\Notes.exe"
    store = gpu_prefs.Registry()
    store.write(telegram, "GpuPreference=2;")  # «Высокая производительность», set in Windows
    store.write(notes, "GpuPreference=1;")  # «Энергосбережение», set in Windows by the person
    watcher = watcher_of(hub, lambda luids: [program(telegram, "Telegram.exe", 34.0), program(notes, "Notes.exe")])
    rows = {p["exe"]: p for p in hub.portal.call(watcher.check)["programs"]}
    assert rows[telegram]["why"] == "chosen" and store.read(telegram) == "GpuPreference=2;"
    hub.portal.call(watcher.choose, notes, "integrated")
    rows = {p["exe"]: p for p in hub.portal.call(watcher.choose, telegram, "integrated")["programs"]}
    assert store.read(telegram) == "GpuPreference=1;" and rows[telegram]["where"] == "waits"
    assert hub.app.state.db.call(gpu_prefs.load_moved)[telegram]["before"] == "GpuPreference=2;"
    assert (rows[notes]["where"], rows[notes]["why"]) == ("kept", "chosen")  # on the integrated one already
    back = hub.portal.call(watcher.give_back)
    assert back["given_back"] == [telegram] and store.read(telegram) == "GpuPreference=2;"
    assert store.read(notes) == "GpuPreference=1;"  # the person's own, untouched


def test_giving_back_in_the_middle_of_a_look_is_not_undone_by_it(key, hub):  # noqa: F811
    """The settings' audit (Н8): a look read «включено» before its look of a second or more and the moved ones after
    it, and the switch and «Вернуть как было» wrote past its lock. «Вернуть» in the middle of a look (one goes every
    30 s and at each opening of the sheet): the values given back, the records gone - and the look, with its «включено»
    of before, moved every program again, while the window said «возвращена как была». They wait for the look now."""
    import threading
    import time

    telegram = r"C:\Apps\Telegram.exe"
    inside, release = threading.Event(), threading.Event()
    looks = []

    def look(luids):
        looks.append(time.monotonic())
        if len(looks) == 2:  # the second look: «Вернуть как было» is pressed while it goes
            inside.set()
            release.wait(10)
        return [program(telegram, "Telegram.exe", 34.0)]

    watcher = watcher_of(hub, look)
    hub.portal.call(watcher.check)
    assert gpu_prefs.Registry().read(telegram) == "GpuPreference=1;"
    looking = hub.portal.start_task_soon(watcher.check)
    assert inside.wait(10)
    giving = hub.portal.start_task_soon(watcher.give_back)
    time.sleep(0.3)
    release.set()
    looking.result(10)
    back = giving.result(10)
    assert back["given_back"] == [telegram] and not back["state"]["on"]
    assert gpu_prefs.Registry().read(telegram) is None and hub.app.state.db.call(gpu_prefs.load_moved) == {}
    assert [p["where"] for p in back["state"]["programs"]] == ["card"]  # not «waits»: nothing moved again


def test_the_sheet_opened_takes_the_look_of_the_last_seconds(key, hub):  # noqa: F811
    """Beside the settings' audit (Н8; «рядом» 5 of its check): each `GET /v1/gpu` - each opening of «Трей и
    видеокарта» - ran a whole look of a second or more under the watcher's lock. A look of the last CHECK_S is given
    as it is now (the watcher looks every CHECK_S, and says each change); the switch and the choices still look anew."""
    looks = []
    hub.app.state.gpu = watcher_of(hub, lambda luids: looks.append(1) or [])
    assert hub.get("/v1/gpu").json()["available"] and len(looks) == 1
    assert hub.get("/v1/gpu").json()["available"] and len(looks) == 1  # the same look
    assert hub.put("/v1/gpu", json={"on": False}).json()["on"] is False and len(looks) == 2
    assert hub.get("/v1/gpu").json()["on"] is False and len(looks) == 2


ORPHAN = """import subprocess, sys
subprocess.Popen([sys.executable, "-c", sys.argv[1], *sys.argv[2:]], creationflags=subprocess.CREATE_NO_WINDOW)
"""  # starts its argument and ends: what it started is nobody's child here - as a program the person started
SWAP = """import socket, subprocess, sys, time
listening = socket.socket()
listening.bind(("127.0.0.1", 0))
listening.listen()
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
open(sys.argv[1], "w").write(f"{listening.getsockname()[1]} {child.pid}")
time.sleep(60)
"""  # a llama-swap: listens on a port, a model's engine under it


def _orphan(tmp_path, code: str, *args: str) -> None:
    import subprocess
    import sys

    subprocess.run([sys.executable, "-c", ORPHAN, code, *args], check=True, timeout=30)


def test_afo_s_own_processes_are_its_hub_s_and_its_llama_swap_s(tmp_path):
    """After 45.5 (the card's queue did not see another program's model): AFO's own processes are this hub and what it
    started, and the llama-swap on AFO's port with what that started - started by whoever (the person's own llama-swap
    that AFO uses too). Another llama-swap and its engine are another program's, though their names are the same.
    Real processes: two «llama-swaps» nobody here started, each with an engine under it."""
    import os
    import subprocess
    import sys
    import time

    import psutil

    ours, theirs = tmp_path / "ours.txt", tmp_path / "theirs.txt"
    _orphan(tmp_path, SWAP, str(ours))
    _orphan(tmp_path, SWAP, str(theirs))
    mine = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])  # the hub's own engine
    try:
        deadline = time.monotonic() + 30
        while not (ours.exists() and theirs.exists() and ours.read_text() and theirs.read_text()):
            assert time.monotonic() < deadline, "the stand-ins did not start"
            time.sleep(0.1)
        port, engine = map(int, ours.read_text().split())
        other_engine = int(theirs.read_text().split()[1])
        swap = next(c.pid for c in psutil.net_connections(kind="tcp")
                    if c.status == psutil.CONN_LISTEN and c.laddr and c.laddr.port == port)  # fmt: skip
        other_swap = psutil.Process(other_engine).ppid()
        own = gpu_prefs.own_pids(f"http://127.0.0.1:{port}/")
        assert {os.getpid(), mine.pid, swap, engine} <= own  # the hub, its engine, its llama-swap and that one's
        assert not {other_swap, other_engine} & own  # another llama-swap and its model: another program's
        alone = gpu_prefs.own_pids(None)  # no llama-swap of AFO's here (one on another computer)
        assert {os.getpid(), mine.pid} <= alone and not {swap, engine, other_swap, other_engine} & alone
    finally:
        mine.kill()
        for found in (ours, theirs):
            for pid in (int(p) for p in (found.read_text().split() if found.exists() else [])[1:]):
                with contextlib.suppress(psutil.Error):
                    parent = psutil.Process(pid).parent()
                    psutil.Process(pid).kill()
                    if parent is not None and parent.pid != os.getpid():
                        parent.kill()


def test_the_card_is_looked_at_with_one_adapter_and_says_whose_memory_is_whose(key, hub):  # noqa: F811
    """After 45.5: with no integrated graphics beside the card nothing was looked at - background work saw neither a
    game nor another's model on it. A card of its own memory is looked at alone too; nothing moves (that needs two).
    Each program says how much it holds for AFO (`afo_mib`: its pids AFO's own) and for another (`other_mib`); an
    integrated graphics alone is not a card to look at."""
    one = {"two": False, "power_saving": {"luid": "n", "name": "RTX"},
           "high_performance": {"luid": "n", "name": "RTX", "vendor": "nvidia"}}  # fmt: skip
    card = [{"luid": "n", "vendor": "nvidia", "dedicated_mib": 16303, "software": False}]
    seen = [{**program(r"D:\AI\llama.cpp\llama-server.exe", "llama-server.exe", 15000.0), "pids": [11, 12],
             "pid_mib": {11: 9000.0, 12: 6000.0}},
            program(r"C:\Apps\Telegram.exe", "Telegram.exe", 34.0),
            program(r"E:\Games\Delta\delta.exe", "delta.exe", 900.0, busy_3d=60.0)]  # fmt: skip
    watcher = gpu_prefs.Watcher(hub.app.state.db, hub.app.state.bus, gpu_prefs.Prefs(hub.app.state.db),
                                interval_s=0, look=lambda luids: list(seen), facts=lambda: dict(FACTS),
                                choice=lambda: one, adapters=lambda: card, own=lambda: {11})  # fmt: skip
    state = hub.portal.call(watcher.check)
    rows = {p["name"]: p for p in state["programs"]}
    assert not state["available"] and set(rows) == {"llama-server.exe", "Telegram.exe", "delta.exe"}
    assert (rows["llama-server.exe"]["afo_mib"], rows["llama-server.exe"]["other_mib"]) == (9000.0, 6000.0)
    assert (rows["Telegram.exe"]["afo_mib"], rows["Telegram.exe"]["other_mib"]) == (0.0, 34.0)
    assert rows["delta.exe"]["playing"] and rows["Telegram.exe"]["where"] == "card"  # seen, not moved
    assert gpu_prefs.Registry().read(r"C:\Apps\Telegram.exe") is None

    integrated = [{"luid": "n", "vendor": "intel", "dedicated_mib": 128, "software": False}]
    watcher._adapters = lambda: integrated
    assert hub.portal.call(watcher.check)["programs"] == []  # no card of its own memory: nothing to look at


def test_afo_s_own_programs_are_never_a_game_and_never_moved(key, hub):  # noqa: F811
    """«Стабилизация», portion 11, step 1 (the user's complaint of 2026-12-04, «у меня не было запушено игра…»): AFO's
    folder of tools was not its own - its engines there (sd-cli of «Улучшить ролик», Real-ESRGAN, RIFE, audio.cpp),
    drawing 3D, were games to it, and sd-cli resting went to the integrated graphics (the user's `gpu.moved`). Its tools
    folder is its own, and its engines by their names - a stand's too - need the card and are never a game; one moved
    before is given back at the next look."""
    from common.paths import app_home

    facts = gpu_prefs.machine_facts()
    tools = str(app_home() / "tools").lower() + "\\"
    assert tools in facts["own"] and tools in facts["afo"], facts
    detail = str(app_home() / "tools" / "enhance" / "detail" / "sd-cli.exe")
    full = {**FACTS, "own": facts["own"], "afo": facts["afo"]}
    assert gpu_prefs.why_kept(program(detail, busy_3d=60.0), full) == "tool"
    assert not gpu_prefs.playing(program(detail, busy_3d=60.0), full)
    stand = [r"D:\AFO-stand48\stand\home\tools\audio.cpp\v0.9.5-cuda-13\audiocpp_cli.exe",
             r"D:\AFO-stand48\improve\engines\realesrgan\realesrgan-ncnn-vulkan.exe",
             r"D:\AFO-stand48\stand\home\tools\enhance\smooth\rife-ncnn-vulkan.exe",
             r"D:\AFO-stand48\improve\engines\sdcpp\sd-cli.exe"]  # fmt: skip
    for exe in stand:  # another home's engines - by their names
        assert gpu_prefs.why_kept(program(exe, busy_3d=60.0), FACTS) == "tool", exe
        assert not gpu_prefs.playing(program(exe, busy_3d=60.0), FACTS), exe

    prefs = gpu_prefs.Prefs(hub.app.state.db)
    assert hub.portal.call(prefs.move, stand[0])  # as 43.6 moved the stand's audio.cpp on the user's computer
    assert hub.portal.call(prefs.move, r"C:\Apps\Telegram.exe")  # not AFO's: it stays moved
    watcher = gpu_prefs.Watcher(hub.app.state.db, hub.app.state.bus, prefs, interval_s=0, look=lambda luids: [],
                                facts=lambda: dict(FACTS),
                                choice=lambda: {"two": True, "power_saving": {"name": "Intel"},
                                                "high_performance": {"name": "RTX", "luid": "x", "vendor": 1}},
                                adapters=lambda: [])  # fmt: skip
    hub.portal.call(watcher.check)
    assert gpu_prefs.Registry().read(stand[0]) is None  # back on the card
    assert set(hub.app.state.db.call(gpu_prefs.load_moved)) == {r"C:\Apps\Telegram.exe"}
    assert gpu_prefs.Registry().read(r"C:\Apps\Telegram.exe") == "GpuPreference=1;"


def test_a_game_is_remembered_only_after_drawing_three_looks_in_a_row(key, hub):  # noqa: F811
    """«Стабилизация», portion 11, step 2 (the user's complaint of 2026-12-04): a program drawing 3D at BUSY_3D at one
    look - a second's measure - was remembered as a game for good, and a game remembered keeps background work
    waiting while it is on the card at all: Telegram, open all day, held an install's trial («ждёт: на видеокарте
    игра»). A program is remembered only when it draws so GAME_LOOKS looks in a row; at one look it is drawing now -
    for that look only."""
    one = {"two": False, "power_saving": {"luid": "n", "name": "RTX"},
           "high_performance": {"luid": "n", "name": "RTX", "vendor": "nvidia"}}  # fmt: skip
    card = [{"luid": "n", "vendor": "nvidia", "dedicated_mib": 16303, "software": False}]
    seen: list = []
    watcher = gpu_prefs.Watcher(hub.app.state.db, hub.app.state.bus, gpu_prefs.Prefs(hub.app.state.db),
                                interval_s=0, look=lambda luids: list(seen), facts=lambda: dict(FACTS),
                                choice=lambda: one, adapters=lambda: card, own=lambda: set())  # fmt: skip
    telegram = r"C:\Users\u\AppData\Roaming\Telegram Desktop\Telegram.exe"
    quest = r"E:\Dev\Quest\quest.exe"  # a game no folder and no list says is one

    def look(**drawing: float) -> dict:
        seen[:] = [program(telegram, "Telegram.exe", 300.0, drawing.get("telegram", 0.0)),
                   program(quest, "quest.exe", 2000.0, drawing.get("quest", 0.0))]  # fmt: skip
        state = hub.portal.call(watcher.check)
        return {p["name"]: p["playing"] for p in state["programs"]}

    def remembered() -> list:
        return hub.app.state.db.call(lambda conn: gpu_prefs._get(conn, gpu_prefs.GAMES_SETTING, []))

    assert look(telegram=60.0) == {"Telegram.exe": True, "quest.exe": False}  # drawing now: for this look
    assert look() == {"Telegram.exe": False, "quest.exe": False}, "one look of drawing made Telegram a game for good"
    assert remembered() == []
    look(telegram=60.0), look(telegram=60.0), look(), look(telegram=60.0)  # not in a row
    assert remembered() == []
    for _ in range(gpu_prefs.GAME_LOOKS):
        assert look(quest=70.0)["quest.exe"]
    assert remembered() == [quest.lower()]
    assert look() == {"Telegram.exe": False, "quest.exe": True}  # in its menu: still a game


def test_a_program_drawing_now_is_named_so_not_a_game(key, hub):  # noqa: F811
    """«Стабилизация», portion 11, step 4 (the user's complaint of 2026-12-04, «у меня не было запушено игра»): what
    holds background work was «игра» whatever drew - Telegram too. A program drawing at BUSY_3D now that no list, no
    folder, no remembering makes a game is «drawing»: the trial's row says «сейчас нагружает видеокарту»; a known game
    - Windows' own, a store's, one remembered - is a game, and named first when both are there."""
    from hub import model_install

    one = {"two": False, "power_saving": {"luid": "n", "name": "RTX"},
           "high_performance": {"luid": "n", "name": "RTX", "vendor": "nvidia"}}  # fmt: skip
    card = [{"luid": "n", "vendor": "nvidia", "dedicated_mib": 16303, "software": False}]
    seen: list = []
    watcher = gpu_prefs.Watcher(hub.app.state.db, hub.app.state.bus, gpu_prefs.Prefs(hub.app.state.db),
                                interval_s=0, look=lambda luids: list(seen), facts=lambda: dict(FACTS),
                                choice=lambda: one, adapters=lambda: card, own=lambda: set())  # fmt: skip
    telegram = program(r"C:\Users\u\AppData\Roaming\Telegram Desktop\Telegram.exe", "Telegram.exe", 300.0, 60.0)
    delta = program(r"E:\Games\Delta\delta.exe", "delta.exe", 900.0)  # Windows knows it; paused

    def held(*programs) -> dict | None:
        seen[:] = programs
        return gpu_prefs.on_card(hub.portal.call(watcher.check), None, 1.0)

    assert held(telegram) == {"kind": "drawing", "name": "Telegram"}
    assert model_install.card_words(held(telegram)) == "ждёт: Telegram сейчас нагружает видеокарту"
    assert held(telegram, delta) == {"kind": "game", "name": "delta"}
    assert model_install.card_words(held(delta)) == "ждёт: на видеокарте игра delta"


def test_a_tests_hub_does_not_look_at_this_computers_card(hub):  # noqa: F811
    """The small leftovers, Т2 (C8, recommendation О3): a hub with the tests' settings read the real card's load and
    the programs on it, and the tests of trials and installs failed or hung while a game or a video ran on the
    person's card (the card «busy» at 15 %). Such a hub now sees the card's name and memory as they are, its load
    nothing and no programs of others on it; AFO's own hub (HubSettings.from_env) still looks at the real card."""
    from common.paths import data_paths
    from hub.settings import HubSettings

    state = hub.app.state
    gpu = hub.portal.call(state.status.sample)["gpu"]
    assert gpu is None or gpu["util_pct"] == 0  # the old code: the card's real load
    assert hub.get("/v1/gpu").json()["programs"] == []  # the old code: what runs on this computer's card
    assert state.card.other() is None and state.card.still()
    assert HubSettings.from_env().real_gpu and not HubSettings(paths=data_paths()).real_gpu


def test_the_api(hub):  # noqa: F811
    """43.6: GET /v1/gpu - the state; PUT - the switch; PUT /v1/gpu/programs - the person's choice for a program;
    POST /v1/gpu/give-back - «Вернуть как было». The desktop app only."""
    db = hub.app.state.db  # what is on this computer's card is not this test's business
    hub.app.state.gpu = gpu_prefs.Watcher(db, hub.app.state.bus, gpu_prefs.Prefs(db), interval_s=0,
                                          look=lambda luids: [], facts=lambda: dict(FACTS))  # fmt: skip
    state = hub.get("/v1/gpu").json()
    assert {"available", "on", "programs", "freed_mib"} <= set(state)
    assert hub.put("/v1/gpu", json={"on": False}).json()["on"] is False
    assert hub.put("/v1/gpu", json={"on": True}).json()["on"] is True
    chosen = hub.put("/v1/gpu/programs", json={"exe": r"C:\Apps\x.exe", "where": "card"})
    assert chosen.status_code == 200
    assert hub.put("/v1/gpu/programs", json={"exe": r"C:\Apps\x.exe", "where": "moon"}).status_code == 422
    back = hub.post("/v1/gpu/give-back").json()
    assert back["state"]["on"] is False and back["given_back"] == []


def test_the_registry_guard_leaves_the_persons_own_afo_alone():
    """The tests' guard of the person's registry (conftest): the person's own AFO starts with Windows and keeps
    writing «Графика» while the tests run. Its changes - what its database says it wrote, or gave back - are its own
    and stay; any other is a test's, put back (2026-11-14: the guard took back the AFO's Wallpaper Engine, and the
    AFO, holding its record, did not write it again)."""
    from tests.conftest import persons_afo_did

    wrote = ("GpuPreference=1;", 1)
    exe = r"C:\Program Files (x86)\Steam\steamapps\common\wallpaper_engine\wallpaper64.exe"
    record = {exe.lower(): {"before": None, "wrote": "GpuPreference=1;"}}
    assert persons_afo_did(exe.upper(), None, wrote, {}, record)  # moved by it (its record has the path's own case)
    assert not persons_afo_did(exe, None, wrote, {}, {})  # a stray hub: no record of the person's AFO
    assert not persons_afo_did(exe, None, ("GpuPreference=2;", 1), {}, record)  # not what it wrote
    assert persons_afo_did(exe, wrote, None, record, {})  # given back by it: the value goes with its record
    assert not persons_afo_did(exe, wrote, None, record, record)  # taken away by another: it still holds its record
    own = {exe.lower(): {"before": "AppStatus=0;", "wrote": "AppStatus=0;GpuPreference=1;"}}
    assert persons_afo_did(exe, ("AppStatus=0;GpuPreference=1;", 1), ("AppStatus=0;", 1), own, {})  # Windows' own back
    # the value gone whole: its GpuPreference given back all the same (AppStatus is Windows', not the guard's - ВО71)
    assert persons_afo_did(exe, ("AppStatus=0;GpuPreference=1;", 1), None, own, {})


def test_the_registry_guard_judges_only_the_gpu_preference():
    """ВО71: Windows writes fields of its own into «Графика» - `SwapEffectUpgradeEnable=1;` beside a GpuPreference
    AFO wrote (seen since 76cb06e), and `DirectXUserGlobalSettings`. The guard compared whole values: a field Windows
    added to a value the person's AFO wrote was a test's change, taken back, and the run failed. It judges the
    GpuPreference field alone, as AFO's own give-back does, and puts back only that field."""
    from tests.conftest import persons_afo_did

    exe = r"C:\Program Files (x86)\Steam\steamapps\common\wallpaper_engine\wallpaper64.exe"
    record = {exe.lower(): {"before": None, "wrote": "GpuPreference=1;"}}
    extended = ("GpuPreference=1;SwapEffectUpgradeEnable=1;", 1)
    assert persons_afo_did(exe, None, extended, {}, record)  # its AFO wrote it during the run, Windows added its own

    from tests.conftest import put_back, tests_did

    assert not tests_did(exe, ("GpuPreference=1;", 1), extended, record, record)  # written before the run
    assert persons_afo_did(exe, extended, ("SwapEffectUpgradeEnable=1;", 1), record, {})  # given back: Windows' stays
    windows = "DirectXUserGlobalSettings"
    assert not tests_did(windows, ("SwapEffectUpgradeEnable=1;", 1), ("SwapEffectUpgradeEnable=1;VRROptimizeEnable=0;",
                                                                       1), {}, {})  # fmt: skip
    assert not tests_did(r"C:\Games\game.exe", None, ("SwapEffectUpgradeEnable=1;", 1), {}, {})  # Windows' alone
    assert not tests_did(r"C:\Games\game.exe", ("AppStatus=0;", 1), None, {}, {})
    stray = r"C:\Games\game.exe"  # a stray hub wrote it: no record of the person's AFO
    assert tests_did(stray, None, ("GpuPreference=1;", 1), {}, {})
    assert tests_did(stray, ("GpuPreference=2;AppStatus=0;", 1), ("GpuPreference=1;AppStatus=1;", 1), {}, {})
    assert put_back(None, ("GpuPreference=1;", 1)) is None  # the value goes again
    assert put_back(("GpuPreference=2;AppStatus=0;", 1), ("GpuPreference=1;AppStatus=1;", 1)) == (
        "GpuPreference=2;AppStatus=1;", 1)  # only the field: Windows' AppStatus as it is now  # fmt: skip
    assert put_back(("GpuPreference=2;AppStatus=0;", 1), None) == ("GpuPreference=2;AppStatus=0;", 1)  # taken whole
    assert put_back(None, ("AppStatus=1;GpuPreference=2;", 1)) == ("AppStatus=1;", 1)
