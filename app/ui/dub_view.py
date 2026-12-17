"""(87.6) «Перевести ролик» in the window: a video, the language, «Только субтитры» or «Закадровый голос», the voice
and the model; how far it went; the lines of the translation, each changed before it is voiced; «Сделать ролик»;
the video made, played (hub/dubbing.py)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot

from common.i18n import N_, tr

if TYPE_CHECKING:
    from .controller import Controller

STATUS = {"hearing": N_("слушаю ролик"), "translating": N_("перевожу"), "ready": N_("строки готовы"),
          "making": N_("делаю ролик"), "done": N_("готово"), "error": N_("остановилось"),
          "stopped": N_("остановлено")}  # fmt: skip


class DubView(QObject):
    changed = Signal()

    def __init__(self, app: Controller):
        super().__init__(app)
        self.app = app
        self._items: list[dict[str, Any]] = []
        self._open: dict[str, Any] = {}
        self._progress: dict[str, dict[str, int]] = {}

    @Property(list, notify=changed)
    def items(self) -> list:
        return [{**d, "statusText": tr(STATUS.get(d["status"], ""))} for d in self._items]

    @Property("QVariantMap", notify=changed)
    def current(self) -> dict:
        if not self._open:
            return {}
        made = self._progress.get(self._open["id"])
        return {**self._open, "statusText": tr(STATUS.get(self._open["status"], "")),
                "madeText": tr("Озвучено {done} из {total}", done=made["done"], total=made["total"]) if made else "",
                "resultUrl": QUrl.fromLocalFile(self._open["result"]).toString() if self._open.get("result") else "",
                "lines": [{**x, "longText": tr("Эта строка не помещается в своё время") if x.get("long") else ""}
                          for x in self._open.get("lines", [])]}  # fmt: skip

    @Property(list, notify=changed)
    def models(self) -> list:
        found = [{"id": m["id"], "name": m.get("name") or m["id"], "cloud": m.get("locality") == "cloud"}
                 for m in self.app.models.values() if m.get("enabled", True)]  # fmt: skip
        return sorted(found, key=lambda m: (m["cloud"], m["name"].casefold()))

    @Slot()
    def load(self) -> None:
        if self.app.client is None or not hasattr(self.app.client, "dubs"):
            return

        def show(data: dict[str, Any]) -> None:
            self._items = data.get("dubs", [])
            self.changed.emit()

        self.app._call(lambda: self.app.client.dubs(), show, lambda _e: None)

    @Slot(str, str, str, str, str)
    def make(self, url: str, language: str, mode: str, voice: str, model_id: str) -> None:
        path = QUrl(url).toLocalFile() or url
        if not path or not model_id:
            return

        def done(found: dict[str, Any]) -> None:
            self._open = found
            self.open(found["id"])
            self.load()

        self.app.call_or_fail(lambda: self.app.client.make_dub(path, language, mode, voice, model_id), done,
                              lambda e: self.app.show_error(tr("Ролик не переведён: {error}", error=e)))  # fmt: skip

    @Slot(str)
    def open(self, dub_id: str) -> None:
        def show(found: dict[str, Any]) -> None:
            self._open = found
            self.changed.emit()

        self.app._call(lambda: self.app.client.dub(dub_id), show, lambda _e: None)

    @Slot(int, str)
    def setLine(self, number: int, text: str) -> None:
        dub_id = self._open.get("id")
        if not dub_id:
            return

        def show(found: dict[str, Any]) -> None:
            self._open = found
            self.changed.emit()

        self.app.call_or_fail(lambda: self.app.client.set_dub_lines(dub_id, [{"number": number, "text": text}]), show,
                              lambda e: self.app.show_error(str(e)))  # fmt: skip

    @Slot()
    def start(self) -> None:
        dub_id = self._open.get("id")
        if dub_id:
            self.app.call_or_fail(lambda: self.app.client.start_dub(dub_id), lambda _r: self.open(dub_id),
                                  lambda e: self.app.show_error(tr("Ролик не сделан: {error}", error=e)))  # fmt: skip

    @Slot(str)
    def stop(self, dub_id: str) -> None:
        self.app.call_or_fail(lambda: self.app.client.stop_dub(dub_id), lambda _r: self.load(),
                              lambda e: self.app.show_error(str(e)))  # fmt: skip

    @Slot(str)
    def remove(self, dub_id: str) -> None:
        if self._open.get("id") == dub_id:
            self._open = {}
        self.app.call_or_fail(lambda: self.app.client.remove_dub(dub_id), lambda _r: self.load(),
                              lambda e: self.app.show_error(str(e)))  # fmt: skip

    def on_event(self, kind: str, payload: dict[str, Any]) -> None:
        if kind == "dub.progress":
            self._progress[payload.get("id", "")] = {"done": payload.get("done", 0), "total": payload.get("total", 0)}
            self.changed.emit()
        elif kind == "dub.changed":
            self._progress.pop(payload.get("id", ""), None)
            self.load()
            if self._open.get("id") == payload.get("id"):
                self.open(payload["id"])
