"""App entry point: `python -m app` opens the chat window, which finds the hub or starts it (D2, D3); one AFO at a
time (43.1: a second start shows the first window), `--tray` starts it in the tray (Windows' login).

The window is Qt Quick, drawn as app/ui/graphics.py chooses at the start (Design.md, Д6: the processor unless the
screens hang on an integrated graphics, or the person's word). `--smoke` builds the window without connecting and
exits: a check that the GUI starts.
"""

from __future__ import annotations

import argparse
import ctypes
import faulthandler
import logging
import sys

from PySide6 import __version__ as pyside_version
from PySide6.QtCore import QSettings, QtMsgType, qInstallMessageHandler
from PySide6.QtWidgets import QApplication, QSystemTrayIcon

from common import __version__, crashes, shellpath
from common.logging_setup import setup_logging
from common.paths import data_paths
from hub.secret_filter import clean

from .single import Single, ask_running, hold
from .ui import brand, graphics, translator
from .ui.hitches import HitchWatch
from .ui.main import QuickApp

APP_ID = "AFO.App"  # the taskbar's group: the window's, and the installer's shortcuts' (installer/afo.iss)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app", description="AFO window")
    parser.add_argument("--smoke", action="store_true", help="build the window, do not connect, exit")
    parser.add_argument("--tray", action="store_true", help="start in the tray, without the window (Windows' login)")
    args = parser.parse_args(argv)

    log = setup_logging("app", redact=clean)
    logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per hub call is noise
    log.info("AFO app %s (PySide6 %s)", __version__, pyside_version)
    shellpath.adopt()  # a Mac started from the Finder: the login shell's PATH, for the hub and VS Code too (M1.5в)
    paths = data_paths().ensure()
    # one AFO (43.1): who holds the lock is the window, and only the window reads and writes app-crash.log (ВО4) - a
    # second start found there the living window's record of an exception Windows had caught, with no end of its
    # session after it, and wrote the window down as crashed
    lock = None if args.smoke else hold(paths.root)
    qt_warnings_to_log()
    if lock is not None:
        crashes.watch(paths.logs / "app-crash.log")
    elif args.smoke:  # the check that the window builds: a file of its own, written anew each time
        faulthandler.enable(open(paths.logs / "app-smoke-crash.log", "w", encoding="utf-8"), all_threads=True)  # noqa: SIM115
    if sys.platform == "win32":
        # the taskbar groups the window as AFO, not as python.exe
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    # what draws the window (Design.md, Д6): the one AFO reads and keeps the mark of a window that never drew (Д6.3)
    root = paths.root if lock is not None else None
    adapters = graphics.found_adapters()
    drawing = graphics.choose(QSettings(str(paths.root / "app.ini"), QSettings.Format.IniFormat), root, adapters)
    graphics.use(drawing)
    app = QApplication(sys.argv[:1])  # QtWidgets for the tray icon and its menu (D21); QML runs on it
    app.setApplicationName("AFO")
    app.setWindowIcon(brand.icon())
    single = None
    if not args.smoke:  # a second start asks the first to show its window and leaves
        if lock is None:
            return 0 if ask_running(paths.root, "tray" if args.tray else "show") else 3
        single = Single(paths.root, lock)
    language = translator.use(app, QSettings(str(paths.root / "app.ini"), QSettings.Format.IniFormat))
    log.info("language: %s", language)
    hidden = args.tray and QSystemTrayIcon.isSystemTrayAvailable()  # no tray: the window, or AFO could not be found
    quick = QuickApp(app, paths, connect=not args.smoke, hidden=hidden)
    if drawing.index >= 0 and root is not None:  # drawn by graphics: its mark from its showing to its first frame
        graphics.FirstFrame(quick.window, root, drawing.way)
    quick.controller.use_drawing(drawing, adapters)  # «Отрисовка» says it; a fall is told once (Д6.3, Д6.4)
    if single is not None:
        quick.single = single
        single.asked.connect(quick.asked)
    if args.smoke:
        log.info("smoke check: the window was built (%d QML warnings)", len(quick.warnings))
        quick.close()
        return 1 if quick.warnings else 0
    quick.listen_keys()  # (68.5) the dictation's key, heard from any program - in the tray too
    hitches = HitchWatch(app)  # a lag the person sees leaves a line in the log: how long, and where (2026-11-05)
    hitches.start()
    code = app.exec()
    hitches.stop()
    log.info("the window closed (exit code %s)", code)
    return code


def watch_for_crashes(log: logging.Logger) -> None:
    """A native crash (in Qt, not in Python) leaves the Python stacks in data/logs/app-crash.log - and only a record
    the window did not live through counts as one (common/crashes.py, 23.2) -, and Qt's own warnings join the log:
    without them a crash or a freeze leaves no trace at all. For the one window only: `main` calls its two halves
    itself, the first of them once it holds the window's lock."""
    crashes.watch(data_paths().logs / "app-crash.log")
    qt_warnings_to_log()


def qt_warnings_to_log() -> None:
    qt_log = logging.getLogger("app.qt")
    levels = {QtMsgType.QtWarningMsg: logging.WARNING, QtMsgType.QtCriticalMsg: logging.ERROR,
              QtMsgType.QtFatalMsg: logging.CRITICAL}  # fmt: skip

    def handler(kind: QtMsgType, context, message: str) -> None:
        if kind in levels and ".qml:" not in message:  # QML warnings are logged by the window already
            qt_log.log(levels[kind], "%s", message)

    qInstallMessageHandler(handler)


if __name__ == "__main__":
    raise SystemExit(main())
