"""AFO's installer (step 10.4c, Q16): the embeddable Python and the libraries at their tested versions, the wizard
(installer/afo.iss) in step with the program, the icon, and the agent's scripts' Python taken from the embedded one.
A Mac's AFO.app and its disk image (the macOS plan, M4.1): its Python pinned, the launcher, Info.plist, the icon, the
libraries cut to Apple's chip, the ad hoc signature and the .dmg - the Mac's own tools (clang, ditto, codesign,
hdiutil, iconutil) run for real. Nothing is downloaded and Inno Setup is not run here: the build itself is checked by
hand (docs/journal.md)."""

import contextlib
import io
import json
import os
import plistlib
import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path

import pytest
from packaging.requirements import Requirement

from common import mac_hardware
from hub import appcontainer, autostart
from installer import build

ROOT = Path(__file__).resolve().parent.parent
MAC = sys.platform == "darwin"
# the program's Qt files on this system (M4.1): Windows' DLLs in the program's folder, a Mac's frameworks in AFO.app
QT_HERE = (
    {"player": build.PLAYER, "licence": build.FFMPEG_LICENSE, "essentials": "PySide6/Qt6Quick.dll",
     "ffmpeg": r"\b(?:av|sw)\w+-\d+\.dll", "ffmpeg_prefix": ("av", "sw"), "avutil": "PySide6/avutil-61.dll",
     "module": "PySide6/{}.pyd"}
    if sys.platform == "win32"
    else {"player": build.MAC_PLAYER, "licence": build.MAC_FFMPEG_LICENSE,
          "essentials": "PySide6/Qt/lib/QtQuick.framework/Versions/A/QtQuick",
          "ffmpeg": r"\blib(?:av|sw)\w+\.\d+\.dylib", "ffmpeg_prefix": ("libav", "libsw"),
          "avutil": "PySide6/Qt/lib/libavutil.61.dylib", "module": "PySide6/{}.abi3.so"}
)  # fmt: skip


def name(requirement: str) -> str:
    return re.split(r"[<>=!~\[; ]", requirement, maxsplit=1)[0].lower().replace("_", "-")


def test_the_programs_libraries_at_their_tested_versions():
    """The hub's and the window's libraries, each pinned by requirements.lock; the dev tools stay out."""
    names = {name(r) for r in build.requirements()}
    assert {"pyside6-essentials", "pyside6-addons", "fastapi", "uvicorn", "tree-sitter", "pywinpty", "pyte",
            "markdown-it-py"} <= names  # fmt: skip
    assert not names & {"ruff", "pytest", "pip-audit", "httpx2"}
    pinned = build.pins()
    assert all("==" in p and not p.startswith(("#", "-")) for p in pinned)
    assert names <= {name(p) for p in pinned}  # pip takes exactly the versions the tests ran with
    assert build.PYTHON.rsplit(".", 1)[0] == f"{sys.version_info.major}.{sys.version_info.minor}"  # the wheels' Python


WINDOWS_ONLY = {"pywinpty", "comtypes", "pywin32", "pywin32-ctypes", "colorama"}  # no macOS builds, or Windows' alone


def locked(lock: Path) -> dict[str, str]:
    return {name(pin): pin.split("==", 1)[1] for pin in build.pins(lock)}


def test_the_mac_has_its_own_lock_at_the_same_versions():
    """macOS's libraries are pinned by requirements-macos.lock, frozen on a Mac (M1.1, the user's word 2026-12-04:
    «Да, два замка»): every library of the program a Mac takes - pyproject.toml marks off Windows' own - is in it, none
    of Windows' own is, and a library both systems use is at one version: one moved on one side alone fails here."""
    windows, mac = locked(ROOT / "requirements.lock"), locked(ROOT / "requirements-macos.lock")
    asked = [Requirement(r) for r in build.requirements()]
    on_mac = {name(r.name) for r in asked if r.marker is None or r.marker.evaluate({"sys_platform": "darwin"})}
    assert {"pywinpty", "comtypes"} <= {name(r.name) for r in asked} - on_mac
    assert on_mac <= mac.keys()
    assert not mac.keys() & WINDOWS_ONLY
    # AFO.app takes wheels only, but for a library with none for this Python on a Mac (M4.1: watchdog 6.0.0 has wheels
    # up to 3.13 - its fsevents part is built by clang, as pip built it for the tests' .venv): pinned by the lock too
    assert build.MAC_FROM_SOURCE == ("watchdog",) and set(build.MAC_FROM_SOURCE) <= on_mac & mac.keys()
    assert {lib: (windows[lib], mac[lib]) for lib in windows.keys() & mac.keys() if windows[lib] != mac[lib]} == {}


def test_the_embedded_python_finds_the_code_from_anywhere():
    """The login value runs `pythonw -m hub` from any folder: the path file names AFO's code one level up."""
    assert build.pth("python314.zip").splitlines() == ["python314.zip", ".", "Lib\\site-packages", "..", "import site"]


def test_a_download_is_kept_only_with_its_sha256(tmp_path):
    import hashlib

    good = hashlib.sha256(b"python").hexdigest()
    opened = []

    def opener(url):
        opened.append(url)
        return io.BytesIO(b"python")

    got = build.fetch("https://example.org/f/python-embed.zip", good, tmp_path, opener=opener)
    assert got == tmp_path / "python-embed.zip" and got.read_bytes() == b"python"
    assert build.fetch("https://example.org/f/python-embed.zip", good, tmp_path, opener=opener) == got
    assert len(opened) == 1  # kept: not downloaded again
    with pytest.raises(build.BuildError, match="sha256"):
        build.fetch("https://example.org/f/other.zip", "0" * 64, tmp_path, opener=opener)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["python-embed.zip"]  # nothing of the wrong file is left


@pytest.mark.skipif(sys.platform not in ("win32", "darwin"), reason="the program's Qt files: Windows' DLLs, a Mac's")
def test_the_program_takes_only_the_players_files_of_pyside6_addons(tmp_path):
    """48.12: the window plays a video with Qt Multimedia, which comes only in PySide6-Addons (100 MiB, 1200 files) -
    the program keeps the player's files of it (QML's module, the FFmpeg backend, FFmpeg's libraries), the rest goes,
    with the folders left empty, but not what Essentials' RECORD names too (PySide6/__init__.py finds Qt's DLLs: the
    first build without it failed «DLL load failed while importing QtCore»); FFmpeg's licence (LGPL 2.1+) lies beside
    Addons' own, naming its libraries. The files are the Addons and Essentials the tests run with, as their RECORDs
    name them. A Mac's AFO.app (M4.1) keeps its own list - Qt's frameworks, FFmpeg's .dylib (Addons' copies under a
    longer name go: nothing loads them) - and FFmpeg's licence names a Mac's libraries and how Qt built them."""
    import PySide6

    player = QT_HERE["player"]
    real = Path(PySide6.__file__).resolve().parent.parent
    info = next(real.glob(f"{build.ADDONS}-*.dist-info"))
    assert info.name == f"{build.ADDONS}-{PySide6.__version__}.dist-info"  # the one requirements.lock pins
    essentials = next(real.glob("pyside6_essentials-*.dist-info"))
    record = (info / "RECORD").read_text(encoding="utf-8")
    names = [line.split(",", 1)[0] for line in record.splitlines() if line]
    assert set(player) <= set(names) and all((real / name).is_file() for name in player)
    site = tmp_path / "site-packages"
    for name in names:  # Addons as pip put it, each file empty but the RECORD
        (site / name).parent.mkdir(parents=True, exist_ok=True)
        (site / name).write_bytes(b"")
    (site / info.name / "RECORD").write_bytes(record.encode("utf-8"))
    (site / essentials.name).mkdir()
    (site / essentials.name / "RECORD").write_bytes((essentials / "RECORD").read_bytes())
    shared = sorted({line.split(",", 1)[0] for line in (essentials / "RECORD").read_text(encoding="utf-8").splitlines()}
                    & set(names))  # fmt: skip
    assert "PySide6/__init__.py" in shared
    (site / QT_HERE["essentials"]).parent.mkdir(parents=True, exist_ok=True)
    (site / QT_HERE["essentials"]).write_bytes(b"")  # Essentials' - not Addons' to take away
    build.player_only(site, player, QT_HERE["licence"])
    left = sorted(p.relative_to(site).as_posix() for p in site.rglob("*") if p.is_file())
    licence = f"{info.name}/licenses/ffmpeg-license.txt"
    assert [n for n in left if not n.startswith((f"{info.name}/", f"{essentials.name}/"))] == sorted(
        [*player, *shared, QT_HERE["essentials"]])  # fmt: skip
    assert licence in left and not (site / "PySide6" / "qml" / "QtQuick3D").exists()  # no empty folders
    assert not (site / "PySide6" / "Qt" / "qml" / "QtQuick3D").exists()
    kept = [line.split(",", 1)[0] for line in (site / info.name / "RECORD").read_text(encoding="utf-8").splitlines()]
    assert sorted(n for n in kept if not n.startswith(f"{info.name}/")) == sorted([*player, *shared])
    text = (site / licence).read_text(encoding="utf-8")
    ffmpeg = sorted(Path(n).name for n in player if Path(n).name.startswith(QT_HERE["ffmpeg_prefix"]))
    assert len(ffmpeg) == 5 and re.findall(QT_HERE["ffmpeg"], text.split("\n\n")[1]) == ffmpeg  # by these names
    assert "GNU LESSER GENERAL PUBLIC LICENSE" in text and "Version 2.1" in text
    assert "LGPL version 2.1 or later" in (real / QT_HERE["avutil"]).read_bytes().decode("latin-1")
    for file in (build.FFMPEG_LICENSE, build.MAC_FFMPEG_LICENSE):
        file.read_bytes().decode("ascii")  # plain text, as the other licences
    if MAC:  # how Qt built FFmpeg for a Mac, as its arm64 library says it
        import ctypes

        avutil = ctypes.CDLL(str(real / QT_HERE["avutil"]))
        for function in ("av_version_info", "avutil_configuration"):
            getattr(avutil, function).restype = ctypes.c_char_p
        version = avutil.av_version_info().decode()
        assert f"FFmpeg n{version} " in text and f"ffmpeg-{version}.tar.xz" in text
        assert " ".join(avutil.avutil_configuration().decode().split()) in " ".join(text.split("\n\n")[2].split())


@pytest.mark.skipif(sys.platform not in ("win32", "darwin"), reason="the program's Qt files: Windows' DLLs, a Mac's")
def test_each_qt_module_the_programs_code_imports_is_in_the_program():
    """48.12.7: the window draws a video's frames itself (app/ui/video_surface.py - VideoOutput draws with the card's
    shaders, and the window's software scene graph drew nothing of it), and that takes Qt Multimedia's Python module,
    which only Addons has - the player's files of 48.12.1 left it out («the window's code plays nothing itself»). Each
    PySide6 module the hub's and the window's code imports is Essentials' or one the program keeps of Addons - on
    Windows and in a Mac's AFO.app (M4.1)."""
    import PySide6

    real = Path(PySide6.__file__).resolve().parent.parent
    essentials = next(real.glob("pyside6_essentials-*.dist-info"))
    has = {line.split(",", 1)[0] for line in (essentials / "RECORD").read_text(encoding="utf-8").splitlines()}
    has |= set(QT_HERE["player"])
    code = [p for part in build.CODE for p in (build.ROOT / part).rglob("*.py")]
    pattern = re.compile(r"^\s*(?:from|import) PySide6\.(Qt\w+)", re.M)
    imported = {m for p in code for m in pattern.findall(p.read_text("utf-8"))}
    assert {"QtCore", "QtQuick", "QtMultimedia"} <= imported
    assert sorted(m for m in imported if QT_HERE["module"].format(m) not in has) == []


@pytest.mark.skipif(not MAC, reason="a Mac's player: what its files load")
def test_a_macs_player_has_every_library_its_files_load():
    """M4.1: the player's files of a Mac load Qt's frameworks and FFmpeg's libraries by @rpath and @loader_path - each
    one they name is Essentials', shiboken6's or the player's own: none is left out of AFO.app."""
    import PySide6

    real = Path(PySide6.__file__).resolve().parent.parent
    kept = {Path(n).name for n in build.MAC_PLAYER}
    for library in ("pyside6_essentials", "shiboken6"):
        record = next(real.glob(f"{library}-*.dist-info")) / "RECORD"
        kept |= {Path(line.split(",", 1)[0]).name for line in record.read_text(encoding="utf-8").splitlines()}
    loaded = set()
    for name in build.MAC_PLAYER:
        if name.endswith((".so", ".dylib")) or "/Versions/A/Qt" in name:
            said = subprocess.run(["otool", "-arch", "arm64", "-L", str(real / name)], capture_output=True, text=True,
                                  check=True).stdout  # fmt: skip
            loaded |= {Path(m).name for m in re.findall(r"^\s+@(?:rpath|loader_path)/(\S+)", said, re.M)}
    assert {"QtMultimedia", "libavformat.63.dylib", "libavcodec.63.dylib", "QtQuick"} <= loaded
    assert sorted(loaded - kept) == []


def test_a_macs_python_is_the_tests_own_pinned_by_its_sha256():
    """M4.1: AFO.app brings its own Python - python-build-standalone's CPython for Apple's chip, the build uv puts in
    for the tests (`uv python install 3.14.7`: the developer's and CI's .venv), the version the build insists on -
    from its GitHub release, kept only with the sha256 the release's SHA256SUMS lists."""
    assert build.MAC_PYTHON.startswith("https://github.com/astral-sh/python-build-standalone/releases/download/")
    assert f"/cpython-{build.PYTHON}%2B" in build.MAC_PYTHON
    assert build.MAC_PYTHON.endswith("-aarch64-apple-darwin-install_only_stripped.tar.gz")
    assert re.fullmatch(r"[0-9a-f]{64}", build.MAC_PYTHON_SHA256)
    if MAC:
        assert "/uv/python/cpython-3.14.7-macos-aarch64-none" in sys.base_prefix  # the tests' own Python is that build


def test_a_macs_python_leaves_out_what_the_program_never_runs(tmp_path):
    """M4.1: of python-build-standalone's Python AFO.app takes what Windows' embeddable Python has - the interpreter,
    the standard library - not its other commands, C headers, Tcl/Tk with IDLE or pip. The shared libpython stays
    (M5.4д): the window's Python runs inside the launcher; python3.14 has Python inside for the hub and scripts."""
    home = tmp_path / "python"
    lib = home / "lib" / "python3.14"
    kept = ["bin/python3.14", "lib/libpython3.14.dylib", "lib/python3.14/os.py", "lib/python3.14/json/__init__.py",
            "lib/python3.14/venv/__init__.py", "lib/python3.14/lib-dynload/_dbm.cpython-314-darwin.so",
            "lib/python3.14/site-packages/README.txt"]  # fmt: skip
    gone = ["bin/idle3.14", "bin/pip3", "bin/pydoc3.14", "bin/python3.14-config", "include/python3.14/Python.h",
            "share/man/man1/python3.1", "lib/pkgconfig/python3.pc", "lib/libtcl9.0.dylib",
            "lib/libtcl9tk9.0.dylib", "lib/tcl9.0/init.tcl", "lib/tk9.0/tk.tcl", "lib/itcl4.3.8/itcl.tcl",
            "lib/thread3.0.6/pkgIndex.tcl", "lib/tcl9/9.0/msgcat.tm", "lib/python3.14/idlelib/idle.py",
            "lib/python3.14/tkinter/__init__.py", "lib/python3.14/turtledemo/__main__.py",
            "lib/python3.14/ensurepip/__init__.py", "lib/python3.14/lib-dynload/_tkinter.cpython-314-darwin.so",
            "lib/python3.14/site-packages/pip/__init__.py",
            "lib/python3.14/site-packages/pip-26.2.1.dist-info/RECORD"]  # fmt: skip
    for name in kept + gone:
        (home / name).parent.mkdir(parents=True, exist_ok=True)
        (home / name).write_bytes(b"x")
    for link, target in (("python3", "python3.14"), ("python", "python3.14"), ("idle3", "idle3.14")):
        if os.name == "nt":  # Windows makes links only with the developer's right: a file in their place
            (home / "bin" / link).write_bytes(b"x")
        else:
            (home / "bin" / link).symlink_to(target)
    build.trim_python(home)
    left = sorted(p.relative_to(home).as_posix() for p in home.rglob("*") if p.is_file() or p.is_symlink())
    assert left == sorted(kept)
    assert sorted(p.name for p in home.iterdir()) == ["bin", "lib"] and lib.is_dir()


def test_a_macs_app_tells_the_mac_its_name_version_icon_and_languages():
    """M4.1: AFO.app's Info.plist - its executable (the launcher), its icon, its version (the code's), the macOS it
    needs (PySide6's wheels: 14), Retina; the languages AFO speaks, so the Mac's own dialogs follow the system's."""
    from common import __version__, i18n

    info = build.info_plist(__version__)
    assert plistlib.loads(plistlib.dumps(info)) == info
    assert info["CFBundleExecutable"] == build.LAUNCHER == "AFO" and info["CFBundlePackageType"] == "APPL"
    assert info["CFBundleName"] == info["CFBundleDisplayName"] == "AFO"
    assert info["CFBundleIconFile"] == build.MAC_ICON == "afo.icns"
    assert info["CFBundleShortVersionString"] == info["CFBundleVersion"] == __version__
    assert info["CFBundleIdentifier"] == build.BUNDLE_ID and re.fullmatch(r"[a-z]+(\.[a-z]+)+", build.BUNDLE_ID)
    assert info["LSMinimumSystemVersion"] == build.MIN_MACOS and info["NSHighResolutionCapable"] is True
    assert sorted(info["CFBundleLocalizations"]) == sorted(i18n.LANGUAGES)


def program_libraries() -> dict[str, str]:
    """name -> the .dist-info folder of each library the program installs (pyproject's hub and app, and what they
    need, on this system), as the tests have them."""
    from importlib import metadata

    found: dict[str, str] = {}
    todo = [Requirement(r) for r in build.requirements()]
    while todo:
        asked = todo.pop()
        key = name(asked.name)
        if key in found or (asked.marker is not None and not asked.marker.evaluate({"extra": ""})):
            continue
        dist = metadata.distribution(asked.name)
        found[key] = str(dist._path)  # type: ignore[attr-defined]
        todo.extend(Requirement(r) for r in dist.requires or [])
    return found


@pytest.mark.skipif(not MAC, reason="a Mac's wheels")
def test_a_macs_app_asks_for_the_macos_its_libraries_need():
    """M4.1: LSMinimumSystemVersion is the newest macOS any of the program's wheels asks for (PySide6 6.12: 14.0) -
    a Mac older than that is told so by Finder, not by a crash of Qt."""
    libraries = program_libraries()
    assert {"pyside6-essentials", "fastapi", "tree-sitter"} <= libraries.keys() and "pywinpty" not in libraries
    tags = [Path(folder, "WHEEL").read_text(encoding="utf-8") for folder in libraries.values()]
    need = max(tuple(int(v) for v in m) for tag in tags for m in re.findall(r"macosx_(\d+)_(\d+)_", tag))
    assert need == tuple(int(v) for v in build.MIN_MACOS.split("."))


def test_the_macs_icon_has_every_size_finder_asks_for(tmp_path):
    """M4.1: AFO.app's icon - an .icns of PNG frames: 16 to 512 pixels and Retina's twice as many (the logo is 512);
    a Mac's iconutil reads it back."""
    from PySide6.QtWidgets import QApplication

    from app.ui import brand

    _app = QApplication.instance() or QApplication([])
    data = brand.icns()
    assert data[:4] == b"icns" and struct.unpack(">I", data[4:8])[0] == len(data)
    entries, at = {}, 8
    while at < len(data):
        kind, size = data[at : at + 4].decode("ascii"), struct.unpack(">I", data[at + 4 : at + 8])[0]
        entries[kind], at = data[at + 8 : at + size], at + size
    assert at == len(data)
    assert all(frame[:8] == b"\x89PNG\r\n\x1a\n" for frame in entries.values())
    sides = {kind: struct.unpack(">II", frame[16:24]) for kind, frame in entries.items()}  # PNG's IHDR
    assert sides == {"icp4": (16, 16), "icp5": (32, 32), "ic11": (32, 32), "ic12": (64, 64), "ic07": (128, 128),
                     "ic13": (256, 256), "ic08": (256, 256), "ic14": (512, 512), "ic09": (512, 512)}  # fmt: skip
    if MAC:  # the Mac reads it: iconutil gives the icon set back
        (tmp_path / "afo.icns").write_bytes(data)
        subprocess.run(["iconutil", "--convert", "iconset", "--output", str(tmp_path / "afo.iconset"),
                        str(tmp_path / "afo.icns")], check=True, capture_output=True)  # fmt: skip
        names = {p.name for p in (tmp_path / "afo.iconset").iterdir()}
        assert {"icon_16x16.png", "icon_16x16@2x.png", "icon_32x32.png", "icon_128x128.png", "icon_256x256.png",
                "icon_256x256@2x.png", "icon_512x512.png"} <= names  # fmt: skip


def skeleton(app: Path, version: str = "9.9.9") -> Path:
    """AFO.app's frame: Info.plist, the launcher built from its source, a Python in Contents/Resources (a copy of a
    system program: a Mach-O file) and its link in Contents/MacOS, as the build lays them out."""
    macos, resources = app / "Contents" / "MacOS", app / "Contents" / "Resources"
    (resources / "python" / "bin").mkdir(parents=True)
    macos.mkdir()
    (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps(build.info_plist(version)))
    build.launcher(macos / build.LAUNCHER)
    (resources / "python" / "bin" / "python3.14").write_bytes(Path("/usr/bin/true").read_bytes())
    (resources / "python" / "bin" / "python3.14").chmod(0o755)
    (macos / "python").symlink_to(Path("..", "Resources", "python", "bin", "python3.14"))
    (resources / "app").mkdir()
    (resources / "app" / "__main__.py").write_text("print('AFO')\n", encoding="utf-8")
    return app


@pytest.mark.skipif(not MAC, reason="a Mac's launcher (clang)")
def test_the_launcher_runs_the_programs_python_from_its_folder(tmp_path):
    """M4.1: a Mac starts an app by one file in Contents/MacOS, with no arguments of its own - AFO.app's is a launcher
    (installer/mac_launcher.c): the Python beside it, by its path in Contents/MacOS (so the Mac takes the process for
    AFO.app), runs `-m app` with the launcher's arguments, in Contents/Resources (AFO's code: the shortcut's folder
    on Windows) - its exit code is the launcher's; the old Finder's -psn_ argument is not passed on. No Python: said.
    Without libpython beside the Python (M5.4д) the Python is run as a program of its own (exec), said in words - AFO
    works, its icon may be missing from the menu bar."""
    app = skeleton(tmp_path / "A b" / "AFO.app")
    macos = app / "Contents" / "MacOS"
    (macos / "python").unlink()
    (macos / "python").write_text('#!/bin/sh\necho "$0"\nprintf "[%s]" "$@"\necho\npwd -P\nexit 7\n', encoding="utf-8")
    (macos / "python").chmod(0o755)
    done = subprocess.run([str(macos / "AFO"), "--tray", "-psn_0_12345", "a b"], capture_output=True, text=True,
                          cwd=tmp_path)  # fmt: skip
    assert done.returncode == 7, done.stderr
    assert done.stdout.splitlines() == [str(macos / "python"), "[-m][app][--tray][a b]",
                                        os.path.realpath(app / "Contents" / "Resources")]  # fmt: skip
    assert "libpython3.14.dylib" in done.stderr and "the menu bar" in done.stderr, done.stderr
    assert subprocess.run(["lipo", "-archs", str(macos / "AFO")], capture_output=True, text=True).stdout.split() == [
        "arm64"]  # fmt: skip
    (macos / "python").unlink()
    done = subprocess.run([str(macos / "AFO")], capture_output=True, text=True)
    assert done.returncode == 127 and f"{macos / 'python'}: No such file or directory" in done.stderr


def python_app(app: Path, main: str, bundle_id: str = build.BUNDLE_ID) -> Path:
    """AFO.app as the build lays it out, with a real Python: the tests' own - python-build-standalone's, the build
    AFO.app takes (`test_a_macs_python_is_the_tests_own_pinned_by_its_sha256`): its python3.14, its standard library
    and libpython; the launcher built from its source; `main` as AFO's `app` package."""
    base = Path(sys.base_prefix)
    macos, resources = app / "Contents" / "MacOS", app / "Contents" / "Resources"
    home = resources / "python"
    for folder in (home / "bin", home / "lib", macos):
        folder.mkdir(parents=True)
    shutil.copy2(base / "bin" / "python3.14", home / "bin" / "python3.14")
    shutil.copy2(base / "lib" / "libpython3.14.dylib", home / "lib" / "libpython3.14.dylib")
    not_run = shutil.ignore_patterns("site-packages", "test", "idlelib", "tkinter", "__pycache__")
    shutil.copytree(base / "lib" / "python3.14", home / "lib" / "python3.14", ignore=not_run)
    (macos / "python").symlink_to(Path("..", "Resources", "python", "bin", "python3.14"))
    build.launcher(macos / build.LAUNCHER)
    (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps({**build.info_plist("9.9.9"),
                                                                  "CFBundleIdentifier": bundle_id}))  # fmt: skip
    (resources / "app").mkdir()
    (resources / "app" / "__main__.py").write_text(main, encoding="utf-8")
    return app


FACTS = """import os, sys
print(sys.executable, sys.prefix, os.getcwd(), sys.argv[1:], sep="\\n", flush=True)
sys.stdin.read()  # the test reads the process meanwhile
sys.exit(7)
"""


@pytest.mark.skipif(not MAC, reason="a Mac's launcher (clang)")
def test_the_launcher_runs_python_inside_itself(tmp_path):
    """M5.4д: macOS 26 and later leave an app whose executable exec's into another program without its menu-bar icon
    when the Finder starts it (Apple's forum thread 806691, FB21015611) - AFO.app's launcher did exec into its Python.
    Now Python runs inside the launcher's own process: libpython beside the Python, with the arguments the Python got
    before - sys.executable is still the link in Contents/MacOS, its home the Python in Contents/Resources, the folder
    AFO's code, the exit code AFO's. A real Python (the tests' own build)."""
    import psutil

    app = python_app(tmp_path / "A b" / "AFO.app", FACTS)
    macos, resources = app / "Contents" / "MacOS", app / "Contents" / "Resources"
    window = subprocess.Popen([str(macos / build.LAUNCHER), "--tray", "-psn_0_12345", "a b"], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=tmp_path)  # fmt: skip
    try:
        facts = [window.stdout.readline().strip() for _ in range(4)]
        exe = psutil.Process(window.pid).exe()
        _out, said = window.communicate("", timeout=30)
    finally:
        window.kill()
    assert window.returncode == 7, said
    assert facts == [str(macos / "python"), str(resources / "python"), os.path.realpath(resources),
                     "['--tray', 'a b']"], said  # fmt: skip
    assert os.path.realpath(exe) == os.path.realpath(macos / build.LAUNCHER)  # its own process: no exec
    assert not said


def on_the_screen() -> bool:
    """The person's own screen, by their word (AFO_MAC_REAL_INPUT=1, as test_computer_mac's real input): this process
    may read other programs' menu-bar items («Accessibility»), and the screen is not locked."""
    if not MAC or os.environ.get("AFO_MAC_REAL_INPUT") != "1":
        return False
    from hub import computer_mac

    return computer_mac.trusted() and not computer_mac.screen_locked()


TRAY = """import os, sys
said = open(sys.argv[1], "w", encoding="utf-8")
print(os.getpid(), file=said, flush=True)
sys.path.insert(0, sys.argv[2])  # the tests' PySide6: the same Python build
from PySide6.QtCore import QTimer
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import QApplication, QSystemTrayIcon

app = QApplication(sys.argv[:1])
pixmap = QPixmap(32, 32)
pixmap.fill(QColor("#e8590c"))
tray = QSystemTrayIcon(QIcon(pixmap))
tray.show()
print("shown", file=said, flush=True)
QTimer.singleShot(60000, app.quit)
app.exec()
"""


@pytest.mark.skipif(not on_the_screen(), reason="the person's menu bar: by their word - AFO_MAC_REAL_INPUT=1, "
                    "«Accessibility», the screen not locked")  # fmt: skip
def test_an_app_the_finder_starts_has_its_icon_in_the_menu_bar(tmp_path):
    """M5.4д on the real Mac: AFO.app started as the Finder starts it (LaunchServices: `open`, behind the person's
    program) shows its tray icon in the menu bar - one item the Mac lists for the app (AXExtrasMenuBar). With the
    launcher that exec'd into Python there was none. The bar needs a free place: a full one hides a new item, and
    the Mac lists no hidden one (an installed AFO's own icon may take the last place - quit it first); GitHub's
    macOS listed none, so the person's screen only. A bundle id of its own: the installed AFO is not touched."""
    import sysconfig
    import time

    import psutil

    from hub import computer_mac as mac

    app = python_app(tmp_path / "AFO.app", TRAY, bundle_id="local.afo.test.menubar")
    said = tmp_path / "tray.txt"
    subprocess.run(["open", "-n", "-g", str(app), "--args", str(said), sysconfig.get_paths()["purelib"]], check=True)
    pid = None
    try:
        end = time.monotonic() + 60
        while time.monotonic() < end and not (said.exists() and "shown" in said.read_text("utf-8")):
            time.sleep(0.2)
        pid = int(said.read_text("utf-8").split()[0])
        assert os.path.realpath(psutil.Process(pid).exe()) == os.path.realpath(app / "Contents" / "MacOS" / "AFO")

        def items() -> int:
            bar = mac._attribute(mac._application(pid), "AXExtrasMenuBar")
            return len(mac._attribute(bar, "AXChildren") or []) if bar is not None else 0

        end = time.monotonic() + 10
        while time.monotonic() < end and not items():
            time.sleep(0.3)
        assert items() == 1
    finally:
        if pid:
            with contextlib.suppress(psutil.Error):
                psutil.Process(pid).terminate()
        subprocess.run([LSREGISTER, "-u", str(app)], capture_output=True)


LSREGISTER = ("/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/"
              "lsregister")  # fmt: skip
WAITS = "import sys\nprint('ready', flush=True)\nsys.stdin.read()\n"  # running Python, till its input ends


@pytest.mark.skipif(not MAC, reason="a Mac's launcher (clang)")
def test_the_window_inside_the_launcher_is_afos_own_and_its_update_ends_it(tmp_path):
    """M5.4д: the window's process is now AFO.app's launcher - its command line the launcher's alone, no `-m app`.
    It is still AFO's own (never a window for the agent), and AFO.app's update ends it with the program's other
    processes before the program is replaced; another Python's process is not touched. Real processes."""
    import psutil

    from hub import __main__ as hub_main
    from hub import computer

    app = python_app(tmp_path / "Applications" / "AFO.app", WAITS)
    macos = app / "Contents" / "MacOS"
    window, hub, other = (subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
                          for command in ([str(macos / build.LAUNCHER)], [str(macos / "python"), "-c", WAITS],
                                          [sys.executable, "-c", WAITS]))  # fmt: skip
    try:
        assert [p.stdout.readline().strip() for p in (window, hub, other)] == ["ready"] * 3
        assert psutil.Process(window.pid).cmdline() == [str(macos / build.LAUNCHER)]
        assert computer.is_localchat(window.pid) and not computer.is_localchat(other.pid)
        assert hub_main.let_go(macos / "python") == 0
        assert window.wait(10) is not None and hub.wait(10) is not None
        assert other.poll() is None
    finally:
        for process in (window, hub, other):
            process.kill()
            process.wait(10)


@pytest.mark.skipif(not MAC, reason="a Mac's signature (codesign)")
def test_the_app_is_signed_ad_hoc_and_a_file_written_into_it_is_seen(tmp_path):
    """M4.1: a Mac's chip runs no code unsigned - AFO.app is signed ad hoc (Apple's signature: M4.3, by the user's
    answer to question 1) and the Mac checks it strictly: every file sealed, so one written into the program after -
    a .pyc Python wrote beside the code - breaks it (the build compiles them all before; `unchecked-hash`)."""
    app = skeleton(tmp_path / "AFO.app")
    build.sign(app)
    build.verify(app)
    said = subprocess.run(["codesign", "--display", "--verbose=2", str(app)], capture_output=True, text=True).stderr
    assert "Signature=adhoc" in said and f"Identifier={build.BUNDLE_ID}" in said
    (app / "Contents" / "Resources" / "app" / "__pycache__").mkdir()
    (app / "Contents" / "Resources" / "app" / "__pycache__" / "__main__.cpython-314.pyc").write_bytes(b"x")
    with pytest.raises(subprocess.CalledProcessError):
        build.verify(app)


@pytest.mark.skipif(not MAC, reason="a Mac's universal files (ditto, lipo)")
def test_universal_files_are_cut_to_the_macs_own_half(tmp_path):
    """M4.1: Qt's wheels for a Mac carry x86_64 and arm64 in each file (PySide6: 580 MiB); AFO.app runs on Apple's
    chip alone (its Python and every engine are arm64) - the libraries keep their arm64 part, signed as it was;
    other files and links stay as they are."""
    import shiboken6

    universal = Path(shiboken6.__file__).with_name("Shiboken.abi3.so")
    assert subprocess.run(["lipo", "-archs", str(universal)], capture_output=True, text=True).stdout.split() == [
        "x86_64", "arm64"]  # fmt: skip
    site = tmp_path / "site-packages"
    (site / "shiboken6").mkdir(parents=True)
    (site / "shiboken6" / "Shiboken.abi3.so").write_bytes(universal.read_bytes())
    (site / "note.txt").write_text("как есть", encoding="utf-8")
    (site / "link.txt").symlink_to("note.txt")
    build.thin(site)
    cut = site / "shiboken6" / "Shiboken.abi3.so"
    assert subprocess.run(["lipo", "-archs", str(cut)], capture_output=True, text=True).stdout.split() == ["arm64"]
    assert cut.stat().st_size < universal.stat().st_size * 0.6
    subprocess.run(["codesign", "--verify", "--strict", str(cut)], check=True, capture_output=True)
    assert (site / "note.txt").read_text(encoding="utf-8") == "как есть"
    assert os.readlink(site / "link.txt") == "note.txt"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["site-packages"]  # nothing of the copy is left beside it


@pytest.mark.skipif(not MAC, reason="a Mac's disk image (hdiutil)")
def test_the_disk_image_holds_the_app_and_a_way_to_applications(tmp_path):
    """M4.1: AFO-<version>.dmg - what a Mac's user opens: AFO.app, signed as it was built, and a link to
    /Applications to drag it onto; compressed."""
    app = skeleton(tmp_path / "AFO.app")
    build.sign(app)
    made = build.dmg(app, tmp_path / "out", "9.9.9")
    assert made == tmp_path / "out" / "dist" / "AFO-9.9.9.dmg"
    info = plistlib.loads(subprocess.run(["hdiutil", "imageinfo", "-plist", str(made)], capture_output=True,
                                         check=True).stdout)  # fmt: skip
    assert info["Format"] == "UDZO"
    mount = tmp_path / "mount"
    subprocess.run(["hdiutil", "attach", "-readonly", "-nobrowse", "-mountpoint", str(mount), str(made)], check=True,
                   capture_output=True)  # fmt: skip
    try:
        assert sorted(p.name for p in mount.iterdir() if not p.name.startswith(".")) == ["AFO.app", "Applications"]
        assert os.readlink(mount / "Applications") == "/Applications"
        assert (mount / "AFO.app" / "Contents" / "MacOS" / "python").is_symlink()
        build.verify(mount / "AFO.app")
    finally:
        subprocess.run(["hdiutil", "detach", str(mount)], check=True, capture_output=True)


@pytest.mark.skipif(sys.platform != "win32", reason="Direct3D: Windows")
def test_the_programs_folder_is_checked_drawn_by_direct3d_as_well(tmp_path, monkeypatch):
    """Design.md, Д6.7: a window on graphics (Д6.2) draws with what the build keeps of Qt - Addons cut to the player,
    its ShaderTools too. The build's check runs it in the program's folder: the player drawn by the processor and by
    Direct3D 11, and the whole window drawn by Direct3D 11 (GRAPHICS_CHECK; tests/test_graphics.py runs it here), on
    Windows' own renderer - on every Windows, GitHub's release machine too. Here the player's check drawn by Direct3D
    runs in the tests' Python, in the check's environment."""
    import subprocess

    ran = []
    monkeypatch.setattr(build, "_run", lambda command, **options: ran.append(command[1:]))
    build.check(tmp_path / "AFO")
    assert ["-c", build.PLAYER_CHECK] in ran and ["-c", build.PLAYER_CHECK, "direct3d"] in ran
    assert ["-c", build.GRAPHICS_CHECK] in ran
    env = {**build.isolated(tmp_path), "PYTHONPATH": str(build.ROOT)}
    done = subprocess.run([sys.executable, "-c", build.PLAYER_CHECK, "direct3d"], env=env, cwd=tmp_path,
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)  # fmt: skip
    assert done.returncode == 0, done.stderr[-3000:]
    assert done.stdout.splitlines()[-1].strip() == "player: ok (Direct3D11)"


@pytest.mark.skipif(not MAC, reason="a Mac's AFO.app: Metal")
def test_a_macs_app_is_checked_drawn_by_metal_with_the_live_glass(tmp_path, monkeypatch):
    """Design.md, Д8.3: on Apple Silicon the window is drawn by Metal, and only a window drawn by graphics has the live
    glass - QtQuick.Effects' blur - and its light (Д7.2). The build's check of AFO.app draws the window as `python -m
    app` starts it there - by Metal on the chip, in a real window seen by nobody: its first frame, the settings window
    on live glass, the light, a picture, no QML warning; a Mac with no Metal device (a virtual one) says so and is not
    held up. Here each script of the check runs in the tests' Python, in the check's environment: on the old code none
    of them drew a window by Metal. Since Д15.17 the settings window's glass is macOS's own where macOS has it: the
    check counts that plate with the live glasses."""
    ran = []
    monkeypatch.setattr(build, "_run", lambda command, **options: ran.append(command[1:]))
    build.check(tmp_path / "AFO.app")
    env = {**build.isolated(tmp_path), "PYTHONPATH": str(build.ROOT)}
    said = []
    for command in ran:
        if command[:1] != ["-c"]:  # the launcher's smoke check, the signature
            continue
        done = subprocess.run([sys.executable, *command], env=env, cwd=tmp_path, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=180)  # fmt: skip
        assert done.returncode == 0, done.stderr[-3000:]
        last = done.stdout.strip().splitlines()[-1]
        if last.startswith("{"):
            said.append(json.loads(last))
    device = mac_hardware.metal_device()
    if device is None:  # a virtual Mac: the processor draws its window, nothing of Metal to see
        assert said == [{"device": None}], said
        return
    assert len(said) == 1, f"the check draws no window by Metal: {said}"
    metal = said[0]
    assert (metal["device"], metal["way"], metal["reason"], metal["api"]) == (device["name"], "integrated", "chip",
                                                                              "Metal"), metal  # fmt: skip
    assert metal["frames"] > 0 and metal["drawn"] and metal["marked"] and not metal["left"], metal
    assert metal["effects"] and metal["glass"] == ["liquidRim", "liveGlass"], metal
    # Д15.17: where macOS has Liquid Glass the settings window stands on a plate of it, the input on the live glass
    assert metal["seen"] + metal["plates"] >= 2, metal
    assert len(metal["shaders"]) >= 4 and metal["unbaked"] == [] and metal["failed"] == [], metal  # Д15.11
    assert metal["colours"] > 5 and metal["warnings"] == [], metal


def test_the_build_says_a_command_on_a_console_of_another_alphabet(tmp_path):
    """Found by the trial build of 0.1.19 on GitHub (2026-12-12): the build says each command before it runs it, the
    window's check (GRAPHICS_CHECK) names «Параметры» and Д7.2 in its own text, and GitHub's Windows writes in cp1252 -
    the build fell with UnicodeEncodeError before the check ran, the installer unmade (a Mac's console is UTF-8: its
    image was built; this computer's console knows the Russian letters). Here a real Python whose console is cp1252
    runs a real command with such letters through the build's `_run`: the command runs, what that console can write
    is said as it is, and what it cannot - by its number."""
    ran = tmp_path / "ran"
    command = "import sys; open(sys.argv[1], 'w').close()  # «Параметры», Д7.2"
    through = "import sys\nfrom installer import build\nbuild._run([sys.executable, '-c', sys.argv[1], sys.argv[2]])\n"
    done = subprocess.run([sys.executable, "-c", through, command, str(ran)], cwd=build.ROOT, capture_output=True,
                          env=dict(os.environ, PYTHONIOENCODING="cp1252"), timeout=120)  # fmt: skip
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")[-3000:]
    assert ran.is_file()  # the command itself ran
    assert b"\xab\\u041f\\u0430" in done.stdout and b"\\u04147.2" in done.stdout, done.stdout


def test_qts_licence_lies_beside_each_qt_library(tmp_path):
    """48.12, before the release: the READMEs say the libraries' licences lie beside them, and Qt's wheels carry only
    a commercial note - the program has the LGPL 3's text (AFO takes Qt under it) in the licences of PySide6-Essentials,
    -Addons and shiboken6, naming the version the tests run with and where its source is; each RECORD names it."""
    import PySide6
    import shiboken6

    real = Path(PySide6.__file__).resolve().parent.parent
    for library in build.QT_LIBRARIES:
        info = next(real.glob(f"{library}-*.dist-info"))
        (tmp_path / info.name / "licenses").mkdir(parents=True)
        (tmp_path / info.name / "RECORD").write_bytes((info / "RECORD").read_bytes())
    build.qt_licences(tmp_path)
    for library in build.QT_LIBRARIES:
        info = next(tmp_path.glob(f"{library}-*.dist-info"))
        text = (info / "licenses" / "qt-license.txt").read_text(encoding="ascii")
        assert "GNU LESSER GENERAL PUBLIC LICENSE" in text and "Version 3, 29 June 2007" in text
        assert f"Qt 6.12.0 and Qt for Python {PySide6.__version__}" in text and shiboken6.__version__ in text
        assert "download.qt.io" in text and "AFO's own LICENSE" in text  # the GPL 3 the LGPL 3 builds on
        assert f"{info.name}/licenses/qt-license.txt,," in (info / "RECORD").read_text(encoding="utf-8").splitlines()
    assert "LGPL-3.0-only" in (next(real.glob("pyside6_essentials-*.dist-info")) / "METADATA").read_text("utf-8")
    with pytest.raises(build.BuildError, match="pyside6_essentials is not installed"):
        build.qt_licences(tmp_path / "nothing")


def test_a_pyside6_addons_without_the_players_files_stops_the_build(tmp_path):
    """A new Addons with FFmpeg's libraries renamed (avcodec-64.dll): not a program without its player - the build
    says which file and where to change it."""
    info = tmp_path / f"{build.ADDONS}-9.9.9.dist-info"
    info.mkdir()
    (info / "RECORD").write_text("", encoding="utf-8")
    for name in build.PLAYER[:-1]:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_bytes(b"")
    with pytest.raises(build.BuildError, match=re.escape("swscale-10.dll: PLAYER in installer/build.py")):
        build.player_only(tmp_path)
    with pytest.raises(build.BuildError, match="not installed"):
        build.player_only(tmp_path / "PySide6")


def test_a_folder_too_deep_for_the_programs_files_is_refused_in_words(tmp_path):
    """Windows' paths end at 259 characters, and some of the libraries' files lie 170 deep: a folder chosen too deep
    would stop the install half way with «path not found». The build measures the deepest file; the wizard refuses
    a longer folder with a sentence, before anything is written."""
    (tmp_path / "python" / "Lib" / "deep").mkdir(parents=True)
    (tmp_path / "python" / "Lib" / "deep" / ("x" * 40 + ".py")).write_text("", encoding="utf-8")
    (tmp_path / "afo.ico").write_bytes(b"x")
    deepest = len("python\\Lib\\deep\\" + "x" * 40 + ".py")
    assert build.room(tmp_path) == 259 - 1 - deepest
    iss = build.ISS.read_text(encoding="utf-8")
    assert "Length(ExpandConstant('{app}')) > {#MaxDir}" in iss and "russian.DirTooLong=" in iss
    assert "english.DirTooLong=" in iss


WORKFLOW = ROOT / ".github" / "workflows" / "release.yml"
SIGNPATH = ("Free code signing provided by [SignPath.io](https://about.signpath.io), certificate by "
            "[SignPath Foundation](https://signpath.org)")  # their terms' words, as they are  # fmt: skip


def test_the_release_is_built_on_github_from_this_source():
    """20.6 (Q16), what SignPath Foundation asks: GitHub's Windows machine builds the installer from the repository -
    the same `python -m installer.build`, the Python it insists on, the libraries of requirements.lock - and a tag
    vX.Y.Z makes a draft release with the two files the hub's update looks for (hub/release.py)."""
    flow = WORKFLOW.read_text(encoding="utf-8")
    assert 'tags: ["v*.*.*"]' in flow and "workflow_dispatch:" in flow  # a manual run only builds
    assert f'python-version: "{build.PYTHON}"' in flow  # the build refuses any other Python
    assert "python -m pip install --disable-pip-version-check -r requirements.lock" in flow
    assert "python -m installer.build" in flow and "build/dist/AFO-Setup-*" in flow
    assert "--draft" in flow and flow.count("contents: write") == 1  # only the job that makes the release may write
    assert "the tag is not the code's version" in flow
    # a Mac's AFO.app (M4.1): GitHub's Apple Silicon machine, the tests' uv Python and requirements-macos.lock, the
    # same build; the draft gets the .dmg and its .sha256 beside the installer
    mac = flow.split("\n  build-mac:\n", 1)[1].split("\n  release:\n", 1)[0]
    assert "runs-on: macos-26" in mac and "python install 3.14.7" in mac and "--managed-python 3.14.7" in mac
    assert "-r requirements-macos.lock" in mac and "python -m installer.build" in mac
    assert "build/dist/AFO-*.dmg*" in mac and "the tag is not the code's version" in mac
    release = flow.split("\n  release:\n", 1)[1]
    assert "needs: [build, build-mac]" in release and 'gh release create "$TAG" AFO-Setup-* AFO-*.dmg*' in release


def test_the_installer_has_its_sha256_beside_it(tmp_path):
    """The .sha256 next to the installer, in the form the hub's update reads (its first word)."""
    made = tmp_path / "AFO-Setup-9.9.9.exe"
    made.write_bytes(b"MZ installer")
    written = build.checksum(made)
    assert written == tmp_path / "AFO-Setup-9.9.9.exe.sha256"
    digest, name = written.read_text(encoding="ascii").split()
    assert re.fullmatch(r"[0-9a-f]{64}", digest) and name == made.name
    assert digest == build._sha256(made)
    assert build.main(["--checksum", str(made)]) == 0  # after signing: only the sum again


def test_the_code_signing_policy_and_the_privacy_policy_are_where_signpath_asks():
    """20.6: SignPath Foundation's terms - «Code signing policy» on the home page and the download page, their words,
    the team's roles, a privacy policy; the installer's product name and version for their metadata rules."""
    for readme in ("README.md", "README.en.md"):
        text = (ROOT / readme).read_text(encoding="utf-8")
        policy = text.split("Code signing policy\n", 1)[1].split("\n## ", 1)[0]
        assert SIGNPATH in policy and "Committers and reviewers:" in policy and "Approvers:" in policy
        assert "(PRIVACY.md)" in policy
        install = re.search(r"\n## (Install|Установка)\n(.*?)\n## ", text, re.S).group(2)
        assert "Code signing policy" in install and "/releases" in install  # the download says it too
    privacy = (ROOT / "PRIVACY.md").read_text(encoding="utf-8")
    # (76) the calendar's private link, the catalog's servers fetched from PyPI and npm
    said = ("telemetry", "Credential Manager", "127.0.0.1", "Check for updates by itself", "Anthropic", "OpenAI",
            "Gemini", "DeepSeek", "OpenRouter", "Telegram", "Hugging Face", "Brave", "Tavily", "SearXNG",
            "iCal", "PyPI", "npm")  # fmt: skip
    assert [word for word in said if word not in privacy] == []
    iss = build.ISS.read_text(encoding="utf-8")
    assert "VersionInfoProductName=AFO" in iss and "VersionInfoProductVersion={#AppVersion}" in iss


def test_the_readmes_say_how_a_mac_takes_afo():
    """M4.3 (the user's answer to the plan's question 1, 2026-12-06: «Пока ad-hoc»): both READMEs tell a Mac's install
    as the build makes it - the disk image's name, Apple's chip, the oldest macOS (installer/build.py's MIN_MACOS), the
    first opening past Gatekeeper; that AFO.app is signed ad hoc only and macOS asks for its permissions again after
    an update (an ad-hoc program's identity is its build's hash); how a Mac's checkout is set up and built."""
    oldest = f"macOS {build.MIN_MACOS.removesuffix('.0')}"
    for readme, image, gatekeeper, ad_hoc, again in (
        ("README.md", "AFO-<версия>.dmg", "Конфиденциальность и безопасность", "ad-hoc", "снова"),
        ("README.en.md", "AFO-<version>.dmg", "Privacy & Security", "ad hoc", "again"),
    ):
        text = (ROOT / readme).read_text(encoding="utf-8")
        install = re.search(r"\n## (Install|Установка)\n(.*?)\n## ", text, re.S).group(2)
        assert image in install and oldest in install and "Apple" in install and gatekeeper in install, readme
        assert build.APP in install and ad_hoc in install and again in install, readme
        assert "~/Library/Application Support/AFO" in install, readme  # where the data stays (common/paths.py)
        policy = text.split("Code signing policy\n", 1)[1].split("\n## ", 1)[0]
        assert ad_hoc in policy and build.APP in policy, readme
        development = re.search(r"\n## (Development|Разработка)\n(.*?)\n## ", text, re.S).group(2)
        assert "requirements-macos.lock" in development and ".venv/bin/python" in development, readme
        assert "build/dist/AFO-<" in development and "xcode-select --install" in development, readme
        licence = re.search(r"\n## (License|Лицензия)\n(.*)", text, re.S).group(2)
        assert "Contents/Resources/python/lib/python3.14" in licence, readme


def test_the_wizard_agrees_with_the_program():
    """installer/afo.iss: for the current user, no administrator; Russian and English; the Start menu's shortcut is
    the window's taskbar button (one app id); the login value is the one Settings turns on and off; an update replaces
    the code, not the models; removing it asks about the data and leaves no login value behind."""
    iss = build.ISS.read_text(encoding="utf-8")
    assert "PrivilegesRequired=lowest" in iss and r"DefaultDirName={autopf}\AFO" in iss
    assert 'MessagesFile: "compiler:Languages\\Russian.isl"' in iss and 'MessagesFile: "compiler:Default.isl"' in iss
    assert "DisableWelcomePage=no" in iss and "ShowLanguageDialog=yes" in iss
    from app.__main__ import APP_ID

    assert iss.count(f'AppUserModelID: "{APP_ID}"') == 2  # the Start menu's and the desktop's shortcut
    run = re.search(r'ValueName: "([^"]+)"; ValueData: "(.*?)"; Flags', iss)  # "" is a quote inside
    assert run and run.group(1) == autostart.RUN_VALUE
    # login_command()'s form: "<pythonw>" -m app --tray - AFO in the tray (43.4), on by default
    assert run.group(2) == '""{app}\\python\\pythonw.exe"" -m app --tray'
    assert autostart.login_command().endswith('" -m app --tray')
    assert re.search(r'Name: "atlogin"; [^\n]*', iss).group(0).endswith('"{cm:Starting}"')  # not `unchecked`
    for old in autostart.OLD_RUN_VALUES[:1]:  # the hub alone at login (before 43.4) goes when AFO's comes
        assert f'ValueName: "{old}"; Flags: deletevalue; Tasks: atlogin' in iss and f"'{old}', Login)" in iss
    assert f"'{autostart.RUN_VALUE}', Login)" in iss  # removed on uninstall whoever set it - when it is this copy's
    assert "Pos(Lowercase(ExpandConstant('{app}\\')), Lowercase(Login)) > 0" in iss
    for folder in (*build.CODE, "python"):
        assert f'Type: filesandordirs; Name: "{{app}}\\{folder}"' in iss
    assert "{app}\\model" not in re.search(r"\[InstallDelete\](.*?)\n\[", iss, re.S).group(1)  # an update keeps models
    assert "russian.DeleteData=" in iss and "english.DeleteData=" in iss and "MB_DEFBUTTON2" in iss  # «no» first
    assert "-m hub stop" in iss  # the running hub lets its files go before they are replaced or removed
    assert not re.search(r"all\s+for\s+one", iss, re.I)
    # the wizard's language is the program's until Settings chooses one (10.5)
    from common import i18n

    assert (
        f'Subkey: "{i18n.INSTALLER_KEY}"; ValueType: string; ValueName: "Language"; ValueData: "{{cm:LanguageCode}}"'
        in iss
    )
    assert {re.search(rf"^{name}\.LanguageCode=(\w+)$", iss, re.M).group(1) for name in ("russian", "english")} == set(
        i18n.LANGUAGES
    )


def test_the_icon_has_every_size_windows_asks_for():
    from PySide6.QtWidgets import QApplication

    from app.ui import brand

    _app = QApplication.instance() or QApplication([])
    data = brand.ico()
    reserved, kind, count = struct.unpack_from("<HHH", data)
    assert (reserved, kind, count) == (0, 1, len(brand.SIDES))
    sides = []
    for i in range(count):
        width, height, _c, _r, _planes, _bits, size, offset = struct.unpack_from("<BBBBHHII", data, 6 + 16 * i)
        sides.append(width or 256)
        assert height == width  # square
        assert data[offset : offset + 8] == b"\x89PNG\r\n\x1a\n" and offset + size <= len(data)
    assert sides == list(brand.SIDES) and 16 in sides and 256 in sides
    # the user's logo: transparent around the bubble, its white inside kept (it reads on a dark taskbar too)
    for side in (16, 64, 256):
        picture = brand.picture(side)
        assert (picture.width(), picture.height()) == (side, side) and picture.hasAlphaChannel()
        assert all(picture.pixelColor(x, y).alpha() == 0 for x, y in ((0, 0), (side - 1, 0), (0, side - 1)))
        if side >= 64:  # between the bubble's top and the </+>: its white inside
            inside = picture.pixelColor(side // 2, int(side * 0.17))
            assert inside.alpha() == 255 and inside.lightness() > 230


def test_the_installer_lets_the_programs_files_go(tmp_path, monkeypatch):
    """`python -m hub stop --program`: before files are replaced or removed, every other process of the installed
    program's Python ends - the window, a hub that did not stop. Only the embedded Python (its ._pth beside it): a
    checkout's Python is shared with other programs, and nothing of theirs is touched."""
    import psutil

    from hub import __main__ as hub_main

    python = tmp_path / "AFO" / "python"
    python.mkdir(parents=True)
    (python / "python.exe").write_bytes(b"x")

    class Process:
        def __init__(self, pid, exe):
            self.pid, self.info, self.ended = pid, {"exe": exe}, False

        def terminate(self):
            self.ended = True

    window = Process(11, str(python / "pythonw.exe"))
    hub = Process(12, str(python / "pythonw.exe"))
    other = Process(13, str(tmp_path / "Python314" / "pythonw.exe"))
    gone = Process(14, None)  # access denied: no exe
    monkeypatch.setattr(psutil, "process_iter", lambda attrs: iter([window, hub, other, gone]))
    monkeypatch.setattr(psutil, "wait_procs", lambda procs, timeout: (procs, []))
    assert hub_main.let_go(python / "python.exe") == 1  # no ._pth: not an installed program
    assert not any(p.ended for p in (window, hub, other))
    (python / "python314._pth").write_text(build.pth("python314.zip"), encoding="utf-8")
    assert hub_main.let_go(python / "python.exe") == 0
    assert (window.ended, hub.ended, other.ended, gone.ended) == (True, True, False, False)


@pytest.mark.skipif(not MAC, reason="a Mac's AFO.app")
def test_a_macs_update_lets_the_programs_files_go(tmp_path, monkeypatch):
    """M4.2: before AFO.app is replaced (`python -m hub stop --program` from its update's script) every other process
    of its Python ends - the window, a hub that did not stop: their file is the one the link in Contents/MacOS leads
    to. Only an AFO.app's (its Info.plist names AFO): a checkout's Python is shared with other programs. A hub still
    stopping holds SIGTERM until it has stopped (uvicorn): what is left after 5 s is killed, as Windows ends it - else
    AFO.app is replaced under a living hub that then calls its own update «failed»."""
    import psutil

    from hub import __main__ as hub_main

    app = tmp_path / "Applications" / "AFO.app"
    real = app / "Contents" / "Resources" / "python" / "bin" / "python3.14"
    real.parent.mkdir(parents=True)
    real.write_bytes(b"x")
    (app / "Contents" / "MacOS").mkdir()
    (app / "Contents" / "MacOS" / "python").symlink_to(Path("..", "Resources", "python", "bin", "python3.14"))

    class Process:
        def __init__(self, pid, exe, stopping=False):
            self.pid, self.info, self.ended, self.killed, self.stopping = pid, {"exe": exe}, False, False, stopping

        def terminate(self):
            self.ended = not self.stopping

        def kill(self):
            self.ended = self.killed = True

    window, hub = Process(11, str(real)), Process(12, str(real), stopping=True)
    other = Process(13, str(tmp_path / "uv" / "python" / "bin" / "python3.14"))
    monkeypatch.setattr(psutil, "process_iter", lambda attrs: iter([window, hub, other]))
    monkeypatch.setattr(psutil, "wait_procs", lambda procs, timeout: tuple(
        [p for p in procs if p.ended == gone] for gone in (True, False)))  # fmt: skip
    assert hub_main.let_go(app / "Contents" / "MacOS" / "python") == 1  # no Info.plist: not AFO.app
    assert not any(p.ended for p in (window, hub, other))
    (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps(build.info_plist("9.9.9")))
    assert hub_main.let_go(app / "Contents" / "MacOS" / "python") == 0
    assert (window.ended, hub.ended, other.ended) == (True, True, False)
    assert (window.killed, hub.killed) == (False, True)  # SIGTERM first; only the one still stopping is killed


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_the_scripts_python_from_the_embedded_one(tmp_path, monkeypatch):
    """Installed, the hub runs on the embeddable Python - one folder, the standard library zipped. The scripts' copy
    takes its core and a path file of its own: no AFO code, no libraries."""
    base = tmp_path / "AFO" / "python"
    (base / "Lib" / "site-packages" / "PySide6").mkdir(parents=True)
    for file in ("python.exe", "pythonw.exe", "python314.dll", "python3.dll", "python314.zip", "_socket.pyd",
                 "sqlite3.dll", "LICENSE.txt"):  # fmt: skip
        (base / file).write_bytes(b"x")
    (base / "python314._pth").write_text(build.pth("python314.zip"), encoding="utf-8")
    monkeypatch.setattr(appcontainer.sys, "base_prefix", str(base))
    monkeypatch.setattr(appcontainer, "grant", lambda folder, rights: None)
    python = appcontainer.runtime(tmp_path / "home")
    copy = python.parent
    assert sorted(p.name for p in copy.iterdir()) == ["_socket.pyd", "python.exe", "python3.dll", "python314._pth",
                                                      "python314.dll", "python314.zip", "pythonw.exe",
                                                      "sqlite3.dll"]  # fmt: skip
    assert (copy / "python314._pth").read_text(encoding="utf-8") == "python314.zip\n.\n"
