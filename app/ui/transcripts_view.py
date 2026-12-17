"""(86.4) «Расшифровка» in the window: a recording chosen and its language, how far it is heard, «Стоп» and
«Продолжить»; the text with times - a line clicked plays the recording from there; «Сохранить текст», «Сохранить
субтитры», «Субтитры в видео»; «Сводка, решения, задачи» by the chosen model (hub/transcripts.py)."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot

from common import i18n
from common.i18n import N_, tr

if TYPE_CHECKING:
    from .controller import Controller

STATUS = {"queued": N_("в очереди"), "running": N_("идёт"), "done": N_("готово"), "error": N_("остановилась"),
          "stopped": N_("остановлена")}  # fmt: skip


def clock(seconds: float) -> str:
    whole = int(seconds)
    hours, rest = divmod(whole, 3600)
    return f"{hours}:{rest // 60:02d}:{rest % 60:02d}" if hours else f"{rest // 60}:{rest % 60:02d}"


def card(found: dict[str, Any], progress: dict[str, Any] | None) -> dict[str, Any]:
    heard = (progress or {}).get("heard_s", found.get("heard_s", 0.0))
    total = (progress or {}).get("seconds") or found.get("seconds") or 0.0
    done = tr("Расшифровано {done} из {total}", done=clock(heard), total=clock(total)) if total else ""
    return {**found, "statusText": tr(STATUS.get(found.get("status", ""), "")), "doneText": done}


class TranscriptsView(QObject):
    changed = Signal()

    def __init__(self, app: Controller):
        super().__init__(app)
        self.app = app
        self._items: list[dict[str, Any]] = []
        self._progress: dict[str, dict[str, Any]] = {}
        self._open: dict[str, Any] = {}

    @Property(list, notify=changed)
    def items(self) -> list:
        return [card(t, self._progress.get(t["id"])) for t in self._items]

    @Property("QVariantMap", notify=changed)
    def current(self) -> dict:
        """The transcript open: its lines with their times, its summary."""
        if not self._open:
            return {}
        lines = [{**s, "time": clock(s["start"])} for s in self._open.get("segments", [])]
        summary = self._open.get("summary") or {}
        tasks = [" — ".join(p for p in (t.get("task"), t.get("who"), t.get("when")) if p)
                 for t in summary.get("tasks") or []]  # fmt: skip
        return {**card(self._open, self._progress.get(self._open["id"])), "lines": lines,
                "sourceUrl": QUrl.fromLocalFile(self._open["source"]).toString(),
                "summaryText": summary.get("summary", ""), "decisions": summary.get("decisions") or [],
                "tasks": tasks}  # fmt: skip

    @Property(list, notify=changed)
    def models(self) -> list:
        found = [{"id": m["id"], "name": m.get("name") or m["id"], "cloud": m.get("locality") == "cloud"}
                 for m in self.app.models.values() if m.get("enabled", True)]  # fmt: skip
        return sorted(found, key=lambda m: (m["cloud"], m["name"].casefold()))

    @Property(str, constant=True)
    def language(self) -> str:
        return i18n.language()

    @Slot()
    def load(self) -> None:
        if self.app.client is None or not hasattr(self.app.client, "transcripts"):
            return

        def show(data: dict[str, Any]) -> None:
            self._items = data.get("transcripts", [])
            self.changed.emit()

        self.app._call(lambda: self.app.client.transcripts(), show, lambda _e: None)

    @Slot(str, str)
    def make(self, url: str, language: str) -> None:
        path = QUrl(url).toLocalFile() or url
        if not path:
            return

        def done(found: dict[str, Any]) -> None:
            self._open = found
            self.open(found["id"])  # read again: its events may have come before this answer
            self.load()

        self.app.call_or_fail(lambda: self.app.client.make_transcript(path, language), done,
                              lambda e: self.app.show_error(tr("Не расшифровано: {error}", error=e)))  # fmt: skip

    @Slot(str)
    def open(self, transcript_id: str) -> None:
        def show(found: dict[str, Any]) -> None:
            self._open = found
            self.changed.emit()

        self.app._call(lambda: self.app.client.transcript(transcript_id), show, lambda _e: None)

    @Slot(str)
    def stop(self, transcript_id: str) -> None:
        self.app.call_or_fail(lambda: self.app.client.stop_transcript(transcript_id), lambda _r: self.load(),
                              lambda e: self.app.show_error(str(e)))  # fmt: skip

    @Slot(str)
    def resume(self, transcript_id: str) -> None:
        self.app.call_or_fail(lambda: self.app.client.resume_transcript(transcript_id), lambda _r: self.load(),
                              lambda e: self.app.show_error(str(e)))  # fmt: skip

    @Slot(str)
    def remove(self, transcript_id: str) -> None:
        if self._open.get("id") == transcript_id:
            self._open = {}
        self.app.call_or_fail(lambda: self.app.client.remove_transcript(transcript_id), lambda _r: self.load(),
                              lambda e: self.app.show_error(str(e)))  # fmt: skip

    @Slot(str, str)
    def save(self, kind: str, url: str) -> None:
        """«Сохранить текст» / «Сохранить субтитры»: the file written where the person chose."""
        transcript_id, target = self._open.get("id"), Path(QUrl(url).toLocalFile() or url)
        if not transcript_id:
            return

        def work() -> str:
            text = self.app.client.transcript_file(transcript_id, kind)
            target.write_bytes(text.encode("utf-8"))
            return str(target)

        self.app.call_or_fail(work, lambda path: self.app.flash(tr("Сохранено: {path}", path=path)),
                              lambda e: self.app.show_error(tr("Не сохранено: {error}", error=e)))  # fmt: skip

    @Slot(str)
    def subtitleVideo(self, url: str) -> None:
        transcript_id, video = self._open.get("id"), QUrl(url).toLocalFile() or url
        if not transcript_id or not video:
            return
        self.app.call_or_fail(lambda: self.app.client.transcript_subtitles(transcript_id, video),
                              lambda r: self.app.flash(tr("Видео с субтитрами: {path}", path=r.get("path", ""))),
                              lambda e: self.app.show_error(tr("Субтитры не вложены: {error}", error=e)))  # fmt: skip

    @Slot(str)
    def summarize(self, model_id: str) -> None:
        transcript_id = self._open.get("id")
        if not transcript_id or not model_id:
            return

        def done(summary: dict[str, Any]) -> None:
            if self._open.get("id") == transcript_id:
                self._open = {**self._open, "summary": summary}
                self.changed.emit()

        self.app.call_or_fail(lambda: self.app.client.transcript_summary(transcript_id, model_id), done,
                              lambda e: self.app.show_error(tr("Сводка не вышла: {error}", error=e)))  # fmt: skip

    def on_event(self, kind: str, payload: dict[str, Any]) -> None:
        if kind == "transcript.progress":
            self._progress[payload.get("id", "")] = payload
            self.changed.emit()
        elif kind == "transcript.changed":
            self._progress.pop(payload.get("id", ""), None)
            self.load()
            if self._open.get("id") == payload.get("id"):
                self.open(payload["id"])
