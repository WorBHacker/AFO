"""AFO's installer (step 10.4c, Q16): the program's folder - the embeddable Python from python.org (its sha256
checked), the libraries at the versions in requirements.lock, AFO's code and icon - and Inno Setup's wizard around it
(installer/afo.iss).

    .venv/Scripts/python.exe -m installer.build              build/AFO, checked, then build/dist/AFO-Setup-<version>.exe
                                                             and its .sha256
    .venv/Scripts/python.exe -m installer.build --folder     the folder only
    .venv/Scripts/python.exe -m installer.build --checksum F   F.sha256 only (again after signing)

On a Mac (the macOS plan, M4.1) the same command builds AFO.app - its own Python (python-build-standalone's, its
sha256 checked), the libraries of requirements-macos.lock cut to Apple's chip, AFO's code and icon, a launcher - signs
it ad hoc, checks it, and puts it in build/dist/AFO-<version>.dmg with its .sha256 (`--folder`: build/AFO.app only).

A release is built the same way by GitHub Actions from the repository (.github/workflows/release.yml, 20.6).

Not one frozen .exe (PyInstaller, Nuitka): the hub runs Python itself - the agent's scripts, `python -m hub` from the
window and at login, the MCP bridge `python -m hub mcp`, the syntax check - and a frozen program has none. The build
needs the network (python.org, PyPI) and Inno Setup 6 (`winget install JRSoftware.InnoSetup`); on a Mac - GitHub and
PyPI, and the Mac's developer tools (clang: `xcode-select --install`).
"""

from __future__ import annotations

import argparse
import hashlib
import os
import platform
import plistlib
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import tomllib
import urllib.request
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
ISS = Path(__file__).with_name("afo.iss")
PYTHON = "3.14.7"  # the one the tests run on: the libraries' wheels are for it
EMBED = f"https://www.python.org/ftp/python/{PYTHON}/python-{PYTHON}-embed-amd64.zip"
EMBED_SHA256 = "d297e5ff019966817ad8502465176139f2d3d840fa4ed84b13bed399a6ab1f15"  # python.org's list of the files
EXTRAS = ("hub", "app")  # the program's libraries; `dev` (ruff, pytest, pip-audit) stays out
CODE = ("hub", "app", "common")
FILES = ("LICENSE",)  # beside the code in the program's folder
# The video player (48.12): of PySide6-Addons (100 MiB) only what QML's MediaPlayer loads - Qt Multimedia, its QML
# module, the FFmpeg backend and FFmpeg's libraries (by the DLLs' import tables) - and Qt Multimedia's Python module:
# the window draws the frames itself (48.12.7, app/ui/video_surface.py - VideoOutput draws with the card's shaders,
# and the window's software scene graph drew nothing of it); not the Windows Media Foundation backend (Windows'
# codecs: no WebM on many computers)
ADDONS = "pyside6_addons"
PLAYER = ("PySide6/Qt6Multimedia.dll", "PySide6/QtMultimedia.pyd", "PySide6/Qt6MultimediaQuick.dll",
          "PySide6/qml/QtMultimedia/qmldir", "PySide6/qml/QtMultimedia/quickmultimediaplugin.dll",
          "PySide6/qml/QtMultimedia/Video.qml", "PySide6/plugins/multimedia/ffmpegmediaplugin.dll",
          "PySide6/avcodec-63.dll", "PySide6/avformat-63.dll", "PySide6/avutil-61.dll", "PySide6/swresample-7.dll",
          "PySide6/swscale-10.dll")  # fmt: skip
FFMPEG_LICENSE = Path(__file__).with_name("ffmpeg-license.txt")  # FFmpeg's (LGPL 2.1+): beside Addons' own licence
# Qt's (LGPL 3) beside each Qt library's own (48.12, before the release): their wheels carry only a commercial note,
# and the READMEs say the licences' texts lie beside the libraries
QT_LICENSE = Path(__file__).with_name("qt-license.txt")
QT_LIBRARIES = ("pyside6_essentials", ADDONS, "shiboken6")

# A Mac's AFO.app (the macOS plan, M4.1). Its Python: python-build-standalone's CPython for Apple's chip - the build uv
# puts in for the tests (`uv python install 3.14.7`) - one folder, python3.14 with Python inside it
MAC_RELEASE = "20260929"
MAC_PYTHON = (f"https://github.com/astral-sh/python-build-standalone/releases/download/{MAC_RELEASE}/"
              f"cpython-{PYTHON}%2B{MAC_RELEASE}-aarch64-apple-darwin-install_only_stripped.tar.gz")  # fmt: skip
MAC_PYTHON_SHA256 = "44b4716f4e63bc85e1c07ea2aca730d13a0ec3557d06526d84a13b1d111cf4f9"  # the release's SHA256SUMS
MAC_LOCK = ROOT / "requirements-macos.lock"
# wheels only - but for a library with none for this Python on a Mac: watchdog 6.0.0 has wheels up to 3.13, and pip
# builds its fsevents part from its source (clang), as it did for the tests' .venv
MAC_FROM_SOURCE = ("watchdog",)
X_Y = PYTHON.rsplit(".", 1)[0]
# of that Python, what the program never runs (Windows' embeddable Python has none of it): its other commands, C
# headers, Tcl/Tk with IDLE, pip, the shared libpython (no library of the program loads it)
MAC_LEFT_OUT = ("bin/idle*", "bin/pip*", "bin/pydoc*", "bin/python", "bin/python3", "bin/*-config", "include", "share",
                "lib/pkgconfig", "lib/libtcl*", "lib/tcl*", "lib/tk*", "lib/itcl*", "lib/thread*",
                f"lib/python{X_Y}/idlelib", f"lib/python{X_Y}/tkinter", f"lib/python{X_Y}/turtledemo",
                f"lib/python{X_Y}/ensurepip", f"lib/python{X_Y}/lib-dynload/_tkinter*",
                f"lib/python{X_Y}/site-packages/pip", f"lib/python{X_Y}/site-packages/pip-*")  # fmt: skip
APP = "AFO.app"
LAUNCHER = "AFO"  # Contents/MacOS/AFO - installer/mac_launcher.c
LAUNCHER_SOURCE = Path(__file__).with_name("mac_launcher.c")
LIBPYTHON = f"libpython{X_Y}.dylib"  # in the Python's lib: the launcher runs Python inside itself with it (M5.4д)
BUNDLE_ID = "local.afo.app"  # as the LaunchAgent's label (hub/autostart.py): a Mac keeps its permissions by it
MIN_MACOS = "14.0"  # PySide6 6.12's wheels (macosx_14_0); the Python asks for 11.0
MAC_ICON = "afo.icns"
MAC_PTH = "../../../.."  # site-packages -> python3.14 -> lib -> python -> Contents/Resources: AFO's code
# The player's files of a Mac (48.12 as on Windows): Qt Multimedia and its QML module as frameworks, the FFmpeg
# backend and FFmpeg's libraries - by the names they load each other with (Addons' copies under a longer name go)
_FRAMEWORK = ("Resources/Info.plist", "Resources/PrivacyInfo.xcprivacy", "Versions/A/{0}",
              "Versions/A/Resources/Info.plist", "Versions/A/Resources/PrivacyInfo.xcprivacy")  # fmt: skip
MAC_PLAYER = (*(f"PySide6/Qt/lib/{qt}.framework/{part.format(qt)}" for qt in ("QtMultimedia", "QtMultimediaQuick")
                for part in _FRAMEWORK),
              "PySide6/QtMultimedia.abi3.so", "PySide6/Qt/qml/QtMultimedia/qmldir",
              "PySide6/Qt/qml/QtMultimedia/libquickmultimediaplugin.dylib", "PySide6/Qt/qml/QtMultimedia/Video.qml",
              "PySide6/Qt/plugins/multimedia/libffmpegmediaplugin.dylib", "PySide6/Qt/lib/libavcodec.63.dylib",
              "PySide6/Qt/lib/libavformat.63.dylib", "PySide6/Qt/lib/libavutil.61.dylib",
              "PySide6/Qt/lib/libswresample.7.dylib", "PySide6/Qt/lib/libswscale.10.dylib")  # fmt: skip
MAC_FFMPEG_LICENSE = Path(__file__).with_name("ffmpeg-license-macos.txt")  # a Mac's FFmpeg as Qt built it


class BuildError(Exception):
    """The message says what to do."""


def requirements(pyproject: Path = ROOT / "pyproject.toml") -> list[str]:
    """The hub's and the window's libraries, as pyproject.toml asks for them."""
    extras = tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]["optional-dependencies"]
    return list(dict.fromkeys(r for extra in EXTRAS for r in extras[extra]))


def pins(lock: Path = ROOT / "requirements.lock") -> list[str]:
    """requirements.lock's `name==version` lines: pip takes exactly the versions the tests ran with."""
    lines = (line.strip() for line in lock.read_text(encoding="utf-8").splitlines())
    return [line for line in lines if "==" in line and not line.startswith(("#", "-"))]


def pth(stdlib: str) -> str:
    """The embedded Python's path file: its standard library, its folder, the libraries, and AFO's code one level up -
    whatever the current folder is (the login value runs `pythonw -m hub` from anywhere)."""
    return f"{stdlib}\n.\nLib\\site-packages\n..\nimport site\n"


def player_only(site: Path, player: tuple[str, ...] = PLAYER, licence_text: Path = FFMPEG_LICENSE) -> None:
    """PySide6-Addons as pip put it, cut down to the player's files (`PLAYER`, a Mac's `MAC_PLAYER`): every other file
    its RECORD names is deleted, with the folders left empty - but not one another library's RECORD names too
    (Essentials' PySide6/__init__.py, which finds Qt's DLLs, is in both); the RECORD names what is left, and FFmpeg's
    licence lies beside Addons'. A file of the player missing (a new Addons, FFmpeg's DLLs renamed) stops the
    build."""
    info = next(site.glob(f"{ADDONS}-*.dist-info"), None)
    if info is None:
        raise BuildError("PySide6-Addons is not installed: the video player needs it")
    missing = [name for name in player if not (site / name).is_file()]
    if missing:
        listed = "PLAYER" if player is PLAYER else "the player's list"
        raise BuildError(f"PySide6-Addons has no {', '.join(missing)}: {listed} in installer/build.py is out of date")
    others = {line.split(",", 1)[0] for record in site.glob("*.dist-info/RECORD") if record.parent != info
              for line in record.read_text(encoding="utf-8").splitlines()}  # fmt: skip
    kept, folders = [], set()
    for line in (info / "RECORD").read_text(encoding="utf-8").splitlines():
        name = line.split(",", 1)[0]
        if not name or name in player or name in others or name.startswith(f"{info.name}/"):
            kept.append(line)
            continue
        (site / name).unlink(missing_ok=True)
        folders.update((site / name).parents)
    for folder in sorted((f for f in folders if f.is_relative_to(site) and f != site), key=lambda f: -len(f.parts)):
        if folder.is_dir() and not any(folder.iterdir()):
            folder.rmdir()
    licence = info / "licenses" / FFMPEG_LICENSE.name
    licence.parent.mkdir(exist_ok=True)
    shutil.copy2(licence_text, licence)
    kept.append(f"{licence.relative_to(site).as_posix()},,")
    (info / "RECORD").write_text("\n".join(kept) + "\n", encoding="utf-8", newline="\n")


def qt_licences(site: Path) -> None:
    """The text of the LGPL 3, under which AFO takes Qt, PySide6 and shiboken6, with which files they are and where
    their source is - in each one's licences beside its commercial note, its RECORD naming it."""
    for library in QT_LIBRARIES:
        info = next(site.glob(f"{library}-*.dist-info"), None)
        if info is None:
            raise BuildError(f"{library} is not installed: the window needs it")
        licence = info / "licenses" / QT_LICENSE.name
        licence.parent.mkdir(exist_ok=True)
        shutil.copy2(QT_LICENSE, licence)
        record = info / "RECORD"
        lines = record.read_text(encoding="utf-8").splitlines()
        lines.append(f"{licence.relative_to(site).as_posix()},,")
        record.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fetch(url: str, sha256: str, folder: Path, opener: Callable[[str], Any] = urllib.request.urlopen) -> Path:
    """The file at `url`, kept in `folder` only when its sha256 is `sha256`; a kept one is not downloaded again."""
    target = folder / url.rsplit("/", 1)[-1]
    if target.is_file() and _sha256(target) == sha256:
        return target
    folder.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    with opener(url) as answer, part.open("wb") as out:
        shutil.copyfileobj(answer, out)
    if _sha256(part) != sha256:
        part.unlink()
        raise BuildError(f"{url}: the sha256 is not the one published - the file is not used")
    part.replace(target)
    return target


def iscc() -> Path | None:
    """Inno Setup's compiler: installed for this user or for everyone, or on PATH."""
    for base in (Path(os.environ.get("LOCALAPPDATA", "")) / "Programs", Path(os.environ.get("PROGRAMFILES(X86)", "")),
                 Path(os.environ.get("PROGRAMFILES", ""))):  # fmt: skip
        if (base / "Inno Setup 6" / "ISCC.exe").is_file():
            return base / "Inno Setup 6" / "ISCC.exe"
    found = shutil.which("iscc")
    return Path(found) if found else None


def _run(command: list[str], **options: Any) -> None:
    # a console of another alphabet cannot write every letter of a command: GitHub's Windows writes in cp1252, and the
    # window's check names «Параметры» in its own text - the build fell here, the installer unmade (found by the trial
    # build of 0.1.19, 2026-12-12). Such a letter is said by its number; the command itself runs as it is
    said = "  $ " + " ".join(str(part) for part in command)
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    print(said.encode(encoding, "backslashreplace").decode(encoding), flush=True)
    subprocess.run(command, check=True, **options)


def folder(out: Path = BUILD) -> Path:
    """The program's folder as it will be installed: out/AFO."""
    if sys.version.split()[0] != PYTHON:
        raise BuildError(f"build with Python {PYTHON} (the .venv's): the libraries' wheels must be the embedded one's")
    program = out / "AFO"
    shutil.rmtree(program, ignore_errors=True)
    python = program / "python"
    python.mkdir(parents=True)
    print("Python", PYTHON, "(embeddable, python.org)", flush=True)
    with zipfile.ZipFile(fetch(EMBED, EMBED_SHA256, out / "cache")) as archive:
        archive.extractall(python)
    stdlib = next(python.glob("python3*.zip"))
    for old in python.glob("python3*._pth"):
        old.unlink()
    stdlib.with_suffix("._pth").write_text(pth(stdlib.name), encoding="utf-8", newline="\r\n")
    print("the libraries (requirements.lock)", flush=True)
    constraints = out / "constraints.txt"
    constraints.write_text("\n".join(pins()) + "\n", encoding="utf-8")
    site = python / "Lib" / "site-packages"
    _run([sys.executable, "-m", "pip", "install", "--target", str(site), "--only-binary=:all:", "--no-compile",
          "--disable-pip-version-check", "--no-warn-script-location", "--constraint", str(constraints),
          *requirements()])  # fmt: skip
    shutil.rmtree(site / "bin", ignore_errors=True)  # the libraries' console commands: AFO runs none of them
    player_only(site)
    qt_licences(site)
    print("AFO's code", flush=True)
    for part in CODE:
        shutil.copytree(ROOT / part, program / part, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    for file in FILES:
        shutil.copy2(ROOT / file, program / file)
    (program / "afo.ico").write_bytes(_icon())
    # compiled here, so the first start need not do it
    _run([str(python / "python.exe"), "-m", "compileall", "-q", "-j", "0", *(str(program / part) for part in CODE),
          str(site)], stdout=subprocess.DEVNULL)  # fmt: skip
    return program


def _icon(kind: str = "ico") -> bytes:
    """The program's icon: Windows' .ico, a Mac's .icns."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtGui import QGuiApplication

    from app.ui import brand

    _app = QGuiApplication.instance() or QGuiApplication(["build"])
    return brand.icns() if kind == "icns" else brand.ico()


# --- a Mac's AFO.app (the macOS plan, M4.1) ---


def trim_python(home: Path) -> None:
    """python-build-standalone's Python as AFO.app takes it: `MAC_LEFT_OUT` goes - python3.14 and the standard library
    stay."""
    for pattern in MAC_LEFT_OUT:
        for path in home.glob(pattern):
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            else:
                path.unlink()


def thin(folder: Path) -> None:
    """The universal files (x86_64 and arm64: Qt's wheels for a Mac) cut to their arm64 part - AFO.app runs on Apple's
    chip alone, its Python and every engine are arm64; each part keeps the signature it has. Other files and links
    stay as they are (ditto copies them)."""
    cut = folder.with_name(folder.name + ".arm64")
    shutil.rmtree(cut, ignore_errors=True)
    _run(["ditto", "--arch", "arm64", str(folder), str(cut)])
    shutil.rmtree(folder)
    cut.rename(folder)


def launcher(target: Path) -> Path:
    """installer/mac_launcher.c built for Apple's chip into `target` (Contents/MacOS/AFO), told the name of the
    Python's library it runs Python with (M5.4д); the linker signs it ad hoc."""
    try:
        _run(["xcrun", "clang", "-arch", "arm64", f"-mmacosx-version-min={MIN_MACOS}", "-Os", "-Wall", "-Wextra",
              "-Werror", f'-DLIBPYTHON="{LIBPYTHON}"', "-o", str(target), str(LAUNCHER_SOURCE)])  # fmt: skip
    except (OSError, subprocess.CalledProcessError) as exc:
        tools = "the Mac's developer tools - xcode-select --install"
        raise BuildError(f"the launcher was not built ({exc}): {tools}") from exc
    return target


def info_plist(version: str) -> dict[str, Any]:
    """AFO.app's Info.plist: its name, version, icon and executable; the macOS it needs; Retina; the languages AFO
    speaks - the Mac's own dialogs follow the system's of them."""
    from common import i18n

    return {"CFBundleDevelopmentRegion": "en", "CFBundleDisplayName": "AFO", "CFBundleExecutable": LAUNCHER,
            "CFBundleIconFile": MAC_ICON, "CFBundleIdentifier": BUNDLE_ID, "CFBundleInfoDictionaryVersion": "6.0",
            "CFBundleLocalizations": list(i18n.LANGUAGES), "CFBundleName": "AFO", "CFBundlePackageType": "APPL",
            "CFBundleShortVersionString": version, "CFBundleVersion": version,
            "LSApplicationCategoryType": "public.app-category.developer-tools", "LSMinimumSystemVersion": MIN_MACOS,
            "NSHighResolutionCapable": True}  # fmt: skip


def mac_bundle(out: Path = BUILD) -> Path:
    """AFO.app as it will be installed: out/AFO.app. Contents/Resources holds what the Windows program's folder does -
    the Python, the libraries, AFO's code, the licence, the icon; Contents/MacOS - the launcher and a link to the
    Python, by which the Mac takes every process of it for AFO.app (its name and icon in the Dock, its permissions).
    AFO's code is found through a path file in site-packages; everything is compiled with hashes that are not checked
    (`unchecked-hash`), so Python never writes into the signed program."""
    from common import __version__

    if sys.version.split()[0] != PYTHON:
        raise BuildError(f"build with Python {PYTHON} (the .venv's): the libraries' wheels must be AFO.app's one's")
    if platform.machine() != "arm64":
        raise BuildError("build on a Mac with Apple's chip: AFO.app is for it alone")
    app = out / APP
    shutil.rmtree(app, ignore_errors=True)
    contents = app / "Contents"
    resources, macos = contents / "Resources", contents / "MacOS"
    resources.mkdir(parents=True)
    macos.mkdir()
    print("Python", PYTHON, f"(python-build-standalone {MAC_RELEASE})", flush=True)
    with tarfile.open(fetch(MAC_PYTHON, MAC_PYTHON_SHA256, out / "cache")) as archive:
        archive.extractall(resources, filter="data")  # its one folder: python/
    home = resources / "python"
    trim_python(home)
    if not (home / "lib" / LIBPYTHON).is_file():  # the launcher would exec into the Python: no menu-bar icon
        raise BuildError(f"no {LIBPYTHON} in the Python ({MAC_PYTHON}): the window would have no menu-bar icon")
    (macos / "python").symlink_to(Path("..", "Resources", "python", "bin", f"python{X_Y}"))
    print("the libraries (requirements-macos.lock)", flush=True)
    constraints = out / "constraints-macos.txt"
    constraints.write_text("\n".join(pins(MAC_LOCK)) + "\n", encoding="utf-8")
    site = home / "lib" / f"python{X_Y}" / "site-packages"
    _run([sys.executable, "-m", "pip", "install", "--target", str(site), "--only-binary=:all:", "--no-compile",
          *(f"--no-binary={name}" for name in MAC_FROM_SOURCE), "--disable-pip-version-check",
          "--no-warn-script-location", "--constraint", str(constraints), *requirements()])  # fmt: skip
    shutil.rmtree(site / "bin", ignore_errors=True)  # the libraries' console commands: AFO runs none of them
    player_only(site, MAC_PLAYER, MAC_FFMPEG_LICENSE)
    qt_licences(site)
    thin(site)
    (site / "afo.pth").write_text(MAC_PTH + "\n", encoding="utf-8")
    print("AFO's code", flush=True)
    for part in CODE:
        shutil.copytree(ROOT / part, resources / part, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    for file in FILES:
        shutil.copy2(ROOT / file, resources / file)
    (resources / MAC_ICON).write_bytes(_icon("icns"))
    launcher(macos / LAUNCHER)
    (contents / "Info.plist").write_bytes(plistlib.dumps(info_plist(__version__)))
    # PySide6's templates for Android's builds (*.tmpl.py) are not Python: never imported, not compiled
    _run([str(macos / "python"), "-m", "compileall", "-q", "-j", "0", "--invalidation-mode", "unchecked-hash", "-x",
          r"\.tmpl\.py$", str(resources)])  # fmt: skip
    return app


def sign(app: Path) -> None:
    """AFO.app signed ad hoc - a Mac's chip runs no code unsigned (the libraries' files bring their own), and every
    file of the program is sealed. Apple's signature (Developer ID) - M4.3, by the user's answer to question 1."""
    _run(["codesign", "--force", "--deep", "--sign", "-", str(app)])


def verify(app: Path) -> None:
    """The Mac's strict check of the signature: a file changed, added or taken away since - a CalledProcessError."""
    _run(["codesign", "--verify", "--deep", "--strict", str(app)])


def dmg(app: Path, out: Path = BUILD, version: str | None = None) -> Path:
    """The disk image a Mac's user opens: AFO.app and a link to /Applications to drag it onto, compressed (UDZO) -
    out/dist/AFO-<version>.dmg. hdiutil on GitHub's Mac machines sometimes says «Resource busy»: three tries."""
    from common import __version__

    dist = out / "dist"
    dist.mkdir(parents=True, exist_ok=True)
    made = dist / f"AFO-{version or __version__}.dmg"
    with tempfile.TemporaryDirectory(prefix="afo-dmg-") as scratch:
        stage = Path(scratch) / "AFO"
        stage.mkdir()
        _run(["ditto", str(app), str(stage / app.name)])
        (stage / "Applications").symlink_to("/Applications")
        for attempt in range(3):
            made.unlink(missing_ok=True)
            try:
                _run(["hdiutil", "create", "-volname", "AFO", "-srcfolder", str(stage), "-format", "UDZO", "-ov",
                      str(made)], stdout=subprocess.DEVNULL)  # fmt: skip
                return made
            except subprocess.CalledProcessError:
                if attempt == 2:
                    raise
                time.sleep(10)
    return made


def isolated(scratch: Path) -> dict[str, str]:
    """The environment of the checks: nothing of the user's - their data, keys, login value, llama-swap, Claude Code,
    Hugging Face, GitHub - as tests/conftest.py gives every test, and a port of its own."""
    from common.paths import DATA_DIR_ENV, HOME_ENV, MODELS_ENV
    from hub.autostart import LLAMA_SWAP_START_ENV, RUN_STORE_ENV
    from hub.claude_code import CLI_ENV
    from hub.engines import GITHUB_ENV
    from hub.hf import BASE_ENV as HF_ENV
    from hub.llama_config import CONFIG_ENV
    from hub.secrets import STORE_ENV

    env = {k: v for k, v in os.environ.items() if not k.startswith(("LOCALCHAT_", "PYTHON"))}
    env.update({DATA_DIR_ENV: str(scratch / "data"), HOME_ENV: str(scratch / "home"),
                MODELS_ENV: str(scratch / "model"), STORE_ENV: "memory", RUN_STORE_ENV: "memory",
                CLI_ENV: str(scratch / "no-claude.exe"), HF_ENV: "http://127.0.0.1:9", GITHUB_ENV: "http://127.0.0.1:9",
                CONFIG_ENV: str(scratch / "no-llama-swap" / "config.yaml"),
                LLAMA_SWAP_START_ENV: str(scratch / "no-llama-swap" / "start.cmd"),
                "LOCALCHAT_LLAMA_SWAP_URL": "http://127.0.0.1:9", "LOCALCHAT_HUB_PORT": "8799",
                "QT_QPA_PLATFORM": "offscreen"})  # fmt: skip
    return env


# The player in the folder (48.12): QML's MediaPlayer plays a picture through FFmpeg and the window's VideoSurface
# draws its frame, the window drawn as AFO's is (by the CPU) - what Qt loads as it goes (the backend, FFmpeg's
# libraries) is there, not only what the import tables name; the frame is looked at in the window's picture
# (48.12.7: the frame reached the player, and the window showed its background). With `direct3d` (Design.md, Д6.7) the
# player is drawn by Direct3D 11 as a window on graphics draws it - Qt's VideoOutput (Д6.8) - on Windows' own renderer
# (Microsoft Basic Render Driver: on every Windows, with a graphics card or without, GitHub's too), in a real window
# seen by nobody. Frames are counted by a QObject of this thread: a lambda on frameSwapped is Python on Qt's render
# thread, which waits for it while this one holds it in grabWindow
PLAYER_CHECK = """
import os
import sys
from pathlib import Path
DIRECT3D = sys.argv[1:] == ["direct3d"]
if DIRECT3D:
    os.environ["QT_QPA_PLATFORM"] = "windows"  # Direct3D needs a real window: offscreen, Qt draws with the processor
from PySide6.QtCore import QCoreApplication, QElapsedTimer, QObject, Qt, QUrl, Slot
from PySide6.QtGui import QColor, QGuiApplication, QImage
from PySide6.QtQuick import QQuickView
from app.ui import graphics, video_surface
if DIRECT3D:
    found = graphics.found_adapters()
    warp = next(i for i, a in enumerate(found) if a["software"])
    graphics.use(graphics.Drawing("integrated", warp, found[warp]["name"], "the build's check"))
else:
    graphics.use(graphics.Drawing("cpu", why="the build's check"))
app = QGuiApplication([])
video_surface.register()
picture = QImage(16, 16, QImage.Format.Format_RGB32)
picture.fill(QColor(0x33, 0x66, 0xAA))
for y in range(16):
    for x in range(8, 16):
        picture.setPixelColor(x, y, QColor(0xEE, 0x99, 0x22))
picture.save("check.webp", "WEBP", 100)
surface, sink = ("VideoOutput", "out") if DIRECT3D else ("VideoSurface", "out.videoSink")  # as VideoPlayer.qml has it
Path("check.qml").write_text('''
import QtQuick
import QtMultimedia
import AFO.Video
Rectangle {
    width: 64; height: 64; color: "white"
    MediaPlayer { source: "check.webp"; videoOutput: SINK; Component.onCompleted: play() }
    SURFACE { id: out; anchors.fill: parent }
}'''.replace("SINK", sink).replace("SURFACE", surface), encoding="ascii")
view = QQuickView()
view.setFlags(view.flags() | Qt.WindowType.Tool | Qt.WindowType.WindowDoesNotAcceptFocus)
view.setOpacity(0.0)  # seen by nobody, drawn all the same
view.setSource(QUrl.fromLocalFile("check.qml"))
if view.status() != QQuickView.Status.Ready:
    sys.exit("the player is not built: " + "; ".join(e.toString() for e in view.errors()))
class Frames(QObject):
    n = 0
    @Slot()
    def seen(self):
        self.n += 1
frames = Frames()
view.frameSwapped.connect(frames.seen)
view.show()
timer = QElapsedTimer()
timer.start()
while not frames.n and timer.elapsed() < 15000:  # a window on graphics not drawn yet is not grabbed: that waits forever
    QCoreApplication.processEvents()
if not frames.n:
    sys.exit("the player's window was never drawn")
def near(colour, r, g, b):
    return abs(colour.red() - r) + abs(colour.green() - g) + abs(colour.blue() - b) < 60
def drawn():
    shot = view.grabWindow()
    k = shot.devicePixelRatio()
    return (near(shot.pixelColor(int(16 * k), int(32 * k)), 0x33, 0x66, 0xAA)
            and near(shot.pixelColor(int(48 * k), int(32 * k)), 0xEE, 0x99, 0x22))
timer = QElapsedTimer()
timer.start()
while not drawn() and timer.elapsed() < 15000:
    QCoreApplication.processEvents()
if not drawn():
    sys.exit("the player drew no frame")
api = view.rendererInterface().graphicsApi().name
if api != ("Direct3D11" if DIRECT3D else "Software"):
    sys.exit("the player was drawn by " + api)
print("  player: ok (" + api + ")")
"""

# The window in the folder drawn by Direct3D 11 (Design.md, Д6.5, Д6.7): the build keeps of Qt what it needs (Addons
# cut to the player - its ShaderTools too), and this is a window as `python -m app` starts it on graphics, on Windows'
# own renderer, seen by nobody - the mark of a window on graphics from its showing to its first frame (Д6.3), the chat,
# the settings window, the command palette, a menu, the input's «Параметры», the Studio and the agent drawn (each a
# picture of many colours), the live glass under the input and under each popup (Д7.2: QtQuick.Effects is in the
# folder and its blur builds), no QML warning; hidden in the tray it keeps nothing of the graphics (Д6.6) and, shown
# again, draws again. The last line says it all (JSON); anything amiss - the exit code. tests/test_graphics.py runs it
# in the tests' Python
GRAPHICS_CHECK = """
import json, os, sys, time
os.environ["QT_QPA_PLATFORM"] = "windows"  # Direct3D needs a real window: offscreen, Qt draws with the processor
from pathlib import Path
from PySide6.QtCore import QMetaObject, QObject, Qt, Slot
from PySide6.QtQuick import QQuickItem
from app.ui import graphics
found = graphics.found_adapters()
warp = next(i for i, a in enumerate(found) if a["software"])  # Windows' own renderer: on any Windows, CI's too
graphics.use(graphics.Drawing("integrated", warp, found[warp]["name"], "the check"))
from PySide6.QtWidgets import QApplication
app = QApplication([])  # as python -m app
from app.ui.main import QuickApp
from common.paths import data_paths
root = data_paths().ensure().root
quick = QuickApp(app, data_paths().ensure(), connect=False, hidden=True)
window = quick.window
window.setFlags(window.flags() | Qt.WindowType.Tool | Qt.WindowType.WindowDoesNotAcceptFocus)
window.setOpacity(0.0)  # seen by nobody, drawn all the same
window.resize(1200, 800)
first = graphics.FirstFrame(window, root, "integrated")
window.show()
marked = (root / graphics.MARK).exists()


def settle(seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)


end = time.monotonic() + 30
while not first.drawn and time.monotonic() < end:
    app.processEvents()
    time.sleep(0.01)


def named(name):
    return next(o for o in window.findChildren(QObject) if o.objectName() == name)


def glass():  # the live glass seen now (Design.md, Д7.2): the input's card, a popup's ground
    return sum(1 for o in window.findChildren(QQuickItem) if o.objectName() == "liveGlass" and o.isVisible())


looks = []
OVER = ("settings", "palette", "menu", "input")  # over the chat: each on live glass, the input's card on its own
for step in ("chats",) + OVER + ("studio", "agent"):
    for popup in window.findChildren(QObject):
        if popup.inherits("QQuickPopup") and popup.property("opened"):
            QMetaObject.invokeMethod(popup, "close")
    if step == "settings":
        quick.controller.openUi("settings-look")
    elif step == "palette":
        QMetaObject.invokeMethod(named("palette"), "open")
    elif step == "menu":
        quick.controller.openUi("models")  # the model menu over the input
    elif step == "input":
        QMetaObject.invokeMethod(named("chatParamsPanel"), "open")  # «Параметры» on glass over the input
    else:
        quick.controller.setMode(step)
    settle(1.0)
    image = window.grabWindow()
    colours = {image.pixelColor(x, y).name() for x in range(0, image.width(), 40) for y in range(0, image.height(), 40)}
    looks.append([step, image.width(), image.height(), len(colours), glass()])
window.hide()  # in the tray: its video memory let go - and drawn again when shown
settle(1.0)
class Frames(QObject):  # of this thread: a lambda on frameSwapped is Python on Qt's render thread
    n = 0
    @Slot()
    def seen(self):
        self.n += 1
frames = Frames()
window.frameSwapped.connect(frames.seen)
window.show()
end = time.monotonic() + 20
while not frames.n and time.monotonic() < end:
    app.processEvents()
    time.sleep(0.01)
settle(0.5)
image = window.grabWindow()
colours = {image.pixelColor(x, y).name() for x in range(0, image.width(), 40) for y in range(0, image.height(), 40)}
looks.append(["again", image.width(), image.height(), len(colours) if frames.n else 0, glass()])
said = {"api": window.rendererInterface().graphicsApi().name, "drawn": first.drawn, "marked": marked,
        "left": (root / graphics.MARK).exists(), "looks": looks, "warnings": quick.warnings,
        "kept": [window.isPersistentGraphics(), window.isPersistentSceneGraph()]}
bare = [step for step, _w, _h, _c, seen in looks if seen < (2 if step in OVER else 1 if step == "chats" else 0)]
amiss = [what for what, wrong in (
    ("not Direct3D 11", said["api"] != "Direct3D11"), ("no first frame", not said["drawn"]),
    ("the mark of a window on graphics", not said["marked"] or said["left"]),
    ("a blank view: " + ", ".join(step for step, _w, _h, colours, _g in looks if colours <= 5),
     any(colours <= 5 for _s, _w, _h, colours, _g in looks)),
    ("no live glass: " + ", ".join(bare), bool(bare)),
    ("QML warnings", bool(said["warnings"])), ("graphics kept hidden", said["kept"] != [False, False])) if wrong]
if amiss:
    print("  graphics: " + "; ".join(amiss), file=sys.stderr)
else:
    print("  graphics: ok (Direct3D 11, " + found[warp]["name"] + ")")
print(json.dumps(said))
sys.stdout.flush()
sys.stderr.flush()
os._exit(1 if amiss else 0)
"""

# AFO.app's window drawn by Metal on a Mac's chip (Design.md, Д8.3): as `python -m app` starts it there - «Авто» takes
# Metal -, in a real AppKit window seen by nobody: the mark of a window on graphics from its showing to its first frame
# (Д6.3), the settings window opened over the chat, the live glass under it and under the input's card and the light of
# the glass's rim (Д7.2, Д11: QtQuick.Effects is in AFO.app and its blur builds on Metal), a picture of many colours,
# no QML warning. AFO's own shaders (Д11-Д15: the liquid lens, the rim's light, a button's bead, a list's fade): each
# is baked for Metal too (`--msl 12`; a shader baked for Windows alone stays unseen until its item is shown), and none
# the window made failed on Metal (Д15.11); a layer's shader is no child of its item - the drawn tree is walked.
# A Mac with no Metal device (a virtual one) draws with the processor: nothing of Metal to check, and it says
# so. The last line says it all (JSON); anything amiss - the exit code. tests/test_installer.py runs it in the tests'
# Python. Frames are counted by a QObject of this thread: a lambda on frameSwapped is Python on Qt's render thread
METAL_CHECK = """
import json, os, sys, time
os.environ["QT_QPA_PLATFORM"] = "cocoa"  # Metal draws a real AppKit window: offscreen, Qt draws with the processor
from PySide6.QtCore import Q_ARG, Q_RETURN_ARG, QMetaObject, QObject, QSettings, Qt, QUrl, Slot
from PySide6.QtGui import QShader
from PySide6.QtQml import QQmlComponent
from PySide6.QtQuick import QQuickItem
from app.ui import graphics
from common import mac_hardware
from common.paths import data_paths
device = mac_hardware.metal_device()
if device is None:
    print("  metal: skipped - this Mac has no Metal device (a virtual one): the processor draws the window")
    print(json.dumps({"device": None}))
    sys.exit(0)
paths = data_paths().ensure()
root = paths.root
drawing = graphics.choose(QSettings(str(root / "app.ini"), QSettings.Format.IniFormat), root, graphics.found_adapters())
graphics.use(drawing)
from PySide6.QtWidgets import QApplication
app = QApplication([])  # as python -m app
from app.ui.main import QML_DIR, QuickApp
quick = QuickApp(app, paths, connect=False, hidden=True)
window = quick.window
window.setOpacity(0.0)  # seen by nobody, drawn all the same
window.resize(1200, 800)
first = graphics.FirstFrame(window, root, drawing.way)


class Frames(QObject):
    n = 0
    @Slot()
    def seen(self):
        self.n += 1


frames = Frames()
window.frameSwapped.connect(frames.seen)
window.show()
marked = (root / graphics.MARK).exists()


def settle(seconds, until=lambda: False):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not until():
        app.processEvents()
        time.sleep(0.01)


settle(30, lambda: frames.n > 0)  # a window on graphics is not grabbed before its first frame: that waits for ever
quick.controller.openUi("settings-look")
settle(1.5)
image = window.grabWindow()
colours = {image.pixelColor(x, y).name() for x in range(0, image.width(), 40) for y in range(0, image.height(), 40)}
items = window.findChildren(QQuickItem)


def below(item):
    yield item
    for child in item.childItems():
        yield from below(child)


own = sorted((QML_DIR / "shaders").glob("*.qsb"))
unbaked = [f.name for f in own if QShader.Source.MslShader not in
           {key.source() for key in QShader.fromSerialized(f.read_bytes()).availableShaders()}]
maker = QQmlComponent(quick.engine)  # a shader's state is an enum Python cannot read: QML says its number
maker.setData(b"import QtQuick; QtObject { function state(e) { return e.status + 0 } }", QUrl())
teller = maker.create()
states = {}  # a shader's file: the states of the items drawn through it (0 - compiled, 1 - not yet, 2 - failed)
for o in {id(o): o for o in [*items, *below(window.contentItem())] if o.inherits("QQuickShaderEffect")}.values():
    state = QMetaObject.invokeMethod(teller, "state", Qt.ConnectionType.DirectConnection, Q_RETURN_ARG("QVariant"),
                                     Q_ARG("QVariant", o))
    states.setdefault(o.property("fragmentShader").fileName(), set()).add(int(state))
said = {"device": device["name"], "way": drawing.way, "reason": drawing.reason,
        "api": window.rendererInterface().graphicsApi().name, "frames": frames.n, "drawn": first.drawn,
        "marked": marked, "left": (root / graphics.MARK).exists(), "effects": quick.theme.effects,
        "glass": sorted({o.objectName() for o in items if o.objectName() in ("liveGlass", "liquidRim")}),
        "seen": sum(1 for o in items if o.objectName() == "liveGlass" and o.isVisible()),
        # where macOS has Liquid Glass the settings window stands on a plate of it, not on the live glass (Д15.17)
        "plates": sum(1 for plate in quick.mac_glass.said()["plates"] if not plate["hidden"]),
        "shaders": [f.name for f in own], "unbaked": unbaked,
        "compiled": sorted(name for name, of in states.items() if 0 in of),
        "failed": sorted(name for name, of in states.items() if 2 in of),
        "colours": len(colours), "warnings": quick.warnings}
amiss = [what for what, wrong in (
    ("not Metal: " + said["api"], said["api"] != "Metal"), ("no first frame", not said["drawn"]),
    ("the mark of a window on graphics", not said["marked"] or said["left"]), ("a blank view", len(colours) <= 5),
    ("no glass under the settings window (the live one, or macOS's own) and the input, or no light of its rim",
     said["seen"] + said["plates"] < 2 or said["glass"] != ["liquidRim", "liveGlass"]),
    ("shaders not baked for Metal: " + ", ".join(unbaked), bool(unbaked)),
    ("shaders that failed on Metal: " + ", ".join(said["failed"]), bool(said["failed"])),
    ("the glass's own shaders not drawn", not {"liquid.frag.qsb", "rim.frag.qsb"} <= set(said["compiled"])),
    ("QML warnings", bool(said["warnings"]))) if wrong]
if amiss:
    print("  metal: " + "; ".join(amiss), file=sys.stderr)
else:
    print("  metal: ok (" + device["name"] + ")")
print(json.dumps(said))
sys.stdout.flush()
sys.stderr.flush()
os._exit(1 if amiss else 0)
"""


def check(program: Path) -> None:
    """The folder works on its own: its Python finds the code and the libraries, the window is built, the video
    player shows a frame - drawn by the processor and by Direct3D 11 -, and the window is drawn by Direct3D 11 (Д6.7:
    what Qt needs for graphics is in the folder). A Mac's AFO.app (M4.1): the window through its launcher, the
    player's frame by the processor (Direct3D is Windows'), the window drawn by Metal on the chip with the live glass
    (Д8.3; a Mac without Metal says it is skipped), and afterwards its signature still holds - nothing was written
    into it."""
    mac = program.suffix == ".app"
    python = program / "Contents" / "MacOS" / "python" if mac else program / "python" / "python.exe"
    modules = "hub.server, hub.mcp_server, app.ui.main, tree_sitter_python, PySide6.QtQuick"
    modules += "" if mac else ", winpty"
    with tempfile.TemporaryDirectory(prefix="afo-check-") as scratch:
        env = isolated(Path(scratch))
        _run([str(python), "-c", f"import {modules}; print('  imports: ok')"], env=env, cwd=scratch)
        if mac:
            _run([str(program / "Contents" / "MacOS" / LAUNCHER), "--smoke"], env=env, cwd=scratch)
        else:
            _run([str(python), "-m", "app", "--smoke"], env=env, cwd=scratch)
        _run([str(python), "-c", PLAYER_CHECK], env=env, cwd=scratch)
        if mac:  # Metal is a Mac's (Д8.3)
            _run([str(python), "-c", METAL_CHECK], env=env, cwd=scratch)
        else:  # Direct3D 11 is Windows' (Д6.7)
            _run([str(python), "-c", PLAYER_CHECK, "direct3d"], env=env, cwd=scratch)
            _run([str(python), "-c", GRAPHICS_CHECK], env=env, cwd=scratch)
    if mac:
        verify(program)


def room(program: Path) -> int:
    """How long the install folder's path may be: Windows' paths end at 259 characters, and the deepest of the
    program's files must fit below it."""
    return 259 - 1 - max(len(str(p.relative_to(program))) for p in program.rglob("*"))


def installer(program: Path, out: Path = BUILD) -> Path:
    """Inno Setup's wizard around the folder: out/dist/AFO-Setup-<version>.exe."""
    from common import __version__

    compiler = iscc()
    if compiler is None:
        raise BuildError("Inno Setup 6 is not installed: winget install JRSoftware.InnoSetup")
    dist = out / "dist"
    _run([str(compiler), "/Qp", f"/DAppVersion={__version__}", f"/DSource={program}", f"/DOutputDir={dist}",
          f"/DMaxDir={room(program)}", str(ISS)])  # fmt: skip
    return dist / f"AFO-Setup-{__version__}.exe"


def checksum(made: Path) -> Path:
    """`<sha256>  <name>` beside the installer, as sha256sum writes it: the hub's update compares it with GitHub's
    digest (hub/release.py). A signature changes the file, so after signing it is written again."""
    target = made.with_name(made.name + ".sha256")
    target.write_text(f"{_sha256(made)}  {made.name}\n", encoding="ascii", newline="\n")
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m installer.build", description="AFO's installer")
    parser.add_argument("--folder", action="store_true", help="the program's folder only, no installer")
    parser.add_argument("--checksum", type=Path, metavar="FILE", help="only FILE.sha256 beside FILE (after signing)")
    args = parser.parse_args(argv)
    if args.checksum:
        print("ready:", checksum(args.checksum))
        return 0
    try:
        if sys.platform == "darwin":  # AFO.app (M4.1): signed before the check, which sees that it stays so
            program = mac_bundle()
            sign(program)
        else:
            program = folder()
        check(program)
        if args.folder:
            print("ready:", program)
            return 0
        made = dmg(program) if sys.platform == "darwin" else installer(program)
        checksum(made)
    except (BuildError, subprocess.CalledProcessError) as exc:
        print("not built:", exc, file=sys.stderr)
        return 1
    print(f"ready: {made} ({made.stat().st_size / 2**20:.0f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
