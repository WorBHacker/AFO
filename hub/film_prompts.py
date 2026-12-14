"""How a film's scene is described to the video model that films it (64.0; DirectorIssues, problem 265).

The storyboard's own prompt is short - fifty or sixty words, as its rules ask. That is what the makers of LTX-2.3 and
of Wan advise for a scene that begins with a picture: say what changes, do not retell the frame. The makers of LTX-2.5
advise the opposite: the model was taught on long captions, and is asked for 150-220 words - the first frame as it
is, the motion in order, the shot and the camera, everything seen. One rule for every model left LTX-2.5 to make up
most of what it films.

So each family has its `Recipe`: how many words a scene's prompt has when the scene begins with a picture (`shown`)
and when it is filmed by words alone (`told`); None - the storyboard's short one is right for it. A scene whose
recipe asks for more is described by a question of its own (`question`, `reader`; hub/director.py asks it), with the
pictures it begins and ends on before the director's eyes. A family nobody wrote a recipe for is filmed as before.

Nothing here asks a model or reads a file: words in, words out.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

Words = tuple[int, int]
NEAR = 0.75  # a prompt shorter than this share of the fewest words asked for is asked again, once


@dataclass(frozen=True)
class Recipe:
    family: str  # its name, '' - none of those known
    shown: Words | None = None  # the words of a scene that begins with a picture
    told: Words | None = None  # of one filmed by words alone
    prose: bool = False  # what is heard is said as a sentence of the story, not after the label «Sound:»

    def words(self, mode: str) -> Words | None:
        """How long the prompt of a scene beginning so (film_scenes.mode) is; None - the storyboard's own does."""
        return self.told if mode == "text" else self.shown


LTX_25 = Recipe("LTX-2.5", shown=(150, 220), told=(150, 220), prose=True)
LTX_23 = Recipe("LTX-2.3", told=(120, 200))
WAN = Recipe("Wan", told=(80, 150))
PLAIN = Recipe("")
FAMILIES = ((r"ltx[-_ .]?2[._]5", LTX_25), (r"ltx", LTX_23), (r"\bwan", WAN))


def recipe(model: dict[str, Any]) -> Recipe:
    """A video model's recipe, by its family in the catalog (`set`) - or, of a model the person found themselves, by
    its name: `model` as hub/visual.py's `installed` gives it."""
    named = " ".join(str(model.get(key) or "") for key in ("set", "model_id", "name")).lower()
    return next((found for pattern, found in FAMILIES if re.search(pattern, named)), PLAIN)


def asks(model: dict[str, Any]) -> dict[str, Any]:
    """What the window says of a video model's prompts: {shown, told} - the words it asks for, [] - none said."""
    found = recipe(model)
    return {"shown": list(found.shown or ()), "told": list(found.told or ())}


def with_sound(prompt: str, heard: str, *, prose: bool) -> str:
    """The prompt with what is heard after it: `prose` - as a sentence of the same story."""
    prompt, heard = prompt.rstrip(), heard.strip()
    if not heard:
        return prompt
    if not prose:
        return f"{prompt} Sound: {heard}"
    if heard[1:2].islower():  # «Rain falls» goes on the sentence; «TV noise» keeps its capitals
        heard = heard[0].lower() + heard[1:]
    return f"{prompt}{'' if prompt.endswith(('.', '!', '?')) else '.'} In the soundtrack, {heard}"


def fitted(text: str, limit: int) -> str:
    """A prompt no longer than `limit` characters: a longer one ends at its last whole sentence."""
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    end = max(text.rfind(mark, 0, limit + 1) for mark in (". ", "! ", "? "))
    return text[: end + 1] if end > 0 else text[:limit].rstrip()


# ---- the storyboard of a film whose scenes are described one by one ----

APPEARANCE_RULE = ('\nThe storyboard also says how the whole film looks - "appearance": English, two or three '
                   "sentences: what is the same in every scene - the subject with its parts, colours and materials "
                   "(a person - with their clothes and hair), the place, the light, the palette. Only what can be "
                   "seen. Each scene's prompt stays short here: it is written in full later, from this.\n")  # fmt: skip

# ---- one scene described in full ----

# (64.12 live; DirectorIssues, problem 295) the director put a shop's sign, a price tag and a board with its hours into
# the frame: three scenes of scribbles, two of them rejected by its own look. Said wherever a frame is thought up
NO_WRITING = ("a video model cannot write - the words and figures of a sign, a price tag, a board or a screen come out "
              "as scribbles")  # fmt: skip

SYSTEM = """You are the director of a short product video. Its storyboard is ready. Now write the full prompt of one \
of its scenes - the text a video model films that scene from. This video model was taught on long, exact captions: \
what the prompt leaves out, it makes up by itself.

You get the film's idea, how the whole film looks, the storyboard, and the scene to write.{pictures}

The prompt is English, one paragraph, {low} to {high} words, in the present tense:
- {opening}
- Tell the scene in the order it happens, from its first moment to its last: how the motion starts, how it goes on, \
where it comes to. As much as fits in {seconds:g} seconds, and one action only - the one the scene is about.
- Say how the scene is shot: how close (a wide shot, a medium shot, a close-up...), from which side and height, and \
what the camera does all the while - one move, or that it holds.
- Say what is seen around the action: surfaces and materials, colours, where the light comes from and how it falls, \
what is behind the subject, the small things that move by themselves. Only what a viewer could see: no feelings, no \
meanings, no praise.
- Name the parts that must keep their number, shape and place, and say that they keep them. Invent no text, logos \
or labels on the product, and nothing else to be read in the frame: {writing}. A sign the storyboard names stays \
small, in the background, its words untold.
- The subject, the place and the light are those of the whole film: call them by the same words{shown}.{end}
- Write only what is seen, never what is not: a video model films the words "no zoom" as a zoom.
- No headings, labels, lists, timings or cuts. Do not write "static" or "still" of a subject that moves.{sound}

Answer with the JSON object only: {form}"""  # i18n: keep
SHOWN = ("The first picture is the very frame the video begins with. The first sentence says who or what moves and "
         "how, starting from that frame; then go on to what the frame shows - the subject as it looks there, the "
         "place, the light - and let nothing contradict it or name a thing it does not have. A prompt that opens "
         "with looks alone gives a picture that stays still.")  # fmt: skip
TOLD = ("Nothing is shown to the video model: the first sentence says who or what moves and how, and the next ones "
        "what it looks like and where it is, in full.")  # fmt: skip
PICTURES = {"picture": " The picture attached is the product's photo - the scene's first frame.",
            "continue": " The picture attached is the scene's first frame: the last frame of the scene before.",
            "frames": " Two pictures are attached: the scene's first frame - the last frame of the scene before - and "
                      "the product's photo, the frame the scene ends on.",
            "text": ""}  # fmt: skip
TRUE = " - but where a picture shows them otherwise, the picture is right"
END = " The last sentence brings the motion to the second picture - the frame the scene ends on."
SOUND = "\n- What is heard is written apart: leave the sounds out."
FORM = '{{"prompt": "<{low} to {high} words>"}}'


def question(film: dict[str, Any], scene: dict[str, Any], seconds: float, room: Words,
             begins: str) -> tuple[str, str, str]:  # fmt: skip
    """What the director is asked to write one scene's full prompt: (system, prompt, form). `film` - with its scenes,
    `scene` - one of them, `room` - the words its recipe asks for, `begins` - how it begins, in words; its pictures
    go with the question (PICTURES)."""
    low, high = room
    form = FORM.format(low=low, high=high)
    system = SYSTEM.format(pictures=PICTURES[scene["mode"]], low=low, high=high, seconds=seconds, form=form,
                           opening=TOLD if scene["mode"] == "text" else SHOWN,
                           shown="" if scene["mode"] == "text" else TRUE,
                           end=END if scene["mode"] == "frames" else "", writing=NO_WRITING,
                           sound=SOUND if scene.get("sound_words") else "")  # fmt: skip
    listed = "\n".join(f"{s['n']}. {s['words']}" for s in film["scenes"])
    looks = f"<appearance>\n{film['appearance']}\n</appearance>\n" if film.get("appearance") else ""
    prompt = (f"<idea>\n{film['idea']}\n</idea>\n{looks}<storyboard>\n{listed}\n</storyboard>\n"
              f"<scene>\nScene {scene['n']} of {len(film['scenes'])}. What happens: {scene['words']}\n"
              f"It begins {begins}.\nIt is {seconds:g} seconds long.\n"
              f"Its short prompt in the storyboard: {scene['brief']}\n</scene>\n"
              f"Write the full prompt of scene {scene['n']}. Answer with the JSON only.")  # fmt: skip
    return system, prompt, form


def reader(room: Words, limit: int) -> Callable[[str], dict[str, Any] | None]:
    """What reads a scene's full prompt: {prompt} - no longer than `limit` characters; None - asked again: no JSON,
    no prompt, or - the first time only - one much shorter than asked. The short one stays when nothing better comes."""
    short: list[str] = []

    def read(answer: str) -> dict[str, Any] | None:
        start, end = answer.find("{"), answer.rfind("}")
        try:
            data = json.loads(answer[start : end + 1]) if 0 <= start < end else None
        except json.JSONDecodeError:
            data = None
        prompt = fitted(str(data.get("prompt") or ""), limit) if isinstance(data, dict) else ""
        if short:  # asked again already: the longer of the two
            return {"prompt": max(prompt, short[0], key=lambda text: len(text.split()))}
        if prompt and len(prompt.split()) < room[0] * NEAR:
            short.append(prompt)
            return None
        return {"prompt": prompt} if prompt else None

    return read


# ---- a prompt written anew: after the look rejected a take, or by the person's wish ----

ANEW = ("English, one paragraph of {low} to {high} words, the same scene: this video model was taught on long, exact "
        "captions. The first sentence says who or what moves and how; then the motion to its end, how close and from "
        "where the scene is shot, what the camera does, the place, the surfaces, the light. Keep what the prompt "
        "says rightly of the first frame, and change what has to change. Leave the sounds out: they are written "
        "apart. One action only.")  # fmt: skip


def anew(room: Words | None) -> str:
    """How a prompt is written anew for a video model that wants a full one; '' - the short rule is right for it."""
    return ANEW.format(low=room[0], high=room[1]) if room else ""


def length(room: Words | None) -> str:
    """The length asked for, as an answer's form says it beside its prompt: « - 150 to 220 words»; '' - none."""
    return f" - {room[0]} to {room[1]} words" if room else ""
