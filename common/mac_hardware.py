"""A Mac's chip for the local models (the macOS plan, M2.1): the chip and its memory (sysctl), what Metal lets the
graphics hold (`recommendedMaxWorkingSetSize`), and what the graphics does now (IOKit's accelerator statistics).

Through ctypes alone - no extra package, no process started: the hub asks the graphics every couple of seconds
(hub/system_status.py). On a Mac the memory is one: the graphics works in the RAM, and Metal lets it hold about
three quarters of it (11.84 GB of an M1 Pro's 16) - more only by `sudo sysctl iogpu.wired_limit_mb`, which AFO does
not rely on. Apple Silicon only: an Intel Mac has no card here.

Each Objective-C call has a prototype of its own (`objc_msgSend` with the wrong one crashes the process, not raises),
what it returns is released, and an autorelease pool holds what the calls leave for it; each CoreFoundation object
created here is released (a hub runs for weeks).
"""

from __future__ import annotations

import contextlib
import ctypes
import ctypes.util
import functools
import platform
import sys
from collections.abc import Iterator
from typing import Any

GIB = 1024**3
METAL = "/System/Library/Frameworks/Metal.framework/Metal"
IOKIT = "/System/Library/Frameworks/IOKit.framework/IOKit"
CORE_FOUNDATION = "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
ACCELERATOR = b"IOAccelerator"  # Apple Silicon's AGXAccelerator… is one; a virtual Mac's graphics may be another
UTF8 = 0x08000100  # kCFStringEncodingUTF8
SINT64 = 4  # kCFNumberSInt64Type


def here() -> bool:
    """A Mac with Apple Silicon."""
    return sys.platform == "darwin" and sysctl_number("hw.optional.arm64") == 1


# ---------------------------------------------------------------- sysctl


@functools.cache
def _libc() -> ctypes.CDLL:
    libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
    libc.sysctlbyname.argtypes = [ctypes.c_char_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_size_t), ctypes.c_void_p,
                                  ctypes.c_size_t]  # fmt: skip
    libc.sysctlbyname.restype = ctypes.c_int
    return libc


def _sysctl(name: str) -> bytes | None:
    if sys.platform != "darwin":
        return None
    size = ctypes.c_size_t(0)
    if _libc().sysctlbyname(name.encode(), None, ctypes.byref(size), None, 0) != 0 or not size.value:
        return None
    buffer = ctypes.create_string_buffer(size.value)
    if _libc().sysctlbyname(name.encode(), buffer, ctypes.byref(size), None, 0) != 0:
        return None
    return buffer.raw[: size.value]


def sysctl_text(name: str) -> str:
    """A text the system says by its name ("" - it says none)."""
    raw = _sysctl(name)
    return raw.split(b"\0", 1)[0].decode("utf-8", "replace").strip() if raw else ""


def sysctl_number(name: str) -> int | None:
    """A number the system says by its name (None - it says none)."""
    raw = _sysctl(name)
    return int.from_bytes(raw, "little") if raw and len(raw) in (1, 2, 4, 8) else None


# ---------------------------------------------------------------- Metal


@functools.cache
def _objc() -> ctypes.CDLL:
    objc = ctypes.CDLL(ctypes.util.find_library("objc"))
    objc.sel_registerName.argtypes = [ctypes.c_char_p]
    objc.sel_registerName.restype = ctypes.c_void_p
    objc.objc_autoreleasePoolPush.argtypes = []
    objc.objc_autoreleasePoolPush.restype = ctypes.c_void_p
    objc.objc_autoreleasePoolPop.argtypes = [ctypes.c_void_p]
    objc.objc_autoreleasePoolPop.restype = None
    return objc


@functools.cache
def _message(restype: Any) -> Any:
    """`objc_msgSend` as a function of a receiver and a selector returning `restype`: on arm64 it must be called with
    the prototype of the method it reaches."""
    return ctypes.CFUNCTYPE(restype, ctypes.c_void_p, ctypes.c_void_p)(("objc_msgSend", _objc()))


def _send(restype: Any, receiver: int, selector: str) -> Any:
    """`[receiver selector]` with no arguments, its result as `restype` says."""
    return _message(restype)(receiver, _objc().sel_registerName(selector.encode()))


@contextlib.contextmanager
def _pool() -> Iterator[None]:
    pool = _objc().objc_autoreleasePoolPush()
    try:
        yield
    finally:
        _objc().objc_autoreleasePoolPop(pool)


def metal_device() -> dict[str, Any] | None:
    """The Mac's graphics as Metal says it: {name, limit (bytes Metal lets it hold), unified (its memory is the
    RAM)}; None - no Metal device (not a Mac; a Mac without one). Asked of Metal once a process: none of it changes
    while it runs, and each device Metal makes keeps a little of the memory (M2.2's CI: 1.3 MB in 3000 on a virtual
    Mac)."""
    found = _metal_device()
    return dict(found) if found else None


@functools.cache
def _metal_device() -> dict[str, Any] | None:
    if sys.platform != "darwin":
        return None
    try:
        metal = ctypes.CDLL(METAL)
    except OSError:
        return None
    create = metal.MTLCreateSystemDefaultDevice
    create.argtypes, create.restype = [], ctypes.c_void_p
    with _pool():
        device = create()
        if not device:
            return None
        try:
            text = _send(ctypes.c_void_p, device, "name")
            name = _send(ctypes.c_char_p, text, "UTF8String") if text else b""
            limit = _send(ctypes.c_uint64, device, "recommendedMaxWorkingSetSize")
            unified = _send(ctypes.c_bool, device, "hasUnifiedMemory")
        finally:
            _send(None, device, "release")  # MTLCreateSystemDefaultDevice gives it retained
    return {"name": (name or b"").decode("utf-8", "replace"), "limit": int(limit), "unified": bool(unified)}


# ---------------------------------------------------------------- IOKit


@functools.cache
def _io() -> tuple[ctypes.CDLL, ctypes.CDLL]:
    iokit, cf = ctypes.CDLL(IOKIT), ctypes.CDLL(CORE_FOUNDATION)
    iokit.IOServiceMatching.argtypes = [ctypes.c_char_p]
    iokit.IOServiceMatching.restype = ctypes.c_void_p
    iokit.IOServiceGetMatchingService.argtypes = [ctypes.c_uint32, ctypes.c_void_p]
    iokit.IOServiceGetMatchingService.restype = ctypes.c_uint32
    iokit.IORegistryEntryCreateCFProperty.argtypes = [ctypes.c_uint32, ctypes.c_void_p, ctypes.c_void_p,
                                                      ctypes.c_uint32]  # fmt: skip
    iokit.IORegistryEntryCreateCFProperty.restype = ctypes.c_void_p
    iokit.IOObjectRelease.argtypes = [ctypes.c_uint32]
    iokit.IOObjectRelease.restype = ctypes.c_int
    cf.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
    cf.CFStringCreateWithCString.restype = ctypes.c_void_p
    cf.CFDictionaryGetValue.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    cf.CFDictionaryGetValue.restype = ctypes.c_void_p
    cf.CFNumberGetValue.argtypes = [ctypes.c_void_p, ctypes.c_long, ctypes.c_void_p]
    cf.CFNumberGetValue.restype = ctypes.c_bool
    for name in ("CFGetTypeID", "CFNumberGetTypeID", "CFDictionaryGetTypeID"):
        getattr(cf, name).restype = ctypes.c_ulong
    cf.CFGetTypeID.argtypes = [ctypes.c_void_p]
    cf.CFRelease.argtypes = [ctypes.c_void_p]
    cf.CFRelease.restype = None
    return iokit, cf


@contextlib.contextmanager
def _cf_string(text: str) -> Iterator[int]:
    _, cf = _io()
    made = cf.CFStringCreateWithCString(None, text.encode(), UTF8)
    try:
        yield made
    finally:
        if made:
            cf.CFRelease(made)


def _number(cf: ctypes.CDLL, value: int | None) -> int | None:
    if not value or cf.CFGetTypeID(value) != cf.CFNumberGetTypeID():
        return None
    out = ctypes.c_int64()
    return out.value if cf.CFNumberGetValue(value, SINT64, ctypes.byref(out)) else None


def _property(iokit: ctypes.CDLL, service: int, key: str) -> int | None:
    """A property of the registry entry, created for the caller to release; None - it has none."""
    with _cf_string(key) as name:
        return iokit.IORegistryEntryCreateCFProperty(service, name, None, 0) or None


def gpu_statistics() -> dict[str, int] | None:
    """What the Mac's graphics does now, as its accelerator tells IOKit: {utilization (%), in_use (bytes of memory it
    holds), cores}; None - no accelerator with statistics (not a Mac; a virtual Mac's graphics)."""
    if sys.platform != "darwin":
        return None
    iokit, cf = _io()
    service = iokit.IOServiceGetMatchingService(0, iokit.IOServiceMatching(ACCELERATOR))  # takes the matching
    if not service:
        return None
    try:
        stats = _property(iokit, service, "PerformanceStatistics")
        if stats is None:
            return None
        try:
            if cf.CFGetTypeID(stats) != cf.CFDictionaryGetTypeID():
                return None
            with _cf_string("Device Utilization %") as a, _cf_string("In use system memory") as b:
                utilization = _number(cf, cf.CFDictionaryGetValue(stats, a))
                in_use = _number(cf, cf.CFDictionaryGetValue(stats, b))
        finally:
            cf.CFRelease(stats)
        cores = _property(iokit, service, "gpu-core-count")
        try:
            count = _number(cf, cores)
        finally:
            if cores is not None:
                cf.CFRelease(cores)
    finally:
        iokit.IOObjectRelease(service)
    if utilization is None or in_use is None:
        return None
    return {"utilization": max(0, min(int(utilization), 100)), "in_use": max(int(in_use), 0), "cores": count or 0}


# ---------------------------------------------------------------- the chip as a card


def card(device: dict[str, Any] | None, ram: int, cores: int, macos: str) -> dict[str, Any] | None:
    """The chip as the wizard's card: {name, vendor "apple", vram_gib - what Metal lets the graphics hold, ram_gib -
    all the memory (the same memory), unified, cores, driver - the macOS version}; None - no Metal device with
    memory of the RAM's (Apple Silicon's)."""
    if not device or not device.get("unified") or not device.get("limit"):
        return None
    return {"name": device["name"] or "Apple", "vendor": "apple", "vram_gib": round(device["limit"] / GIB, 1),
            "ram_gib": round(ram / GIB, 1), "unified": True, "cores": cores, "driver": macos}  # fmt: skip


def cards() -> list[dict[str, Any]]:
    """This Mac's chip as one card ([] - not Apple Silicon)."""
    if not here():
        return []
    found = card(metal_device(), sysctl_number("hw.memsize") or 0, (gpu_statistics() or {}).get("cores", 0),
                 platform.mac_ver()[0])  # fmt: skip
    return [found] if found else []
