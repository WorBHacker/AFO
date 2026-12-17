"""«Перенос настроек» in the window (D46, step 13.10): every setting into one JSON file, and a file back after a look
at what it would do - part by part, each line marked «добавится», «изменится», «без изменений» or «пропущено», with
a warning where a part gives more rights. The hub's parts are the hub's (hub/portable.py); the window adds its own:
the theme, what a new chat or task starts with and, since 25.4, the layout - the panels' sizes, the terminals'
panel open, the window maximized; not where the window stands (another computer has other screens) (app.ini). The
parts behind the connections' password ask for it here; the ticket lives while the sheet is open, as in Connections.
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot

from common.i18n import N_, tr

from .. import presenter
from .autonomy import AUTONOMY, LEVEL_KEY
from .theme import glass_share

if TYPE_CHECKING:
    from .controller import Controller

KIND = "localchat-settings"
WINDOW = "window"
FILE_MAX = 20 * 1024 * 1024  # a settings file is kilobytes; one past this is not one (Н69)
THEMES = {"system": N_("как в системе"), "light": N_("светлая"), "dark": N_("тёмная")}
MOTIONS = {"system": N_("как в системе"), "on": N_("есть"), "off": N_("нет")}  # app/ui/theme.py MOTIONS
RENDERS = {"auto": N_("авто"), "cpu": N_("процессор"), "integrated": N_("встроенная графика"),
           "card": N_("видеокарта")}  # app/ui/graphics.py WAYS (Design.md, Д6.4)  # fmt: skip
PRIORITIES = {"balanced": N_("баланс"), "quality": N_("качество"), "speed": N_("скорость"), "price": N_("цена")}
WINDOW_KEYS = {"ui/theme": N_("тема"), "ui/motion": N_("движение окна"),
               "ui/render": N_("отрисовка окна (со следующего запуска окна)"),
               "chat/priority": N_("подбор модели: что важнее"),
               "chat/model": N_("модель нового чата"), "chat/effort": N_("глубина размышлений"),
               LEVEL_KEY: N_("режим новой задачи агента")}  # fmt: skip
# the sidebar: each mode its own width (Design.md, Д3.3); «ui/sidebarWidth» - the width of a mode not dragged on its
# own (the one width before, and still in older files)
SIDEBAR_KEYS = {f"ui/sidebarWidth/{mode}": mode for mode in ("chats", "projects", "agent", "studio")}
LAYOUT_KEYS = {"ui/sidebarWidth": N_("ширина боковой панели"),
               "ui/sidebarWidth/chats": N_("ширина боковой панели в «Чатах»"),
               "ui/sidebarWidth/projects": N_("ширина боковой панели в «Проектах»"),
               "ui/sidebarWidth/agent": N_("ширина боковой панели в «Агенте»"),
               "ui/sidebarWidth/studio": N_("ширина боковой панели в «Студии»"),
               "projects/chatsHeight": N_("высота «Чаты проекта»"),
               "terminals/height": N_("высота панели терминалов"), "terminals/open": N_("панель терминалов открыта"),
               "quick/maximized": N_("окно во весь экран"),
               "ui/glass": N_("прозрачность стекла")}  # Design.md, Д13  # fmt: skip
FLAGS = ("terminals/open", "quick/maximized")
# the window's own yes/no settings (the settings' audit, Н58: they did not go to another computer), each with what
# it is when app.ini has nothing; in the file «true»/«false», whatever form app.ini keeps it in
SWITCHES = {"ui/close_to_tray": (N_("крестик прячет окно в трей"), True),
            "tray/projects": (N_("в меню трея: «Проекты»"), True),
            "tray/model": (N_("в меню трея: загруженная модель"), True),
            "tray/quiet": (N_("в меню трея: тихие часы"), True),
            "tray/gpu": (N_("в меню трея: «Видеокарта — моделям»"), True),
            "editor/complete": (N_("дописывание кода в редакторе"), True),
            # «Уютные сценки» (Design.md, Д5.3)
            "ui/scenes": (N_("уютные сценки"), True)}  # fmt: skip
# a Mac's words for them (Д8.5): its menu bar for the tray, its red button for the cross; a Mac's menu has no
# «Видеокарта — моделям» - a file from Windows carries it all the same
MAC_SWITCHES = {"ui/close_to_tray": N_("красная кнопка прячет окно в строку меню"),
                "tray/projects": N_("в меню значка в строке меню: «Проекты»"),
                "tray/model": N_("в меню значка в строке меню: загруженная модель"),
                "tray/quiet": N_("в меню значка в строке меню: тихие часы"),
                "tray/gpu": N_("в меню трея Windows: «Видеокарта — моделям»")}  # fmt: skip
YES = ("true", "on")
NO = ("false", "off")
ACTIONS = {"add": (N_("добавится"), "ok"), "change": (N_("изменится"), "accent"),
           "same": (N_("без изменений"), "faint"), "skip": (N_("пропущено"), "warn")}  # fmt: skip


def layout_value(key: str, value: Any) -> tuple[str, str] | None:
    """A layout key's value as app.ini keeps it, and as a person reads it; None - not one it may be (a size is
    held in its bounds where it is set)."""
    text = str(value).strip().lower()
    if key in FLAGS:
        return (text, tr("да") if text == "true" else tr("нет")) if text in ("true", "false") else None
    if not text.isdigit():
        return None
    if key == "ui/glass":  # a share, in its bounds and on its steps (app/ui/theme.py)
        text = str(glass_share(text))
        return text, f"{text} %"
    return text, tr("по размеру чатов") if key == "projects/chatsHeight" and text == "0" else text


def switch_value(value: Any) -> str | None:
    """A yes/no setting as the file keeps it - «true» or «false»; None - not one it may be."""
    text = str(value).strip().lower()
    return "true" if text in YES else "false" if text in NO else None


def window_values(models: dict[str, Any]) -> dict[str, dict[str, str]]:
    """What each of the window's keys may be, as a person reads it."""
    return {"ui/theme": {k: tr(v) for k, v in THEMES.items()}, "ui/motion": {k: tr(v) for k, v in MOTIONS.items()},
            "ui/render": {k: tr(v) for k, v in RENDERS.items()},
            "chat/priority": {k: tr(v) for k, v in PRIORITIES.items()}, "chat/effort": dict(presenter.efforts()),
            "chat/model": {mid: m.get("name") or mid for mid, m in models.items()},
            LEVEL_KEY: {a: tr(name) for a, name, _hint in AUTONOMY}}  # fmt: skip


def window_part(saved: dict[str, Any], now: dict[str, str], models: dict[str, Any]) -> dict[str, Any]:
    """The window's own part of a file, as the hub shows its parts."""
    known = window_values(models)
    items = []
    for key, what in WINDOW_KEYS.items():
        if key not in saved:
            continue
        value = str(saved[key])
        if value not in known[key]:
            if key == "chat/model":
                reason = tr("такой модели нет в этом хабе")
            else:
                reason = tr("неизвестное значение «{value}»", value=value)
            items.append({"key": key, "what": tr(what), "action": "skip", "detail": reason, "warn": ""})
            continue
        action = "same" if now.get(key) == value else "change"
        items.append({"key": key, "what": tr(what), "action": action, "detail": known[key][value], "warn": ""})
    for key, (what, _default) in SWITCHES.items():
        if key not in saved:
            continue
        if sys.platform == "darwin":
            what = MAC_SWITCHES.get(key, what)
        found = switch_value(saved[key])
        if found is None:
            items.append({"key": key, "what": tr(what), "action": "skip", "warn": "",
                          "detail": tr("неизвестное значение «{value}»", value=saved[key])})  # fmt: skip
            continue
        action = "same" if now.get(key) == found else "change"
        items.append({"key": key, "what": tr(what), "action": action, "warn": "",
                      "detail": tr("да") if found == "true" else tr("нет")})  # fmt: skip
    for key, what in LAYOUT_KEYS.items():
        if key not in saved:
            continue
        found = layout_value(key, saved[key])
        if found is None:
            items.append({"key": key, "what": tr(what), "action": "skip", "warn": "",
                          "detail": tr("неизвестное значение «{value}»", value=saved[key])})  # fmt: skip
            continue
        action = "same" if now.get(key) == found[0] else "change"
        items.append({"key": key, "what": tr(what), "action": action, "detail": found[1], "warn": ""})
    title = (tr("Окно: тема, раскладка, строка меню и что выбрано для новых чатов") if sys.platform == "darwin"
             else tr("Окно: тема, раскладка, трей и что выбрано для новых чатов"))  # fmt: skip
    return {"id": WINDOW, "title": title, "locked": False, "items": items}


def part_rows(parts: list[dict[str, Any]], chosen: set[str]) -> list[dict[str, Any]]:
    rows = []
    for part in parts:
        on = part["id"] in chosen
        items = [{**i, "actionText": tr(ACTIONS[i["action"]][0]) if i["action"] in ACTIONS else i["action"],
                  "tone": ACTIONS.get(i["action"], ("", "faint"))[1]} for i in part["items"]] if on else []  # fmt: skip
        counts = [f"{tr(word)}: {n}" for action, (word, _t) in ACTIONS.items()
                  if (n := sum(1 for i in part["items"] if i["action"] == action))]  # fmt: skip
        rows.append({"id": part["id"], "title": part["title"], "chosen": on, "locked": bool(part["locked"]) and on,
                     "items": items, "counts": ", ".join(counts) if on else tr("не загружается")})  # fmt: skip
    return rows


def summary(parts: list[dict[str, Any]]) -> str:
    counts = {a: sum(1 for p in parts for i in p["items"] if i["action"] == a) for a in ACTIONS}
    said = [tr("добавлено {count}", count=counts["add"]), tr("изменено {count}", count=counts["change"])]
    if counts["skip"]:
        said.append(tr("пропущено {count}", count=counts["skip"]))
    locked = [p["title"] for p in parts if p["locked"]]
    text = tr("Настройки загружены: {done}", done=", ".join(said))
    return text + (tr(". Не загружено без пароля подключений: {parts}", parts="; ".join(locked)) if locked else "")


class TransferView(QObject):
    changed = Signal()
    finished = Signal()  # loaded: the sheet closes

    def __init__(self, app: Controller):
        super().__init__(app)
        self.app = app
        self._data: dict[str, Any] = {}
        self._file = ""
        self._parts: dict[str, dict[str, Any]] = {}  # the last preview of each part, in the file's order
        self._chosen: set[str] = set()
        self._ticket = ""
        self._busy = False
        self._error = ""
        # the file open now, numbered: each answer belongs to the file it was asked for, and a late one about a file
        # closed since never lands on the next (the settings' audit, Н64)
        self._turn = 0
        # the window itself (Н66): whether it is maximized, and maximizing it - QuickApp hands them in; without a
        # window (the controller alone) app.ini's word stands for it
        self._maximized: Callable[[], bool] | None = None
        self._maximize: Callable[[bool], None] | None = None
        self._builtin = ""  # (80.4) one of AFO's own packs being seen: the hub reads its own copy
        self._pack: dict[str, Any] = {}  # (80.2) the pack's head as the preview said it: what it lacks here
        self._packs: list[dict[str, Any]] = []  # AFO's own packs
        self._choices: list[dict[str, Any]] = []  # (80.2) what a pack of one's own may hold: skills, errands

    def use_window(self, maximized: Callable[[], bool], maximize: Callable[[bool], None]) -> None:
        self._maximized, self._maximize = maximized, maximize

    # ---------------------------------------------------------------- out

    def _window_now(self) -> dict[str, str]:
        found = {key: self.app.settings.value(key) for key in WINDOW_KEYS}
        now = {key: str(value) for key, value in found.items() if value not in (None, "")}
        for key, (_what, default) in SWITCHES.items():  # each as it works now: app.ini's word, or its default
            now[key] = switch_value(self.app.settings.value(key, default)) or ("true" if default else "false")
        terminals = self.app.terminals
        layout = {
            "ui/sidebarWidth": self.app.sidebar_start(),
            **{key: self.app.sidebar_width_of(mode) for key, mode in SIDEBAR_KEYS.items()},  # None: not dragged
            "projects/chatsHeight": self.app.projectChatsHeight,
            "terminals/height": terminals.panelHeight,
            "terminals/open": terminals.panelOpen,
            # the window as it is (Н66): app.ini says how it was at the last quit
            "quick/maximized": self.app.settings.value("quick/maximized", False)
            if self._maximized is None
            else self._maximized(),
            "ui/glass": self.app.theme.glass,
        }  # as the window has it now
        for key, value in layout.items():
            if (shown := layout_value(key, value)) is not None:
                now[key] = shown[0]
        return now

    @Slot(str)
    def exportTo(self, url: str) -> None:
        """The hub's file with the window's part, written off the window's thread (a slow disk held it) into a
        «.part» beside it that takes the old copy's place only when whole: a write that failed half way left the old
        copy cut short (the settings' audit, Н69)."""
        path = Path(QUrl(url).toLocalFile() or url)
        part = path.with_name(path.name + ".part")
        window = self._window_now()

        def work() -> tuple[dict[str, Any], str]:
            data = {**self.app.client.export_settings(), WINDOW: window}
            text = json.dumps(data, ensure_ascii=False, indent=2)
            try:
                part.write_bytes(text.encode("utf-8"))
            except OSError as exc:
                part.unlink(missing_ok=True)
                return data, tr("Файл не записан: {error}", error=exc.strerror or exc)
            try:
                os.replace(part, path)
            except OSError as exc:
                part.unlink(missing_ok=True)
                if isinstance(exc, PermissionError):  # open in an editor that does not let it be replaced
                    return data, tr("Файл не записан: файл занят другой программой — закройте его и сохраните снова")
                return data, tr("Файл не записан: {error}", error=exc.strerror or exc)
            return data, ""

        def written(result: tuple[dict[str, Any], str]) -> None:
            data, error = result
            if error:
                self.app.show_error(error)
                return
            cut = data.get("redacted") or 0
            if cut:
                said = tr("Настройки записаны в {file}; похожее на ключи вырезано: {count}", file=path.name, count=cut)
            else:
                said = tr("Настройки записаны в {file}", file=path.name)
            self.app.flash(said, ms=10000)

        self.app.call_or_fail(work, written, lambda e: self.app.show_error(tr("Не выгружено: {error}", error=e)))

    # ---------------------------------------------------------------- back

    # ---------------------------------------------------------------- (80) packs

    @Property(list, notify=changed)
    def packs(self) -> list:
        return self._packs

    @Property("QVariantMap", notify=changed)
    def pack(self) -> dict:
        """The pack being seen: its name, version, what this computer lacks, from someone else's hands or AFO's."""
        if not self._pack:
            return {}
        lacking = self._pack.get("missing") or {}
        return {**self._pack, "connectorsText": ", ".join(lacking.get("connectors") or []),
                "modelsText": ", ".join(lacking.get("models") or [])}  # fmt: skip

    @Property(list, notify=changed)
    def packChoices(self) -> list:
        return self._choices

    @Slot()
    def loadPacks(self) -> None:
        """AFO's own packs, and what a pack of one's own may hold."""
        if self.app.client is None:
            return

        def show(found: tuple[list, list, list]) -> None:
            self._packs = found[0]
            skills = [{"kind": "skill", "id": str(s["id"]), "name": s["name"], "on": False} for s in found[1]]
            errands = [{"kind": "errand", "id": str(e["id"]), "name": e["title"], "on": False} for e in found[2]]
            self._choices = skills + errands
            self.changed.emit()

        def read() -> tuple[list, list, list]:
            return (self.app.client.builtin_packs().get("packs", []), self.app.client.skills(),
                    self.app.client.schedules().get("schedules", []))  # fmt: skip

        self.app._call(read, show, lambda _e: None)

    @Slot(int)
    def toggleChoice(self, index: int) -> None:
        if 0 <= index < len(self._choices):
            row = self._choices[index]
            self._choices = [*self._choices[:index], {**row, "on": not row["on"]}, *self._choices[index + 1 :]]
            self.changed.emit()

    @Slot(str, result=bool)
    def openPack(self, pack_id: str) -> bool:
        """One of AFO's own packs seen before it is installed - the same sheet as a file's."""
        found = next((p for p in self._packs if p["id"] == pack_id), None)
        if found is None:
            return False
        self.close()
        self._builtin, self._file, self._parts = pack_id, found["name"], {}
        self._data = {
            "kind": KIND,
            "skills": [],
            "schedules": [],
            "presets": [],
        }  # the parts it holds; the hub reads it
        self._chosen = {"skills", "schedules", "presets"}
        self._preview()
        return True

    @Slot(str, str)
    def buildPack(self, url: str, name: str) -> None:
        """(80.2) «Собрать пакет»: the ticked skills and errands into a file with no secret in it."""
        path = Path(QUrl(url).toLocalFile() or url)
        body = {"name": name.strip() or path.stem, "version": "1.0",
                "skills": [int(c["id"]) for c in self._choices if c["on"] and c["kind"] == "skill"],
                "schedules": [c["id"] for c in self._choices if c["on"] and c["kind"] == "errand"]}  # fmt: skip

        def work() -> int:
            data = self.app.client.build_pack(body)
            path.write_bytes(json.dumps(data, ensure_ascii=False, indent=1).encode("utf-8"))
            return int(data.get("redacted") or 0)

        def done(redacted: int) -> None:
            said = tr("Пакет сохранён: {path}", path=str(path))
            if redacted:
                said += " " + tr("(похожих на ключи мест вырезано: {count})", count=redacted)
            self.app.flash(said, ms=8000)

        self.app.call_or_fail(work, done, lambda e: self.app.show_error(tr("Пакет не собран: {error}", error=e)))

    @Slot(str, result=bool)
    def openFile(self, url: str) -> bool:
        """A file read and its preview asked for; False (and said why) when it is not one of ours."""
        path = Path(QUrl(url).toLocalFile() or url)
        try:
            if path.stat().st_size > FILE_MAX:  # read on the window's thread: a huge file held it, then the hub (Н69)
                self.app.show_error(tr("Файл больше 20 МБ — это не файл настроек AFO"))
                return False
            data = json.loads(path.read_text(encoding="utf-8-sig"))  # a BOM too: PowerShell 5.1, the old Notepad
        except (OSError, ValueError) as exc:
            self.app.show_error(tr("Файл не прочитан: {error}", error=exc))
            return False
        if not isinstance(data, dict) or data.get("kind") != KIND:
            self.app.show_error(tr("Это не файл настроек AFO (настройки моделей загружаются в «Настройке моделей»)"))
            return False
        self.close()
        self._builtin = ""
        self._data, self._file, self._parts = data, path.name, {}
        self._chosen = {k for k, v in data.items() if isinstance(v, dict | list)}
        self._preview()
        return True

    def _hub_parts(self) -> list[str]:
        return sorted(p for p in self._chosen if p != WINDOW)

    def _preview(self) -> None:
        self._busy, self._error = True, ""
        self.changed.emit()
        data, chosen, ticket = self._data, None if not self._parts else self._hub_parts(), self._ticket
        turn = self._turn

        def done(result: dict[str, Any]) -> None:
            if turn != self._turn:  # about a file closed since
                return
            self._busy = False
            for part in result.get("parts") or []:
                self._parts[part["id"]] = part
            self._pack = result.get("pack") or {}
            if isinstance(data.get(WINDOW), dict):
                self._parts[WINDOW] = window_part(data[WINDOW], self._window_now(), self.app.models)
            self._chosen &= set(self._parts)
            self.changed.emit()

        def failed(error: Exception) -> None:
            if turn != self._turn:
                return
            self._busy, self._error = False, tr("Хаб не показал, что загрузится: {error}", error=error)
            self.changed.emit()

        builtin = self._builtin
        more = {"builtin": builtin} if builtin else {}  # (80.4) AFO's own pack: the hub reads its own copy
        self.app.call_or_fail(lambda: self.app.client.preview_settings(data, chosen, ticket, **more), done, failed)

    @Property(list, notify=changed)
    def parts(self) -> list:
        return part_rows(list(self._parts.values()), self._chosen)

    @Property(str, notify=changed)
    def fileName(self) -> str:
        return self._file

    @Property(str, notify=changed)
    def exportedAt(self) -> str:
        return str(self._data.get("exported_at") or "")[:16].replace("T", " ")

    @Property(bool, notify=changed)
    def busy(self) -> bool:
        return self._busy

    @Property(str, notify=changed)
    def error(self) -> str:
        return self._error

    @Property(bool, notify=changed)
    def needsPassword(self) -> bool:
        return any(p["locked"] and p["id"] in self._chosen for p in self._parts.values())

    @Slot(str)
    def toggle(self, part_id: str) -> None:
        if self._busy or part_id not in self._parts:
            return
        self._chosen ^= {part_id}
        self._preview()  # what one part does may hang on another: an agent a schedule names

    @Slot(str)
    def unlock(self, password: str) -> None:
        if self._busy or not password:
            return
        self._busy, self._error = True, ""
        self.changed.emit()
        turn = self._turn

        def done(ticket: str) -> None:
            if turn != self._turn:  # the sheet closed before it came: nobody would lock it (Р3)
                self._lock(ticket)
                return
            self._ticket, self._busy = ticket, False
            self._preview()

        def failed(error: Exception) -> None:
            if turn != self._turn:
                return
            self._busy, self._error = False, str(error)
            self.changed.emit()

        self.app.call_or_fail(lambda: self.app.client.unlock_connections(password), done, failed)

    @Slot()
    def apply(self) -> None:
        if self._busy or not self._data or not self._chosen:
            return
        self._busy, self._error = True, ""
        self.changed.emit()
        data, hub_parts, ticket = self._data, self._hub_parts(), self._ticket
        window = self._parts.get(WINDOW) if WINDOW in self._chosen else None
        turn = self._turn

        def done(result: dict[str, Any]) -> None:
            parts = list(result.get("parts") or [])
            if window is not None:
                self._apply_window(data[WINDOW], window)
                parts.append(window)
            self.app.flash(summary(parts), ms=15000)  # loaded, whatever is open now
            self.app.reload_all()
            if turn != self._turn:  # another file opened meanwhile: its sheet stays (Р5)
                return
            self.close()
            self.finished.emit()

        def failed(error: Exception) -> None:
            if turn != self._turn:
                self.app.show_error(tr("Не загружено: {error}", error=error))
                return
            self._busy, self._error = False, tr("Не загружено: {error}", error=error)
            self.changed.emit()

        more = {"builtin": self._builtin} if self._builtin else {}  # (80.4) AFO's own pack: the hub's own copy
        if hub_parts:
            self.app.call_or_fail(lambda: self.app.client.import_settings(data, hub_parts, ticket, **more), done,
                                  failed)  # fmt: skip
        else:
            done({})

    def _apply_window(self, saved: dict[str, Any], part: dict[str, Any]) -> None:
        loaded = {i["key"] for i in part["items"] if i["action"] == "change"}
        for key in (*WINDOW_KEYS, *SWITCHES, *LAYOUT_KEYS):
            if key not in loaded:
                continue
            value = str(saved[key]) if key in WINDOW_KEYS \
                else switch_value(saved[key]) if key in SWITCHES else layout_value(key, saved[key])[0]  # fmt: skip
            if key == "ui/close_to_tray":  # through their owners: what shows them follows (Н58)
                self.app.setCloseToTray(value == "true")
            elif key.startswith("tray/"):
                self.app.setTrayItem(key.removeprefix("tray/"), value == "true")
            elif key == "editor/complete":
                self.app.editor.ghost.setEverywhere(value == "true")
            elif key == "ui/scenes":
                self.app.setScenes(value == "true")
            elif key == "ui/sidebarWidth":
                self.app.set_sidebar_start(int(value))
            elif key in SIDEBAR_KEYS:
                self.app.set_sidebar_width_of(SIDEBAR_KEYS[key], int(value))
            elif key == "projects/chatsHeight":
                self.app.setProjectChatsHeight(int(value))
            elif key == "terminals/height":
                self.app.terminals.setPanelHeight(int(value))
            elif key == "terminals/open":
                self.app.terminals.setPanelOpen(value == "true")
            elif key == "ui/theme":
                self.app.setTheme(value)
            elif key == "ui/motion":
                self.app.setMotion(value)
            elif key == "ui/glass":
                self.app.setGlass(int(value))
            elif key == "ui/render":  # kept, not drawn otherwise now: a loaded file does not reopen the window
                self.app.keep_render(value)
            elif key == "chat/priority":
                self.app.setPriority(value)
            elif key == "chat/effort":
                self.app.pane.chooseEffort(value)
            elif key == "chat/model":
                self.app.pane.chooseModel(value)
            elif key == "quick/maximized" and self._maximize is not None:  # the window itself, not only app.ini (Н66)
                self._maximize(value == "true")
            else:
                self.app.settings.setValue(key, value)

    @Slot()
    def close(self) -> None:
        """The sheet closed: the password's ticket ends at once, the file is forgotten - and what is still on its way
        about it with it."""
        self._lock(self._ticket)
        self._turn += 1
        self._data, self._file, self._parts, self._chosen = {}, "", {}, set()
        self._ticket, self._busy, self._error = "", False, ""
        self._builtin, self._pack = "", {}
        self.changed.emit()

    def _lock(self, ticket: str) -> None:
        if ticket and self.app.client is not None:
            self.app._call(lambda: self.app.client.lock_connections(ticket), None, lambda _e: None)
