"""Connections in the window (D13): the hub's API keys, tokens and addresses, behind the user's password.

The sheet shows what is connected - never a key; while unlocked, a key's last four characters to recognise it.
Changes need the password: the hub gives a ticket that lives here, in memory only, and lapses after ten minutes
without a change; closing the sheet locks at once. A wrong password, or a lapsed ticket, brings back the password
field with why. The first time, the sheet asks the user to make up the password.

(69.9) Under a linked bot - what it does with a message: the model of the chat «Telegram» and of the tasks from
Telegram (by the roles when none is chosen), «В Telegram только уведомления» (69.8), the schedules any message to the
bot would start (В2: give them a word) and a way to the chat «Telegram». Changed with the ticket, as the bot's token.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices

from common.i18n import N_, tr
from hub.connections import MIN_PASSWORD

from .. import presenter
from .install_view import with_hint
from .models import ITEM_ROLES, RowModel

if TYPE_CHECKING:
    from .controller import Controller

TELEGRAM = "telegram_bot_token"
SHOWN_CHOICES = 80  # models listed at once in the chooser; the search narrows the rest
KEY_FILE_MAX = 20_000  # characters, as the hub takes a value (Н32); a service account's key file is ~2.4K
MAC = sys.platform == "darwin"  # the system's store is the Keychain (the macOS plan, M1.6)


def connection_rows(data: dict[str, Any], notes: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """What the sheet lists: each connection with its state in words and the last check's answer."""
    out = []
    for c in data.get("connections", []):
        if c["kind"] == "address":
            status = c.get("value") or tr("не задан")
        elif c["set"]:
            status = tr("задан") + (f" · …{c['tail']}" if c.get("tail") else "")
            if c.get("choose"):
                status += " · " + tr("моделей в списке: {count}", count=c.get("chosen", 0))
        else:
            status = tr("не задан")
        note = notes.get(c["name"], {})
        out.append({
            "name": c["name"],
            "title": c["title"],
            "purpose": c["purpose"],
            "site": c["site"],
            "hint": c["hint"],
            "secret": c["kind"] != "address",
            "file": c["kind"] == "file",  # a key file, chosen on disk (stage 30)
            "set": bool(c["set"]),
            "status": status,
            "note": note.get("text", ""),
            "noteOk": bool(note.get("ok")),
            "telegram": c["name"] == TELEGRAM,
            "choose": bool(c.get("choose")),
        })  # fmt: skip
    return out


def choice_rows(models: list[dict[str, Any]], picked: set[str], query: str) -> tuple[list[dict[str, Any]], int]:
    """The chooser's list: models matching every word typed (in the id or the name), the picked ones first, at most
    SHOWN_CHOICES; and how many matched in all."""
    words = query.casefold().split()
    found = [m for m in models if all(w in f"{m['id']} {m.get('name', '')}".casefold() for w in words)]
    found.sort(key=lambda m: (m["id"] not in picked, m.get("name", m["id"]).casefold()))
    rows = []
    for m in found[:SHOWN_CHOICES]:
        note = tr("${input} / ${output} за 1M", input=presenter.price(m.get("input", 0)),
                  output=presenter.price(m.get("output", 0)))  # fmt: skip
        if m.get("context"):
            note += " · " + tr("контекст {size}K", size=int(m["context"]) // 1000)
        rows.append({"id": m["id"], "name": m.get("name") or m["id"], "note": f"{m['id']} · {note}",
                     "picked": m["id"] in picked})  # fmt: skip
    return rows, len(found)


class Connections(QObject):
    changed = Signal()
    saved = Signal(str)  # a connection's value is in the hub: its field empties now, not at the click (Н34)

    def __init__(self, app: Controller):
        super().__init__(app)
        self.app = app
        self._data: dict[str, Any] = {}
        self._ticket = ""
        self._error = ""
        self._unread_text = ""  # the words of a list not read (Н39), taken away when it is read
        self._notes: dict[str, dict[str, Any]] = {}
        self._link = ""  # the one-time code for "/link" to the bot
        self._busy = False
        self._choosing = ""  # the connection whose models are being chosen (OpenRouter)
        self._choices: list[dict[str, Any]] = []
        self._picked: set[str] = set()
        self._query = ""
        self._telegram: dict[str, Any] = {}  # (69.9) GET /v1/connections/telegram/settings
        # (step О9) the rows change in place, by name: the list handed to its Repeater whole made every row anew at
        # a row's change (a check's «Проверяю…») - what was typed in another row's field went
        self.item_model = RowModel(self, ITEM_ROLES)
        self.changed.connect(lambda: self.item_model.arrange([{"key": r["name"], "row": r} for r in self.items]))

    @property
    def ticket(self) -> str:
        """The unlock ticket while the sheet is open (in memory only): the MCP servers' section changes with it."""
        return self._ticket

    # --- what QML reads ---

    @Property(str, notify=changed)
    def state(self) -> str:
        """loading, new (no password yet), locked, open."""
        if not self._data:
            return "loading"
        if not self._data.get("password"):
            return "new"
        return "open" if self._ticket and self._data.get("unlocked") else "locked"

    @Property(list, notify=changed)
    def items(self) -> list:
        return connection_rows(self._data, self._notes)

    @Property(QObject, constant=True)
    def itemModel(self) -> RowModel:
        """`items` for the sheet's Repeater: each row stays itself while it changes (step О9)."""
        return self.item_model

    @Property(str, notify=changed)
    def error(self) -> str:
        return self._error

    @Property(str, notify=changed)
    def storageWarning(self) -> str:
        """The hub could not open the system's store of secrets (Windows', a Mac's Keychain): what it is given lives
        until its restart (ВО48)."""
        storage = self._data.get("storage") or {}
        if storage.get("kept", True):
            return ""
        if MAC:
            return tr("Связка ключей недоступна: ключи и пароли работают только до перезапуска AFO, потом их придётся "
                      "ввести снова. Причина: {detail}", detail=storage.get("detail") or "?")  # fmt: skip
        return tr("Хранилище паролей Windows недоступно: ключи и пароли работают только до перезапуска AFO, потом "
                  "их придётся ввести снова. Причина: {detail}", detail=storage.get("detail") or "?")  # fmt: skip

    @Property(bool, notify=changed)
    def busy(self) -> bool:
        return self._busy

    @Property(str, notify=changed)
    def linkCode(self) -> str:
        return self._link

    @Property(bool, notify=changed)
    def telegramLinked(self) -> bool:
        return bool((self._data.get("telegram") or {}).get("linked"))

    # --- (69.9) what the bot does ---

    @Property(bool, notify=changed)
    def telegramNoticesOnly(self) -> bool:
        return bool(self._telegram.get("notices_only"))

    def _named(self, own: str, used: str, role: str) -> str:
        """A model as the sheet names it: the one chosen, or the role's, said as the role's."""
        if own:
            model = self.app.models.get(own)
            return model["name"] if model else tr("{model} — сейчас нет", model=own)
        model = self.app.models.get(used) if used else None
        return tr("как у роли «{role}»: {model}", role=tr(role), model=model["name"]) if model else \
            tr("как у роли «{role}» — она не задана", role=tr(role))  # fmt: skip

    @Property(str, notify=changed)
    def telegramModelName(self) -> str:
        uses = self._telegram.get("uses") or {}
        return self._named(
            str(self._telegram.get("model") or ""), str(uses.get("model") or ""), N_("Модель нового чата")
        )

    @Property(str, notify=changed)
    def telegramAgentName(self) -> str:
        uses = self._telegram.get("uses") or {}
        return self._named(str(self._telegram.get("agent") or ""), str(uses.get("agent") or ""), N_("Новые агенты"))

    @Property(list, notify=changed)
    def telegramChoices(self) -> list:
        """The models the bot's answers and tasks may have: «по роли», then every model (Claude Code is an agent of its
        own - not one)."""
        models = [m for m in presenter.sorted_models(self.app.model_list) if not m["id"].startswith("claude-code/")]
        return [{"id": "", "name": tr("По роли (как в «Настройки» → «Модели»)"), "icon": "close"}] + [
            {"id": m["id"], "name": m["name"], "icon": "cpu" if m.get("locality") == "local" else "cloud"}
            for m in models]  # fmt: skip

    @Property(str, notify=changed)
    def telegramWarning(self) -> str:
        """(В2) The schedules that start on any message to the bot: each question would start them too."""
        found = [str(s.get("title") or "") for s in self._telegram.get("any_message") or []]
        if not found:
            return ""
        names = ", ".join(f"«{name}»" for name in found[:5]) + ("…" if len(found) > 5 else "")
        return tr("Расписания на любое сообщение боту ({names}) запустятся и на каждый вопрос в чат — задайте им "
                  "слово в «Расписании»", names=names)  # fmt: skip

    @Property(bool, notify=changed)
    def telegramHasChat(self) -> bool:
        return bool(self._telegram.get("conversation_id"))

    @Slot(str)
    def chooseTelegramModel(self, model_id: str) -> None:
        self._set_telegram({"model": model_id})

    @Slot(str)
    def chooseTelegramAgent(self, model_id: str) -> None:
        self._set_telegram({"agent": model_id})

    @Slot(bool)
    def setTelegramNoticesOnly(self, on: bool) -> None:
        self._set_telegram({"notices_only": bool(on)})

    @Slot()
    def openTelegramChat(self) -> None:
        if cid := self._telegram.get("conversation_id"):
            self.app.openChat(cid)

    def _set_telegram(self, fields: dict[str, Any]) -> None:
        ticket = self._ticket

        def saved(result: dict[str, Any]) -> None:
            self._telegram = result

        self._run(lambda: self.app.client.set_telegram_settings(fields, ticket), saved)

    def _load_telegram(self) -> None:
        """What the bot does - read while a bot is linked; nothing shown when the hub does not say."""
        if not (self._data.get("telegram") or {}).get("linked") or self.app.client is None:
            self._telegram = {}
            return

        def shown(result: dict[str, Any]) -> None:
            self._telegram = result
            self.changed.emit()

        self.app._call(self.app.client.telegram_settings, shown, lambda _e: None)

    @Property(str, notify=changed)
    def choosing(self) -> str:
        return self._choosing

    @Property(list, notify=changed)
    def choices(self) -> list:
        return choice_rows(self._choices, self._picked, self._query)[0]

    @Property(str, notify=changed)
    def choicesNote(self) -> str:
        if not self._choices:
            return tr("Загружаю список моделей…") if self._busy else ""
        shown, total = choice_rows(self._choices, self._picked, self._query)
        head = tr("Выбрано: {picked} · найдено: {found}", picked=len(self._picked), found=total)
        if total > len(shown):
            return head + tr(" (показаны первые {count} — уточните поиск)", count=len(shown))
        return head

    @Property(int, notify=changed)
    def pickedCount(self) -> int:
        return len(self._picked)

    # --- choosing a provider's models (OpenRouter) ---

    @Slot(str)
    def openModels(self, name: str) -> None:
        self._choosing, self._choices, self._query = name, [], ""

        def shown(found: dict[str, Any]) -> None:
            self._choices = found.get("models", [])
            self._picked = set(found.get("chosen", []))

        self._run(lambda: self.app.client.provider_models(name), shown)

    @Slot()
    def closeModels(self) -> None:
        self._choosing, self._choices, self._picked, self._query = "", [], set(), ""
        self.changed.emit()

    @Slot(str)
    def filterModels(self, text: str) -> None:
        self._query = text
        self.changed.emit()

    @Slot(str)
    def toggleModel(self, model_id: str) -> None:
        self._picked ^= {model_id}
        self.changed.emit()

    @Slot()
    def saveModels(self) -> None:
        name, ticket, ids = self._choosing, self._ticket, sorted(self._picked)

        def saved(result: dict[str, Any]) -> None:
            self._notes[name] = {
                "ok": True,
                "text": tr("В списке моделей: {count}", count=len(result.get("chosen", []))),
            }
            self.closeModels()
            self.load()
            self.app.load_models()

        self._run(lambda: self.app.client.choose_models(name, ids, ticket), saved)

    # --- talking to the hub ---

    def _run(self, fn, done=None, failed=None) -> None:
        """`failed`, if given, sees the error first (and then calls `_failed` itself)."""
        self._busy = True
        self._error = ""
        self.changed.emit()

        def ok(result: Any) -> None:
            self._busy = False
            if done is not None:
                done(result)
            self.changed.emit()

        self.app.call_or_fail(fn, ok, failed or self._failed)

    def _failed(self, error: Exception) -> None:
        self._busy = False
        if getattr(error, "code", None) == "locked":  # ten minutes without a change, or the hub restarted
            self._ticket, self._link = "", ""
            self._error = tr("Подключения закрылись: введите пароль снова")
        else:
            self._error = str(error)
        self.changed.emit()
        self.load()

    @Slot()
    def load(self) -> None:
        if self.app.client is None:
            self._unread(tr("нет связи с хабом"))
            return
        ticket = self._ticket

        def show(data: dict[str, Any]) -> None:
            if self._error and self._error == self._unread_text:  # read now: the words why not go
                self._error = ""
            if ticket and ticket == self._ticket and not data.get("unlocked"):
                self._ticket, self._link = "", ""
                self._error = tr("Подключения закрылись (10 минут без изменений): введите пароль снова")
            self._data = data
            self.app.show_connections(data.get("connections", []))
            self._load_telegram()
            self.changed.emit()

        self.app._call(lambda: self.app.client.connections(ticket), show, self._unread)

    def _unread(self, error: Any) -> None:
        """The list was not read (Н39): with nothing shown yet the sheet says why - else it was an empty page with no
        buttons; an error a change has just shown stays."""
        if self._data and self._error:
            return
        self._unread_text = tr("Хаб не отвечает — подключения не прочитаны: {error}", error=error)
        self._say(self._unread_text)

    @Slot(str, str)
    def createPassword(self, password: str, repeat: str) -> None:
        if self._busy:  # a second Enter while the first is on its way (Н42 d)
            return
        if len(password) < MIN_PASSWORD:
            self._say(tr("Пароль — не короче {count} символов", count=MIN_PASSWORD))
        elif password != repeat:
            self._say(tr("Пароли не совпадают"))
        else:
            self._run(lambda: self.app.client.set_connections_password(password), lambda _r: self.unlock(password))

    @Slot(str)
    def unlock(self, password: str) -> None:
        if not password or self._busy:
            return

        def opened(ticket: str) -> None:
            self._ticket = ticket
            self.load()

        self._run(lambda: self.app.client.unlock_connections(password), opened)

    @Slot()
    def lock(self) -> None:
        ticket, self._ticket, self._link, self._notes = self._ticket, "", "", {}
        self._error = ""
        if self._data:  # a key's last characters are shown only while open (Н33): the locked list drops them now
            listed = [{k: v for k, v in c.items() if k != "tail"} for c in self._data.get("connections", [])]
            self._data = {**self._data, "unlocked": False, "connections": listed}
        if ticket and self.app.client is not None:
            self.app._call(lambda: self.app.client.lock_connections(ticket), None, lambda _e: None)
        self.changed.emit()

    @Slot(str, str)
    def save(self, name: str, value: str) -> None:
        if not value.strip() or self._busy:
            return
        ticket = self._ticket

        def saved(result: dict[str, Any]) -> None:
            errors = (result.get("catalog") or {}).get("errors")
            kept = result.get("kept", True)  # False: the system's store did not open, the hub holds it in memory (ВО48)
            text = with_hint(tr("Сохранено, но список моделей не получен: {errors}", errors=errors)) if errors \
                else tr("Сохранено") if kept \
                else tr("Работает только до перезапуска AFO: Связка ключей недоступна") if MAC \
                else tr("Работает только до перезапуска AFO: хранилище паролей Windows недоступно")  # fmt: skip
            self._notes[name] = {"ok": kept and not errors, "text": text}
            self.saved.emit(name)
            if kept:
                self.app.flash(tr("«{title}» сохранено в хабе", title=self._title(name)))
            elif MAC:
                self.app.flash(tr("«{title}» работает только до перезапуска AFO: Связка ключей недоступна",
                                  title=self._title(name)), error=True)  # fmt: skip
            else:
                self.app.flash(tr("«{title}» работает только до перезапуска AFO: хранилище паролей Windows недоступно",
                                  title=self._title(name)), error=True)  # fmt: skip
            self.load()
            self.app.load_models()

        self._run(lambda: self.app.client.set_connection(name, value.strip(), ticket), saved)

    @Slot(str, str)
    def saveFile(self, name: str, url: str) -> None:
        """A key file chosen on disk goes to the hub as it is: the hub keeps only what signs in. It is read on a pool
        thread (the settings' audit, Н42 b): one on a dead network share held the window for the share's time-out."""
        if self._busy:
            return
        path = Path(QUrl(url).toLocalFile() or url)
        too_long = tr("Это не файл ключа: он длиннее 20 000 знаков")

        def read() -> tuple[str, str]:
            """("text", the file's text), ("long", "") - too long to be a key file, ("error", why not read)."""
            try:
                if path.stat().st_size > 4 * KEY_FILE_MAX + 64:  # longer however it is written: not read at all
                    return "long", ""
                text = path.read_text(encoding="utf-8-sig")
            except (OSError, ValueError) as exc:  # not there, no right, not UTF-8: said, not a bug of the window's
                return "error", str(exc)
            # the hub's own limit: past it, its refusal was in English (Н32)
            return ("long", "") if len(text.strip()) > KEY_FILE_MAX else ("text", text)

        def done(found: tuple[str, str]) -> None:
            self._busy = False
            kind, text = found
            if kind == "text":
                self.save(name, text)
            else:
                self._say(too_long if kind == "long" else tr("Файл не прочитан: {error}", error=text))

        self._busy, self._error = True, ""
        self.changed.emit()
        self.app.bg.run(read, done, lambda error: done(("error", str(error))))

    @Slot(str)
    def remove(self, name: str) -> None:
        ticket = self._ticket

        def decide(yes: bool) -> None:
            if yes:
                self._notes.pop(name, None)
                self._run(lambda: self.app.client.delete_connection(name, ticket), lambda _r: self.load())

        title = self._title(name)
        where = tr("Ключ удалится из Связки ключей; то, что от него зависит, перестанет работать.") if MAC else \
            tr("Ключ удалится из диспетчера учётных данных Windows; то, что от него зависит, перестанет "
               "работать.")  # fmt: skip
        self.app._ask(tr("Удалить подключение «{title}»?", title=title), where, tr("Удалить"), decide)

    @Slot(str)
    def check(self, name: str) -> None:
        ticket = self._ticket
        self._notes[name] = {"ok": True, "text": tr("Проверяю…")}

        def checked(result: dict[str, Any]) -> None:
            ok, detail = bool(result.get("ok")), str(result.get("detail", ""))
            self._notes[name] = {"ok": ok, "text": detail if ok else with_hint(detail)}

        def failed(error: Exception) -> None:  # the call itself failed: the row says why, not «Проверяю…» (Н38)
            self._notes[name] = {"ok": False, "text": with_hint(str(error))}
            self._failed(error)

        self._run(lambda: self.app.client.check_connection(name, ticket), checked, failed)

    @Slot(str, str, str)
    def changePassword(self, old: str, new: str, repeat: str) -> None:
        if len(new) < MIN_PASSWORD:
            self._say(tr("Новый пароль — не короче {count} символов", count=MIN_PASSWORD))
            return
        if new != repeat:
            self._say(tr("Новые пароли не совпадают"))
            return

        def changed(_result: Any) -> None:
            self._ticket = ""
            self.app.flash(tr("Пароль подключений изменён"))
            self.unlock(new)

        self._run(lambda: self.app.client.set_connections_password(new, old), changed)

    @Slot()
    def linkTelegram(self) -> None:
        ticket = self._ticket

        def shown(result: dict[str, Any]) -> None:
            self._link = str(result.get("code", ""))

        self._run(lambda: self.app.client.telegram_link(ticket), shown)

    @Slot()
    def unlinkTelegram(self) -> None:
        ticket = self._ticket
        self._link = ""
        self._run(lambda: self.app.client.telegram_unlink(ticket), lambda _r: self.load())

    @Slot(str)
    def openSite(self, name: str) -> None:
        site = next((c["site"] for c in self._data.get("connections", []) if c["name"] == name), "")
        if site.startswith("https://"):
            QDesktopServices.openUrl(QUrl(site))

    def on_event(self, kind: str, payload: dict[str, Any]) -> None:
        if kind == "telegram.linked":
            self._link = ""
            self.app.flash(tr("Telegram-чат привязан: подтверждения придут и на телефон"))
        if kind == "telegram.settings":  # (69.9) changed here or in another window: as the hub has it
            self._telegram = payload
            self.changed.emit()
            return
        self.load()

    def _say(self, text: str) -> None:
        self._error = text
        self.changed.emit()

    def _title(self, name: str) -> str:
        return next((c["title"] for c in self._data.get("connections", []) if c["name"] == name), name)
