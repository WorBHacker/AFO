"""The window's every screen, sheet, dialog and menu as pictures, to compare its look before and after a step of
Design.md (Д0.1). Drawn offscreen with the tests' fake hub in a data folder of its own - nothing of the person's:

    python -m tests.shots <folder>                   every shot (about 90), about two minutes; one run at a time
    python -m tests.shots <folder> --graphics        the same, the window drawn by Direct3D 11 as on «Видеокарта»
                                                     (Д7.5: its live glass, its light) - on Windows' own renderer, in a
                                                     real window seen by nobody; on a Mac - by Metal on its chip, as
                                                     «Авто» draws it there (Д8.3)
    python -m tests.shots compare <before> <after>   the shots that differ, in how many points and where;
                                                     <after>/diff/ shows the changed points in magenta

tests/test_shots.py takes three of them in the ordinary run."""

import base64
import contextlib
import json
import os
import shutil
import sys
import tempfile
import time
import traceback
from collections import Counter
from collections.abc import Callable
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QMetaObject, QObject, QSettings, Slot
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter
from PySide6.QtQuick import QQuickItem

SIZE = (1440, 900)  # a usual screen
NARROWEST = (900, 560)  # the smallest the window allows
WAN = {"model_id": "wan", "name": "Wan2.2 TI2V 5B Turbo", "tier": "video", "size": 832, "steps": 4, "cfg": 1.0}
CHANGED = QColor("#ff00ff")


def pump(seconds: float) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        QGuiApplication.processEvents()
        time.sleep(0.01)


@contextlib.contextmanager
def steady():
    """A text field's caret does not blink while the shots are taken: else two shots of one screen differ by it."""
    hints = QGuiApplication.styleHints()
    flash = hints.cursorFlashTime()
    hints.setCursorFlashTime(0)
    try:
        yield
    finally:
        hints.setCursorFlashTime(flash)


class Shots:
    """Takes the shots of one window (a QuickApp on the tests' FakeClient) into a folder, one PNG a shot."""

    def __init__(self, quick, folder: Path) -> None:
        self.quick = quick
        self.app = quick.controller
        self.folder = folder
        self.folder.mkdir(parents=True, exist_ok=True)
        self.taken: list[str] = []
        self.failed: list[str] = []

    def settle(self) -> None:
        """The window's requests to the fake hub answered, its moves played out."""
        end = time.monotonic() + 5
        while self.app.bg.busy and time.monotonic() < end:
            QGuiApplication.processEvents()
            time.sleep(0.01)
        pump(0.35)

    def popups(self) -> list[QObject]:
        return [
            child
            for child in self.quick.window.findChildren(QObject)
            if child.inherits("QQuickPopup") and not child.inherits("QQuickToolTip")
        ]

    def close_all(self) -> None:
        for popup in self.popups():
            if popup.property("opened") or popup.property("visible"):
                QMetaObject.invokeMethod(popup, "close")
        pump(0.4)

    def shot(self, name: str, clean: bool = True) -> None:
        """`clean` - a screen's own shot: the question about a new program, which comes over every mode, closed first
        (its own shot is among the popups)."""
        if clean:
            self.close_all()
        self.quick.window.grabWindow()  # offscreen, the window lays its items out only when it is drawn
        pump(0.15)
        self.quick.window.grabWindow().save(str(self.folder / f"{name}.png"))
        self.taken.append(name)

    def step(self, what: str, take: Callable[[], None]) -> None:
        """One part of the shots: what fails is written down, the rest is still taken."""
        try:
            take()
        except Exception:
            self.failed.append(what)
            traceback.print_exc()

    def chats(self) -> None:
        self.app.setMode("chats")
        self.app.newChat()  # the mode remembers the chat opened last
        self.settle()
        self.shot("01-chats-new")
        self.app.openChat("c1")
        self.settle()
        self.shot("02-chats-open")

    def projects(self) -> None:
        self.app.setMode("projects")
        self.settle()
        self.shot("03-projects-start")
        self.app.projects.openProject("p1")
        self.settle()
        self.shot("04-project-overview")
        self.app.projects.openFile("src/app.py")
        self.settle()
        self.shot("05-project-file")
        self.app.terminals.setPanelOpen(True)
        self.settle()
        self.shot("06-project-terminal")
        self.app.terminals.setPanelOpen(False)
        self.step("project beside a chat", self.beside)

    def beside(self) -> None:
        """Д16.1: the overview in an area of two, a chat beside it - the user's own look (2026-12-17) found its title's
        badge out of its line and its git line cut there."""
        self.app.showProjectOverview()
        self.app.openBeside("c1")
        self.settle()
        self.shot("12-project-beside-chat")
        self.app.openBeside("c2")  # (Д16.7) a third: the second column holds two, one under the other
        self.settle()
        self.shot("13-three-areas")
        self.close_beside()
        self.app.setMode("chats")
        self.app.openChat("c1")
        self.app.openBeside("c2")  # two chats side by side: each its own rounded sheet, the ground between them
        self.settle()
        self.shot("14-two-chats")
        self.close_beside()

    def close_beside(self) -> None:
        for pane in [pane for pane in self.app.main.places if pane is not self.app.main.places[0]]:
            self.app.closePane(pane)
        self.settle()

    def agent(self) -> None:
        self.app.setMode("agent")
        self.settle()
        self.shot("07-agent")

    def studio(self) -> None:
        self.app.setMode("studio")
        self.settle()
        view = self.app.visual_view
        view.load()
        self.settle()
        self.shot("08-studio-picture")
        for number, mode in ((9, "video"), (10, "audio")):
            view.pickMode(mode)
            self.settle()
            self.shot(f"{number:02d}-studio-{mode}")
        view.pickMode("picture")
        self.app.film_view.setKind("director")
        self.settle()
        self.shot("11-studio-director")
        self.app.film_view.setKind("hand")
        self.settle()

    def live(self) -> None:
        """Д10's living elements in their states: the card of a video being made (Д15.8, the orb before it) - a model
        loading, its percent, in the light theme -, the orb of one that did not come out and of «Режиссёр» shooting
        its scenes, the card of a picture with its preview under the dots; the dots of a wait in both themes."""
        app, view, client = self.app, self.app.visual_view, self.app.client
        app.setMode("studio")
        view.open("Рыжая лиса бежит по снегу")
        view.pickMode("video")
        self.settle()
        view.draw()
        self.settle()
        job = {**client.visual_jobs_list[0], "status": "running"}
        app.on_event({"type": "visual.changed", "payload": {"job": job}})
        self.settle()
        self.shot("V1-card-loading")
        app.on_event({"type": "visual.progress", "payload": {"id": job["id"], "step": 9, "steps": 20,
                                                              "seconds": 40.0, "preview": ""}})  # fmt: skip
        self.settle()
        self.shot("V2-card-percent")
        app.setTheme("light")
        try:
            self.settle()
            self.shot("V3-card-light")
        finally:
            app.setTheme("dark")
        app.on_event({"type": "visual.changed", "payload": {"job": {**job, "status": "failed",
                                                                    "error": "движок остановился"}}})  # fmt: skip
        self.settle()
        self.shot("V4-orb-failed")
        app.on_event({"type": "visual.changed", "payload": {"job": {**job, "status": "cancelled"}}})
        films = app.film_view
        films.setKind("director")
        film = client.new_film({"idea": "Ролик о латунной лампе", "seconds": 15})["film"]
        films.load()
        self.settle()
        from tests.test_ui import film_scenes

        app.on_event({"type": "film.changed", "payload": {"film": {
            **film, "status": "filming", "updated_at": "2026-12-08T10:00:00.000Z",
            "scenes": film_scenes("done", "filming", "new", "new")}}})  # fmt: skip
        self.settle()
        self.shot("V5-director-orb")
        films.setKind("hand")
        view.pickMode("picture")
        self.settle()
        view.draw()  # a picture being drawn, its preview come: seen under the card's dots
        self.settle()
        drawn = {**client.visual_jobs_list[0], "status": "running"}
        app.on_event({"type": "visual.changed", "payload": {"job": drawn}})
        from tests.test_ui import PICTURE

        app.on_event({"type": "visual.progress", "payload": {
            "id": drawn["id"], "step": 3, "steps": 4, "preview": base64.b64encode(PICTURE).decode()}})  # fmt: skip
        self.settle()
        self.shot("V11-card-preview")
        app.on_event({"type": "visual.changed", "payload": {"job": {**drawn, "status": "cancelled"}}})
        self.settle()
        # Д10.3: the dots of a wait - «Найти новые» says «Ищу…» with them, and the line under the list
        sheet = self.quick.window.findChild(QObject, "programsSheet")
        for theme, name in (("dark", "V6-dots-dark"), ("light", "V7-dots-light")):
            app.setTheme(theme)
            self.close_all()
            QMetaObject.invokeMethod(sheet, "open")
            end = time.monotonic() + 1.5
            while not sheet.property("opened") and time.monotonic() < end:
                QGuiApplication.processEvents()
                time.sleep(0.01)
            self.settle()
            app.programs.scan()  # after it opened: opening reads the list anew
            self.settle()
            self.shot(name, clean=False)
        app.setTheme("dark")
        app.programs._show({"programs": client.program_list, "scanning": False})
        self.close_all()
        self.attached_files()

    def attached_files(self) -> None:
        """Д10.7: the composer's rows of files - read, being read, not read, too large - in both themes; files dragged
        over it."""
        from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
        from PySide6.QtGui import QDragEnterEvent, QDragLeaveEvent

        from app.ui.chat_pane import MAX_FILE_BYTES
        from tests.test_ui import item_named

        app, window = self.app, self.quick.window
        app.setMode("chats")
        app.openChat("c1")
        self.settle()
        folder = Path(tempfile.mkdtemp(prefix="afo-shots-files-"))
        try:
            names = ("отчёт за квартал.pdf", "кадр.png", "таблица.xlsx", "фильм.mp4")
            for name, size in zip(names, (380_000, 4_400_000, 12_000, MAX_FILE_BYTES + 1), strict=True):
                with (folder / name).open("wb") as handle:
                    handle.truncate(size)
            app.pane.attachFiles([str(folder / name) for name in names])
            self.settle()
            files = app.pane._files  # one being read (a cloud file downloading), one another program holds
            files[1] = {**files[1], "state": "reading", "got": 1_900_000}
            files[2] = {**files[2], "state": "failed", "why": "файл занят другой программой"}
            app.pane.attachmentsChanged.emit()
            for theme, name in (("dark", "V8-files-dark"), ("light", "V9-files-light")):
                app.setTheme(theme)
                self.settle()
                self.shot(name)
            app.setTheme("dark")
            field = item_named(window.contentItem(), "composerInput")
            window.grabWindow()
            point = field.mapToScene(QPointF(field.width() / 2, field.height() / 2)).toPoint()
            data = QMimeData()
            data.setUrls([QUrl.fromLocalFile(str(folder / name)) for name in names[:2]])
            left, none = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
            app.setMotion("on")  # the files fanned out on their spring: with less motion they stand straight
            try:
                QGuiApplication.sendEvent(window, QDragEnterEvent(point, Qt.DropAction.CopyAction, data, left, none))
                pump(1.5)
                self.shot("V10-files-drop")
                QGuiApplication.sendEvent(window, QDragLeaveEvent())
            finally:
                app.setMotion("off")
        finally:
            app.pane._reader.stop_all()
            app.pane._set_files([])
            self.settle()
            shutil.rmtree(folder, ignore_errors=True)

    def every_popup(self) -> None:
        """Every sheet, dialog, menu and popup of the window, one at a time over an open chat."""
        self.app.setMode("chats")
        self.app.openChat("c1")
        self.settle()
        for popup, name in named(self.popups()):
            self.step(f"popup {name}", lambda popup=popup, name=name: self.one_popup(popup, name))
        self.close_all()

    def one_popup(self, popup: QObject, name: str) -> None:
        self.close_all()
        QMetaObject.invokeMethod(popup, "open")
        end = time.monotonic() + 1.5
        while not popup.property("opened") and time.monotonic() < end:
            QGuiApplication.processEvents()
            time.sleep(0.01)
        if popup.property("opened"):  # one that needs its own data to open stays out
            self.settle()
            self.shot(f"p-{name}", clean=False)

    def settings(self) -> None:
        """Each page of the settings window (Д2.1): pages are not popups of their own, each is shot by itself."""
        pages = [item for item in self.quick.window.findChildren(QQuickItem) if item.property("navName") is not None]
        for page in pages:
            self.step(f"settings {page.objectName()}", lambda page=page: self.one_popup(page, page.objectName()))
        self.close_all()

    def light(self) -> None:
        self.app.setTheme("light")
        try:
            self.settle()
            self.app.setMode("chats")
            self.app.openChat("c1")
            self.settle()
            self.shot("L1-chats-light")
            self.app.setMode("projects")
            self.settle()
            self.shot("L2-project-light")
            self.app.setMode("studio")
            self.settle()
            self.shot("L3-studio-light")
        finally:
            self.app.setTheme("dark")

    def narrowest(self) -> None:
        width, height = NARROWEST
        self.quick.window.setWidth(width)
        self.quick.window.setHeight(height)
        try:
            for number, mode in enumerate(("chats", "projects", "agent", "studio"), 1):
                self.app.setMode(mode)
                self.settle()
                self.shot(f"N{number}-{mode}-{width}x{height}")
        finally:
            self.quick.window.setWidth(SIZE[0])
            self.quick.window.setHeight(SIZE[1])

    def every(self) -> None:
        if any(popup.property("opened") for popup in self.popups()):  # what opened by itself at the start
            self.shot("00-at-start", clean=False)
        for what, take in (("chats", self.chats), ("projects", self.projects), ("agent", self.agent),
                           ("studio", self.studio), ("popups", self.every_popup), ("settings", self.settings),
                           ("light", self.light), ("narrowest", self.narrowest),
                           ("live", self.live)):  # fmt: skip
            self.step(what, take)


def named(popups: list[QObject]) -> list[tuple[QObject, str]]:
    """Each popup with a name that stays the same from run to run: its own objectName, else the nearest named owner's
    and its kind, counted within that owner - not its place among all the window's popups, which a new menu moves."""
    seen: Counter[str] = Counter()
    found = []
    for popup in popups:
        name = popup.objectName()
        if not name:
            kind = popup.metaObject().className().split("_QML")[0]
            owner = popup.parent()
            while owner is not None and not owner.objectName():
                owner = owner.parent()
            base = f"{owner.objectName() if owner is not None else 'window'}-{kind}"
            seen[base] += 1
            name = f"{base}-{seen[base]}"
        found.append((popup, name))
    return found


def window(qapp, size: tuple[int, int] = SIZE, hidden: bool = False):
    """The window on the tests' fake hub, as the person sees it at first: the dark theme, a usual screen. Nothing
    moves (Д1.5, ui/motion «off»): a menu is shot open, not on its way. `hidden` - a real window (Д7.5), not shown
    until it is made one nobody sees (`shown`). On a Mac (Д8.5) the fake hub answers as a Mac's would: the chip's
    graphics in its one memory, the RAM without a commit limit (M2.1), the agent's two permissions (M5.3) - else the
    shots never show what only a Mac shows."""
    from app.ui.main import QuickApp
    from common.paths import data_paths
    from tests.test_ui import MAC_ACCESS, MAC_STATUS, FakeClient

    paths = data_paths().ensure()
    ini = QSettings(str(paths.root / "app.ini"), QSettings.Format.IniFormat)
    ini.setValue("ui/theme", "dark")
    ini.setValue("ui/motion", "off")
    ini.sync()
    quick = QuickApp(qapp, paths, connect=False, hidden=hidden)
    client = FakeClient()
    client.visual_videos = [dict(WAN)]  # the Studio's video tab with a model to show
    if sys.platform == "darwin":
        client.status = lambda: json.loads(json.dumps(MAC_STATUS))
        client.access_answer = json.loads(json.dumps(MAC_ACCESS))
    quick.controller.attach(client, start_events=False)
    quick.window.setWidth(size[0])
    quick.window.setHeight(size[1])
    return quick


def by_direct3d() -> tuple | None:
    """Before the first window (Design.md, Д7.5): Direct3D 11 on Windows' own renderer (Microsoft Basic Render Driver -
    on every Windows, a card or none), as graphics.use draws a window on «Видеокарта»: a real window, offscreen Qt
    draws with the processor. The drawing and the adapters, for «Отрисовка» to say it; None where there is none."""
    from app.ui import graphics

    found = graphics.found_adapters()
    warp = next((i for i, a in enumerate(found) if a["software"]), None)
    if warp is None:
        return None
    os.environ["QT_QPA_PLATFORM"] = "windows"
    drawing = graphics.Drawing("integrated", warp, found[warp]["name"], "the shots", reason="word")
    graphics.use(drawing)
    return drawing, found


def by_metal() -> tuple | None:
    """Before the first window, on a Mac (Design.md, Д8.5): Metal on its chip, as «Авто» draws the window there
    (Д8.3) - a real AppKit window: offscreen, Qt draws with the processor. The drawing and the adapters, as
    `by_direct3d`; None on a Mac without Metal (a virtual one, an Intel one)."""
    from app.ui import graphics

    found = graphics.found_adapters()
    drawing = graphics.decide("auto", found)
    if drawing.way == "cpu":
        return None
    os.environ["QT_QPA_PLATFORM"] = "cocoa"
    graphics.use(drawing)
    return drawing, found


class Frames(QObject):
    """The window's frames, counted on this thread: a slot of Python on frameSwapped would run on Qt's render thread
    (Design.md, «Точки риска», 4)."""

    def __init__(self) -> None:
        super().__init__()
        self.n = 0

    @Slot()
    def seen(self) -> None:
        self.n += 1


def shown(quick) -> None:
    """The window drawn by graphics, seen by nobody - no opacity, no taskbar, no focus - and its first frame drawn: a
    window on graphics grabbed before its first frame waits for ever (Д6.7)."""
    from PySide6.QtCore import Qt

    view = quick.window
    view.setFlags(view.flags() | Qt.WindowType.Tool | Qt.WindowType.WindowDoesNotAcceptFocus)
    view.setOpacity(0.0)
    frames = Frames()
    view.frameSwapped.connect(frames.seen)
    view.show()
    end = time.monotonic() + 30
    while not frames.n and time.monotonic() < end:
        QGuiApplication.processEvents()
        time.sleep(0.01)
    view.frameSwapped.disconnect(frames.seen)
    if not frames.n:
        raise RuntimeError("the window drawn by graphics never drew its first frame")


def difference(before: QImage, after: QImage) -> tuple[int, tuple[int, int, int, int], QImage]:
    """How many points differ, the box around them (left, top, right, bottom) and `after` dimmed with them in
    magenta. Rows are compared whole first: only a changed row is gone through point by point."""
    one = before.convertToFormat(QImage.Format.Format_ARGB32)
    other = after.convertToFormat(QImage.Format.Format_ARGB32)
    width, height, stride = one.width(), one.height(), one.bytesPerLine()
    bits_one, bits_other = bytes(one.constBits()), bytes(other.constBits())
    shown = other.copy()
    painter = QPainter(shown)
    painter.fillRect(shown.rect(), QColor(0, 0, 0, 150))
    painter.end()
    count, left, top, right, bottom = 0, width, height, -1, -1
    for y in range(height):
        start = y * stride
        row_one, row_other = bits_one[start : start + width * 4], bits_other[start : start + width * 4]
        if row_one == row_other:
            continue
        for x in range(width):
            if row_one[x * 4 : x * 4 + 4] != row_other[x * 4 : x * 4 + 4]:
                count += 1
                left, top, right, bottom = min(left, x), min(top, y), max(right, x), max(bottom, y)
                shown.setPixelColor(x, y, CHANGED)
    return count, (left, top, right, bottom), shown


def compare(before: Path, after: Path) -> list[str]:
    """A line for each shot that is not the same in the two folders; the changed points drawn into <after>/diff/."""
    lines = []
    diff = after / "diff"
    names = sorted({p.stem for p in before.glob("*.png")} | {p.stem for p in after.glob("*.png")})
    for name in names:
        one, other = before / f"{name}.png", after / f"{name}.png"
        if not one.exists() or not other.exists():
            lines.append(f"{name}: only in {'after' if not one.exists() else 'before'}")
            continue
        image_one, image_other = QImage(str(one)), QImage(str(other))
        if image_one.size() != image_other.size():
            lines.append(f"{name}: the size {image_one.width()}x{image_one.height()} -> "
                         f"{image_other.width()}x{image_other.height()}")  # fmt: skip
            continue
        count, (left, top, right, bottom), shown = difference(image_one, image_other)
        if count:
            diff.mkdir(exist_ok=True)
            shown.save(str(diff / f"{name}.png"))
            lines.append(f"{name}: {count} points differ, within x {left}..{right}, y {top}..{bottom}")
    return lines


def main(args: list[str]) -> int:
    if len(args) == 3 and args[0] == "compare":
        app = QGuiApplication.instance() or QGuiApplication([])  # noqa: F841 - QImage and QPainter want one
        lines = compare(Path(args[1]), Path(args[2]))
        print("\n".join(lines) if lines else "the same, point for point")
        return 1 if lines else 0
    graphics = "--graphics" in args
    args = [arg for arg in args if arg != "--graphics"]
    if len(args) != 1:
        print(__doc__)
        return 2
    from hub.gpu_prefs import KEY_ENV as GPU_PREFS_KEY_ENV
    from tests.conftest import drop_key, isolation

    folder = Path(args[0]).resolve()
    own = Path(tempfile.gettempdir()) / "afo-shots"  # one name for every run: the hub's sheet shows the data folder
    shutil.rmtree(own, ignore_errors=True)
    env = isolation(own)
    os.environ.update(env)  # before anything reads a path of the person's
    import tests.test_ui  # noqa: F401 - its import asks Qt for the processor (the window tests'): before the choice
    from app.ui.main import use_software_rendering

    chosen, api = None, "Metal" if sys.platform == "darwin" else "Direct3D11"
    if not graphics:
        use_software_rendering()
    elif (chosen := by_metal() if sys.platform == "darwin" else by_direct3d()) is None:
        print("--graphics: no Metal here (this Mac's chip has none)" if sys.platform == "darwin" else
              "--graphics: no Direct3D here (Windows' own renderer is not found)")  # fmt: skip
        return 2
    qapp = QGuiApplication.instance() or QGuiApplication([])
    with steady():
        quick = window(qapp, hidden=graphics)
        if chosen is not None:
            quick.controller.use_drawing(*chosen)
            shown(quick)
            drawn_by = quick.window.rendererInterface().graphicsApi().name
            if drawn_by != api or not quick.theme.property("effects"):
                raise RuntimeError(f"--graphics: the window is drawn by {drawn_by}, not by {api}")
        shots = Shots(quick, folder)
        shots.settle()
        shots.every()
        warnings = list(quick.warnings)
        quick.close()
    print(f"{len(shots.taken)} shots in {folder}; failed: {shots.failed or 'none'}; QML warnings: {len(warnings)}")
    for warning in warnings[:20]:
        print("  warning:", warning)
    drop_key(env[GPU_PREFS_KEY_ENV])
    shutil.rmtree(own, ignore_errors=True)
    sys.stdout.flush()
    os._exit(1 if shots.failed or warnings else 0)  # past whatever the fake client's threads still hold


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
