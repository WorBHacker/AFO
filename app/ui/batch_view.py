"""(79.6) «Пачка» in the window: a new batch - its source (a folder or a table), the request for each item, the model,
«Не дороже» for a cloud one, «Только ночью», «Ждать свободную видеокарту»; the batches - how far each went, «Пауза»,
«Продолжить», «Стоп», «Открыть таблицу» (hub/batch.py)."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot

from common.i18n import N_, tr

if TYPE_CHECKING:
    from .controller import Controller

STATUS = {"queued": N_("в очереди"), "running": N_("идёт"), "paused": N_("на паузе"), "stopped": N_("остановлена"),
          "done": N_("готова"), "error": N_("остановилась")}  # fmt: skip


def card(found: dict[str, Any]) -> dict[str, Any]:
    return {**found, "statusText": tr(STATUS.get(found.get("status", ""), "")),
            "doneText": tr("Сделано {done} из {total}", done=found.get("done", 0), total=found.get("total", 0)),
            "failedText": tr("Не вышло: {count}", count=found["failed"]) if found.get("failed") else "",
            "estimateText": tr("по первым трём — около {usd} $", usd=f"{found['estimate_usd']:.2f}")
            if found.get("estimate_usd") else ""}  # fmt: skip


class BatchesView(QObject):
    changed = Signal()

    def __init__(self, app: Controller):
        super().__init__(app)
        self.app = app
        self._items: list[dict[str, Any]] = []

    @Property(list, notify=changed)
    def items(self) -> list:
        return self._items

    @Property(list, notify=changed)
    def models(self) -> list:
        """The models a batch may ask: local first."""
        found = [{"id": m["id"], "name": m.get("name") or m["id"], "cloud": m.get("locality") == "cloud"}
                 for m in self.app.models.values() if m.get("enabled", True)]  # fmt: skip
        return sorted(found, key=lambda m: (m["cloud"], m["name"].casefold()))

    @Slot()
    def load(self) -> None:
        if self.app.client is None:
            return

        def show(data: dict[str, Any]) -> None:
            self._items = [card(b) for b in data.get("batches", [])]
            self.changed.emit()

        self.app._call(lambda: self.app.client.batches(), show, lambda _e: None)

    def _keep(self, found: dict[str, Any]) -> None:
        if not found or not found.get("id"):
            return
        shown = card(found)
        if any(b["id"] == found["id"] for b in self._items):
            self._items = [shown if b["id"] == found["id"] else b for b in self._items]
        else:
            self._items = [shown, *self._items]
        self.changed.emit()

    @Slot(str, str, str, str, bool, bool)
    def make(self, source: str, prompt: str, model_id: str, limit: str, night_only: bool, wait_still: bool) -> None:
        source = QUrl(source).toLocalFile() if source.startswith("file:") else source.strip()
        body: dict[str, Any] = {"source": source, "prompt": prompt.strip(), "model_id": model_id,
                                "night_only": night_only, "wait_still": wait_still}  # fmt: skip
        if limit.strip():
            try:
                body["limit_usd"] = float(limit.replace(",", ".").strip())
            except ValueError:
                self.app.show_error(tr("«Не дороже» — число долларов, например 2,5"))
                return
        self.app.call_or_fail(lambda: self.app.client.make_batch(body), self._keep,
                              lambda e: self.app.show_error(tr("Пачка не начата: {error}", error=e)))  # fmt: skip

    @Slot(str)
    def pause(self, batch_id: str) -> None:
        self.app.call_or_fail(lambda: self.app.client.pause_batch(batch_id), self._keep,
                              lambda e: self.app.show_error(str(e)))  # fmt: skip

    @Slot(str)
    def resume(self, batch_id: str) -> None:
        self.app.call_or_fail(lambda: self.app.client.resume_batch(batch_id), self._keep,
                              lambda e: self.app.show_error(str(e)))  # fmt: skip

    @Slot(str)
    def stop(self, batch_id: str) -> None:
        self.app.call_or_fail(lambda: self.app.client.stop_batch(batch_id), self._keep,
                              lambda e: self.app.show_error(str(e)))  # fmt: skip

    @Slot(str, result=str)
    def localPath(self, url: str) -> str:
        return QUrl(url).toLocalFile() if url.startswith("file:") else url

    @Slot(str)
    def openTable(self, batch_id: str) -> None:
        found = next((b for b in self._items if b["id"] == batch_id), None)
        if found and found.get("table") and Path(found["table"]).is_file():
            self.app.openFile(found["table"])
        elif found:
            self.app.showFile(found.get("output", ""))

    def on_event(self, kind: str, payload: dict[str, Any]) -> None:
        if kind == "batch.changed":
            self._keep(payload.get("batch") or {})
