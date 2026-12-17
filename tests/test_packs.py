"""Stage 80: packs of settings - skills, errands and instruction presets as parts of the settings file (80.1), a pack
with its name, version and needs - a newer version changes its own errand, the other computer is told what it lacks
(80.2), the preview says what would be installed and run, and nothing is on after (80.3), AFO's three packs pass
without warnings or secrets (80.4). Two real hubs, each with its own data folder."""

from __future__ import annotations

import json

import pytest

from hub import packs, portable
from hub import skills as sk
from tests.test_portable import hubs  # noqa: F401 - two real hubs
from tests.test_tools import hub  # noqa: F401 - one real hub, for the window
from tests.test_ui import qapp  # noqa: F401 - offscreen: the window's test does not show on the user's screen

KEY = "sk-ant-api03-" + "z" * 40


def skill_folder(tmp_path):
    place = tmp_path / "report-skill"
    place.mkdir()
    head = "---\nname: отчёт-по-продажам\ndescription: Отчёт по продажам за неделю из таблицы выгрузки\n---\n"
    (place / "SKILL.md").write_text(f"{head}Собери отчёт. Ключ {KEY} не нужен.\n", encoding="utf-8")
    (place / "make.py").write_text("print('hi')\n", encoding="utf-8")
    return place


def errand(hub, title="Сводка по продажам", goal="Сделай сводку по продажам за неделю"):  # noqa: F811
    made = hub.post("/v1/schedules", json={"title": title, "goal": {"goal": goal, "done_when": "сводка сделана"},
                                           "trigger": {"kind": "button"}, "enabled": False})  # fmt: skip
    assert made.status_code in (200, 201), made.text
    return made.json()


def test_a_skill_with_its_files_an_errand_and_a_preset_go_in_a_settings_file(hubs, tmp_path):  # noqa: F811
    """80.1 between two hubs: a folder's skill with its files, an errand that uses it (it arrives off), a named
    instruction preset - no secret in the file; on the other hub the skill's files are on its disk."""
    first, second = hubs
    installed = first.post("/v1/skills/install", json={"path": str(skill_folder(tmp_path))}).json()
    first.post("/v1/schedules", json={"title": "Продажи", "goal": {"goal": "Отчёт по продажам"}, "skill_id":
                                      installed["id"], "trigger": {"kind": "button"}, "enabled": False})  # fmt: skip
    first.put("/v1/settings/presets", json={"presets": [{"name": "Деловое письмо", "text": "Пиши вежливо и коротко."}]})
    data = first.get("/v1/settings/export").json()
    assert KEY not in json.dumps(data, ensure_ascii=False) and data["redacted"] >= 1
    skill = next(s for s in data["skills"] if s["name"] == "отчёт-по-продажам")
    assert set(skill["files"]) == {"SKILL.md", "make.py"}
    assert next(e for e in data["schedules"] if e["title"] == "Продажи")["skill"] == "отчёт-по-продажам"
    seen = second.post("/v1/settings/import/preview", json={"data": data}).json()
    shown = {p["id"]: p for p in seen["parts"]}
    item = next(i for i in shown["skills"]["items"] if i["what"] == "отчёт-по-продажам")
    assert item["action"] == "add" and "make.py" in item["warn"]  # its script said before anything is written
    assert not list((second.app.state.skills_root).glob("*")) if second.app.state.skills_root.exists() else True
    loaded = second.post("/v1/settings/import", json={"data": data}).json()
    assert {p["id"] for p in loaded["parts"]} >= {"skills", "schedules", "presets"}
    there = second.app.state.db.call(lambda c: sk.skills(c))
    folder_skill = next(s for s in there if s["name"] == "отчёт-по-продажам")
    assert (sk.Path(folder_skill["folder"]) / "make.py").is_file()
    assert KEY not in (sk.Path(folder_skill["folder"]) / "SKILL.md").read_text(encoding="utf-8")
    sales = next(s for s in second.get("/v1/schedules").json()["schedules"] if s["title"] == "Продажи")
    assert not sales["enabled"] and sales["skill_id"] == folder_skill["id"]
    assert second.get("/v1/settings/presets").json()["presets"] == [{"name": "Деловое письмо",
                                                                     "text": "Пиши вежливо и коротко."}]  # fmt: skip


def test_a_newer_pack_changes_its_own_errand_and_says_what_the_other_computer_lacks(hubs):  # noqa: F811
    """80.2 + 80.3: a pack of an errand needing mail; on the other hub the preview names the missing connection and
    warns of a pack from someone else's hands; loaded - off; the pack's version 2 changes that errand, never adds a
    second; the skill from it is «чужой» and off."""
    first, second = hubs
    made = errand(first)
    plan = first.app.state.db.call(lambda c: c.execute(
        "INSERT INTO skills (name, goal, steps, tools, description) VALUES ('План сводки', 'сводка', ?, '[]',"
        " 'Сводка по продажам')", (json.dumps([{"title": "Собрать цифры"}]),)).lastrowid)  # fmt: skip
    body = {"name": "Продажи", "version": "1.0", "schedules": [made["id"]], "skills": [plan],
            "connectors": ["mail"]}  # fmt: skip
    pack = first.post("/v1/settings/pack", json=body).json()
    assert pack["pack"]["id"] == "prodaji" and pack["pack"]["needs"]["connectors"] == ["mail"]
    seen = second.post("/v1/settings/import/preview", json={"data": pack}).json()
    assert seen["pack"]["missing"]["connectors"] == ["Почта"] and seen["pack"]["foreign"]
    second.post("/v1/settings/import", json={"data": pack})
    rows = [s for s in second.get("/v1/schedules").json()["schedules"] if s["title"] == "Сводка по продажам"]
    assert len(rows) == 1 and not rows[0]["enabled"]
    skill = second.app.state.db.call(lambda c: c.execute("SELECT origin, enabled, pack FROM skills WHERE name ="
                                                         " 'План сводки'").fetchone())  # fmt: skip
    assert (skill["origin"], skill["enabled"], skill["pack"]) == ("outside", 0, "prodaji:План сводки")

    first.put(f"/v1/schedules/{made['id']}", json={"goal": {"goal": "Сделай сводку по продажам за месяц",
                                                            "done_when": "сводка сделана"}})  # fmt: skip
    newer = first.post("/v1/settings/pack", json={**body, "version": "2.0"}).json()
    again = second.post("/v1/settings/import", json={"data": newer}).json()
    changed = next(i for p in again["parts"] if p["id"] == "schedules" for i in p["items"])
    assert changed["action"] == "change"
    rows = [s for s in second.get("/v1/schedules").json()["schedules"] if s["title"] == "Сводка по продажам"]
    assert len(rows) == 1 and rows[0]["goal"]["goal"].endswith("за месяц")


def test_afos_own_packs_pass_the_preview_without_warnings_or_secrets(hubs):  # noqa: F811
    """80.4: «Разработчик», «Ролики», «Документы» - each loads in the preview with no warning and no secret; a pack is
    read from AFO's own folder, whatever the window sends; installed, its errands are off."""
    first, _second = hubs
    found = {p["id"]: p for p in first.get("/v1/settings/packs").json()["packs"]}
    assert set(found) == {"afo-developer", "afo-videos", "afo-documents"}
    assert [found[i]["name"] for i in ("afo-developer", "afo-videos", "afo-documents")] == [
        "Разработчик", "Ролики", "Документы"]  # fmt: skip
    for pack_id in found:
        data = packs.builtin_data(pack_id)
        assert portable._scrubbed(data)[1] == 0  # nothing like a key in it
        seen = first.post("/v1/settings/import/preview", json={"builtin": pack_id}).json()
        warns = [i["warn"] for p in seen["parts"] for i in p["items"] if i["warn"]]
        assert warns == [] and seen["pack"]["builtin"] and not seen["pack"]["foreign"], (pack_id, warns)
        assert all(i["action"] in ("add", "same") for p in seen["parts"] for i in p["items"])
    first.post("/v1/settings/import", json={"builtin": "afo-documents", "data": {"kind": "forged"}})
    titles = {s["title"]: s for s in first.get("/v1/schedules").json()["schedules"]}
    assert {"Выписка в таблицу", "Разобрать почту"} <= set(titles) and not titles["Разобрать почту"]["enabled"]
    assert first.post("/v1/settings/import/preview", json={"builtin": "nothing"}).status_code == 404


@pytest.mark.filterwarnings("ignore:You should not use the .timeout. argument")  # the window's client
def test_the_packs_in_the_window_and_an_instruction_preset(hub, qapp):  # noqa: F811
    """80.3-80.4 on the real hub, the window offscreen: «Перенос» lists AFO's own packs; «Посмотреть…» shows the
    pack's head and what it would add; «Загрузить» installs it - its errands off; a chat's instructions kept as a
    preset."""
    from tests.test_together import window_on
    from tests.test_ui import wait_until

    with window_on(hub, qapp) as quick:
        app = quick.controller
        transfer = app.transfer_view
        transfer.loadPacks()
        wait_until(lambda: len(transfer.packs) == 3)
        assert transfer.openPack("afo-documents")
        wait_until(lambda: bool(transfer.pack) and not transfer.busy)
        assert transfer.pack["name"] == "Документы" and transfer.pack["builtin"] and not transfer.pack["foreign"]
        assert {p["id"] for p in transfer.parts} >= {"skills", "schedules", "presets"}
        transfer.apply()
        wait_until(lambda: any(s["title"] == "Разобрать почту" for s in hub.get("/v1/schedules").json()["schedules"]))
        assert not next(s for s in hub.get("/v1/schedules").json()["schedules"] if s["title"] == "Разобрать почту")[
            "enabled"]  # fmt: skip

        conv = hub.post("/v1/conversations", json={}).json()["id"]
        app.setMode("chats")
        app.openChat(conv)
        pane = app.pane
        wait_until(lambda: pane.current == conv)
        pane.loadContext()
        wait_until(lambda: any(p["name"] == "Деловое письмо" for p in pane.instructionPresets))  # the pack's own
        pane.savePreset("Отвечай только списком из трёх пунктов")
        wait_until(lambda: any(p["name"] == "Отвечай только списком из трёх" for p in pane.instructionPresets))
        assert any(p["name"] == "Отвечай только списком из трёх" for p in hub.get("/v1/settings/presets").json()[
            "presets"])  # fmt: skip
        assert quick.warnings == []
