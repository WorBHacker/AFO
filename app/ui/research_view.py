"""(77.6) «Исследование» in the window: each chat's research (hub/research.py) as its card shows it - the plan of
questions, changed before «Начать»; how far it went; the sources; «Стоп», «Отчёт по найденному», «Открыть отчёт».
Kept by the chat, so two chats side by side show each its own."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QObject, Signal, Slot

from common.i18n import N_, tr

if TYPE_CHECKING:
    from .controller import Controller

STATUS = {"draft": N_("план"), "running": N_("идёт"), "stopped": N_("остановлено"), "writing": N_("пишет отчёт"),
          "done": N_("готово"), "error": N_("не вышло")}  # fmt: skip


def card(found: dict[str, Any] | None) -> dict[str, Any]:
    if not found:
        return {}
    limits = found.get("limits") or {}
    pages = tr("Прочитано страниц: {done} из {most}", done=found.get("pages", 0), most=limits.get("pages", 0))
    bounds = tr("до {searches} поисков, {pages} страниц, {minutes} мин", searches=limits.get("searches", 0),
                pages=limits.get("pages", 0), minutes=limits.get("minutes", 0))  # fmt: skip
    read = [{"title": s["title"] or s["url"], "url": s["url"], "facts": s.get("facts", 0), "error": s.get("error", "")}
            for s in found.get("sources", []) if s.get("fetched")]  # fmt: skip
    return {**found, "statusText": tr(STATUS.get(found.get("status", ""), "")), "pagesText": pages,
            "editable": found.get("status") in ("draft", "stopped", "error"), "limitsText": bounds,
            "shownSources": read}  # fmt: skip


class ResearchView(QObject):
    changed = Signal()

    def __init__(self, app: Controller):
        super().__init__(app)
        self.app = app
        self._all: dict[str, dict[str, Any]] = {}  # conversation -> its research's card
        self._doing: dict[str, str] = {}  # research -> what it does now («Ищу…», «Читаю…»)
        # research -> how many of its hub's «changed» came: an action's answer that comes after a newer word of the
        # hub is not kept (the window's calls are not ordered with its events: «Начать» answered after «готово»)
        self._heard: dict[str, int] = {}

    @Property("QVariantMap", notify=changed)
    def all(self) -> dict:
        return self._all

    @Property("QVariantMap", notify=changed)
    def doing(self) -> dict:
        return self._doing

    def _answer(self, research_id: str):
        """What keeps an action's answer: only if the hub has said nothing newer of the research since it was sent."""
        mark = self._heard.get(research_id, 0)

        def keep(found: dict[str, Any] | None) -> None:
            if self._heard.get(research_id, 0) == mark:
                self._keep(found)

        return keep

    def _keep(self, found: dict[str, Any] | None, conversation: str = "") -> None:
        cid = (found or {}).get("conversation_id") or conversation
        if cid:
            self._all = {**self._all, cid: card(found)}
            self.changed.emit()

    @Slot(str)
    def follow(self, conversation: str) -> None:
        """The chat's research read (its card shown) - once; events keep it fresh after."""
        if not conversation or conversation in self._all or self.app.client is None:
            return
        self._all = {**self._all, conversation: {}}
        self.app._call(lambda: self.app.client.research_of(conversation),
                       lambda data: self._keep(data.get("research"), conversation), lambda _e: None)  # fmt: skip

    @Slot(str, str, str)
    def begin(self, conversation: str, topic: str, model_id: str) -> None:
        """«Исследование» with the input's words as the topic: the chat's model drafts the plan."""
        topic = topic.strip()
        if not topic:
            self.app.flash(tr("Напишите тему исследования в поле и нажмите «Исследование»"))
            return

        def make() -> dict[str, Any]:
            cid = conversation or self.app.client.create_conversation(title=topic[:60])
            return {"cid": cid, "made": not conversation,
                    "research": self.app.client.begin_research(cid, topic, model_id)}  # fmt: skip

        def done(found: dict[str, Any]) -> None:
            if found["made"]:
                self.app.openChat(found["cid"])
            self._keep(found["research"])

        self.app.flash(tr("Составляю план вопросов…"))
        self.app.call_or_fail(make, done, lambda e: self.app.show_error(tr("Исследование не начато: {error}", error=e)))

    @Slot(str, list)
    def savePlan(self, research_id: str, questions: list) -> None:
        cleaned = [str(q).strip() for q in questions if str(q).strip()]
        self.app.call_or_fail(lambda: self.app.client.set_research_plan(research_id, cleaned),
                              self._answer(research_id),
                              lambda e: self.app.show_error(tr("План не сохранён: {error}", error=e)))  # fmt: skip

    @Slot(str, list)
    def start(self, research_id: str, questions: list) -> None:
        """«Начать»: the plan as it stands in the card, then the run - the person's one permission for it."""
        cleaned = [str(q).strip() for q in questions if str(q).strip()]

        def go() -> dict[str, Any]:
            self.app.client.set_research_plan(research_id, cleaned)
            return self.app.client.start_research(research_id)

        self.app.call_or_fail(go, self._answer(research_id), lambda e: self.app.show_error(str(e)))

    @Slot(str)
    def stop(self, research_id: str) -> None:
        self.app.call_or_fail(lambda: self.app.client.stop_research(research_id), self._answer(research_id),
                              lambda e: self.app.show_error(str(e)))  # fmt: skip

    @Slot(str)
    def report(self, research_id: str) -> None:
        self.app.call_or_fail(lambda: self.app.client.research_report(research_id), self._answer(research_id),
                              lambda e: self.app.show_error(tr("Отчёт не написан: {error}", error=e)))  # fmt: skip

    @Slot(str)
    def openReport(self, conversation: str) -> None:
        """The report's canvas beside the chat."""
        found = self._all.get(conversation) or {}
        pane = self.app.pane_of(conversation)
        if found.get("canvas_id") and pane is not None:
            pane.canvas_view.choose(found["canvas_id"])
            pane.canvas_view.open()

    def on_event(self, kind: str, payload: dict[str, Any]) -> None:
        if kind == "research.changed":
            found = payload.get("research") or {}
            if found.get("id"):
                self._heard[found["id"]] = self._heard.get(found["id"], 0) + 1
            self._keep(found)
        elif kind == "research.progress":
            rid = payload.get("research_id", "")
            what = tr("Ищу: вопрос {n}", n=int(payload.get("question", 0)) + 1) if payload.get("what") == "search" \
                else tr("Читаю: {url}", url=str(payload.get("url", ""))[:80])  # fmt: skip
            self._doing = {**self._doing, rid: what}
            self.changed.emit()
