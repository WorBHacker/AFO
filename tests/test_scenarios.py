"""Stage 70: the empty chat's cards - what can be done here right now (70.1), their time (70.4)."""

from __future__ import annotations

import sys

import pytest

from hub import privacy
from hub.gateway.base import Model
from tests.test_telegram import Talker
from tests.test_tools import hub  # noqa: F401 - the real hub
from tests.test_ui import qapp  # noqa: F401 - offscreen: the window's test does not show on the user's screen


def cards(hub):  # noqa: F811
    found = hub.get("/v1/scenarios")
    assert found.status_code == 200, found.text
    return {c["id"]: c for c in found.json()["scenarios"]}


def test_the_cards_say_what_is_here_what_to_download_and_what_the_cloud_does(hub, monkeypatch):  # noqa: F811
    """70.1 on the real hub: no models - «Вопрос по файлу» asks to download, with the size the wizard was told; a cloud
    model with a key - «Через облако»; «Только локальные модели» - the cloud is not offered; a local model - «Готово»;
    a Mac - «Снять ролик» cannot be done here; the time - words by the kind of work, measured when it was."""
    hub.app.state.setup.last_offers = {"chat": {"recommended": {"size": 5 * 2**30}}, "image": None}
    found = cards(hub)
    assert list(found) == ["ask", "file", "picture", "draw", "speak", "agent", "goal", "film"]
    assert found["file"]["state"] == "download" and found["file"]["words"] == "Скачать 5,0 ГБ"
    assert found["file"]["why"] == "нужна модель для чата" and found["file"]["sample"] == "pdf"
    assert found["picture"]["why"] == "нужна модель, видящая картинки"
    assert found["ask"]["time"] == "секунды" and found["goal"]["time"] == "десятки минут"

    cloudy = Talker("cloudy")
    cloudy.models = [Model("cloudy/m", "cloudy", "m", "Cloudy", "cloud", {"vision": True}, {})]
    hub.app.state.gateway.register(cloudy)
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    found = cards(hub)
    assert (found["file"]["state"], found["file"]["words"]) == ("cloud", "Через облако")
    assert found["picture"]["state"] == "cloud"

    hub.app.state.db.call(lambda conn: privacy.store(conn, True))
    assert cards(hub)["file"]["state"] == "download"  # «Только локальные модели»: no cloud offered
    hub.app.state.db.call(lambda conn: privacy.store(conn, False))

    local = Talker("local")
    hub.app.state.gateway.register(local)
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    found = cards(hub)
    assert (found["ask"]["state"], found["ask"]["words"]) == ("ready", "Готово")
    assert found["picture"]["state"] == "cloud"  # the local one does not see pictures

    monkeypatch.setattr(sys, "platform", "darwin")
    film = cards(hub)["film"]
    assert (film["state"], film["words"]) == ("impossible", "На этом компьютере нельзя")


def test_measured_times_are_said_on_the_cards(hub):  # noqa: F811
    """70.4: an answer's speed measured here - the card says «около N с» instead of «секунды»."""
    from hub import store

    hub.app.state.gateway.register(Talker("local"))
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    hub.app.state.db.call(lambda conn: store.record_usage(
        conn, client_id=None, conversation_id=None, message_id=None, model_id="local/m",
        usage={"input_tokens": 10, "output_tokens": 400}, cost_usd=0.0,
        meta={"stats": {"tok_s": 20.0, "ttft_s": 1.0}}))  # fmt: skip
    assert cards(hub)["ask"]["time"] == "около 21 с"  # 400 tokens at 20 a second, and the first one after 1 s


@pytest.mark.filterwarnings("ignore:You should not use the .timeout. argument")  # the window's client
def test_the_cards_stand_in_the_empty_chat_prepare_their_scenario_and_go_with_the_first_message(hub, qapp):  # noqa: F811
    """70.2, 70.3, 70.5 in the window on the real hub: the cards are in the empty chat - two a row in an area of 480
    points; «Вопрос по файлу» attaches the example and fills the input; «На примере» sends it once the file is read;
    the first message takes the cards away; «Нарисовать» without a picture model leads to the models' install, not an
    error; a model installed - read again; «Скрыть», and «Что умеет AFO» brings them back."""
    from tests.test_together import window_on
    from tests.test_ui import item_named, wait_until

    talker = Talker("local")
    talker.go.set()
    hub.app.state.gateway.register(talker)
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    with window_on(hub, qapp) as quick:
        app = quick.controller
        app.setMode("chats")
        quick.window.resize(1400, 860)
        app.newChat()
        pane, view = app.pane, app.scenarios_view
        wait_until(lambda: len(view.cards) == 8)
        area = quick.areas.area_of(pane)
        shown = item_named(area, "scenariosView")
        wait_until(lambda: shown.property("visible"))
        assert {c["id"]: c["state"] for c in view.cards}["file"] == "ready"
        pane.chooseModel("local/m")

        view.run("file")
        wait_until(lambda: [f["name"] for f in pane.attachments] == ["sample.docx"])
        assert item_named(area, "composerInput").property("text").startswith("О чём этот документ?")
        view.tryExample("file")  # the example once more: it goes as soon as its file is read
        wait_until(lambda: talker.asked)
        assert "75 000 сумов" in talker.asked[0]  # the model read the example's file
        wait_until(lambda: not shown.property("visible"))  # the first message: no cards

        app.newChat()
        draw = next(c for c in view.cards if c["id"] == "draw")
        assert draw["state"] == "download"
        offered = []  # the installer itself would ask Hugging Face: here only where the card leads is seen
        app.install_view.offer = offered.append
        view.run("draw")
        assert offered == ["image"]
        app.openUi = offered.append
        view.run("picture")  # no model sees pictures here: the wizard's model step
        assert offered == ["image", "setup-first-model"]

        quick.window.resize(1290, 720)  # two areas side by side, each about 500 points: two cards a row, inside
        second = app.add_pane()  # a new chat beside: its own empty area
        wait_until(lambda: quick.areas.area_of(second) is not None)
        here = quick.areas.area_of(second)
        wait_until(lambda: item_named(here, "scenarioCards") is not None)
        grid = item_named(here, "scenarioCards")
        wait_until(lambda: grid.property("across") == 2)
        right = grid.mapToItem(here, grid.property("width"), 0).x()
        assert here.property("width") <= 560 and right <= here.property("width")

        view.hide()
        assert view.hidden and not shown.property("visible")
        app.runCommand("action:scenarios")
        wait_until(lambda: not view.hidden)
        assert quick.warnings == []
