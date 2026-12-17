"""Stage 76: the catalog of connections (76.1), the calendar by its private link (76.2), mail and the calendar in a
plain chat, read only (76.3), a catalog server started by AFO itself with its version pinned (76.4), the servers'
classes - their own word «read only» no longer runs a tool unasked (76.6), a chat's own connections and the cloud
(76.7). Real processes and servers: a local web server gives the calendar, the tests' mailbox answers IMAP, the
catalog's stand-in server is tests/fake_mcp_server.py started as a program."""

from __future__ import annotations

import http.server
import sys
import threading
import time
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from PySide6.QtCore import QObject

from hub import calendar as cal
from hub import connectors as cx
from hub import mcp_client as mc
from hub import web
from tests.fake_mail_server import PASSWORD, MailServers, letter
from tests.test_connections import unlocked
from tests.test_tools import WS_HOST, ToolProvider, hub  # noqa: F401 - the real hub
from tests.test_ui import qapp  # noqa: F401 - offscreen: the window's test does not show on the user's screen

ROOT = Path(__file__).resolve().parent.parent
WEEKDAY = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")
BERLIN = """BEGIN:VTIMEZONE
TZID:Europe/Berlin
BEGIN:DAYLIGHT
DTSTART:19700329T020000
TZOFFSETFROM:+0100
TZOFFSETTO:+0200
RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU
END:DAYLIGHT
BEGIN:STANDARD
DTSTART:19701025T030000
TZOFFSETFROM:+0200
TZOFFSETTO:+0100
RRULE:FREQ=YEARLY;BYMONTH=10;BYDAY=-1SU
END:STANDARD
END:VTIMEZONE"""


def ics(today: date) -> str:
    """A calendar as Google gives it: a meeting today at 10:00 this computer's time (written in UTC), a weekly
    stand-up at 9:00 Berlin's time on today's weekday (its zone in the file) - last week's taken out -, a day off
    today, a cancelled call, tomorrow's dentist; a summary folded over two lines."""
    meeting = datetime(today.year, today.month, today.day, 10, 0).astimezone().astimezone(UTC)
    first = today - timedelta(weeks=3)
    skipped = today - timedelta(weeks=1)
    tomorrow = today + timedelta(days=1)
    return "\r\n".join([
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Google Inc//Google Calendar 70.9054//EN", BERLIN,
        "BEGIN:VEVENT", "UID:meet", f"DTSTART:{meeting:%Y%m%dT%H%M%SZ}",
        f"DTEND:{meeting + timedelta(hours=1):%Y%m%dT%H%M%SZ}", "SUMMARY:Встреча с бухгалтер", " ией",
        "LOCATION:Офис\\, 3 этаж", "END:VEVENT",
        "BEGIN:VEVENT", "UID:standup", f"DTSTART;TZID=Europe/Berlin:{first:%Y%m%d}T090000", "DURATION:PT15M",
        f"RRULE:FREQ=WEEKLY;BYDAY={WEEKDAY[today.weekday()]}", f"EXDATE;TZID=Europe/Berlin:{skipped:%Y%m%d}T090000",
        "SUMMARY:Планёрка", "END:VEVENT",
        "BEGIN:VEVENT", "UID:off", f"DTSTART;VALUE=DATE:{today:%Y%m%d}",
        f"DTEND;VALUE=DATE:{tomorrow:%Y%m%d}", "SUMMARY:Выходной", "END:VEVENT",
        "BEGIN:VEVENT", "UID:call", f"DTSTART:{meeting + timedelta(hours=3):%Y%m%dT%H%M%SZ}", "STATUS:CANCELLED",
        "SUMMARY:Отменённый звонок", "END:VEVENT",
        "BEGIN:VEVENT", "UID:dentist", f"DTSTART:{tomorrow:%Y%m%d}T120000", "SUMMARY:Стоматолог", "END:VEVENT",
        "END:VCALENDAR", ""])  # fmt: skip


def berlin_nine(day: date) -> str:
    """9:00 in Berlin on that day (winter +1, summer +2) as this computer's clock shows it."""
    summer = 3 < day.month < 10 or (day.month == 3 and day.day > 25) or (day.month == 10 and day.day < 25)
    at = datetime(day.year, day.month, day.day, 9, 0, tzinfo=timezone(timedelta(hours=2 if summer else 1)))
    return f"{at.astimezone():%H:%M}"


@pytest.fixture
def site(monkeypatch):
    """A local web server giving the calendar (and a page that is no calendar); the web's rule against this
    computer's addresses let through for 127.0.0.1 only - as tests/test_web.py does."""
    pages = {"/private/basic.ics": ics(date.today()).encode(), "/page.html": b"<html><body>Hello</body></html>"}
    asked: list[str] = []

    class Pages(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.path)
            body = pages.get(self.path)
            self.send_response(200 if body else 404)
            self.send_header("Content-Type", "text/calendar" if self.path.endswith(".ics") else "text/html")
            self.end_headers()
            self.wfile.write(body or b"")

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Pages)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    real = web._local
    monkeypatch.setattr(web, "_local", lambda address: address != "127.0.0.1" and real(address))
    server.asked = asked
    server.base = f"http://127.0.0.1:{server.server_address[1]}"
    yield server
    server.shutdown()
    server.server_close()


def turn(hub, conv, text, model="fake/echo"):  # noqa: F811
    with hub.websocket_connect("/v1/events", headers={**dict(hub.headers), **WS_HOST}) as ws:
        ws.receive_json()
        hub.post(f"/v1/conversations/{conv}/messages", json={"content": text, "model_id": model})
        while ws.receive_json()["type"] not in ("chat.done", "chat.error"):
            pass
    return [b["output"] for m in hub.get(f"/v1/conversations/{conv}").json()["messages"] if m["role"] == "tool"
            for b in m["content"] if b.get("type") == "tool_result"]  # fmt: skip


def scripted(hub, steps, locality="local"):  # noqa: F811
    provider = ToolProvider(steps, locality)
    hub.app.state.gateway.register(provider)
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    return provider


def test_the_catalog_pins_each_server_and_says_what_it_needs(hub):  # noqa: F811
    """76.1: each entry - its version, its licence, its tools' classes; an outside server's command carries its
    pinned version; the catalog as the window gets it says what each needs; the mailbox not set up - «Нужен пароль
    приложения почты»; a connection is made only with the Connections open."""
    assert len(cx.CATALOG) >= 6 and len({e["id"] for e in cx.CATALOG}) == len(cx.CATALOG)
    for entry in cx.CATALOG:
        assert entry["version"] and entry["licence"] and set(entry["tools"].values()) <= set(mc.CLASSES)
        if entry["kind"] == "mcp":
            assert any(arg.endswith(f"@{entry['version']}") for arg in entry["args"])  # pinned, never «latest»
            assert all(cls == "off" for t, cls in ((t, cx.tool_class(entry["id"], t)) for t, c in
                       entry["tools"].items() if c not in cx.READING_CLASSES))  # fmt: skip
    found = {c["id"]: c for c in hub.get("/v1/connectors").json()["connectors"]}
    assert found["mail"]["missing"] == ["Нужен пароль приложения почты"] and not found["mail"]["connected"]
    assert found["calendar"]["missing"] == ["Нужна закрытая ссылка календаря"] and found["calendar"]["personal"]
    assert found["git"]["command"].startswith("uv tool run mcp-server-git@2026.12.11")
    assert hub.post("/v1/connectors/mail", json={}).status_code == 401  # the Connections closed
    refused = hub.post("/v1/connectors/mail", json={}, headers=unlocked(hub))
    assert refused.status_code == 422 and refused.json()["detail"] == "Нужен пароль приложения почты"
    assert hub.post("/v1/connectors/nothing", json={}, headers=unlocked(hub)).status_code == 404


def test_the_calendar_by_its_private_link_today_weekly_and_in_this_computers_time(hub, site):  # noqa: F811
    """76.2 on a real local web server: a page that is no calendar is refused at once; the link is kept as a key -
    not in the base; today's events in this computer's time (UTC and Berlin's zone from the file), the weekly one
    without the day taken out, a whole day, no cancelled one, not tomorrow's; the file read once, not every question."""
    headers = unlocked(hub)
    refused = hub.post("/v1/connectors/calendar", json={"link": f"{site.base}/page.html"}, headers=headers)
    assert refused.status_code == 422 and "no calendar" in refused.json()["detail"]
    assert hub.post("/v1/connectors/calendar", json={"link": "ftp://example.com/c.ics"},
                    headers=headers).status_code == 422  # fmt: skip
    link = f"{site.base}/private/basic.ics"
    made = hub.post("/v1/connectors/calendar", json={"link": link}, headers=headers)
    assert made.status_code == 200, made.text
    assert next(c for c in made.json()["connectors"] if c["id"] == "calendar")["connected"]
    assert hub.app.state.secrets.get(cal.LINK) == link
    db_file = hub.app.state.db.path
    assert link.encode() not in db_file.read_bytes()  # a secret: not in the base

    today = date.today()
    calendar = hub.app.state.calendar
    said, error = hub.portal.call(calendar.handle, {"input": {}})
    assert not error, said
    lines = said.splitlines()[1:]
    assert lines[0] == f"- {today:%Y-%m-%d} whole day: Выходной"
    assert f"- {today:%Y-%m-%d} 10:00-11:00: Встреча с бухгалтерией (Офис, 3 этаж)" in lines
    assert any(line.startswith(f"- {today:%Y-%m-%d} {berlin_nine(today)}-") and "Планёрка" in line for line in lines)
    assert "Отменённый" not in said and "Стоматолог" not in said
    week, _ = hub.portal.call(calendar.handle, {"input": {"from": f"{today - timedelta(weeks=1):%Y-%m-%d}",
                                                          "days": 8}})  # fmt: skip
    assert week.count("Планёрка") == 1  # last week's taken out (EXDATE), today's there
    tomorrow, _ = hub.portal.call(calendar.handle, {"input": {"from": f"{today + timedelta(days=1):%Y-%m-%d}"}})
    assert "Стоматолог" in tomorrow
    assert site.asked.count("/private/basic.ics") == 2  # once at connecting, once for the questions since


def test_what_do_i_have_today_reads_the_calendar_and_the_mail_and_a_cloud_model_gets_neither(hub, site):  # noqa: F811
    """76.3 + 76.7: «что у меня сегодня» in a plain chat - the model gets the calendar's and the mailbox's reading
    tools (never mail_send) and answers from both; today's letter found by its day; a cloud model is told the
    connection is closed to the cloud, until the person opens it; a chat that turned the calendar off is told so."""
    with MailServers() as servers:
        old = servers.box.add(letter("Рассылка <news@example.org>", "Старая рассылка", "—"))
        servers.box.letters[old - 1]["at"] = time.time() - 3 * 86400
        servers.box.add(letter("Бухгалтерия <buh@example.org>", "Счёт за декабрь", "Сумма 1200 руб."))
        headers = unlocked(hub)
        assert hub.put("/v1/mail", json={**servers.account(), "password": PASSWORD}, headers=headers).status_code == 200
        assert hub.post("/v1/connectors/calendar", json={"link": f"{site.base}/private/basic.ics"},
                        headers=headers).status_code == 200  # fmt: skip
        assert hub.post("/v1/connectors/mail", json={}, headers=headers).status_code == 200  # set up: connected
        today = f"{date.today():%Y-%m-%d}"
        ask = [{"id": "c1", "name": "calendar_events", "input": {}},
               {"id": "m1", "name": "mail_list", "input": {"since": today}}]  # fmt: skip
        provider = scripted(hub, [ask])
        conv = hub.post("/v1/conversations", json={}).json()["id"]
        said = turn(hub, conv, "Что у меня сегодня?")
        offered = {t["name"] for t in provider.calls[0][1]}
        assert {"calendar_events", "mail_list", "mail_read"} <= offered and "mail_send" not in offered
        assert "Встреча с бухгалтерией" in said[0] and "Счёт за декабрь" in said[1]
        assert "Старая рассылка" not in said[1]  # it came three days ago

        scripted(hub, [ask], locality="cloud")
        cloudy = hub.post("/v1/conversations", json={}).json()["id"]
        closed = turn(hub, cloudy, "Что у меня сегодня?")
        assert all("closed to cloud models" in s for s in closed) and "Встреча" not in "".join(closed)
        assert hub.put("/v1/connectors/calendar/cloud", json={"allowed": True}).status_code == 401  # closed lock
        assert hub.put("/v1/connectors/calendar/cloud", json={"allowed": True}, headers=headers).status_code == 200
        scripted(hub, [ask], locality="cloud")
        opened = turn(hub, cloudy, "А теперь?")
        assert "Встреча с бухгалтерией" in opened[2] and "closed to cloud models" in opened[3]  # mail stays closed

        rows = hub.get(f"/v1/conversations/{conv}/connectors").json()["connectors"]
        assert {r["id"] for r in rows} >= {"mail", "calendar"} and all(r["on"] for r in rows)
        hub.put(f"/v1/conversations/{conv}/connectors/calendar", json={"enabled": False})
        scripted(hub, [ask])
        off = turn(hub, conv, "И ещё раз")
        assert off[2] == "not done: the user turned this connection off for this chat" and "Счёт" in off[3]
        fresh = hub.post("/v1/conversations", json={}).json()["id"]
        hub.put(f"/v1/conversations/{fresh}/connectors/mail", json={"enabled": False})
        provider = scripted(hub, [[]])
        turn(hub, fresh, "Привет")
        offered = {t["name"] for t in provider.calls[0][1]}
        assert "calendar_events" in offered and "mail_list" not in offered  # a chat's own: not offered at all


def test_a_chat_only_reads_letters(hub):  # noqa: F811
    """76.3: a plain chat's model that names mail_send (it is not offered) is refused - letters go from an agent's
    task, where the person sees each."""
    with MailServers() as servers:
        hub.put("/v1/mail", json={**servers.account(), "password": PASSWORD}, headers=unlocked(hub))
        send = {"id": "s1", "name": "mail_send", "input": {"to": ["a@example.org"], "subject": "x", "text": "y"}}
        scripted(hub, [[send]])
        conv = hub.post("/v1/conversations", json={}).json()["id"]
        said = turn(hub, conv, "Отправь письмо")
        assert said == ["not done: a chat only reads letters - a letter is sent from an agent's task"]
        assert servers.box.sent == []


NOTES = {"id": "notes", "kind": "mcp", "name": "Заметки", "about": "—", "package": "fake-notes", "version": "1.0",
         "licence": "MIT", "personal": False, "needs": "", "runner": "python",
         "args": [str(ROOT / "tests" / "fake_mcp_server.py")], "env": {"NOTES_OWNER": "каталог"},
         "tools": {"list_notes": "read", "add_note": "write"}}  # fmt: skip


def test_a_catalog_server_starts_from_its_entry_and_writes_only_when_allowed(hub, monkeypatch):  # noqa: F811
    """76.4 + 76.6 with a real program: the catalog's entry starts it (its environment reaches it), its reading tool
    is on, its writing one off - not offered, not run - till «Разрешить запись»; one not in the catalog is off;
    «Отключить» stops it and takes it away."""
    monkeypatch.setattr(cx, "CATALOG", (*cx.CATALOG, NOTES))
    headers = unlocked(hub)
    made = hub.post("/v1/connectors/notes", json={}, headers=headers)
    assert made.status_code == 200, made.text
    shown = next(c for c in made.json()["connectors"] if c["id"] == "notes")
    assert shown["connected"] and shown["server"] == "notes" and not shown["writing"]
    mcp = hub.app.state.mcp
    assert mcp.ready() == ["notes"]
    names = {d["name"] for d in mcp.definitions()}
    assert "mcp__notes__list_notes" in names and "mcp__notes__add_note" not in names
    said, error = hub.portal.call(mcp.call, "mcp__notes__add_note", {"text": "x"})
    assert error and "turned off" in said
    assert hub.post("/v1/connectors/notes", json={}, headers=headers).status_code == 409  # one of each

    allowed = hub.put("/v1/connectors/notes/writing", json={"allowed": True}, headers=headers).json()
    assert next(c for c in allowed["connectors"] if c["id"] == "notes")["writing"]
    assert mcp.tool_class("mcp__notes__add_note") == "write"
    said, error = hub.portal.call(mcp.call, "mcp__notes__add_note", {"text": "купить хлеб"})
    assert not error and said.endswith("\nkept for каталог: купить хлеб")  # the entry's environment reached it
    hub.put("/v1/connectors/notes/writing", json={"allowed": False}, headers=headers)
    assert mcp.tool_class("mcp__notes__add_note") == "off"

    gone = hub.delete("/v1/connectors/notes", headers=headers).json()
    assert not next(c for c in gone["connectors"] if c["id"] == "notes")["connected"] and mcp.ready() == []
    assert hub.get("/v1/mcp/servers").json()["servers"] == []


def test_a_server_that_needs_node_or_uv_says_so_without_them(hub, monkeypatch, tmp_path):  # noqa: F811
    """76.4: with no Node.js and no uv on this computer (an empty PATH; AFO's own uv not fetched) the catalog says
    what each needs, and connecting answers in words - not «ошибка»."""
    monkeypatch.setenv("PATH", str(tmp_path))
    found = {c["id"]: c for c in hub.get("/v1/connectors").json()["connectors"]}
    assert found["browser"]["missing"] == ["Нужен Node.js 20 или новее — nodejs.org"] and not found["browser"]["ready"]
    assert found["git"]["missing"][0].startswith("Нужен uv")
    headers = unlocked(hub)
    refused = hub.post("/v1/connectors/browser", json={}, headers=headers)
    assert refused.status_code == 422 and refused.json()["detail"] == "Нужен Node.js 20 или новее — nodejs.org"
    assert hub.post("/v1/connectors/git", json={"folder": str(tmp_path)}, headers=headers).status_code == 422


def test_a_servers_own_word_read_only_no_longer_runs_a_tool_unasked(hub):  # noqa: F811
    """76.6 (the decision В3): a server not from the catalog that calls a tool «read only» has it asked as a write,
    till the person says it only reads; its answers still count as text from outside unless it stays in its data."""
    headers = unlocked(hub)
    target = f'"{sys.executable}" "{ROOT / "tests" / "fake_mcp_server.py"}"'
    added = hub.post("/v1/mcp/servers", json={"name": "notes", "target": target}, headers=headers)
    assert added.status_code == 201, added.text
    classes = {t["tool"]: t["class"] for t in added.json()["tools"]}
    assert classes["list_notes"] == "write"  # it said readOnlyHint - asked now
    assert mc.default_class({"readOnlyHint": True}) == "write"
    assert mc.default_class({"readOnlyHint": True, "openWorldHint": True}) == "network"
    assert mc.default_class({"destructiveHint": True}) == "destructive"


def test_a_command_is_split_as_its_system_splits_it():
    """76.4: a Mac's command by the shell's rules (quotes, spaces), Windows' keeping a path's backslashes."""
    assert mc.split_command('npx -y "@scope/a b" C:\\Users\\me\\notes', posix=False) == [
        "npx", "-y", "@scope/a b", "C:\\Users\\me\\notes"]  # fmt: skip
    assert mc.split_command("npx -y '@scope/a b' /Users/me/notes \"it's\"", posix=True) == [
        "npx", "-y", "@scope/a b", "/Users/me/notes", "it's"]  # fmt: skip


def test_the_calendars_repeats_moved_days_and_folded_lines():
    """76.2, the reading itself: a monthly «last Friday» with COUNT, a daily one till UNTIL, one occurrence moved
    (RECURRENCE-ID), a duration, a whole day of several days."""
    text = "\r\n".join([
        "BEGIN:VCALENDAR",
        "BEGIN:VEVENT", "UID:m", "DTSTART:20260130T150000", "DURATION:PT1H30M", "RRULE:FREQ=MONTHLY;BYDAY=-1FR;COUNT=4",
        "SUMMARY:Отчёт за м", " есяц", "END:VEVENT",
        "BEGIN:VEVENT", "UID:d", "DTSTART:20261201T080000", "RRULE:FREQ=DAILY;INTERVAL=2;UNTIL=20261207T235959",
        "SUMMARY:Пробежка", "END:VEVENT",
        "BEGIN:VEVENT", "UID:d", "RECURRENCE-ID:20261203T080000", "DTSTART:20261203T190000", "SUMMARY:Пробежка вечером",
        "END:VEVENT",
        "BEGIN:VEVENT", "UID:t", "DTSTART;VALUE=DATE:20261228", "DTEND;VALUE=DATE:20261231", "SUMMARY:Поездка",
        "END:VEVENT", "END:VCALENDAR"])  # fmt: skip
    events = cal.parse(text)
    year = cal.between(events, datetime(2026, 1, 1), datetime(2027, 1, 1))
    months = [e["start"] for e in year if e["summary"] == "Отчёт за месяц"]
    assert months == [datetime(2026, 1, 30, 15), datetime(2026, 2, 27, 15), datetime(2026, 3, 27, 15),
                      datetime(2026, 4, 24, 15)]  # fmt: skip
    assert next(e for e in year if e["summary"] == "Отчёт за месяц")["end"] == datetime(2026, 1, 30, 16, 30)
    runs = [(e["start"], e["summary"]) for e in year if e["summary"].startswith("Пробежка")]
    assert runs == [(datetime(2026, 12, 1, 8), "Пробежка"), (datetime(2026, 12, 3, 19), "Пробежка вечером"),
                    (datetime(2026, 12, 5, 8), "Пробежка"), (datetime(2026, 12, 7, 8), "Пробежка")]  # fmt: skip
    trip = cal.between(events, datetime(2026, 12, 29), datetime(2026, 12, 30))
    assert [e["summary"] for e in trip] == ["Поездка"]  # a whole day of three: its middle one too
    with pytest.raises(cal.CalendarError):
        cal.parse("<html>no</html>")


@pytest.mark.filterwarnings("ignore:You should not use the .timeout. argument")  # the window's client
def test_the_catalog_in_connections_and_a_chats_own_in_its_inspector(hub, site, qapp):  # noqa: F811
    """76.9 on the real hub, the window offscreen: «Каталог подключений» in Connections - a card each, what it needs;
    the calendar connected by its private link in its card; «Не отдавать облачным моделям» switched; the chat's
    inspector lists its connections and turns the calendar off for it."""
    from tests.test_together import window_on
    from tests.test_ui import item_named, wait_until

    unlocked(hub, password="secret-76")  # the password set: the window unlocks with it
    with window_on(hub, qapp) as quick:
        app = quick.controller
        app.openUi("connections")
        sheet = quick.window.findChild(QObject, "connectionsSheet")
        wait_until(lambda: sheet.property("opened") and app.connections.state == "locked")
        app.connections.unlock("secret-76")
        wait_until(lambda: app.connections.state == "open")
        view = app.connectors_view
        wait_until(lambda: len(view.items) >= 6)
        cards = item_named(quick.window.contentItem(), "connectorCards")
        assert cards is not None
        mail_card = next(c for c in view.items if c["id"] == "mail")
        assert mail_card["stateText"] == "Нужен пароль приложения почты" and not mail_card["connected"]
        assert next(c for c in view.items if c["id"] == "git")["meta"] == "mcp-server-git 2026.12.11 · лицензия MIT"

        view.connect("calendar", f"{site.base}/private/basic.ics", "")
        wait_until(lambda: next(c for c in view.items if c["id"] == "calendar")["connected"])
        assert view.noteOk and view.note == "Подключено"
        view.setCloud("calendar", True)
        wait_until(lambda: next(c for c in view.items if c["id"] == "calendar")["cloud"])
        view.setCloud("calendar", False)
        wait_until(lambda: not next(c for c in view.items if c["id"] == "calendar")["cloud"])

        conv = hub.post("/v1/conversations", json={}).json()["id"]
        app.setMode("chats")
        app.openChat(conv)
        chat = app.pane
        wait_until(lambda: chat.current == conv)
        chat.loadChatConnectors()
        wait_until(lambda: [c["id"] for c in chat.chatConnectors] == ["calendar"])
        chat.setChatConnector("calendar", False)
        wait_until(lambda: not chat.chatConnectors[0]["on"])
        assert hub.get(f"/v1/conversations/{conv}/connectors").json()["connectors"][0]["on"] is False
        assert quick.warnings == []
