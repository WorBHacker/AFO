"""Which model for this chat or task (stage 6.2, D11), and a task's cost before it runs (D12)."""

import json

import pytest

from hub import advisor, agents, model_settings, store
from hub.db import Database, migrate
from hub.gateway.base import Model

OPUS = Model("cloud/claude-opus-5-5", "cloud", "claude-opus-5-5", "Claude Opus 5.5", "cloud", {},
             {"input": 4.0, "output": 20.0})  # fmt: skip
HAIKU = Model("cloud/claude-haiku-5-5", "cloud", "claude-haiku-5-5", "Claude Haiku 5.5", "cloud", {},
              {"input": 0.1, "output": 0.5})  # fmt: skip
CODER = Model("local/coder", "local", "coder", "Coder", "local", {}, {})
BIG = Model("local/big", "local", "big", "Big", "local", {}, {})
CLAUDE_CODE = Model("claude-code/default", "claude-code", "default", "Claude Code", "cloud", {"subscription": True}, {})


@pytest.fixture
def db(tmp_path):
    database = Database(tmp_path / "hub.db")
    database.call(migrate)

    def fill(conn):
        for model in (OPUS, HAIKU, CODER, BIG, CLAUDE_CODE):
            store.upsert_model(conn, model)
        for _ in range(4):
            conn.execute("INSERT INTO usage (model_id, output_tokens, cost_usd, meta) VALUES ('local/coder', 50, 0, ?)",
                         (json.dumps({"stats": {"tok_s": 110}}),))  # fmt: skip
        conn.execute("INSERT INTO projects (id, name, path, cloud_ok) VALUES ('p1', 'secret', 'x', 0),"
                     " ('p2', 'open', 'y', 1)")  # fmt: skip
        conn.execute(
            "INSERT INTO conversations (id, kind) VALUES ('local', 'chat'), ('open', 'chat'), ('bare', 'chat')"
        )
        store.set_conversation_projects(conn, "local", ["p1"])
        store.set_conversation_projects(conn, "open", ["p2"])

    database.call(fill)
    yield database
    database.close()


def ranked(db, **kwargs):
    advice = db.call(lambda c: advisor.advise(c, **kwargs))
    return advice, {o["model_id"]: o for o in advice["options"]}


def test_what_rules_a_model_out_is_said(db):
    advice, by_id = ranked(db, conversation_id="local", loaded={"coder"})
    assert by_id["cloud/claude-opus-5-5"]["blocked"] == "«secret» — только для локальных моделей (D10)"
    assert advice["recommended"] in ("local/coder", "local/big")
    assert [o["blocked"] is not None for o in advice["options"]][-1] is True  # the blocked ones last
    _advice, bare = ranked(db, conversation_id="bare")
    assert bare["claude-code/default"]["blocked"] is None  # no project: a folder of the chat's own (2026-10-28)
    _advice, opened = ranked(db, conversation_id="open")
    assert opened["claude-code/default"]["blocked"] is None
    assert "платит подписка Claude Code" in opened["claude-code/default"]["reasons"]


def test_priorities_and_what_the_hub_saw(db):
    _advice, by_id = ranked(db, loaded={"coder"})
    coder = by_id["local/coder"]
    assert coder["reasons"][:2] == ["уже в видеопамяти", "110 т/с здесь"] and "бесплатно" in coder["reasons"]
    assert by_id["local/big"]["reasons"][0].startswith("загрузится в видеопамять")
    assert by_id["cloud/claude-opus-5-5"]["estimate_usd"] == round((4000 * 4 + 600 * 20) / 1e6, 6)
    cheap, _ = ranked(db, priority="price", loaded={"coder"})
    best, _ = ranked(db, priority="quality", loaded={"coder"})
    assert cheap["recommended"] == "local/coder"
    assert best["recommended"] in ("cloud/claude-opus-5-5", "claude-code/default")
    assert ranked(db, priority="nonsense")[0]["priority"] == "balanced"


def test_a_used_up_budget(db):
    def budget(conn, action):
        conn.execute("DELETE FROM budgets")
        conn.execute("INSERT INTO budgets (scope, scope_ref, period, hard_usd, hard_action) VALUES "
                     "('total', '', 'month', 0.0001, ?)", (action,))  # fmt: skip
        conn.execute("INSERT INTO usage (model_id, cost_usd) VALUES ('cloud/claude-haiku-5-5', 1.0)")

    db.call(lambda c: budget(c, "block"))
    _advice, by_id = ranked(db)
    assert by_id["cloud/claude-haiku-5-5"]["blocked"] == "бюджет исчерпан"
    db.call(lambda c: budget(c, "ask"))
    _advice, by_id = ranked(db)
    assert by_id["cloud/claude-haiku-5-5"]["blocked"] is None
    assert "бюджет исчерпан — только с подтверждением" in by_id["cloud/claude-haiku-5-5"]["reasons"]


def test_a_model_marked_as_writing_russian_with_errors_is_not_advised(db):
    """25.5 (§5.4: the local «coder» writes Russian with errors, mixing alphabets - accepted, it is the model's): the
    user marks such a model in its settings, and the advice puts it after every unmarked one and does not recommend
    it while another may answer - saying why; it is never hidden, and it is still advised when nothing else is."""
    advice, _ = ranked(db, priority="price", loaded={"coder"})
    assert advice["recommended"] == "local/coder"  # free and in video memory: the cheapest
    db.call(lambda c: model_settings.save(c, "local/coder", model_settings.check({"weak_russian": True}), by="app"))
    assert db.call(lambda c: store.get_model(c, "local/coder"))["weak_russian"] is True
    advice, after = ranked(db, priority="price", loaded={"coder"})
    free = [o["model_id"] for o in advice["options"] if o["blocked"] is None]
    assert advice["recommended"] != "local/coder" and free[-1] == "local/coder"
    assert "пишет по-русски с ошибками" in after["local/coder"]["reasons"] and after["local/coder"]["blocked"] is None
    advice, _ = ranked(db, conversation_id="local", loaded={"coder"})  # only the local ones may see this chat
    assert advice["recommended"] == "local/big"
    db.call(lambda c: model_settings.save(c, "local/big", model_settings.check({"weak_russian": True}), by="app"))
    assert ranked(db, conversation_id="local", loaded={"coder"})[0]["recommended"] in ("local/coder", "local/big")
    with pytest.raises(model_settings.SettingsError):
        model_settings.check({"weak_russian": "да"})
    assert model_settings.check({"weak_russian": False}) == {}  # not marked is no mark


def test_a_tasks_cost_before_it_runs(db):
    def make(conn):
        profile = agents.save_profile(conn, {"name": "a", "model_id": "cloud/claude-haiku-5-5"})
        first = advisor.run_estimate(conn, profile)
        conn.execute("INSERT INTO conversations (id, kind) VALUES ('r1', 'agent_run')")
        conn.execute(
            "INSERT INTO agent_runs (conversation_id, profile_id, profile_name, model_id, max_steps, max_minutes, task,"
            " status, steps, cost_usd) VALUES ('r1', ?, 'a', 'cloud/claude-haiku-5-5', 30, 30, 't', 'done', 3, 0.02)",
            (profile["id"],),
        )
        return first, advisor.run_estimate(conn, profile)

    before, after = db.call(make)
    assert before["basis"].startswith("≈ 6 шагов") and before["estimate_usd"] == round(6 * 0.0007, 6)
    assert after == {"estimate_usd": 0.02, "basis": "по 1 прошлым задачам этого агента"}


def test_a_macs_menu_says_its_models_are_in_its_one_memory(db):
    """М3 (the Mac's shots, 2026-12-09): the model menu said «уже в видеопамяти» and «загрузится в видеопамять» on a
    Mac, the section under it «загружена в память». A Mac's chip (`unified`, M2.2) has no video memory of its own: its
    models are in its one memory. A card of its own memory - as it was."""
    _advice, mac = ranked(db, loaded={"coder"}, unified=True)
    assert mac["local/coder"]["reasons"][0] == "уже в памяти"
    assert mac["local/big"]["reasons"][0] == "загрузится в память (до пары минут)"
    assert not [r for o in mac.values() for r in o["reasons"] if "видео" in r]
    _advice, card = ranked(db, loaded={"coder"})
    assert (card["local/coder"]["reasons"][0], card["local/big"]["reasons"][0]) == (
        "уже в видеопамяти", "загрузится в видеопамять (до пары минут)")  # fmt: skip


class Local:
    """A provider with one local model, which llama-swap has not loaded."""

    name = "local"

    async def list_models(self):
        return [CODER]

    def accepts(self, model_ref):
        return frozenset()

    async def stream_chat(self, model_ref, messages, effort, cancel, tools=None, params=None):
        yield  # pragma: no cover - never asked


def test_the_hubs_advice_speaks_of_the_memory_its_machine_has():
    """М3: the hub's /v1/advice says the words of the machine it looked at - on this Mac its chip (Metal, IOKit: a real
    look, M2.1) and a model in its one memory; on a computer with a card of its own memory - video memory."""
    from starlette.testclient import TestClient

    from common.paths import data_paths
    from hub.server import create_app
    from hub.settings import HubSettings

    app = create_app(HubSettings(paths=data_paths(), llama_swap_url="http://127.0.0.1:9", status_interval_s=0,
                                 process_interval_s=0))  # fmt: skip
    with TestClient(app, base_url="http://127.0.0.1:8765") as hub:
        hub.headers["Authorization"] = "Bearer " + (data_paths().tokens / "app.token").read_text(encoding="utf-8")
        app.state.gateway.register(Local())
        hub.portal.call(app.state.gateway.sync_catalog)
        gpu = hub.get("/v1/status").json()["gpu"] or {}  # the hub looks at the machine
        advice = hub.get("/v1/advice").json()
    coder = next(o for o in advice["options"] if o["model_id"] == "local/coder")
    if gpu.get("unified"):  # this Mac's chip
        assert coder["reasons"][0] == "загрузится в память (до пары минут)"
    else:
        assert coder["reasons"][0] == "загрузится в видеопамять (до пары минут)"
