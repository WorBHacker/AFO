"""The words people read, in their language (step 10.5). Russian is the source: the text in the code, as written.
Every other language is a catalog, common/locale/<code>.json, from each Russian text to its translation; a text the
catalog lacks stays Russian (tests/test_i18n.py makes sure none does).

- tr("Удалить «{name}»?", name=x): the text in the current language, then its fields (str.format, only when given).
- plural(n, "файл", "файла", "файлов"): the word for n. A catalog keeps a language's forms in one entry under
  "файл|файла|файлов" - English: "file|files".
- N_("..."): marks a text kept in a constant; it is translated where it is shown, with tr() - the language is chosen
  after the modules are imported.
- QML: qsTr("...") through the same catalog (app/ui/translator.py).

The language: LOCALCHAT_LANGUAGE, else the person's choice (Settings: the window keeps it, the hub a copy), else the
installer's (installer/afo.iss), else the first of Windows' preferred languages AFO speaks, else English."""

from __future__ import annotations

import json
import os
import sys
from functools import cache
from pathlib import Path

LANGUAGES = {"ru": "Русский", "en": "English"}  # each in its own words, whatever the window's  # i18n: keep
SOURCE = "ru"
FALLBACK = "en"
ENV = "LOCALCHAT_LANGUAGE"
LOCALE = Path(__file__).with_name("locale")
INSTALLER_KEY = r"Software\AFO"  # HKCU: the "Language" the installer was run in

_language = SOURCE


@cache
def catalog(code: str) -> dict[str, str]:
    path = LOCALE / f"{code}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def language() -> str:
    return _language


def set_language(code: str) -> str:
    global _language
    if code not in LANGUAGES:
        raise ValueError(f"AFO does not speak {code!r}")
    _language = code
    return code


def tr(text: str, /, **fields: object) -> str:
    if _language != SOURCE:
        text = catalog(_language).get(text) or text
    return text.format(**fields) if fields else text


def in_context(context: str, text: str) -> str:
    """The catalog's key of a text that means two things - qsTr("Свернуть", "window") - as gettext keeps it."""
    return f"{context}\x04{text}"


def tr_in(context: str, text: str, /, **fields: object) -> str:
    """tr() of a text that means two things, as qsTr("Свернуть", "window") in QML: the tray's «Выход» is Exit, a
    price's «Выход» is its output (found at release 0.1.11) - each its own key; without it, the plain text's."""
    if _language != SOURCE:
        words = catalog(_language)
        text = words.get(in_context(context, text)) or words.get(text) or text
    return text.format(**fields) if fields else text


def decimal(number: str) -> str:
    """A number's decimal point as the language writes it: «1,5 ГБ», «$0,02» in Russian; 1.5 GB, $0.02 in English."""
    return number.replace(".", ",") if _language == "ru" else number


def N_(text: str) -> str:
    return text


def plural(n: int, one: str, few: str, many: str) -> str:
    """Russian: 1 сообщение, 2 сообщения, 5 сообщений, 21 сообщение; other languages - the catalog's forms."""
    if _language != SOURCE:
        forms = catalog(_language).get(f"{one}|{few}|{many}")
        if forms:
            single, other = forms.split("|")
            return single if n == 1 else other
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def speaks(tag: str | None) -> str | None:
    """'ru-RU', 'en_US.UTF-8', 'en' -> the language AFO speaks, or None."""
    code = (tag or "").replace("_", "-").split("-")[0].split(".")[0].lower()
    return code if code in LANGUAGES else None


def chosen(saved: str | None = None) -> str:
    """The language to speak: see the module's docstring."""
    for found in (os.environ.get(ENV), saved):
        if speaks(found):
            return speaks(found)
    for tag in (installer_choice(), *preferred_languages()):
        if speaks(tag):
            return speaks(tag)
    return FALLBACK


def installer_choice() -> str | None:
    """The language the installer was run in (installer/afo.iss writes it)."""
    if sys.platform != "win32":
        return None
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, INSTALLER_KEY) as key:
            return str(winreg.QueryValueEx(key, "Language")[0])
    except OSError:
        return None


def preferred_languages() -> list[str]:
    """The person's display languages in their order, as Windows keeps them ('ru-RU', 'en-US') - a Mac in its
    settings (AppleLanguages; the macOS plan, M1.5), LANG elsewhere: a Mac's program started from Finder or at login
    has no LANG."""
    if sys.platform == "darwin":
        return _mac_languages() or _lang()
    if sys.platform != "win32":
        return _lang()
    import ctypes
    from ctypes import wintypes

    count, size = wintypes.ULONG(0), wintypes.ULONG(0)
    kernel = ctypes.windll.kernel32
    names = 0x8  # MUI_LANGUAGE_NAME
    if not kernel.GetUserPreferredUILanguages(names, ctypes.byref(count), None, ctypes.byref(size)):
        return []
    buffer = ctypes.create_unicode_buffer(size.value)
    if not kernel.GetUserPreferredUILanguages(names, ctypes.byref(count), buffer, ctypes.byref(size)):
        return []
    return [tag for tag in buffer[: size.value].split("\0") if tag]


def _lang() -> list[str]:
    found = os.environ.get("LC_ALL") or os.environ.get("LANG")
    return [found] if found else []


def _mac_languages() -> list[str]:
    """CoreFoundation's preferred languages ('ru-UZ', 'en-UZ'); [] - not read."""
    import ctypes
    import ctypes.util

    try:
        cf = ctypes.CDLL(ctypes.util.find_library("CoreFoundation"))
    except OSError:
        return []
    cf.CFLocaleCopyPreferredLanguages.restype = ctypes.c_void_p
    cf.CFArrayGetCount.argtypes, cf.CFArrayGetCount.restype = [ctypes.c_void_p], ctypes.c_long
    cf.CFArrayGetValueAtIndex.argtypes = [ctypes.c_void_p, ctypes.c_long]
    cf.CFArrayGetValueAtIndex.restype = ctypes.c_void_p
    cf.CFStringGetCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32]
    cf.CFStringGetCString.restype = ctypes.c_bool
    cf.CFRelease.argtypes = [ctypes.c_void_p]
    languages = cf.CFLocaleCopyPreferredLanguages()
    if not languages:
        return []
    found = []
    try:
        for i in range(cf.CFArrayGetCount(languages)):
            tag = ctypes.create_string_buffer(64)
            if cf.CFStringGetCString(cf.CFArrayGetValueAtIndex(languages, i), tag, len(tag), 0x08000100):  # UTF-8
                found.append(tag.value.decode())
    finally:
        cf.CFRelease(languages)
    return found
