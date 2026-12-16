"""This computer's graphics cards for the first-run wizard (stage 10.2, D37, Q19): which ones there are, their video
memory and driver, and so which llama.cpp build fits - CUDA for NVIDIA, Vulkan for AMD and Intel, the processor when
there is no card worth it.

Windows only, without administrator rights and without extra packages: the display adapters' keys in the registry
(HKLM\\...\\Class\\{4d36e968-...}\\0000, 0001...) carry each card's name, vendor (PCI\\VEN_xxxx), driver version and
memory (HardwareInformation.qwMemorySize - the true size, where WMI's AdapterRAM stops at 4 GB); NVIDIA's driver
says through NVML which CUDA version it runs. Virtual adapters (no PCI vendor) are left out.

Pictures and videos (stage 29.2, D55) need more: DXGI's dedicated and shared memory (an integrated card has little of
the first and works in the second), NVIDIA's compute capability (stable-diffusion.cpp's CUDA build starts at Pascal,
6.1), whether Vulkan's loader is installed, and the processor's vector units.
"""

from __future__ import annotations

import contextlib
import ctypes
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from .i18n import decimal, tr
from .llama_memory import MAC_RAM_RESERVE_GIB

GIB = 1024**3
DISPLAY_CLASS = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
VENDORS = {"10de": "nvidia", "1002": "amd", "8086": "intel"}
MIN_VRAM_GIB = 3.5  # below this a card (an integrated one, sharing RAM) runs a model no faster than the processor


def _values(key) -> dict[str, Any]:
    import winreg

    out: dict[str, Any] = {}
    i = 0
    while True:
        try:
            name, value, kind = winreg.EnumValue(key, i)
        except OSError:
            return out
        i += 1
        out[name] = int.from_bytes(value[:8], "little") if kind == winreg.REG_BINARY else value


def adapters() -> list[dict[str, Any]]:
    """The physical graphics cards: name, vendor (nvidia | amd | intel | other), video memory in GiB, driver - an
    integrated one's own memory as DXGI says it (with_dxgi), the biggest card first. On a Mac (M2.1) the chip's
    graphics: vendor apple, its memory the RAM's (`unified`, common/mac_hardware.py)."""
    if sys.platform == "darwin":
        from . import mac_hardware

        return mac_hardware.cards()
    return with_dxgi(_registry_cards(), dxgi_adapters())


def with_dxgi(cards: list[dict[str, Any]], seen: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The registry's cards with DXGI's word on each one's own memory (the fix after 0.1.15): after a restart Windows'
    registry gives the integrated Intel(R) Graphics of a 64 GB computer 37 GB of «its own» memory - the shared
    memory - where DXGI says 0.1. A card DXGI sees with less than INTEGRATED_GIB of its own is integrated
    (`integrated`, no video memory of its own: it works in the RAM, a model runs no faster there than on the
    processor); a card DXGI does not list keeps the registry's number. The biggest card first."""
    out = []
    for card in cards:
        same = [d for d in seen if d["vendor"] == card["vendor"]]
        found = next((d for d in same if d["name"] == card["name"]), same[0] if len(same) == 1 else None)
        if found is not None and found["dedicated_gib"] < INTEGRATED_GIB:
            card = {**card, "vram_gib": 0.0, "integrated": True}
        out.append(card)
    return sorted(out, key=lambda a: -a["vram_gib"])


def running_first(cards: list[dict[str, Any]], name: str) -> list[dict[str, Any]]:
    """The cards with the one AFO runs on (build_for's `card`) first, the others as they were (the fix after 0.1.15:
    the wizard and «Проверить систему» showed the integrated graphics first)."""
    return sorted(cards, key=lambda c: c["name"] != name) if name else list(cards)


def _registry_cards() -> list[dict[str, Any]]:
    """The physical graphics cards as the registry's display adapters' keys say them."""
    if sys.platform != "win32":
        return []
    import winreg

    out = []
    with contextlib.suppress(OSError), winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, DISPLAY_CLASS) as root:
        i = 0
        while True:
            try:
                sub = winreg.EnumKey(root, i)
            except OSError:
                break
            i += 1
            if not sub.isdigit():
                continue
            try:
                with winreg.OpenKey(root, sub) as key:
                    values = _values(key)
            except OSError:
                continue
            vendor = re.search(r"(?i)ven_([0-9a-f]{4})", str(values.get("MatchingDeviceId") or ""))
            if not vendor:  # a virtual display (remote desktop, a screen-sharing driver)
                continue
            memory = values.get("HardwareInformation.qwMemorySize") or values.get("HardwareInformation.MemorySize")
            out.append({"name": str(values.get("DriverDesc") or "?"), "vendor": VENDORS.get(vendor.group(1).lower(),
                        "other"), "vram_gib": round(int(memory or 0) / GIB, 1),
                        "driver": str(values.get("DriverVersion") or "")})  # fmt: skip
    return out


class _Memory(ctypes.Structure):  # NVML's nvmlMemory_t
    _fields_ = [("total", ctypes.c_ulonglong), ("free", ctypes.c_ulonglong), ("used", ctypes.c_ulonglong)]


def nvidia_driver() -> dict[str, Any] | None:
    """NVIDIA's driver: its version and the CUDA version it runs (13030 = 13.3); None without one. `cards` (stage
    67.1) - each card as NVML numbers them (PCI order): {index, name, compute [major, minor], memory_gib} - the
    generation a build of an engine has code for is the card's, not the driver's; `compute` - the first card's."""
    try:
        nvml = ctypes.CDLL("nvml.dll" if sys.platform == "win32" else "libnvidia-ml.so.1")
        if nvml.nvmlInit_v2() != 0:
            return None
        cuda = ctypes.c_int()
        version = ctypes.create_string_buffer(80)
        if nvml.nvmlSystemGetCudaDriverVersion_v2(ctypes.byref(cuda)) != 0:
            return None
        nvml.nvmlSystemGetDriverVersion(version, 80)
        count = ctypes.c_uint()
        if nvml.nvmlDeviceGetCount_v2(ctypes.byref(count)) != 0:
            count.value = 1
        cards = []
        for index in range(min(count.value, 16)):
            device, major, minor = ctypes.c_void_p(), ctypes.c_int(), ctypes.c_int()
            if nvml.nvmlDeviceGetHandleByIndex_v2(index, ctypes.byref(device)) != 0:
                continue
            name, memory = ctypes.create_string_buffer(96), _Memory()
            nvml.nvmlDeviceGetName(device, name, 96)
            known = nvml.nvmlDeviceGetCudaComputeCapability(device, ctypes.byref(major), ctypes.byref(minor)) == 0
            sized = nvml.nvmlDeviceGetMemoryInfo(device, ctypes.byref(memory)) == 0
            gib = round(memory.total / GIB, 1) if sized else 0.0
            cards.append({"index": index, "name": name.value.decode("utf-8", "replace"),
                          "compute": [major.value, minor.value] if known else None, "memory_gib": gib})  # fmt: skip
        first = cards[0]["compute"] if cards else None
        return {"version": version.value.decode("ascii", "replace"), "cuda": cuda.value, "compute": first,
                "cards": cards}  # fmt: skip
    except OSError, AttributeError:
        return None


class _AdapterDesc1(ctypes.Structure):
    _fields_ = [("Description", ctypes.c_wchar * 128), ("VendorId", ctypes.c_uint), ("DeviceId", ctypes.c_uint),
                ("SubSysId", ctypes.c_uint), ("Revision", ctypes.c_uint), ("DedicatedVideoMemory", ctypes.c_size_t),
                ("DedicatedSystemMemory", ctypes.c_size_t), ("SharedSystemMemory", ctypes.c_size_t),
                ("AdapterLuid", ctypes.c_uint * 2), ("Flags", ctypes.c_uint)]  # fmt: skip


DXGI_SOFTWARE = 2  # DXGI_ADAPTER_FLAG_SOFTWARE: Windows' own renderer on the processor


MICROSOFT = 0x1414  # Windows' own adapters - its renderer on the processor, the basic display: none is a card; a
# virtual machine's share of a real card goes under the card's maker


def _dxgi_card(name: str, vendor: int, dedicated: int, shared: int, flags: int) -> dict[str, Any] | None:
    if flags & DXGI_SOFTWARE or vendor == MICROSOFT:  # a machine with no card gives the renderer without the flag
        return None  # (GitHub's windows-2025, M1.7)
    return {"name": name, "vendor": VENDORS.get(f"{vendor:04x}", "other"), "dedicated_gib": round(dedicated / GIB, 1),
            "shared_gib": round(shared / GIB, 1)}  # fmt: skip


def _method(obj: ctypes.c_void_p, index: int, *argtypes):
    """A COM object's method by its place in the vtable, called with the object as the first argument."""
    vtable = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    return ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *argtypes)(vtable[index])


def dxgi_adapters() -> list[dict[str, Any]]:
    """The hardware adapters as DXGI sees them: name, vendor, dedicated video memory and the system memory each may
    share, in GiB; [] where DXGI does not answer."""
    if sys.platform != "win32":
        return []
    iid = (ctypes.c_byte * 16).from_buffer_copy(bytes.fromhex("78ae0a776ff2ba4da829253c83d1b387"))  # IDXGIFactory1
    factory = ctypes.c_void_p()
    try:
        if ctypes.windll.dxgi.CreateDXGIFactory1(ctypes.byref(iid), ctypes.byref(factory)) != 0:
            return []
    except OSError, AttributeError:
        return []
    out, seen = [], set()
    try:
        for i in range(16):
            adapter = ctypes.c_void_p()
            if _method(factory, 12, ctypes.c_uint, ctypes.c_void_p)(factory, i, ctypes.byref(adapter)) != 0:
                break  # DXGI_ERROR_NOT_FOUND: no more adapters
            desc = _AdapterDesc1()
            try:
                if _method(adapter, 10, ctypes.c_void_p)(adapter, ctypes.byref(desc)) != 0:  # GetDesc1
                    continue
                card = _dxgi_card(desc.Description, desc.VendorId, desc.DedicatedVideoMemory, desc.SharedSystemMemory,
                                  desc.Flags)  # fmt: skip
                # One card can be listed twice under two LUIDs (seen here with the driver restarted); two cards of
                # one model are then one entry too - an engine runs on one card.
                model = (desc.VendorId, desc.DeviceId, desc.SubSysId, desc.Revision)
                if card and model not in seen:
                    seen.add(model)
                    out.append(card)
            finally:
                _method(adapter, 2)(adapter)  # Release
    finally:
        _method(factory, 2)(factory)
    return out


def vulkan_loader() -> bool:
    """Whether Vulkan's loader is installed: the graphics drivers of NVIDIA, AMD and Intel put it in System32."""
    system = os.path.join(os.environ.get("SYSTEMROOT", r"C:\Windows"), "System32")
    return sys.platform == "win32" and os.path.isfile(os.path.join(system, "vulkan-1.dll"))


VULKAN_S = 20.0  # how long the probe may take: a driver loading for the first time after an update is slow
VULKAN_AGAIN_S = 600.0  # cards and drivers do not change under a running hub often: asked again after this
VULKAN_API = (1, 2)  # llama.cpp's and stable-diffusion.cpp's Vulkan want a device of 1.2 and newer
_vulkan: tuple[float, list[dict[str, Any]] | None] = (0.0, None)


def vulkan_devices() -> list[dict[str, Any]] | None:
    """(stage 67.1) The devices Vulkan sees and the version each speaks (common/vulkan_probe.py), asked in a child
    process - a driver that falls over takes only the probe down - and kept a while; None - not known (no loader on
    Windows is [], a Mac has Metal, the probe failed or took too long: the loader's word stands)."""
    global _vulkan
    if sys.platform != "win32":
        return None
    if not vulkan_loader():
        return []
    at, found = _vulkan
    if found is not None and time.monotonic() - at < VULKAN_AGAIN_S:
        return [dict(d) for d in found]
    root = str(Path(__file__).resolve().parent.parent)
    with tempfile.TemporaryDirectory(prefix="afo-vulkan-") as folder:
        out = os.path.join(folder, "devices.json")
        code = f"import sys; sys.path.insert(0, {root!r}); from common.vulkan_probe import main; main()"
        try:
            subprocess.run([sys.executable, "-I", "-c", code, out], timeout=VULKAN_S, capture_output=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False)  # fmt: skip
            with open(out, encoding="utf-8") as f:
                found = [d for d in json.load(f) if isinstance(d, dict)]
        except OSError, ValueError, subprocess.SubprocessError:
            return None
    _vulkan = (time.monotonic(), found)
    return [dict(d) for d in found]


def vulkan_speaks(devices: list[dict[str, Any]] | None, vendor: str = "") -> bool | None:
    """Whether a real device (`vendor`'s, when said) speaks VULKAN_API: None - not known."""
    if devices is None:
        return None
    for d in devices:
        api = tuple(int(n) for n in str(d.get("api") or "0.0").split(".")[:2] if n.isdigit())
        if d.get("type") in ("discrete", "integrated") and api >= VULKAN_API and (not vendor or d["vendor"] == vendor):
            return True
    return False


PASCAL = (6, 1)  # stable-diffusion.cpp's CUDA build starts here (its arch list, 61-120)
CUDA_12 = 12000  # the build's CUDA 12.8 runs on drivers from CUDA 12.0 on (528.33)
# (stage 67.2) What each CUDA build of an engine has code for - the card's generation (compute capability) it starts
# at, and the driver it needs (NVML's CUDA version) - by the builds' own files (their fatbins: tests/fatbin_arches.py)
# and their workflows at the tag; TechDoc «Этап 67» has the table. A build without ready code for a card runs it from
# PTX, which the driver compiles: the driver must be of the PTX's CUDA. The first of an engine's list that fits wins.
CUDA_FLOORS: dict[str, list[tuple[str, tuple[int, int], int]]] = {
    "llama.cpp": [("cuda-13", (7, 5), 13000), ("cuda-12", (5, 0), 12040)],  # b11899: 13.4 - 75..121; 12.4 - 50..90
    "audio.cpp": [("cuda-13", (7, 5), 13000), ("cuda-12", (6, 1), 12040)],  # v0.9.5: 13.3 - 75..120; 12.4 - 61..90
    "sd.cpp": [("cuda12", PASCAL, CUDA_12)],  # master-1053: 61..120, ready code for each
    "torch": [("cuda12", (5, 0), CUDA_12)],  # PyTorch 2.8.0 cu128: ready code 50..120
}


def card_compute(name: str, nvidia: dict[str, Any] | None) -> tuple[int, int]:
    """The generation of the NVIDIA card named so (the registry's and DXGI's names are NVML's), else the first
    card's; (0, 0) - not known."""
    if not nvidia:
        return (0, 0)
    wanted = name.casefold().removeprefix("nvidia ").strip()
    for card in nvidia.get("cards") or []:
        if card.get("compute") and card["name"].casefold().removeprefix("nvidia ").strip() == wanted:
            return tuple(card["compute"])[:2]  # type: ignore[return-value]
    return tuple(nvidia.get("compute") or (0, 0))[:2]  # type: ignore[return-value]


def cuda_build(engine: str, compute: tuple[int, int], nvidia: dict[str, Any] | None) -> str:
    """The first CUDA build of `engine` with code for a card of this generation that the driver runs; '' - none. A
    generation NVML did not say is taken as any: the driver's word alone, as before stage 67."""
    if not nvidia:
        return ""
    known = tuple(compute) != (0, 0)
    return next((build for build, floor, cuda in CUDA_FLOORS[engine]
                 if (not known or tuple(compute) >= floor) and nvidia["cuda"] >= cuda), "")  # fmt: skip


def cuda_devices_env(engine: str, build: str, nvidia: dict[str, Any] | None) -> dict[str, str]:
    """(stage 67.6) Two NVIDIA cards of different generations: a CUDA build of `engine` sees only those it has code
    for - one it has none for, seen, makes the engine fall over as its first work goes there. NVML numbers the cards
    in PCI order, so CUDA is told to as well. {} - all may be seen: one card, all fit or none, not a CUDA build, or
    the person's own CUDA_VISIBLE_DEVICES."""
    if not nvidia or not build.startswith("cuda") or "CUDA_VISIBLE_DEVICES" in os.environ:
        return {}
    floor = next((f for b, f, _cuda in CUDA_FLOORS.get(engine, []) if b == build), None)
    cards = [c for c in nvidia.get("cards") or [] if c.get("compute")]
    if floor is None or len(cards) < 2:
        return {}
    fit = [str(c["index"]) for c in cards if tuple(c["compute"]) >= floor]
    if not fit or len(fit) == len(cards):
        return {}
    return {"CUDA_DEVICE_ORDER": "PCI_BUS_ID", "CUDA_VISIBLE_DEVICES": ",".join(fit)}


def cuda_why_not(engine: str, build: str, compute: tuple[int, int], nvidia: dict[str, Any] | None) -> str:
    """Why `build` of `engine` cannot run here, in words; '' - it can (an unknown generation is let be)."""
    _build, floor, cuda = next(f for f in CUDA_FLOORS[engine] if f[0] == build)
    version = f"{cuda // 1000}.{cuda % 1000 // 10}"
    if not nvidia:
        return tr("нужна видеокарта NVIDIA с её драйвером")
    if tuple(compute) != (0, 0) and tuple(compute) < floor:
        return tr("эта видеокарта для {build} слишком старая", build=f"CUDA {version.split('.')[0]}")
    if nvidia["cuda"] < cuda:
        return tr("драйвер NVIDIA старше CUDA {version} — обновите драйвер", version=version)
    return ""


INTEGRATED_GIB = 1.0  # less memory of its own than this: an integrated card, it works in shared memory
# By 29.1's measurements (docs/visual.md §2a): FLUX.2-klein draws 512² from a 1 GB budget at a 2.1 GB peak - more
# than a 2 GB card has - and 1024² from 2-3 GB; Z-Image-Turbo wants more; Wan2.2's Turbo video at 480p fits a 4 GB
# budget, but a 4 GB card takes 10+ minutes, a 6 GB one minutes; the weights out of the card take up to 9 GB of RAM;
# tiles are 4 times faster than a retry on a small budget and twice as slow on a whole big card.
MAIN_GIB, QUALITY_GIB = 3.0, 6.0
VIDEO_GIB, TRY_VIDEO_GIB, VIDEO_RAM_GIB = 6.0, 4.0, 16.0
NO_TILES_GIB = 10.0


def pictures_for(cards: list[dict[str, Any]], nvidia: dict[str, Any] | None, *, vulkan: bool,
                 ram_gib: float) -> dict[str, Any]:  # fmt: skip
    """What pictures and videos this computer can make, before its trial run (D55, 29.2): the engine's build
    (cuda12 | vulkan | cpu), the card it runs on and its memory, the pictures' tier (main: FLUX.2-klein; light: SDXS
    and the main one slowly), whether Z-Image-Turbo is offered, the video (local | slow | cloud), whether a video's
    VAE goes in tiles. `cards` - dxgi_adapters(); a Mac's chip among them (M3.1) - its plan (_chip_pictures)."""
    chip = next((c for c in cards if c.get("unified")), None)
    if chip is not None:
        return _chip_pictures(chip, ram_gib)
    discrete = sorted((c for c in cards if c["dedicated_gib"] >= INTEGRATED_GIB), key=lambda c: -c["dedicated_gib"])
    green = next((c for c in discrete if c["vendor"] == "nvidia"), None)
    compute = card_compute(green["name"], nvidia) if green else (0, 0)  # that card's, not the first one's (67.1)
    if green and cuda_build("sd.cpp", compute, nvidia):
        build, card = "cuda12", green
    elif vulkan and (discrete or cards):
        build, card = "vulkan", (discrete or sorted(cards, key=lambda c: -c["shared_gib"]))[0]
    else:
        build, card = "cpu", None
    on_card = card is not None and card["dedicated_gib"] >= INTEGRATED_GIB
    memory = card["dedicated_gib"] if on_card else card["shared_gib"] if card else round(ram_gib, 1)
    enough_ram = ram_gib >= VIDEO_RAM_GIB
    if build == "cuda12" and memory >= VIDEO_GIB and enough_ram:
        video = "local"
    elif on_card and enough_ram and memory >= (TRY_VIDEO_GIB if build == "cuda12" else VIDEO_GIB):
        video = "slow"
    else:
        video = "cloud"
    plan = {"build": build, "card": card["name"] if card else "", "memory_gib": memory,
            "pictures": "main" if on_card and memory >= MAIN_GIB else "light",
            "quality": on_card and memory >= QUALITY_GIB, "video": video,
            "tiles": build != "cuda12" or memory < NO_TILES_GIB,
            # (67.2) PyTorch's engines (Улучшить ролик, the voices): its own table - from 5.0, not sd.cpp's 6.1
            "torch": bool(green and cuda_build("torch", compute, nvidia))}  # fmt: skip
    return plan | {"why": _pictures_why(plan, card, compute, nvidia)}


def _chip_pictures(chip: dict[str, Any], ram_gib: float) -> dict[str, Any]:
    """A Mac's chip (M3.1): sd.cpp's Metal build, in the memory it shares - its budget the less of Metal's limit and
    the RAM macOS and the programs leave (M2.2: the installer judges each model by the person's own reserve); a video
    only to try from VIDEO_RAM_GIB of memory on (the installer allows Wan2.2-TI2V-5B alone); the VAE in tiles always -
    on one memory what it saves is the models' too."""
    ram = chip.get("ram_gib") or ram_gib
    memory = round(max(min(chip["vram_gib"], ram - MAC_RAM_RESERVE_GIB), 0.0), 1)
    plan = {"build": "metal", "card": chip["name"], "memory_gib": memory,
            "pictures": "main" if memory >= MAIN_GIB else "light", "quality": memory >= QUALITY_GIB,
            "video": "slow" if memory >= VIDEO_GIB and ram >= VIDEO_RAM_GIB else "cloud", "tiles": True,
            "unified": True}  # fmt: skip
    where = tr("{card}: картинки на графике чипа, в общей памяти — моделям до {gib} ГБ", card=chip["name"],
               gib=decimal(f"{memory:g}"))  # fmt: skip
    if plan["video"] == "slow":
        video = tr("видео — только попробовать, одной моделью Wan2.2-TI2V-5B: десятки минут на короткий ролик")
    else:
        video = tr("видео на этом Mac — нет: нужно от {ram} ГБ памяти", ram=decimal(f"{VIDEO_RAM_GIB:g}"))
    return plan | {"why": f"{where}; {video}"}


def pictures_here(ram_gib: float) -> dict[str, Any]:
    """pictures_for() of this computer - a Mac's chip too (M3.1)."""
    chips = [c for c in adapters() if c.get("unified")] if sys.platform == "darwin" else []
    speaks = vulkan_speaks(vulkan_devices())  # (67.1) a device that speaks it, not the loader alone
    vulkan = speaks if speaks is not None else vulkan_loader()
    return pictures_for(dxgi_adapters() + chips, nvidia_driver(), vulkan=vulkan, ram_gib=ram_gib)


def _pictures_why(plan: dict[str, Any], card: dict[str, Any] | None, compute: tuple, nvidia: dict | None) -> str:
    if plan["build"] == "cpu":
        where = tr("подходящей видеокарты нет — картинки на процессоре: маленькая модель за секунды, большая — минуты")
    elif plan["pictures"] == "light":
        where = tr("{card} работает в общей памяти — маленькая модель за секунды, большая — минуты; пробная картинка "
                   "решит, видеокарта это будет или процессор", card=plan["card"])  # fmt: skip
    elif plan["build"] == "vulkan" and card and card["vendor"] == "nvidia":
        old = compute < PASCAL if nvidia else False
        where = tr("{card}: сборка Vulkan — {reason}", card=plan["card"],
                   reason=tr("для CUDA карта слишком старая") if old else tr("драйвер NVIDIA старше нужного для CUDA "
                                                                              "12 (от 528.33)"))  # fmt: skip
    else:
        where = tr("{card}: картинки 1024 × 1024 за секунды", card=plan["card"])
    if plan["video"] == "local":
        video = tr("видео — здесь, минуты на ролик")
    elif plan["video"] == "slow":
        video = tr("видео здесь — только попробовать: десятки минут на ролик")
    else:
        video = tr("видео — в облаке: здесь нужна видеокарта NVIDIA от 6 ГБ и 16 ГБ ОЗУ")
    return f"{where}; {video}"


def cpu_features() -> dict[str, bool]:
    """The processor's vector units: the engines on the processor are several times faster with AVX2."""
    present = ctypes.windll.kernel32.IsProcessorFeaturePresent if sys.platform == "win32" else (lambda _: 0)
    # PF_AVX_INSTRUCTIONS_AVAILABLE, PF_AVX2_..., PF_AVX512F_...
    return {"avx": bool(present(39)), "avx2": bool(present(40)), "avx512": bool(present(41))}


def build_for(cards: list[dict[str, Any]], nvidia: dict[str, Any] | None,
              vulkan: list[dict[str, Any]] | None = None) -> dict[str, Any]:  # fmt: skip
    """The llama.cpp build for this computer: {build: cuda-13 | cuda-12 | vulkan | metal | cpu, card, why, options} -
    metal: Apple Silicon's (M2.1), the models on the chip's graphics, in the memory it shares with the processor.
    (stage 67.2) By what the card can run, not by its maker and driver alone: a CUDA build only for a generation it has
    code for (CUDA_FLOORS: the 13th from 7.5 on - Quadro P2000, 6.1, got it with a new driver and its models did not
    start), else Vulkan where the card speaks it (`vulkan`: vulkan_devices(); None - not known, taken at its word),
    else the processor. `options` - each of the window's builds and why it cannot run here ('' - it can)."""
    apple = next((c for c in cards if c["vendor"] == "apple"), None)
    if apple:
        return {"build": "metal", "card": apple["name"], "options": {"metal": "", "cpu": ""},
                "why": tr("Apple Silicon: сборка с Metal — модели на графике чипа, в общей памяти")}  # fmt: skip
    usable = [c for c in cards if c["vram_gib"] >= MIN_VRAM_GIB]
    green = next((c for c in usable if c["vendor"] == "nvidia"), None)
    compute = card_compute(green["name"], nvidia) if green else (0, 0)
    card = green or (usable[0] if usable else None)
    speaks = vulkan_speaks(vulkan, card["vendor"]) if card else vulkan_speaks(vulkan)
    options = {b: cuda_why_not("llama.cpp", b, compute, nvidia) if green else tr("нужна видеокарта NVIDIA")
               for b in ("cuda-13", "cuda-12")}  # fmt: skip
    options |= {"vulkan": tr("видеокарта не умеет Vulkan 1.2") if speaks is False else "", "cpu": ""}
    found = cuda_build("llama.cpp", compute, nvidia) if green else ""
    if green and found:
        why = (tr("видеокарта NVIDIA: сборка с CUDA — быстрее всего") if found == "cuda-13"
               else tr("видеокарта NVIDIA со старым драйвером: CUDA 12") if nvidia and nvidia["cuda"] < 13000
               else tr("видеокарта NVIDIA прежнего поколения: сборка с CUDA 12 — CUDA 13 таких карт "
                       "не умеет"))  # fmt: skip
        return {"build": found, "card": green["name"], "why": why, "options": options}
    if card and speaks is not False:
        if card["vendor"] != "nvidia":
            why = tr("видеокарта AMD или Intel: сборка с Vulkan")
        elif not nvidia:
            why = tr("драйвер NVIDIA не ответил — Vulkan")
        elif compute != (0, 0) and compute < CUDA_FLOORS["llama.cpp"][-1][1]:
            why = tr("видеокарта NVIDIA слишком старая для CUDA — сборка с Vulkan")
        else:
            why = tr("драйвер NVIDIA старше нужного для CUDA — сборка с Vulkan")
        return {"build": "vulkan", "card": card["name"], "why": why, "options": options}
    if card:
        return {"build": "cpu", "card": "", "options": options,
                "why": tr("видеокарта не умеет ни CUDA этих сборок, ни Vulkan 1.2: модели будут работать на процессоре "
                          "— только маленькие и медленнее")}  # fmt: skip
    return {"build": "cpu", "card": "", "options": options,
            "why": tr("подходящей видеокарты нет: модели будут работать на процессоре — только маленькие и "
                      "медленнее")}  # fmt: skip


def audio_build(cards: list[dict[str, Any]], nvidia: dict[str, Any] | None) -> str:
    """(stage 67.2) audio.cpp's build for this computer: the chip's Metal (M3.2); CUDA by audio.cpp's own table - its
    12th starts at 6.1, not 5.0 as llama.cpp's; else the processor (its Vulkan is not taken, 53.1)."""
    if any(c["vendor"] == "apple" for c in cards):
        return "metal"
    green = next((c for c in cards if c["vram_gib"] >= MIN_VRAM_GIB and c["vendor"] == "nvidia"), None)
    return (cuda_build("audio.cpp", card_compute(green["name"], nvidia), nvidia) if green else "") or "cpu"
