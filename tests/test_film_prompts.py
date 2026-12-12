"""A scene's description as its video model wants it (64.0; DirectorIssues, problem 265): one rule was for all."""

import json

import pytest

from hub import film_prompts, visual

SCENE = {"n": 2, "mode": "continue", "words": "Лампа загорается", "brief": "the lamp lights up", "sound_words": ""}
FILM = {"idea": "Ролик о лампе", "appearance": "A brass lamp on an oak desk, warm evening light.",
        "scenes": [{"n": 1, "words": "Лампа на столе"}, SCENE]}  # fmt: skip


def test_each_family_of_video_models_has_its_own_rule_of_a_scenes_description():
    """LTX-2.5 is asked for a long description whatever the scene begins with; LTX-2.3 and Wan - only of a scene
    filmed by words alone; a model of a family nobody knows - as before. The family is the catalog's (`set`), or
    read from the name of a model the person found themselves."""
    told = {name: film_prompts.recipe({"set": name}) for name in (
        "ltx-2.5-dev", "ltx-2.5-distilled", "ltx-2.3-distilled", "wan2.2-ti2v-5b-turbo", "film")}  # fmt: skip
    assert [told[k].family for k in told] == ["LTX-2.5", "LTX-2.5", "LTX-2.3", "Wan", ""]
    assert told["ltx-2.5-dev"].words("continue") == told["ltx-2.5-dev"].words("text") == (150, 220)
    for name in ("ltx-2.3-distilled", "wan2.2-ti2v-5b-turbo"):
        assert told[name].words("picture") is None and told[name].words("text")[1] >= 150
    assert told["film"].words("text") is None
    found = {"set": "", "model_id": "ltx-2.5-ud-q3_k_xl", "name": "LTX 2.5 UD"}
    assert film_prompts.recipe(found).family == "LTX-2.5"
    assert film_prompts.asks(found) == {"shown": [150, 220], "told": [150, 220]}
    assert film_prompts.asks({"set": "film"}) == {"shown": [], "told": []}


@pytest.mark.parametrize("mode", ["picture", "continue", "frames", "text"])
def test_the_director_is_told_what_pictures_it_sees_and_how_much_to_write(mode):
    scene = {**SCENE, "mode": mode}
    system, prompt, form = film_prompts.question(FILM, scene, 5.0, (150, 220), "so")
    assert "150 to 220 words" in system and "150 to 220 words" in form and json.loads(form)
    assert "FILM" not in prompt and FILM["appearance"] in prompt and "2. Лампа загорается" in prompt
    assert "the lamp lights up" in prompt and "Scene 2 of 2" in prompt and "5 seconds" in system
    assert ("first sentence says who or what moves" in system) and "{" not in system.replace(form, "")
    assert ("Nothing is shown to the video model" in system) == (mode == "text")
    assert ("the picture is right" in system) == (mode != "text")  # the film's look may be wrong of a detail
    assert ("Two pictures are attached" in system) == ("brings the motion to the second picture" in system) == (
        mode == "frames")  # fmt: skip
    assert "leave the sounds out" not in system
    heard = film_prompts.question(FILM, {**scene, "sound_words": "a click"}, 5.0, (150, 220), "so")[0]
    assert "leave the sounds out" in heard


def test_a_description_much_shorter_than_asked_is_asked_again_once():
    """The short one is better than none: it stays when the second answer is no better - or no answer at all."""
    long, short = " ".join(["word"] * 160) + ".", "The lamp lights up."

    def asked():
        return film_prompts.reader((150, 220), 2000)

    assert asked()(json.dumps({"prompt": long})) == {"prompt": long}
    read = asked()
    assert read(json.dumps({"prompt": short})) is None and read(json.dumps({"prompt": long})) == {"prompt": long}
    for second in (short, ""):
        read = asked()
        assert read(json.dumps({"prompt": short})) is None
        assert read(json.dumps({"prompt": second})) == {"prompt": short}
    read = asked()
    assert read(json.dumps({"prompt": short})) is None and read("Sorry, I cannot.") == {"prompt": short}
    read = asked()
    assert [read(wrong) for wrong in ("no", '{"prompt": ""}', "[1]", '{"text": "x"}')] == [None] * 4


def test_a_description_too_long_for_the_hub_ends_at_a_whole_sentence():
    text = "The lamp lights up. " * 5
    assert film_prompts.fitted(text, 45) == "The lamp lights up. The lamp lights up."
    assert film_prompts.fitted("  a   lamp ", 45) == "a lamp" and film_prompts.fitted("x" * 50, 45) == "x" * 45


def test_what_is_heard_is_a_sentence_of_the_story_for_the_model_taught_so():
    """The label «Sound:» stays for the other models, and for a video the person described themselves."""
    heard = "Heavy rain drums on a roof"
    job = {"prompt": "Rain falls on a street.", "sound": 1, "sound_words": heard, "client": "film"}
    new, old = {"set": "ltx-2.5-dev"}, {"set": "ltx-2.3-distilled"}
    prose = "Rain falls on a street. In the soundtrack, heavy rain drums on a roof"
    assert visual.engine_prompt(job, new) == prose
    labelled = "Rain falls on a street. Sound: Heavy rain drums on a roof"
    assert visual.engine_prompt(job, old) == visual.engine_prompt({**job, "client": "app"}, new) == labelled
    assert visual.engine_prompt({**job, "sound": 0}, new) == job["prompt"]
    assert film_prompts.with_sound("It glows", "TV noise", prose=True) == "It glows. In the soundtrack, TV noise"
