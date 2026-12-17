"""«Режиссёр» (stage 50): a film - an idea, a length, the product's photo - and its scenes kept in the database; the
cleanup of old pictures leaves a film's files alone while the film is there."""

import asyncio
import base64
import json
import shutil
import sqlite3
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.hub_client import HubClient, HubError
from hub import director, retention, visual
from hub.db import Database, available_migrations, migrate
from hub.gateway.openai_compat import OpenAICompatProvider
from tests.test_autonomous import use
from tests.test_judge import SeeingCloud, roles
from tests.test_retention import aged
from tests.test_visual import hub  # noqa: F401 - the Studio's stand

SCENES = [
    {"mode": "picture", "words": "Лампа на столе", "prompt": "a lamp on a desk, slow push in", "frames": 97},
    {"mode": "continue", "words": "Лампа загорается", "prompt": "the lamp lights up", "frames": 121, "seed": 7},
    {"mode": "frames", "words": "Возврат к лампе", "prompt": "the camera returns to the lamp", "frames": 73},
]


def test_a_film_and_its_scenes_are_kept_and_its_files_outlive_the_cleanup(tmp_path):
    """50.5: a film with its scenes in order; a scene's own change; a storyboard written anew replaces the scenes;
    the old pictures' cleanup (D30) leaves a film's photo, its scenes' clips with what lies beside them and the
    joined film - others of that age go, and once the film is deleted its files go too."""
    db = Database(tmp_path / "hub.db")
    db.call(migrate)
    made = db.call(lambda conn: director.new_film(conn, idea="Ролик о лампе", seconds=15, shape="tall",
                                                  director="cloud/eye"))  # fmt: skip
    assert (made["idea"], made["seconds"], made["shape"], made["status"], made["scenes"]) == (
        "Ролик о лампе", 15, "tall", "draft", [])  # fmt: skip
    film_id = made["id"]
    db.call(lambda conn: director.set_scenes(conn, film_id, SCENES))
    db.call(lambda conn: director.update_film(conn, film_id, status="ready", photo=f"2026-01/film-{film_id}-photo.png",
                                              file=f"2026-01/film-{film_id}.mp4"))  # fmt: skip
    db.call(lambda conn: director.update_scene(conn, film_id, 2, job_id="aaaaaaaaaaaa", status="done"))
    found = db.call(lambda conn: director.film(conn, film_id))
    assert [(s["n"], s["mode"], s["frames"], s["seed"], s["status"]) for s in found["scenes"]] == [
        (1, "picture", 97, None, "new"), (2, "continue", 121, 7, "done"), (3, "frames", 73, None, "new")]  # fmt: skip
    assert found["scenes"][1]["job_id"] == "aaaaaaaaaaaa" and found["status"] == "ready"
    assert [f["id"] for f in db.call(director.films)] == [film_id]

    month = tmp_path / "media" / "2026-01"
    mine = [aged(month / name, 120) for name in (
        f"film-{film_id}-photo.png", f"film-{film_id}.mp4", "aaaaaaaaaaaa.webp", "aaaaaaaaaaaa.mp4",
        "aaaaaaaaaaaa.end.png", "aaaaaaaaaaaa-source.png")]  # fmt: skip
    others = [aged(month / name, 120) for name in ("bbbbbbbbbbbb.webp", "bbbbbbbbbbbb.end.png", "film-gone.mp4")]
    assert retention.prune_all(db, tmp_path)["pictures"] == 3
    assert all(f.exists() for f in mine) and not any(f.exists() for f in others)

    db.call(lambda conn: director.set_scenes(conn, film_id, SCENES[:1]))  # written anew: one scene, its clip not kept
    assert [s["n"] for s in db.call(lambda conn: director.film(conn, film_id))["scenes"]] == [1]
    assert retention.prune_all(db, tmp_path)["pictures"] == 4  # the old scene's clip and what lay beside it
    db.call(lambda conn: director.delete_film(conn, film_id))
    assert db.call(lambda conn: director.film(conn, film_id)) is None
    assert db.call(lambda conn: conn.execute("SELECT count(*) FROM film_scenes").fetchone()[0]) == 0
    assert retention.prune_all(db, tmp_path)["pictures"] == 2 and not month.exists()
    db.close()


LTX = {"engine": "sd", "set": "film", "kind": "video", "tier": "video", "size": 768,
       "flags": ["--cfg-scale", "1", "--sampling-method", "euler", "--steps", "8"],
       "modes": ["text", "picture", "frames"],
       "clip": {"fps": 24, "step": 8, "grid": 32, "sizes": {"wide": [768, 512], "tall": [512, 768],
                                                            "square": [640, 640]}}}  # fmt: skip
CLIP = {"fps": 24, "step": 8}
BOARD = {"scenes": [
    {"mode": "picture", "seconds": 4, "words": "Лампа на столе", "prompt": "a brass lamp on a desk, slow push in"},
    {"mode": "continue", "seconds": 5, "words": "Лампа загорается", "prompt": "the lamp lights up, warm glow"},
    {"mode": "frames", "seconds": 3, "words": "Камера возвращается", "prompt": "the camera pulls back to the lamp"},
    {"mode": "continue", "seconds": 3, "words": "Финал", "prompt": "the lamp glows, static shot"}]}  # fmt: skip


def test_a_storyboard_is_read_made_to_fit_or_asked_again():
    """50.6: the director's answer made into scenes - the length in seconds into frames the family's VAE takes
    (LTX's 8k+1), a mode the film cannot film put right (no photo: by words; the first scene goes on from nothing),
    a scene too long cut to 5 s; what is no storyboard - no JSON, no scenes, a scene without a prompt, a length far
    from the one asked (the first time) - is asked again."""
    read = director.reader(clip=CLIP, modes=["text", "picture", "frames"], photo=True, seconds=15)
    found = read("Here it is:\n```json\n" + json.dumps(BOARD, ensure_ascii=False) + "\n```")
    assert [(s["mode"], s["frames"]) for s in found["scenes"]] == [
        ("picture", 97), ("continue", 121), ("frames", 73), ("continue", 73)]  # fmt: skip
    assert found["scenes"][0]["words"] == "Лампа на столе" and found["notes"] == []

    bare = director.reader(clip=CLIP, modes=["text"], photo=False, seconds=8)
    odd = {"scenes": [{"mode": "continue", "seconds": 9, "prompt": "a lamp"},
                      {"mode": "frames", "seconds": 2.6, "prompt": "it glows"}]}  # fmt: skip
    fit = bare(json.dumps(odd))
    assert [(s["mode"], s["frames"], s["words"]) for s in fit["scenes"]] == [
        ("text", 121, "a lamp"), ("text", 73, "it glows")]  # 7.6 s written, 8 asked: 8 (64.12)  # fmt: skip

    def strict():
        return director.reader(clip=CLIP, modes=["text", "picture", "frames"], photo=True, seconds=30)

    for wrong in ("I would film a lamp.", "{}", '{"scenes": []}', '{"scenes": [{"mode": "picture", "seconds": 4}]}'):
        assert strict()(wrong) is None, wrong
    strict = strict()
    assert strict(json.dumps(BOARD)) is None  # 15 s where 30 were asked: once more
    late = strict(json.dumps(BOARD))  # the second answer is taken, (64.12) as long as four scenes go, and said
    assert len(late["scenes"]) == 4 and "20" in late["notes"][0] and "30" in late["notes"][0]


def test_the_director_is_told_to_come_back_to_the_photo_after_a_chain_of_scenes():
    """63.1е (DirectorIssues, problem 6): in a film of scenes each going on from the one before the colours greyed
    and darkened - the scene «к фото» brought them back, and nothing told the director to write one. Now the
    storyboard's rules say it: after two «продолжение» in a row the next scene ends on the product's photo, or begins
    with it. Only of a film that can film so: with a photo, by a model that films «к фото». (63.8, the live film)
    A model that films from a picture and not to one was told nothing - the fast one, whose three «продолжение»
    in a row reddened the fox: it is told the one way back it has, a scene that begins with the photo."""
    told = director.question("Ролик о лампе", 30, "wide", ["text", "picture", "frames"], True)[0]
    assert 'After 2 "continue" scenes in a row make the next scene "frames"' in told  # the old code: no such rule
    assert "the colours come back" in told and told.index("Colours drift") < told.index("Answer with the JSON")
    for modes, photo in ((["text", "picture", "frames"], False), (["text", "picture"], False), (["text"], False)):
        assert "Colours drift" not in director.question("Ролик о лампе", 30, "wide", modes, photo)[0], (modes, photo)
    fast = director.question("Ролик о лампе", 30, "wide", ["text", "picture"], True)[0]
    # the old code: no rule for such a model
    assert 'After 2 "continue" scenes in a row begin the next scene with the product\'s photo ("picture")' in fast
    assert 'the next scene "frames"' not in fast and "the colours come back" in fast  # no scene it cannot film
    with_music = director.question("Ролик", 30, "wide", ["text", "picture", "frames"], True, music=True)[0]
    assert with_music.index("Colours drift") < with_music.index("names the film's music")


def test_the_director_writes_a_films_storyboard_from_the_idea_and_the_photo(hub):  # noqa: F811
    """50.6: «Собрать сценарий» - the model of the role «Режиссёр» gets the idea, the length and the product's photo
    and answers with the scenes; they are kept with the film, the question's cost with them; an answer that is no
    storyboard is asked once more; with no director chosen, or no video model, it says so in words."""
    from tests.test_visual import PICTURE, _install

    cloud = SeeingCloud(["Let me think about it.", json.dumps(BOARD, ensure_ascii=False)])
    try:
        use(hub, OpenAICompatProvider("studio-cloud", cloud.url, locality="cloud", api_key="k"))
        visual, db = hub.app.state.visual, hub.app.state.db
        (visual.media / "2026-11").mkdir(parents=True, exist_ok=True)
        made = db.call(lambda conn: director.new_film(conn, idea="Ролик о латунной лампе", seconds=15))
        film_id = made["id"]
        photo = f"2026-11/film-{film_id}-photo.png"
        (visual.media / photo).write_bytes(PICTURE)
        db.call(lambda conn: director.update_film(conn, film_id, photo=photo))
        write = hub.app.state.director.write

        with pytest.raises(director.DirectorError, match="модели видео нет"):
            hub.portal.call(write, film_id)
        _install(hub, "film", LTX)
        with pytest.raises(director.DirectorError, match="Режиссёр"):
            hub.portal.call(write, film_id)
        roles(hub, director="studio-cloud/eye")

        found = hub.portal.call(write, film_id)
        assert found["status"] == "ready" and found["error"] == "" and found["director"] == "studio-cloud/eye"
        assert [(s["n"], s["mode"], s["frames"], s["status"]) for s in found["scenes"]] == [
            (1, "picture", 97, "new"), (2, "continue", 121, "new"), (3, "frames", 73, "new"),
            (4, "continue", 73, "new")]  # fmt: skip
        assert found["tokens"] == 1840 and len(cloud.asked) == 2  # asked once more after the first answer
        system, user = cloud.asked[0]["messages"][0]["content"], cloud.asked[0]["messages"][1]["content"]
        assert "director" in system and '"continue"' in system
        assert "Ролик о латунной лампе" in user[0]["text"] and "15 seconds" in user[0]["text"]
        assert user[1]["image_url"]["url"] == "data:image/png;base64," + base64.b64encode(PICTURE).decode()
        metas = db.call(lambda c: [json.loads(r[0]) for r in c.execute(
            "SELECT meta FROM usage WHERE model_id = 'studio-cloud/eye'")])  # fmt: skip
        assert metas == [{"purpose": "director", "film_id": film_id}] * 2

        with pytest.raises(director.DirectorError, match="сценарий не получился"):  # the cloud has no answer left
            hub.portal.call(lambda: write(film_id, timeout_s=1))
        kept = db.call(lambda conn: director.film(conn, film_id))
        assert kept["status"] == "ready" and len(kept["scenes"]) == 4 and "сценарий не получился" in kept["error"]
    finally:
        cloud.close()


def _film_of(hub, scenes, **fields):  # noqa: F811
    """A film with the product's photo and these scenes, ready to be filmed; its scenes are not looked at (51.1)
    unless `checks` says so."""
    from tests.test_visual import PICTURE

    visual, db = hub.app.state.visual, hub.app.state.db
    (visual.media / "2026-11").mkdir(parents=True, exist_ok=True)
    fields = {"checks": False, **fields}
    film_id = db.call(lambda conn: director.new_film(conn, idea="Ролик о лампе", seconds=15, **fields))["id"]
    photo = f"2026-11/film-{film_id}-photo.png"
    (visual.media / photo).write_bytes(PICTURE)

    def keep(conn):
        director.set_scenes(conn, film_id, scenes)
        director.update_film(conn, film_id, photo=photo, status="ready")

    db.call(keep)
    return film_id


def _until(hub, film_id, done, timeout=30.0):  # noqa: F811
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        found = hub.app.state.db.call(lambda conn: director.film(conn, film_id))
        if done(found):
            return found
        time.sleep(0.05)
    raise AssertionError(f"the film did not get there: {found['status']}, {[s['status'] for s in found['scenes']]}")


def _colour(b64: str, x: int = 32) -> tuple[int, int, int]:
    from PySide6.QtGui import QImage

    pixel = QImage.fromData(base64.b64decode(b64), "PNG").pixelColor(x, 32)
    return pixel.red(), pixel.green(), pixel.blue()


def test_a_macs_chip_films_a_short_film_by_the_small_decoder(hub):  # noqa: F811
    """64.8: a Mac's chip films a scene of 2 s in minutes when its video model has the small decoder - and for half an
    hour with a VAE on the processor (M3.1): a film by such a model is refused in words, before its storyboard and
    before its shooting. With the decoder - four scenes of 2 s at most: a longer film, asked for or written before, is
    refused in words; the director is told so many scenes and so long, asked again when it wrote more, its longer scene
    cut; a scene's length set by hand keeps within. A card's film: as it was."""
    from tests.test_visual import CHIP, CLIP_PLAN, FakeDrawSwap, _install

    def say(**fields):
        return hub.post("/v1/films", json={"idea": "Ролик о лампе", "sound": False, "checks": False, **fields})

    slow = {**CLIP_PLAN, "build": "metal", "flags": [*CLIP_PLAN["flags"], "--backend", "vae=cpu"]}
    _install(hub, "slow", slow)
    hub.app.state.installer.machine = lambda: CHIP
    refused = say(seconds=8)
    assert refused.status_code == 409 and "быстрым декодером" in refused.json()["detail"], refused.text
    short = [{"mode": "text", "words": f"Кадр {k}", "prompt": f"shot {k}", "frames": 49} for k in range(1, 5)]
    shot = hub.post(f"/v1/films/{_film_of(hub, short)}/shoot")
    assert shot.status_code == 409 and "быстрым декодером" in shot.json()["detail"], shot.text
    assert not FakeDrawSwap.video

    _install(hub, "quick", {**CLIP_PLAN, "build": "metal", "set": "quick"})  # «Авто» films by this one
    assert say(seconds=8, model="slow").status_code == 409
    long = say(seconds=15)
    assert long.status_code == 422 and "до 8 с: до 4 сцен по 2 с" in long.json()["detail"], long.text
    for scenes in (SCENES, [*short, short[0]]):  # its scenes too long; one too many
        shot = hub.post(f"/v1/films/{_film_of(hub, scenes)}/shoot")
        assert shot.status_code == 422 and "до 8 с" in shot.json()["detail"], shot.text
    assert not FakeDrawSwap.video

    film_id = say(seconds=8).json()["film"]["id"]
    assert hub.patch(f"/v1/films/{film_id}", json={"seconds": 30}).status_code == 422
    board = [{"mode": "text", "seconds": 3, "words": f"Кадр {k}", "prompt": f"shot {k}"} for k in range(5)]
    cloud = SeeingCloud([json.dumps({"scenes": some}, ensure_ascii=False) for some in (board, board[:4])])
    try:
        use(hub, OpenAICompatProvider("studio-cloud", cloud.url, locality="cloud", api_key="k"))
        roles(hub, director="studio-cloud/eye")
        found = hub.portal.call(hub.app.state.director.write, film_id)
        told = cloud.asked[0]["messages"][0]["content"]
        assert "1 to 2 seconds long" in told and "At most 4 scenes." in told
        assert len(cloud.asked) == 2 and [s["frames"] for s in found["scenes"]] == [49] * 4, found["error"]
        assert found["chosen"]["video"]["model"] == "quick"
    finally:
        cloud.close()
    assert hub.put(f"/v1/films/{film_id}/scenes/2", json={"seconds": 5}).json()["film"]["scenes"][1]["frames"] == 49
    assert hub.post(f"/v1/films/{film_id}/shoot").status_code == 200
    _until(hub, film_id, lambda f: f["status"] == "ready")
    assert {v["video_frames"] for v in FakeDrawSwap.video} == {49}

    hub.app.state.installer.machine = lambda: {"build": "cuda12", "pictures": "main", "quality": False}
    assert say(seconds=15).status_code == 200
    plain = director.question("Ролик о лампе", 15, "wide", ["text"], False)[0]
    assert "1 to 5 seconds long; together they are the length asked for.\n" in plain and "At most" not in plain


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_film_is_filmed_scene_after_scene_and_the_card_is_kept_between(hub, monkeypatch):  # noqa: F811
    """50.7: «Снять всё» - the scenes go one after another: «по фото» begins with the product's photo, «продолжение»
    with the last frame of the scene before (a real ffmpeg takes it), «к фото» goes from that frame to the photo;
    every scene has the film's shape, whatever the photo's. The card stays the Studio's between the scenes - a
    local chat's model would be loaded there and the video model after it, anew for each scene - and a waiting chat
    is told a film is being shot. A scene filmed anew leaves those that go on from it «stale», the joined film
    forgotten."""
    from hub import ffmpeg
    from tests.test_ffmpeg import GREEN, ORANGE, _near, _solid, animated_webp
    from tests.test_visual import PICTURE, FakeDrawSwap, _install

    _install(hub, "film", LTX)
    FakeDrawSwap.filmed = animated_webp([_solid(ORANGE), _solid((200, 120, 40)), _solid(GREEN)], 64, 64)
    program = Path(shutil.which("ffmpeg"))
    monkeypatch.setattr(ffmpeg, "find", lambda _tools: program)
    film_id = _film_of(hub, [{**s, "frames": f} for s, f in zip(BOARD["scenes"], (97, 121, 73, 73), strict=True)])
    state = hub.app.state
    seen, video = [], state.visual.video

    async def watched(spec, client):
        seen.append((state.card.holder, state.card.free.is_set(), state.card.words()))
        return await video(spec, client)

    monkeypatch.setattr(state.visual, "video", watched)
    began = hub.portal.call(state.director.shoot, film_id)
    assert began["status"] == "filming"
    with pytest.raises(director.DirectorError, match="фильм занят"):
        hub.portal.call(state.director.shoot, film_id)
    found = _until(hub, film_id, lambda f: f["status"] == "ready")
    assert [(s["n"], s["status"], s["error"]) for s in found["scenes"]] == [(n, "done", "") for n in (1, 2, 3, 4)]
    assert found["error"] == "" and all(s["job_id"] for s in found["scenes"])

    one, two, three, four = FakeDrawSwap.video
    assert base64.b64decode(one["init_image"]) == PICTURE and "end_image" not in one
    assert (one["width"], one["height"], one["video_frames"]) == (768, 512, 97)  # the film's shape, not the photo's
    assert _near(_colour(two["init_image"]), GREEN) and two["video_frames"] == 121 and "end_image" not in two
    assert _near(_colour(three["init_image"]), GREEN) and base64.b64decode(three["end_image"]) == PICTURE
    assert _near(_colour(four["init_image"]), GREEN) and (four["width"], four["height"]) == (768, 512)
    assert [p["prompt"] for p in FakeDrawSwap.video] == [s["prompt"] for s in BOARD["scenes"]]
    # between the scenes the card is the Studio's, held from local chats, and a chat is told why
    assert [(holder, free) for holder, free, _words in seen[1:]] == [("studio", False)] * 3
    assert all("фильм" in words for _h, _f, words in seen[1:])
    # given when it ended: by the Studio's worker once the last scene's job is over - a moment after the film says
    # «ready» (its job «done» first); the full run's load once caught that moment (2026-11-26)
    deadline = time.monotonic() + 5.0
    while state.card.holder and time.monotonic() < deadline:
        time.sleep(0.05)
    assert state.card.holder == "" and state.card.free.is_set() and state.card.words() == ""

    state.db.call(lambda conn: director.update_film(conn, film_id, file="2026-11/film-x.mp4"))
    hub.portal.call(lambda: state.director.shoot(film_id, only=1))
    again = _until(hub, film_id, lambda f: f["status"] == "ready")
    assert [s["status"] for s in again["scenes"]] == ["done", "stale", "stale", "stale"] and again["file"] == ""
    assert again["scenes"][0]["job_id"] != found["scenes"][0]["job_id"] and len(FakeDrawSwap.video) == 5


def test_a_film_begun_while_a_picture_is_drawn_has_the_card_closed_to_chats(hub, monkeypatch):  # noqa: F811
    """The Studio's audit, А4: «Снять» while a picture is being drawn. The picture has the card with local chats let
    through (a picture's model leaves them room), the film keeps the card from then on - and when the picture ended,
    the worker went on to the scenes without taking the card anew: every scene was filmed with the chats' gate open
    and the card saying the picture's model. A message in a local chat loaded its model in the middle of a scene
    and pushed the video model out. Now a job that begins on a kept card says its own needs: chats wait, the model
    is the scene's."""
    from tests.test_visual import FakeDrawSwap, _install, _wait

    _install(hub)
    _install(hub, "film", LTX)
    state = hub.app.state
    film_id = _film_of(hub, [{"mode": "picture", "words": "Лампа", "prompt": "a lamp", "frames": 25},
                             {"mode": "picture", "words": "Свет", "prompt": "it lights", "frames": 25}])  # fmt: skip
    FakeDrawSwap.steps_s = 0.3  # a long picture
    picture = hub.post("/v1/visual/images", json={"prompt": "a fox", "seed": 1}).json()["job"]
    _wait(hub, picture["id"], "running")
    assert (state.card.holder, state.card.free.is_set(), state.card.model) == ("studio", True, "draw")
    seen, filmed = [], state.visual._run_video

    async def watched(found):  # the worker's own: a scene's job begins, the card its
        seen.append((state.card.holder, state.card.free.is_set(), state.card.model))
        return await filmed(found)

    monkeypatch.setattr(state.visual, "_run_video", watched)
    hub.portal.call(state.director.shoot, film_id)
    done = _until(hub, film_id, lambda f: f["status"] == "ready")
    assert [s["status"] for s in done["scenes"]] == ["done", "done"] and done["error"] == ""
    assert _wait(hub, picture["id"], "done")["status"] == "done"
    assert seen == [("studio", False, "film")] * 2  # the old code: ('studio', True, 'draw') both times


def test_a_seed_too_large_is_refused_in_words_not_by_a_failure_of_the_hub(hub):  # noqa: F811
    """The Studio's audit, А7: the seed of a picture, of a video and of a film's scene was any whole number. One the
    database cannot hold (2 to the 63rd) made the hub fail inside - «500» with no words, a video's frames already
    saved and left nobody's. Now a seed is below 2 to the 31st, as the model's own settings and the window's field
    have it; none or below 0 is a new one each time, as before."""
    from tests.test_visual import CLIP_PLAN, _install

    _install(hub)
    _install(hub, "clip", CLIP_PLAN)
    film_id = _film_of(hub, [{"mode": "picture", "words": "Лампа", "prompt": "a lamp", "frames": 25}])
    for seed in (2**63, 2**31):
        picture = hub.post("/v1/visual/images", json={"prompt": "a fox", "seed": seed})
        video = hub.post("/v1/visual/videos", json={"prompt": "it runs", "model": "clip", "seconds": 1, "seed": seed})
        scene = hub.put(f"/v1/films/{film_id}/scenes/1", json={"seed": seed})
        assert (picture.status_code, video.status_code, scene.status_code) == (422, 422, 422), seed
    assert hub.get("/v1/visual/jobs").json()["jobs"] == []
    assert hub.put(f"/v1/films/{film_id}/scenes/1", json={"seed": 2**31 - 1}).json()["film"]["scenes"][0]["seed"] == (
        2**31 - 1)  # fmt: skip
    assert hub.put(f"/v1/films/{film_id}/scenes/1", json={"seed": -5}).json()["film"]["scenes"][0]["seed"] is None
    again = hub.post("/v1/visual/images", json={"prompt": "a fox", "seed": -5}).json()["job"]
    assert 0 <= again["seed"] < 2**31


def test_a_scenes_words_longer_than_the_hub_keeps_are_refused_in_words_not_cut(hub):  # noqa: F811
    """«Мелочи» С6: a scene's words, its line, its prompt and what is heard in it were taken up to the request's
    limit - and cut by the hub to its own, shorter, without a word: the person's line lost its end. Now the request's
    limit is the hub's, and a longer one is refused in words."""
    film_id = _film_of(hub, [{"mode": "picture", "words": "Лампа", "prompt": "a lamp", "frames": 25}])
    limits = {"words": director.TEXT_CHARS["words"], "say": director.TEXT_CHARS["say"],
              "prompt": director.TEXT_CHARS["prompt"], "sound_words": visual.SOUND_WORDS}  # fmt: skip
    for field, limit in limits.items():
        refused = hub.put(f"/v1/films/{film_id}/scenes/1", json={field: "д" * (limit + 100)})
        assert refused.status_code == 422, field  # the old code: 200, and the end of it gone
        assert str(limit) in json.dumps(refused.json(), ensure_ascii=False), field
        kept = hub.put(f"/v1/films/{film_id}/scenes/1", json={field: "д" * limit}).json()["film"]["scenes"][0]
        assert kept[field] == "д" * limit, field
    with pytest.raises(director.DirectorError, match="слишком длинно: не больше 400 знаков") as said:  # the hub's own
        hub.portal.call(lambda: hub.app.state.director.edit_scene(film_id, 1, {"say": "д" * 401}))
    assert said.value.status == 422


def test_a_films_music_description_longer_than_the_hub_keeps_is_refused_in_words_not_cut(hub):  # noqa: F811
    """«Доделки» П7: the film's music description was taken up to 2000 characters, at its beginning and when it is
    changed, and cut by the hub to its own 600 without a word - as a scene's texts were before «мелочи» С6. Now the
    request's limit is the hub's, and a longer one is refused in words."""
    limit = visual.SOUND_WORDS
    made = hub.post("/v1/films", json={"idea": "Ролик", "music": "made", "music_words": "п" * (limit + 1)})
    assert made.status_code == 422, made.text  # the old code: 200, and the end of it gone
    assert str(limit) in json.dumps(made.json(), ensure_ascii=False)
    begun = hub.post("/v1/films", json={"idea": "Ролик", "music": "made", "music_words": "п" * limit}).json()["film"]
    film_id = begun["id"]
    assert begun["music_words"] == "п" * limit
    changed = hub.patch(f"/v1/films/{film_id}", json={"music_words": "м" * 2000})
    assert changed.status_code == 422, changed.text  # the old code: 200, and cut to 600
    assert str(limit) in json.dumps(changed.json(), ensure_ascii=False)
    kept = hub.get(f"/v1/films/{film_id}").json()["film"]
    assert kept["music_words"] == "п" * limit
    with pytest.raises(director.DirectorError, match=f"слишком длинно: не больше {limit} знаков") as said:
        hub.portal.call(lambda: hub.app.state.director.change(film_id, {"music_words": "м" * (limit + 1)}))
    assert said.value.status == 422


def test_a_films_photo_changed_is_a_new_file_and_a_change_that_fails_leaves_the_old_one(hub):  # noqa: F811
    """«Доделки» П8: the film's photo was written as film-<id>-photo.png, one name a month - over the old photo,
    before the film's row was written. A change that failed after that - the database refused the write - left the
    film with the old photo's name and the new picture under it. Now each photo is a file of its own: the new one goes
    when the change fails, the old one only once the film names the new one; the name begins with film-<id>, so the
    cleanup of old pictures knows whose it is."""
    from tests.test_visual import GREY, PICTURE

    state = hub.app.state
    made = hub.post("/v1/films", json={"idea": "Ролик", "photo_png": base64.b64encode(PICTURE).decode()}).json()
    film_id, old = made["film"]["id"], state.visual.media / made["film"]["photo"]
    assert old.read_bytes() == PICTURE
    other = sqlite3.connect(state.db.path, isolation_level=None)  # another writer holds the database a moment
    state.db.call(lambda conn: conn.execute("PRAGMA busy_timeout = 300"))  # the hub's own wait for it: short
    try:
        other.execute("BEGIN IMMEDIATE")
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            hub.portal.call(lambda: state.director.change(film_id, {"photo_png": base64.b64encode(GREY).decode()}))
    finally:
        other.execute("ROLLBACK")
        other.close()
        state.db.call(lambda conn: conn.execute("PRAGMA busy_timeout = 5000"))
    assert old.read_bytes() == PICTURE  # the old code: the new picture - the change failed, the photo was replaced
    assert [p.name for p in old.parent.glob(f"film-{film_id}-*")] == [old.name]  # the new one gone
    assert hub.get(f"/v1/films/{film_id}/photo").content == PICTURE

    changed = hub.patch(f"/v1/films/{film_id}", json={"photo_png": base64.b64encode(GREY).decode()}).json()["film"]
    new = state.visual.media / changed["photo"]
    assert changed["photo"] != made["film"]["photo"] and new.read_bytes() == GREY and not old.exists()
    assert retention.owner(new.name) == f"film-{film_id}" and hub.get(f"/v1/films/{film_id}/photo").content == GREY


def test_a_film_begun_is_written_with_its_photo_at_once_or_not_at_all(hub):  # noqa: F811
    """Problem 156, step Ф3: a new film's row was written first and its photo after it, a write of its own. A photo
    that could not be kept left a film begun without it - the request answered an error, and a draft stood in the
    list -, and a row that could not take the photo's name left the photo on the disk till the cleanup of old
    pictures. Now the photo is kept first, under the film's number chosen beforehand, and the film is written with
    its name in one step: what does not come out leaves neither."""
    from tests.test_visual import PICTURE

    state = hub.app.state
    photo = {"idea": "Ролик", "photo_png": base64.b64encode(PICTURE).decode()}
    month = state.visual.media / f"{datetime.now(UTC):%Y-%m}"
    assert not month.exists()
    month.parent.mkdir(parents=True, exist_ok=True)
    month.write_bytes(b"")  # a file where the month's folder goes: no photo can be written there
    try:
        with pytest.raises(OSError):
            hub.portal.call(lambda: state.director.create(photo))
    finally:
        month.unlink()
    assert hub.get("/v1/films").json()["films"] == []  # the old code: a draft without its photo

    other = sqlite3.connect(state.db.path, isolation_level=None)  # another writer holds the database a moment
    state.db.call(lambda conn: conn.execute("PRAGMA busy_timeout = 300"))  # the hub's own wait for it: short
    try:
        other.execute("BEGIN IMMEDIATE")
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            hub.portal.call(lambda: state.director.create(photo))
    finally:
        other.execute("ROLLBACK")
        other.close()
        state.db.call(lambda conn: conn.execute("PRAGMA busy_timeout = 5000"))
    assert list(state.visual.media.glob("*/film-*")) == [] and hub.get("/v1/films").json()["films"] == []

    made = hub.post("/v1/films", json=photo).json()["film"]  # and as before, when nothing is in its way
    assert made["photo"].startswith(f"{month.name}/film-{made['id']}-photo-")
    assert hub.get(f"/v1/films/{made['id']}/photo").content == PICTURE


def test_a_take_that_does_not_come_out_leaves_the_scene_its_take_before(hub):  # noqa: F811
    """The Studio's audit, Б3: «Переснять» took the scene's clip away for an attempt. The new take failed, was
    refused or was stopped - and the scene was «не снята», the joined film forgotten, though the clip before lay on
    the disk: a film that was whole could not be joined until the scene was filmed once more. Now a scene filmed
    before keeps that take, and the film its joined video, when the new take does not come out; the film says why.
    A scene never filmed is «не снята» with the reason, as before."""
    from tests.test_visual import FakeDrawSwap, _install

    _install(hub, "film", LTX)
    state = hub.app.state
    film_id = _film_of(hub, [{"mode": "picture", "words": "Лампа", "prompt": "a lamp", "frames": 25},
                             {"mode": "picture", "words": "Свет", "prompt": "it lights", "frames": 25}])  # fmt: skip
    out_of_memory = {"code": "generation_failed", "message": "CUDA error: out of memory"}

    def shot(only=None):
        hub.portal.call(lambda: state.director.shoot(film_id, only=only))
        return _until(hub, film_id, lambda f: f["status"] == "ready")

    def first(found):
        return tuple(found["scenes"][0][k] for k in ("status", "job_id", "error"))

    FakeDrawSwap.fails = out_of_memory
    never = shot()
    assert never["scenes"][0]["status"] == "failed" and "out of memory" in never["scenes"][0]["error"]
    FakeDrawSwap.fails = None
    done = shot()
    assert [s["status"] for s in done["scenes"]] == ["done", "done"]
    take = done["scenes"][0]["job_id"]
    joined = f"2026-11/film-{film_id}-abc123.mp4"
    (state.visual.media / joined).write_bytes(b"the film as it was joined")
    state.db.call(lambda conn: director.update_film(conn, film_id, file=joined))

    FakeDrawSwap.fails = out_of_memory  # «Переснять»: the new take fails
    failed = shot(only=1)
    assert first(failed) == ("done", take, "")  # the old code: ('failed', <the new job>, 'CUDA error: out of memory')
    assert "сцена 1" in failed["error"] and "out of memory" in failed["error"] and failed["file"] == joined
    assert failed["scenes"][0]["clip"] and failed["scenes"][1]["status"] == "done"

    FakeDrawSwap.fails, FakeDrawSwap.video_polls = None, 10_000  # «Переснять», then «Стоп»
    hub.portal.call(lambda: state.director.shoot(film_id, only=1))
    _until(hub, film_id, lambda f: f["scenes"][0]["status"] == "filming" and f["scenes"][0]["job_id"] != take)
    stopped = hub.portal.call(state.director.stop, film_id)
    assert first(stopped) == ("done", take, "") and (stopped["error"], stopped["file"]) == ("", joined)

    # («мелочи» С9) the take before was kept in memory alone: a hub that died while the new one was filmed came back
    # with the scene «не снята», the new job's - and meanwhile the cleanup of old pictures no longer knew the take
    # before as the film's. Now it is in the scene's row: kept, and given back when the hub starts again
    hub.portal.call(lambda: state.director.shoot(film_id, only=1))
    filming = _until(hub, film_id, lambda f: f["scenes"][0]["status"] == "filming" and f["scenes"][0]["job_id"] != take)
    assert take in state.db.call(director.kept)  # the old code: not the film's while the new take is filmed
    hub.portal.call(state.director.start)  # as a hub started again after it died: the film is mended
    mended = state.db.call(lambda conn: director.film(conn, film_id))
    assert first(mended) == ("done", take, "")  # the old code: ('new', <the new job>, '')
    assert mended["status"] == "ready" and filming["scenes"][0]["job_id"] not in state.db.call(director.kept)
    hub.portal.call(state.director.stop, film_id)  # the shooting this test's hub still has going

    FakeDrawSwap.video_polls = 3  # a take that comes out is the scene's, and the joined film is of the old one
    anew = shot(only=1)
    assert anew["scenes"][0]["status"] == "done" and anew["scenes"][0]["job_id"] != take
    assert (anew["error"], anew["file"]) == ("", "") and state.card.holder == ""


def test_the_take_before_is_not_deleted_from_the_studio_while_its_scene_is_filmed_anew(hub):  # noqa: F811
    """«Доделки» П6: while a scene is filmed anew, its take before is kept in the scene's `before` - and is given
    back when the new take does not come out. «Удалить» in the Studio's «Последние» did not know it as the film's:
    the take before was deleted, and a new take that failed or was stopped left the scene «не снята». Now it is
    refused as any scene's clip is, in the film's name."""
    from tests.test_visual import FakeDrawSwap, _install

    _install(hub, "film", LTX)
    state = hub.app.state
    film_id = _film_of(hub, [{"mode": "picture", "words": "Лампа", "prompt": "a lamp", "frames": 25}])
    hub.portal.call(lambda: state.director.shoot(film_id))
    take = _until(hub, film_id, lambda f: f["status"] == "ready")["scenes"][0]["job_id"]
    FakeDrawSwap.video_polls = 10_000  # «Переснять»: the new take goes on until «Стоп»
    hub.portal.call(lambda: state.director.shoot(film_id, only=1))
    _until(hub, film_id, lambda f: f["scenes"][0]["status"] == "filming" and f["scenes"][0]["job_id"] != take)
    refused = hub.delete(f"/v1/visual/jobs/{take}")
    assert refused.status_code == 409, refused.text  # the old code: 200, the take before deleted with its files
    assert "Ролик о лампе" in refused.json()["detail"]
    stopped = hub.portal.call(state.director.stop, film_id)
    assert (stopped["scenes"][0]["status"], stopped["scenes"][0]["job_id"]) == ("done", take)
    assert hub.get(f"/v1/visual/jobs/{take}/file").status_code == 200


def test_a_shooting_that_fails_inside_gives_the_scene_being_filmed_anew_its_take_before(hub):  # noqa: F811
    """«Доделки» П10: a shooting that failed inside - not a take refused or failed in words - set the scene being
    filmed anew to «не снята» and left its take before in the row (`before`): the clip lay on the disk and the film
    could not be joined until the scene was filmed once more - and the cleanup went on keeping that clip as the
    film's. Now the shooting mends the film as a hub that starts again does: the take before is the scene's again,
    `before` cleared. The failure is a real one: the new take's row in the database cannot be read."""
    from tests.test_visual import FakeDrawSwap, _install, _wait

    _install(hub, "film", LTX)
    state = hub.app.state
    film_id = _film_of(hub, [{"mode": "picture", "words": "Лампа", "prompt": "a lamp", "frames": 25}])
    hub.portal.call(lambda: state.director.shoot(film_id))
    take = _until(hub, film_id, lambda f: f["status"] == "ready")["scenes"][0]["job_id"]
    FakeDrawSwap.video_polls = 10_000  # «Переснять»: the new take goes on
    hub.portal.call(lambda: state.director.shoot(film_id, only=1))
    filming = _until(hub, film_id, lambda f: f["scenes"][0]["status"] == "filming" and f["scenes"][0]["job_id"] != take)
    new = filming["scenes"][0]["job_id"]
    state.db.call(lambda conn: conn.execute("UPDATE visual_jobs SET tries = '{' WHERE id = ?", (new,)))
    try:
        failed = _until(hub, film_id, lambda f: f["status"] == "ready")
        assert "внутренняя ошибка" in failed["error"]
        assert (failed["scenes"][0]["status"], failed["scenes"][0]["job_id"]) == ("done", take)  # old: ('new', new)
        before = state.db.call(lambda conn: conn.execute("SELECT before FROM film_scenes WHERE film_id = ?",
                                                         (film_id,)).fetchone()[0])  # fmt: skip
        assert before == ""  # the old code: the take before still kept
        assert failed["scenes"][0]["clip"] and new not in state.db.call(director.kept)
    finally:  # the new take's row put right, its job stopped
        state.db.call(lambda conn: conn.execute("UPDATE visual_jobs SET tries = '[]' WHERE id = ?", (new,)))
        hub.post(f"/v1/visual/jobs/{new}/cancel")
        _wait(hub, new, "cancelled", "failed", "done")


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_film_joined_without_added_sound_is_stopped_by_its_stop_too(hub, monkeypatch):  # noqa: F811
    """«Мелочи» С8: a film joined with no sound added had no «Стоп» - «ролик склеивается — это недолго» - though its
    join, every frame a key frame, may take minutes for a long film. Now its «Стоп» kills ffmpeg as the added sound's
    does: the film is «готов» to be joined again, nothing half-made is left."""
    from hub import ffmpeg
    from tests.test_ffmpeg import GREEN, ORANGE, _solid, animated_webp
    from tests.test_visual import FakeDrawSwap, _install

    _install(hub, "film", LTX)
    FakeDrawSwap.filmed = animated_webp([_solid(ORANGE), _solid((200, 120, 40)), _solid(GREEN)], 64, 64)
    program = Path(shutil.which("ffmpeg"))
    monkeypatch.setattr(ffmpeg, "find", lambda _tools: program)
    state = hub.app.state
    film_id = _film_of(hub, [{"mode": "picture", "words": "Лампа", "prompt": "a lamp", "frames": 25}], sound=False)
    hub.portal.call(lambda: state.director.shoot(film_id))
    _until(hub, film_id, lambda f: f["status"] == "ready" and all(s["status"] == "done" for s in f["scenes"]))
    at, go, join, stops = threading.Event(), threading.Event(), ffmpeg.join, []

    def held(program, clips, target, **how):  # the hub's own join, a real ffmpeg - begun when the test lets it
        stops.append(how.get("cancel"))
        at.set()
        go.wait(30)
        return join(program, clips, target, **how)

    monkeypatch.setattr(ffmpeg, "join", held)
    hub.portal.call(lambda: state.director.join(film_id))
    assert at.wait(30), "the join did not begin"
    stopping = hub.portal.start_task_soon(state.director.stop, film_id)
    time.sleep(0.3)  # «Стоп» is said
    go.set()
    stopped = stopping.result(30)  # the old code: «ролик склеивается — это недолго, дождитесь конца»
    assert (stopped["status"], stopped["error"], stopped["file"]) == ("ready", "", "")
    assert stops[0] is not None and stops[0].is_set()
    assert not list(state.visual.media.glob("*/*.part")) and not list(state.visual.media.glob(f"*/film-{film_id}*.mp4"))
    monkeypatch.setattr(ffmpeg, "join", join)
    hub.portal.call(lambda: state.director.join(film_id))  # and joined again it comes out
    joined = _until(hub, film_id, lambda f: f["status"] == "ready" and (f["file"] or f["error"]))
    assert joined["error"] == "" and (state.visual.media / joined["file"]).is_file()


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_the_same_button_of_a_film_twice_at_once_begins_one_work(hub, monkeypatch):  # noqa: F811
    """The Studio's audit, Б19 (a film has no queue): a film at work refuses another - «фильм занят» - by its
    status, and the status was looked at, then other things were asked for, and only then written. Two «Снять» or
    two «Собрать» in the same instant both saw a film at rest and both began: two shootings filmed the same scenes,
    two joins wrote two files, and «Стоп» knew only the second. Now a film's change goes one at a time from the look
    at its status to the status written."""
    from hub import ffmpeg
    from tests.test_ffmpeg import GREEN, ORANGE, _solid, animated_webp
    from tests.test_visual import FakeDrawSwap, _install

    _install(hub, "film", LTX)
    FakeDrawSwap.filmed = animated_webp([_solid(ORANGE), _solid((200, 120, 40)), _solid(GREEN)], 64, 64)
    program = Path(shutil.which("ffmpeg"))
    monkeypatch.setattr(ffmpeg, "find", lambda _tools: program)
    state = hub.app.state
    film_id = _film_of(hub, [{"mode": "picture", "words": "Лампа", "prompt": "a lamp", "frames": 25}])

    def twice(work):
        async def both():
            return await asyncio.gather(work(), work(), return_exceptions=True)

        return [r for r in hub.portal.call(both) if isinstance(r, director.DirectorError)]

    refused = twice(lambda: state.director.shoot(film_id))
    assert len(refused) == 1 and "фильм занят" in str(refused[0])  # the old code: none - both began
    shot = _until(hub, film_id, lambda f: f["status"] == "ready")
    assert [s["status"] for s in shot["scenes"]] == ["done"] and len(FakeDrawSwap.video) == 1

    joins, join = [], ffmpeg.join

    def counted(program, clips, target, **how):
        joins.append(target.name)
        return join(program, clips, target, **how)

    monkeypatch.setattr(ffmpeg, "join", counted)
    refused = twice(lambda: state.director.join(film_id))
    assert len(refused) == 1 and "фильм занят" in str(refused[0])
    done = _until(hub, film_id, lambda f: f["status"] == "ready" and f["file"])
    assert len(joins) == 1 and done["error"] == ""
    assert [p.name for p in state.visual.media.glob(f"*/film-{film_id}-*.mp4")] == [Path(done["file"]).name]

    refused = twice(lambda: state.director.remove(film_id))  # the second finds no film
    assert len(refused) == 1 and "нет такого фильма" in str(refused[0])


def test_a_film_stops_at_once_and_a_scene_that_fails_stops_it_with_words(hub, monkeypatch):  # noqa: F811
    """50.7: «Стоп» while a scene is filmed - its job is stopped as the Studio's ✕ stops one (the model unloaded),
    the scene is «not filmed» again, the card is given; «Продолжить» films what is left. A scene that fails says why
    and the film stops there: the next one would go on from nothing. A hub that restarts mid-film leaves it ready to
    go on from the scenes not filmed."""
    from tests.test_visual import FakeDrawSwap, _install

    _install(hub, "film", LTX)
    state = hub.app.state
    plain = [{"mode": "picture", "words": "Лампа", "prompt": "a lamp", "frames": 25},
             {"mode": "picture", "words": "Свет", "prompt": "it lights", "frames": 25}]  # fmt: skip
    film_id = _film_of(hub, plain)
    FakeDrawSwap.video_polls = 10_000  # the scene does not end by itself
    hub.portal.call(state.director.shoot, film_id)
    _until(hub, film_id, lambda f: f["scenes"][0]["status"] == "filming" and FakeDrawSwap.video)
    stopped = hub.portal.call(state.director.stop, film_id)
    assert stopped["status"] == "ready" and [s["status"] for s in stopped["scenes"]] == ["new", "new"]
    assert FakeDrawSwap.unloaded == ["film"] and state.card.holder == "" and stopped["error"] == ""

    FakeDrawSwap.video_polls = 3
    hub.portal.call(state.director.shoot, film_id)  # «Продолжить»: what is not filmed
    done = _until(hub, film_id, lambda f: f["status"] == "ready")
    assert [s["status"] for s in done["scenes"]] == ["done", "done"] and len(FakeDrawSwap.video) == 3

    FakeDrawSwap.fails = {"code": "generation_failed", "message": "CUDA error: out of memory"}
    hub.portal.call(lambda: state.director.shoot(film_id, only=1))
    failed = _until(hub, film_id, lambda f: f["status"] == "ready")
    # (the Studio's audit, Б3) the scene was filmed before: its take stays, the film says why the new one did not come
    assert failed["scenes"][0]["status"] == "done" and failed["scenes"][0]["job_id"] == done["scenes"][0]["job_id"]
    assert "сцена 1" in failed["error"] and state.card.holder == ""

    state.db.call(lambda conn: (director.update_film(conn, film_id, status="filming"),
                                director.update_scene(conn, film_id, 2, status="filming")))  # fmt: skip
    hub.portal.call(state.director.start)  # the hub comes up again
    after = state.db.call(lambda conn: director.film(conn, film_id))
    assert after["status"] == "ready" and after["scenes"][1]["status"] == "new" and "перезапуск" in after["error"]


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_the_window_makes_a_film_through_the_hub_from_the_photo_to_the_joined_file(hub, monkeypatch, tmp_path):  # noqa: F811
    """50.8: the window's client against the real hub - a film begun with the idea and the product's photo, its
    storyboard written in the background (the answer comes at once, the scenes with `film.changed`), a scene changed
    by hand, «Снять всё», «Собрать ролик» - one MP4 of every scene's frames (a real ffmpeg), given as a file. A scene
    changed after it was filmed is stale, those that go on from it too, the joined file forgotten; «Стоп» lets a
    hung director go; a film deleted takes its photo and its joined file with it. What cannot be done is said."""
    from hub import ffmpeg
    from tests.test_ffmpeg import GREEN, ORANGE, _frames_of, _solid, animated_webp
    from tests.test_visual import PICTURE, FakeDrawSwap, _install

    _install(hub, "film", LTX)
    FakeDrawSwap.filmed = animated_webp([_solid(ORANGE), _solid((200, 120, 40)), _solid(GREEN)], 64, 64)
    program = Path(shutil.which("ffmpeg"))
    monkeypatch.setattr(ffmpeg, "find", lambda _tools: program)
    cloud = SeeingCloud([json.dumps(BOARD, ensure_ascii=False)])
    try:
        use(hub, OpenAICompatProvider("studio-cloud", cloud.url, locality="cloud", api_key="k"))
        roles(hub, director="studio-cloud/eye")
        client = HubClient("http://127.0.0.1:8765", hub.headers["Authorization"].removeprefix("Bearer "), http=hub)
        media = hub.app.state.visual.media
        photo = base64.b64encode(PICTURE).decode()

        with pytest.raises(HubError, match="идея"):
            client.new_film({"idea": "   ", "seconds": 15})
        with pytest.raises(HubError, match="PNG"):
            client.new_film({"idea": "Ролик", "seconds": 15, "photo_png": base64.b64encode(b"not a picture").decode()})
        assert hub.post("/v1/films", json={"idea": "Ролик", "seconds": 900}).status_code == 422
        assert hub.get("/v1/films/nope").status_code == 404 and client.films()["films"] == []

        made = client.new_film({"idea": "Ролик о латунной лампе", "seconds": 15, "photo_png": photo,
                                "checks": False})["film"]  # fmt: skip
        film_id = made["id"]
        assert (made["status"], made["shape"], made["scenes"]) == ("draft", "wide", [])
        assert f"/film-{film_id}-photo-" in made["photo"] and client.film_photo(film_id) == PICTURE  # (П8) a new name
        assert [f["id"] for f in client.films()["films"]] == [film_id]
        changed = client.update_film(film_id, {"idea": "Ролик о лампе", "fade": 0.25})["film"]
        assert (changed["idea"], changed["fade"], changed["seconds"]) == ("Ролик о лампе", 0.25, 15)
        with pytest.raises(HubError, match="сценарий"):
            client.shoot_film(film_id)

        assert client.write_film(film_id)["film"]["status"] == "writing"  # at once: the director answers later
        written = _until(hub, film_id, lambda f: f["status"] == "ready")
        assert [(s["mode"], s["frames"]) for s in written["scenes"]] == [
            ("picture", 97), ("continue", 121), ("frames", 73), ("continue", 73)]  # fmt: skip
        assert "Ролик о лампе" in cloud.asked[0]["messages"][1]["content"][0]["text"]
        states = [p["film"]["status"] for kind, p in hub.seen if kind == "film.changed" and p["film"]["id"] == film_id]
        assert "writing" in states and states[-1] == "ready"

        edited = client.update_scene(film_id, 4, {"words": "Финал: лампа светит", "seconds": 2, "seed": 11,
                                                  "prompt": "the lamp glows  brighter, static shot"})  # fmt: skip
        edited = edited["film"]
        assert [edited["scenes"][3][k] for k in ("words", "prompt", "frames", "seed", "status")] == [
            "Финал: лампа светит", "the lamp glows brighter, static shot", 49, 11, "new"]  # fmt: skip
        with pytest.raises(HubError, match="первой сцене"):
            client.update_scene(film_id, 1, {"mode": "continue"})
        with pytest.raises(HubError, match="нет такой сцены"):
            client.update_scene(film_id, 9, {"words": "Нет"})
        with pytest.raises(HubError, match="описание"):
            client.update_scene(film_id, 2, {"prompt": "  "})
        with pytest.raises(HubError, match="снимите все сцены"):
            client.join_film(film_id)

        assert client.shoot_film(film_id)["film"]["status"] == "filming"
        with pytest.raises(HubError, match="фильм занят"):
            client.update_film(film_id, {"idea": "Другая"})
        filmed = _until(hub, film_id, lambda f: f["status"] == "ready")
        assert [s["status"] for s in filmed["scenes"]] == ["done"] * 4 and filmed["error"] == ""
        assert FakeDrawSwap.video[3]["video_frames"] == 49 and FakeDrawSwap.video[3]["seed"] == 11
        began = [p["scene"] for kind, p in hub.seen if kind == "film.progress" and p["id"] == film_id]
        assert began == [1, 2, 3, 4]

        assert hub.post(f"/v1/films/{film_id}/join", json={"fade": 9}).status_code == 422
        assert client.join_film(film_id, 0)["film"]["status"] == "joining"
        joined = _until(hub, film_id, lambda f: f["status"] == "ready")
        assert joined["error"] == "" and Path(joined["file"]).name.startswith(f"film-{film_id}-")
        assert joined["fade"] == 0 and (media / joined["file"]).is_file()
        (tmp_path / "film.mp4").write_bytes(client.film_file(film_id))
        assert len(_frames_of(program, tmp_path / "film.mp4", tmp_path / "frames")) == 12  # four scenes, three frames

        first = (media / joined["file"]).name
        client.join_film(film_id, 0)  # joined anew: another file, the one before gone
        anew = _until(hub, film_id, lambda f: f["status"] == "ready")
        assert Path(anew["file"]).name != first and [f.name for f in media.glob(f"*/film-{film_id}-*.mp4")] == [
            Path(anew["file"]).name]  # fmt: skip

        stale = client.update_scene(film_id, 2, {"prompt": "the lamp flickers, then lights up"})["film"]
        assert [s["status"] for s in stale["scenes"]] == ["done", "stale", "stale", "stale"] and stale["file"] == ""
        with pytest.raises(HubError):
            client.film_file(film_id)
        with pytest.raises(HubError, match="снимите все сцены"):
            client.join_film(film_id)
        worded = client.update_scene(film_id, 1, {"words": "Лампа на столе, утро"})["film"]  # the words alone
        assert worded["scenes"][0]["status"] == "done"

        assert client.write_film(film_id)["film"]["status"] == "writing"  # the cloud has no answer left: it hangs
        let_go = client.stop_film(film_id)["film"]
        assert (let_go["status"], let_go["error"], len(let_go["scenes"])) == ("ready", "", 4)

        client.delete_film(film_id)
        assert client.films()["films"] == [] and hub.get(f"/v1/films/{film_id}").status_code == 404
        assert list(media.glob(f"*/film-{film_id}-*")) == []
        assert ("film.deleted", {"id": film_id}) in [(kind, p) for kind, p in hub.seen]
    finally:
        cloud.close()


def test_the_look_at_a_scene_is_asked_and_its_answer_read():
    """51.2: what the look at a filmed scene asks - the scene (what happens, how it begins, its prompt), the faults a
    take is rejected for, the product's photo when there is one, the guidance only for a model that takes one - and
    how its answer is read: «stays», or why not with the prompt written anew; a guidance out of the room is brought
    into it; what is no verdict is asked again. The storyboard's own rule: a prompt begins with the motion. The
    frames of the engine's WebP are counted as ffmpeg numbers them."""
    from common import i18n
    from hub import visual
    from tests.test_ffmpeg import GREEN, ORANGE, _solid, animated_webp
    from tests.test_visual import PICTURE, STILL

    scene = {"mode": "continue", "words": "Лампа загорается", "prompt": "the lamp lights up, warm glow", "cfg": None}
    system, prompt, form = director.look_question(scene, photo=True, cfg=None)
    assert all(f'"{why}"' in system for why in director.REASONS) and "product's photo" in system
    assert "6 frames" in system and "cfg" not in system and "cfg" not in form and form in system
    assert '"geometry"' in system and "changes its number" in system and "frame by frame" in system
    assert form.index('"seen"') < form.index('"ok"')  # what it saw is said before the verdict
    # (63.8, the live film) the reason is asked in the window's language by its name: told «the language of what
    # happens in the scene», a model on this computer gave three reasons of four in English
    assert '"reason": "<one short sentence, in Russian>"' in form and "language of what happens" not in form
    before = i18n.language()
    try:
        i18n.set_language("en")
        assert "one short sentence, in English" in director.look_question(scene, photo=True, cfg=None)[2]
    finally:
        i18n.set_language(before)
    assert "3 frames" in director.look_question(scene, photo=True, cfg=None, frames=3)[0]  # a clip of three
    assert "Лампа загорается" in prompt and "the lamp lights up, warm glow" in prompt
    assert "last frame of the scene before" in prompt and "product's photo" in prompt
    bare = director.look_question({**scene, "mode": "text"}, photo=False, cfg=None)
    assert "photo" not in bare[0] and "photo" not in bare[1] and "by the prompt alone" in bare[1]

    fast = {"cfg": 1.0}  # a distilled model: no guidance to ask for
    assert director.cfg_room(fast, scene) is None and director.cfg_room({}, scene) is None
    room = director.cfg_room({"cfg": 4.0}, {**scene, "cfg": 5.0})
    assert room == (2.0, 6.0, 5.0) and director.cfg_room({"cfg": 2.5}, scene) == (1.5, 4.5, 2.5)
    guided = director.look_question(scene, photo=True, cfg=room)
    assert '"cfg": <number>' in guided[2] and "2 to 6 (it was 5)" in guided[0]
    # (64.4б, the live film) a prompt written anew with «no dot appears, vanishes», «no zoom» was filmed so: six marks
    # for three, and a zoom; and a good take was rejected because its own push-in took the marks out of the frame
    assert "never what is not" in system and "takes out of the frame is no fault" in system
    # a clean take was rejected: the prompt called round the marks that have tails in the first frame
    assert "What they look like is what that frame shows" in system and "goes under a highlight" in system
    assert "never what is not" in director.SYSTEM and "never what is not" in director.film_prompts.SYSTEM
    # (64.4б) a scene rejected before: what for, and that the prompt is to ask for less, not to say more; a scene the
    # next one goes on from: its subject is to be in the last frame. The old code said neither
    assert "ask for less" not in system and "the next scene goes on" not in system
    broken = {**scene, "tries": 1, "verdict": "reject", "reason": "томоэ стало четыре"}
    assert "that take was rejected: томоэ стало четыре. If the same fault" in director.look_question(
        broken, photo=True, cfg=None)[0]  # fmt: skip
    assert "ask for less" not in director.look_question({**broken, "tries": 0}, photo=True, cfg=None)[0]
    assert "has left the frame by the last picture" in director.look_question(
        scene, photo=True, cfg=None, goes_on=True)[0]  # fmt: skip

    # (64.9) the count before the look: what is missing or added; «none» in words is none, what is no count - nothing
    counted = director.count_reader('{"first": "marks: 3", "last": "marks: 2", "changed": " one mark  is missing"}')
    assert counted == {"first": "marks: 3", "last": "marks: 2", "changed": "one mark is missing"}
    assert director.count_reader('{"first": "a", "last": "a", "changed": "None."}')["changed"] == ""
    assert director.count_reader("three marks") is None and director.count_reader('{"first": "a"}') is None
    assert "one mark is missing" in director.look_question(scene, photo=True, cfg=None, counted=counted)[1]

    read = director.look_reader(None)
    assert read('Fine.\n{"ok": true}') == {"ok": True, "why": "", "reason": "", "prompt": "", "cfg": None,
                                           "score": None}  # fmt: skip
    no = read(json.dumps({"ok": False, "why": "motion", "reason": "  Лампа  не загорается ", "cfg": 9,
                          "prompt": "The lamp's glow  swells from dim to bright"}, ensure_ascii=False))  # fmt: skip
    assert no == {"ok": False, "why": "motion", "reason": "Лампа не загорается", "cfg": None, "score": None,
                  "prompt": "The lamp's glow swells from dim to bright"}  # fmt: skip
    # (63.1а) the take's mark, 0 to 10: asked for in both answers, brought into its room, and what is no number is none
    assert form.count('"score": <0 to 10>') == 2 and '"score", 0 to 10' in system
    assert [read(json.dumps({"ok": ok, "score": given}))["score"] for ok, given in (
        (True, 9), (False, 6.26), (False, 14), (False, -2), (False, "7"), (False, "good"), (False, None),
        (False, True), (False, float("nan")))] == [9.0, 6.3, 10.0, 0.0, 7.0, None, None, None, None]  # fmt: skip
    # (64.9) a model on this computer broke into Chinese in the middle of a Russian reason: the fault's own words then
    assert read('{"ok": false, "why": "motion", "reason": "В сцене明确要求 пар, а его нет"}')["reason"] == (
        director.REASONS["motion"])  # fmt: skip
    worded = read('{"ok": false, "why": "blurry"}')  # no words of its own, a fault not in the list
    assert (worded["why"], worded["prompt"]) == ("scene", "") and "описании" in worded["reason"]
    assert "движение" in read('{"ok": false, "why": "motion"}')["reason"]
    bent = read('{"seen": "Three marks become four, then two.", "ok": false, "why": "geometry"}')
    assert (bent["why"], bent["ok"]) == ("geometry", False) and "число" in bent["reason"] and "seen" not in bent
    assert read('{"seen": "The three marks turn evenly.", "ok": true}')["ok"] is True
    for wrong in ("It looks good to me.", "{}", '{"ok": "yes"}', '{"verdict": true}', "{not json}"):
        assert read(wrong) is None, wrong
    within = director.look_reader(room)
    assert within('{"ok": false, "why": "product", "cfg": 9}')["cfg"] == 6.0
    assert within('{"ok": false, "why": "product", "cfg": 3.14159}')["cfg"] == 3.14
    assert within('{"ok": false, "why": "product", "cfg": "high"}')["cfg"] is None

    storyboard = director.question("Ролик о лампе", 15, "wide", ["text", "picture", "frames"], True)[0]
    assert "Begin with the motion" in storyboard and '"static"' in storyboard
    assert "One action a scene, exactly" in storyboard and "keep their number, shape and place" in storyboard

    three = animated_webp([_solid(ORANGE), _solid((200, 120, 40)), _solid(GREEN)], 64, 64)
    assert visual.frames_in(three) == 3 and visual.moving(three)
    assert visual.frames_in(STILL) == 0 and visual.frames_in(PICTURE) == 0 and not visual.moving(STILL)


PAIR = [{"mode": "picture", "words": "Лампа на столе", "prompt": "a brass lamp on a desk, static shot", "frames": 25},
        {"mode": "continue", "words": "Лампа загорается", "prompt": "the lamp lights up", "frames": 25}]  # fmt: skip
NO = {"ok": False, "why": "motion", "reason": "Лампа стоит, ничего не движется",
      "prompt": "The lamp's glow swells from dim to bright, the camera pushes in"}  # fmt: skip


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_scene_the_look_rejects_is_filmed_anew_by_the_looks_prompt(hub, monkeypatch):  # noqa: F811
    """51.3: each scene filmed is looked at by the director's model - three frames of the take (a real ffmpeg, small
    JPEGs) and the product's photo; a take that is not good is filmed anew by the prompt the look wrote, the next
    scene goes on from the new take; the looks' cost is the film's. A scene is filmed anew twice at most - then the
    last take stays, and the scene says why it is not good. The switch off - nobody is asked. A look that does not
    come out stops no film: the scenes stay filmed, the rest are not looked at, and the film says so. «Стоп» ends a
    look at once. A cloud director is asked while the film keeps the card; for one on this computer the card is
    let go and kept again."""
    from hub import ffmpeg
    from tests.test_ffmpeg import GREEN, ORANGE, _solid, animated_webp
    from tests.test_visual import PICTURE, FakeDrawSwap, _install

    _install(hub, "film", LTX)
    FakeDrawSwap.filmed = animated_webp([_solid(ORANGE), _solid((200, 120, 40)), _solid(GREEN)], 64, 64)
    program = Path(shutil.which("ffmpeg"))
    monkeypatch.setattr(ffmpeg, "find", lambda _tools: program)
    state = hub.app.state
    held, complete = [], state.judge.complete

    async def watched(*args, **kwargs):
        held.append(state.card.holder)
        return await complete(*args, **kwargs)

    monkeypatch.setattr(state.judge, "complete", watched)
    no = json.dumps(NO, ensure_ascii=False)
    cloud = SeeingCloud(["Let me look closer.", no, '{"ok": true}', '{"ok": true}'])
    try:
        use(hub, OpenAICompatProvider("studio-cloud", cloud.url, locality="cloud", api_key="k"))
        roles(hub, director="studio-cloud/eye")
        film_id = _film_of(hub, PAIR, checks=True)
        hub.portal.call(state.director.shoot, film_id)
        found = _until(hub, film_id, lambda f: f["status"] == "ready")
        assert [(s["status"], s["tries"], s["verdict"], s["reason"]) for s in found["scenes"]] == [
            ("done", 1, "ok", ""), ("done", 0, "ok", "")]  # fmt: skip
        assert found["error"] == "" and found["checking"] == 0 and found["tokens"] == 4 * 920 + 3 * 320
        assert found["scenes"][0]["prompt"] == NO["prompt"]  # the look's, from now on
        _first, anew, second = FakeDrawSwap.video
        assert [v["prompt"] for v in FakeDrawSwap.video] == [PAIR[0]["prompt"], NO["prompt"], PAIR[1]["prompt"]]
        assert base64.b64decode(anew["init_image"]) == PICTURE and "init_image" in second
        asked = cloud.asked[0]["messages"]
        assert '"motion"' in asked[0]["content"] and "Лампа на столе" in asked[1]["content"][0]["text"]
        shown = [part["image_url"]["url"] for part in asked[1]["content"][1:]]
        assert [url.split(",")[0] for url in shown] == ["data:image/jpeg;base64"] * 3 + ["data:image/png;base64"]
        assert base64.b64decode(shown[0].split(",")[1])[:2] == b"\xff\xd8"
        assert base64.b64decode(shown[3].split(",")[1]) == PICTURE
        assert "That is not the JSON" in cloud.asked[1]["messages"][-1]["content"]  # no verdict: asked once more
        assert "Лампа загорается" in cloud.asked[3]["messages"][1]["content"][0]["text"]  # the second scene's look
        # (64.4б) the first take's look - the next scene goes on from it; the second take's - what the first was for
        systems = [a["messages"][0]["content"] for a in cloud.asked]
        assert "the next scene goes on from that very frame" in systems[0] and "ask for less" not in systems[0]
        assert f"that take was rejected: {NO['reason']}" in systems[2] and "ask for less" not in systems[3]
        assert held == ["studio"] * 6  # a cloud's answer: the card stays the film's
        # (64.9) before each look the parts are counted in the take's first and last frames, the scene not named
        assert len(cloud.counts) == 3 and all("Лампа" not in json.dumps(a, ensure_ascii=False) for a in cloud.counts)
        assert [len(a["messages"][1]["content"]) for a in cloud.counts] == [3] * 3  # the words and two pictures
        assert "counted the parts" not in asked[1]["content"][0]["text"]  # they are as many: nothing is said of it
        # (М4) a cloud director is asked as before: the hub's depth, no cap on its answer's length
        assert [(a["reasoning_effort"], a.get("max_tokens")) for a in cloud.asked] == [("medium", None)] * 4
        looked = [p["film"]["checking"] for kind, p in hub.seen if kind == "film.changed"]
        assert 1 in looked and 2 in looked and looked[-1] == 0
        metas = state.db.call(lambda c: [json.loads(r[0]) for r in c.execute(
            "SELECT meta FROM usage WHERE model_id = 'studio-cloud/eye'")])  # fmt: skip
        assert metas[-1] == {"purpose": "director", "film_id": film_id, "scene": 2}

        # never good: filmed anew twice, the last take stays - and says why. (64.9) The parts did not add up: each look
        # is told of it - it said «three» of a last frame with two marks, as the scene's words had it
        cloud.answers[:] = [no, no, json.dumps({"ok": False, "why": "product"})]
        cloud.count = {"first": "marks: 3", "last": "marks: 2, left and right", "changed": "one mark is missing"}
        FakeDrawSwap.video.clear()
        hub.portal.call(lambda: state.director.shoot(film_id, only=1))
        bad = _until(hub, film_id, lambda f: f["status"] == "ready")
        one = bad["scenes"][0]
        assert (one["status"], one["tries"], one["verdict"]) == ("done", 2, "reject") and "товар" in one["reason"]
        assert len(FakeDrawSwap.video) == 3 and bad["error"] == "" and bad["scenes"][1]["status"] == "stale"
        told = cloud.asked[-1]["messages"][1]["content"][0]["text"]
        assert "first - marks: 3; last - marks: 2, left and right; changed - one mark is missing" in told
        cloud.count = "I see a lamp."  # no count, twice: the looks after this go on without it

        # the switch off: nobody is asked, what the look said before is forgotten
        state.db.call(lambda conn: director.update_film(conn, film_id, checks=0))
        before = len(cloud.asked)
        hub.portal.call(lambda: state.director.shoot(film_id, only=1))
        plain = _until(hub, film_id, lambda f: f["status"] == "ready")
        assert len(cloud.asked) == before and [plain["scenes"][0][k] for k in ("tries", "verdict", "reason")] == [
            0, "", ""]  # fmt: skip

        # a look that does not come out: the film is filmed all the same, and says so - (М4) of that one scene (the
        # stale second one alone is filmed): one silence is one scene not looked at
        state.db.call(lambda conn: director.update_film(conn, film_id, checks=1))
        monkeypatch.setattr(director, "LOOK_TIMEOUT_S", 0.5)
        hub.portal.call(state.director.shoot, film_id)
        unseen = _until(hub, film_id, lambda f: f["status"] == "ready")
        assert [(s["status"], s["verdict"]) for s in unseen["scenes"]] == [("done", ""), ("done", "")]
        assert unseen["error"].startswith("сцена 2 не проверена") and len(cloud.asked) == before + 1
        # in the person's words (the live check of 2026-12-07: «сцены не проверены: the model «…» did not answer in
        # 120 s» - a local director thought for longer than its 120 s, and the film said so half in English)
        assert "не ответила за 0.5 с" in unseen["error"] and "did not answer" not in unseen["error"], unseen["error"]

        # «Стоп» while the director looks: at once, the scene stays filmed
        monkeypatch.setattr(director, "LOOK_TIMEOUT_S", 120.0)
        hub.portal.call(lambda: state.director.shoot(film_id, only=2))
        _until(hub, film_id, lambda f: f["checking"] == 2)
        stopped = hub.portal.call(state.director.stop, film_id)
        assert (stopped["status"], stopped["error"], stopped["checking"]) == ("ready", "", 0)
        assert stopped["scenes"][1]["status"] == "done" and state.card.holder == ""

        # a director on this computer answers from the card: the film lets it go for the question, keeps it after
        near = SeeingCloud(['{"ok": true}', '{"ok": true}'])
        try:
            use(hub, OpenAICompatProvider("studio-near", near.url, locality="local", api_key="k"))
            state.db.call(lambda conn: director.update_film(conn, film_id, director="studio-near/eye"))
            del held[:]
            seen, video = [], state.visual.video

            async def filmed(spec, client):
                seen.append(state.card.holder)
                return await video(spec, client)

            monkeypatch.setattr(state.visual, "video", filmed)
            hub.portal.call(lambda: state.director.shoot(film_id, only=1))
            _until(hub, film_id, lambda f: f["status"] == "ready")
            hub.portal.call(state.director.shoot, film_id)  # the stale second one
            local = _until(hub, film_id, lambda f: f["status"] == "ready")
            assert [(s["status"], s["verdict"]) for s in local["scenes"]] == [("done", "ok"), ("done", "ok")]
            assert held == [""] * 4 and len(near.asked) == len(near.counts) == 2 and state.card.holder == ""
        finally:
            near.close()
    finally:
        cloud.close()


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_the_best_take_of_a_scene_stays_and_the_others_lie_beside_it(hub, monkeypatch):  # noqa: F811
    """63.1а (DirectorIssues, problem 2): a scene the look rejected to the end kept the take filmed last - not the
    best of the three. Now the look marks each take (0-10) and the scene keeps the one with the highest mark: its
    clip, the prompt it was filmed from, the look's words on it; the next scene goes on from that one. The other
    takes lie beside it (`takes`), and the person may choose one: the scenes that go on from the scene are stale
    then, the joined film forgotten. A take is the scene's while what the video model was given stays: a prompt
    changed by hand forgets them. «Переснять» by hand adds a take; the scene keeps four at most. A take that is not
    the scene's own may be deleted in the Studio, and leaves the list; the cleanup of old pictures leaves them.
    64.7 (problem 241): the takes forgotten came out into the Studio's list as ordinary videos. Now a spare take no
    scene has any use for goes for good: the oldest of five at once, those of a changed scene once it is filmed anew -
    till then they are nowhere to be seen -, the rest with the film. The scene's own clips stay in the Studio."""
    from hub import ffmpeg
    from tests.test_ffmpeg import GREEN, ORANGE, _solid, animated_webp
    from tests.test_visual import FakeDrawSwap, _install

    _install(hub, "film", LTX)
    FakeDrawSwap.filmed = animated_webp([_solid(ORANGE), _solid((200, 120, 40)), _solid(GREEN)], 64, 64)
    program = Path(shutil.which("ffmpeg"))
    monkeypatch.setattr(ffmpeg, "find", lambda _tools: program)
    state = hub.app.state
    filmed, video = [], state.visual.video

    async def watched(spec, client):
        job = await video(spec, client)
        filmed.append((job["id"], spec.get("from_job")))
        return job

    monkeypatch.setattr(state.visual, "video", watched)

    def no(score, prompt):
        return json.dumps({"ok": False, "score": score, "why": "motion", "reason": f"Оценка {score}",
                           "prompt": prompt}, ensure_ascii=False)  # fmt: skip

    cloud = SeeingCloud([no(6, "the second prompt"), no(3, "the third prompt"), no(4, "a fourth, not filmed"),
                         '{"ok": true, "score": 9}'])  # fmt: skip
    try:
        use(hub, OpenAICompatProvider("studio-cloud", cloud.url, locality="cloud", api_key="k"))
        roles(hub, director="studio-cloud/eye")
        film_id = _film_of(hub, PAIR, checks=True)
        hub.portal.call(state.director.shoot, film_id)
        found = _until(hub, film_id, lambda f: f["status"] == "ready")
        first, second, third, next_one = (job for job, _from in filmed)
        one = found["scenes"][0]
        assert one["job_id"] == first  # the old code: the third, filmed last
        assert (one["status"], one["tries"], one["verdict"], one["reason"]) == ("done", 2, "reject", "Оценка 6")
        assert one["prompt"] == PAIR[0]["prompt"]  # the prompt the take that stays was filmed from
        assert [(t["job"], t["score"], t["now"]) for t in one["takes"]] == [
            (first, 6, True), (second, 3, False), (third, 4, False)]  # fmt: skip
        assert [t["prompt"] for t in one["takes"]] == [PAIR[0]["prompt"], "the second prompt", "the third prompt"]
        assert all(t["clip"].endswith(".webp") for t in one["takes"])
        assert filmed[3] == (next_one, first)  # the scene after goes on from the best take
        two = found["scenes"][1]
        assert (two["verdict"], [(t["job"], t["score"], t["now"]) for t in two["takes"]]) == (
            "ok", [(next_one, 9, True)])  # fmt: skip
        kept = state.db.call(director.kept)
        assert {first, second, third, next_one} <= kept  # the cleanup of old pictures leaves the takes
        # (63.1и) the takes beside the scene's own are the film's, no videos of the Studio's list
        listed = {j["id"] for j in hub.get("/v1/visual/jobs").json()["jobs"]}
        assert {first, next_one} <= listed and not {second, third} & listed

        # another take chosen by the person: the scene is that take, what goes on from it is stale
        state.db.call(lambda conn: director.update_film(conn, film_id, file="2026-11/film-x.mp4"))
        assert hub.post(f"/v1/films/{film_id}/scenes/1/take", json={"job": "nosuchjob000"}).status_code == 404
        assert hub.post(f"/v1/films/{film_id}/scenes/9/take", json={"job": third}).status_code == 404
        chosen = hub.post(f"/v1/films/{film_id}/scenes/1/take", json={"job": third})
        assert chosen.status_code == 200, chosen.text
        now = chosen.json()["film"]
        assert (now["scenes"][0]["job_id"], now["scenes"][0]["prompt"], now["scenes"][0]["reason"]) == (
            third, "the third prompt", "Оценка 4")  # fmt: skip
        assert [t["now"] for t in now["scenes"][0]["takes"]] == [False, False, True]
        assert (now["scenes"][0]["status"], now["scenes"][1]["status"], now["file"]) == ("done", "stale", "")
        # the take of the second scene went on from the first take: with another one before it, it is no take of it
        assert now["scenes"][1]["takes"] == []
        window = HubClient("http://127.0.0.1:8765", hub.headers["Authorization"].removeprefix("Bearer "), http=hub)
        back = window.choose_take(film_id, 1, first)["film"]  # as the window asks
        assert [(t["job"], t["now"]) for t in back["scenes"][1]["takes"]] == [(next_one, True)]
        assert back["scenes"][1]["status"] == "done"  # and its clip goes on from the scene before again

        # a take that is not the scene's own is the Studio's to delete; the scene's own is not
        assert hub.delete(f"/v1/visual/jobs/{first}").status_code == 409
        assert hub.delete(f"/v1/visual/jobs/{second}").status_code == 200
        left = hub.get(f"/v1/films/{film_id}").json()["film"]["scenes"][0]
        assert [t["job"] for t in left["takes"]] == [first, third]

        # «Переснять» by hand, the look off: one more take beside the others - four at most
        state.db.call(lambda conn: director.update_film(conn, film_id, checks=0))
        for _ in range(3):
            hub.portal.call(lambda: state.director.shoot(film_id, only=1))
            more = _until(hub, film_id, lambda f: f["status"] == "ready")["scenes"][0]
        fresh = [job for job, _from in filmed[4:]]
        assert [t["job"] for t in more["takes"]] == [third, *fresh] and len(more["takes"]) == director.TAKES
        assert [t["now"] for t in more["takes"]] == [False, False, False, True] and more["job_id"] == fresh[-1]
        assert more["takes"][-1]["score"] is None  # nobody looked at it

        def studio():
            return {j["id"] for j in hub.get("/v1/visual/jobs").json()["jobs"]}

        def here(job_id):
            return hub.get(f"/v1/visual/jobs/{job_id}").status_code == 200

        assert not here(first) and first not in studio()  # the fifth take's place: the old code left it in the list

        # while the film is at work a take is not chosen; a prompt changed by hand forgets the takes
        hub.portal.call(lambda: state.director.shoot(film_id, only=1))
        assert hub.post(f"/v1/films/{film_id}/scenes/1/take", json={"job": third}).status_code == 409
        _until(hub, film_id, lambda f: f["status"] == "ready")
        own, spare = filmed[-1][0], [*fresh]
        edited = hub.put(f"/v1/films/{film_id}/scenes/1", json={"prompt": "another scene altogether"}).json()["film"]
        assert edited["scenes"][0]["takes"] == [] and edited["scenes"][0]["status"] == "stale"
        assert own in studio() and not {*spare} & studio()  # the old code: all of them in the Studio's list
        assert all(here(job) for job in (own, *spare)) and {own, *spare} <= state.db.call(director.kept)
        hub.portal.call(lambda: state.director.shoot(film_id, only=1))  # the changed scene is filmed
        anew = _until(hub, film_id, lambda f: f["status"] == "ready")["scenes"][0]
        assert [(t["job"], t["now"]) for t in anew["takes"]] == [(filmed[-1][0], True)]
        assert not any(here(job) for job in spare) and here(own) and own in studio()
        hub.portal.call(lambda: state.director.shoot(film_id, only=1))
        _until(hub, film_id, lambda f: f["status"] == "ready")
        last, before = filmed[-1][0], filmed[-2][0]
        assert hub.delete(f"/v1/films/{film_id}").status_code == 200
        assert here(last) and last in studio() and not here(before)
    finally:
        cloud.close()


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_description_written_by_hand_is_not_rewritten_by_the_look_without_the_person(hub, monkeypatch):  # noqa: F811
    """63.1б (DirectorIssues, problem 8): the look that rejects a take writes the scene's description anew and films
    by it - and a description the person had written by hand was gone without a question. Now such a scene is not
    filmed anew by itself: it keeps the person's description, says why the take is not good and what the look
    proposes; «Переснять по описанию режиссёра» films it by the proposal - the description is the look's from then
    on, and the next look may change it as any other. A description nobody touched is rewritten as before."""
    from hub import ffmpeg
    from tests.test_ffmpeg import GREEN, ORANGE, _solid, animated_webp
    from tests.test_visual import FakeDrawSwap, _install

    _install(hub, "film", LTX)
    FakeDrawSwap.filmed = animated_webp([_solid(ORANGE), _solid((200, 120, 40)), _solid(GREEN)], 64, 64)
    program = Path(shutil.which("ffmpeg"))
    monkeypatch.setattr(ffmpeg, "find", lambda _tools: program)
    state = hub.app.state
    no = json.dumps({**NO, "score": 4}, ensure_ascii=False)
    cloud = SeeingCloud([no, '{"ok": true}', '{"ok": true}', no, '{"ok": true}'])
    try:
        use(hub, OpenAICompatProvider("studio-cloud", cloud.url, locality="cloud", api_key="k"))
        roles(hub, director="studio-cloud/eye")
        window = HubClient("http://127.0.0.1:8765", hub.headers["Authorization"].removeprefix("Bearer "), http=hub)
        film_id = _film_of(hub, PAIR, checks=True)
        mine = "a brass lamp on my grandfather's desk, the camera pushes in slowly"
        assert window.update_scene(film_id, 1, {"prompt": mine})["film"]["scenes"][0]["prompt"] == mine
        window.shoot_film(film_id)
        found = _until(hub, film_id, lambda f: f["status"] == "ready")
        one = found["scenes"][0]
        assert one["prompt"] == mine  # the old code: the look's prompt, and the scene filmed anew by it
        assert [v["prompt"] for v in FakeDrawSwap.video] == [mine, PAIR[1]["prompt"]]  # one take, not two
        assert (one["status"], one["tries"], one["verdict"], one["reason"]) == ("done", 0, "reject", NO["reason"])
        assert (one["proposed"], one["edited"]) == (NO["prompt"], True) and found["error"] == ""
        assert found["scenes"][1]["verdict"] == "ok" and found["scenes"][1]["edited"] is False

        # the person's «да»: the scene is filmed by what the look proposed, and the description is the look's now
        with pytest.raises(HubError, match="ничего не предлагал"):
            window.shoot_proposed(film_id, 2)
        window.shoot_proposed(film_id, 1)
        again = _until(hub, film_id, lambda f: f["status"] == "ready")
        one = again["scenes"][0]
        assert FakeDrawSwap.video[-1]["prompt"] == NO["prompt"] and len(FakeDrawSwap.video) == 3
        assert (one["prompt"], one["edited"], one["proposed"], one["verdict"]) == (NO["prompt"], False, "", "ok")

        # a description nobody touched: the look rewrites it and films anew, as before
        window.shoot_film(film_id)  # the second scene, stale after the first
        usual = _until(hub, film_id, lambda f: f["status"] == "ready")["scenes"][1]
        assert (usual["prompt"], usual["tries"], usual["verdict"], usual["proposed"]) == (NO["prompt"], 1, "ok", "")

        # what the look proposed is of the scene as it was: another change by hand forgets it
        state.db.call(lambda conn: director.update_scene(conn, film_id, 2, proposed="an old proposal"))
        changed = window.update_scene(film_id, 2, {"seconds": 2})["film"]["scenes"][1]
        assert (changed["proposed"], changed["edited"]) == ("", False)  # its description was not touched
    finally:
        cloud.close()


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_filmed_scene_is_looked_at_without_being_filmed_anew(hub, monkeypatch):  # noqa: F811
    """63.1в (DirectorIssues, recommendation Д): «Проверить сцену» - the director's model looks at a scene already
    filmed and says whether the take stays, its mark and why not. Nothing is filmed anew: what the look would film
    by is the scene's `proposed`, the person's to film by. The film is at work meanwhile, the scene being looked at
    named; «Стоп» ends the look and leaves the scene as it was. A scene not filmed, no such scene, no director's
    model - refused in words. The look's cost is the film's; the film's own switch «Проверять сцены» may be off."""
    from hub import ffmpeg
    from tests.test_ffmpeg import GREEN, ORANGE, _solid, animated_webp
    from tests.test_visual import FakeDrawSwap, _install

    _install(hub, "film", LTX)
    FakeDrawSwap.filmed = animated_webp([_solid(ORANGE), _solid((200, 120, 40)), _solid(GREEN)], 64, 64)
    program = Path(shutil.which("ffmpeg"))
    monkeypatch.setattr(ffmpeg, "find", lambda _tools: program)
    state = hub.app.state
    cloud = SeeingCloud([json.dumps({**NO, "score": 4}, ensure_ascii=False), '{"ok": true, "score": 8}'])
    try:
        use(hub, OpenAICompatProvider("studio-cloud", cloud.url, locality="cloud", api_key="k"))
        window = HubClient("http://127.0.0.1:8765", hub.headers["Authorization"].removeprefix("Bearer "), http=hub)
        film_id = _film_of(hub, PAIR)  # «Проверять сцены» is off: nobody looks while it is filmed
        window.shoot_film(film_id)
        filmed = _until(hub, film_id, lambda f: f["status"] == "ready")
        assert [s["verdict"] for s in filmed["scenes"]] == ["", ""] and cloud.asked == []

        refused = hub.post(f"/v1/films/{film_id}/scenes/1/look")
        assert refused.status_code == 422 and "Режиссёр" in refused.json()["detail"]  # the old code: 404, no such way
        roles(hub, director="studio-cloud/eye")
        began = hub.post(f"/v1/films/{film_id}/scenes/1/look")
        assert began.status_code == 200, began.text
        assert (began.json()["film"]["status"], began.json()["film"]["checking"]) == ("filming", 1)
        with pytest.raises(HubError, match="фильм занят"):
            window.look_scene(film_id, 2)
        looked = _until(hub, film_id, lambda f: f["status"] == "ready")
        one = looked["scenes"][0]
        assert (one["status"], one["verdict"], one["reason"], one["tries"]) == ("done", "reject", NO["reason"], 0)
        assert (one["prompt"], one["proposed"]) == (PAIR[0]["prompt"], NO["prompt"])  # proposed, not filmed by
        assert [t["score"] for t in one["takes"]] == [4] and one["job_id"] == filmed["scenes"][0]["job_id"]
        assert len(FakeDrawSwap.video) == 2 and looked["tokens"] == 920 + 320 and looked["error"] == ""
        assert (looked["checking"], looked["scenes"][1]["status"]) == (0, "done")  # nothing else has changed
        assert state.card.holder == ""
        shown = [part["image_url"]["url"] for part in cloud.asked[0]["messages"][1]["content"][1:]]
        assert len(shown) == 4 and "Лампа на столе" in cloud.asked[0]["messages"][1]["content"][0]["text"]

        good = _until(hub, window.look_scene(film_id, 2)["film"]["id"], lambda f: f["status"] == "ready")
        assert [(s["verdict"], s["proposed"]) for s in good["scenes"]] == [("reject", NO["prompt"]), ("ok", "")]
        assert good["scenes"][1]["takes"][0]["score"] == 8

        # «Стоп» while the director looks: at once, and the scene is as it was
        window.look_scene(film_id, 1)
        _until(hub, film_id, lambda f: f["checking"] == 1)
        stopped = window.stop_film(film_id)["film"]
        assert (stopped["status"], stopped["error"], stopped["checking"]) == ("ready", "", 0)
        assert (stopped["scenes"][0]["verdict"], stopped["scenes"][0]["proposed"]) == ("reject", NO["prompt"])

        # what cannot be looked at is said
        assert hub.post(f"/v1/films/{film_id}/scenes/7/look").status_code == 404
        window.update_scene(film_id, 2, {"prompt": "another scene"})  # stale: its clip is of the scene as it was
        with pytest.raises(HubError, match="не снята"):
            window.look_scene(film_id, 2)
    finally:
        cloud.close()


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_films_look_may_only_mark_the_scenes_and_a_take_says_how_long_it_took(hub, monkeypatch):  # noqa: F811
    """63.1г (DirectorIssues, problem 3): a strict look made a film three times as long to shoot, and the window
    could say neither how long the retakes had taken nor leave them out. Now the film has a choice beside its
    switch: the look films a bad take anew (as before) or only marks it - then nothing is filmed twice, the scene
    says why its take is not good and what the look proposes, and the card stays the film's while a cloud director
    looks. Each take says how long it took to film: the window adds up what the retakes cost."""
    from hub import ffmpeg
    from tests.test_ffmpeg import GREEN, ORANGE, _solid, animated_webp
    from tests.test_visual import FakeDrawSwap, _install

    _install(hub, "film", LTX)
    FakeDrawSwap.filmed = animated_webp([_solid(ORANGE), _solid((200, 120, 40)), _solid(GREEN)], 64, 64)
    program = Path(shutil.which("ffmpeg"))
    monkeypatch.setattr(ffmpeg, "find", lambda _tools: program)
    state = hub.app.state
    held, complete = [], state.judge.complete

    async def watched(*args, **kwargs):
        held.append(state.card.holder)
        return await complete(*args, **kwargs)

    monkeypatch.setattr(state.judge, "complete", watched)
    no = json.dumps({**NO, "score": 4}, ensure_ascii=False)
    cloud = SeeingCloud([no, '{"ok": true}', no, '{"ok": true}', '{"ok": true}'])
    try:
        use(hub, OpenAICompatProvider("studio-cloud", cloud.url, locality="cloud", api_key="k"))
        roles(hub, director="studio-cloud/eye")
        window = HubClient("http://127.0.0.1:8765", hub.headers["Authorization"].removeprefix("Bearer "), http=hub)
        film_id = _film_of(hub, PAIR, checks=True)
        window.update_film(film_id, {"retakes": False})
        window.shoot_film(film_id)
        found = _until(hub, film_id, lambda f: f["status"] == "ready")
        assert [v["prompt"] for v in FakeDrawSwap.video] == [s["prompt"] for s in PAIR]  # the old code: three takes
        one = found["scenes"][0]
        assert (one["status"], one["tries"], one["verdict"], one["reason"]) == ("done", 0, "reject", NO["reason"])
        assert (one["prompt"], one["proposed"]) == (PAIR[0]["prompt"], NO["prompt"]) and found["error"] == ""
        assert found["retakes"] is False and found["scenes"][1]["verdict"] == "ok"
        assert held == ["studio"] * 4  # a cloud's answer: the card stays the film's, as with retakes
        assert all(t["took"] > 0 for s in found["scenes"] for t in s["takes"])

        # the choice put back: a bad take is filmed anew, and both takes say how long they took
        assert window.update_film(film_id, {"retakes": True})["film"]["retakes"] is True
        window.shoot_film(film_id, 1)
        again = _until(hub, film_id, lambda f: f["status"] == "ready")["scenes"][0]
        assert (again["tries"], again["verdict"], again["prompt"]) == (1, "ok", NO["prompt"])
        assert len(again["takes"]) == 3 and all(t["took"] > 0 for t in again["takes"])

        # a film begun says the choice at once; said nothing of it - the look films anew
        made = window.new_film({"idea": "Ролик о лампе", "seconds": 15, "retakes": False})["film"]
        assert made["retakes"] is False and window.new_film({"idea": "Ещё", "seconds": 15})["film"]["retakes"] is True
    finally:
        cloud.close()


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_scene_is_written_anew_by_the_persons_wish_in_their_own_words(hub, monkeypatch):  # noqa: F811
    """63.1д (DirectorIssues, recommendation И): a scene's description is English, for the video model - to change
    the scene the person had to write English. Now they say what to change, in their own language, and the
    director's model writes the scene anew: its description and what happens in it. The scene is stale then, as
    after a change by hand - the scenes that go on from it too - and its description is the person's: the look does
    not rewrite it. The director is told the film's idea, the scene as it is and the wish; an answer that is no
    scene is asked once more; what did not come out is the film's error, and the scene stays; «Стоп» lets the
    director go. No wish, no such scene, no director's model - refused in words."""
    from hub import ffmpeg
    from tests.test_ffmpeg import GREEN, ORANGE, _solid, animated_webp
    from tests.test_visual import FakeDrawSwap, _install

    _install(hub, "film", LTX)
    FakeDrawSwap.filmed = animated_webp([_solid(ORANGE), _solid((200, 120, 40)), _solid(GREEN)], 64, 64)
    program = Path(shutil.which("ffmpeg"))
    monkeypatch.setattr(ffmpeg, "find", lambda _tools: program)
    anew = {"words": "Лампа мигает дважды", "prompt": "The lamp blinks twice, then glows steadily; the camera holds"}
    cloud = SeeingCloud(["I would make it blink.", json.dumps(anew, ensure_ascii=False)])
    try:
        use(hub, OpenAICompatProvider("studio-cloud", cloud.url, locality="cloud", api_key="k"))
        window = HubClient("http://127.0.0.1:8765", hub.headers["Authorization"].removeprefix("Bearer "), http=hub)
        film_id = _film_of(hub, PAIR)
        window.shoot_film(film_id)
        _until(hub, film_id, lambda f: f["status"] == "ready")
        wish = {"wish": "Пусть лампа мигнёт дважды"}

        refused = hub.post(f"/v1/films/{film_id}/scenes/1/rewrite", json=wish)
        assert refused.status_code == 422 and "Режиссёр" in refused.json()["detail"]  # the old code: 404, no such way
        roles(hub, director="studio-cloud/eye")
        began = hub.post(f"/v1/films/{film_id}/scenes/1/rewrite", json=wish)
        assert began.status_code == 200, began.text
        assert (began.json()["film"]["status"], began.json()["film"]["checking"]) == ("writing", 1)
        with pytest.raises(HubError, match="фильм занят"):
            window.rewrite_scene(film_id, 2, "Иначе")
        found = _until(hub, film_id, lambda f: f["status"] == "ready")
        one, two = found["scenes"]
        assert (one["prompt"], one["words"]) == (anew["prompt"], anew["words"])
        assert (one["status"], one["edited"], one["takes"], two["status"]) == ("stale", True, [], "stale")
        assert (found["error"], found["checking"], found["tokens"]) == ("", 0, 2 * 920)
        system, asked = cloud.asked[0]["messages"][0]["content"], cloud.asked[0]["messages"][1]["content"]
        said = asked if isinstance(asked, str) else asked[0]["text"]
        assert "Пусть лампа мигнёт дважды" in said and PAIR[0]["prompt"] in said and "Ролик о лампе" in said
        assert "Begin with the motion" in system and '"prompt"' in system and '"words"' in system
        assert "That is not the JSON" in cloud.asked[1]["messages"][-1]["content"]  # asked once more

        # the director did not answer: the film says so, the scene stays as it was
        monkeypatch.setattr(director, "WRITE_TIMEOUT_S", 0.5)
        window.rewrite_scene(film_id, 2, "Пусть свет будет холоднее")
        silent = _until(hub, film_id, lambda f: f["status"] == "ready")
        assert silent["error"].startswith("сцена 2 не переписана")
        assert silent["scenes"][1]["prompt"] == PAIR[1]["prompt"]

        # «Стоп» lets the director go, with no error
        monkeypatch.setattr(director, "WRITE_TIMEOUT_S", 120.0)
        window.rewrite_scene(film_id, 2, "Пусть свет будет холоднее")
        _until(hub, film_id, lambda f: f["checking"] == 2)
        stopped = window.stop_film(film_id)["film"]
        assert (stopped["status"], stopped["error"], stopped["checking"]) == ("ready", "", 0)

        assert hub.post(f"/v1/films/{film_id}/scenes/1/rewrite", json={"wish": "   "}).status_code == 422
        assert hub.post(f"/v1/films/{film_id}/scenes/9/rewrite", json=wish).status_code == 404
    finally:
        cloud.close()


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_the_sound_switch_may_leave_the_filmed_scenes_to_be_filmed_anew(hub, monkeypatch):  # noqa: F811
    """63.1ж (DirectorIssues, problem 13): «Со звуком» acts on the scenes filmed after it - a film switched to
    silent kept its scenes with sound until each was filmed anew by hand. Now the switch may say so itself
    (`reshoot`): the scenes filmed are stale then, their takes forgotten, the joined film too - «Продолжить» films
    them as the switch says. Without it the scenes stay, as before; the switch not changed leaves them too."""
    from hub import ffmpeg
    from tests.test_ffmpeg import GREEN, ORANGE, _solid, animated_webp
    from tests.test_visual import FakeDrawSwap, _install

    _install(hub, "film", LTX)
    FakeDrawSwap.filmed = animated_webp([_solid(ORANGE), _solid((200, 120, 40)), _solid(GREEN)], 64, 64)
    program = Path(shutil.which("ffmpeg"))
    monkeypatch.setattr(ffmpeg, "find", lambda _tools: program)
    window = HubClient("http://127.0.0.1:8765", hub.headers["Authorization"].removeprefix("Bearer "), http=hub)
    film_id = _film_of(hub, PAIR)
    window.shoot_film(film_id)
    _until(hub, film_id, lambda f: f["status"] == "ready")
    hub.app.state.db.call(lambda conn: director.update_film(conn, film_id, file="2026-11/film-x.mp4"))

    kept = window.update_film(film_id, {"sound": False})["film"]  # as before: the scenes filmed stay
    assert [s["status"] for s in kept["scenes"]] == ["done", "done"] and kept["sound"] is False
    same = window.update_film(film_id, {"sound": False, "reshoot": True})["film"]  # nothing has changed: they stay
    assert [s["status"] for s in same["scenes"]] == ["done", "done"] and same["file"] == "2026-11/film-x.mp4"
    anew = window.update_film(film_id, {"sound": True, "reshoot": True})["film"]
    assert [s["status"] for s in anew["scenes"]] == ["stale", "stale"]  # the old code: done - the word was not heard
    assert (anew["sound"], anew["file"], [s["takes"] for s in anew["scenes"]]) == (True, "", [[], []])
    window.shoot_film(film_id)  # «Продолжить» films them, as the switch says now
    again = _until(hub, film_id, lambda f: f["status"] == "ready")
    assert [s["status"] for s in again["scenes"]] == ["done", "done"] and len(FakeDrawSwap.video) == 4


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_scene_that_goes_on_does_not_show_the_frame_before_it_twice(hub, monkeypatch, tmp_path):  # noqa: F811
    """63.1л (DirectorIssues, problem 7: «двоящийся кадр на стыке сцен»; measured on the stand's films of 2026-11,
    cut to cut: at each joint of a «продолжение» the frames differed by a constant 1.2-1.4 where the scenes' own
    frames differed by 2.7-5). A scene that goes on is given the last frame of the scene before and begins with it:
    joined cut to cut, that picture stood for two frames at every such joint. Now the join looks at each such joint -
    the clip's first frame against the frame it went on from - and leaves the repeated frame out: the film is that
    one frame shorter, its sound's plan counts the scene so. A scene that begins with another picture is joined
    whole; a film joined with a cross-fade is not looked at - the fade blends the two frames."""
    from hub import ffmpeg
    from tests.test_ffmpeg import BLUE, GREEN, ORANGE, _frames_of, _near, _solid, animated_webp
    from tests.test_visual import FakeDrawSwap, _install

    _install(hub, "film", LTX)
    program = Path(shutil.which("ffmpeg"))
    monkeypatch.setattr(ffmpeg, "find", lambda _tools: program)
    state = hub.app.state
    mid, plum = (200, 120, 40), (120, 30, 110)
    clips = {
        "a lamp": [ORANGE, mid, GREEN],  # the first scene ends on green ...
        "it lights": [GREEN, plum, BLUE],  # ... the second goes on from that very frame ...
        "it dims": [ORANGE, mid, GREEN],  # ... the third begins with another picture: the model moved at once
    }
    video = state.visual.video

    async def filmed(spec, client):  # each scene's clip, as its video model would film it
        FakeDrawSwap.filmed = animated_webp([_solid(c) for c in clips[spec["prompt"]]], 64, 64)
        return await video(spec, client)

    monkeypatch.setattr(state.visual, "video", filmed)
    film_id = _film_of(hub, [
        {"mode": "picture", "words": "Лампа", "prompt": "a lamp", "frames": 25},
        {"mode": "continue", "words": "Свет", "prompt": "it lights", "frames": 25},
        {"mode": "continue", "words": "Гаснет", "prompt": "it dims", "frames": 25}])  # fmt: skip
    window = HubClient("http://127.0.0.1:8765", hub.headers["Authorization"].removeprefix("Bearer "), http=hub)
    window.shoot_film(film_id)
    _until(hub, film_id, lambda f: f["status"] == "ready")

    def colours(name):
        from PySide6.QtGui import QImage

        (tmp_path / f"{name}.mp4").write_bytes(window.film_file(film_id))
        frames = _frames_of(program, tmp_path / f"{name}.mp4", tmp_path / name)
        return [(lambda p: (p.red(), p.green(), p.blue()))(QImage(str(f)).pixelColor(32, 32)) for f in frames]

    window.join_film(film_id, 0)
    assert _until(hub, film_id, lambda f: f["status"] == "ready")["error"] == ""
    cut = colours("cut")
    wanted = [ORANGE, mid, GREEN, plum, BLUE, ORANGE, mid, GREEN]  # green once: the old code - nine frames, twice
    assert len(cut) == len(wanted) and all(_near(got, c) for got, c in zip(cut, wanted, strict=True)), cut


def test_a_shooting_begun_says_who_else_holds_the_card(hub, monkeypatch):  # noqa: F811
    """63.1з (DirectorIssues, recommendation Н2): the hub knows when another program holds the graphics card - a
    game, another program's model - and a model's trial waits for it by name; a film's shooting and a video of the
    Studio's began at once and said nothing, and the clip might not come out for want of memory. Now the answer to
    «Снять» names that program and what it holds (`card`) - the window says it; the shooting begins all the same,
    it is the person's to decide. Nobody else on the card - nothing is said."""
    from tests.test_visual import CLIP_PLAN, _install, _wait

    _install(hub, "film", LTX)
    _install(hub, "clip", CLIP_PLAN)
    state = hub.app.state
    film_id = _film_of(hub, PAIR[:1])
    other = {"kind": "model", "name": "llama-server", "gib": 15.8}
    monkeypatch.setattr(state.card, "other", lambda: other)
    began = hub.post(f"/v1/films/{film_id}/shoot")
    assert began.status_code == 200 and began.json()["film"]["status"] == "filming"
    assert began.json().get("card") == other  # the old code: no word of it
    _until(hub, film_id, lambda f: f["status"] == "ready")
    video = hub.post("/v1/visual/videos", json={"prompt": "it runs", "model": "clip", "seconds": 1})
    assert video.status_code == 200 and video.json()["card"] == other
    _wait(hub, video.json()["job"]["id"], "done")

    monkeypatch.setattr(state.card, "other", lambda: None)
    assert hub.post(f"/v1/films/{film_id}/shoot", json={"scene": 1}).json()["card"] is None
    _until(hub, film_id, lambda f: f["status"] == "ready")
    quiet = hub.post("/v1/visual/videos", json={"prompt": "it runs", "model": "clip", "seconds": 1})
    assert quiet.json()["card"] is None
    _wait(hub, quiet.json()["job"]["id"], "done")


TRIO = [*PAIR, {"mode": "continue", "words": "Лампа гаснет", "prompt": "the lamp dims slowly", "frames": 25}]


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_director_on_this_computer_thinks_shorter_and_one_silent_look_stops_no_other(hub, monkeypatch):  # noqa: F811
    """М4 (the live check of 2026-12-07): a director's model on this computer thought over the second scene for
    longer than LOOK_TIMEOUT_S - the look stopped there, and no scene after it was looked at. Now such a director is
    asked to think less («low») within LOOK_TOKENS (llama.cpp counts the reasoning in it); a scene it says nothing of
    in time - or answers not in the form asked, as an answer cut by that length is - is «не проверена», and the next
    one is looked at. Two such in a row - the rest is not looked at, as before. What the answers not in the form
    asked cost is the film's too."""
    from hub import ffmpeg
    from tests.test_ffmpeg import GREEN, ORANGE, _solid, animated_webp
    from tests.test_visual import FakeDrawSwap, _install

    _install(hub, "film", LTX)
    FakeDrawSwap.filmed = animated_webp([_solid(ORANGE), _solid((200, 120, 40)), _solid(GREEN)], 64, 64)
    program = Path(shutil.which("ffmpeg"))
    monkeypatch.setattr(ffmpeg, "find", lambda _tools: program)
    monkeypatch.setattr(director, "LOOK_TIMEOUT_S", 2.0)
    state = hub.app.state
    near = SeeingCloud(['{"ok": true}', None, '{"ok": true}'])  # silent over the second scene
    try:
        use(hub, OpenAICompatProvider("studio-near", near.url, locality="local", api_key="k"))
        roles(hub, director="studio-near/eye")
        film_id = _film_of(hub, TRIO, checks=True)
        hub.portal.call(state.director.shoot, film_id)
        found = _until(hub, film_id, lambda f: f["status"] == "ready")
        assert [(s["status"], s["verdict"]) for s in found["scenes"]] == [
            ("done", "ok"), ("done", ""), ("done", "ok")]  # the old code: the third one not looked at  # fmt: skip
        assert len(near.asked) == 3 and found["checking"] == 0
        assert found["error"] == "сцена 2 не проверена: модель «Eye» не ответила за 2 с", found["error"]
        assert [(a["reasoning_effort"], a["max_tokens"]) for a in near.asked] == [("low", director.LOOK_TOKENS)] * 3
        assert found["tokens"] == 2 * 920 + len(near.counts) * 320

        # an answer cut by the length (no JSON, asked once more - no JSON again), then a silence: two in a row
        near.answers[:] = ["Сначала посмотрю на кадры…", "Кадр первый: лампа…", None, '{"ok": true}']
        again = _film_of(hub, TRIO, checks=True)
        hub.portal.call(state.director.shoot, again)
        off = _until(hub, again, lambda f: f["status"] == "ready")
        assert [(s["status"], s["verdict"]) for s in off["scenes"]] == [("done", "")] * 3
        assert len(near.asked) == 3 + 3 and near.answers == ['{"ok": true}']  # the third scene: not asked
        assert off["error"] == "сцены не проверены: модель «Eye» не ответила за 2 с", off["error"]
        # the two answers not in the form asked were paid for, and the counts before them
        assert off["tokens"] == 2 * 920 + 2 * 320
    finally:
        near.close()


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_director_on_this_computer_looks_at_the_scenes_together(hub, monkeypatch):  # noqa: F811
    """64.5в: a director on this computer and the video model take turns on one card, and after each scene the one was
    unloaded for the other - 27 % of a film's shooting, measured. Now the scenes nothing goes on from are looked at
    together once all are filmed, the rejected ones filmed anew together and looked at again; a scene the next one goes
    on from is looked at before the next is filmed. A director in the cloud takes no card: it looks after each."""
    from hub import ffmpeg
    from tests.test_ffmpeg import GREEN, ORANGE, _solid, animated_webp
    from tests.test_visual import FakeDrawSwap, _install

    _install(hub, "film", LTX)
    FakeDrawSwap.filmed = animated_webp([_solid(ORANGE), _solid((200, 120, 40)), _solid(GREEN)], 64, 64)
    program = Path(shutil.which("ffmpeg"))
    monkeypatch.setattr(ffmpeg, "find", lambda _tools: program)
    state, video, order = hub.app.state, hub.app.state.visual.video, []
    scenes = [{"mode": "text", "words": f"Сцена {n}", "prompt": f"scene {n}", "frames": 25} for n in (1, 2, 3)]
    scenes.append({"mode": "continue", "words": "Сцена 4", "prompt": "scene 4", "frames": 25})
    yes, no = '{"ok": true, "score": 8}', json.dumps({**NO, "score": 3, "prompt": "scene 2 anew"}, ensure_ascii=False)

    def shot(locality, answers):
        director_, asked = SeeingCloud(answers), []
        try:
            use(hub, OpenAICompatProvider(f"studio-{locality}", director_.url, locality=locality, api_key="k"))
            film_id = _film_of(hub, scenes, checks=True, director=f"studio-{locality}/eye")

            async def watched(spec, client):
                order.append((spec["prompt"], len(director_.asked)))  # what is filmed, after how many looks
                return await video(spec, client)

            monkeypatch.setattr(state.visual, "video", watched)
            order.clear()
            hub.portal.call(state.director.shoot, film_id)
            found = _until(hub, film_id, lambda f: f["status"] == "ready")
            asked.extend(director_.asked)
        finally:
            director_.close()
        assert [(s["status"], s["verdict"], s["tries"]) for s in found["scenes"]] == [
            ("done", "ok", 0), ("done", "ok", 1), ("done", "ok", 0), ("done", "ok", 0)], found["error"]  # fmt: skip
        assert len(asked) == 5 and found["scenes"][1]["prompt"] == "scene 2 anew" and state.card.holder == ""
        return list(order)

    assert shot("local", [yes, yes, no, yes, yes]) == [
        ("scene 1", 0), ("scene 2", 0), ("scene 3", 0), ("scene 4", 1), ("scene 2 anew", 4)]  # fmt: skip
    assert shot("cloud", [yes, no, yes, yes, yes]) == [
        ("scene 1", 0), ("scene 2", 1), ("scene 2 anew", 2), ("scene 3", 3), ("scene 4", 4)]  # fmt: skip


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_unload_while_the_director_on_this_computer_looks_stops_the_film(hub, monkeypatch):  # noqa: F811
    """The Studio's audit, Б5: for the look of a director's model that runs on this computer the film lets the card
    go - its answer comes from the card. «Выгрузить» pressed in that time found nobody holding the card and nobody to
    stop: the look ended, the film kept the card again and the next scene - the person's own action, as the film was
    begun by them - took the card back: the film went on filming on the card the person had just asked for. Now the
    film lent the card, not left it: «Выгрузить» stops it as between two scenes."""
    from app.hub_client import HubClient
    from hub import ffmpeg
    from tests.test_ffmpeg import GREEN, ORANGE, _solid, animated_webp
    from tests.test_visual import FakeDrawSwap, _install

    _install(hub, "film", LTX)
    FakeDrawSwap.filmed = animated_webp([_solid(ORANGE), _solid((200, 120, 40)), _solid(GREEN)], 64, 64)
    program = Path(shutil.which("ffmpeg"))
    monkeypatch.setattr(ffmpeg, "find", lambda _tools: program)
    monkeypatch.setattr(director, "LOOK_TIMEOUT_S", 3.0)
    state = hub.app.state
    near = SeeingCloud([])  # the director's model on this computer: it looks, and has said nothing yet
    try:
        use(hub, OpenAICompatProvider("studio-near", near.url, locality="local", api_key="k"))
        roles(hub, director="studio-near/eye")
        film_id = _film_of(hub, PAIR, checks=True)
        client = HubClient("http://127.0.0.1:8765", hub.headers["Authorization"].removeprefix("Bearer "), http=hub)
        client.shoot_film(film_id)  # the person's own, in the Studio
        deadline = time.monotonic() + 20
        while not near.asked:
            assert time.monotonic() < deadline, "the director was not asked"
            time.sleep(0.02)
        assert state.card.holder == ""  # let go for the question
        assert hub.post("/v1/models/unload").status_code == 200
        stopped = _until(hub, film_id, lambda f: f["status"] == "ready")
        assert (stopped["error"], stopped["checking"]) == ("", 0)
        assert [s["status"] for s in stopped["scenes"]] == ["done", "new"]  # the scene filmed stays filmed
        assert len(FakeDrawSwap.video) == 1  # the old code: the second scene filmed on the card the person asked for
        assert state.card.given and state.card.holder == ""
        assert hub.post("/v1/gpu/continue").status_code == 200
    finally:
        near.close()


def test_a_films_look_at_its_scenes_is_a_switch_and_a_scene_keeps_what_the_look_said(hub):  # noqa: F811
    """51.1: a film's scenes are looked at once filmed - its own switch, on from the start, set through the hub; a
    scene keeps what the look said of it (the verdict, the reason, how many times it was filmed anew, the guidance
    asked for) - until the scene is changed by hand: then it is another scene. A hub that restarts mid-look leaves
    no scene «being looked at»."""
    from app.hub_client import HubClient
    from tests.test_visual import _install

    _install(hub, "film", LTX)
    client = HubClient("http://127.0.0.1:8765", hub.headers["Authorization"].removeprefix("Bearer "), http=hub)
    made = client.new_film({"idea": "Ролик о лампе", "seconds": 15})["film"]
    assert made["checks"] is True and made["checking"] == 0
    assert client.new_film({"idea": "Без проверки", "seconds": 15, "checks": False})["film"]["checks"] is False
    film_id, db = made["id"], hub.app.state.db
    assert client.update_film(film_id, {"checks": False})["film"]["checks"] is False
    assert client.update_film(film_id, {"idea": "Ролик о латунной лампе"})["film"]["checks"] is False  # not named
    assert client.update_film(film_id, {"checks": True})["film"]["checks"] is True

    db.call(lambda conn: director.set_scenes(conn, film_id, SCENES))
    db.call(lambda conn: director.update_film(conn, film_id, status="ready"))
    assert [(s["tries"], s["verdict"], s["reason"], s["cfg"]) for s in client.film(film_id)["film"]["scenes"]] == [
        (0, "", "", None)] * 3  # fmt: skip
    db.call(lambda conn: director.update_scene(conn, film_id, 1, tries=2, verdict="reject", cfg=4.5,
                                               reason="лампа другого цвета"))  # fmt: skip
    kept = client.update_scene(film_id, 1, {"words": "Лампа на столе, утро"})["film"]["scenes"][0]  # the words alone
    assert (kept["tries"], kept["verdict"], kept["reason"], kept["cfg"]) == (2, "reject", "лампа другого цвета", 4.5)
    anew = client.update_scene(film_id, 1, {"prompt": "a brass lamp on a desk, the camera orbits"})["film"]["scenes"][0]
    assert (anew["tries"], anew["verdict"], anew["reason"], anew["cfg"]) == (0, "", "", None)

    db.call(lambda conn: director.update_film(conn, film_id, status="filming", checking=2))
    hub.portal.call(hub.app.state.director.start)  # the hub comes up again
    after = client.film(film_id)["film"]
    assert (after["status"], after["checking"], after["checks"]) == ("ready", 0, True)


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_film_is_written_filmed_and_joined_with_sound(hub, monkeypatch, tmp_path):  # noqa: F811
    """52.6: a film whose video model films with sound - the director is asked what is heard in each scene and its
    answer kept; a scene is filmed with that sound (the engine asked for a WebM, the words after the prompt), the
    scenes joined into a film with sound (a real ffmpeg). What is heard changed by hand - the scene is stale; the
    film's «Со звуком» off - its scenes are filmed silent. A film whose model films no sound is asked nothing."""
    from app.hub_client import HubClient
    from hub import ffmpeg
    from tests.test_ffmpeg import _clip_with_sound, _said
    from tests.test_visual import FakeDrawSwap, _install

    system, _prompt, form = director.question("Гроза над городом", 10, "wide", ["text"], False, sound=True)
    assert '"sound": "..."' in form and "what is heard" in system
    system, _prompt, form = director.question("Гроза над городом", 10, "wide", ["text"], False)
    assert '"sound"' not in form and "what is heard" not in system
    board = {"scenes": [
        {"mode": "text", "seconds": 5, "words": "Дождь", "prompt": "rain falls on a street", "sound": " heavy  rain "},
        {"mode": "text", "seconds": 5, "words": "Молния", "prompt": "lightning over the roofs"}]}  # fmt: skip
    read = director.reader(clip=CLIP, modes=["text"], photo=False, seconds=10, sound=True)
    assert [s["sound_words"] for s in read(json.dumps(board))["scenes"]] == ["heavy rain", ""]
    silent = director.reader(clip=CLIP, modes=["text"], photo=False, seconds=10)
    assert [s["sound_words"] for s in silent(json.dumps(board))["scenes"]] == ["", ""]

    program = Path(shutil.which("ffmpeg"))
    monkeypatch.setattr(ffmpeg, "find", lambda _tools: program)
    files = [
        {"role": role, "repo": "test/Film-GGUF", "path": name, "size": 1, "at": str(tmp_path / name)}
        for role, name in (("diffusion-model", "film.gguf"), ("audio-vae", "film_audio_vae.safetensors"))
    ]
    for f in files:
        Path(f["at"]).write_bytes(b"x")
    _install(hub, "film", LTX, files)
    loud = tmp_path / "loud.webm"
    _clip_with_sound(program, loud, 121)
    FakeDrawSwap.filmed = loud.read_bytes()
    cloud = SeeingCloud([json.dumps(board, ensure_ascii=False)])
    try:
        use(hub, OpenAICompatProvider("studio-cloud", cloud.url, locality="cloud", api_key="k"))
        roles(hub, director="studio-cloud/eye")
        client = HubClient("http://127.0.0.1:8765", hub.headers["Authorization"].removeprefix("Bearer "), http=hub)
        media = hub.app.state.visual.media
        made = client.new_film({"idea": "Гроза над городом", "seconds": 10, "checks": False})["film"]
        film_id = made["id"]
        assert made["sound"] is True
        client.write_film(film_id)
        written = _until(hub, film_id, lambda f: f["status"] == "ready")
        assert [s["sound_words"] for s in written["scenes"]] == ["heavy rain", ""]
        assert "what is heard" in json.dumps(cloud.asked[0]["messages"][0])

        client.shoot_film(film_id)
        shot = _until(hub, film_id, lambda f: f["status"] == "ready" and all(s["status"] == "done"
                                                                              for s in f["scenes"]))  # fmt: skip
        asked = FakeDrawSwap.video[-2:]
        assert [a["output_format"] for a in asked] == ["webm", "webm"]
        assert [a["prompt"] for a in asked] == ["rain falls on a street Sound: heavy rain", "lightning over the roofs"]
        assert all(s["clip"].endswith(".webm") for s in shot["scenes"])
        client.join_film(film_id)
        joined = _until(hub, film_id, lambda f: f["status"] == "ready" and f["file"])
        assert "Audio: aac" in _said(program, "-i", str(media / joined["file"]))

        edited = client.update_scene(film_id, 2, {"sound_words": "  distant   thunder "})["film"]
        assert (edited["scenes"][1]["sound_words"], edited["scenes"][1]["status"]) == ("distant thunder", "stale")
        assert edited["file"] == "" and edited["scenes"][0]["status"] == "done"
        off = client.update_film(film_id, {"sound": False})["film"]
        assert off["sound"] is False
        FakeDrawSwap.filmed = None  # the engine's WebP, as a silent clip is
        client.shoot_film(film_id, 2)
        again = _until(hub, film_id, lambda f: f["status"] == "ready" and f["scenes"][1]["status"] == "done")
        assert again["scenes"][1]["clip"].endswith(".webp")
        assert (FakeDrawSwap.video[-1]["output_format"], FakeDrawSwap.video[-1]["prompt"]) == (
            "webp", "lightning over the roofs")  # fmt: skip
    finally:
        cloud.close()


# ---- 64.0: a scene described in full, by the rule of the model that films it ----

LONG_LTX = {**LTX, "set": "ltx-2.5-dev"}
LOOKS = "A brass lamp with a round shade on an oak desk, warm evening light from the left."


def _full(of: str) -> str:
    """A full description, long enough not to be asked again."""
    return f"{of} " + "and the warm light slides along the brass " * 18


def _said(of: str) -> str:
    return json.dumps({"prompt": _full(of)})


def _watch_frames(monkeypatch):
    """A real ffmpeg, and an engine whose clips end on a green frame."""
    from hub import ffmpeg
    from tests.test_ffmpeg import GREEN, ORANGE, _solid, animated_webp
    from tests.test_visual import FakeDrawSwap

    FakeDrawSwap.filmed = animated_webp([_solid(ORANGE), _solid((200, 120, 40)), _solid(GREEN)], 64, 64)
    program = Path(shutil.which("ffmpeg"))
    monkeypatch.setattr(ffmpeg, "find", lambda _tools: program)
    return FakeDrawSwap


def _pictures(asked: dict) -> list[str]:
    return [part["image_url"]["url"].split(",")[1] for part in asked["messages"][1]["content"][1:]]


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_scene_is_described_in_full_with_its_first_frame_before_the_directors_eyes(hub, monkeypatch):  # noqa: F811
    """64.0 (DirectorIssues, problem 265: «сейчас оно пишет очень краткое промт»): every scene was filmed by the
    storyboard's fifty words, and one that goes on from the scene before was written with its first frame unseen. For
    a video model taught on long captions the storyboard says how the whole film looks, then each scene is described
    by a question of its own: the one that begins with the photo - at once, with the photo; those that go on - right
    before they are filmed, with the real last frame of the scene before (and the photo, when they end on it). The
    description written by the person is theirs; the same frame - nothing is asked again; another - it is."""
    from tests.test_ffmpeg import GREEN, _near
    from tests.test_visual import PICTURE, _install

    engine = _watch_frames(monkeypatch)
    _install(hub, "film", LONG_LTX)
    cloud = SeeingCloud([json.dumps({**BOARD, "appearance": LOOKS}, ensure_ascii=False), _said("The lamp stands")])
    try:
        use(hub, OpenAICompatProvider("studio-cloud", cloud.url, locality="cloud", api_key="k"))
        roles(hub, director="studio-cloud/eye")
        state = hub.app.state
        photo = base64.b64encode(PICTURE).decode()
        film_id = hub.portal.call(state.director.create, {"idea": "Ролик о латунной лампе", "seconds": 15,
                                                          "photo_png": photo, "checks": False,
                                                          "shape": "square"})["id"]  # fmt: skip
        written = hub.portal.call(state.director.write, film_id)
        briefs = [s["prompt"] for s in BOARD["scenes"]]
        assert (written["status"], written["error"], written["appearance"]) == ("ready", "", LOOKS)
        assert [s["brief"] for s in written["scenes"]] == briefs
        # the old code: all four were the storyboard's own
        assert [s["prompt"] for s in written["scenes"]] == [_full("The lamp stands").strip(), *briefs[1:]]
        assert len(cloud.asked) == 2 and written["tokens"] == 2 * 920  # only the scene whose first frame is here
        assert '"appearance"' in cloud.asked[0]["messages"][0]["content"]
        first = cloud.asked[1]["messages"]
        assert "150 to 220 words" in first[0]["content"] and LOOKS in first[1]["content"][0]["text"]
        assert _pictures(cloud.asked[1]) == [photo]
        told = [p["film"]["telling"] for kind, p in hub.seen if kind == "film.changed"]
        assert 1 in told and told[-1] == 0

        mine = "The lamp blinks once, filmed from above"
        hub.portal.call(state.director.edit_scene, film_id, 4, {"prompt": mine})
        cloud.answers[:] = [_said("It lights up"), _said("The camera pulls back")]
        hub.portal.call(state.director.shoot, film_id)
        found = _until(hub, film_id, lambda f: f["status"] == "ready")
        assert found["error"] == "" and [s["status"] for s in found["scenes"]] == ["done"] * 4
        wants = [_full(t).strip() for t in ("The lamp stands", "It lights up", "The camera pulls back")] + [mine]
        assert [v["prompt"] for v in engine.video] == wants == [s["prompt"] for s in found["scenes"]]
        assert len(cloud.asked) == 4
        second, third = _pictures(cloud.asked[2]), _pictures(cloud.asked[3])
        assert len(second) == 1 and _near(_colour(second[0]), GREEN)  # the last frame of the scene before
        assert len(third) == 2 and _near(_colour(third[0]), GREEN) and third[1] == photo
        assert "It is 5 seconds long" in cloud.asked[2]["messages"][1]["content"][0]["text"]

        # filmed anew from the same frame: not a question; the scene before filmed anew - another frame, asked again
        hub.portal.call(lambda: state.director.shoot(film_id, only=3))
        _until(hub, film_id, lambda f: f["status"] == "ready")
        assert len(cloud.asked) == 4
        hub.portal.call(lambda: state.director.shoot(film_id, only=1))
        _until(hub, film_id, lambda f: f["status"] == "ready")
        assert len(cloud.asked) == 4  # its photo is the same
        cloud.answers[:] = [_said("It lights up anew"), _said("The camera goes back")]
        hub.portal.call(state.director.shoot, film_id)
        again = _until(hub, film_id, lambda f: f["status"] == "ready")
        assert len(cloud.asked) == 6 and again["scenes"][1]["prompt"] == _full("It lights up anew").strip()
        assert again["scenes"][3]["prompt"] == mine

        # another look of the film: the scenes filmed stay, one filmed anew is described with it
        changed = hub.portal.call(state.director.change, film_id, {"appearance": "A steel lamp, cold light."})
        assert [s["status"] for s in changed["scenes"]] == ["done"] * 4
        cloud.answers[:] = [_said("The steel lamp stands")]
        hub.portal.call(lambda: state.director.shoot(film_id, only=1))
        steel = _until(hub, film_id, lambda f: f["status"] == "ready")
        assert steel["scenes"][0]["prompt"].startswith("The steel lamp stands")
        assert "A steel lamp, cold light." in cloud.asked[-1]["messages"][1]["content"][0]["text"]
    finally:
        cloud.close()


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_the_director_sees_the_photo_as_the_film_begins_with_it_not_whole(hub, monkeypatch):  # noqa: F811
    """64.0е, on the real models: a photo wider than the film's frame is cropped by the engine - of a fox's head at
    the photo's edge the first frame kept the nose - while the director was shown the whole photo, and described a
    head, a neck and shoulders that were not there. Now the storyboard and the scene's description are written from
    what is left of it; of another shape of the film - another piece, and the scene is described anew."""
    from hub.visual import png_size
    from tests.test_ffmpeg import GREEN, ORANGE, _near
    from tests.test_visual import _install, png

    _watch_frames(monkeypatch)
    _install(hub, "film", LONG_LTX)
    wide = png(128, 64, lambda x, _y: ORANGE if 16 <= x < 112 else GREEN)  # the film's 3:2 leaves the orange alone
    cloud = SeeingCloud([json.dumps({**BOARD, "appearance": LOOKS}, ensure_ascii=False), _said("The lamp stands")])
    try:
        use(hub, OpenAICompatProvider("studio-cloud", cloud.url, locality="cloud", api_key="k"))
        roles(hub, director="studio-cloud/eye")
        state = hub.app.state
        film_id = hub.portal.call(
            state.director.create,
            {"idea": "Ролик о лампе", "seconds": 15, "checks": False, "photo_png": base64.b64encode(wide).decode()},
        )["id"]
        hub.portal.call(state.director.write, film_id)
        for asked in cloud.asked:  # the storyboard's question and the first scene's
            (shown,) = _pictures(asked)
            assert png_size(base64.b64decode(shown)) == (96, 64)  # the old code: 128 by 64
            assert all(_near(_colour(shown, x), ORANGE) for x in (0, 48, 95))
        assert len(cloud.asked) == 2

        hub.portal.call(state.director.change, film_id, {"shape": "tall"})
        cloud.answers[:] = [_said("The tall lamp stands")]
        hub.portal.call(lambda: state.director.shoot(film_id, only=1))
        found = _until(hub, film_id, lambda f: f["status"] == "ready")
        assert found["scenes"][0]["prompt"].startswith("The tall lamp stands")
        width, height = png_size(base64.b64decode(_pictures(cloud.asked[-1])[0]))
        assert height == 64 and abs(width / height - 2 / 3) < 0.03
    finally:
        cloud.close()


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_description_that_does_not_come_out_stops_no_film(hub, monkeypatch):  # noqa: F811
    """64.0: the director silent over a scene's description leaves the scene the storyboard's short one and the film
    says so; two such in a row - the rest are not asked for; it is asked for again before the scene is filmed.
    «Стоп» while a scene is described leaves the storyboard whole, with no error."""
    from tests.test_visual import PICTURE, _install

    engine = _watch_frames(monkeypatch)
    _install(hub, "film", LONG_LTX)
    photos = {"scenes": [{"mode": "picture", "seconds": 5, "words": f"Кадр {k}", "prompt": f"shot {k}"}
                         for k in (1, 2, 3)]}  # fmt: skip
    board = json.dumps({**photos, "appearance": LOOKS}, ensure_ascii=False)
    cloud = SeeingCloud([board, None, None, _said("never asked for")])
    monkeypatch.setattr(director, "DESCRIBE_TIMEOUT_S", 0.5)
    try:
        use(hub, OpenAICompatProvider("studio-cloud", cloud.url, locality="cloud", api_key="k"))
        roles(hub, director="studio-cloud/eye")
        state = hub.app.state
        photo = base64.b64encode(PICTURE).decode()
        film_id = hub.portal.call(state.director.create, {"idea": "Ролик о лампе", "seconds": 15, "checks": False,
                                                          "photo_png": photo})["id"]  # fmt: skip
        written = hub.portal.call(state.director.write, film_id)
        assert [s["prompt"] for s in written["scenes"]] == ["shot 1", "shot 2", "shot 3"]
        assert written["status"] == "ready" and written["error"].startswith("сцены 1, 2 описаны коротко")
        assert len(cloud.asked) == 3

        cloud.answers[:] = [_said("First"), "no JSON here", "nor here", _said("Third")]
        hub.portal.call(state.director.shoot, film_id)
        found = _until(hub, film_id, lambda f: f["status"] == "ready")
        assert [v["prompt"] for v in engine.video] == [_full("First").strip(), "shot 2", _full("Third").strip()]
        assert [s["status"] for s in found["scenes"]] == ["done"] * 3
        assert found["error"].startswith("сцена 2 описана коротко")

        monkeypatch.setattr(director, "DESCRIBE_TIMEOUT_S", 120.0)
        cloud.answers[:] = [board, None]
        hub.portal.call(lambda: state.director.write(film_id, background=True))
        _until(hub, film_id, lambda f: len(cloud.asked) == 9 and f["scenes"][0]["status"] == "new")
        stopped = hub.portal.call(state.director.stop, film_id)
        assert (stopped["status"], stopped["error"], len(stopped["scenes"])) == ("ready", "", 3)
        assert stopped["scenes"][0]["prompt"] == "shot 1"
    finally:
        cloud.close()


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_director_on_this_computer_describes_a_scene_with_the_card_let_go(hub, monkeypatch):  # noqa: F811
    """64.0в: its answer comes from the card - the film lets it go for the question and keeps it again, as for the
    look at a scene (51.3); and it thinks shorter (М4)."""
    from tests.test_visual import _install

    _watch_frames(monkeypatch)
    _install(hub, "film", LONG_LTX)
    state, held, complete = hub.app.state, [], hub.app.state.judge.complete

    async def watched(*args, **kwargs):
        held.append(state.card.holder)
        return await complete(*args, **kwargs)

    monkeypatch.setattr(state.judge, "complete", watched)
    near = SeeingCloud([_said("First"), _said("Second")])
    try:
        use(hub, OpenAICompatProvider("studio-near", near.url, locality="local", api_key="k"))
        film_id = _film_of(hub, [{**s, "brief": s["prompt"]} for s in PAIR], director="studio-near/eye")
        seen, video = [], state.visual.video

        async def filmed(spec, client):
            seen.append((state.card.holder, spec["prompt"].split()[0]))
            return await video(spec, client)

        monkeypatch.setattr(state.visual, "video", filmed)
        hub.portal.call(state.director.shoot, film_id)
        found = _until(hub, film_id, lambda f: f["status"] == "ready")
        assert found["error"] == "" and [word for _h, word in seen] == ["First", "Second"]
        assert held == ["", ""]
        deadline = time.monotonic() + 5.0  # given by the Studio's worker a moment after the film says «ready»
        while state.card.holder and time.monotonic() < deadline:
            time.sleep(0.05)
        assert state.card.holder == ""
        assert [(a["reasoning_effort"], a["max_tokens"]) for a in near.asked] == [("low", 4096)] * 2
    finally:
        near.close()


@pytest.mark.parametrize("family", ["ltx-2.3-distilled", "film"])
def test_a_film_of_a_model_that_wants_short_prompts_is_written_as_before(hub, family):  # noqa: F811
    """64.0: LTX-2.3's makers advise to say only what changes of a picture - one question writes its storyboard, as it
    did, and of a family nobody knows too; and a film written before has no short prompt kept, so nothing of it is
    written anew."""
    from tests.test_visual import PICTURE, _install

    _install(hub, "film", {**LTX, "set": family})
    cloud = SeeingCloud([json.dumps(BOARD, ensure_ascii=False)])
    try:
        use(hub, OpenAICompatProvider("studio-cloud", cloud.url, locality="cloud", api_key="k"))
        roles(hub, director="studio-cloud/eye")
        state = hub.app.state
        photo = base64.b64encode(PICTURE).decode()
        film_id = hub.portal.call(state.director.create, {"idea": "Ролик о лампе", "seconds": 15,
                                                          "photo_png": photo})["id"]  # fmt: skip
        written = hub.portal.call(state.director.write, film_id)
        assert written["status"] == "ready" and len(cloud.asked) == 1 and written["appearance"] == ""
        assert [s["prompt"] for s in written["scenes"]] == [s["prompt"] for s in BOARD["scenes"]]
        # LTX-2.3 is told a scene filmed by words alone in full: the storyboard may have one
        assert ("appearance" in cloud.asked[0]["messages"][0]["content"]) == (family != "film")
        old = _film_of(hub, PAIR, director="studio-cloud/eye")
        model = {"set": "ltx-2.5-dev", "modes": LTX["modes"], "clip": LTX["clip"]}
        hub.portal.call(state.director._describe, old, model, 1, state.director._tells(), asyncio.Event())
        assert len(cloud.asked) == 1
    finally:
        cloud.close()


def test_a_prompt_written_anew_is_as_full_as_the_video_model_wants_it():
    """64.0г: the look at a rejected take and «Изменить словами» asked for a short prompt whatever the video model:
    one filming after the look would have lost its full description. The other models are asked as before."""
    scene = {"words": "Лампа", "prompt": "a lamp glows", "mode": "continue"}
    asked = [lambda room: director.look_question(scene, photo=True, cfg=None, room=room),
             lambda room: director.rewrite_question("Ролик", scene, 3.0, "Ярче", room)]  # fmt: skip
    for ask in asked:
        (short, _p, short_form), (full, _q, full_form) = ask(None), ask((150, 220))
        assert "150 to 220 words" in full and "150 to 220 words" in full_form and "words" not in short_form.replace(
            '"words"', "")  # fmt: skip
        assert "o not retell what" in short and "o not retell what" not in full
        assert "Begin with the motion" in short and "The first sentence says who or what moves" in full
        assert "must keep their number, shape and place" in full and full_form in full


def test_a_wish_for_a_scene_not_described_yet_is_in_its_full_description(hub):  # noqa: F811
    """64.0г: «Изменить словами» of a scene that waits for its first frame changes the storyboard's short prompt: the
    full one is still written - with the frame and the wish. Of a scene described already the full prompt is written
    anew, and is the person's: nothing writes over it."""
    from tests.test_visual import PICTURE, _install

    _install(hub, "film", LONG_LTX)
    wish = {"words": "Лампа мигает", "prompt": "The lamp blinks twice"}
    cloud = SeeingCloud([json.dumps({**BOARD, "appearance": LOOKS}, ensure_ascii=False), _said("The lamp stands"),
                         json.dumps(wish, ensure_ascii=False),
                         json.dumps({**wish, "prompt": _full("It blinks")}, ensure_ascii=False)])  # fmt: skip
    try:
        use(hub, OpenAICompatProvider("studio-cloud", cloud.url, locality="cloud", api_key="k"))
        roles(hub, director="studio-cloud/eye")
        state = hub.app.state
        film_id = hub.portal.call(state.director.create, {"idea": "Ролик о лампе", "seconds": 15, "photo_png":
                                                          base64.b64encode(PICTURE).decode(),
                                                          "shape": "square"})["id"]  # fmt: skip
        hub.portal.call(state.director.write, film_id)
        hub.portal.call(state.director.rewrite_scene, film_id, 2, "Пусть мигнёт")
        waits = _until(hub, film_id, lambda f: f["status"] == "ready")["scenes"][1]
        assert (waits["prompt"], waits["brief"], waits["words"]) == (wish["prompt"],) * 2 + (wish["words"],)
        assert (waits["edited"], waits["told_from"]) == (False, "")  # it is to be described yet
        assert "150 to 220" not in cloud.asked[2]["messages"][0]["content"]

        hub.portal.call(state.director.rewrite_scene, film_id, 1, "Пусть мигнёт")
        told = _until(hub, film_id, lambda f: f["status"] == "ready")["scenes"][0]
        assert told["edited"] is True and told["prompt"] == _full("It blinks").strip()
        assert "150 to 220" in cloud.asked[3]["messages"][0]["content"]
        assert _full("The lamp stands").strip() in str(cloud.asked[3]["messages"][1]["content"])
    finally:
        cloud.close()


WAN = {**LTX, "set": "wan2.2-i2v", "modes": ["picture"],
       "clip": {"fps": 16, "step": 4, "grid": 16, "sizes": {"wide": [832, 480], "tall": [480, 832],
                                                            "square": [640, 640]}}}  # fmt: skip


def _named(hub, **names):  # noqa: F811
    """The installed models' names: they are listed by them."""
    for model, name in names.items():
        hub.app.state.db.call(
            lambda conn, model=model, name=name: conn.execute(
                "UPDATE model_installs SET name = ? WHERE model_id = ?", (name, model)
            )
        )


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_film_is_filmed_by_the_video_model_it_began_with_or_by_the_one_chosen_for_it(hub, monkeypatch):  # noqa: F811
    """64.1 (DirectorIssues, problem 266): a film without a model named was filmed by «the first that films so», counted
    anew at each shooting - another model installed in the middle of a film filmed the rest of it, in another size, and
    the film could not be joined. Now «Авто»'s model is kept with the film. The person may choose another: the scenes
    filmed are stale, and each scene is fitted to it - as long in its own frames, beginning as it can, its full
    description (written for the model before) back to the storyboard's short one; the person's own description stays.
    The model «Авто» took, chosen by its name, changes nothing. A model chosen and here no more is said in words."""
    from tests.test_visual import _install

    engine = _watch_frames(monkeypatch)
    _install(hub, "ltx", LONG_LTX)
    _named(hub, ltx="LTX")
    state, call = hub.app.state, hub.portal.call
    film_id = _film_of(hub, [{**s, "brief": f"short {n}"} for n, s in enumerate(SCENES, start=1)])
    state.db.call(lambda conn: [director.update_scene(conn, film_id, n, told_from="x") for n in (1, 2, 3)])
    state.db.call(lambda conn: director.update_scene(conn, film_id, 2, edited=1))
    call(lambda: state.director.shoot(film_id, only=1))
    began = _until(hub, film_id, lambda f: f["status"] == "ready")
    assert began["chosen"] == {"video": {"model": "ltx"}} and began["model_id"] == ""

    _install(hub, "wan", WAN)
    _named(hub, wan="A Wan")  # listed before the film's own, and films by a photo too
    call(state.director.shoot, film_id)
    found = _until(hub, film_id, lambda f: f["status"] == "ready")
    assert [s["status"] for s in found["scenes"]] == ["done"] * 3, found["error"]
    used = state.db.call(lambda conn: [visual.job(conn, s["job_id"])["model_id"] for s in found["scenes"]])
    assert used == ["ltx"] * 3  # the old code: the second by Wan, the third - which ends on the photo - not at all

    same = call(state.director.change, film_id, {"model": "ltx"})
    assert same["model_id"] == "ltx" and [s["status"] for s in same["scenes"]] == ["done"] * 3
    other = call(state.director.change, film_id, {"model": "wan"})
    assert [s["status"] for s in other["scenes"]] == ["stale"] * 3 and other["model_id"] == "wan"
    # 4, 5 and 3 seconds in its own frames (16 a second, four and one); it does not end on a photo
    assert [(s["mode"], s["frames"]) for s in other["scenes"]] == [("picture", 65), ("continue", 81), ("continue", 49)]
    assert [s["prompt"] for s in other["scenes"]] == ["short 1", SCENES[1]["prompt"], "short 3"]
    assert [s["told_from"] for s in other["scenes"]] == ["", "x", ""]
    engine.video.clear()
    call(state.director.shoot, film_id)
    again = _until(hub, film_id, lambda f: f["status"] == "ready")
    assert [s["status"] for s in again["scenes"]] == ["done"] * 3, again["error"]
    assert [(v["width"], v["height"], v["video_frames"]) for v in engine.video] == [(832, 480, n) for n in (65, 81, 49)]

    state.db.call(lambda conn: conn.execute("DELETE FROM model_installs WHERE model_id = 'wan'"))
    with pytest.raises(director.DirectorError, match="больше нет"):
        call(lambda: state.director.shoot(film_id, only=1))
    back = call(state.director.change, film_id, {"model": ""})  # «Авто»: the one it took
    assert [s["frames"] for s in back["scenes"]][1] == 121 and [s["status"] for s in back["scenes"]] == ["stale"] * 3
    # «Авто»'s own is here no more: a film with scenes filmed is not gone on with by another without the person
    state.db.call(lambda conn: director.update_scene(conn, film_id, 1, status="done"))
    _install(hub, "wan", WAN)
    state.db.call(lambda conn: conn.execute("DELETE FROM model_installs WHERE model_id = 'ltx'"))
    with pytest.raises(director.DirectorError, match="снимала эти сцены"):
        call(state.director.shoot, film_id)


def test_a_model_that_films_only_by_a_picture_is_refused_a_film_without_a_photo_in_words(hub):  # noqa: F811
    """64.1 (found by the window's sheet): such a model still goes on from the scene before - and that was taken for
    «it can film this»: a film without the product's photo was written by it, and its first scene, which begins with
    nothing, fell as an error inside the hub. Now it is said before the director is asked. The old code: no refusal
    from `video_model`, and the storyboard's reading fell with StopIteration."""
    from tests.test_visual import _install

    _install(hub, "wan", WAN)
    made = hub.post("/v1/films", json={"idea": "Ролик о лампе", "seconds": 15, "model": "wan"}).json()["film"]
    assert made["model_id"] == "wan"
    refused = hub.post(f"/v1/films/{made['id']}/storyboard")
    assert refused.status_code == 422 and "только по картинке" in refused.json()["detail"], refused.text


def test_a_film_begun_before_the_choice_keeps_the_model_its_scenes_were_filmed_by(tmp_path, monkeypatch):
    """64.1, migration 085 on a database from before it: a film names no model; the one that filmed its scenes is what
    «Авто» took for it - and a film not filmed yet, or with its model named, has nothing taken."""
    import sys

    steps, every = sys.modules["hub.db.migrate"], available_migrations()
    monkeypatch.setattr(steps, "available_migrations", lambda: [m for m in every if m[0] < 85])
    db = Database(tmp_path / "hub.db")
    db.call(migrate)

    def before(conn):
        conn.execute("INSERT INTO visual_jobs (id, prompt, model_id, width, height, seed, fps, status) VALUES "
                     "('a1', 'x', 'ltx', 768, 512, 7, 16, 'done')")  # fmt: skip
        for film, named in (("filmed", ""), ("draft", ""), ("named", "wan")):
            conn.execute("INSERT INTO films (id, idea, seconds, model_id) VALUES (?, 'x', 15, ?)", (film, named))
            conn.execute("INSERT INTO film_scenes (film_id, n, mode, prompt, frames) VALUES (?, 1, 'text', 'x', 25)",
                         (film,))  # fmt: skip
        conn.execute("UPDATE film_scenes SET job_id = 'a1', status = 'done' WHERE film_id != 'draft'")

    db.call(before)
    monkeypatch.setattr(steps, "available_migrations", lambda: every)
    assert 85 in db.call(migrate)
    films = {f["id"]: f for f in db.call(director.films)}
    assert films["filmed"]["chosen"] == {"video": {"model": "ltx"}}
    assert films["draft"]["chosen"] == films["named"]["chosen"] == {}
    assert {k: f["fps"] for k, f in films.items()} == {"filmed": 16, "draft": 0, "named": 16}
    assert films["named"]["voice_model"] == "" and films["named"]["model_id"] == "wan"
    db.close()
