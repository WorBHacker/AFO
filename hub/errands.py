"""(75.7) The built-in errands: ready goals a person adds with one press - each added turned off, its blanks (`{...}`)
to fill and what it needs said first (mail, a search engine, a folder, a project). Written here, not in a JSON file:
their titles and goals are translated as the window's other words are (the plan named hub/errands.json)."""

from __future__ import annotations

from typing import Any

from common.i18n import N_, tr

# id -> title, the goal with its blanks, what «done» is, the blanks, what it needs, how it starts
BUILTIN: tuple[dict[str, Any], ...] = (
    {"id": "downloads", "title": N_("Разобрать «Загрузки»"),
     "goal": N_("Разложи файлы папки {folder} по подпапкам по их виду: документы, картинки, архивы, установщики, "
                "прочее. Ничего не удаляй; одинаковые файлы перечисли в отчёте."),
     "done_when": N_("файлы разложены, в отчёте — что куда перенесено"), "params": (("folder", N_("папка")),),
     "needs": ("folder",),
     "trigger": {"kind": "time", "every": "day", "at": "18:00"}},
    {"id": "mail", "title": N_("Разобрать почту"),
     "goal": N_("Прочитай новые письма во «Входящих»: важные перечисли с одной строкой о каждом, рассылки — отдельным "
                "списком, на какие нужно ответить — отметь."),
     "done_when": N_("в отчёте три списка: важные, рассылки, ждут ответа"), "params": (), "needs": ("mail",),
     "trigger": {"kind": "time", "every": "weekdays", "days": [1, 2, 3, 4, 5], "at": "09:00"}},
    {"id": "morning", "title": N_("Утренняя сводка"),
     "goal": N_("Составь короткую утреннюю сводку: погода в городе {city} на сегодня, новые письма, три главные "
                "новости дня."),
     "done_when": N_("сводка не длиннее экрана"), "params": (("city", N_("город")),), "needs": ("web", "mail"),
     "trigger": {"kind": "time", "every": "day", "at": "08:00"}},
    {"id": "price", "title": N_("Следить за ценой"),
     "goal": N_("Найди в сети текущую цену «{item}». Если она ниже {threshold}, напиши это первой строкой отчёта и дай "
                "ссылку на магазин."),
     "done_when": N_("цена найдена и сравнена с порогом"),
     "params": (("item", N_("товар")), ("threshold", N_("порог цены"))), "needs": ("web",),
     "trigger": {"kind": "time", "every": "hours", "hours": 6}},
    {"id": "statement", "title": N_("Выписка в таблицу"),
     "goal": N_("Прочитай выписку из файла {file} и сделай из неё таблицу Excel: дата, сумма, описание, категория."),
     "done_when": N_("таблица Excel сделана, все строки выписки в ней"), "params": (("file", N_("файл выписки")),),
     "needs": (),
     "trigger": {"kind": "button"}},
    {"id": "project_week", "title": N_("Отчёт по проекту за неделю"),
     "goal": N_("Посмотри, что изменилось в проекте за неделю: коммиты, изменённые файлы. Напиши короткий отчёт "
                "в Word."),
     "done_when": N_("отчёт в Word сделан"), "params": (), "needs": ("project",),
     "trigger": {"kind": "time", "every": "weekdays", "days": [5], "at": "17:00"}},
    {"id": "news", "title": N_("Новости по теме"),
     "goal": N_("Найди свежие новости по теме «{topic}» за последние сутки: пять главных, у каждой — строка и ссылка."),
     "done_when": N_("пять новостей со ссылками"), "params": (("topic", N_("тема")),), "needs": ("web",),
     "trigger": {"kind": "time", "every": "day", "at": "08:30"}},
    {"id": "remind", "title": N_("Напомнить"),
     "goal": N_("Напомни мне: {what}"), "done_when": "", "params": (("what", N_("о чём напомнить")),), "needs": (),
     "trigger": {"kind": "time", "every": "day", "at": "10:00"}},
)  # fmt: skip
NEEDS = {"mail": N_("нужна почта"), "web": N_("нужен поиск в сети"), "folder": N_("нужна папка"),
         "project": N_("нужен проект")}  # fmt: skip


def get(errand_id: str) -> dict[str, Any] | None:
    return next((e for e in BUILTIN if e["id"] == errand_id), None)


def labels(errand_id: str | None) -> dict[str, str]:
    """A built-in errand's blanks: {its key in the goal: its name in the window's language}."""
    errand = get(errand_id or "")
    return {key: tr(label) for key, label in errand["params"]} if errand else {}


def shown(errand: dict[str, Any], missing: list[str], added: bool) -> dict[str, Any]:
    return {"id": errand["id"], "title": tr(errand["title"]), "goal": tr(errand["goal"]),
            "params": [{"id": key, "name": tr(label)} for key, label in errand["params"]],
            "trigger": errand["trigger"], "added": added, "missing": [tr(NEEDS[n]) for n in missing],
            "ready": not missing}  # fmt: skip


def missing_of(errand: dict[str, Any], *, mail: bool, web: bool, projects: bool) -> list[str]:
    """What it needs that is not here: mail and a search engine connected, a project. A folder is a blank of its own:
    the errand stays off till it is filled."""
    have = {"mail": mail, "web": web, "project": projects, "folder": True}
    return [need for need in errand["needs"] if not have[need]]
