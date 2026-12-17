"""What the machine is doing for the models: the GPU, memory, and which local model llama-swap has loaded.

The hub samples this every couple of seconds and publishes `system.status` (not stored) when it changes, so
every client shows the same picture without polling (D31). Probes are best effort: a missing NVIDIA driver
or a stopped llama-swap gives `null` / `reachable: false`, never an error.

- GPU: NVML through ctypes (nvml.dll ships with the NVIDIA driver), no extra package and no nvidia-smi process; on a
  Mac (M2.1) the chip's graphics - Metal's limit and IOKit's statistics (common/mac_hardware.py), `unified`: its
  memory is the RAM's
- memory: GlobalMemoryStatusEx - physical RAM and the commit charge against the commit limit (RAM + page
  file), which is what large MoE models run into (ARCHITECTURE.md, section 2); on a Mac the RAM and the swap - it has
  no commit limit, its swap grows by itself
- llama-swap: GET /running; when it does not answer (or what answers is not llama-swap's /running) and another
  program holds its port here, that program (`taken_by`), and once the program lets the port go, the hub starts
  llama-swap (23.4)
- power (63.4е): a laptop's battery through psutil - whether it runs on it now, and its charge; a computer without
  one has no such word in its status
"""

from __future__ import annotations

import asyncio
import ctypes
import logging
import os
import sys
import time
from collections.abc import Awaitable, Callable
from typing import Any

import httpx
import psutil

from common import mac_hardware

from . import autostart, cancelling

log = logging.getLogger("hub.status")

MIB = 1024 * 1024
GIB = 1024 * MIB
DEFAULT_INTERVAL_S = 2.0


class _NvmlMemory(ctypes.Structure):
    _fields_ = [("total", ctypes.c_ulonglong), ("free", ctypes.c_ulonglong), ("used", ctypes.c_ulonglong)]


class _NvmlMemoryV2(ctypes.Structure):
    """v2 counts the driver's reserved memory apart: `used` is then what nvidia-smi calls used."""

    _fields_ = [("version", ctypes.c_uint), ("total", ctypes.c_ulonglong), ("reserved", ctypes.c_ulonglong),
                ("free", ctypes.c_ulonglong), ("used", ctypes.c_ulonglong)]  # fmt: skip


NVML_MEMORY_V2 = ctypes.sizeof(_NvmlMemoryV2) | (2 << 24)  # NVML_STRUCT_VERSION(Memory, 2)


class _NvmlUtilization(ctypes.Structure):
    _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]


class GpuProbe:
    """The first NVIDIA GPU through NVML - on a Mac the chip's graphics (M2.1). `sample()` is None when there is no
    driver or no GPU."""

    _metal: dict[str, Any] | None = None  # a Mac's: Metal's device - its name and the memory it lets the graphics hold

    def __init__(self) -> None:
        self._nvml: Any = None
        self._handle = ctypes.c_void_p()
        self.name = ""
        if sys.platform == "darwin":
            device = mac_hardware.metal_device() if mac_hardware.here() else None
            if device and device["unified"] and device["limit"]:
                self._metal, self.name = device, device["name"]
            return
        try:
            nvml = ctypes.CDLL("nvml.dll" if os.name == "nt" else "libnvidia-ml.so.1")
            if nvml.nvmlInit_v2() != 0:
                return
            if nvml.nvmlDeviceGetHandleByIndex_v2(ctypes.c_uint(0), ctypes.byref(self._handle)) != 0:
                return
            name = ctypes.create_string_buffer(96)
            if nvml.nvmlDeviceGetName(self._handle, name, ctypes.c_uint(96)) == 0:
                self.name = name.value.decode("utf-8", "replace")
            self._nvml = nvml
        except OSError as exc:
            log.info("no NVML (%s); GPU status is not shown", exc)

    def _memory(self) -> _NvmlMemory | _NvmlMemoryV2 | None:
        """VRAM as nvidia-smi shows it (v2: without the driver's reserve); v1 on a driver without v2."""
        memory = _NvmlMemoryV2(version=NVML_MEMORY_V2)
        try:
            if self._nvml.nvmlDeviceGetMemoryInfo_v2(self._handle, ctypes.byref(memory)) == 0:
                return memory
        except AttributeError:
            pass
        older = _NvmlMemory()
        return older if self._nvml.nvmlDeviceGetMemoryInfo(self._handle, ctypes.byref(older)) == 0 else None

    def sample(self) -> dict[str, Any] | None:
        if self._metal is not None:
            return self._mac_sample(self._metal)
        if self._nvml is None:
            return None
        memory = self._memory()
        if memory is None:
            return None
        utilization = _NvmlUtilization()
        util_ok = self._nvml.nvmlDeviceGetUtilizationRates(self._handle, ctypes.byref(utilization)) == 0
        temperature = ctypes.c_uint()
        temp_ok = self._nvml.nvmlDeviceGetTemperature(self._handle, ctypes.c_int(0), ctypes.byref(temperature)) == 0
        return {
            "name": self.name,
            "vram_used_mib": memory.used // MIB,
            "vram_total_mib": memory.total // MIB,
            "util_pct": utilization.gpu if util_ok else None,
            "temp_c": temperature.value if temp_ok else None,
        }

    def _mac_sample(self, device: dict[str, Any]) -> dict[str, Any] | None:
        """The chip's graphics now: the memory it holds (IOKit), all Metal lets it hold, how busy it is; no
        temperature (a Mac says it to root alone). None - its accelerator says nothing (a virtual Mac)."""
        stats = mac_hardware.gpu_statistics()
        if stats is None:
            return None
        return {"name": self.name, "vram_used_mib": stats["in_use"] // MIB, "vram_total_mib": device["limit"] // MIB,
                "util_pct": stats["utilization"], "temp_c": None, "unified": True}  # fmt: skip


class StillCard:
    """The card of a hub that does not look at the real one's work (HubSettings.real_gpu off - the tests, Т2): its name
    and memory as they are, its load nothing - a game or a video on the person's card does not hold the tests' trials
    and installs (recommendation О3)."""

    def __init__(self) -> None:
        self._probe: GpuProbe | None = None

    def sample(self) -> dict[str, Any] | None:
        if self._probe is None:
            self._probe = GpuProbe()
        found = self._probe.sample()
        return None if found is None else {**found, "util_pct": 0}


class _MemoryStatusEx(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def memory_sample() -> dict[str, float] | None:
    """RAM and commit charge in GiB (Windows); on a Mac (M2.1) the RAM and the swap in use - a Mac has no commit
    limit (its swap grows by itself): the RAM in use is all but what it has available, as Activity Monitor's
    «Memory Used» is near; None elsewhere."""
    if sys.platform == "darwin":
        ram, swap = psutil.virtual_memory(), psutil.swap_memory()
        return {"ram_used_gib": round((ram.total - ram.available) / GIB, 1), "ram_total_gib": round(ram.total / GIB, 1),
                "swap_used_gib": round(swap.used / GIB, 1)}  # fmt: skip
    if sys.platform != "win32":
        return None
    status = _MemoryStatusEx()
    status.dwLength = ctypes.sizeof(_MemoryStatusEx)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return None
    return {
        "ram_used_gib": round((status.ullTotalPhys - status.ullAvailPhys) / GIB, 1),
        "ram_total_gib": round(status.ullTotalPhys / GIB, 1),
        "commit_used_gib": round((status.ullTotalPageFile - status.ullAvailPageFile) / GIB, 1),
        "commit_limit_gib": round(status.ullTotalPageFile / GIB, 1),
    }


def power_sample() -> dict[str, Any] | None:
    """A laptop's battery (63.4е): {on_battery, percent} by the system's own answer - Windows' and macOS' through
    psutil. None - nothing to say: no battery here (a desktop), the system does not say whether it is plugged in, or
    it cannot be asked at all on this system."""
    try:
        battery = psutil.sensors_battery()
    except Exception:  # psutil's own, system by system: no such call, no such file, no right to read it
        return None
    if battery is None or battery.power_plugged is None:
        return None
    return {"on_battery": not battery.power_plugged, "percent": max(0, min(100, round(battery.percent)))}


def _running(answer: Any) -> list[dict[str, str]] | None:
    """The models of llama-swap's /running; None when the answer is not llama-swap's: no object, no list in
    `running` (as `resources.llama_swap_answers` asks), or something else than a model with its state in the list."""
    running = answer.get("running") if isinstance(answer, dict) else None
    if not isinstance(running, list):
        return None
    models = []
    for item in running:
        if not isinstance(item, dict):
            return None
        model, state = item.get("model", ""), item.get("state", "")
        if not isinstance(model, str) or not isinstance(state, str):
            return None
        models.append({"model": model, "state": state})
    return models


async def llama_swap_sample(base_url: str, transport: httpx.AsyncBaseTransport | None = None) -> dict[str, Any]:
    """What llama-swap has loaded. Anything but llama-swap's own answer is llama-swap not answering - no answer, an
    error, and also 200 with a page or a JSON of another shape, which another program on its port gives (ВО3: read
    as llama-swap's, it failed every sample, and no status went out at all); then the program that holds the port
    is looked for - in a thread, the list of the computer's connections is not for the event loop."""
    running = None
    try:
        async with httpx.AsyncClient(timeout=2.0, transport=transport) as client:
            response = await client.get(f"{base_url.rstrip('/')}/running")
            response.raise_for_status()
        running = _running(response.json())
    except httpx.HTTPError, ValueError:  # ValueError: not JSON, or not text at all
        pass
    if running is None:
        taken = await asyncio.to_thread(autostart.port_taken, base_url)
        return {"reachable": False, "running": [], **({"taken_by": taken} if taken else {})}
    return {"reachable": True, "running": running}


class StatusMonitor:
    """Samples the machine on an interval; publishes `system.status` when the picture changes."""

    def __init__(self, bus, llama_swap_url: str, interval_s: float = DEFAULT_INTERVAL_S, gpu: GpuProbe | None = None,
                 freed: Callable[[], Awaitable[Any]] | None = None):  # fmt: skip
        self._bus = bus
        self._llama_swap_url = llama_swap_url
        self._interval = interval_s
        self._gpu = gpu
        self._freed = freed  # another program let llama-swap's port go: llama-swap may start now
        self._task: asyncio.Task | None = None
        self._again: asyncio.Task | None = None
        self.latest: dict[str, Any] | None = None
        self._load_at: float | None = None
        self.machine: dict[str, Any] | None = None  # the card and the memory: at once, llama-swap may be slow (35.2)
        self.on_machine: Callable[[dict[str, Any]], Any] | None = None  # who keeps them (computer.json)
        self.on_local: Callable[[float, dict], None] | None = None
        # the graphics card's owner (48.9д): given to the person by «Выгрузить», the Studio's queue held - the server's
        self.card: Callable[[], dict[str, Any]] | None = None

    def fresh_load(self) -> bool:
        """Do not count a missing GPU reading or several missed samples as idle time."""
        return self._load_at is not None and time.monotonic() - self._load_at <= max(10.0, 3 * self._interval)

    async def sample(self) -> dict[str, Any]:
        if self._gpu is None:
            self._gpu = await asyncio.to_thread(GpuProbe)
        gpu = await asyncio.to_thread(self._gpu.sample)
        sampled = time.monotonic() if gpu and gpu.get("util_pct") is not None else None
        memory = await asyncio.to_thread(memory_sample)
        power = await asyncio.to_thread(power_sample)  # (63.4е) a laptop on its battery; a desktop: no such word
        self.machine = {"gpu": gpu, "memory": memory}
        if self.on_machine is not None:
            self.on_machine(self.machine)
        began = time.monotonic()
        local = await llama_swap_sample(self._llama_swap_url)
        if self.on_local is not None:
            self.on_local(began, local)
        status = {
            "gpu": gpu,
            "memory": memory,
            "local": local,
            **({"card": self.card()} if self.card is not None else {}),
            **({"power": power} if power is not None else {}),
        }
        held = ((self.latest or {}).get("local") or {}).get("taken_by")
        self._load_at = sampled
        if held and "taken_by" not in status["local"] and not status["local"]["reachable"] and self._freed:
            log.info("port %s is free again (%s let it go): llama-swap may start", held["port"], held["name"])
            self._again = asyncio.create_task(self._freed())
        if status != self.latest:
            self.latest = status
            await self._bus.publish("system.status", status, persist=False)
        return status

    async def card_changed(self) -> None:
        """The card given away or back (48.9д): the latest picture with it, at once - not a new look at the machine."""
        if self.latest is not None and self.card is not None:
            self.latest = {**self.latest, "card": self.card()}
            await self._bus.publish("system.status", self.latest, persist=False)

    def start(self) -> None:
        if self._interval > 0:
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        # not cancel() once and `await`: a cancel that lands while httpx connects may be lost, the loop then goes on
        # for ever - and so did this wait (ВО89)
        await cancelling.ended(self._task, self._again)

    async def _loop(self) -> None:
        failed = None  # the last sample's failure: the same one again is not written again (ВО3)
        while True:
            try:
                await self.sample()
                if failed is not None:
                    log.info("status sample works again")
                failed = None
            except Exception as exc:
                # every 2 seconds, with its traceback, the same line pushed everything else out of hub.log in hours
                self._load_at = None
                what = (type(exc), str(exc))
                if what != failed:
                    failed = what
                    log.exception("status sample failed")
            await asyncio.sleep(self._interval)
