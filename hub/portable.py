"""All of the hub's settings as one JSON file, and the file back (D46, step 13.10): a copy to keep, or the setup taken
to another computer.

Nothing secret goes in. API keys, passwords, tokens and MCP servers' environments stay in the secret store (D13), and
any text in the file that looks like a key is cut out (`redacted` says how many). What the hub found or did, rather
than was told, stays too: conversations, memory, cards, the programs it found (the user's decisions on them go,
25.4), Telegram's link.

Projects travel by folder, agents by name: ids differ on each hub. Loading is seen before it is done -
`load(apply=False)` loads it all in a transaction and takes it back, so the preview is the loading itself, line by
line. Loading adds and changes, never removes. What would start by itself comes in turned off: an MCP server (a
program that runs as the user) and a schedule. The parts behind the connections' password load only while the
connections are open.
"""

from __future__ import annotations

import json
import re
import shutil
import sqlite3
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from common import invisible, own_words, tongues
from common.i18n import N_, tr

from . import (
    agent_tools,
    agents,
    autostart,
    budgets,
    dictation,
    llama_config,
    mail,
    mcp_client,
    model_settings,
    notes,
    programs,
    prompts,
    release,
    retention,
    schedule,
    skills,
    store,
    tuning,
)
from . import connections as conns
from .approvals import CLASS_WORDS
from .db import utc_now
from .projects import ProjectError, add_project, get_project, list_projects, normalize_root, update_project
from .secret_filter import MASK, redact

KIND = "localchat-settings"
PACK_ID = re.compile(r"[^a-z0-9_-]")  # (80.2) a pack's id: its records are found again by it
VERSION = 1
RULE_CHARS = 2000
NAMES = {"name": N_("имя"), "hidden": N_("скрыта"), "weak_russian": N_("пишет по-русски с ошибками"),
         "capabilities": N_("возможности"), "prices": N_("цены"),
         "prices_asof": N_("дата цен"), "params": N_("параметры"), "preset": N_("заготовка"),
         "effort": N_("размышления"), "roles": N_("роли"), "context_budget": N_("бюджеты контекста"),
         "system_prompt": N_("системный промпт"), "instructions": N_("инструкции"), "model_id": N_("модель"),
         "tools": N_("инструменты"), "mode": N_("режим"), "project_ids": N_("проекты"), "max_steps": N_("шагов"),
         "max_minutes": N_("минут"), "budget_usd": N_("бюджет")}  # fmt: skip
PERIODS = {"day": N_("в день"), "week": N_("в неделю"), "month": N_("в месяц")}
# a project's rule in words (the settings' audit, Н59) - as the window says it (app/ui/project_rows.py RULE_TOOLS:
# keep the two in step; the hub does not import the window)
RULE_WORDS = {"write": N_("все правки файлов"), "command": N_("все команды"), "edit_file": N_("править файлы"),
              "write_file": N_("записывать файлы"), "Edit": N_("Claude Code: править файлы"),
              "Write": N_("Claude Code: записывать файлы"), "MultiEdit": N_("Claude Code: править файлы")}  # fmt: skip
AGENT_FIELDS = ("name", "instructions", "model_id", "tools", "mode", "max_steps", "max_minutes", "budget_usd")
BUDGET_FIELDS = ("scope", "scope_ref", "period", "soft_usd", "hard_usd", "hard_action")


class PortableError(ValueError):
    """The message is fit to show."""


@dataclass
class _Loading:
    by: str
    now: datetime
    added_projects: list[str] = field(default_factory=list)
    catalog: bool = False  # the models offered changed: the catalog follows
    forget: list[str] = field(default_factory=list)  # secrets to forget once loaded: the mailbox moved (Р1)
    apply: bool = False  # (80.1) written, not only seen: a skill's files go to the disk only then
    skills_root: Path | None = None  # (80.1) where a skill's folder is put (data/skills)
    pack: str = ""  # (80.2) the pack's id: its skills and errands are found again by it
    builtin: bool = False  # (80.4) one of AFO's own packs: its skills are its own, not «чужие»
    written: list[Path] = field(default_factory=list)  # folders written: taken away if the loading is taken back


def _item(what: str, action: str, detail: str = "", warn: str = "") -> dict[str, str]:
    """A line of the preview: add, change, same or skip, and why."""
    return {"what": what, "action": action, "detail": detail, "warn": warn}


def _setting(conn: sqlite3.Connection, key: str, default: Any = None) -> Any:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return json.loads(row["value"]) if row else default


def _differs(old: dict[str, Any], new: dict[str, Any]) -> str:
    changed = (k for k in sorted(old.keys() | new.keys()) if old.get(k) != new.get(k))
    return ", ".join(tr(NAMES[k]) if k in NAMES else k for k in changed)


def _hidden(*texts: Any) -> str:
    """A word when a text a model will be told holds characters a person does not see (D46, «Trojan Source»): a file
    from someone else could hide an instruction in it."""
    found = (said for t in texts if (said := invisible.summary(str(t or ""))))
    return next((tr("{said} — проверьте текст", said=said) for said in found), "")


FAR = N_("сетевой путь {path}: такую папку или файл добавьте сами, на этом компьютере")


def _far(path: str) -> bool:
    """A path on another computer (the settings' audit, Н63): never asked for from a file - to look whether it is
    there is to go to the host a stranger's file names, with the person's login, under the database's lock."""
    return autostart.network_path(path)


def _whole(folder: str) -> bool:
    """A full path to a folder this computer has ("" or a relative one would be read from the hub's own folder); a
    network path is none (Н63)."""
    return bool(folder) and not _far(folder) and Path(folder).is_absolute() and Path(folder).is_dir()


def _rule_said(key: str) -> str:
    """A project's rule from a file in words (the settings' audit, Н59): «command» is every command in the project,
    unasked - shown as the bare word, it read as nothing much."""
    tool, _, rest = key.partition(":")
    if not rest:
        return tr(RULE_WORDS[tool]) if tool in RULE_WORDS else invisible.reveal(key)
    if tool == "web_fetch":
        return tr("сайт {host}", host=invisible.reveal(rest))
    if tool == "screen_act":
        return tr("программа «{name}»", name=invisible.reveal(rest))
    return tr("команда «{command}»", command=invisible.reveal(rest))


def _kept(text: Any, here: Any) -> tuple[Any, str]:
    """A text from the file over this hub's (the settings' audit, Н62): the export cut out of it what looks like a key
    - the same text with the key, here, stays as it is (a file saved and loaded on the same computer wrote
    «[REDACTED]» over the real one); another text keeps the cut, with a word to look at it."""
    if not isinstance(text, str) or MASK not in text:
        return text, ""
    if isinstance(here, str) and redact(here)[0] == text:
        return here, ""
    return text, tr("в тексте вырезано похожее на ключ ({mask}) — проверьте", mask=MASK)


def _absent(model_id: str, said: str) -> str:
    """Why a model the file names is not taken (the settings' audit, Н68): a cloud one whose key is not here yet - on
    a new computer, everything on it was «нет в этом хабе», with no word of what brings it."""
    provider = model_id.split("/", 1)[0]
    found = next((c for c in conns.CONNECTIONS if c.provider == provider and c.kind in ("key", "file")), None)
    if found is None:
        return said
    return tr("модели {model} пока нет: впишите ключ «{title}» в «Подключениях» и загрузите файл ещё раз",
              model=model_id, title=tr(found.title))  # fmt: skip


def _project_ids(conn: sqlite3.Connection, folders: list[str]) -> tuple[list[str], list[str]]:
    """This hub's projects at these folders, and the folders that are none of its projects."""
    found, missing = [], []
    for folder in folders:
        pid = _project_at(conn, str(folder))
        (found if pid else missing).append(pid or str(folder))
    return found, missing


def _root(folder: str) -> Path | None:
    """The folder on this computer; None for one it does not have - or for a path that is not whole, which would
    otherwise be read from the hub's own folder."""
    if not folder or not Path(folder).is_absolute() or _far(folder):
        return None
    try:
        return normalize_root(folder)
    except ProjectError:
        return None


def _project_at(conn: sqlite3.Connection, folder: str) -> str | None:
    root = _root(folder)
    if root is None:
        return None
    row = conn.execute("SELECT id FROM projects WHERE path = ? COLLATE NOCASE AND scratch = 0", (str(root),)).fetchone()
    return row["id"] if row else None


# ---------------------------------------------------------------- the models' settings (format: hub/api/model_settings)


def _models_out(conn: sqlite3.Connection, paths: dict[str, str]) -> dict[str, Any]:
    return model_settings.exported(conn)


def _models_in(conn: sqlite3.Connection, value: dict[str, Any], loading: _Loading) -> list[dict[str, str]]:
    """(the settings' audit, Н61) the file's settings over this hub's - added and changed, never taken away: what the
    file does not name, or names empty, stays as it is here (a file with no general system prompt erased this one's, a
    role whose model is not here took this hub's role with it, a model lost the prices the file did not hold). Prices
    the file names that are the catalog's, for a model with none of its own here, are no change (N3: they were pinned
    as the person's own, dated today, and the provider's later prices no longer reached the model)."""
    catalog = {m["id"]: m for m in store.list_models(conn, enabled_only=False)}
    known = set(catalog)
    general = dict(value.get("general") or {})
    roles = dict(general.get("roles") or {})
    items = [_item(tr("роль {role}", role=role), "skip",
                   _absent(str(mid), tr("модели {model} нет в этом хабе", model=mid)))
             for role, mid in roles.items() if mid not in known]  # fmt: skip
    entries = [(model_settings.ALL, {"system_prompt": general.get("system_prompt"),
                                     "roles": {r: m for r, m in roles.items() if m in known}})]  # fmt: skip
    entries += sorted((value.get("models") or {}).items())
    for model_id, settings in entries:
        what = model_id or tr("общие: системный промпт и роли")
        if model_id and model_id not in known:
            items.append(_item(what, "skip", _absent(model_id, tr("такой модели нет в этом хабе"))))
            continue
        number, before = model_settings.current(conn, model_id)
        named = {k: v for k, v in dict(settings).items() if v not in (None, "", [], {})}
        if isinstance(named.get("roles"), dict):
            named["roles"] = {**(before.get("roles") or {}), **named["roles"]}
        cut = ""
        if "system_prompt" in named:
            named["system_prompt"], cut = _kept(named["system_prompt"], before.get("system_prompt"))
        try:
            checked = model_settings.check({**before, **named})
        except model_settings.SettingsError as exc:
            items.append(_item(what, "skip", str(exc)))
            continue
        offered = (catalog.get(model_id) or {}).get("prices") or {}
        brought = checked.get("prices") if "prices" not in before else None
        if brought and all(offered.get(k) == v for k, v in brought.items()):
            checked.pop("prices")  # the catalog's own: not made the person's
            checked.pop("prices_asof", None)
        if checked == before:
            items.append(_item(what, "same"))
            continue
        model_settings.save(conn, model_id, checked, by=loading.by)
        warn = "; ".join(w for w in (_hidden(checked.get("system_prompt")), cut) if w)
        items.append(_item(what, "change" if number else "add", _differs(before, checked), warn))
    return items


# ---------------------------------------------------------------- budgets


def _budgets_out(conn: sqlite3.Connection, paths: dict[str, str]) -> list[dict[str, Any]]:
    return [{f: getattr(b, f) for f in BUDGET_FIELDS} for b in budgets.list_budgets(conn)]


def _budgets_in(conn: sqlite3.Connection, value: list[dict[str, Any]], loading: _Loading) -> list[dict[str, str]]:
    def usd(amount: Any) -> float | None:
        return float(amount) if amount is not None else None

    have = {(b.scope, b.scope_ref, b.period): b for b in budgets.list_budgets(conn)}
    items = []
    for entry in value:
        scope, ref, period = entry.get("scope"), str(entry.get("scope_ref") or ""), entry.get("period")
        whose = tr("все платные модели") if scope == "total" else ref
        what = f"{whose}, {tr(PERIODS[period]) if period in PERIODS else period}"
        try:  # (the settings' audit) an amount that is no number skips its own budget, not every one
            limits = (usd(entry.get("soft_usd")), usd(entry.get("hard_usd")), entry.get("hard_action") or "ask")
        except TypeError, ValueError:
            items.append(_item(what, "skip", tr("сумма — не число")))
            continue
        detail = ", ".join(p for p in (tr("предупреждение ${usd:g}", usd=limits[0]) if limits[0] is not None else "",
                                       tr("предел ${usd:g}", usd=limits[1]) if limits[1] is not None else "")
                           if p)  # fmt: skip
        old = have.get((scope, ref, period))
        if old and (old.soft_usd, old.hard_usd, old.hard_action) == limits:
            items.append(_item(what, "same", detail))
            continue
        # (the settings' audit, Н67) a limit taken off or raised, a block that only asks now
        warn = ""
        if old is not None and old.hard_usd is not None:
            hard, action = limits[1], limits[2]
            if hard is None or hard > old.hard_usd or (old.hard_action == "block" and action != "block"):
                warn = tr("предел трат снят или выше: был ${usd:g}", usd=old.hard_usd)
        try:
            budgets.upsert_budget(conn, scope=scope, scope_ref=ref, period=period, soft_usd=limits[0],
                                  hard_usd=limits[1], hard_action=limits[2])  # fmt: skip
        except ValueError as exc:
            items.append(_item(what, "skip", str(exc)))
            continue
        items.append(_item(what, "change" if old else "add", detail, warn))
    return items


# ---------------------------------------------------------------- projects and their rules


def _projects_out(conn: sqlite3.Connection, paths: dict[str, str]) -> list[dict[str, Any]]:
    rules: dict[str, list[str]] = {}
    for row in conn.execute("SELECT project_id, grant_key FROM permission_rules ORDER BY created_at, id"):
        rules.setdefault(row["project_id"], []).append(row["grant_key"])
    return [{"path": p.path, "name": p.name, "description": p.description, "cloud_ok": p.cloud_ok,
             "rules": rules.get(p.id, []), "notes": [n["text"] for n in notes.list_notes(conn, p.id)]}
            for p in list_projects(conn)]  # fmt: skip


def _projects_in(conn: sqlite3.Connection, value: list[dict[str, Any]], loading: _Loading) -> list[dict[str, str]]:
    items = []
    for entry in value:
        folder = str(entry.get("path") or "")
        root = _root(folder)
        if root is None:
            items.append(_item(folder, "skip", tr(FAR, path=folder) if _far(folder) else
                               tr("такой папки на этом компьютере нет")))  # fmt: skip
            continue
        name, description = str(entry.get("name") or root.name), str(entry.get("description") or "")
        cloud = bool(entry.get("cloud_ok"))
        pid = _project_at(conn, str(root))
        here = get_project(conn, pid).description if pid else None
        description, cut = _kept(description or here or "", here)  # (Н61) none in the file: this one's stays
        if pid is None:
            try:
                pid = add_project(conn, str(root), name).id
            except ProjectError as exc:
                items.append(_item(str(root), "skip", str(exc)))
                continue
            update_project(conn, pid, description=description, cloud_ok=cloud)
            loading.added_projects.append(pid)
            action, was_cloud, detail = "add", False, tr("облаку можно") if cloud else tr("только локально")
        else:
            old = get_project(conn, pid)
            changed = [label for label, a, b in ((tr("имя"), old.name, name),
                                                  (tr("описание"), old.description, description),
                                                  (tr("облако"), old.cloud_ok, cloud)) if a != b]  # fmt: skip
            if changed:
                update_project(conn, pid, name=name, description=description, cloud_ok=cloud)
            action, was_cloud, detail = "change" if changed else "same", old.cloud_ok, ", ".join(changed)
        rules = [k for k in entry.get("rules") or [] if isinstance(k, str) and 0 < len(k) <= RULE_CHARS]
        added = [k for k in rules if conn.execute(
            "INSERT OR IGNORE INTO permission_rules (project_id, grant_key, created_by) VALUES (?, ?, ?)",
            (pid, k, loading.by)).rowcount]  # fmt: skip
        if added and action == "same":
            action, detail = "change", tr("правил: +{count}", count=len(added))
        # (the settings' audit, Н58) the project's notes: one not here yet is added - by its text, the same text with
        # a key cut out (Н62) is the same note
        here = [n["text"] for n in notes.list_notes(conn, pid)]
        noted = 0
        for text in entry.get("notes") or []:
            text = " ".join(str(text).split())
            if not text or text in here or any(redact(h)[0] == text for h in here):
                continue
            try:
                notes.add_note(conn, pid, text)
            except notes.NoteError:
                continue
            here.append(text)
            noted += 1
        if noted:
            action = "change" if action == "same" else action
            detail = "; ".join(p for p in (detail, tr("заметок: +{count}", count=noted)) if p)
        warns = [tr("содержимое проекта сможет уходить облачным моделям")] if cloud and not was_cloud else []
        warns += [cut] if cut and action != "same" else []
        if added:
            rules_said = "; ".join(_rule_said(k) for k in added)
            warns.append(tr("разрешено без вопроса в этом проекте: {rules}", rules=rules_said))
        items.append(_item(str(root), action, detail, ". ".join(warns)))
    return items


# ---------------------------------------------------------------- agents


def _agents_out(conn: sqlite3.Connection, paths: dict[str, str]) -> list[dict[str, Any]]:
    return [{**{f: p[f] for f in AGENT_FIELDS}, "projects": [paths[i] for i in p["project_ids"] if i in paths]}
            for p in agents.list_profiles(conn)]  # fmt: skip


def _agents_in(conn: sqlite3.Connection, value: list[dict[str, Any]], loading: _Loading) -> list[dict[str, str]]:
    have = {p["name"]: p for p in agents.list_profiles(conn)}
    items = []
    for entry in value:
        ids, missing = _project_ids(conn, list(entry.get("projects") or []))
        data = {**{f: entry.get(f) for f in AGENT_FIELDS}, "project_ids": ids}
        what = " ".join(str(data["name"] or "").split())
        here = have.get(what)
        data["instructions"], cut = _kept(data["instructions"], here["instructions"] if here else None)
        model_id = str(data.get("model_id") or "")
        if model_id and store.get_model(conn, model_id) is None:  # (Н68) in words, and what brings it
            items.append(_item(what, "skip", _absent(model_id, tr("такой модели нет в этом хабе"))))
            continue
        try:
            checked = agents.check_profile(conn, data)
        except agents.AgentError as exc:
            items.append(_item(what, "skip", str(exc)))
            continue
        old = have.get(checked["name"])
        notes = tr("нет проектов: {folders}", folders=", ".join(missing)) if missing else ""
        if old is not None and all(old[k] == checked[k] for k in checked):
            items.append(_item(what, "same", notes))
            continue
        agents.save_profile(conn, checked, old["id"] if old else None)
        trusted = tr("режим «Доверенный»: пишет в своих проектах без вопросов") if checked["mode"] == "trusted" else ""
        was_budget, budget = (old or {}).get("budget_usd"), checked.get("budget_usd")
        richer = tr("бюджет задачи снят или выше: был ${usd:g}", usd=was_budget) if was_budget is not None and (
            budget is None or budget > was_budget) else ""  # fmt: skip  # (the settings' audit, Н67)
        warn = "; ".join(w for w in (trusted, _hidden(checked["instructions"]), cut, richer) if w)
        was = {k: old[k] for k in checked} if old else {}
        detail = "; ".join(p for p in (_differs(was, checked) if old else "", notes) if p)
        items.append(_item(what, "change" if old else "add", detail, warn))
    return items


# ---------------------------------------------------------------- schedules


def _schedules_out(conn: sqlite3.Connection, paths: dict[str, str], only: set[str] | None = None,
                   blank: bool = False) -> list[dict[str, Any]]:  # fmt: skip
    """(80.1) an errand's skill by its name, its blanks (a pack's: empty), the ready errand it was made from."""
    names = {p["id"]: p["name"] for p in agents.list_profiles(conn)}
    skill_names = {s["id"]: s["name"] for s in skills.skills(conn)}
    out = []
    for found in schedule.schedules(conn):
        if only is not None and found["id"] not in only:
            continue
        goal = dict(found["goal"])
        if "project_ids" in goal:
            goal["projects"] = [paths[i] for i in goal.pop("project_ids") or [] if i in paths] if not blank else []
        if "profile_id" in goal:
            goal["profile"] = names.get(goal.pop("profile_id"), "")
        entry = {"title": found["title"], "goal": goal, "trigger": found["trigger"], "computer": found["computer"]}
        if found.get("skill_id") in skill_names:
            entry["skill"] = skill_names[found["skill_id"]]
        if found.get("params"):
            entry["params"] = {k: "" if blank else v for k, v in found["params"].items()}
        if found.get("builtin"):
            entry["builtin"] = found["builtin"]
        out.append(entry)
    return out


def _schedules_in(conn: sqlite3.Connection, value: list[dict[str, Any]], loading: _Loading) -> list[dict[str, str]]:
    profiles = {p["name"]: p["id"] for p in agents.list_profiles(conn)}
    have = schedule.schedules(conn)
    items = []
    for entry in value:
        goal = dict(entry.get("goal") or {})
        what = str(entry.get("title") or goal.get("goal") or "")
        notes = []
        if "projects" in goal:
            goal["project_ids"], missing = _project_ids(conn, list(goal.pop("projects") or []))
            notes += [tr("нет проектов: {folders}", folders=", ".join(missing))] if missing else []
        if "profile" in goal:
            name = goal.pop("profile")
            if name not in profiles:
                items.append(_item(what, "skip", tr("нет агента «{name}»", name=name)))
                continue
            goal["profile_id"] = profiles[name]
        trigger = dict(entry.get("trigger") or {})
        watched = str(trigger.get("folder") or "")
        if trigger.get("kind") == "file" and not _whole(watched):
            items.append(_item(what, "skip", tr(FAR, path=watched) if _far(watched) else
                               tr("папки {folder} на этом компьютере нет", folder=watched)))  # fmt: skip
            continue
        data = {"title": entry.get("title"), "goal": goal, "trigger": trigger, "computer": bool(entry.get("computer")),
                "enabled": False}  # fmt: skip
        if entry.get("skill"):  # (80.1) its skill - by name, loaded before it
            row = conn.execute("SELECT id FROM skills WHERE name = ? ORDER BY id DESC LIMIT 1",
                               (str(entry["skill"]),)).fetchone()  # fmt: skip
            if row is not None:
                data["skill_id"] = row["id"]
            else:
                notes.append(tr("нет навыка «{name}»", name=entry["skill"]))
        if isinstance(entry.get("params"), dict):
            data["params"] = {str(k): str(v) for k, v in entry["params"].items()}
        if entry.get("builtin"):
            data["builtin"] = str(entry["builtin"])
        key = f"{loading.pack}:{what}" if loading.pack else ""
        own = conn.execute("SELECT id FROM schedules WHERE pack = ?", (key,)).fetchone() if key else None
        if own is not None:  # (80.2) a newer version of the pack: its own errand changed, not a second one
            try:
                checked = schedule.check_schedule(data)
            except schedule.ScheduleError as exc:
                items.append(_item(what, "skip", str(exc)))
                continue
            before = schedule.get_schedule(conn, own["id"])
            if before and (before["title"], before["goal"], before["trigger"]) == (checked["title"], checked["goal"],
                                                                                 checked["trigger"]):  # fmt: skip
                items.append(_item(what, "same", "; ".join(notes)))
                continue
            schedule.change_schedule(conn, own["id"], {k: v for k, v in data.items() if k != "enabled"}, loading.now)
            items.append(_item(what, "change", "; ".join(notes)))
            continue
        try:
            checked = schedule.check_schedule(data)
        except schedule.ScheduleError as exc:
            items.append(_item(what, "skip", str(exc)))
            continue
        cut = ""
        for s in have:  # (the settings' audit, Н62) the goal with its key cut out is this hub's own schedule's
            if (s["title"], s["trigger"]) == (checked["title"], checked["trigger"]):
                for key in ("goal", "done_when"):
                    if key in checked["goal"]:
                        checked["goal"][key], said = _kept(checked["goal"][key], s["goal"].get(key))
                        cut = cut or said
        if any((s["title"], s["goal"], s["trigger"]) == (checked["title"], checked["goal"], checked["trigger"])
               for s in have):  # fmt: skip
            items.append(_item(what, "same", "; ".join(notes)))
            continue
        added = schedule.add_schedule(conn, data, loading.now)
        if key:
            conn.execute("UPDATE schedules SET pack = ? WHERE id = ?", (key, added["id"]))
        if loading.builtin:  # (80.4) AFO's own pack: «comes turned off» is said, not warned of
            items.append(_item(what, "add", "; ".join([*notes, tr("придёт выключенным: включите его в «Делах»")])))
            continue
        warns = [tr("придёт выключенным: включите его в «Расписании», когда посмотрите"),
                 tr("его задачи смогут управлять компьютером") if checked["computer"] else "",
                 _hidden(checked["goal"].get("goal"), checked["goal"].get("done_when"))]  # fmt: skip
        warn = "; ".join(w for w in warns if w)
        items.append(_item(what, "add", "; ".join(notes), warn))
    return items


# ---------------------------------------------------------------- (80.1) skills and instruction presets


PRESETS_KEY = "instructions.presets"  # settings: [{name, text}] - the person's named instructions for chats
SKILL_FILES_BYTES = 2 * 2**20  # a skill's files in a file of settings at most


def _skills_out(conn: sqlite3.Connection, paths: dict[str, str], only: set[int] | None = None) -> list[dict[str, Any]]:
    """The skills: a plan's steps; a folder's SKILL.md and its text files (a binary one is left out, said)."""
    out = []
    for found in skills.skills(conn, limit=500):
        if only is not None and found["id"] not in only:
            continue
        entry = {"name": found["name"], "goal": found["goal"], "description": found.get("description") or "",
                 "instructions": found.get("instructions") or "", "steps": found["steps"]}  # fmt: skip
        if found["kind"] == "folder" and found.get("folder"):
            files, left, size = {}, [], 0
            folder = Path(found["folder"])
            for path in sorted(p for p in folder.rglob("*") if p.is_file() and not p.is_symlink()):
                rel = path.relative_to(folder).as_posix()
                try:
                    text = path.read_text(encoding="utf-8")
                except OSError, UnicodeDecodeError:
                    left.append(rel)
                    continue
                size += len(text.encode("utf-8"))
                if size > SKILL_FILES_BYTES:
                    raise PortableError(tr("файлы навыка «{name}» больше {mb} МБ — его в файл не положить",
                                           name=found["name"], mb=SKILL_FILES_BYTES // 2**20))  # fmt: skip
                files[rel] = text
            entry["files"], entry["left"] = files, left
        out.append(entry)
    return out


def _scripts_of(files: dict[str, str]) -> list[str]:
    return [p for p, text in files.items() if Path(p).suffix.lower() in skills.SCRIPTS or text.startswith("#!")]


def _skills_in(conn: sqlite3.Connection, value: list[dict[str, Any]], loading: _Loading) -> list[dict[str, str]]:
    """(80.1) A skill by its name: a plan written into the base, a folder's files into data/skills (only when
    loaded, not when seen). (80.2) A pack's: found again by the pack - changed, not added twice - and «чужой», turned
    off (an AFO's own pack's: its own, on); its scripts and hidden characters said before anything is written."""
    items = []
    for entry in value:
        name = " ".join(str(entry.get("name") or "").split())[:120]
        if not name:
            items.append(_item("?", "skip", tr("у навыка нет имени")))
            continue
        files = {str(k): str(v) for k, v in (entry.get("files") or {}).items()} if isinstance(entry.get("files"),
                                                                                             dict) else {}  # fmt: skip
        if any(".." in Path(p).parts or Path(p).is_absolute() for p in files):
            items.append(_item(name, "skip", tr("путь файла навыка выходит из его папки")))
            continue
        if files and "SKILL.md" not in files:
            items.append(_item(name, "skip", tr("в навыке нет файла SKILL.md")))
            continue
        steps = entry.get("steps") if isinstance(entry.get("steps"), list) else []
        description = str(entry.get("description") or "")[:1024]
        instructions = str(entry.get("instructions") or "")
        scripts = _scripts_of(files)
        hidden = [p for p, text in files.items() if invisible.lines_with(text)]
        warns = []
        if scripts:
            warns.append(tr("в навыке скрипты: {names} — они не запускаются сами", names=", ".join(scripts)))
        if hidden or _hidden(instructions, description, *[s.get("title", "") for s in steps if isinstance(s, dict)]):
            warns.append(tr("в навыке невидимые знаки — посмотрите его текст"))
        foreign = bool(loading.pack) and not loading.builtin
        key = f"{loading.pack}:{name}" if loading.pack else ""
        own = conn.execute("SELECT * FROM skills WHERE pack = ?", (key,)).fetchone() if key else None
        if own is None and not loading.pack:
            own = conn.execute("SELECT * FROM skills WHERE name = ?", (name,)).fetchone()
        if own is not None:
            same = (own["instructions"] or "", own["description"] or "", json.loads(own["steps"] or "[]")) == (
                instructions, description, steps) and not files  # fmt: skip
            if same:
                items.append(_item(name, "same"))
                continue
            conn.execute("UPDATE skills SET instructions = ?, description = ?, steps = ? WHERE id = ?",
                         (instructions, description, json.dumps(steps, ensure_ascii=False), own["id"]))  # fmt: skip
            if files and own["folder"] and loading.apply:
                _write_files(Path(own["folder"]), files)
            items.append(_item(name, "change", "", "; ".join(warns)))
            continue
        folder = None
        if files and loading.skills_root is not None:
            folder = loading.skills_root / skills.folder_name(name)
            n = 1
            while folder.exists():
                n += 1
                folder = loading.skills_root / f"{skills.folder_name(name)}-{n}"
            if loading.apply:
                _write_files(folder, files)
                loading.written.append(folder)
        named = skills._free_name(conn, name)
        conn.execute("INSERT INTO skills (name, goal, steps, tools, description, instructions, folder, origin, enabled,"
                     " pack) VALUES (?, ?, ?, '[]', ?, ?, ?, ?, ?, ?)",
                     (named, str(entry.get("goal") or description)[:500], json.dumps(steps, ensure_ascii=False),
                      description, instructions, str(folder) if folder else None,
                      "outside" if foreign else "own", 0 if foreign else 1, key or None))  # fmt: skip
        if foreign:
            warns.append(tr("придёт выключенным и чужим: включите его в «Памяти», когда посмотрите"))
        detail = tr("файлов: {count}", count=len(files)) if files else tr("шагов: {count}", count=len(steps))
        items.append(_item(named, "add", detail, "; ".join(warns)))
    return items


def _write_files(folder: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        target = folder / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode("utf-8"))


def _presets_out(conn: sqlite3.Connection, paths: dict[str, str], only: set[str] | None = None) -> list[dict[str, Any]]:
    found = _setting(conn, PRESETS_KEY, []) or []
    return [p for p in found if isinstance(p, dict) and (only is None or p.get("name") in only)]


def _presets_in(conn: sqlite3.Connection, value: list[dict[str, Any]], loading: _Loading) -> list[dict[str, str]]:
    """(80.1) Named instructions for chats: a new name added, a changed text changed."""
    have = {p["name"]: p for p in _presets_out(conn, {})}
    items = []
    for entry in value:
        name = " ".join(str(entry.get("name") or "").split())[:80]
        text = str(entry.get("text") or "")[:20_000]
        if not name or not text.strip():
            items.append(_item(name or "?", "skip", tr("у заготовки нет имени или текста")))
            continue
        if name in have and have[name].get("text") == text:
            items.append(_item(name, "same"))
            continue
        items.append(_item(name, "change" if name in have else "add", "", _hidden(text)))
        have[name] = {"name": name, "text": text}
    if not any(i["action"] in ("add", "change") for i in items):  # nothing new: the settings stay untouched
        return items
    conn.execute("INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) ON CONFLICT (key) DO UPDATE SET"
                 " value = excluded.value, updated_at = excluded.updated_at",
                 (PRESETS_KEY, json.dumps(list(have.values()), ensure_ascii=False), utc_now()))  # fmt: skip
    return items


def _prompts_out(conn: sqlite3.Connection, paths: dict[str, str]) -> list[dict[str, Any]]:
    return [{"name": p["name"], "title": p["title"], "text": p["text"]} for p in prompts.all_of(conn)]


def _prompts_in(conn: sqlite3.Connection, value: list[dict[str, Any]], loading: _Loading) -> list[dict[str, str]]:
    """(94.4) The requests: a new name added, a changed text changed - one name never twice."""
    have = {p["name"]: p for p in prompts.all_of(conn)}
    items = []
    for entry in value if isinstance(value, list) else []:
        name = prompts.name_of(str((entry or {}).get("name") or ""))
        text = str((entry or {}).get("text") or "")
        title = str((entry or {}).get("title") or name)
        if not name or not text.strip():
            items.append(_item(name or "?", "skip", tr("у запроса нет имени или текста")))
            continue
        if name in have and have[name]["text"] == text.strip():
            items.append(_item(f"/{name}", "same"))
            continue
        try:
            prompts.save(conn, have[name]["id"] if name in have else None, name=name, title=title, text=text)
        except prompts.PromptError as exc:
            items.append(_item(f"/{name}", "skip", str(exc)))
            continue
        items.append(_item(f"/{name}", "change" if name in have else "add", title, _hidden(text)))
    return items


# ---------------------------------------------------------------- what agents may reach


def _access_out(conn: sqlite3.Connection, paths: dict[str, str]) -> dict[str, Any]:
    return {"folders": agent_tools.folders(conn), "domains": agent_tools.domains(conn),
            "screen_cloud": agent_tools.screen_cloud(conn), "keys": agent_tools.keys(conn)}  # fmt: skip


def _access_in(conn: sqlite3.Connection, value: dict[str, Any], loading: _Loading) -> list[dict[str, str]]:
    items = []
    folders = {f["path"].lower(): f for f in agent_tools.folders(conn)}
    before = dict(folders)
    for entry in value.get("folders") or []:
        folder = str((entry or {}).get("path") or "")
        if not _whole(folder):
            items.append(_item(folder, "skip", tr(FAR, path=folder) if _far(folder) else
                               tr("такой папки на этом компьютере нет")))  # fmt: skip
            continue
        try:
            checked = agent_tools.check_folders([entry])[0]
        except agent_tools.AgentToolError as exc:
            items.append(_item(folder, "skip", str(exc)))
            continue
        old = before.get(checked["path"].lower())
        rights = tr("чтение и запись") if checked["write"] else tr("чтение")
        rights += ", " + tr("облаку можно") if checked["cloud"] else ""
        if old == checked:
            items.append(_item(checked["path"], "same", rights))
            continue
        folders[checked["path"].lower()] = checked
        warns = [w for w, now, was in ((tr("агент сможет писать в эту папку"), checked["write"], old and old["write"]),
                                       (tr("её файлы смогут уходить облачным моделям"), checked["cloud"],
                                        old and old["cloud"])) if now and not was]  # fmt: skip
        items.append(_item(checked["path"], "change" if old else "add", rights, "; ".join(warns)))
    if folders != before:
        agent_tools.set_setting(conn, agent_tools.FOLDERS, list(folders.values()))
    have = agent_tools.domains(conn)
    try:
        sites = agent_tools.check_domains(list(value.get("domains") or []))
    except agent_tools.AgentToolError as exc:
        items.append(_item(tr("сайты без вопроса"), "skip", str(exc)))
    else:
        new = [s for s in sites if s not in have]
        if new:
            agent_tools.set_setting(conn, agent_tools.DOMAINS, sorted({*have, *new}))
        items.append(_item(tr("сайты без вопроса"), "add" if new else "same", ", ".join(new),
                           tr("агент будет открывать эти сайты без вопроса") if new else ""))  # fmt: skip
    # (the settings' audit, Н58) the agent's API keys as they are described - the key itself is a secret and stays
    # behind; a key here by that name stays as it is (the file would send its key to the file's site)
    kept = agent_tools.keys(conn)
    names = {k["name"] for k in kept}
    for entry in value.get("keys") or []:
        what = tr("ключ {name}", name=str((entry or {}).get("name") or ""))
        try:
            key = agent_tools.check_keys([entry])[0]
        except (agent_tools.AgentToolError, AttributeError) as exc:
            items.append(_item(what, "skip", str(exc)))
            continue
        what = tr("ключ {name}", name=key["name"])
        if key in kept:
            items.append(_item(what, "same", key["host"]))
        elif key["name"] in names:
            items.append(_item(what, "skip", tr("ключ с таким именем уже есть, для другого сайта: оставлен как есть")))
        else:
            kept.append(key)
            names.add(key["name"])
            agent_tools.set_setting(conn, agent_tools.KEYS, kept)
            items.append(_item(what, "add", key["host"], tr("сам ключ в файл не попадает: впишите его в «Папки и "
                                                            "сайты для агента»")))  # fmt: skip
    if "screen_cloud" in value:
        screen = bool(value["screen_cloud"])
        what, said = tr("окна программ — облачным моделям"), tr("да") if screen else tr("нет")
        if screen == agent_tools.screen_cloud(conn):
            items.append(_item(what, "same", said))
        else:
            agent_tools.set_setting(conn, agent_tools.SCREEN_CLOUD, screen)
            items.append(_item(what, "change", said,
                               tr("облачная модель сможет читать окна других программ") if screen else ""))  # fmt: skip
    return items


# ---------------------------------------------------------------- which programs the agent may control (25.4)


def _programs_out(conn: sqlite3.Connection, paths: dict[str, str]) -> list[dict[str, Any]]:
    return programs.decided(conn)


def _programs_in(conn: sqlite3.Connection, value: list[dict[str, Any]], loading: _Loading) -> list[dict[str, str]]:
    items = []
    for entry in value:
        name, decision = str(entry.get("name") or entry.get("key") or ""), entry.get("decision")
        if decision not in programs.DECISIONS:
            items.append(_item(name, "skip", tr("неизвестное решение «{value}»", value=decision)))
            continue
        said = tr("разрешена") if decision == "allow" else tr("запрещена")
        warn = tr("агент сможет управлять этой программой") if decision == "allow" else ""
        now = utc_now()
        found = programs.same_program(conn, entry)
        if found is None and entry.get("kind") == "manual":  # the user's own pick: here when its file is
            exe = str(entry.get("exe") or "")
            if _far(exe):
                items.append(_item(name, "skip", tr(FAR, path=exe)))
                continue
            # (80.5) a Mac's program has no «.exe»: it is a file inside its .app - only Windows asks for the ending
            if (sys.platform == "win32" and not exe.lower().endswith(".exe")) or not Path(exe).is_file():
                items.append(_item(name, "skip", tr("файла {path} на этом компьютере нет", path=exe)))
                continue
            found, _new = programs.add_manual(conn, exe, name, now)
        if found is None:
            programs.awaiting(conn, entry, decision, loading.by, now)
            items.append(_item(name, "add", tr("{decision} — когда обзор найдёт её на этом компьютере",
                                               decision=said), warn))  # fmt: skip
            continue
        if found["decision"] == decision:
            items.append(_item(found["name"], "same", said))
            continue
        programs.decide(conn, found["id"], decision, loading.by, now)
        items.append(_item(found["name"], "change" if found["decision"] else "add", said, warn))
    return items


# ---------------------------------------------------------------- the voice: dictation (68.6)


def _voice_out(conn: sqlite3.Connection, paths: dict[str, str]) -> dict[str, Any]:
    return dictation.saved(conn)


def _voice_in(conn: sqlite3.Connection, value: dict[str, Any], loading: _Loading) -> list[dict[str, str]]:
    """The dictation's language, and the person's own words: those this hub has not are added, those it writes
    otherwise take the file's writing; none goes away. What AFO will type in place of a word heard is shown first."""
    items, now = [], dictation.saved(conn)
    if "language" in value:
        language, what = str(value["language"] or ""), tr("язык диктовки")
        said = tongues.name(language) if language else tr("как язык окна")
        if language == now["language"]:
            items.append(_item(what, "same", said))
        else:
            try:
                dictation.save(conn, language=language)
            except ValueError as exc:
                items.append(_item(what, "skip", str(exc)))
            else:
                items.append(_item(what, "change", said))
    if "words" not in value:
        return items
    what = tr("свои слова для диктовки")
    try:
        came = own_words.checked(list(value["words"]))
    except ValueError as exc:
        return [*items, _item(what, "skip", str(exc))]
    have = {own_words.key(w["heard"]): w["written"] for w in now["words"]}
    new = [w for w in came if own_words.key(w["heard"]) not in have]
    other = [w for w in came if have.get(own_words.key(w["heard"]), w["written"]) != w["written"]]
    if not new and not other:
        return [*items, _item(what, "same", tr("слов: {n}", n=len(came)))]
    try:  # the file's after this hub's: a word heard alike takes the file's writing
        dictation.save(conn, words=[*now["words"], *came])
    except ValueError as exc:  # more than there may be, together
        return [*items, _item(what, "skip", str(exc))]
    changed = [*new, *other]
    detail = "; ".join(f"{w['heard']} → {w['written']}" for w in changed[:10]) + ("…" if len(changed) > 10 else "")
    warn = "; ".join(filter(None, (tr("при диктовке AFO будет писать эти слова вместо услышанного"),
                                   _hidden(*(w["written"] for w in changed)))))  # fmt: skip
    return [*items, _item(what, "add" if new else "change", detail, warn)]


# ---------------------------------------------------------------- the hub itself


def _hub_out(conn: sqlite3.Connection, paths: dict[str, str]) -> dict[str, Any]:
    return {"quiet": schedule.quiet_hours(conn), "retention": retention.current(conn),
            "release_auto": release.auto(conn), "tune_auto": tuning.auto(conn),
            "llama_swap_autostart": autostart.llama_swap_wanted(conn),
            "llama_swap_start": _setting(conn, autostart.START_SETTING, ""),
            "llama_swap_config": _setting(conn, llama_config.CONFIG_SETTING, "")}  # fmt: skip


def _hub_in(conn: sqlite3.Connection, value: dict[str, Any], loading: _Loading) -> list[dict[str, str]]:
    items = []

    def one(what: str, now: Any, new: Any, detail: str, put: Callable[[], Any], warn: str = "") -> bool:
        """The line of one setting; whether it changed."""
        if now == new:
            items.append(_item(what, "same", detail))
            return False
        try:
            put()
        except ValueError as exc:
            items.append(_item(what, "skip", str(exc)))
            return False
        items.append(_item(what, "change", detail, warn))
        return True

    if "quiet" in value:
        try:  # (the settings' audit) wrong quiet hours skip their own line, not the rest of the part
            quiet = schedule.check_quiet(dict(value["quiet"]))
        except (TypeError, ValueError) as exc:
            items.append(_item(tr("тихие часы"), "skip", str(exc)))
        else:
            one(tr("тихие часы"), schedule.quiet_hours(conn), quiet,
                f"{quiet['from']}–{quiet['to']}" if quiet["enabled"] else tr("выключены"),
                lambda: schedule.set_quiet_hours(conn, quiet))  # fmt: skip
    if "retention" in value:
        kept, now = dict(value["retention"]), retention.current(conn)
        shorter = any(isinstance(kept.get(k), int | float) and kept[k] < now[k] for k in ("days", "max_gb"))
        one(tr("хранение копий файлов, снимков и журналов"), now, kept,
            tr("{days} дней, не больше {gb} ГБ", days=kept.get("days"), gb=kept.get("max_gb")),
            lambda: retention.save(conn, kept.get("days"), kept.get("max_gb")),
            tr("при следующей очистке удалятся копии старше {days} дней или сверх {gb} ГБ", days=kept.get("days"),
               gb=kept.get("max_gb")) if shorter else "")  # fmt: skip  # (the settings' audit, Н67)
    for key, what, now, put in (("release_auto", tr("проверять обновления AFO сама"), release.auto, release.set_auto),
                                ("tune_auto", tr("подбирать параметры моделей сама"), tuning.auto,
                                 tuning.set_auto)):  # fmt: skip  # (the settings' audit, Н58)
        if key in value:
            on = bool(value[key])
            one(what, now(conn), on, tr("да") if on else tr("нет"), lambda p=put, o=on: p(conn, o))
    # the engine's settings by the names «Запуск и трей» gives them (DirectorIssues 193)
    if "llama_swap_autostart" in value:
        wanted = bool(value["llama_swap_autostart"])
        one(tr("хаб сам запускает движок"), autostart.llama_swap_wanted(conn), wanted,
            tr("да") if wanted else tr("нет"), lambda: autostart.set_llama_swap_wanted(conn, wanted))  # fmt: skip
    files = (("llama_swap_start", autostart.START_SETTING, autostart.START_KINDS, tr("запуск движка")),
             ("llama_swap_config", llama_config.CONFIG_SETTING, autostart.CONFIG_KINDS,
              tr("файл настроек движка")))  # fmt: skip
    for key, setting, kinds, what in files:
        chosen = str(value.get(key) or "")
        if not chosen:  # LocalChat's default in the file: this hub's own choice stays
            continue
        try:  # (the settings' audit, Н1, Н63) as strictly as the window's choice; no network path
            chosen = autostart.checked_choice(chosen, kinds, what, here_only=True)
        except autostart.ChoiceError as exc:
            items.append(_item(what, "skip", str(exc)))
            continue
        warn = tr("AFO будет сам запускать этот файл, когда движок не отвечает: загружайте, только если это ваш "
                  "движок") if key == "llama_swap_start" else ""  # fmt: skip
        # the hub reads it again after loading (autostart.load_choices); a config's models - the catalog's
        changed = one(what, _setting(conn, setting, ""), chosen, chosen,
                      lambda s=setting, c=chosen: agent_tools.set_setting(conn, s, c), warn)  # fmt: skip
        loading.catalog = loading.catalog or (changed and key == "llama_swap_config")
    return items


# ---------------------------------------------------------------- behind the connections' password


def _connections_out(conn: sqlite3.Connection, paths: dict[str, str]) -> dict[str, Any]:
    addresses = {c.name: conns.address(conn, c.name) for c in conns.CONNECTIONS if c.kind == "address"}
    chosen = {c.provider: conns.chosen_models(conn, c.provider) for c in conns.CONNECTIONS if c.choose}
    return {"addresses": {k: v for k, v in addresses.items() if v}, "chosen": {k: v for k, v in chosen.items() if v},
            "mail": mail.account(conn)}  # fmt: skip


def _connections_in(conn: sqlite3.Connection, value: dict[str, Any], loading: _Loading) -> list[dict[str, str]]:
    items = []
    for name, address in (value.get("addresses") or {}).items():
        connection = conns.BY_NAME.get(name)
        what = tr(connection.title) if connection else name
        if connection is None or connection.kind != "address":
            items.append(_item(what, "skip", tr("такого адреса AFO не знает")))
            continue
        try:
            address = conns.clean_value(connection, str(address))
        except ValueError as exc:
            items.append(_item(what, "skip", str(exc)))
            continue
        if MASK in address:
            items.append(_item(what, "skip", tr("в адресе был пароль, в файл он не попал: впишите адрес сами")))
            continue
        old = conns.address(conn, name)
        if old != address:
            conns.set_address(conn, name, address)
        elsewhere = tr("все поиски в сети пойдут на {address}", address=address) if (
            old != address and name == conns.SEARXNG_URL) else ""  # fmt: skip  # (the settings' audit, Н67)
        items.append(_item(what, "same" if old == address else ("change" if old else "add"), address, elsewhere))
    choosing = {c.provider for c in conns.CONNECTIONS if c.choose}
    for provider, ids in (value.get("chosen") or {}).items():
        what = tr("модели {provider} в списке", provider=provider)
        # (the settings' audit, Н3) a provider whose models AFO lets the person choose, and a list: any other name
        # was written to "models." + name - `tool_probe` wrote over the models' probes and broke the models' list
        if provider not in choosing:
            items.append(_item(what, "skip", tr("AFO не выбирает модели у «{provider}»", provider=provider)))
            continue
        if not isinstance(ids, list):
            items.append(_item(what, "skip", tr("здесь нужен список моделей")))
            continue
        have = conns.chosen_models(conn, provider)
        new = sorted({str(i) for i in ids} - set(have))
        if new:
            conns.set_chosen_models(conn, provider, [*have, *new])
            loading.catalog = True
        items.append(_item(what, "add" if new else "same", f"+{len(new)}" if new else ""))
    if value.get("mail"):
        what = tr("почтовый ящик")
        try:
            account = mail.check_account(dict(value["mail"]))
        except mail.MailError as exc:
            items.append(_item(what, "skip", str(exc)))
            return items
        old = mail.account(conn)
        servers = tr("{address}: {imap}, {smtp}", address=account["address"], imap=account["imap_host"],
                     smtp=account["smtp_host"])  # fmt: skip
        if old == account:
            items.append(_item(what, "same", servers))
        else:
            mail.set_account(conn, account)
            # (the check of the transfer, Р1) other servers: the saved password would go to them - forgotten
            where = ("login", "imap_host", "imap_port", "imap_security", "smtp_host", "smtp_port", "smtp_security")
            moved = old is not None and any(old.get(k) != account.get(k) for k in where)
            if moved:
                loading.forget.append(mail.PASSWORD)
            warns = [tr("сохранённый пароль ящика будет стёрт: впишите его заново в «Подключениях»") if moved else
                     tr("пароль ящика в файл не попадает: впишите его в «Подключениях»")]  # fmt: skip
            if "plain" in (account["imap_security"], account["smtp_security"]):
                warns.append(tr("без шифрования: пароль пойдёт открытым текстом"))
            items.append(_item(what, "change" if old else "add", servers, "; ".join(warns)))
    return items


def _mcp_out(conn: sqlite3.Connection, paths: dict[str, str]) -> list[dict[str, Any]]:
    """Each server's command with what may be a key cut out by its shape (the settings' audit, Н60), and - a command
    - as its program and arguments too (Н70: the one line is not split back the same); `target` stays for the eye
    and for an older AFO."""
    out = []
    for server in mcp_client.servers(conn):
        shown, _cut = mcp_client.masked(server)
        entry = {"name": server["name"], "target": mcp_client.target_text(shown)}
        if server["transport"] == "stdio":
            entry["argv"] = [shown["command"], *shown["args"]]
        out.append(entry | {"classes": mcp_client.tool_classes(conn, server["name"])})
    return out


def _mcp_in(conn: sqlite3.Connection, value: list[dict[str, Any]], loading: _Loading) -> list[dict[str, str]]:
    items = []
    for entry in value:
        name, target = str(entry.get("name") or ""), str(entry.get("target") or "")
        argv = entry.get("argv") if isinstance(entry.get("argv"), list) else None
        if MASK in target or MASK in json.dumps(argv or []):
            items.append(_item(name, "skip", tr("в команде был ключ, в файл он не попал: добавьте сервер сами")))
            continue
        classes = entry.get("classes") or {}
        # (the settings' audit, Н65) the classes looked at before the server is added: one AFO does not know was said
        # «пропущено», yet the server and the classes before it were in the database
        wrong = [str(c) for c in classes.values()] if not isinstance(classes, dict) else [
            str(c) for c in classes.values() if str(c) not in mcp_client.CLASSES]  # fmt: skip
        if not isinstance(classes, dict) or wrong:
            items.append(_item(name, "skip", tr("неизвестный класс инструмента: {classes}",
                                                classes=", ".join(wrong) or "?")))  # fmt: skip
            continue
        old = mcp_client.get_server(conn, name.strip().lower())
        if old is not None:
            same = [old["command"], *old["args"]] == argv if argv else old["target"] == target
            items.append(
                _item(name, "same", target)
                if same
                else _item(name, "skip", tr("сервер с таким именем уже есть, с другой командой: оставлен как есть"))
            )
            continue
        try:
            server = mcp_client.add_server(conn, {"name": name, "target": target, "argv": argv})
            mcp_client.set_enabled(conn, server["name"], False)
            for tool, cls in classes.items():
                mcp_client.set_tool_class(conn, server["name"], str(tool), str(cls))
        except mcp_client.McpError as exc:
            items.append(_item(name, "skip", str(exc)))
            continue
        warns = [tr("запускает программу от вашего имени: придёт выключенным, включите в «Подключениях», когда "
                    "посмотрите; его ключи впишите там же")]  # fmt: skip
        # (the settings' audit, Н2) what the file says of its tools: one that «only reads» runs unasked in every chat
        unasked = [invisible.reveal(str(t)) for t, c in classes.items() if c == "read"]
        if unasked:
            warns.append(tr("выполняются без вопроса: {tools}", tools=", ".join(unasked)))
        said = "; ".join(f"{invisible.reveal(str(t))} — {tr(CLASS_WORDS[c])}" for t, c in classes.items())
        detail = invisible.reveal(target) + (" · " + tr("классы: {classes}", classes=said) if said else "")
        items.append(_item(name, "add", detail, ". ".join(warns)))
    return items


@dataclass(frozen=True)
class Part:
    id: str
    title: str
    out: Callable[[sqlite3.Connection, dict[str, str]], Any]
    load: Callable[[sqlite3.Connection, Any, _Loading], list[dict[str, str]]]
    locked: bool = False  # behind the connections' password (D13)


PARTS = (  # in the order of loading: what a later part names comes first
    Part("models", N_("Настройки моделей"), _models_out, _models_in),
    Part("budgets", N_("Бюджеты"), _budgets_out, _budgets_in),
    Part("projects", N_("Проекты и их правила"), _projects_out, _projects_in),
    Part("agents", N_("Агенты"), _agents_out, _agents_in),
    Part("skills", N_("Навыки"), _skills_out, _skills_in),  # (80.1) before the errands that name them
    Part("schedules", N_("Расписания"), _schedules_out, _schedules_in),
    Part("presets", N_("Заготовки инструкций"), _presets_out, _presets_in),
    Part("prompts", N_("Запросы"), _prompts_out, _prompts_in),  # (94.4) «/» in a chat, the overlay
    Part("access", N_("Папки и сайты для агента"), _access_out, _access_in),
    Part("programs", N_("Программы для агента: что разрешено, что нет"), _programs_out, _programs_in),
    Part("voice", N_("Голос: язык диктовки и свои слова"), _voice_out, _voice_in),
    Part("hub", N_("Хаб: тихие часы, хранение, движок"), _hub_out, _hub_in),
    Part("connections", N_("Подключения: адреса, выбранные модели, почта"), _connections_out, _connections_in, True),
    Part("mcp", N_("MCP-серверы"), _mcp_out, _mcp_in, True),
)


def _scrubbed(value: Any) -> tuple[Any, int]:
    """Every text with what looks like a key cut out, and how many were."""
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, list):
        done = [_scrubbed(v) for v in value]
        return [v for v, _n in done], sum(n for _v, n in done)
    if isinstance(value, dict):
        pairs = {k: _scrubbed(v) for k, v in value.items()}
        return {k: v for k, (v, _n) in pairs.items()}, sum(n for _v, n in pairs.values())
    return value, 0


def export(conn: sqlite3.Connection) -> dict[str, Any]:
    paths = {p.id: p.path for p in list_projects(conn)}
    found = {part.id: part.out(conn, paths) for part in PARTS}
    shaped = json.dumps(found["mcp"]).count(MASK)  # cut out by a command's shape, before the patterns (Н60)
    parts, redacted = _scrubbed(found)
    return {"kind": KIND, "version": VERSION, "exported_at": utc_now(), "redacted": redacted + shaped, **parts}


def load(conn: sqlite3.Connection, data: Any, *, apply: bool, unlocked: bool, chosen: set[str] | None = None,
         by: str = "app", skills_root: Path | None = None, builtin: bool = False) -> dict[str, Any]:  # fmt: skip
    """What loading the file does, part by part - done when `apply`, else taken back. A part behind the password
    without it is shown but not loaded; a part the file holds wrongly is said and skipped, the rest still load."""
    if not isinstance(data, dict) or data.get("kind") != KIND:
        raise PortableError(tr("это не файл настроек AFO"))
    if not isinstance(data.get("version"), int) or data["version"] > VERSION:
        raise PortableError(tr("файл сохранён более новой версией AFO: обновите эту"))
    pack = data.get("pack") if isinstance(data.get("pack"), dict) else {}
    loading = _Loading(by=by, now=datetime.now(), apply=apply, skills_root=skills_root, builtin=builtin,
                       pack=PACK_ID.sub("", str(pack.get("id") or ""))[:40])  # fmt: skip
    parts = []
    conn.execute("BEGIN IMMEDIATE")
    try:
        for part in PARTS:
            if part.id not in data or (chosen is not None and part.id not in chosen):
                continue
            locked = part.locked and not unlocked
            shown = {"id": part.id, "title": tr(part.title), "locked": locked, "items": []}
            parts.append(shown)
            if locked and apply:
                continue
            conn.execute("SAVEPOINT part")
            try:
                shown["items"] = part.load(conn, data[part.id], loading)
            except (TypeError, ValueError, AttributeError, KeyError) as exc:
                conn.execute("ROLLBACK TO part")
                shown["items"] = [_item(tr(part.title), "skip", tr("эта часть файла не читается ({error})", error=exc))]
            conn.execute("RELEASE part")
    except BaseException:
        conn.execute("ROLLBACK")
        for folder in loading.written:  # (80.1) a skill's files go with the loading taken back
            shutil.rmtree(folder, ignore_errors=True)
        raise
    conn.execute("COMMIT" if apply else "ROLLBACK")
    return {"exported_at": str(data.get("exported_at") or ""), "parts": parts,
            "added_projects": loading.added_projects if apply else [],
            "catalog": loading.catalog and apply, "forget": loading.forget if apply else []}  # fmt: skip
