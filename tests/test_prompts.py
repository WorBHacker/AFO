"""Stage 94: «Запросы» - a field without a value refused in words, two requests by one name refused, a name with a space
fixed, AFO's five there and deletable (94.1); «/» at the start of the input or after a space offers them in the one
menu of «@» and «/», a path does not, «/цель» stays (94.2); a request's fields filled, a message kept as a request
(94.3); the requests go to another computer once (94.4) and into the palette; the overlay runs one over the text
selected (94.5). The real hubs."""

from __future__ import annotations

import pytest

from app.ui import prompts_view
from tests.test_portable import hubs  # noqa: F401 - two real hubs
from tests.test_tools import hub  # noqa: F401 - the real hub
from tests.test_ui import qapp  # noqa: F401 - offscreen: the window's test does not show on the user's screen


def test_fields_names_and_afos_own_requests(hub):  # noqa: F811
    """94.1: the five are there; a name with a space becomes «a-b»; one name twice - refused; a field left empty -
    refused in words; a deleted one of AFO's stays deleted."""
    found = {p["name"]: p for p in hub.get("/v1/prompts").json()["prompts"]}
    assert set(found) == {"просто", "перевод", "короче", "ошибки", "письмо"}
    assert found["перевод"]["fields"] == ["язык", "выделенное"]
    made = hub.post("/v1/prompts", json={"name": "Мой Отчёт", "text": "Сделай отчёт о {тема} за {период}"})
    assert made.status_code == 201 and made.json()["name"] == "мой-отчёт"
    assert made.json()["fields"] == ["тема", "период"]
    twice = hub.post("/v1/prompts", json={"name": "мой отчёт", "text": "Другое"})
    assert twice.status_code == 409 and "уже есть" in twice.json()["detail"]
    empty = hub.post(f"/v1/prompts/{made.json()['id']}/fill", json={"values": {"тема": "продажи"}})
    assert empty.status_code == 422 and "заполните поля: период" in empty.json()["detail"]
    full = hub.post(f"/v1/prompts/{made.json()['id']}/fill", json={"values": {"тема": "продажи", "период": "март"}})
    assert full.json()["text"] == "Сделай отчёт о продажи за март"
    assert hub.delete(f"/v1/prompts/{found['короче']['id']}").json() == {"removed": True}
    assert "короче" not in {p["name"] for p in hub.get("/v1/prompts").json()["prompts"]}


def test_the_slash_word_only_where_a_request_is_meant():
    """94.2, risk 1: «/» at the start or after a space; a path - none."""
    assert prompts_view.slash_word("/пер", 4) == (0, "пер")
    assert prompts_view.slash_word("скажи /пе", 9) == (6, "пе")
    assert prompts_view.slash_word("/usr/bin", 8) is None
    assert prompts_view.slash_word("a/b", 3) is None
    assert prompts_view.slash_word("C:/dir", 6) is None
    assert prompts_view.slash_word("/", 1) == (0, "")


def test_the_requests_go_to_another_computer_once(hubs):  # noqa: F811
    """94.4: a new request comes, a changed one changes, AFO's own five are not doubled - loaded twice, nothing more."""
    first, second = hubs
    first.post("/v1/prompts", json={"name": "отчёт", "title": "Отчёт", "text": "Отчёт о {тема}"})
    short = next(p for p in first.get("/v1/prompts").json()["prompts"] if p["name"] == "короче")
    first.put(
        f"/v1/prompts/{short['id']}", json={"name": "короче", "title": "Короче", "text": "Втрое короче: {выделенное}"}
    )
    data = first.get("/v1/settings/export").json()
    assert {p["name"] for p in data["prompts"]} >= {"отчёт", "короче"}
    preview = second.post("/v1/settings/import/preview", json={"data": data}).json()
    part = next(p for p in preview["parts"] if p["id"] == "prompts")
    assert {i["what"]: i["action"] for i in part["items"]} == {"/отчёт": "add", "/короче": "change", "/просто": "same",
                                                                "/перевод": "same", "/ошибки": "same",
                                                                "/письмо": "same"}  # fmt: skip
    second.post("/v1/settings/import", json={"data": data})
    second.post("/v1/settings/import", json={"data": data})
    names = [p["name"] for p in second.get("/v1/prompts").json()["prompts"]]
    assert sorted(names) == sorted(["просто", "перевод", "короче", "ошибки", "письмо", "отчёт"])
    texts = {p["name"]: p["text"] for p in second.get("/v1/prompts").json()["prompts"]}
    assert texts["короче"] == "Втрое короче: {выделенное}"


@pytest.mark.filterwarnings("ignore:You should not use the .timeout. argument")  # the window's client
def test_the_requests_in_the_input_the_palette_and_the_overlay(hub, qapp):  # noqa: F811
    """94.2-94.5 on the real hub, the window offscreen: «/пе» offers «/перевод» in the input's menu, a path does not,
    «/це» offers «/цель»; the fields filled; a message kept as a request; the palette puts one into the input; the
    overlay's actions hold them and run one over the text selected."""
    from tests.test_together import window_on
    from tests.test_ui import wait_until

    with window_on(hub, qapp) as quick:
        app = quick.controller
        view = app.prompts_view
        wait_until(lambda: len(view.items) == 5)
        menu = app.pane.mentions
        menu.typed("/пе", 3)
        assert [i["name"] for i in menu.items] == ["/перевод"] and menu.items[0]["fields"] == ["язык", "выделенное"]
        menu.typed("/usr/bin", 8)
        assert menu.items == []
        menu.typed("/це", 3)
        assert menu.items[0]["name"] == "/цель"
        translate = next(p for p in view.items if p["name"] == "перевод")
        assert view.fillText(translate["id"], '{"язык": "английский", "выделенное": "Привет"}') == (
            "Переведи на английский, сохрани смысл и тон:\n\nПривет"
        )
        view.saveFrom("Составь план дня по пунктам", "план дня")
        wait_until(lambda: any(p["name"] == "план-дня" for p in view.items))
        assert any(i["id"] == f"prompt:{translate['id']}" for i in app.paletteItems("перев"))
        drafts = []
        app.pane.draftRestored.connect(drafts.append)
        app.runCommand(f"prompt:{translate['id']}")
        assert drafts == [translate["text"]]
        overlay = app.overlay
        assert any(a["id"] == f"prompt:{translate['id']}" for a in overlay.actions)
        assert overlay._prompt_words(translate["id"], "немецкий") == ("Переведи на немецкий, сохрани смысл и тон:\n\n"
                                                                     "текст ниже")  # fmt: skip
        assert quick.warnings == []
