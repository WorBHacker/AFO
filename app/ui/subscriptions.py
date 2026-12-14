"""The person's subscriptions (2026-12-14): models paid by them and not by the token, a section of «Подключения» - no
key and no password of the hub's there.

ChatGPT's models come through OpenAI's program Codex (hub/gateway/chatgpt_provider.py), Claude Code through its own CLI
(hub/claude_code.py). Each is signed in to in its own program: the window says whether the hub has found it, whose plan
it is and how much of its limits is spent, and asks the hub to look again after a sign-in.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices

from common.i18n import N_, plural, tr

from .. import presenter

if TYPE_CHECKING:
    from .controller import Controller

SITES = {"chatgpt": "https://openai.com/codex/", "claude-code": "https://claude.com/product/claude-code"}
CHATGPT_MORE = N_(
    "Модели OpenAI по вашей подписке ChatGPT: без ключа и без оплаты за токены — тратятся лимиты подписки. Работают "
    "они через программу Codex от OpenAI: установите её, войдите в ней в свою учётную запись ChatGPT и нажмите "
    "«Проверить». Вашего входа AFO не видит. По умолчанию OpenAI может учить свои модели на разговорах личных учётных "
    "записей — это выключается в настройках ChatGPT, в разделе «Управление данными»."
)
CLAUDE_MORE = N_(
    "Claude по вашей подписке — через программу Claude Code от Anthropic; она работает в папке проекта чата. "
    "Установите её, войдите в ней в свою учётную запись и нажмите «Проверить»."
)


def chatgpt_state(status: dict[str, Any], models: int) -> tuple[str, bool]:
    """What the row says of ChatGPT, and whether it is in order."""
    if not status:
        return tr("спрашиваю хаб…"), False
    if not status.get("installed"):
        return tr("программа Codex не найдена"), False
    if status.get("detail"):
        return tr("Codex не ответил — обновите его и проверьте ещё раз"), False
    if not status.get("signed_in"):
        return tr("Codex найден, но вход в ChatGPT в нём не выполнен"), False
    plan = str(status.get("plan") or "")
    words = [tr("план {plan}", plan=plan.replace("_", " ").title())] if plan else []
    words.append(f"{models} {plural(models, 'модель', 'модели', 'моделей')}")
    return " · ".join(words), True


class Subscriptions(QObject):
    changed = Signal()

    def __init__(self, app: Controller):
        super().__init__(app)
        self.app = app
        self._chatgpt: dict[str, Any] = {}
        self._busy = False
        for signal in (app.claudeCodeChanged, app.subscriptionChanged, app.modelChanged):
            signal.connect(self.changed)

    # --- ChatGPT's limits, for the list of models and the title bar's capsule ---

    def _limits(self) -> list[dict[str, Any]]:
        return self._chatgpt.get("limits") or []

    @property
    def line(self) -> str:
        return presenter.subscription(self._limits(), "ChatGPT")[0]

    @property
    def tip(self) -> str:
        return presenter.subscription(self._limits(), "ChatGPT")[1]

    @property
    def warn(self) -> bool:
        return presenter.subscription(self._limits(), "ChatGPT")[2]

    # --- what QML reads ---

    @Property(list, notify=changed)
    def rows(self) -> list:
        """Each subscription: {id, title, state in words, ok, more}."""
        app, line = self.app, self.line
        state, ok = chatgpt_state(self._chatgpt, sum(m.get("provider") == "chatgpt" for m in app.model_list))
        if ok and line:
            state += f" · {line}"
        claude = app.claudeCodeInstalled
        found = app.subscriptionLine or tr("программа найдена")
        return [
            {"id": "chatgpt", "title": "ChatGPT", "state": tr("проверяю…") if self._busy else state, "ok": ok,
             "more": tr(CHATGPT_MORE)},
            {"id": "claude-code", "title": "Claude Code", "state": found if claude else tr("программа не найдена"),
             "ok": claude, "more": tr(CLAUDE_MORE)},
        ]  # fmt: skip

    @Property(bool, notify=changed)
    def busy(self) -> bool:
        return self._busy

    # --- talking to the hub ---

    def load(self) -> None:
        self.app._call(lambda: self.app.client.chatgpt(), self._set, lambda _e: None)

    def _set(self, status: dict[str, Any]) -> None:
        if status != self._chatgpt:
            self._chatgpt = status
            self._tell()

    def _tell(self) -> None:
        self.app.subscriptionChanged.emit()  # the capsule, and `changed` after it
        self.app.modelChanged.emit()  # the list of models says the limits at its models

    @Slot(str)
    def check(self, which: str) -> None:
        """«Проверить»: installed or signed in to a moment ago."""
        if self._busy or self.app.client is None:
            return
        self._busy = True
        self.changed.emit()

        def done(status: dict[str, Any]) -> None:
            self._busy = False
            if which == "chatgpt":
                self._set(status)
            self.app.load_claude_code()
            self.changed.emit()

        def failed(error: Exception) -> None:
            self._busy = False
            self.changed.emit()
            self.app.show_error(tr("Подписка не проверена: {error}", error=error))

        look = self.app.client.chatgpt_look if which == "chatgpt" else self.app.client.claude_code
        self.app.call_or_fail(lambda: look(), done, failed)

    @Slot(str)
    def openSite(self, which: str) -> None:
        if site := SITES.get(which):
            QDesktopServices.openUrl(QUrl(site))

    def on_event(self, kind: str, payload: dict[str, Any]) -> None:
        if kind == "chatgpt.limits" and self._chatgpt:
            self._set({**self._chatgpt, "limits": payload.get("limits") or []})
