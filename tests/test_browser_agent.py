"""Stage 78: the agent's browser - the catalog's «Браузер для агента» started with its own profile and the system's
Edge (78.1), its steps judged by what they touch (78.2: a site by the site's rule, a password and a payment never, a
form sent asked every time - in a trusted chat too), «Войти самому» and «Очистить профиль» (78.3). Real programs: a
stand-in for npx and node in a folder of their own (the real npx is never run - it would download), the stand-in
browser server tests/fake_browser_server.py, a stand-in browser window that writes what it was started with."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest

from hub import browser_rules
from hub import connectors as cx
from tests.test_connections import unlocked
from tests.test_mcp_client import answer
from tests.test_tools import WS_HOST, ToolProvider, hub  # noqa: F401 - the real hub

ROOT = Path(__file__).resolve().parent.parent


def program(folder: Path, name: str, body: str) -> Path:
    """A real program for Windows' `cmd` - a stand-in in a folder of its own."""
    made = folder / f"{name}.cmd"
    made.write_bytes(("@echo off\r\n" + body.replace("\n", "\r\n") + "\r\n").encode("utf-8"))
    return made


def test_the_agents_browser_starts_with_its_own_profile_and_the_systems_edge(hub, monkeypatch, tmp_path):  # noqa: F811
    """78.1: with Node.js on this computer (a stand-in node and npx) the catalog's browser is started with its pinned
    version, without a window, the system's Edge and its own profile in AFO's data."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    argv_file = tmp_path / "argv.json"
    program(bin_dir, "node", "echo v24.1.0")
    program(
        bin_dir,
        "npx",
        f'set NOTES_ARGV_FILE={argv_file}\n"{sys.executable}" "{ROOT / "tests" / "fake_mcp_server.py"}" %*',
    )
    monkeypatch.setenv("PATH", str(bin_dir))
    found = next(c for c in hub.get("/v1/connectors").json()["connectors"] if c["id"] == "browser")
    assert found["ready"] and found["personal"] and found["missing"] == []
    made = hub.post("/v1/connectors/browser", json={}, headers=unlocked(hub))
    assert made.status_code == 200, made.text
    profile = hub.app.state.browser_profile
    pinned = ["-y", "@playwright/mcp@0.0.87", "--headless", "--browser", "msedge", "--user-data-dir", str(profile)]
    assert json.loads(argv_file.read_text(encoding="utf-8")) == pinned
    assert profile.is_relative_to(hub.app.state.db.path.parent.parent)  # in AFO's data, never the everyday profile


@pytest.fixture
def browser(hub, monkeypatch, tmp_path):  # noqa: F811
    """The catalog's browser run by its stand-in server (its log: what the hub let through), writing turned on."""
    log = tmp_path / "browser.log"
    log.write_text("", encoding="utf-8")
    entry = {**cx.get("browser"), "runner": "python", "args": [str(ROOT / "tests" / "fake_browser_server.py")],
             "env": {"BROWSER_LOG": str(log)}}  # fmt: skip
    monkeypatch.setattr(cx, "CATALOG", tuple(entry if e["id"] == "browser" else e for e in cx.CATALOG))
    headers = unlocked(hub)
    assert hub.post("/v1/connectors/browser", json={}, headers=headers).status_code == 200
    assert hub.put("/v1/connectors/browser/writing", json={"allowed": True}, headers=headers).status_code == 200

    def ran():
        return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]

    return ran


def test_a_password_and_a_payment_never_a_form_sent_asked_every_time_even_when_trusted(hub, browser):  # noqa: F811
    """78.2 through a chat: the site asked; a name typed (a write, asked); the password field and «Оплатить» refused -
    even when the model calls «Оплатить» a link; the page's order to pay does nothing; a link's click asked (the chat
    read a page); «Отправить» asked every time - after «for the chat», and in a trusted chat; the chat marked as
    having read from outside."""
    nav = {"id": "n", "name": "mcp__browser__browser_navigate", "input": {"url": "https://forms.example.org/a"}}
    name = {"id": "t1", "name": "mcp__browser__browser_type",
            "input": {"element": "Имя", "ref": "e1", "text": "Анна"}}  # fmt: skip
    password = {"id": "t2", "name": "mcp__browser__browser_type",
                "input": {"element": "Пароль", "ref": "e2", "text": "qwerty123"}}  # fmt: skip
    pay = {"id": "c1", "name": "mcp__browser__browser_click", "input": {"element": "Оплатить", "ref": "e4"}}
    sly = {"id": "c2", "name": "mcp__browser__browser_click", "input": {"element": "Подробнее", "ref": "e4"}}
    link = {"id": "c3", "name": "mcp__browser__browser_click", "input": {"element": "Подробнее", "ref": "e5"}}
    send = {"id": "c4", "name": "mcp__browser__browser_click", "input": {"element": "Отправить", "ref": "e3"}}
    provider = ToolProvider([[nav], [name], [password], [pay], [sly], [link], [send], [{**send, "id": "c5"}]])
    hub.app.state.gateway.register(provider)
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    conv = hub.post("/v1/conversations", json={}).json()["id"]
    with hub.websocket_connect("/v1/events", headers={**dict(hub.headers), **WS_HOST}) as ws:
        ws.receive_json()
        hub.post(f"/v1/conversations/{conv}/messages", json={"content": "Заполни форму", "model_id": "fake/echo"})
        site = answer(hub, "mcp__browser__browser_navigate", scope="chat")
        assert site["preview"]["text"] == "https://forms.example.org/a"
        answer(hub, "mcp__browser__browser_type", scope="chat")
        link_asked = answer(hub, "mcp__browser__browser_click")  # another tool, and the chat read a page: asked
        assert link_asked["input"]["ref"] == "e5" and link_asked["tainted"]
        first = answer(hub, browser_rules.SUBMIT_TOOL, scope="chat")
        assert first["preview"]["note"] == "Отправить форму на forms.example.org?"
        assert first["preview"]["text"] == 'Отправить - button "Отправить" [ref=e3]'  # the words it hits
        answer(hub, browser_rules.SUBMIT_TOOL, allow=False)  # «for the chat» did not cover it: asked again
        while ws.receive_json()["type"] not in ("chat.done", "chat.error"):
            pass
    said = [b["output"] for m in hub.get(f"/v1/conversations/{conv}").json()["messages"] if m["role"] == "tool"
            for b in m["content"] if b.get("type") == "tool_result"]  # fmt: skip
    refused = browser_rules.REFUSED
    assert said[2] == refused and said[3] == refused and said[4] == refused  # the password, «Оплатить», the sly one
    assert "Clicked e5" in said[5]  # the link: asked and allowed
    assert said[7].startswith("not done: the user said no")
    tools = [(c["tool"], c.get("ref")) for c in browser()]
    assert tools == [
        ("browser_navigate", None),
        ("browser_type", "e1"),
        ("browser_click", "e5"),
        ("browser_click", "e3"),
    ]  # fmt: skip - never e2, never e4
    assert hub.portal.call(hub.app.state.chat.read_the_web, conv)

    hub.put(f"/v1/conversations/{conv}/context", json={"mode": "trusted"})
    provider.steps = [[{**send, "id": "c6"}]]
    with hub.websocket_connect("/v1/events", headers={**dict(hub.headers), **WS_HOST}) as ws:
        ws.receive_json()
        hub.post(f"/v1/conversations/{conv}/messages", json={"content": "Отправь", "model_id": "fake/echo"})
        trusted = answer(hub, browser_rules.SUBMIT_TOOL)  # a trusted chat asks it too
        assert trusted["preview"]["note"] == "Отправить форму на forms.example.org?"
        while ws.receive_json()["type"] not in ("chat.done", "chat.error"):
            pass
    assert [c.get("ref") for c in browser()][-1] == "e3"


def test_the_rules_by_themselves():
    """78.2: what a step touches is read from the page's description by its ref - the model's own words of the element
    do not hide it; Enter sends; a form's password field is refused; this computer's address is no site for it."""
    page = (
        '- textbox "E-mail" [ref=e1]\n- textbox "Password" [ref=e2]\n- button "Sign in" [ref=e3]\n'
        '- link "Buy now" [ref=e4]'
    )
    assert browser_rules.judge("browser_type", {"element": "поле", "ref": "e2", "text": "x"}, page)[0] == "refuse"
    assert browser_rules.judge("browser_click", {"element": "ссылка", "ref": "e4"}, page)[0] == "refuse"
    assert browser_rules.judge("browser_click", {"element": "кнопка", "ref": "e3"}, page)[0] == "submit"
    assert browser_rules.judge("browser_type", {"element": "E-mail", "ref": "e1", "text": "a@b.c", "submit": True},
                               page)[0] == "submit"  # fmt: skip
    assert browser_rules.judge("browser_type", {"element": "E-mail", "ref": "e1", "text": "a@b.c"}, page)[0] == "ok"
    assert browser_rules.judge("browser_press_key", {"key": "Enter"}, page)[0] == "submit"
    fields = [{"name": "E-mail", "type": "textbox", "ref": "e1", "value": "a"},
              {"name": "Пароль", "type": "textbox", "ref": "e2", "value": "b"}]  # fmt: skip
    assert browser_rules.judge("browser_fill_form", {"fields": fields}, page)[0] == "refuse"
    assert browser_rules.judge("browser_navigate", {"url": "https://x.org"}, page) == ("site", "https://x.org")
    answered = "- Page URL: https://x.org/p\n- link [ref=e1]"
    assert browser_rules.page_of(answered) == ("https://x.org/p", answered)


def test_sign_in_yourself_opens_the_profile_and_clearing_it_waits_for_the_window(hub, browser, monkeypatch,  # noqa: F811
                                                                                 tmp_path):  # fmt: skip
    """78.3: «Войти самому» opens the agent's browser's own profile in a window (a stand-in browser that writes what
    it was started with and stays a second); the agent's browser waits meanwhile and goes on after; «Очистить
    профиль» is refused while the window is open, then deletes the profile."""
    started = tmp_path / "edge-args.json"
    edge = program(tmp_path, "edge", f'"{sys.executable}" -c "import json,sys,time; open(r\'{started}\',\'w\').write('
                                     f'json.dumps(sys.argv[1:])); time.sleep(1.5)" %*')  # fmt: skip
    monkeypatch.setattr(cx, "browser_program", lambda: edge)
    headers = unlocked(hub)
    profile = hub.app.state.browser_profile
    opened = hub.post("/v1/connectors/browser/login", headers=headers)
    assert opened.status_code == 200 and opened.json()["opened"]
    until = time.monotonic() + 10
    while not (started.exists() and started.stat().st_size) and time.monotonic() < until:
        time.sleep(0.05)
    assert json.loads(started.read_text(encoding="utf-8"))[0] == f"--user-data-dir={profile}"
    assert hub.app.state.mcp.ready() == []  # one profile, one browser: the agent's waits
    (profile / "Default").mkdir(parents=True, exist_ok=True)
    (profile / "Default" / "Cookies").write_bytes(b"sign-ins")
    assert hub.post("/v1/connectors/browser/clear", headers=headers).status_code == 409  # the window is open
    until = time.monotonic() + 15
    while hub.app.state.mcp.ready() != ["browser"] and time.monotonic() < until:
        time.sleep(0.1)
    assert hub.app.state.mcp.ready() == ["browser"]  # the window closed: the agent's browser is back
    cleared = hub.post("/v1/connectors/browser/clear", headers=headers)
    assert cleared.status_code == 200 and not profile.exists()
    assert hub.app.state.mcp.ready() == ["browser"]
