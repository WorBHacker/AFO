"""The approval queue in the window (stage 4, D17, D18; stage 7, D38): what agents wait to be allowed, and the
user's answers.

Claude Code's permission requests (and the hub's own agents') come from the hub with a preview: the command, the
diff of the file as it would become, the address. The open chat's requests show as a card at the top of that chat,
oldest first ("1 из N"): that chat stands still until they are answered. The shield in the title bar counts the
requests of every chat; its list says who waits and opens that chat. A request with no chat (an outside MCP client)
is answered in the list itself. The user allows once, for the rest of the chat, always in the project, or denies
with a comment the agent reads.

A write of several hunks (17.3, D51) shows each with a tick, on by default; unticked ones are left out - the
answer allows the rest this once, with the comment saying why (the agent reads it).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QObject, Signal, Slot

from common.i18n import N_, tr

from .feed_rows import moment
from .models import RowModel
from .rows import model_name

if TYPE_CHECKING:
    from .chat_pane import ChatPane
    from .controller import Controller

HUB_CLAUDE_CODE = "hub-claude-code"  # the client the hub gives the Claude Code it starts
# an agent's (D40)
SCOPE_WORDS = {"set_plan": N_("все новые планы этой задачи"), "start_step": N_("все шаги этой задачи")}
PREVIEW_LINES = 400
RULES_BY, BLOCKED_SHOWN = "rules", 20  # a refusal of «Доверенный»'s rules (hub/approvals.py), and how many are listed
QUEUE_ROLES = ["key", "id", "title", "tool", "kind", "icon", "who", "where", "note", "previewKind", "lines",
               "destructive", "alwaysAsk", "chatScope", "projectScope", "conversationId", "readOthers", "time",
               "hunks", "ticked", "hunkCount", "allowText"]  # fmt: skip


def short_path(path: str, roots: list[str]) -> str:
    """A path inside a project, from the project's folder; others as they are."""
    norm = path.replace("\\", "/")
    for root in roots:
        base = root.replace("\\", "/").rstrip("/") + "/"
        if norm.lower().startswith(base.lower()):
            return norm[len(base) :]
    return norm


def title(tool: str, data: dict[str, Any], roots: list[str]) -> str:
    """What the agent wants, in a few words: Claude Code's tools and the hub's own (their paths are the project's)."""
    path = short_path(str(data.get("file_path") or data.get("notebook_path") or data.get("path") or ""), roots)
    match tool:
        case "Bash" | "PowerShell" | "run_command":
            return tr("Выполнить команду")
        case "Edit" | "MultiEdit" | "edit_file":
            return tr("Править {path}", path=path)
        case "Write" | "write_file":
            return tr("Записать {path}", path=path)
        case "NotebookEdit":
            return tr("Править блокнот {path}", path=path)
        case "WebFetch" | "web_fetch":
            return tr("Открыть {url}", url=data.get("url", ""))
        case "WebSearch" | "web_search":
            return tr("Искать в сети «{query}»", query=data.get("query", ""))
        case "set_plan":  # an autonomous agent's (D40)
            if data.get("version", 1) != 1:
                return tr("Утвердить план (версия {version})", version=data["version"])
            return tr("Утвердить план")
        case "start_step":
            return tr("Начать шаг {step}: {title}", step=data.get("step"), title=data.get("title", ""))
        case "remember":
            if data.get("about"):
                return tr("Запомнить личные данные о «{about}»", about=data["about"])
            return tr("Запомнить личные данные")
        case "run_python":
            return tr("Запустить скрипт Python")
        case "goal_rollback":  # a goal's dead end (11.6)
            return tr("Вернуть файлы к точке «{checkpoint}»", checkpoint=data.get("checkpoint", ""))
        case "mail_send":  # a letter from the user's address (9.4b)
            return tr("Отправить письмо: {subject}", subject=data.get("subject", ""))
        case "http_request":
            return tr("Запрос в сеть: {method} {url}", method=data.get("method", "GET"), url=data.get("url", ""))
    if tool.startswith("mcp__") and "__" in tool[5:]:  # an outside MCP server's tool (9.5)
        server, _, name = tool[5:].partition("__")
        return f"MCP «{server}»: {name}"
    return tr("Вызвать {tool}", tool=tool)


def preview_lines(preview: dict[str, Any]) -> list[dict[str, str]]:
    """The preview as lines for the window: a diff's lines marked added / removed / place."""
    text = str(preview.get("text") or "")
    lines = text.splitlines()[:PREVIEW_LINES]
    if preview.get("kind") != "diff":
        return [{"text": line, "mark": ""} for line in lines]
    out = []
    for line in lines:
        if line.startswith(("+++", "---")):
            mark = "file"
        elif line.startswith("@@"):
            mark = "hunk"
        else:
            mark = {"+": "add", "-": "del"}.get(line[:1], "")
        out.append({"text": line, "mark": mark})
    return out


def hunk_rows(preview: dict[str, Any], skipped: set[int]) -> list[dict[str, Any]]:
    """A write's hunks with their ticks (17.3) - only when there are two or more: one is the whole, nothing to
    choose."""
    hunks = preview.get("hunks") or []
    if len(hunks) < 2:
        return []
    return [{"index": h["index"], "number": h["index"] + 1, "header": h["header"], "ticked": h["index"] not in skipped,
             "lines": preview_lines({"kind": "diff", "text": h["text"]})} for h in hunks]  # fmt: skip


def asker(approval: dict[str, Any], speakers: dict[str, str]) -> str:
    """Who asks: Claude Code, an outside client by its name, or the model of the chat (or agent run) it works in."""
    if approval.get("client") == HUB_CLAUDE_CODE:
        return "Claude Code"
    return approval.get("client") or speakers.get(approval.get("conversation_id") or "") or tr("Агент")


def approval_rows(
    approvals: list[dict[str, Any]],
    *,
    projects: dict[str, dict[str, Any]],
    chats: dict[str, str],
    speakers: dict[str, str] | None = None,
    tasks: dict[str, str] | None = None,
    skipped: dict[str, set[int]] | None = None,
) -> list[dict[str, Any]]:
    """`speakers`: a chat's model by name, for the requests of the hub's own models (they come with no client);
    `tasks`: the open coordinator's tasks' runs - «[a] «Писатель»» (16.4); `skipped`: the hunks unticked (17.3)."""
    roots = [p.get("path", "") for p in projects.values() if p.get("path")]
    rows = []
    for a in approvals:
        data = a.get("input") if isinstance(a.get("input"), dict) else {}
        preview = a.get("preview") or {}
        who = asker(a, speakers or {})
        project = projects.get(a.get("project_id") or "", {}).get("name", "")
        chat = chats.get(a.get("conversation_id") or "", "")
        task = (tasks or {}).get(a.get("conversation_id") or "", "")
        cls = a.get("class") or ""  # an outside MCP server's tool: its class of action (9.5)
        sends = cls == "send" or a.get("tool") in ("mail_send", "screen_send")
        always = ("unsaved" if a.get("unsaved") else "opaque" if a.get("opaque")
                  else "destructive" if a.get("destructive") else "hub" if a.get("hub_data") else "send" if sends
                  else "outside" if cls == "network" else "network" if a.get("network")
                  or a.get("tool") == "http_request" else "personal" if a.get("tool") == "remember"
                  else "script" if a.get("tool") == "run_python"
                  else "elsewhere" if a.get("outside") else "")  # fmt: skip  # a write off the chat's projects (ВО72)
        hunks = hunk_rows(preview, (skipped or {}).get(a["id"], set()))
        ticked = sum(h["ticked"] for h in hunks)
        rows.append({
            "id": a["id"],
            "title": title(a.get("tool", ""), data, roots),
            "tool": a.get("tool", ""),
            "kind": a.get("kind", "other"),
            "icon": {"command": "terminal", "write": "edit", "network": "cloud"}.get(a.get("kind", ""), "shield"),
            "who": who,
            "where": " · ".join(s for s in (project, f"«{chat}»" if chat else "", tr("подзадача {task}", task=task)
                                            if task else "") if s),
            "note": short_path(str(preview.get("note") or ""), roots) if preview.get("kind") == "diff"
                    else str(preview.get("note") or ""),
            "previewKind": preview.get("kind", "text"),
            "hidden": str(preview.get("hidden") or ""),  # invisible characters in it (D46): a warning above it
            "lines": preview_lines(preview),
            "destructive": bool(a.get("destructive")),
            "alwaysAsk": always,  # destructive / network: asked every time, never for chat or project (D17, D19)
            "chatScope": tr("«{program}» до конца задачи", program=data.get("program") or tr("программа"))
                         if a.get("tool") == "screen_act"
                         else tr("этот же вызов в этом чате") if cls == "command"
                         else tr("эта команда в этом чате") if a.get("kind") == "command"
                         else tr("«{tool}» в этом чате", tool=a.get("tool", "")[5:].partition("__")[2]) if cls
                         else tr(SCOPE_WORDS[a.get("tool", "")]) if a.get("tool", "") in SCOPE_WORDS
                         else tr("все {tool} в чате", tool=a.get("tool")),
            # what «Разрешить …» for the project covers, by name (the user's word 2026-11-17): the hub says the rule
            # - and offers none for a write outside the project: its rule answers only for writes inside it (ВО46)
            "projectScope": "" if not project or always or a.get("outside")
                            else tr("все правки файлов в «{project}»", project=project) if a.get("rule") == "write"
                            else tr("все команды в «{project}»", project=project) if a.get("rule") == "command"
                            else tr("всегда в «{project}»", project=project),
            "conversationId": a.get("conversation_id") or "",
            "readOthers": bool(a.get("tainted")),  # the chat has read a page, a search, a letter: the card says so
            # its day too when it is not today: «06:02» stood on a card the list called 51 days old (Д16.4)
            "time": moment(a.get("created_at", "")),
            "hunks": hunks,
            "ticked": ticked,
            "hunkCount": len(hunks),
            "allowText": tr("Разрешить") if ticked == len(hunks)
                         else tr("Разрешить отмеченное ({ticked} из {total})", ticked=ticked, total=len(hunks)),
        })  # fmt: skip
    return rows


def age(created_at: str, now: datetime) -> str:
    """How long a request has waited: "только что", "5 мин", "2 ч 10 мин", "3 дн"."""
    try:
        then = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
    except ValueError:
        return ""
    minutes = max(0, int((now - then).total_seconds() // 60))
    if minutes < 1:
        return tr("только что")
    if minutes < 60:
        return tr("{minutes} мин", minutes=minutes)
    if minutes < 24 * 60:
        hours, rest = divmod(minutes, 60)
        return tr("{hours} ч {minutes} мин", hours=hours, minutes=rest) if rest else tr("{hours} ч", hours=hours)
    return tr("{days} дн", days=minutes // (24 * 60))


def waiting_rows(
    approvals: list[dict[str, Any]],
    *,
    projects: dict[str, dict[str, Any]],
    chats: dict[str, str],
    current: str,
    now: datetime,
    speakers: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """The shield's list: one row per chat that waits (its oldest request, how many more, how long), oldest first.
    Requests with no chat are not here: the list shows them as cards of their own."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for a in approvals:
        if a.get("conversation_id"):
            groups.setdefault(a["conversation_id"], []).append(a)
    out = []
    for chat_id, asked in groups.items():
        first = asked[0]
        (row,) = approval_rows([first], projects=projects, chats={}, speakers=speakers)
        out.append({
            "conversationId": chat_id,
            "chat": chats.get(chat_id) or tr("Чат без названия"),
            "what": f"{row['who']}: {row['title']}",
            "more": tr("ещё {count}", count=len(asked) - 1) if len(asked) > 1 else "",
            "count": len(asked),
            "age": age(first.get("created_at", ""), now),
            "icon": row["icon"],
            "destructive": any(a.get("destructive") for a in asked),
            "here": chat_id == current,
        })  # fmt: skip
    return out


def blocked_rows(blocked: list[dict[str, Any]], *, projects: dict[str, dict[str, Any]], chats: dict[str, str],
                 now: datetime, speakers: dict[str, str] | None = None) -> list[dict[str, Any]]:  # fmt: skip
    """«Недавно заблокировано» (0.1.17): what «Доверенный» did not do without the person, the newest first. `state`:
    '' - «Разрешить» is offered; 'open' - let through, waits for the model's next try; 'used' - done by that word;
    'never' - the hub's own data, no button."""
    out = []
    for a in blocked:
        (row,) = approval_rows([a], projects=projects, chats={}, speakers=speakers)
        state = "never" if a.get("never") else a.get("pass") or ""
        out.append({
            "id": a["id"],
            "chat": chats.get(a.get("conversation_id") or "") or tr("Чат без названия"),
            # a command by its own words: «Выполнить команду» would not tell one refusal from another
            "what": " ".join(str((a.get("input") or {}).get("command") or "").split()) or row["title"],
            "icon": row["icon"],
            "age": age(a.get("created_at", ""), now),
            "state": state,
            "stateText": {"never": tr("Данные самой AFO — не разрешается"),
                          "open": tr("Разрешено на один раз — попросите модель повторить"),
                          "used": tr("Выполнено по вашему разрешению")}.get(state, ""),
        })  # fmt: skip
    return out


class PaneCard(QObject):
    """(66.2) A place's own approval card: the oldest request of the chat open in it - a coordinator's, its tasks'
    too. Its area reads it as `Approvals`; the answers go to the window's queue."""

    hereChanged = Signal()

    def __init__(self, pane: ChatPane):
        super().__init__(pane)
        self.pane = pane
        self._card: dict[str, Any] = {}
        self._count = 0

    def show(self, card: dict[str, Any], count: int) -> None:
        if card != self._card or count != self._count:
            self._card, self._count = card, count
            self.hereChanged.emit()

    @Property("QVariantMap", notify=hereChanged)
    def card(self) -> dict:
        return self._card

    @Property(int, notify=hereChanged)
    def cardCount(self) -> int:
        return self._count

    @Slot(str, bool, str, str)
    def answer(self, approval_id: str, allow: bool, scope: str, comment: str) -> None:
        self.pane.app.approvals.answer(approval_id, allow, scope, comment)

    @Slot(str, int)
    def tickHunk(self, approval_id: str, index: int) -> None:
        self.pane.app.approvals.tickHunk(approval_id, index)


class Approvals(QObject):
    changed = Signal()
    hereChanged = Signal()  # the open chat's card: another request, or none
    requested = Signal(str, str)  # every new request: a notice outside the window when it is not in front (D21)

    def __init__(self, app: Controller):
        super().__init__(app)
        self.app = app
        self._pending: list[dict[str, Any]] = []
        self._blocked: list[dict[str, Any]] = []  # what the rules of «Доверенный» refused unasked (0.1.17)
        self._card: dict[str, Any] = {}
        self._card_count = 0
        self._latest = ""  # the chat of the newest request: a click on its notice opens that chat
        self._skipped: dict[str, set[int]] = {}  # a write's hunks unticked, by request (17.3)
        # the requests with no chat, as cards in the shield's list, each its own row: an answer or a new request
        # changes its own card only, so a comment being typed in another one stays
        self.loose = RowModel(self, roles=QUEUE_ROLES)
        self.changed.connect(self._refresh)
        # (66.1) the card is the active place's: another chat opened in a place, another place active
        app.projectChatChanged.connect(self._refresh)
        app.chatsChanged.connect(self._refresh)  # a chat's name in the card
        app.modeChanged.connect(self._refresh)  # the card is the open chat's - or the open agent task's
        app.areasChanged.connect(self._refresh)  # (66.5) an agent's area opened beside, or closed

    def _speakers(self) -> dict[str, str]:
        """Each chat's model by name (its latest answer's)."""
        return {c["id"]: model_name(self.app.models, c["last_model_id"])
                for c in self.app.conversations if c.get("last_model_id")}  # fmt: skip

    @staticmethod
    def _of(pane: ChatPane) -> tuple[str, dict[str, str]]:
        """What a place's card belongs to: its chat - and in the chats its coordinator's tasks' runs, whose requests
        show there too (16.4) -, or in the Agent mode its open task (stage 9.2; 66.6: each agent's area its own)."""
        agent = getattr(pane, "autonomy_view", None)
        if pane._kind == "agent" and agent is not None:
            return agent.selected(), {}
        return pane.current or "", pane.tasks_view.run_ids()

    def _open(self) -> str:
        """What the window's card belongs to: the active place's chat, or its open task."""
        return self._of(self.app.pane)[0]

    def _tasks(self) -> dict[str, str]:
        """In the chats, the active place's coordinator's tasks' runs: their requests say their task (16.4)."""
        return self._of(self.app.pane)[1]

    def _rows(self, approvals: list[dict[str, Any]]) -> list[dict[str, Any]]:
        projects = {p["id"]: p for p in self.app.project_list.items}
        chats = {c["id"]: c.get("title") or "" for c in self.app.conversations}
        return approval_rows(approvals, projects=projects, chats=chats, speakers=self._speakers(), tasks=self._tasks(),
                             skipped=self._skipped)  # fmt: skip

    def _card_of(self, current: str, tasks: dict[str, str]) -> tuple[dict[str, Any], int]:
        """The card of a chat - its oldest request, a coordinator's tasks' too (16.4) - and how many wait there."""
        mine = {current, *tasks} if current else set()
        here = [a for a in self._pending if a.get("conversation_id") in mine]
        return (self._rows(here[:1])[0] if here else {}), len(here)

    def tasks_changed(self) -> None:
        """The open coordinator's board changed: its tasks' requests may show on the card now."""
        self._refresh()

    def _refresh(self) -> None:
        """The card of the open chat (its oldest request; a coordinator's - its tasks' too, 16.4) and the cards with
        no chat; a signal only on a change."""
        card, count = self._card_of(*self._of(self.app.pane))
        if card != self._card or count != self._card_count:
            self._card, self._card_count = card, count
            self.hereChanged.emit()
        for pane in self.app.panes:  # (66.2) each place's card over its own conversation - (66.6) or its task
            pane.approval_card.show(*self._card_of(*self._of(pane)))
        loose = [a for a in self._pending if not a.get("conversation_id")]
        self.loose.sync([{**row, "key": row["id"]} for row in self._rows(loose)])

    # ================= for QML =================

    @Property(QObject, constant=True)
    def looseModel(self) -> RowModel:
        return self.loose

    @Property(list, notify=changed)
    def items(self) -> list:
        return self._rows(self._pending)

    @Property(int, notify=changed)
    def count(self) -> int:
        return len(self._pending)

    @Property(int, notify=changed)
    def looseCount(self) -> int:
        return sum(1 for a in self._pending if not a.get("conversation_id"))

    @Property(list, notify=changed)
    def waiting(self) -> list:
        projects = {p["id"]: p for p in self.app.project_list.items}
        chats = {c["id"]: c.get("title") or "" for c in self.app.conversations}
        return waiting_rows(self._pending, projects=projects, chats=chats, current=self.app.pane.current or "",
                            now=datetime.now(UTC), speakers=self._speakers())  # fmt: skip

    @Property(list, notify=changed)
    def blocked(self) -> list:
        projects = {p["id"]: p for p in self.app.project_list.items}
        chats = {c["id"]: c.get("title") or "" for c in self.app.conversations}
        return blocked_rows(self._blocked, projects=projects, chats=chats, now=datetime.now(UTC),
                            speakers=self._speakers())  # fmt: skip

    @Property(int, notify=changed)
    def blockedCount(self) -> int:
        """Those the person may still let through: the shield shows while there are any."""
        return sum(1 for a in self._blocked if not a.get("never") and not a.get("pass"))

    def asked_by(self, conversation_id: str | None) -> list[dict[str, Any]]:
        """The requests of this chat's own model that wait for an answer."""
        return [a for a in self._pending if conversation_id and a.get("conversation_id") == conversation_id]

    @Property("QVariantMap", notify=hereChanged)
    def card(self) -> dict:
        return self._card

    @Property(int, notify=hereChanged)
    def cardCount(self) -> int:
        return self._card_count

    # ================= the hub =================

    @Slot()
    def load(self) -> None:
        def show(found: list[dict[str, Any]]) -> None:
            self._pending = found
            self.changed.emit()

        def show_blocked(found: list[dict[str, Any]]) -> None:
            self._blocked = found
            self.changed.emit()

        self.app._call(lambda: self.app.client.approvals(), show, lambda _e: None)
        self.app._call(lambda: self.app.client.blocked(), show_blocked, lambda _e: None)

    @Slot(str)
    def allowBlocked(self, approval_id: str) -> None:
        """«Разрешить» on what the rules refused: the model's next same try goes through, once."""

        def done(row: dict[str, Any]) -> None:
            self._blocked = [{**a, "pass": row.get("pass") or "open"} if a["id"] == approval_id else a
                             for a in self._blocked]  # fmt: skip
            self.changed.emit()
            self.app.flash(tr("Разрешено на один раз. Попросите модель повторить это действие."), ms=8000)

        def failed(error: Exception) -> None:
            self.app.show_error(tr("Не разрешено: {error}", error=error))
            self.load()

        self.app._call(lambda: self.app.client.pass_blocked(approval_id), done, failed)

    @Slot(str, bool, str, str)
    def answer(self, approval_id: str, allow: bool, scope: str, comment: str) -> None:
        """The answer goes to the hub, and the request leaves the queue at once; it comes back if the hub refuses.
        A write with hunks unticked is allowed in part, this once (17.3); with none ticked there is nothing to allow."""
        hunks = self._part(approval_id) if allow else None
        if hunks == []:
            return
        scope = "once" if hunks else scope or "once"  # a part is no rule
        self._skipped.pop(approval_id, None)
        self._pending = [a for a in self._pending if a["id"] != approval_id]
        self.changed.emit()

        def failed(error: Exception) -> None:
            self.app.show_error(tr("Ответ не принят: {error}", error=error))
            self.load()

        self.app._call(
            lambda: self.app.client.answer_approval(
                approval_id, allow=allow, scope=scope, comment=comment, hunks=hunks
            ),
            None,
            failed,
        )

    @Slot(str, int)
    def tickHunk(self, approval_id: str, index: int) -> None:
        """A hunk of a write on or off (17.3)."""
        if not any(a["id"] == approval_id for a in self._pending):
            return
        self._skipped.setdefault(approval_id, set()).symmetric_difference_update({index})
        self.changed.emit()

    def _part(self, approval_id: str) -> list[int] | None:
        """The hunks ticked when some are not; None - the whole."""
        found = next((a for a in self._pending if a["id"] == approval_id), {})
        hunks = (found.get("preview") or {}).get("hunks") or []
        gone = self._skipped.get(approval_id, set())
        if len(hunks) < 2 or not gone:
            return None
        return [h["index"] for h in hunks if h["index"] not in gone]

    # ================= where the requests are =================

    @Slot(str)
    def openChat(self, conversation_id: str) -> None:
        """The chat that waits, with its card: from the projects mode too; an autonomous agent's task opens in the
        Agent mode."""
        if self.app.agent_runs.is_task(conversation_id):  # (66.6) where it is open, or in the agent's area
            self.app.open_task(conversation_id)
            return
        there = self.app.pane_of(conversation_id)
        if there is not None and not there.group.main:  # (66.3) in a window of its own: that window comes forward
            self.app.show_place(there)
            return
        self.app.setMode("chats")
        self.app.openChat(conversation_id)

    def latest_chat(self) -> str:
        """The chat of the newest request waiting - "" none, or a request with no chat."""
        ids = [a.get("conversation_id") or "" for a in self._pending]
        if not ids:
            return ""
        return self._latest if self._latest in ids else ids[-1]

    def show_latest(self) -> None:
        """A notice was clicked: the chat of the newest request (its card waits there), or the shield's list when
        that request has no chat."""
        if not self._pending:
            return
        chat = self.latest_chat()
        if chat:
            self.openChat(chat)
        else:
            self.app.uiRequested.emit("approvals")

    def on_event(self, kind: str, payload: dict[str, Any]) -> None:
        approval = payload.get("approval") or {}
        if not approval.get("id"):
            return
        if approval.get("decided_by") == RULES_BY:  # a refusal of the rules: new, let through, or gone through
            new = all(a["id"] != approval["id"] for a in self._blocked)
            self._blocked = (
                [approval, *(a for a in self._blocked if a["id"] != approval["id"])][:BLOCKED_SHOWN]
                if new
                else [approval if a["id"] == approval["id"] else a for a in self._blocked]
            )
            if new and not approval.get("never"):
                self.app.flash(tr("«Доверенный» не стал выполнять действие — «Подтверждения» в капсуле наверху"),
                               ms=8000)  # fmt: skip
            self.changed.emit()
            return
        self._pending = [a for a in self._pending if a["id"] != approval["id"]]
        if kind != "approval.requested":
            self._skipped.pop(approval["id"], None)
        if kind == "approval.requested" and approval.get("status") == "pending":
            self._pending.append(approval)
            self._latest = approval.get("conversation_id") or ""
            (row,) = self._rows([approval])
            who = row["who"]
            # its card stands over a chat shown in an area - (66.2) beside others, (66.3) in a window of its own -,
            # or over the agent's task shown in an area (66.5: beside a chat too)
            there = self.app.pane_of(self._latest)
            agent = self.app.place_of_task(self._latest) is not None
            shown = bool(self._latest) and (agent or (there is not None and there.shows == "chat"))
            if not shown:  # the open chat's card says it itself
                self.app.flash(tr("{who} ждёт подтверждения — капсула наверху", who=who), ms=8000)
            self.requested.emit(tr("{who} ждёт подтверждения", who=who),
                                " · ".join(s for s in (row["title"], row["where"]) if s))  # fmt: skip
        self.changed.emit()
