"""A Mac's programs for the agent (the macOS plan, M5.2в): what hub/programs.py's look finds on a Mac.

A program of a Mac is its .app bundle - in /Applications, the Mac's own /System/Applications, the user's
~/Applications (and one folder deeper: Utilities, a maker's folder), and Finder. Its bundle id is what its windows are
known by (the AppUserModelID of Windows - hub/computer_mac.py gives each window its program's), its executable is
what runs. Its name is the one the user's Mac shows: the bundle's own words in their language (Apple's programs keep
them in an InfoPlist.loctable, others in an .lproj's InfoPlist.strings); its maker - its copyright line. What runs
only in the background (LSBackgroundOnly) is no program a person starts; AFO itself is never offered. A window of a
program no folder holds (one run from Downloads) is offered as its .app; a bare executable's window (python - AFO's
own window too -, java, a tool) is no program of its own, as Windows' HOSTS.
"""

from __future__ import annotations

import logging
import plistlib
import re
from pathlib import Path
from typing import Any
from xml.parsers.expat import ExpatError

from .programs import Found, norm, open_windows, real_version
from .release import BUNDLE_ID

log = logging.getLogger("hub.programs")

FINDER = Path("/System/Library/CoreServices/Finder.app")
NAMES = ("CFBundleDisplayName", "CFBundleName")
YES = (True, 1, "1", "YES", "yes", "true")
# where the person's rights end: what follows the maker's name in a copyright line
RIGHTS = re.compile(r"\s*(?:all rights reserved|все права защищены|some rights reserved)\b.*$",  # i18n: keep
                    re.IGNORECASE)  # fmt: skip
COPYRIGHT = re.compile(r"^(?:\s*(?:copyright|©|\(c\)))+", re.IGNORECASE)
SIGN = re.compile(r"©|\(c\)|\bcopyright\b", re.IGNORECASE)  # the line's own word for it may come first: Greek's
MARKS = re.compile("[\u200e\u200f\u202a-\u202e\u2066-\u2069]")  # the direction marks of a right-to-left line
YEARS = re.compile(r"^\s*\d{4}(?:\s*[-–—]\s*(?:\d{4}|present))?(?:\s*,\s*\d{4})*\s*,?\s*", re.IGNORECASE)
SHORTENED = frozenset({"inc", "co", "ltd", "corp", "jr", "sr"})  # a maker's name ends with its dot: «Apple Inc.»
STRING = re.compile(r'"?([A-Za-z_][\w.]*)"?\s*=\s*"((?:[^"\\]|\\.)*)"\s*;')


def app_folders() -> list[Path]:
    """The folders a Mac's programs are put in."""
    return [Path("/Applications"), Path("/System/Applications"), Path.home() / "Applications"]


def languages() -> list[str]:
    """The user's languages, first first ('ru' of 'ru-UZ'), English last of all: the names a bundle has in them."""
    from .computer_mac import _cf, _py

    found = _py(_cf().CFLocaleCopyPreferredLanguages(), owned=True) or []
    langs = [re.split(r"[-_]", str(lang))[0].lower() for lang in found]
    return list(dict.fromkeys([*langs, "en"]))


def _plist(path: Path) -> dict[str, Any]:
    try:
        found = plistlib.loads(path.read_bytes())
    except OSError, plistlib.InvalidFileException, ValueError, ExpatError:
        return {}
    return found if isinstance(found, dict) else {}


def _strings(path: Path) -> dict[str, str]:
    """An .lproj's InfoPlist.strings: a property list, or the old "key" = "value"; text (UTF-16 as Xcode writes it,
    or UTF-8)."""
    try:
        raw = path.read_bytes()
    except OSError:
        return {}
    if raw.startswith(b"bplist") or raw.lstrip().startswith(b"<?xml"):
        return {k: str(v) for k, v in _plist(path).items() if isinstance(v, str)}
    text = raw.decode("utf-16") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else raw.decode("utf-8", "replace")

    def unescape(value: str) -> str:
        def one(found: re.Match[str]) -> str:
            said = found.group(1)
            if said[0] == "U" and len(said) == 5:
                return chr(int(said[1:], 16))
            return {"n": "\n", "t": "\t"}.get(said, said)

        return re.sub(r"\\(U[0-9A-Fa-f]{4}|.)", one, value)

    return {key: unescape(value) for key, value in STRING.findall(text)}


def _localized(app: Path, langs: list[str]) -> dict[str, str]:
    """The bundle's own words in the first of the user's languages it has: names, copyright."""
    resources = app / "Contents" / "Resources"
    table = _plist(resources / "InfoPlist.loctable") if (resources / "InfoPlist.loctable").is_file() else {}
    for lang in langs:
        for words in (table.get(f"{lang}~mac"), table.get(lang)):  # a Mac's own words before an iPhone's
            if isinstance(words, dict) and any(words.get(k) for k in NAMES):
                return {k: str(v) for k, v in words.items() if isinstance(v, str)}
        words = _strings(resources / f"{lang}.lproj" / "InfoPlist.strings")
        if any(words.get(k) for k in NAMES):
            return words
    return {}


def publisher_of(copyright: str) -> str:
    """The maker in a copyright line: «Copyright © 2026 Apple Inc. All rights reserved.» -> «Apple Inc.»; '' when the
    line is no copyright."""
    text = " ".join(MARKS.sub("", str(copyright or "")).split())
    sign = SIGN.search(text)
    if sign is None:
        return ""
    words = RIGHTS.sub("", YEARS.sub("", COPYRIGHT.sub("", text[sign.start() :]))).split()
    maker: list[str] = []
    for at, word in enumerate(words):  # the maker ends where its sentence does, in whatever language the rest is
        word = word.rstrip("،;")
        ended = word != words[at] or word.endswith(".")
        bare = word.removesuffix(".")
        following = words[at + 1].rstrip(".,،;").casefold() if at + 1 < len(words) else ""
        if not ended or (bare.rstrip(",").casefold() in SHORTENED and following in SHORTENED):
            maker.append(word)  # «Foo Co. Ltd.»: the dot of a shortened word with another after it ends nothing
            continue
        maker.append(word if bare.rstrip(",").casefold() in SHORTENED else bare)
        break
    return " ".join(maker).strip(" ,")


def mac_app(app: Path, langs: list[str], kind: str = "desktop") -> Found | None:
    """A program of a Mac from its .app; None - not one a person starts (only in the background, nothing to run)."""
    info = _plist(app / "Contents" / "Info.plist")
    executable = str(info.get("CFBundleExecutable") or "")
    exe = app / "Contents" / "MacOS" / executable
    if not executable or not exe.is_file() or info.get("LSBackgroundOnly") in YES:
        return None
    bundle_id = str(info.get("CFBundleIdentifier") or "")
    words = _localized(app, langs)
    name = next((str(said) for said in (*(words.get(k) for k in NAMES), *(info.get(k) for k in NAMES))
                 if isinstance(said, str) and said.strip()), app.stem)  # fmt: skip
    copyright = words.get("NSHumanReadableCopyright") or str(info.get("NSHumanReadableCopyright") or "")
    version = real_version(str(info.get("CFBundleShortVersionString") or info.get("CFBundleVersion") or ""))
    key = f"aumid:{bundle_id.lower()}" if bundle_id else f"exe:{norm(str(exe))}"
    return Found(key, " ".join(name.split()), kind, exe=str(exe), folder=str(app), aumid=bundle_id,
                 publisher=publisher_of(copyright), version=version)  # fmt: skip


def app_of(exe: str) -> Path | None:
    """The .app an executable is the program of (…/X.app/Contents/MacOS/x); None - a bare executable."""
    path = Path(exe)
    app = path.parent.parent.parent
    if path.parent.name == "MacOS" and path.parent.parent.name == "Contents" and app.suffix == ".app":
        return app
    return None


def app_bundles() -> list[Path]:
    """The .app bundles of the programs' folders and one folder deeper, then Finder."""
    out: list[Path] = []
    for folder in app_folders():
        if folder.is_dir():
            out += sorted(folder.glob("*.app")) + sorted(p for p in folder.glob("*/*.app") if p.parent.suffix != ".app")
    return [*out, FINDER]


def from_mac_windows(windows: list[dict[str, Any]], found: list[Found], langs: list[str]) -> list[Found]:
    """The windows open now of programs the look did not find: each as its .app, once; a bare executable's - none."""
    exes = {norm(f.exe) for f in found if f.exe}
    aumids = {f.aumid.lower() for f in found if f.aumid}
    out: dict[str, Found] = {}
    for window in windows:
        exe, aumid = str(window.get("exe") or ""), str(window.get("aumid") or "")
        if not exe or norm(exe) in exes or (aumid and aumid.lower() in aumids):
            continue
        app = app_of(exe)
        program = mac_app(app, langs, "window") if app is not None else None
        if program is not None and program.aumid != BUNDLE_ID:
            out.setdefault(program.key, program)
    return list(out.values())


def scan_mac() -> list[Found]:
    """One look at a Mac's programs: its folders' .app bundles, then the windows of programs they do not hold."""
    langs = languages()
    found: dict[str, Found] = {}
    for app in app_bundles():
        program = mac_app(app, langs)
        if program is not None and program.aumid != BUNDLE_ID:
            found.setdefault(program.key, program)
    out = list(found.values())
    try:  # without «Accessibility» the windows are not seen: the folders' programs are still found
        out += from_mac_windows(open_windows(), out, langs)
    except Exception as exc:
        log.warning("programs: the open windows were not read: %s", exc)
    return out
