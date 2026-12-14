"""«Совет режиссёра» and the film's own length (stage 64.12): what the director is asked and how its advice is read, a
film of exactly as many seconds as were asked, and one whose length the director says itself."""

import json

import pytest

from app.hub_client import HubClient, HubError
from common.picture_sizes import FILM_SECONDS
from hub import director, film_advice, film_prompts
from hub.gateway.openai_compat import OpenAICompatProvider
from tests.test_autonomous import use
from tests.test_director import BOARD, LTX, _until
from tests.test_judge import SeeingCloud, roles
from tests.test_visual import hub  # noqa: F401 - the Studio's stand

CAFE = "Реклама кофейни «Утро»: чашка 190 рублей, открыто с 8:00 до 21:30"
ADVICE = {
    "length": {"value": 12, "why": "три сцены и две фразы диктора"},
    "shape": {"value": "tall", "why": "объявление смотрят с телефона."},
    "voice": {"value": "serena", "why": "тёплый женский голос для утра"},
    "music": {"value": "soft morning jazz, piano, slow", "said": "тихий утренний джаз, пианино", "why": "спокойно"},
    "subtitles": {"value": True, "why": "в ленте часто без звука"},
    "idea": {"value": "Утро в кофейне «Утро»: бариста наливает кофе, 190 рублей, открыто с 8:00 до 21:30, тёплый свет",
             "why": "ясно, что в кадре"}}  # fmt: skip


def a_film(**fields):
    return {"idea": CAFE, "seconds": 0, "voice": "ryan", "sound": True, "music": "", "shape": "wide"} | fields


def test_the_director_is_asked_only_of_what_the_film_has():
    """A film with a narrator is advised a voice and subtitles, a silent one neither those nor music; the question
    says what the narrator's language is, how long the idea's numbers take in it, and what the person thinks of."""
    assert film_advice.aspects(a_film()) == film_advice.ASPECTS
    assert film_advice.aspects(a_film(voice="")) == ("length", "shape", "music", "idea")
    assert film_advice.aspects(a_film(voice="", sound=False)) == ("length", "shape", "idea")
    system, prompt, form = film_advice.question(a_film(seconds=40), tongue="el", cps=13.0, pace=300.0, photo=True)
    assert '"serena" - a woman' in system and "in Russian" in system and form in system
    assert "speaks Greek: about 13 characters a second" in prompt and "seconds to say" in prompt
    assert "thinks of 40 seconds" in prompt and "about 5.0 minutes of filming" in prompt and "begins with it" in prompt
    quiet = film_advice.question(a_film(voice="", sound=False), tongue="ru", cps=13.0, pace=None, photo=False)
    assert "It is silent" in quiet[1] and "no photo" in quiet[1] and '"voice"' not in quiet[0]


def test_no_frame_is_thought_up_around_words_a_video_model_cannot_write():
    """The live film, 2026-12-14 (DirectorIssues, problem 295): the advice itself put a sign, a price tag and the hours
    into the frame, the storyboard made a scene of each, and they came out as scribbles. All three questions say it
    now - the advice, the storyboard, a scene's full prompt - and whose the price is: the narrator's, if any."""
    from tests.test_film_prompts import FILM

    def asked(voice):
        film = a_film(voice=voice)
        return (film_advice.question(film, tongue="de", cps=13.0, pace=None, photo=False)[0],
                director.question(CAFE, 15, "tall", ["text"], False, say=bool(voice), tongue="de")[0])  # fmt: skip

    scene = FILM["scenes"][0] | {"mode": "text", "brief": "a lamp"}
    written = film_prompts.question(FILM, scene, 5.0, (150, 220), "so")[0]
    assert all("a video model cannot write" in each for each in (*asked("ryan"), *asked(""), written))
    assert all("what the narrator says" in each or "the narrator's to say" in each for each in asked("ryan"))
    assert not any("narrator" in each for each in asked(""))


def test_a_storyboard_whose_narrator_leaves_out_the_hours_is_asked_again_and_told_why():
    """The live film, 2026-12-14 (DirectorIssues, problem 296): «открыто с 9:00 до 19:30» was on a scene's card and in
    no line of the narrator's. Now such a storyboard is asked again once, the director told what is missing; lost
    twice, the person is told. The same hours said as a language says them are no loss."""
    idea = "Букет тюльпанов за 25 евро, открыто с 9:00 до 19:30, 3 вида"
    lost = ["Ein Tulpenstrauß für nur 25 Euro.", "Kommen Sie vorbei"]
    assert director.unsaid(idea, lost, "de") == ["9:00", "19:30"]
    for line in ("Offen von 9:00 bis 19:30.", "Offen von 9 bis 19.30 Uhr", "open from 9 am to 7:30 pm"):
        assert director.unsaid(idea, ["25 €", line], "de") == []
    words = "fünfundzwanzig Euro, von neun Uhr bis neunzehn Uhr dreißig"
    assert director.unsaid(idea, [words], "de") == []
    assert director.unsaid("за 1 900 рублей", ["Всего 1900 рублей"], "ru") == []

    board = json.loads(json.dumps(BOARD))
    for n, scene in enumerate(board["scenes"]):
        scene["say"] = lost[n % 2]
    read = director.reader(clip=LTX["clip"], modes=["text", "picture", "frames"], photo=True, seconds=15, say=True,
                           idea="ru", tongue="de", lost=lambda lines: director.unsaid(idea, lines, "de"))  # fmt: skip
    assert read(json.dumps(board)) is None and "leaves out 9:00, 19:30" in read.why and "seconds" not in read.why
    assert read(json.dumps(board))["notes"] == [
        "диктор не называет: 9:00, 19:30 — впишите в реплику сцены, если это важно"]  # fmt: skip


def test_an_advice_is_read_and_what_does_not_fit_is_left_out():
    """The advice as the window shows it: each with its why, the music's words English and said in the window's
    language too; a length is brought within a film's, up to what the narrator needs for the numbers; an idea that
    lost a price, or has a new one, is not advised; a why in another language is not shown; no length - asked again."""
    read = film_advice.reader(a_film(), shortest=5)
    got = read("Вот совет:\n" + json.dumps(ADVICE, ensure_ascii=False))["advice"]
    assert list(got) == list(film_advice.ASPECTS) and got["length"] == ADVICE["length"]
    assert got["shape"] == {"value": "tall", "why": "объявление смотрят с телефона"} and got["subtitles"]["value"]
    assert got["music"]["said"] == "тихий утренний джаз, пианино" and got["idea"]["value"].startswith("Утро в кофейне")

    def one(shortest=5, **said):
        found = film_advice.reader(a_film(), shortest=shortest)(json.dumps(ADVICE | said, ensure_ascii=False))
        return found and found["advice"]

    assert one(length={"value": 500, "why": "долго"})["length"]["value"] == FILM_SECONDS[1]
    longer = one(shortest=18)["length"]
    assert longer["value"] == 18 and "не успеет" in longer["why"]
    for idea in ("Утро в кофейне: кофе за 90 рублей, с 8:00 до 21:30", "Утро в кофейне «Утро», тёплый свет", CAFE, ""):
        assert "idea" not in one(idea={"value": idea, "why": "яснее"}), idea
    assert "voice" not in one(voice={"value": "batman", "why": "низкий"}) and "shape" not in one(shape="round")
    assert one(shape={"value": "tall", "why": "it is watched on a phone"})["shape"]["why"] == ""
    assert one(music={"value": "", "said": "", "why": "тишина лучше"})["music"] == {"value": "", "why": "тишина лучше"}
    assert one(length={"value": "долго"}) is None and read("Снимите подлиннее.") is None and read("[1]") is None


def test_the_numbers_of_the_idea_say_how_short_a_film_may_be():
    """The coffee shop's film of nine seconds lost its price in Greek and in Danish (the stand, 2026-12-13): the
    shortest a film may be is told by its numbers, in the words of the narrator's language."""
    from common import spoken

    def least(tongue, **fields):
        return film_advice.least(a_film(**fields), tongue, director.SAY_CPS * spoken.rate(tongue))

    assert 10 <= least("el") < least("da") <= 14 and 9 < least("ru") <= 12 and least("ja") < least("da")
    assert least("ru", voice="") == least("ru", idea="Лампа на столе") == FILM_SECONDS[0]
    assert film_advice.usual(5) == 15 and film_advice.usual(22) == 22


@pytest.mark.parametrize("seconds", [5, 7, 24, 37, 61, 120])
def test_a_film_is_as_long_as_it_was_asked_to_be(seconds):
    """«Длительность» is any number of seconds (the user, 2026-12-14: «индивидуально, а не через выбор»): a storyboard
    written nearly as long is brought to it exactly, its scenes keeping their shares, none outside a scene's own
    length."""
    for fps, step in ((24, 8), (16, 4), (25, 8)):
        many = max(2, round(seconds / 4))
        frames = [director.frames_for(2.5 + k % 3, fps, step) for k in range(many)]
        made = director.stretched(frames, seconds, fps, step)
        assert abs(sum(n - 1 for n in made) / fps - seconds) <= step / fps / 2 + 1e-9, (fps, made)
        low, high = (director.frames_for(s, fps, step) for s in director.SCENE_S)
        assert all(low <= n <= high and (n - 1) % step == 0 for n in made), made
    # a film of one scene cannot be a minute: as near as it can
    assert director.stretched([49], 60, 24, 8) == [director.frames_for(director.SCENE_S[1], 24, 8)]


def test_a_narrators_lines_keep_a_film_longer_than_asked_and_it_is_said():
    """A film brought shorter than its lines are read would cut the last of them: it stays as long as they need."""
    clip, board = {"fps": 24, "step": 8}, json.loads(json.dumps(BOARD))
    for scene in board["scenes"]:
        scene["say"] = "Тёплый свет для дома"
    asks = {"clip": clip, "modes": ["text", "picture", "frames"], "photo": True, "seconds": 13, "say": True}
    free = director.reader(**asks, told=lambda lines: 6.0)(json.dumps(board))
    tight = director.reader(**asks, told=lambda lines: 14.0 if len(lines) == 4 else 0)(json.dumps(board))
    length = lambda found: sum(s["frames"] - 1 for s in found["scenes"]) / 24  # noqa: E731
    assert length(free) == pytest.approx(13, abs=0.2) and free["notes"] == []
    assert length(tight) == pytest.approx(14, abs=0.2) and "14" in tight["notes"][0] and "13" in tight["notes"][0]
    assert 5 < director.told_s(["Чашка — 190 рублей.", "", "Открыто с 8:00 до 21:30."], "ru", 1.0) < 9


def test_a_storyboard_in_another_language_is_asked_again_then_its_lines_are_put_into_the_narrators(hub):  # noqa: F811
    """The live film, 2026-12-14: the director on this computer wrote the lines of a Danish narrator in the idea's
    Russian, and the cards of a Russian film in English; both went into the film. Now the question ends with the
    languages, such an answer is asked again, and lines in another language twice are put into the narrator's - or the
    film says that they were not."""
    from tests.test_visual import _install

    board = json.loads(json.dumps(BOARD))
    for scene in board["scenes"]:
        scene["say"] = "Тёплый свет"
    reads = {"clip": LTX["clip"], "modes": ["text", "picture", "frames"], "photo": True, "seconds": 15, "say": True}
    read = director.reader(**reads, idea="ru", tongue="da")
    assert read(json.dumps(board)) is None and read(json.dumps(board))["foreign"]
    for line in ("Тёплый свет", "Warmes Licht für dich"):  # none chosen: the idea may ask for one in its own words
        free = [scene | {"say": line} for scene in board["scenes"]]
        assert not director.reader(**reads, idea="ru")(json.dumps({"scenes": free}))["foreign"]
    english = json.loads(json.dumps(board))
    for scene in english["scenes"]:
        scene["words"] = "The lamp lights up"
    read = director.reader(**reads, idea="ru")
    assert read(json.dumps(english)) is None and read(json.dumps(english))["scenes"][0]["words"] == "The lamp lights up"
    del board["scenes"][2]["words"]  # one card left out: its prompt stood there, English
    read = director.reader(**reads, idea="ru")
    assert read(json.dumps(board)) is None and read(json.dumps(board))["scenes"][2]["words"].startswith("the camera")
    board["scenes"][2]["words"] = "Камера возвращается"
    prompt = director.question("Ролик о лампе", 15, "wide", ["text"], False, say=True, tongue="da")[1]
    assert 'every "words" in Russian, every "say" in Danish, every "prompt" in English' in prompt

    _install(hub, "film", LTX)
    danish = {"lines": ["Varmt lys", "Varmt lys til dig", "Det er her", "Kom og se"]}
    cloud = SeeingCloud([json.dumps(a) for a in (board, board, danish, board, board, {"lines": []}, {"lines": []})])
    try:
        use(hub, OpenAICompatProvider("studio-cloud", cloud.url, locality="cloud", api_key="k"))
        roles(hub, director="studio-cloud/eye")
        client = HubClient("http://127.0.0.1:8765", hub.headers["Authorization"].removeprefix("Bearer "), http=hub)
        for lines, error in ((danish["lines"], ""), (["Тёплый свет"] * 4, "реплики не переведены")):
            spec = {"idea": "Ролик о лампе", "seconds": 15, "voice": "ryan", "checks": False}
            film_id = client.new_film(spec)["film"]["id"]
            client.update_film(film_id, {"voice_language": "da"})
            client.write_film(film_id)
            made = _until(hub, film_id, lambda f: f["status"] == "ready")
            assert [s["say"] for s in made["scenes"]] == lines and made["error"].startswith(error)
            assert bool(made["error"]) is bool(error)
        assert len(cloud.asked) == 7 and "Write the 4 lines in Danish" in json.dumps(cloud.asked[2])
    finally:
        cloud.close()


def test_the_director_advises_a_film_and_says_its_length(hub):  # noqa: F811
    """Through the window's client and the real hub: a film begun with no length; «Совет режиссёра» - the film is
    being advised, then has its advice, and nothing of it is changed by itself; the storyboard is then written as long
    as was advised, without asking once more; a film not advised is - and its advice is kept; a model that gives no
    advice leaves the usual length. A length out of range is refused."""
    from tests.test_visual import _install

    _install(hub, "film", LTX)
    said = lambda answer: json.dumps(answer, ensure_ascii=False)  # noqa: E731
    board = {"scenes": [s | {"say": ""} for s in BOARD["scenes"]]}
    cloud = SeeingCloud([said(ADVICE), said(board), said(board)])
    try:
        use(hub, OpenAICompatProvider("studio-cloud", cloud.url, locality="cloud", api_key="k"))
        roles(hub, director="studio-cloud/eye")
        client = HubClient("http://127.0.0.1:8765", hub.headers["Authorization"].removeprefix("Bearer "), http=hub)
        for seconds in (3, 121, -1):
            with pytest.raises(HubError):
                client.new_film({"idea": "Ролик", "seconds": seconds})
        film_id = client.new_film({"idea": CAFE, "seconds": 0, "voice": "ryan", "checks": False})["film"]["id"]
        began = client.advise_film(film_id)["film"]
        assert began["status"] == "writing" and began["advising"]
        got = _until(hub, film_id, lambda f: f["status"] == "draft")
        assert got["advice"]["of"] == CAFE and got["advice"]["voice"]["value"] == "serena" and got["error"] == ""
        assert (got["seconds"], got["voice"], got["shape"], got["idea"]) == (0, "ryan", "wide", CAFE)
        assert got["tokens"] > 0 and not got["scenes"]

        client.write_film(film_id)  # 12 advised, 15 written: read the first time as near enough or asked again
        written = _until(hub, film_id, lambda f: f["status"] == "ready")
        assert written["seconds"] == got["advice"]["length"]["value"] and "seconds" in json.dumps(cloud.asked[1])
        assert sum(s["frames"] - 1 for s in written["scenes"]) / 24 == pytest.approx(written["seconds"], abs=0.2)
        purposes = [json.loads(r[0]) for r in hub.app.state.db.call(
            lambda c: c.execute("SELECT meta FROM usage ORDER BY rowid").fetchall())]  # fmt: skip
        assert purposes[0] == {"purpose": "director", "film_id": film_id, "choice": "advice"}

        cloud.answers[:] = [said(ADVICE | {"length": {"value": 14, "why": "четыре сцены"}}), said(board)]
        asked = len(cloud.asked)
        other = client.new_film({"idea": "Лампа на столе", "seconds": 0, "checks": False})["film"]["id"]
        client.write_film(other)
        written = _until(hub, other, lambda f: f["status"] == "ready")
        assert written["seconds"] == 14 == written["advice"]["length"]["value"] and len(cloud.asked) == asked + 2

        cloud.answers[:] = ["Снимите подлиннее.", "Не знаю.", said(board)]
        third = client.new_film({"idea": "Чайник на столе", "seconds": 0, "checks": False})["film"]["id"]
        client.write_film(third)
        written = _until(hub, third, lambda f: f["status"] == "ready")
        assert written["seconds"] == 15 and written["error"] == "" and written["advice"] == {}

        cloud.answers[:] = ["Снимите подлиннее.", "Не знаю."]
        client.advise_film(other)
        kept = _until(hub, other, lambda f: f["status"] == "ready" and f["error"])
        assert kept["error"].startswith("совет не получился") and kept["advice"]["length"]["value"] == 14
        cloud.answers[:] = []  # a director that hangs: «Стоп» lets it go, with nothing said
        client.advise_film(other)
        stopped = client.stop_film(other)["film"]
        assert stopped["status"] == "ready" and stopped["error"] == "" and not stopped.get("advising")
    finally:
        cloud.close()
