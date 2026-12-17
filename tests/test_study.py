"""Stage 93: «Учёба» - a card whose quote is not in the source is not made, each one has its page, the summary its pages
(93.1, 93.5); a choice checked by the code without the model, a free answer by the model and marked «по мнению модели»,
the score «N из M» (93.2); «Знаю» moves a card on by 3, 7, 16 days, «Не знаю» brings it back tomorrow, the reminder
once a day and never in the quiet hours (93.3); «Выгрузить для Anki» (В1); the window: a set, a card, the test (93.4).
The real hub, a real PDF; the model answers by its script, the clock is the test's."""

from __future__ import annotations

import datetime
import json
import time

import pytest

from hub import schedule, study
from hub.gateway.base import Model, StreamEvent
from tests.test_attachments import pdf
from tests.test_tools import hub  # noqa: F401 - the real hub
from tests.test_ui import qapp  # noqa: F401 - offscreen: the window's test does not show on the user's screen

PAGES = [
    "Photosynthesis turns light into chemical energy in plants.",
    "The mitochondria is the powerhouse of the cell.",
]
MADE = {"summary": "## Cells and plants\nPlants make energy from light; mitochondria power the cell.",
        "cards": [{"front": "What does photosynthesis turn light into?", "back": "Chemical energy",
                   "quote": "turns light into chemical energy"},
                  {"front": "Who discovered cells?", "back": "Robert Hooke",
                   "quote": "Robert Hooke discovered cells in 1665"}],
        "choices": [{"question": "What is the powerhouse of the cell?", "options": ["Nucleus", "Mitochondria",
                                                                                     "Ribosome", "Wall"],
                     "answer": 1, "quote": "The mitochondria is the powerhouse of the cell"}],
        "free": [{"question": "What do plants turn light into?", "answer": "Chemical energy",
                  "quote": "Photosynthesis turns light into chemical energy"}]}  # fmt: skip


class Teacher:
    """A model that makes the set by its script and checks a free answer by the word «energy» in it."""

    def __init__(self, name="teach"):
        self.name = name
        self.models = [Model(f"{name}/m", name, "m", name.title(), "local", {}, {})]
        self.asked: list[list[dict]] = []

    async def list_models(self):
        return self.models

    async def stream_chat(self, model_ref, messages, effort, cancel, tools=None, **more):
        self.asked.append(list(messages))
        if messages[0]["content"] == study.CHECK_SYSTEM:
            right = "energy" in messages[1]["content"].split("The learner's answer:")[1].lower()
            answer = json.dumps({"right": right, "why": "Об энергии сказано." if right else "Об энергии ни слова."},
                                ensure_ascii=False)  # fmt: skip
        else:
            answer = json.dumps(MADE)
        yield StreamEvent("content", answer)
        yield StreamEvent("end", usage={"input_tokens": 10, "output_tokens": 5}, stop_reason="end_turn")


def use(hub, provider):  # noqa: F811
    hub.app.state.gateway.register(provider)
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    return provider


def made(hub, tmp_path, model="teach/m"):  # noqa: F811
    source = tmp_path / "biology.pdf"
    source.write_bytes(pdf(PAGES))
    sid = hub.post("/v1/study/sets", json={"source": str(source), "model_id": model}).json()["id"]
    end = time.monotonic() + 30
    while time.monotonic() < end:
        found = hub.get(f"/v1/study/sets/{sid}").json()
        if found["state"] != "making":
            return found
        time.sleep(0.05)
    raise AssertionError("the set was not made")


def test_a_card_without_its_quote_is_not_made_and_each_has_a_page(hub, tmp_path):  # noqa: F811
    """93.1 + 93.5: the made-up card (its quote is in no page) is not made; each kept one stands on its page; the
    summary carries the pages it was made of."""
    use(hub, Teacher())
    found = made(hub, tmp_path)
    assert found["state"] == "ready", found["error"]
    fronts = {c["front"]: c for c in found["cards"]}
    assert "Who discovered cells?" not in fronts
    assert fronts["What does photosynthesis turn light into?"]["page"] == 1
    assert fronts["What is the powerhouse of the cell?"]["page"] == 2
    assert {c["kind"] for c in found["cards"]} == {"card", "choice", "free"}
    assert found["summary"].startswith("## Cells and plants") and "(стр. 1–2)" in found["summary"]


def test_the_test_checked_by_the_code_and_a_free_answer_by_the_model(hub, tmp_path):  # noqa: F811
    """93.2: a choice right and wrong - no question to the model; a free answer - the model's word, «по мнению
    модели», the source's quote beside it; the score counts the last answer of each question."""
    teacher = use(hub, Teacher())
    found = made(hub, tmp_path)
    sid = found["id"]
    choice = next(c for c in found["cards"] if c["kind"] == "choice")
    free = next(c for c in found["cards"] if c["kind"] == "free")
    asked = len(teacher.asked)
    wrong = hub.post(f"/v1/study/sets/{sid}/answer", json={"card_id": choice["id"], "choice": 0}).json()
    assert wrong["right"] is False and wrong["answer"] == "Mitochondria" and wrong["by_model"] is False
    assert wrong["quote"] == "The mitochondria is the powerhouse of the cell" and wrong["page"] == 2
    right = hub.post(f"/v1/study/sets/{sid}/answer", json={"card_id": choice["id"], "choice": 1}).json()
    assert right["right"] is True and len(teacher.asked) == asked  # the code checked them
    checked = hub.post(f"/v1/study/sets/{sid}/answer", json={"card_id": free["id"], "text": "Into energy"}).json()
    assert checked["right"] is True and checked["by_model"] is True and checked["said"] == "по мнению модели"
    assert checked["quote"] == "Photosynthesis turns light into chemical energy" and len(teacher.asked) == asked + 1
    assert hub.get(f"/v1/study/sets/{sid}").json()["score"] == {"right": 2, "of": 2, "answered": 2}


def test_repetition_by_the_days_the_reminder_and_anki(hub, tmp_path, monkeypatch):  # noqa: F811
    """93.3: «Знаю» - 3, 7, 16 days on; «Не знаю» - tomorrow; the reminder at its hour once a day, not in the quiet
    hours; the cards as a table for Anki."""
    use(hub, Teacher())
    clock = [datetime.datetime(2026, 12, 17, 10, 0)]
    monkeypatch.setattr(study, "now", lambda: clock[0])
    found = made(hub, tmp_path)
    sid = found["id"]
    card = next(c for c in found["cards"] if c["kind"] == "card")
    assert hub.get("/v1/study/due").json()["count"] == 1  # a new card: today
    days = []
    for _ in range(3):
        due = hub.post(f"/v1/study/sets/{sid}/answer", json={"card_id": card["id"], "known": True}).json()["due"]
        days.append((datetime.date.fromisoformat(due) - clock[0].date()).days)
        clock[0] = datetime.datetime.combine(datetime.date.fromisoformat(due), datetime.time(10, 0))
    assert days == [3, 7, 16]
    again = hub.post(f"/v1/study/sets/{sid}/answer", json={"card_id": card["id"], "known": False}).json()["due"]
    assert again == (clock[0].date() + datetime.timedelta(days=1)).isoformat()
    hub.app.state.db.call(
        lambda conn: schedule.set_quiet_hours(conn, {"enabled": True, "from": "22:00", "to": "08:00"})
    )
    clock[0] = datetime.datetime.combine(datetime.date.fromisoformat(again), datetime.time(23, 30))
    reminders = hub.app.state.study
    assert hub.portal.call(reminders.remind) is False  # the quiet hours
    clock[0] = clock[0].replace(hour=19, minute=30)
    assert hub.portal.call(reminders.remind) is True
    assert hub.portal.call(reminders.remind) is False  # once a day
    table = hub.get(f"/v1/study/sets/{sid}/export")
    rows = table.text.strip().split("\n")
    assert len(rows) == len(found["cards"]) and all(row.count("\t") == 1 for row in rows)
    assert any("2) Mitochondria" in row and row.endswith("\tMitochondria") for row in rows)


@pytest.mark.filterwarnings("ignore:You should not use the .timeout. argument")  # the window's client
def test_a_set_its_card_and_its_test_in_the_window(hub, qapp, tmp_path):  # noqa: F811
    """93.4 on the real hub, the window offscreen: the set opened, a card shown and known - none left today, the test
    answered - its feedback and «Итог: 1 из 2»."""
    from tests.test_together import window_on
    from tests.test_ui import wait_until

    use(hub, Teacher())
    found = made(hub, tmp_path)
    with window_on(hub, qapp) as quick:
        view = quick.controller.study_view
        view.load()
        wait_until(lambda: [s["title"] for s in view.sets] == ["biology"])
        view.openSet(found["id"])
        wait_until(lambda: view.current.get("id") == found["id"])
        assert view.card["front"] == "What does photosynthesis turn light into?" and view.dueCount == 1
        view.showAnswer()
        assert view.card["shown"]
        view.known(True)
        wait_until(lambda: not view.card)
        view.setMode("test")
        assert view.question["kind"] == "choice"
        view.choose(0)
        wait_until(lambda: bool(view.feedback))
        assert view.feedback["right"] is False and view.feedback["answer"] == "Mitochondria"
        view.nextQuestion()
        assert view.question["kind"] == "free"
        view.write("chemical energy")
        wait_until(lambda: bool(view.feedback))
        assert view.feedback["by_model"] is True
        view.nextQuestion()
        assert view.tally == {"right": 1, "answered": 2, "of": 2, "done": True}
        assert quick.warnings == []
