"""«Авто» of a film (64.2; hub/film_models.py): what is known of the models on a real database, which of them may make
the film, and the director's choice - asked of a cloud's stand-in over HTTP."""

import json

import pytest

from hub import audio_cpp, director, film_models
from hub.db import Database, migrate
from hub.gateway.openai_compat import OpenAICompatProvider
from tests.test_autonomous import use
from tests.test_judge import SeeingCloud, roles
from tests.test_visual import _install, hub  # noqa: F401 - the Studio's stand

CLIP = {"fps": 24, "step": 8, "grid": 32, "sizes": {"wide": [768, 512], "tall": [512, 768], "square": [640, 640]}}
FIRST = {"engine": "sd", "set": "film", "kind": "video", "tier": "video", "size": 768, "flags": ["--steps", "8"],
         "modes": ["text", "picture"], "clip": CLIP}  # fmt: skip
OTHER = {**FIRST, "clip": {**CLIP, "fps": 16, "step": 4}}
BOARD = {"scenes": [{"mode": "text", "seconds": 3, "words": f"Кадр {k}", "prompt": f"shot {k}"} for k in range(5)]}
FILM = {"idea": "Ролик о лампе", "photo": "", "sound": False, "voice": "", "music": "", "music_words": "",
        "seconds": 15, "shape": "wide"}  # fmt: skip


def _video(model, *modes, sound=False):
    return {"model_id": model, "name": model.upper(), "modes": list(modes), "sound": sound, "set": "", "clip": CLIP}


def test_what_a_models_videos_here_tell_of_it(tmp_path):
    """Its speed - the median of its last videos, a video improved or not finished not counted -, and the mean of the
    director's marks, when there are three of them: two say nothing of a model."""
    db = Database(tmp_path / "hub.db")
    db.call(migrate)

    def fill(conn):
        jobs = [("a1", "ltx", 120, "done", ""), ("a2", "ltx", 40, "done", ""), ("a3", "ltx", 80, "done", ""),
                ("a4", "ltx", 9999, "failed", ""), ("a5", "ltx", 9999, "done", '{"size": "sharp"}'),
                ("b1", "wan", 300, "done", ""), ("b2", "wan", 300, "done", "")]  # fmt: skip
        for job, model, seconds, status, enhance in jobs:  # each 4 s of film: 97 frames at 24 a second
            conn.execute("INSERT INTO visual_jobs (id, kind, prompt, model_id, width, height, seed, frames, fps, "
                         "seconds, status, enhance) VALUES (?, 'video', 'x', ?, 768, 512, 7, 97, 24, ?, ?, ?)",
                         (job, model, seconds, status, enhance))  # fmt: skip
        conn.execute("INSERT INTO films (id, idea, seconds) VALUES ('f', 'x', 15)")
        takes = [[{"job": "a1", "score": 8}, {"job": "a2", "score": 6}], [{"job": "a3", "score": 10}, {"job": "a4"}],
                 [{"job": "b1", "score": 9}, {"job": "b2", "score": 9}]]  # fmt: skip
        for n, listed in enumerate(takes, start=1):
            conn.execute("INSERT INTO film_scenes (film_id, n, mode, prompt, frames, takes) VALUES "
                         "('f', ?, 'text', 'x', 97, ?)", (n, json.dumps(listed)))  # fmt: skip

    db.call(fill)
    known = db.call(film_models.history)
    assert {m: (round(k["pace"] * 0.768 * 0.512, 3), k["mark"]) for m, k in known.items()} == {
        "ltx": (20.0, 8.0), "wan": (75.0, None)}  # fmt: skip
    db.close()


def test_videos_filmed_before_the_small_decoder_say_nothing_of_the_speed_now(hub):  # noqa: F811
    """64.8: a Mac's video model that got the small decoder films ten times faster: half an hour a clip of before is no
    measure of it - the film's promised time is told by the videos filmed since, and by none while there are none."""
    db = hub.app.state.db
    _install(hub, "wan", {**FIRST, "since": "2026-12-13T10:00:00.000Z"})

    def fill(job, seconds, at):
        db.call(lambda conn: conn.execute(
            "INSERT INTO visual_jobs (id, kind, prompt, model_id, width, height, seed, frames, fps, seconds, status, "
            "created_at) VALUES (?, 'video', 'x', 'wan', 1000, 1000, 7, 49, 24, ?, 'done', ?)",
            (job, seconds, at)))  # fmt: skip

    fill("a1", 2100, "2026-12-09T08:00:00.000Z")
    assert db.call(film_models.history)["wan"]["pace"] is None
    fill("a2", 200, "2026-12-13T11:00:00.000Z")
    assert db.call(film_models.history)["wan"]["pace"] == 100.0


def test_the_hub_leaves_out_what_cannot_film_this_and_lists_the_best_first():
    """A model that only goes on from a picture is not offered a film without one, one that does not fit the computer
    is not offered, of a film with sound nothing would make - one without its own is not; each while another is left.
    The rest: the better marked first, then - of a film with sound - the one that films it, then the faster."""
    models = [_video("a", "picture"), _video("b", "text"), _video("c", "text", "picture", sound=True)]

    def listed(models, film, known=None, **how):
        return [m["id"] for m in film_models.videos(models, FILM | film, known or {}, **{"made_sound": True} | how)]

    assert listed(models, {}) == ["b", "c"] and listed(models, {"photo": "p.png"}) == ["a", "c"]
    assert listed(models, {"sound": True}) == ["c", "b"]
    assert listed(models, {"sound": True}, made_sound=False) == ["c"]
    assert listed(models, {}, fits=lambda model: model != "c") == ["b"]
    assert listed(models, {}, fits=lambda model: False) == ["b", "c"]  # none fits: a slow film is better than none
    slow = [m | {"vae_cpu": m["model_id"] == "b"} for m in models]  # (64.8) a Mac's, its frames on the processor
    assert listed(slow, {}) == ["c"] and listed(slow[:2], {}) == ["b"]
    rates = {"b": {"pace": 150.0, "mark": None}, "c": {"pace": 50.0, "mark": None}}
    assert listed(models, {}, rates) == ["c", "b"]
    assert listed(models, {}, {**rates, "b": {"pace": 150.0, "mark": 8.5}}) == ["b", "c"]
    assert listed(models, {}, {**rates, "c": {"pace": 50.0, "mark": 2.5}}) == ["b", "c"]  # seen bad: after the unseen
    offers = film_models.videos(models, FILM, rates, made_sound=True)
    assert film_models.first("video", offers, FILM) == {"model": "c", "why": "снимает здесь быстрее других"}
    assert "0.3 minutes" in offers[0]["knows"] and "not marked enough" in offers[0]["knows"]
    assert film_models.first("video", offers[:1], FILM)["why"] == ""  # nothing to choose from: nothing said
    # (64.4а) not marked here yet: what two hard scenes showed of its family - small parts held, though it is slower;
    # its own marks, once there are, are above that. The old code: the faster one
    models = [_video("wan2.2-ti2v-5b-turbo", "picture"), _video("ltx-2.3-distilled", "picture"),
              _video("other", "picture")]  # fmt: skip
    rates = {"wan2.2-ti2v-5b-turbo": {"pace": 25.0, "mark": None}, "ltx-2.3-distilled": {"pace": 60.0, "mark": None}}
    offers = film_models.videos(models, FILM | {"photo": "p.png"}, rates, made_sound=True)
    assert [m["id"] for m in offers] == ["ltx-2.3-distilled", "other", "wan2.2-ti2v-5b-turbo"]
    assert film_models.first("video", offers, FILM)["why"] == "лучше держит мелкие детали"
    assert "even while they turn" in offers[0]["knows"] and "smears" in offers[2]["knows"]
    rates["ltx-2.3-distilled"]["mark"] = 5.0
    assert listed(models, {"photo": "p.png"}, rates)[0] == "other"


def test_a_voice_is_taken_by_the_language_and_the_figures_of_the_film():
    """By the letters of the idea: a voice that does not know the language is not offered while another is, and one
    that does - not on this computer - is named. Figures - prices, hours, years - go to the voice that reads them
    right. A model whose licence asks something of an advert is the person's own choice, not «Авто»'s."""
    ids = audio_cpp.models_of("voice")

    def listed(here, text, part="voice"):
        return [m["id"] for m in film_models.sounds(part, here, text)]

    assert listed(ids, "Ролик о лампе") == ids and listed(ids, "A lamp on a desk") == ids
    assert listed(ids, "مصباح على مكتب") == ["voxcpm2"]
    # (64.11) CosyVoice3 does not read Japanese, whatever its makers say
    assert listed(ids, "ランプの物語") == ["qwen3-tts-1.7b", "voxcpm2", "qwen3-tts-0.6b"]
    # (64.11) prices and hours are written in words for every voice: only what stays in figures is asked of one
    assert listed(ids, "Ждём вас с 9:00 до 21:45") == ids == listed(ids, "Geöffnet von 9:00 bis 21:45 Uhr")
    assert listed(ids, "С 2026 года рядом")[0] == "cosyvoice3"
    assert listed(ids, "Ролик из 3 сцен") == ids  # one figure is not a price
    here = ["qwen3-tts-1.7b", "qwen3-tts-0.6b"]
    assert film_models.better(here, "Ролик о лампе") == {} == film_models.better(here, "Всего 1299 рублей")
    assert film_models.better(here, "С 2026 года") == {"model": "cosyvoice3", "why": "верно читает цифры"}
    assert film_models.better(here, "مصباح") == {"model": "voxcpm2", "why": "знает язык ролика"}
    assert film_models.better([*here, "cosyvoice3"], "С 2026 года") == {} == film_models.better([], "С 2026 года")
    # (64.7) the tone chosen for the narrator: the voice that was taught it, figures or not - the old code: the first
    assert [m["id"] for m in film_models.sounds("voice", ids, "Ролик о лампе", "soft")] == ["cosyvoice3"]
    assert film_models.first("voice", film_models.sounds("voice", ids, "Ролик о лампе", "soft"), FILM) == {
        "model": "cosyvoice3", "why": "читает выбранным тоном"}  # fmt: skip
    assert [m["id"] for m in film_models.sounds("voice", here, "Ролик о лампе", "soft")] == here  # none here was
    assert film_models.better(here, "Ролик о лампе", "soft") == {"model": "cosyvoice3", "why": "читает выбранным тоном"}
    assert film_models.better([*here, "cosyvoice3"], "Ролик о лампе", "soft") == {}
    # (64.11) ...and by the language chosen for the narrator, whatever the idea is written in; a tone that spoils the
    # words of a language is not a reason to take a voice there
    spoken_in = lambda tongue, tone="", here=ids: [  # noqa: E731
        m["id"] for m in film_models.sounds("voice", here, "Ролик о лампе", tone, tongue)]  # fmt: skip
    assert spoken_in("pl") == ["voxcpm2"] and spoken_in("en", "soft") == ["cosyvoice3"]
    assert spoken_in("de", "soft") == ids
    assert film_models.better(here, "Ролик о лампе", "", "tr") == {"model": "voxcpm2", "why": "знает язык диктора"}
    assert film_models.better(here, "Ролик о лампе", "soft", "de") == {}
    effects = audio_cpp.models_of("effects")
    assert listed(effects, "", "effects") == ["moss-soundeffect-v2"]
    assert listed(["stable-audio-3-sfx"], "", "effects") == ["stable-audio-3-sfx"]  # it alone is here


def test_a_model_this_computer_does_not_hold_is_known_by_its_files(tmp_path):
    db = Database(tmp_path / "hub.db")
    db.call(migrate)
    gib = 2**30

    def fill(conn):
        for model, size in (("small", 4), ("huge", 60)):
            files = [{"role": "diffusion-model", "size": size * gib}, {"role": "vae", "size": gib}]
            conn.execute("INSERT INTO model_installs (id, repo, quant, files, folder, model_id, name, status, plan) "
                         "VALUES (?, 'r', 'Q4', ?, 'x', ?, 'M', 'done', ?)",
                         (model, json.dumps(files), model, json.dumps(FIRST)))  # fmt: skip

    db.call(fill)
    space = {"ram_gib": 24.0, "vram_gib": 15.0, "picture_gib": 15.0, "unified": False}
    assert db.call(lambda conn: film_models.too_big(conn, space)) == {"huge"}
    # the computer's memory is not known: nothing is refused by it
    assert db.call(lambda conn: film_models.too_big(conn, {})) == set()
    db.close()


def test_the_directors_answer_is_read_by_a_models_id_or_name():
    offers = {"video": [{"id": "ltx", "name": "LTX-2.5"}, {"id": "wan", "name": "Wan 2.2"}],
              "voice": [{"id": "a", "name": "A"}, {"id": "b", "name": "B"}]}  # fmt: skip
    read = film_models.reader(offers)
    assert read('Sure: {"video": {"model": "Wan 2.2", "why": " снимает  по фото. "}, "voice": "b"}') == {
        "picks": {"video": {"model": "wan", "why": "снимает по фото"}, "voice": {"model": "b", "why": ""}}}  # fmt: skip
    assert read('{"video": {"model": "sora", "why": "лучшая"}, "voice": {"model": "a", "why": "good voice"}}') == {
        "picks": {"voice": {"model": "a", "why": ""}}
    }  # no such model; words not in the window's language
    assert read('{"video": {"model": "sora"}}') is None and read("the first one") is None and read("[1]") is None


@pytest.mark.parametrize("said, model, why", [
    ({"video": {"model": "second", "why": "живее передаёт движение"}}, "second", "живее передаёт движение"),
    ({"video": {"model": "sora", "why": "лучшая из всех"}}, "first", ""),
    (None, "first", ""),
])  # fmt: skip
def test_the_director_chooses_the_video_model_before_the_storyboard(hub, monkeypatch, said, model, why):  # noqa: F811
    """64.2: two models can film the idea - the director is asked which, and the storyboard is written for the one it
    took: its scenes are so many frames of that model's. What it names is not here, or it is silent - the hub's own
    choice, and the storyboard is written all the same. The old code: the first by its name, never asked."""
    monkeypatch.setattr(director, "PICK_TIMEOUT_S", 0.5)
    _install(hub, "first", FIRST)
    _install(hub, "second", OTHER)
    board = json.dumps(BOARD, ensure_ascii=False)
    answers = [None] if said is None else [json.dumps(said, ensure_ascii=False)] * (1 if model == "second" else 2)
    cloud = SeeingCloud([*answers, board])
    try:
        use(hub, OpenAICompatProvider("studio-cloud", cloud.url, locality="cloud", api_key="k"))
        roles(hub, director="studio-cloud/eye")
        state, call = hub.app.state, hub.portal.call
        film_id = call(state.director.create, {"idea": "Ролик о лампе", "seconds": 15, "checks": False})["id"]
        written = call(state.director.write, film_id)
        assert written["status"] == "ready" and written["error"] == "", written["error"]
        assert written["chosen"]["video"] == {"model": model} | ({"why": why} if why else {})
        frames, fps = {"first": (73, 24), "second": (49, 16)}[model]
        assert [s["frames"] for s in written["scenes"]] == [frames] * 5 and written["fps"] == fps
        question = cloud.asked[0]["messages"][1]["content"]
        question = question if isinstance(question, str) else question[0]["text"]
        assert "Ролик о лампе" in question and '"first"' in question and '"second"' in question
        assert "storyboard" in json.dumps(cloud.asked[-1]["messages"]) and written["tokens"] == 920 * (
            len(answers) + 1 if said else 1)  # fmt: skip
        picking = [p["film"]["picking"] for kind, p in hub.seen if kind == "film.changed"
                   and p["film"]["status"] == "writing"]  # fmt: skip
        assert True in picking and picking[-1] is False  # the storyboard is being written: no more «выбирает модели»
    finally:
        cloud.close()


def test_nothing_is_asked_where_there_is_nothing_to_choose(hub):  # noqa: F811
    """One model that can film it, or the person's own choice of two: the storyboard's question alone."""
    _install(hub, "first", FIRST)
    board = json.dumps(BOARD, ensure_ascii=False)
    cloud = SeeingCloud([board, board])
    try:
        use(hub, OpenAICompatProvider("studio-cloud", cloud.url, locality="cloud", api_key="k"))
        roles(hub, director="studio-cloud/eye")
        state, call = hub.app.state, hub.portal.call
        film_id = call(state.director.create, {"idea": "Ролик о лампе", "seconds": 15, "checks": False})["id"]
        assert call(state.director.write, film_id)["chosen"] == {"video": {"model": "first"}}
        _install(hub, "second", OTHER)
        call(state.director.change, film_id, {"model": "second"})
        again = call(state.director.write, film_id)
        assert again["chosen"] == {} and again["fps"] == 16 and len(cloud.asked) == 2
    finally:
        cloud.close()
