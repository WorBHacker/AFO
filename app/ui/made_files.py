"""(73.4, 73.7) A file a model made - in a chat or in an agent's task (hub/made_files.py) - opened in the system's
program for it, picked out in its folder, saved where the person chooses. The hub keeps it in data/files/<chat>/; a
window on the hub's computer takes it from there, one on another computer fetches it from the hub first."""

from __future__ import annotations

import shutil
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QStandardPaths, QUrl

from common.i18n import tr

if TYPE_CHECKING:
    from .controller import Controller


def plain(name: str) -> bool:
    return bool(name) and name == Path(name).name and not name.startswith(".")


def local(app: Controller, chat: str, name: str) -> Path | None:
    if not chat or not plain(name):
        return None
    path = app.paths.made_files / chat / name
    return path if path.is_file() else None


def with_file(app: Controller, chat: str, name: str, then: Callable[[Path], None]) -> None:
    """`then` with the file's path: where the hub keeps it, else fetched into a folder of its own."""
    path = local(app, chat, name)
    if path is not None:
        then(path)
        return
    if not chat or not plain(name):
        return

    def keep(data: bytes) -> None:
        folder = Path(tempfile.gettempdir()) / "AFO" / "files" / chat
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(data)
        then(folder / name)

    app._call(lambda: app.client.made_file(chat, name), keep,
              lambda e: app.show_error(tr("Файл не получен: {error}", error=e)))  # fmt: skip


def save_target(name: str) -> str:
    """Where «Сохранить как…» proposes to put a file: the person's Documents, under its own name."""
    folder = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
    return QUrl.fromLocalFile(str(Path(folder or Path.home()) / name)).toString()


def save_copy(app: Controller, chat: str, name: str, url: str) -> None:
    """«Сохранить как…»: a copy where the person chose; the chat's own stays."""
    if not url:
        return
    target = Path(QUrl(url).toLocalFile() if url.startswith("file:") else url)

    def copy(path: Path) -> None:
        try:
            shutil.copyfile(path, target)
        except OSError as exc:
            app.show_error(tr("Не сохранено: {error}", error=exc))
            return
        app.flash(tr("Сохранено: {path}", path=str(target)))

    with_file(app, chat, name, copy)


def open_file(app: Controller, chat: str, name: str) -> None:
    with_file(app, chat, name, lambda path: app.openFile(str(path)))


def show_file(app: Controller, chat: str, name: str) -> None:
    with_file(app, chat, name, lambda path: app.showFile(str(path)))
