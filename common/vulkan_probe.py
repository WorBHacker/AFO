"""Which graphics devices Vulkan sees, and the version each speaks (stage 67.1): asked of the loader as an engine
would ask it - vkCreateInstance, vkEnumeratePhysicalDevices, vkGetPhysicalDeviceProperties - through ctypes, nothing
installed. It loads every graphics driver's Vulkan part into the process that asks, and an old driver may fall over
in there: so it runs in a child process of its own (common.hardware.vulkan_devices), which writes what it found into
the file it is given - stdout is no one's under pythonw.

`python -m common.vulkan_probe <file>`: [{name, vendor (nvidia | amd | intel | other), type (discrete | integrated |
virtual | cpu | other), api "1.3"}]; no loader or no devices - [].
"""

from __future__ import annotations

import ctypes
import json
import sys
from typing import Any

VENDORS = {0x10DE: "nvidia", 0x1002: "amd", 0x8086: "intel"}
TYPES = {1: "integrated", 2: "discrete", 3: "virtual", 4: "cpu"}
API_1_0 = 1 << 22  # VK_MAKE_API_VERSION(0, 1, 0, 0): an instance any loader makes; each device says its own
PROPERTIES = 1024  # VkPhysicalDeviceProperties is 824 bytes on 64-bit; its first fields are all that is read


class _AppInfo(ctypes.Structure):  # VkApplicationInfo
    _fields_ = [("sType", ctypes.c_int), ("pNext", ctypes.c_void_p), ("pApplicationName", ctypes.c_char_p),
                ("applicationVersion", ctypes.c_uint32), ("pEngineName", ctypes.c_char_p),
                ("engineVersion", ctypes.c_uint32), ("apiVersion", ctypes.c_uint32)]  # fmt: skip


class _CreateInfo(ctypes.Structure):  # VkInstanceCreateInfo
    _fields_ = [("sType", ctypes.c_int), ("pNext", ctypes.c_void_p), ("flags", ctypes.c_uint32),
                ("pApplicationInfo", ctypes.POINTER(_AppInfo)), ("enabledLayerCount", ctypes.c_uint32),
                ("ppEnabledLayerNames", ctypes.c_void_p), ("enabledExtensionCount", ctypes.c_uint32),
                ("ppEnabledExtensionNames", ctypes.c_void_p)]  # fmt: skip


def devices() -> list[dict[str, Any]]:
    try:
        vk = ctypes.WinDLL("vulkan-1.dll") if sys.platform == "win32" else ctypes.CDLL("libvulkan.so.1")
    except OSError:
        return []
    app = _AppInfo(0, None, b"AFO", 1, b"AFO", 1, API_1_0)
    info = _CreateInfo(1, None, 0, ctypes.pointer(app), 0, None, 0, None)
    instance = ctypes.c_void_p()
    if vk.vkCreateInstance(ctypes.byref(info), None, ctypes.byref(instance)) != 0:
        return []
    try:
        count = ctypes.c_uint32()
        if vk.vkEnumeratePhysicalDevices(instance, ctypes.byref(count), None) not in (0, 5) or not count.value:
            return []
        handles = (ctypes.c_void_p * count.value)()
        if vk.vkEnumeratePhysicalDevices(instance, ctypes.byref(count), handles) not in (0, 5):  # 5: VK_INCOMPLETE
            return []
        found = []
        for handle in handles[: count.value]:
            raw = ctypes.create_string_buffer(PROPERTIES)
            vk.vkGetPhysicalDeviceProperties(ctypes.c_void_p(handle), raw)
            api, _driver, vendor, _device, kind = (int.from_bytes(raw.raw[n : n + 4], "little")
                                                   for n in range(0, 20, 4))  # fmt: skip
            name = raw.raw[20:276].split(b"\0", 1)[0].decode("utf-8", "replace")
            found.append({"name": name, "vendor": VENDORS.get(vendor, "other"), "type": TYPES.get(kind, "other"),
                          "api": f"{api >> 22 & 0x7F}.{api >> 12 & 0x3FF}"})  # fmt: skip
        return found
    finally:
        vk.vkDestroyInstance(instance, None)


def main() -> None:
    found = devices()
    if len(sys.argv) > 1:
        with open(sys.argv[1], "w", encoding="utf-8") as out:
            json.dump(found, out)
    else:
        print(json.dumps(found))


if __name__ == "__main__":
    main()
