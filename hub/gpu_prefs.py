"""The graphics card for models (stage 43, the user's word 2026-11-13): programs that draw on the graphics card go to
the integrated graphics through Windows' own «Графика» setting, so the card's video memory stays the models'.

- The setting: HKCU\\Software\\Microsoft\\DirectX\\UserGpuPreferences - a value per program's path, its data Windows'
  «Key=Value;» fields: `GpuPreference=1;` («Энергосбережение»: the integrated graphics), `=2;` («Высокая
  производительность»), beside fields of Windows' own (`AppStatus`, `SwapEffectUpgradeEnable`) that stay as they are.
  It holds from the program's next start. No administrator rights.
- What was there before AFO is kept in the hub's database (`gpu.moved`: path -> {before, wrote}); «Вернуть как было»
  gives back exactly that, and only AFO's own values - one the person changed since stays theirs. A program the person
  (or Windows) gave a choice is not AFO's to change.
- The adapters (DXGI, through ctypes): which one Windows gives a program on each choice - moving is worth it only when
  they are two. Each program's video memory on each adapter: Windows' «GPU Process Memory» counters (PDH), as the Task
  Manager shows it; their sum is more than the card holds (evicted memory, shared surfaces) - a difference is right.
  (2026-11-26, the user's card with nothing loaded: dwm 7,1 GB and NVIDIA's overlay 3,6 GB by them, 1,5 GB by the card.)
- Whose each program on the card is (the card's queue, found at 45.5): AFO's own - this hub and what it started, the
  llama-swap on its port and what that started -, or another's: another llama-swap's model is another program's. The
  card is looked at with one adapter too (a card of its own memory): moving needs two, seeing a game or another's model
  does not.
"""

from __future__ import annotations

import asyncio
import contextlib
import ctypes
import json
import logging
import os
import re
import time
from ctypes import wintypes
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .db import utc_now

log = logging.getLogger("hub.gpu_prefs")
POSSIBLE = os.name == "nt"  # Windows' «Графика»; a Mac's chip has one graphics and no such setting (M2.3)

KEY = r"Software\Microsoft\DirectX\UserGpuPreferences"
KEY_ENV = "LOCALCHAT_GPU_PREFS_KEY"  # the tests' own key: the person's setting is never touched by them
MOVED_SETTING = "gpu.moved"
POWER_SAVING, HIGH_PERFORMANCE = 1, 2
MICROSOFT = 0x1414  # the Basic Render Driver (software)


# --- the value ---


def _fields(data: str | None) -> list[tuple[str, str]]:
    out = []
    for part in (data or "").split(";"):
        if "=" in part:
            name, value = part.split("=", 1)
            out.append((name.strip(), value.strip()))
    return out


def preference(data: str | None) -> int | None:
    """The GpuPreference a value holds; None - none (Windows decides)."""
    found = next((v for k, v in _fields(data) if k == "GpuPreference"), None)
    return int(found) if found is not None and found.isdigit() else None


def with_preference(data: str | None, choice: int | None) -> str | None:
    """The value with GpuPreference set (None - taken out), Windows' fields as they were; None - nothing left."""
    fields = _fields(data)
    if choice is None:
        fields = [(k, v) for k, v in fields if k != "GpuPreference"]
    elif any(k == "GpuPreference" for k, _ in fields):
        fields = [(k, str(choice) if k == "GpuPreference" else v) for k, v in fields]
    else:
        fields.append(("GpuPreference", str(choice)))
    return "".join(f"{k}={v};" for k, v in fields) or None


class Registry:
    """The setting's key (HKCU; LOCALCHAT_GPU_PREFS_KEY in tests)."""

    def __init__(self) -> None:
        self.path = os.environ.get(KEY_ENV) or KEY

    def read(self, exe: str) -> str | None:
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.path) as key:
                return str(winreg.QueryValueEx(key, exe)[0])
        except OSError:
            return None

    def write(self, exe: str, data: str | None) -> None:
        """`data` None - the value removed (Windows decides again)."""
        import winreg

        if data is None:
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.path, 0, winreg.KEY_SET_VALUE) as key:
                    winreg.DeleteValue(key, exe)
            except FileNotFoundError:
                pass
            return
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, self.path) as key:
            winreg.SetValueEx(key, exe, 0, winreg.REG_SZ, data)

    def all(self) -> dict[str, str]:
        import winreg

        out: dict[str, str] = {}
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.path) as key:
                i = 0
                while True:
                    try:
                        name, value, _kind = winreg.EnumValue(key, i)
                    except OSError:
                        break
                    out[name] = str(value)
                    i += 1
        except OSError:
            pass
        return out


def load_moved(conn) -> dict[str, dict[str, Any]]:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (MOVED_SETTING,)).fetchone()
    return json.loads(row[0]) if row else {}


def _save_moved(conn, moved: dict[str, dict[str, Any]]) -> None:
    conn.execute(
        "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) ON CONFLICT (key) DO UPDATE SET"
        " value = excluded.value, updated_at = excluded.updated_at",
        (MOVED_SETTING, json.dumps(moved, ensure_ascii=False), utc_now()),
    )


def _forget(conn, exes: list[str]) -> None:
    """These programs' records gone, the others' kept."""
    moved = load_moved(conn)
    for exe in exes:
        moved.pop(exe, None)
    _save_moved(conn, moved)


class Prefs:
    """Programs moved to the integrated graphics and given back; one writer at a time.

    The record is written before the value and goes after it (the settings' audit, Н45): a hub stopped between the two
    leaves a record whose value is not AFO's - the next look drops it (`forget_changed`) -, never a value of AFO's
    nobody can give back."""

    def __init__(self, db, store: Registry | None = None):
        self._db = db
        self.store = store or Registry()
        self._lock = asyncio.Lock()

    async def move(self, exe: str, *, force: bool = False, **meta: Any) -> bool:
        """`exe` to the integrated graphics; False - a choice is there already (the person's, Windows', AFO's).
        `force` - the person's own «Перевести на встроенную» (the settings' audit, Н43): their newer word goes over a
        choice of «Высокая производительность»; the choice is kept as `before`, so «Вернуть как было» gives it back.
        `meta` is kept beside (its name, the video memory it held)."""
        async with self._lock:
            before = await asyncio.to_thread(self.store.read, exe)
            if preference(before) == POWER_SAVING or (preference(before) is not None and not force):
                return False
            wrote = with_preference(before, POWER_SAVING)

            def keep(conn) -> None:
                moved = load_moved(conn)
                moved[exe] = {"before": before, "wrote": wrote, **meta}
                _save_moved(conn, moved)

            await self._db.acall(keep)
            try:
                await asyncio.to_thread(self.store.write, exe, wrote)
            except OSError:  # not written: no record of it either
                await self._db.acall(lambda conn: _forget(conn, [exe]))
                raise
        log.info("to the integrated graphics: %s", exe)
        return True

    async def forget_changed(self) -> list[str]:
        """The records whose value is no longer AFO's «Энергосбережение» - the person chose otherwise in Windows since,
        or a hub was stopped before it wrote the value (Н45): dropped, the value left as it is. Which went."""
        async with self._lock:
            moved = await self._db.acall(load_moved)
            if not moved:
                return []
            values = {k.lower(): v for k, v in (await asyncio.to_thread(self.store.all)).items()}
            gone = [exe for exe in moved if preference(values.get(exe.lower())) != POWER_SAVING]
            if gone:
                await self._db.acall(lambda conn: _forget(conn, gone))
        if gone:
            log.info("no longer AFO's in Windows' «Графика», records dropped: %s", ", ".join(gone))
        return gone

    async def _back(self, exe: str, record: dict[str, Any]) -> bool:
        """One value as it was before AFO, when its GpuPreference is still AFO's «Энергосбережение» - the field, not
        the whole value: Windows may write a field of its own beside it since (the settings' audit, Н44), and that one
        stays; the GpuPreference that was there before comes back, or none. False - the person chose otherwise since:
        theirs, left as it is."""
        now = await asyncio.to_thread(self.store.read, exe)
        if now != record["wrote"] and preference(now) != POWER_SAVING:
            return False
        before = record.get("before")
        back = before if now == record["wrote"] else with_preference(now, preference(before))
        await asyncio.to_thread(self.store.write, exe, back)
        return True

    async def give_back_one(self, exe: str) -> bool:
        """One program back as it was before AFO - when the value is still AFO's; its record goes either way."""
        async with self._lock:
            moved = await self._db.acall(load_moved)
            name = next((e for e in moved if e.lower() == exe.lower()), None)
            if name is None:
                return False
            given = await self._back(name, moved[name])
            await self._db.acall(lambda conn: _forget(conn, [name]))
            return given

    async def give_back(self) -> dict[str, list[str]]:
        """«Вернуть как было»: each value AFO wrote, as it was before - when it is still AFO's; one the person changed
        since stays. {given_back, left}."""
        async with self._lock:
            moved = await self._db.acall(load_moved)
            back, left = [], []
            for exe, record in moved.items():
                (back if await self._back(exe, record) else left).append(exe)
                await self._db.acall(lambda conn, e=exe: _forget(conn, [e]))  # each after its value (Н45)
        log.info("given back to Windows' choice: %d; left as the person set them: %d", len(back), len(left))
        return {"given_back": back, "left": left}


# --- the adapters (DXGI) ---


class _LUID(ctypes.Structure):
    _fields_ = [("LowPart", wintypes.DWORD), ("HighPart", wintypes.LONG)]


class _Desc1(ctypes.Structure):
    _fields_ = [("Description", wintypes.WCHAR * 128), ("VendorId", wintypes.UINT), ("DeviceId", wintypes.UINT),
                ("SubSysId", wintypes.UINT), ("Revision", wintypes.UINT), ("DedicatedVideoMemory", ctypes.c_size_t),
                ("DedicatedSystemMemory", ctypes.c_size_t), ("SharedSystemMemory", ctypes.c_size_t),
                ("AdapterLuid", _LUID), ("Flags", wintypes.UINT)]  # fmt: skip


class _GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8)]  # fmt: skip


def _guid(text: str) -> _GUID:
    import uuid

    raw = uuid.UUID(text).bytes_le
    return _GUID.from_buffer_copy(raw)


IID_FACTORY6 = "c1b6694f-ff09-44a9-b03c-77900a0a1d17"
IID_ADAPTER1 = "29038f61-3839-4626-91fd-086879011a05"
_RELEASE, _ENUM_ADAPTERS1, _BY_PREFERENCE, _GET_DESC1, _ENUM_OUTPUTS = 2, 12, 29, 10, 7
DXGI_ERROR_NOT_FOUND = 0x887A0002


def _method(obj: ctypes.c_void_p, index: int, *argtypes):
    """A COM method by its place in the vtable; its HRESULT as a number (DXGI_ERROR_NOT_FOUND ends a listing)."""
    vtable = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    return ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *argtypes)(vtable[index])


def _release(obj: ctypes.c_void_p) -> None:
    if obj:
        vtable = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtable[_RELEASE])(obj)


def luid_text(luid: _LUID) -> str:
    """As Windows' counters name it: 0x<high>_0x<low>, eight hex digits each."""
    return f"0x{luid.HighPart & 0xFFFFFFFF:08x}_0x{luid.LowPart:08x}"


def _outputs(adapter: ctypes.c_void_p) -> int:
    """How many screens hang on the adapter (its outputs)."""
    enum = _method(adapter, _ENUM_OUTPUTS, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p))
    count = 0
    while True:
        output = ctypes.c_void_p()
        if enum(adapter, count, ctypes.byref(output)) or not output:
            return count
        _release(output)
        count += 1


def _describe(adapter: ctypes.c_void_p) -> dict[str, Any]:
    desc = _Desc1()
    _method(adapter, _GET_DESC1, ctypes.POINTER(_Desc1))(adapter, ctypes.byref(desc))
    return {"name": desc.Description, "vendor": desc.VendorId, "luid": luid_text(desc.AdapterLuid),
            "dedicated_mib": desc.DedicatedVideoMemory // 2**20, "software": bool(desc.Flags & 2),
            "outputs": _outputs(adapter)}  # fmt: skip


def _factory() -> ctypes.c_void_p:
    factory = ctypes.c_void_p()
    iid = _guid(IID_FACTORY6)
    ctypes.windll.dxgi.CreateDXGIFactory1(ctypes.byref(iid), ctypes.byref(factory))
    if not factory:
        raise OSError("DXGI 1.6 is not there (Windows 10 1803 and later have it)")
    return factory


def adapters() -> list[dict[str, Any]]:
    """Each graphics adapter, in DXGI's order (Direct3D's adapter 0 first): name, vendor (PCI id), luid (as the
    counters name it), dedicated_mib, software, outputs (the screens on it)."""
    factory = _factory()
    out = []
    try:
        enum = _method(factory, _ENUM_ADAPTERS1, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p))
        i = 0
        while True:
            adapter = ctypes.c_void_p()
            if enum(factory, i, ctypes.byref(adapter)) or not adapter:
                break
            try:
                out.append(_describe(adapter))
            finally:
                _release(adapter)
            i += 1
    finally:
        _release(factory)
    return out


def _by_preference(factory: ctypes.c_void_p, which: int) -> dict[str, Any]:
    adapter = ctypes.c_void_p()
    iid = _guid(IID_ADAPTER1)
    call = _method(factory, _BY_PREFERENCE, wintypes.UINT, wintypes.UINT, ctypes.POINTER(_GUID),
                   ctypes.POINTER(ctypes.c_void_p))  # fmt: skip
    call(factory, 0, which, ctypes.byref(iid), ctypes.byref(adapter))
    try:
        return _describe(adapter)
    finally:
        _release(adapter)


def choice() -> dict[str, Any]:
    """The adapter Windows gives a program on «Энергосбережение» and on «Высокая производительность»; `two` - they
    differ (an integrated graphics beside a card: moving programs is worth it)."""
    factory = _factory()
    try:
        low = _by_preference(factory, 1)  # DXGI_GPU_PREFERENCE_MINIMUM_POWER
        high = _by_preference(factory, 2)  # DXGI_GPU_PREFERENCE_HIGH_PERFORMANCE
    finally:
        _release(factory)
    return {"power_saving": low, "high_performance": high, "two": low["luid"] != high["luid"]}


# --- each program's video memory (PDH) ---


class _Value(ctypes.Structure):
    _fields_ = [("CStatus", wintypes.DWORD), ("value", ctypes.c_double)]  # the union, read as a double


class _Item(ctypes.Structure):
    _fields_ = [("szName", wintypes.LPWSTR), ("FmtValue", _Value)]


PDH_FMT_DOUBLE = 0x00000200
PDH_MORE_DATA = 0x800007D2
_INSTANCE = re.compile(r"pid_(\d+)_luid_(0x[0-9a-fA-F]{8}_0x[0-9a-fA-F]{8})")


def _counter(path: str, wait_s: float = 0.0) -> list[tuple[str, float]]:
    """Each instance of a wildcard counter, as (its name, its value); a rate (a percentage) is measured over `wait_s`
    between two looks. [] - Windows has no such counter."""
    import time

    pdh = ctypes.windll.pdh
    query, handle = ctypes.c_void_p(), ctypes.c_void_p()
    if pdh.PdhOpenQueryW(None, None, ctypes.byref(query)):
        return []
    try:
        if pdh.PdhAddEnglishCounterW(query, path, None, ctypes.byref(handle)) or pdh.PdhCollectQueryData(query):
            return []
        if wait_s:
            time.sleep(wait_s)
            pdh.PdhCollectQueryData(query)
        size, count = wintypes.DWORD(0), wintypes.DWORD(0)
        status = pdh.PdhGetFormattedCounterArrayW(handle, PDH_FMT_DOUBLE, ctypes.byref(size), ctypes.byref(count),
                                                  None) & 0xFFFFFFFF  # fmt: skip
        if status != PDH_MORE_DATA or not size.value:
            return []
        buffer = (ctypes.c_byte * size.value)()
        if pdh.PdhGetFormattedCounterArrayW(handle, PDH_FMT_DOUBLE, ctypes.byref(size), ctypes.byref(count), buffer):
            return []
        items = ctypes.cast(buffer, ctypes.POINTER(_Item))
        return [(items[i].szName or "", items[i].FmtValue.value) for i in range(count.value)
                if items[i].FmtValue.CStatus in (0, 1)]  # PDH_CSTATUS_VALID_DATA, NEW_DATA  # fmt: skip
    finally:
        pdh.PdhCloseQuery(query)


def process_memory(counter: str = r"\GPU Process Memory(*)\Dedicated Usage") -> dict[tuple[int, str], float]:
    """(pid, luid) -> MiB of the adapter's own memory the program holds, as Windows counts it; {} - no counters."""
    out: dict[tuple[int, str], float] = {}
    for name, value in _counter(counter):
        found = _INSTANCE.search(name)
        if found:
            key = (int(found.group(1)), found.group(2).lower())
            out[key] = out.get(key, 0.0) + value / 2**20
    return out


def busy_3d(luids: set[str], wait_s: float = 1.0) -> dict[int, float]:
    """pid -> how busy its drawing (the 3D engines) keeps these adapters, % over `wait_s`."""
    out: dict[int, float] = {}
    for name, value in _counter(r"\GPU Engine(*)\Utilization Percentage", wait_s):
        found = _INSTANCE.search(name)
        if found and found.group(2).lower() in luids and name.lower().endswith("engtype_3d"):
            pid = int(found.group(1))
            out[pid] = out.get(pid, 0.0) + value
    return out


# --- which programs go (43.6) ---

BUSY_3D = 15.0  # % of the card's drawing over a second: a game, or another program drawing 3D, now
CHECK_S = 30.0
# a program drawing at BUSY_3D this many looks in a row is remembered as a game - a minute or more at CHECK_S, not one
# second's measure («Стабилизация», portion 11: Telegram, remembered so, held an install's trial whenever it was open)
GAME_LOOKS = 3
ON_SETTING, CHOICES_SETTING, GAMES_SETTING = "gpu.on", "gpu.choices", "gpu.games"
# AFO's engines of its tools folder by their files' names, wherever they lie (a stand's, another copy's): they need the
# card and are never a game («Стабилизация», portion 11: «Улучшить ролик»'s sd-cli went to the integrated graphics,
# Real-ESRGAN, RIFE, audio.cpp were remembered as games)
TOOL_ENGINES = frozenset({"sd-cli.exe", "audiocpp_cli.exe", "realesrgan-ncnn-vulkan.exe", "rife-ncnn-vulkan.exe"})
# programs that need the graphics card: NVENC, CUDA, 3D work; AFO's own engines
NEEDS_CARD = frozenset({"obs64.exe", "obs32.exe", "blender.exe", "resolve.exe", "afterfx.exe",
                        "adobe premiere pro.exe", "unity.exe", "unrealeditor.exe", "ue4editor.exe", "houdini.exe",
                        "houdinifx.exe", "maya.exe", "3dsmax.exe", "llama-server.exe", "llama-swap.exe",
                        "llama-bench.exe", "sd-server.exe", "sd.exe", "strata.exe", "ollama.exe",
                        "ollama app.exe", "lm studio.exe"}) | TOOL_ENGINES  # fmt: skip
NOT_GAMES = frozenset({"wallpaper32.exe", "wallpaper64.exe", "steamwebhelper.exe"})  # Steam's own software
NEVER = frozenset({"code.exe", "code - insiders.exe", "claude.exe"})  # VS Code and Claude: the user's word, 2026-11-13
# a folder on its path says «game» (the stores', «Games», a game's own build - «GameDevelop»), or Unreal's build
GAME_PATH = re.compile(r"(?i)\\[^\\]*game[^\\]*\\|\\binaries\\win64\\|-shipping\.exe$")
ENGINE_FILES = ("UnityPlayer.dll", "GameAssembly.dll")  # a Unity game beside its program
# 48.9б3: what never counts as a game on the card for the quiet of AFO's background work - its own engines (their
# drawing is AFO's work) and Windows' compositor
OWN_ENGINES = TOOL_ENGINES | {"llama-server.exe", "llama-bench.exe", "llama-swap.exe", "sd-server.exe", "sd.exe"}
COMPOSITOR = "dwm.exe"
CARD_MIB = 2048  # an adapter with this much memory of its own is a graphics card: looked at alone too (after 45.5)
LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")
# another program's model on the card (after 45.5, the user's word «Ждать, как игру»): a program that works on the card
# - an engine of models, a tool of CUDA -, not AFO's own, holding this much: AFO's background work waits for it
OTHER_GIB = 2.0
WORKS_ON_CARD = NEEDS_CARD | OWN_ENGINES | {"koboldcpp.exe", "ollama_llama_server.exe", "llama-cli.exe"}


def why_kept(program: dict[str, Any], facts: dict[str, Any]) -> str | None:
    """Why a program on the card stays there: "never" (AFO never touches it), "person" (they chose the card),
    "windows" (Windows' own parts, packaged apps - the setting goes by their package), "tool" (it needs the card),
    "game", "chosen" (the person or Windows gave it a choice already); None - it goes to the integrated graphics. The
    person's choice comes first, after "never"."""
    exe = program["exe"]
    low, name = exe.lower(), (program.get("name") or exe.rsplit("\\", 1)[-1]).lower()
    if name in NEVER:
        return "never"
    choice = facts["choices"].get(low)
    if choice == "card":
        return "person"
    if choice == "integrated":
        return None
    if low.startswith(facts["windows"]) or "\\windowsapps\\" in low:
        return "windows"
    if (name in NEEDS_CARD or name.startswith(("python", "godot")) or "\\nvidia corporation\\" in low
            or any(low.startswith(own) for own in facts["own"])):  # fmt: skip
        return "tool"
    if name in NOT_GAMES:
        return None
    if known_game(program, facts) or program.get("busy_3d", 0.0) >= BUSY_3D:
        return "game"
    if preference(facts["values"].get(low)) is not None and low not in facts["moved"]:
        return "chosen"
    return None


def known_game(program: dict[str, Any], facts: dict[str, Any]) -> bool:
    """A game by what is known of it, not by its drawing now: Windows' list or 43.6's remembering, a store's folder, a
    folder that says «game», Unreal's build, Windows' AppStatus, Unity's player beside it."""
    exe = program["exe"]
    low = exe.lower()
    return bool(low in facts["games"] or any(low.startswith(f) for f in facts["game_folders"]) or GAME_PATH.search(low)
                or "appstatus" in (facts.get("values", {}).get(low) or "").lower()
                or any(os.path.isfile(os.path.join(os.path.dirname(exe), f)) for f in ENGINE_FILES))  # fmt: skip


def playing(program: dict[str, Any], facts: dict[str, Any]) -> bool:
    """A game on the card for the quiet of AFO's background work (48.9б3): one Windows' Game Bar knows or 43.6
    remembers drawing - in its menu or paused it is still one, and comes back any moment -, or any program drawing 3D
    at BUSY_3D now. Not a launcher whose folder only says «Games» (Epic's, Riot's, Rockstar's: they draw nothing);
    never AFO's own programs nor Windows' compositor. Whether 43.6 keeps a program on the card is `why_kept`'s."""
    exe = program["exe"]
    low, name = exe.lower(), (program.get("name") or exe.rsplit("\\", 1)[-1]).lower()
    if name == COMPOSITOR or name in OWN_ENGINES or any(low.startswith(own) for own in facts.get("afo", [])):
        return False
    return program.get("busy_3d", 0.0) >= BUSY_3D or low in facts["games"]


def ours(exe: str, facts: dict[str, Any]) -> bool:
    """AFO's own program wherever it lies (portion 11): one of its engines by its file's name, or one in its own
    folders - Python's, its engines', its tools'."""
    low = exe.lower()
    return low.rsplit("\\", 1)[-1] in OWN_ENGINES or any(low.startswith(own) for own in facts.get("own") or [])


def shown_name(program: dict[str, Any]) -> str:
    """A program's name as the window says it: its file's, without «.exe»."""
    name = program.get("name") or str(program.get("exe") or "").rsplit("\\", 1)[-1]
    return name[:-4] if name.lower().endswith(".exe") else name


def on_card(state: dict[str, Any], used_mib: float | None, reserve_gib: float) -> dict[str, Any] | None:
    """What keeps AFO's background work off the card (48.9б3; after 45.5), from the watcher's state: a game -
    {"kind": "game", "name"} -, a program that is no known game drawing at BUSY_3D now - {"kind": "drawing", "name"}
    (portion 11: Telegram was «игра») -, or another program's model - {"kind": "program", "name", "gib"}: a program that
    works on the card (WORKS_ON_CARD, Python) and is not AFO's own, holding OTHER_GIB or more by Windows' counter. The
    card says so too (`used_mib`, the status monitor's look; None - not known): all it holds less AFO's own is more
    than the desktop's share (`reserve_gib`) by OTHER_GIB - the counters say more than the card holds. None - nothing
    of theirs. A state without «game» in its rows (written before it) has games."""
    programs = [p for p in state.get("programs") or [] if p.get("where") != "moved"]
    playing = [p for p in programs if p.get("playing")]
    if playing:
        top = next((p for p in playing if p.get("game", True)), playing[0])  # a known game first
        return {"kind": "game" if top.get("game", True) else "drawing", "name": shown_name(top)}
    named = {id(p): shown_name(p).lower() for p in programs}
    others = [p for p in programs if (p.get("other_mib") or 0.0) >= OTHER_GIB * 1024 and (
        named[id(p)] + ".exe" in WORKS_ON_CARD or named[id(p)].startswith("python"))]  # fmt: skip
    if not others:
        return None
    afo = sum(p.get("afo_mib") or 0.0 for p in programs)
    if used_mib is not None and used_mib - afo < (reserve_gib + OTHER_GIB) * 1024:
        return None
    top = max(others, key=lambda p: p["other_mib"])
    return {"kind": "program", "name": shown_name(top), "gib": round(top["other_mib"] / 1024, 1)}


def windows_games() -> set[str]:
    """The games Windows itself knows (Game Bar's list, GameConfigStore), their files lowercased."""
    import winreg

    out: set[str] = set()
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"System\GameConfigStore\Children") as children:
            i = 0
            while True:
                try:
                    child = winreg.EnumKey(children, i)
                except OSError:
                    break
                i += 1
                try:
                    with winreg.OpenKey(children, child) as key:
                        out.add(str(winreg.QueryValueEx(key, "MatchedExeFullPath")[0]).lower())
                except OSError:
                    continue
    except OSError:
        pass
    return out


def store_folders() -> list[str]:
    """The game stores' folders (lowercased, ending in \\): Steam's libraries, Epic's games, GOG's."""
    from . import programs

    folders: list[str] = []
    root = programs.steam_root()
    if root:
        libraries = [root]
        listed = programs.vdf(programs._read(Path(root) / "steamapps" / "libraryfolders.vdf")).get("libraryfolders")
        for entry in listed.values() if isinstance(listed, dict) else []:
            if isinstance(entry, dict) and isinstance(entry.get("path"), str):
                libraries.append(entry["path"])
        folders += [os.path.join(os.path.normpath(lib), "steamapps", "common") for lib in libraries]
    manifests = Path(os.environ.get("PROGRAMDATA") or r"C:\ProgramData") / "Epic" / "EpicGamesLauncher" / "Data"
    for item in (manifests / "Manifests").glob("*.item") if (manifests / "Manifests").is_dir() else []:
        try:
            place = json.loads(item.read_text(encoding="utf-8")).get("InstallLocation")
        except OSError, ValueError:
            continue
        if isinstance(place, str) and place:
            folders.append(os.path.normpath(place))
    folders += _gog_folders()
    return list(dict.fromkeys(os.path.normpath(f).lower().rstrip("\\") + "\\" for f in folders if f))


def _gog_folders() -> list[str]:
    import winreg

    out = []
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\GOG.com\Games") as games:
            i = 0
            while True:
                try:
                    child = winreg.EnumKey(games, i)
                except OSError:
                    break
                i += 1
                try:
                    with winreg.OpenKey(games, child) as key:
                        out.append(os.path.normpath(str(winreg.QueryValueEx(key, "path")[0])))
                except OSError:
                    continue
    except OSError:
        pass
    return out


def machine_facts() -> dict[str, Any]:
    """What does not change between looks: the games Windows and the stores know, Windows' folder, AFO's own."""
    import sys

    from common.paths import app_home, engines_home

    # its tools folder too (portion 11): ffmpeg, the engines of «Улучшить ролик» and of sound
    own = {os.path.dirname(sys.executable), str(engines_home()), str(app_home() / "tools")}
    # AFO's own programs, for the quiet (48.9б3): a venv's python runs as its base interpreter - that folder too
    afo = own | {os.path.dirname(getattr(sys, "_base_executable", "") or sys.executable)}
    return {"games": windows_games(), "game_folders": store_folders(),
            "windows": (os.environ.get("SYSTEMROOT") or r"C:\Windows").lower().rstrip("\\") + "\\",
            "own": [o.lower().rstrip("\\") + "\\" for o in own if o],
            "afo": [o.lower().rstrip("\\") + "\\" for o in afo if o]}  # fmt: skip


def own_pids(url: str | None = None) -> set[int]:
    """AFO's own processes now (the card's queue, after 45.5): this hub and all it started (its engines, a trial's
    llama-server), and the llama-swap that listens on `url`'s port here - the one AFO's local models go through, the
    person's own one too - with all it started (llama-server, sd-server, Strata). Another llama-swap's models are
    another program's."""
    import psutil

    from .processes import listener

    roots = [os.getpid()]
    parts = urlsplit(url or "")
    if (parts.hostname or "") in LOCAL_HOSTS and (found := listener(parts.port or 8080)):
        roots.append(found["pid"])
    own: set[int] = set()
    for pid in roots:
        with contextlib.suppress(psutil.Error, OSError):
            own |= {pid, *(child.pid for child in psutil.Process(pid).children(recursive=True))}
    return own


def look_now(luids: set[str]) -> list[dict[str, Any]]:
    """The programs holding these adapters' memory now (Windows' counters): exe, name, pids, MiB (`pid_mib` - each
    pid's), how busy their 3D keeps the card. A program Windows does not let us look at (its own services) is left
    out."""
    import psutil

    memory = process_memory()
    drawing = busy_3d(luids)
    out: dict[str, dict[str, Any]] = {}
    for (pid, luid), mib in memory.items():
        if luid not in luids or mib <= 0:
            continue
        try:
            process = psutil.Process(pid)
            exe, name = process.exe(), process.name()
        except psutil.Error, OSError:
            continue
        if not exe:
            continue
        entry = out.setdefault(exe.lower(), {"exe": exe, "name": name, "pids": [], "mib": 0.0, "busy_3d": 0.0,
                                             "pid_mib": {}})  # fmt: skip
        entry["pids"].append(pid)
        entry["mib"] += mib
        entry["pid_mib"][pid] = entry["pid_mib"].get(pid, 0.0) + mib
        entry["busy_3d"] = max(entry["busy_3d"], drawing.get(pid, 0.0))
    return list(out.values())


def _get(conn, key: str, default: Any) -> Any:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return json.loads(row[0]) if row else default


def _put(conn, key: str, value: Any) -> None:
    conn.execute(
        "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) ON CONFLICT (key) DO UPDATE SET"
        " value = excluded.value, updated_at = excluded.updated_at",
        (key, json.dumps(value, ensure_ascii=False), utc_now()),
    )


class Watcher:
    """«Видеокарта — моделям» (43.6, the user's word): while it is on and there are two adapters, every CHECK_S the
    programs on the card that go are moved to the integrated graphics - it holds from their next start; they stay
    there after «Выход» too, and only «Вернуть как было» gives them back. The state says what each program is."""

    def __init__(self, db, bus, prefs: Prefs, *, interval_s: float = CHECK_S, look=None, facts=None, choice=None,
                 adapters=None, own=None):  # fmt: skip
        self._db = db
        self._bus = bus
        self.prefs = prefs
        self._interval = interval_s
        self._look = look or look_now
        self._facts = facts or machine_facts
        self._choice = choice or globals()["choice"]
        self._adapters = adapters or globals()["adapters"]
        self._own = own or own_pids  # AFO's own processes (after 45.5); the server's knows its llama-swap's port
        self._task: asyncio.Task | None = None
        self._lock = asyncio.Lock()
        self.state: dict[str, Any] = {"available": False, "possible": POSSIBLE, "on": True, "integrated": "",
                                      "card": "", "programs": [], "freed_mib": 0.0}  # fmt: skip
        self.looked = 0.0  # when the state's programs were looked at: time.monotonic just before the look
        self.finished = 0.0  # when the last look ended (`fresh`)
        self._drawing: dict[str, int] = {}  # a program drawing at BUSY_3D -> looks in a row (portion 11)

    def start(self) -> None:
        if self._interval > 0 and os.name == "nt":
            self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._task

    async def _run(self) -> None:
        while True:
            try:
                await self.check()
            except Exception:
                log.exception("the look at the graphics card failed")
            await asyncio.sleep(self._interval)

    async def check(self) -> dict[str, Any]:
        """One look: the programs on the card, each moved or kept (and why), and how much of what it holds is AFO's
        own (`afo_mib`) and another's (`other_mib`); the state published when it changed. With one adapter - a card
        of its own memory - it is looked at too, nothing moved (after 45.5). Where it is not possible (a Mac, M2.3) -
        nothing is looked at."""
        if not POSSIBLE:
            return dict(self.state)
        async with self._lock:
            return await self._check()

    async def fresh(self, age_s: float = CHECK_S) -> dict[str, Any]:
        """The state for the window's sheet (beside the settings' audit, Н8): a look that ended in the last `age_s`
        as it is - one going on is waited for -, else a new one. Each opening of the sheet ran a whole look of a second
        or more; the watcher looks every CHECK_S anyway, and says each change."""
        asked = time.monotonic()
        async with self._lock:
            if self.finished and self.finished >= asked - age_s:
                return self.state
            return await self._check()

    async def _check(self) -> dict[str, Any]:
        """`check`'s look, the watcher's lock held by the caller: the switch, the choices and «Вернуть как было»
        change what a look reads, so each of them takes the lock and looks inside it (the settings' audit, Н8: a look
        read «включено» before its look of a second and the moved ones after it - «Вернуть» in between was undone by
        it). asyncio's lock is not re-entrant: no caller of this one takes it again. Where it is not possible (a Mac,
        M2.3) - nothing is looked at, whoever asks (the sheet's `fresh`, the switch, the choices)."""
        if not POSSIBLE:
            return dict(self.state)
        try:
            found = await asyncio.to_thread(self._choice)
        except OSError as exc:
            log.info("no adapters' choice: %s", exc)
            found = {"two": False, "power_saving": {}, "high_performance": {}}
        on = await self._db.acall(lambda conn: _get(conn, ON_SETTING, True))
        high = found.get("high_performance") or {}
        listed = await asyncio.to_thread(self._adapters)
        luids = {a["luid"] for a in listed
                 if a.get("vendor") == high.get("vendor") and a["luid"] != (found.get("power_saving") or {}).get(
                     "luid")} | ({high["luid"]} if high.get("luid") else set())  # fmt: skip
        card = found.get("two") or any(a.get("luid") == high.get("luid") and not a.get("software")
                                       and (a.get("dedicated_mib") or 0) >= CARD_MIB for a in listed)  # fmt: skip
        began = time.monotonic()  # what runs from now on may be missing from the look
        seen = await asyncio.to_thread(self._look, luids) if card and luids else []
        own = await asyncio.to_thread(self._own) if seen else set()  # after the look: what it saw is in it
        facts = await asyncio.to_thread(self._facts)
        await self.prefs.forget_changed()  # a record whose value is not AFO's: neither moved nor freed (Н45)
        choices = await self._db.acall(lambda conn: _get(conn, CHOICES_SETTING, {}))
        games = set(await self._db.acall(lambda conn: _get(conn, GAMES_SETTING, [])))
        moved = await self._db.acall(load_moved)
        values = {k.lower(): v for k, v in (await asyncio.to_thread(self.prefs.store.all)).items()}
        facts = {**facts, "choices": choices, "values": values, "moved": {m.lower() for m in moved},
                 "games": facts["games"] | games}  # fmt: skip
        for exe in [e for e in moved if ours(e, facts)]:  # moved before AFO knew it as its own (portion 11)
            await self.prefs.give_back_one(exe)
            facts["moved"].discard(exe.lower())
            log.info("AFO's own program back on the graphics card: %s", exe)
        moved_now = []
        rows: dict[str, dict[str, Any]] = {}
        drawn: dict[str, int] = {}
        for program in seen:
            low = program["exe"].lower()
            why = why_kept(program, facts)
            if program.get("busy_3d", 0.0) >= BUSY_3D:
                drawn[low] = self._drawing.get(low, 0) + 1
            if why == "game" and drawn.get(low, 0) >= GAME_LOOKS and low not in games:
                games.add(low)  # remembered: a game in its menu is still a game
                facts["games"].add(low)  # and known as one from this look
                remembered = sorted(games)
                await self._db.acall(lambda conn, g=remembered: _put(conn, GAMES_SETTING, g))
            goes = why is None and low not in facts["moved"] and on and found.get("two")
            if goes and await self.prefs.move(program["exe"], name=program["name"],
                                              held_mib=round(program["mib"], 1)):  # fmt: skip
                moved_now.append(program)
                facts["moved"].add(low)
            elif goes:  # a choice is there (the person's «integrated» over one): never «card» with the switch on
                why = "chosen"
            where = "waits" if low in facts["moved"] else "kept" if why else "card"
            each = program.get("pid_mib") or {pid: program["mib"] / len(program["pids"]) for pid in program["pids"]}
            afo = sum(mib for pid, mib in each.items() if pid in own)
            rows[low] = {"exe": program["exe"], "name": program["name"], "mib": round(program["mib"], 1),
                         "where": where, "why": why or "", "playing": playing(program, facts),
                         "game": known_game(program, facts),  # or drawing now only (portion 11)
                         "afo_mib": round(afo, 1), "other_mib": round(program["mib"] - afo, 1)}  # fmt: skip
        self._drawing = drawn  # one that did not draw at this look begins its count again
        moved = await self._db.acall(load_moved)
        freed = 0.0
        for exe, record in moved.items():
            if exe.lower() not in rows:
                rows[exe.lower()] = {"exe": exe, "name": record.get("name") or exe.rsplit("\\", 1)[-1],
                                     "mib": record.get("held_mib") or 0.0, "where": "moved", "why": "",
                                     "playing": False, "afo_mib": 0.0, "other_mib": 0.0}  # fmt: skip
                freed += record.get("held_mib") or 0.0
        state = {"available": bool(found.get("two")), "possible": True, "on": bool(on),
                 "integrated": (found.get("power_saving") or {}).get("name", ""), "card": high.get("name", ""),
                 "programs": sorted(rows.values(), key=lambda r: (r["where"] != "waits", -r["mib"])),
                 "freed_mib": round(freed, 1)}  # fmt: skip
        changed = state != self.state
        self.looked, self.state = began, state  # together, no `await` between: the card reads the two at once
        self.finished = time.monotonic()
        if moved_now:  # each waits for its restart: the window says so
            said = [{"exe": p["exe"], "name": p["name"], "mib": round(p["mib"], 1)} for p in moved_now]
            await self._bus.publish("gpu.moved", {"programs": said})
        if changed:
            await self._bus.publish("gpu.prefs", {"state": state}, persist=False)
        return state

    async def set_on(self, on: bool) -> dict[str, Any]:
        """The switch: off moves nothing more and gives nothing back («Вернуть как было» does). After a look going on
        (Н8): one that read «включено» before would move programs past the switch. Where it is not possible (a Mac,
        M2.3) - nothing kept, the state as it is."""
        if not POSSIBLE:
            return dict(self.state)
        async with self._lock:
            await self._db.acall(lambda conn: _put(conn, ON_SETTING, bool(on)))
            return await self._check()

    async def choose(self, exe: str, where: str) -> dict[str, Any]:
        """The person's choice for a program: "card" (a moved one comes back at once), "integrated" (moved now, even
        a game, over a choice Windows has for it - Н43), "" (AFO decides again). Where it is not possible (a Mac,
        M2.3) - nothing kept or moved: «integrated» reached Windows' registry there, the hub's 500."""
        if not POSSIBLE:
            return dict(self.state)
        low = exe.lower()

        def keep(conn) -> None:
            choices = _get(conn, CHOICES_SETTING, {})
            if where:
                choices[low] = where
            else:
                choices.pop(low, None)
            _put(conn, CHOICES_SETTING, choices)

        async with self._lock:  # after a look going on (Н8)
            await self._db.acall(keep)
            if where == "card":
                await self.prefs.give_back_one(exe)
            elif where == "integrated" and exe.rsplit("\\", 1)[-1].lower() not in NEVER:  # never VS Code, Claude
                await self.prefs.move(exe, force=True, name=exe.rsplit("\\", 1)[-1])
            return await self._check()

    async def give_back(self) -> dict[str, Any]:
        """«Вернуть как было»: every value AFO wrote back as it was, and the switch off (or they would go again).
        After a look going on (Н8): one that read «включено» before moved every program again. Where it is not
        possible (a Mac, M2.3) - nothing was moved, nothing is given back or kept."""
        if not POSSIBLE:
            return {"given_back": [], "left": [], "state": dict(self.state)}
        async with self._lock:
            await self._db.acall(lambda conn: _put(conn, ON_SETTING, False))
            back = await self.prefs.give_back()
            return {**back, "state": await self._check()}
