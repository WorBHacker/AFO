import os
import sqlite3
import subprocess
import sys
import time

import pytest
from fastapi.testclient import TestClient

from common.paths import data_paths
from hub.db import Database, available_migrations, current_version, migrate

# hub.db re-exports the function `migrate`, which hides the submodule of the same name
migrate_module = sys.modules["hub.db.migrate"]


@pytest.fixture
def db():
    database = Database(data_paths().ensure().db)
    yield database
    database.close()


def test_fresh_database_gets_every_migration(db):
    versions = [version for version, _name, _sql in available_migrations()]
    assert db.call(migrate) == versions and len(versions) == len(set(versions))
    assert db.call(current_version) == versions[-1]
    tables = {
        r[0] for r in db.call(lambda c: c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall())
    }
    assert {"clients", "settings", "models", "conversations", "messages", "usage", "events"} <= tables
    assert "run_notices" in tables  # 073 (A8): what a task is to hear, kept through a restart
    assert "answer_drafts" in tables  # 076 (П4): what an answer has written, kept as it comes


def test_second_run_applies_nothing(db):
    db.call(migrate)
    assert db.call(migrate) == []


def test_wal_and_foreign_keys_are_on(db):
    assert db.call(lambda c: c.execute("PRAGMA journal_mode").fetchone()[0]) == "wal"
    assert db.call(lambda c: c.execute("PRAGMA foreign_keys").fetchone()[0]) == 1


def _conversation_with_message(conn):
    conn.execute("INSERT INTO conversations (id, kind) VALUES ('c1', 'chat')")
    conn.execute("INSERT INTO messages (conversation_id, seq, role, content) VALUES ('c1', 1, 'user', '[]')")
    conn.execute("INSERT INTO usage (conversation_id, message_id, model_id) VALUES ('c1', 1, 'llama-swap/coder')")


def test_messages_cannot_be_edited(db):
    db.call(migrate)
    db.call(_conversation_with_message)
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        db.call(lambda c: c.execute("UPDATE messages SET content = '[\"changed\"]'"))


def test_deleting_a_conversation_keeps_its_usage(db):
    db.call(migrate)
    db.call(_conversation_with_message)
    db.call(lambda c: c.execute("DELETE FROM conversations WHERE id = 'c1'"))
    assert db.call(lambda c: c.execute("SELECT COUNT(*) FROM messages").fetchone()[0]) == 0
    row = db.call(lambda c: c.execute("SELECT conversation_id, message_id, model_id FROM usage").fetchone())
    assert tuple(row) == (None, None, "llama-swap/coder")


def test_a_chat_is_read_and_deleted_without_reading_all_the_usage(db):
    """Ч48 (the «Чаты» audit of 2026-12-14): `usage` keeps a row for each request forever and had no index by chat or
    message: deleting a chat read all of it once for each message, the database's only lock held, and each opening of
    a chat read it twice. Counted in the steps of SQLite's own machine, not in seconds."""
    from hub import store

    def check(conn):
        old, mine = (store.create_conversation(conn, title="t") for _ in range(2))
        other = store.add_message(conn, old, "assistant", [{"type": "text", "text": "?"}]).id
        row = "INSERT INTO usage (conversation_id, message_id, model_id, input_tokens) VALUES (?, ?, 'm', 5)"
        conn.executemany(row, [(old, other)] * 20_000)
        for _ in range(50):
            conn.execute(row, (mine, store.add_message(conn, mine, "assistant", [{"type": "text", "text": "!"}]).id))
        steps = []
        conn.set_progress_handler(lambda: steps.append(1), 1000)  # called at every thousand of its steps
        try:
            assert len(store.usage_by_message(conn, mine)) == 50 and store.context_fill(conn, mine)["used"] == 5
            reading = len(steps)
            assert store.delete_conversation(conn, mine)
            deleting = len(steps) - reading
        finally:
            conn.set_progress_handler(None, 0)
        assert reading < 10 and deleting < 50, (reading, deleting)  # thousands; on the old code: hundreds, thousands
        left = conn.execute("SELECT COUNT(*) FROM usage WHERE message_id IS NULL AND conversation_id IS NULL")
        assert left.fetchone()[0] == 50  # what was spent stays counted

    db.call(migrate)
    db.call(check)


def test_a_database_that_had_a_later_number_first_gets_the_earlier_ones(db, monkeypatch):
    """Found with Ч48: two branches number their migrations at the same time, and a database a trial copy had brought to
    the later number never got the earlier ones - «past the last one» was all that was asked."""
    real = available_migrations()
    early, late = (900, "early", "CREATE TABLE early (x);"), (901, "late", "CREATE TABLE late (x);")
    monkeypatch.setattr(migrate_module, "available_migrations", lambda: [*real, late])
    assert db.call(migrate)[-1] == 901
    monkeypatch.setattr(migrate_module, "available_migrations", lambda: [*real, early, late])
    assert db.call(migrate) == [900] and db.call(migrate) == []
    assert db.call(lambda c: c.execute("SELECT COUNT(*) FROM early").fetchone()[0]) == 0


def test_events_cannot_be_edited(db):
    db.call(migrate)
    db.call(lambda c: c.execute("INSERT INTO events (type) VALUES ('test')"))
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        db.call(lambda c: c.execute("UPDATE events SET type = 'other'"))


def test_failed_migration_is_rolled_back(db, monkeypatch):
    real = available_migrations()
    broken = (real[-1][0] + 1, "broken", "CREATE TABLE half_done (x INTEGER);\nTHIS IS NOT SQL;")
    monkeypatch.setattr(migrate_module, "available_migrations", lambda: [*real, broken])
    with pytest.raises(sqlite3.Error):
        db.call(migrate)
    assert db.call(current_version) == real[-1][0]
    assert db.call(lambda c: c.execute("SELECT name FROM sqlite_master WHERE name = 'half_done'").fetchone()) is None


def _command(*args: str) -> subprocess.CompletedProcess:
    """`python -m hub …` as the person runs it, on the test's own data folder (the environment is inherited)."""
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    return subprocess.run([sys.executable, "-m", "hub", *args], capture_output=True, text=True, encoding="utf-8",
                          env=env, timeout=120)  # fmt: skip


def test_a_database_not_this_programs_is_refused_in_words(db, monkeypatch):
    """The audit of internal errors, ВО110: a database a newer AFO had brought up was used by an older one silently -
    old code on a new schema - and a command of a newer checkout (`token`, `telegram`, `connections reset`) brought
    up whatever database it found, the installed AFO's too, while that older hub ran on it; migrations were matched
    by their numbers alone, so a database brought up by another build (this branch's 070 and portion 11's 070) lost
    the other's quietly. Now the hub and the commands refuse such a database in words that name the way back, the
    window says it at once instead of «хаб не запустился за 30 с», and a command leaves an older database to the
    hub, which keeps a copy first."""
    from hub import locate
    from hub.server import create_app
    from hub.settings import LLAMA_SWAP_URL_ENV, HubSettings

    monkeypatch.setenv(LLAMA_SWAP_URL_ENV, "http://127.0.0.1:9")  # nothing of the person's llama-swap is asked
    db.call(migrate)
    top = available_migrations()[-1][0]
    db.call(lambda c: c.execute("INSERT INTO schema_migrations (version, name) VALUES (?, 'from_a_newer_afo')",
                                (top + 1,)))  # fmt: skip
    done = _command("token", "list")
    assert done.returncode == 2 and "новее" in done.stderr, (done.returncode, done.stdout, done.stderr)  # old: 0
    assert "python -m hub db restore" in done.stderr
    with pytest.raises(migrate_module.SchemaMismatch, match="новее"), TestClient(create_app(HubSettings.from_env())):
        pass  # the hub does not start on it (the old code served)
    paths = data_paths()
    assert "новее" in paths.refused.read_text(encoding="utf-8")
    paths.refused.unlink()
    began = time.monotonic()
    with pytest.raises(locate.HubUnavailable, match="новее"):  # the window: the reason, not 30 s and «hub.log»
        locate.running_hub(paths, timeout=60)
    assert time.monotonic() - began < 30

    db.call(lambda c: c.execute("DELETE FROM schema_migrations WHERE version = ?", (top + 1,)))
    db.call(lambda c: c.execute("UPDATE schema_migrations SET name = 'another_builds' WHERE version = ?", (top,)))
    done = _command("token", "list")  # another build's migration of the same number
    assert done.returncode == 2 and "another_builds" in done.stderr, (done.returncode, done.stderr)  # old: 0

    every = available_migrations()
    older = Database(paths.root / "older.db")
    try:
        monkeypatch.setattr(migrate_module, "available_migrations", lambda: every[:-1])
        older.call(migrate)
    finally:
        older.close()
        monkeypatch.setattr(migrate_module, "available_migrations", lambda: every)
    db.close()
    paths.db.unlink()
    for suffix in ("-wal", "-shm"):
        paths.db.with_name(paths.db.name + suffix).unlink(missing_ok=True)
    (paths.root / "older.db").rename(paths.db)
    done = _command("token", "list")  # an older database: the hub brings it up, with a copy, not a command
    assert done.returncode == 2 and "старше" in done.stderr, (done.returncode, done.stderr)  # old: 0, brought up
    reopened = Database(paths.db)
    try:
        assert reopened.call(current_version) == every[-2][0]
    finally:
        reopened.close()
    paths.db.unlink()
    assert _command("token", "list").returncode == 0  # a new database is made by the command as before


def test_transaction_rolls_back_on_error(db):
    db.call(migrate)
    with pytest.raises(RuntimeError), db.transaction() as conn:
        conn.execute("INSERT INTO settings (key, value) VALUES ('a', '1')")
        raise RuntimeError("stop")
    assert db.call(lambda c: c.execute("SELECT COUNT(*) FROM settings").fetchone()[0]) == 0


def test_the_data_folder_and_the_programs_own(tmp_path, monkeypatch):
    """10.3: LOCALCHAT_DATA_DIR; a checkout that keeps its data in <project>/data keeps it; else the program's folder -
    AFO (10.4b); a folder under the old name that already holds data stays where it is."""
    from common import paths

    monkeypatch.delenv(paths.DATA_DIR_ENV)
    monkeypatch.setattr(paths, "PROJECT_ROOT", tmp_path / "checkout")
    monkeypatch.setenv(paths.HOME_ENV, str(tmp_path / "home"))
    assert paths.data_paths().root == tmp_path / "home" / "data"
    assert paths.engines_home() == tmp_path / "home" / "engines"
    (tmp_path / "checkout" / "data").mkdir(parents=True)
    assert paths.data_paths().root == tmp_path / "checkout" / "data"
    monkeypatch.delenv(paths.HOME_ENV)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    if paths.os.name == "nt":
        assert paths.app_home() == tmp_path / "appdata" / "AFO"
        (tmp_path / "appdata" / "LocalChat" / "cache").mkdir(parents=True)  # Qt's cache only: no data there
        assert paths.app_home() == tmp_path / "appdata" / "AFO"
        (tmp_path / "appdata" / "LocalChat" / "data").mkdir()  # data under the old name: llama-swap's config and the
        assert paths.app_home() == tmp_path / "appdata" / "LocalChat"  # database point into it, so it stays
        (tmp_path / "appdata" / "AFO" / "data").mkdir(parents=True)
        assert paths.app_home() == tmp_path / "appdata" / "AFO"


def test_models_go_into_localchats_own_model_folder(tmp_path, monkeypatch):
    """2026-10-28 (the user's word): the installer's default place is the `model` folder in LocalChat's own folder;
    LOCALCHAT_MODELS_DIR overrides it; a program folder one may not write to gives LocalChat's app folder - a folder
    that is not there takes no file either (one whose rights refuse it, as under Program Files, is
    tests/test_paths.py: this test put a stand-in in `os.access`'s place, and so did not see that `os.access` says
    «yes» of every folder on Windows)."""
    from common import paths

    monkeypatch.delenv(paths.MODELS_ENV)
    monkeypatch.setattr(paths, "PROJECT_ROOT", tmp_path / "checkout")
    (tmp_path / "checkout").mkdir()
    monkeypatch.setenv(paths.HOME_ENV, str(tmp_path / "home"))
    mac = sys.platform == "darwin"  # a Mac's models are never in the program (tests/test_paths.py, M1.4)
    assert paths.models_home() == tmp_path / ("home" if mac else "checkout") / "model"
    monkeypatch.setattr(paths, "PROJECT_ROOT", tmp_path / "gone")
    assert paths.models_home() == tmp_path / "home" / "model"
    monkeypatch.setenv(paths.MODELS_ENV, str(tmp_path / "mine"))
    assert paths.models_home() == tmp_path / "mine"


def test_a_goals_checks_stay_as_they_were_after_the_migration_for_accepted_tests(tmp_path, monkeypatch):
    """Migration 069 on a database from before it (Правило 3): it rebuilds `goal_checks` for the new route - the
    checks a goal has stay as they were, in their order, with their numbers and fingerprints, and the next one gets
    the next number; the route «tests_accepted» is taken, an unknown one refused as before; what the goal accepted is
    empty - its tests are counted from its start."""
    from hub import goals

    every = available_migrations()
    monkeypatch.setattr(migrate_module, "available_migrations", lambda: [m for m in every if m[0] < 69])
    database = Database(tmp_path / "hub.db")
    try:
        database.call(migrate)
        assert "tests_tree" not in {r["name"] for r in database.call(
            lambda c: c.execute("PRAGMA table_info(goal_baselines)").fetchall())}  # fmt: skip
        limits = {"max_turns": 5, "max_tokens": 1000, "max_minutes": 5, "soft_ratio": 0.9}
        contract = {"objective": "Тесты проходят", "constraints": [], "criteria": [], "model_id": "m/1",
                    "effort": "medium", **limits}  # fmt: skip

        def before(conn):
            conn.execute("INSERT INTO conversations (id, kind) VALUES ('c1', 'chat')")
            goal_id = goals.create_goal(conn, "c1", contract, by="app")
            conn.execute("INSERT INTO goal_baselines (goal_id, project_id, tree) VALUES (?, 'p1', 'abc')", (goal_id,))
            for turn, route, verdict, mark in ((1, "continue", "REGRESSED", "f1"), (2, "blocked", "REGRESSED", "f2")):
                conn.execute("INSERT INTO goal_checks (goal_id, turn, route, verdict, results, missing, detail,"
                             " fingerprint, failing) VALUES (?, ?, ?, ?, '[{\"kind\": \"found\"}]', '[\"x\"]', 'why',"
                             " ?, 2)", (goal_id, turn, route, verdict, mark))  # fmt: skip
            conn.execute("DELETE FROM goal_checks WHERE turn = 1")  # the numbers go on from the last one given
            return goal_id, [tuple(r) for r in conn.execute("SELECT * FROM goal_checks ORDER BY id")]

        goal_id, kept = database.call(before)
        monkeypatch.setattr(migrate_module, "available_migrations", lambda: every)
        assert 69 in database.call(migrate)

        def after(conn):
            rows = [tuple(r) for r in conn.execute("SELECT * FROM goal_checks ORDER BY id")]
            new = conn.execute("INSERT INTO goal_checks (goal_id, turn, route) VALUES (?, 2, 'tests_accepted')",
                               (goal_id,)).lastrowid  # fmt: skip
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute("INSERT INTO goal_checks (goal_id, turn, route) VALUES (?, 2, 'made_up')", (goal_id,))
            goal = goals.get_goal(conn, goal_id)
            base = tuple(conn.execute("SELECT tree, tests_tree FROM goal_baselines WHERE goal_id = ?",
                                      (goal_id,)).fetchone())  # fmt: skip
            indexed = [r["name"] for r in conn.execute("PRAGMA index_list(goal_checks)")]
            return rows, new, goal, base, indexed

        rows, new, goal, base, indexed = database.call(after)
        assert rows == kept and len(kept) == 1 and new == kept[0][0] + 1
        assert goal["tests_accepted_at"] is None and base == ("abc", None) and "goal_checks_goal" in indexed
        assert database.call(lambda conn: goals.checks(conn, goal_id))[-1]["route"] == "tests_accepted"
    finally:
        database.close()


def test_the_games_remembered_before_are_forgotten_once(tmp_path, monkeypatch):
    """«Стабилизация», portion 11, step 3 (the user's complaint of 2026-12-04): what 43.6 remembered as games by one
    look of drawing - Telegram, AFO's own engines among the user's real games - kept an install's trial waiting.
    Migration 072 (070 on its branch; the audits' fixes took 070 and 071 before the merge) forgets the list once; the
    games come back by their folders or by GAME_LOOKS looks of drawing. The rest of «Видеокарта — моделям» - the
    programs moved, the person's choices, the switch - stays."""
    every = available_migrations()
    monkeypatch.setattr(migrate_module, "available_migrations", lambda: [m for m in every if m[0] < 72])
    database = Database(tmp_path / "hub.db")
    try:
        database.call(migrate)
        kept = {"gpu.moved": '{"C:\\\\Apps\\\\Telegram.exe": {"before": null, "wrote": "GpuPreference=1;"}}',
                "gpu.choices": '{"c:\\\\apps\\\\keep.exe": "card"}', "gpu.on": "true"}  # fmt: skip
        games = '["c:\\\\apps\\\\telegram desktop\\\\telegram.exe", "e:\\\\games\\\\cs2.exe"]'

        def before(conn):
            for key, value in {**kept, "gpu.games": games}.items():
                conn.execute("INSERT INTO settings (key, value, updated_at) VALUES (?, ?, 'then')", (key, value))

        database.call(before)
        monkeypatch.setattr(migrate_module, "available_migrations", lambda: every)
        assert 72 in database.call(migrate)
        after = dict(database.call(lambda conn: conn.execute("SELECT key, value FROM settings").fetchall()))
        assert "gpu.games" not in after
        assert {key: after.get(key) for key in kept} == kept
    finally:
        database.close()


def test_a_scenes_take_before_gets_its_place_in_the_scenes_row(tmp_path, monkeypatch):
    """«Мелочи» С9: migration 074 gives a film's scene the place for its take before a new one (`before`, JSON; ''
    - none), kept there while the new take is filmed: a hub that dies meanwhile gives it back when it starts. The
    scenes filmed before it are as they were. (073 is another step's, on its own branch.)"""
    every = available_migrations()
    monkeypatch.setattr(migrate_module, "available_migrations", lambda: [m for m in every if m[0] < 74])
    database = Database(tmp_path / "hub.db")
    try:
        database.call(migrate)

        def filmed(conn):
            conn.execute("INSERT INTO films (id, idea, seconds) VALUES ('f1', 'Лампа', 5)")
            conn.execute("INSERT INTO film_scenes (film_id, n, mode, prompt, frames, job_id, status) VALUES "
                         "('f1', 1, 'picture', 'a lamp', 25, 'j1', 'done')")  # fmt: skip

        database.call(filmed)
        monkeypatch.setattr(migrate_module, "available_migrations", lambda: every)
        assert 74 in database.call(migrate)
        row = database.call(lambda conn: conn.execute("SELECT job_id, status, before FROM film_scenes").fetchone())
        assert tuple(row) == ("j1", "done", "")
        assert dict(database.call(lambda conn: conn.execute(
            "SELECT version, name FROM schema_migrations").fetchall()))[74] == "scene_before"  # fmt: skip
    finally:
        database.close()


def test_a_runs_files_to_read_get_their_place_in_its_row(tmp_path, monkeypatch):
    """«План по рекомендациям К4–Н4» Л4: migration 075 gives a run the files it may read beyond the agent's folders
    (`read_files`, JSON; '[]' - none) - the new file a schedule's run was started by -, kept with the run through a
    restart of the hub. The runs made before it read none."""
    every = available_migrations()
    monkeypatch.setattr(migrate_module, "available_migrations", lambda: [m for m in every if m[0] < 75])
    database = Database(tmp_path / "hub.db")
    try:
        database.call(migrate)

        def ran(conn):
            conn.execute("INSERT INTO conversations (id, kind) VALUES ('r1', 'agent_run')")
            conn.execute("INSERT INTO agent_runs (conversation_id, profile_name, model_id, max_steps, max_minutes, "
                         "task) VALUES ('r1', 'Агент', 'agent/m', 10, 5, 'Цель: счёт')")  # fmt: skip

        database.call(ran)
        monkeypatch.setattr(migrate_module, "available_migrations", lambda: every)
        assert 75 in database.call(migrate)
        row = database.call(lambda conn: conn.execute("SELECT task, read_files FROM agent_runs").fetchone())
        assert tuple(row) == ("Цель: счёт", "[]")
        assert dict(database.call(lambda conn: conn.execute(
            "SELECT version, name FROM schema_migrations").fetchall()))[75] == "run_read_files"  # fmt: skip
    finally:
        database.close()
