"""«Авто» of a film (64.2): which of the models on this computer make it.

A film has four parts a model makes - its scenes (video), the narrator's voice, the music, the scenes' sounds. A part
whose model the person has not named is «Авто»'s. The hub itself leaves out what cannot do the work (`videos`,
`sounds`): a model that does not film as the film begins, that does not fit this computer, a voice that does not know
the idea's language. Where more than one is left the director's model is asked which fits the idea, and why
(`question`, `reader`; hub/director.py asks it). It did not answer, or named a model there is not - the hub's own rule
stands: the candidates are listed the best first, the first is taken (`first`).

What is known of a model is measured here: how long it films a second of film on this computer, and how the director
has marked the scenes it filmed (`history`); of a sound model - what its maker says and what was heard on the stand
(audio_cpp.MODELS: `knows`, `languages`, `figures`). Nothing is fetched: a model that would do better and is not on this
computer is named beside the choice (`better`).
"""

from __future__ import annotations

import json
import re
import sqlite3
import statistics
from collections.abc import Callable, Iterable
from typing import Any

from common.i18n import language, tr
from common.picture_sizes import can_film, clip_of

from . import audio_cpp, hearing
from .model_install import PICTURE_MAIN, picture_sets, variant_fit
from .visual import installed

PARTS = ("video", "voice", "music", "effects")
MARKS = 3  # a model's mean mark is known by so many marked takes at least
UNMARKED = 7.0  # in the rule a model not marked enough stands above one whose scenes came out so-so, 0 to 10
# (64.4а; DirectorIssues, problem 1) What two hard scenes showed of a family - three marks turning on an iris, hands
# pouring from a kettle into a cup; each filmed as the idea has it and with the parts at rest, two or three takes each
# (the stand, 2026-12-13): its name's pattern, the mark an unmarked model of it begins with, the words for the director.
# The turning marks stayed three in all three takes of LTX-2.3, in one of two of LTX-2.5 (Q3), in none of the three of
# Wan 2.2 5B: it smeared the drawing and turned nothing. The cup and the hands came out in all
MEASURED: tuple[tuple[str, float, str], ...] = (
    (r"ltx[-_ .]?2[._]3", 8.0, "keeps small parts in their number and shape even while they turn"),
    (r"ltx[-_ .]?2[._]5", UNMARKED, "a small pattern that turns may smear"),
    (r"ti2v[-_ .]?5b", 6.0, "smears a flat drawing, and a small pattern in it does not turn"),
)
LATEST = 20  # the last videos a model's speed is told by
WHY_CHARS = 90

# the letters a text is written in -> the languages it may be in; Latin letters tell nothing
SCRIPTS: tuple[tuple[str, frozenset[str]], ...] = (
    ("\u0400-\u04ff", frozenset({"ru"})),
    ("\u3040-\u30ff", frozenset({"ja"})),
    ("\uac00-\ud7a3", frozenset({"ko"})),
    ("\u4e00-\u9fff", frozenset({"zh", "ja"})),
    ("\u0600-\u06ff", frozenset({"ar"})),
    ("\u0590-\u05ff", frozenset({"he"})),
    ("\u0370-\u03ff", frozenset({"el"})),
    ("\u0900-\u097f", frozenset({"hi"})),
    ("\u0e00-\u0e7f", frozenset({"th"})),
    ("\u0e80-\u0eff", frozenset({"lo"})),
    ("\u1780-\u17ff", frozenset({"km"})),
    ("\u1000-\u109f", frozenset({"my"})),
)
# a price, a clock time, a year in a text: most voices misread them (measured on the stand, 2026-12-13)
FIGURES = re.compile(r"\d[\d.,:]*\d")


def tongues(text: str) -> frozenset[str]:
    """The languages a text may be in, told by its letters; empty - they do not tell: Latin ones, or none."""
    letters = sum(ch.isalpha() for ch in text)
    for signs, named in SCRIPTS:  # Japanese has its own signs among the Chinese: its own come first
        if letters and len(re.findall(f"[{signs}]", text)) > (0.1 if named == {"ja"} else 0.5) * letters:
            return named
    return frozenset()


def speaks(model: str, text: str) -> bool:
    """Whether a voice knows the language a text is in, as far as the letters tell."""
    wanted = tongues(text)
    return not wanted or bool(wanted & set(audio_cpp.MODELS[model].get("languages") or wanted))


def _only[T](found: list[T], test: Callable[[T], bool]) -> list[T]:
    """Those that pass - or all of them, when none does: a worse model is better than no film."""
    return [each for each in found if test(each)] or found


def history(conn: sqlite3.Connection) -> dict[str, dict[str, Any]]:
    """What this computer knows of its video models: model -> {pace - seconds of work for a second of film a million
    pixels large, the median of its last LATEST videos (a trial's are small, a film's are not: a frame's cost goes by
    its pixels); mark - the mean of the director's marks of the takes it filmed, when there are MARKS of them}; None -
    not known. (64.8) The videos a model filmed before it got the small decoder say nothing of its speed now."""
    paces: dict[str, list[float]] = {}
    since = {m["model_id"]: m["since"] for m in installed(conn, "video")}
    for row in conn.execute("SELECT model_id, seconds, frames, fps, width, height, created_at FROM visual_jobs WHERE "
                            "kind = 'video' AND status = 'done' AND enhance = '' AND seconds > 0 AND frames > 1 "
                            "AND fps > 0 ORDER BY created_at DESC, rowid DESC"):  # fmt: skip
        mine = paces.setdefault(row["model_id"], [])
        if len(mine) < LATEST and row["created_at"] >= since.get(row["model_id"], ""):
            mine.append(row["seconds"] / ((row["frames"] - 1) / row["fps"]) / (row["width"] * row["height"] / 1e6))
    takes: dict[str, float] = {}  # a take's job -> its mark
    for (kept,) in conn.execute("SELECT takes FROM film_scenes WHERE takes != ''"):
        try:
            listed = json.loads(kept)
        except json.JSONDecodeError:
            continue
        takes |= {str(t["job"]): float(t["score"]) for t in listed if isinstance(t, dict) and t.get("job")
                  and isinstance(t.get("score"), (int, float))}  # fmt: skip
    marks: dict[str, list[float]] = {}
    jobs = list(takes)
    for at in range(0, len(jobs), 500):  # SQLite's limit of a statement's own values is far above
        some = jobs[at : at + 500]
        for row in conn.execute(f"SELECT id, model_id FROM visual_jobs WHERE id IN ({', '.join('?' * len(some))})",
                                some):  # fmt: skip
            marks.setdefault(row["model_id"], []).append(takes[row["id"]])
    return {model: {"pace": statistics.median(paces[model]) if paces.get(model) else None,
                    "mark": statistics.fmean(marks[model]) if len(marks.get(model, ())) >= MARKS else None}
            for model in paces.keys() | marks.keys()}  # fmt: skip


def too_big(conn: sqlite3.Connection, space: dict[str, Any]) -> set[str]:
    """The installed video models this computer's memory does not hold, its graphics card and its RAM together, as
    their installation judges it (model_install.variant_fit); `space` - Installer.space, {} - not known: none."""
    if not space.get("ram_gib"):
        return set()
    out = set()
    for row in conn.execute("SELECT model_id, plan, files FROM model_installs WHERE status = 'done'"):
        files = [f for f in json.loads(row["files"] or "[]") if f.get("size")]
        own = [f for f in files if f.get("role") in PICTURE_MAIN]
        if json.loads(row["plan"] or "{}").get("kind") == "video" and own:
            rest = sum(f["size"] for f in files if f not in own)
            if variant_fit(own, rest, space) == "no":
                out.add(row["model_id"])
    return out


def measured(model: dict[str, Any]) -> tuple[float, str]:
    """(64.4а) The mark a video model begins with, before its scenes here are marked, and what is said of it to the
    director - by its family (MEASURED); one nobody measured begins with UNMARKED, and nothing is said."""
    named = " ".join(str(model.get(key) or "") for key in ("set", "model_id", "name")).lower()
    return next(((mark, words) for pattern, mark, words in MEASURED if re.search(pattern, named)), (UNMARKED, ""))


def abouts() -> dict[str, str]:
    """What the catalog says of each family of video models, in English: {its id: the words}."""
    return {e["id"]: (e.get("about") or {}).get("en") or "" for e in picture_sets() if e.get("kind") == "video"}


def videos(models: list[dict[str, Any]], found: dict[str, Any], known: dict[str, dict[str, Any]], *,
           made_sound: bool, fits: Callable[[str], bool] = lambda _model: True,
           about: dict[str, str] | None = None) -> list[dict[str, Any]]:  # fmt: skip
    """The video models a film (`found`) may be filmed by, the best first by the hub's rule: {id, name, sound, rate,
    mark, stands - its mark, or the one its family begins with (`measured`), knows - what is said of it to the
    director}. Left out: one that does not film as the film begins - from its photo, or by words -, one that does not
    fit this computer (`fits`), one whose frames a VAE turns on the processor (64.8: a Mac's, half an hour a scene),
    and, of a film with sound nothing here would make (`made_sound`), one that films without it - each while another is
    left. The rule: the marks of its scenes, then, of a film with sound, its own
    sound, then its speed here. `about` - the catalog's words on its family."""
    photo = bool(found["photo"])
    able = [m for m in models if can_film(m["modes"], photo)]
    able = _only(able, lambda m: fits(m["model_id"]))
    able = _only(able, lambda m: not m.get("vae_cpu"))
    able = _only(able, lambda m: ("picture" if photo else "text") in m["modes"])
    if found["sound"] and not made_sound:
        able = _only(able, lambda m: bool(m.get("sound")))
    listed = []
    for model in able:
        seen = known.get(model["model_id"]) or {}
        width, height = clip_of(model.get("clip"))["sizes"][found["shape"]]
        rate, mark = seen.get("pace") and seen["pace"] * width * height / 1e6, seen.get("mark")
        ways = [words for mode, words in (("text", "from words"), ("picture", "from a first picture"),
                                          ("frames", "between a first and a last picture"))
                if mode in model["modes"]]  # fmt: skip
        begins, holds = measured(model)
        said = [str((about or {}).get(model.get("set") or "") or ""), f"films {', '.join(ways)}", holds,
                "films with sound" if model.get("sound") else "films without sound",
                f"on this computer a second of film takes {max(rate / 60, 0.1):.1f} minutes" if rate else
                "its speed here is not known yet",
                f"the scenes it filmed here are marked {mark:.1f} of 10" if mark is not None else
                "its scenes are not marked enough yet"]  # fmt: skip
        listed.append({"id": model["model_id"], "name": model["name"], "sound": bool(model.get("sound")),
                       "rate": rate, "mark": mark, "stands": begins if mark is None else mark,
                       "knows": "; ".join(s.rstrip(". ") for s in said if s)})  # fmt: skip
    return sorted(listed, key=lambda m: (-m["stands"],
                                         bool(found["sound"]) and not m["sound"],
                                         float("inf") if m["rate"] is None else m["rate"]))  # fmt: skip


def sounds(part: str, here: Iterable[str], text: str, tone: str = "") -> list[dict[str, Any]]:
    """The models on this computer (`here`) that may make a part of the film's sound, the best first by the hub's
    rule: {id, name, figures - it reads right the figures there are in the text, tone - it reads in the tone asked for,
    knows}. `text` - the film's idea and its lines, `tone` (64.7) - the one chosen for its narrator. Left out, while
    another is left: a model whose licence asks something of an advert made by it (a sign in the film, a registration) -
    the person takes such a one by its name -, a voice that does not know the language, one that does not read in the
    tone. The rule: for a text with figures in it, the voices that read them right; then the parts' own order
    (audio_cpp.MODELS)."""
    able = _only([m for m in audio_cpp.models_of(part) if m in set(here)],
                 lambda m: not audio_cpp.MODELS[m].get("terms"))  # fmt: skip
    if part == "voice":
        able = _only(able, lambda m: speaks(m, text))
        able = _only(able, lambda m: not tone or bool(audio_cpp.tone_of(m, tone)))
    figures = part == "voice" and bool(FIGURES.search(text))
    if figures:
        able = sorted(able, key=lambda m: not audio_cpp.MODELS[m].get("figures"))
    return [{"id": m, "name": audio_cpp.MODELS[m]["name"], "knows": audio_cpp.MODELS[m].get("knows") or "",
             "figures": figures and bool(audio_cpp.MODELS[m].get("figures")),
             "tone": part == "voice" and bool(audio_cpp.tone_of(m, tone))} for m in able]  # fmt: skip


def better(here: Iterable[str], text: str, tone: str = "") -> dict[str, str]:
    """A voice that is not on this computer and would read this film's text better than any that is: {model, why};
    {} - those here do. Only what is known for certain: the language, (64.7) the tone asked for, figures read right."""
    here = [m for m in audio_cpp.models_of("voice") if m in set(here)]
    others = [m for m in audio_cpp.models_of("voice") if m not in here]
    if here and not any(speaks(m, text) for m in here):
        found = next((m for m in others if speaks(m, text)), "")
        return {"model": found, "why": tr("знает язык ролика")} if found else {}
    if here and tone and not any(audio_cpp.tone_of(m, tone) for m in here):
        found = next((m for m in others if audio_cpp.tone_of(m, tone) and speaks(m, text)), "")
        if found:
            return {"model": found, "why": tr("читает выбранным тоном")}
    if here and FIGURES.search(text) and not any(audio_cpp.MODELS[m].get("figures") for m in here):
        found = next((m for m in others if audio_cpp.MODELS[m].get("figures") and speaks(m, text)), "")
        return {"model": found, "why": tr("верно читает цифры")} if found else {}
    return {}


def first(part: str, offers: list[dict[str, Any]], found: dict[str, Any]) -> dict[str, str]:
    """What the hub's rule takes of a part's candidates: {model, why} - why in the window's language, '' - there was
    nothing to choose from, or nothing is known that sets it apart."""
    best, rest = offers[0], offers[1:]
    why = ""
    if part == "video":
        rates = [m["rate"] for m in rest]
        if rest and best["mark"] is not None and best["mark"] > UNMARKED:
            why = tr("её сцены здесь получили лучшие оценки")
        elif rest and best["mark"] is None and best["stands"] > max(UNMARKED, *(m["stands"] for m in rest)):
            why = tr("лучше держит мелкие детали")
        elif rest and found["sound"] and best["sound"] and not all(m["sound"] for m in rest):
            why = tr("снимает со звуком")
        elif rest and best["rate"] and all(rates):
            why = tr("снимает здесь быстрее других")
    elif part == "voice" and best["tone"]:  # (64.7) those that do not are left out of the list
        why = tr("читает выбранным тоном")
    elif part == "voice" and best["figures"] and not all(m["figures"] for m in rest):
        why = tr("верно читает цифры")
    return {"model": best["id"], "why": why}


SYSTEM = """You choose the models that make a short video. You get the film's idea, what the film has, and - for each \
part to choose - the models on this computer, with what is known of each. Choose one model for each part.

- Judge by what this film needs: what moves in it, whether it is heard, what the narrator reads.
- A mark is how good the scenes filmed here by that model came out, 0 to 10. A model not marked yet is neither good \
nor bad.
- The models of a part are listed the best first by what was measured. Take another than the first only when \
something said of it fits this film better.
- "why": one short phrase in {tongue}, three to ten words - what the model does well for this film. The user reads \
it: no name of the model, no figures you were not given.

Answer with the JSON object only: {form}"""  # i18n: keep
NAMES = {"video": "films the scenes", "voice": "reads the narrator's lines", "music": "makes the music",
         "effects": "makes the scenes' sounds"}  # fmt: skip


def question(found: dict[str, Any], offers: dict[str, list[dict[str, Any]]]) -> tuple[str, str, str]:
    """What the director is asked: (system, prompt, form). `offers` - the parts there is a choice in, each with its
    candidates, the rule's first."""
    has = [f"{found['seconds']} seconds", "with the product's photo" if found["photo"] else "without a photo",
           "with the scenes' own sounds" if found["sound"] else "without the scenes' sounds",
           "with a narrator" if found["voice"] else "without a narrator"]  # fmt: skip
    if found["music"] == "made":
        has.append("with music" + (f" ({found['music_words']})" if found["music_words"] else ""))
    parts = "\n".join(f"<{part}> - {NAMES[part]}\n" + "\n".join(f'- "{m["id"]}" ({m["name"]}): {m["knows"]}.'
                                                               for m in listed) + f"\n</{part}>"
                      for part, listed in offers.items())  # fmt: skip
    form = "{" + ", ".join(f'"{part}": {{"model": "<one of its ids>", "why": "..."}}' for part in offers) + "}"
    prompt = (f"<idea>\n{found['idea']}\n</idea>\nThe film: {', '.join(has)}.\n{parts}\n"
              "Choose the models. Answer with the JSON only.")  # fmt: skip
    return SYSTEM.format(tongue=hearing.TONGUES.get(language(), "English"), form=form), prompt, form


def reader(offers: dict[str, list[dict[str, Any]]]) -> Callable[[str], dict[str, Any] | None]:
    """What reads the answer: {picks: {part: {model, why}}} - the parts it named a candidate for, by its id or its
    name; a part it named something else for is left to the rule. None - not one named, asked again. Words that are
    not in the window's language are not shown."""

    def read(answer: str) -> dict[str, Any] | None:
        start, end = answer.find("{"), answer.rfind("}")
        try:
            data = json.loads(answer[start : end + 1]) if 0 <= start < end else None
        except json.JSONDecodeError:
            return None
        picks = {}
        for part, listed in offers.items():
            said = data.get(part) if isinstance(data, dict) else None
            said = said if isinstance(said, dict) else {"model": said}
            named = str(said.get("model") or "").strip().lower()
            model = next((m["id"] for m in listed if named in (m["id"].lower(), m["name"].lower())), None)
            if model is not None:
                why = " ".join(str(said.get("why") or "").split()).rstrip(".")
                if len(why) > WHY_CHARS:  # cut by a whole word
                    why = why[:WHY_CHARS].rsplit(" ", 1)[0] + "…"
                picks[part] = {"model": model, "why": why if hearing.in_tongue(why) else ""}
        return {"picks": picks} if picks else None

    return read
