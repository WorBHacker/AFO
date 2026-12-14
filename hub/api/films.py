"""/v1/films - «Режиссёр» (stage 50; hub/director.py): a film of scenes. The desktop app's, like the Studio.

GET / - the films, the newest first, each with its scenes; POST / - a film begun: the idea, the length, the
product's photo; GET /<id>; PATCH /<id> - its own changed; DELETE /<id>; POST /<id>/storyboard - «Собрать сценарий»:
the director's model is asked, in the background; PUT /<id>/scenes/<n> - a scene changed by hand; POST /<id>/shoot -
«Снять всё» and «Продолжить», {scene} - «Переснять» that one; POST /<id>/stop - «Стоп»; POST /<id>/join - «Собрать
ролик», {fade}; GET /<id>/file - the joined MP4; GET /<id>/photo - the product's photo. A scene's clip is a job of
the Studio's: /v1/visual/jobs/<job>/mp4. Events: film.changed (the film with its scenes), film.progress (a scene
begun: id, scene, job), film.deleted (id).

(64.12) POST /<id>/advice - «Совет режиссёра»: how the director's model would make the film; its `advice` comes with
film.changed: {length, shape, voice, music, subtitles, idea - each {value, why}}. `seconds` - any number of them within
the hub's limits, 0 - the director says how many.

(Stage 53) The added sound: `voice` - the narrator's voice (GET /v1/sound names them; '' - none), a scene's `say` -
the line read while it goes; `music` - '' | made | file, `music_words` - what music is made, `music_path` (PATCH) -
the user's own file. They are made and mixed in when the film is joined; POST /<id>/stop stops their making.
(57.4) A scene's `speaks` - the person in its frame says its line: the clip goes through «Губы под голос» then.
(63.2) PATCH /<id>: `music_db`, `effects_db` - how loud the music and the scenes' sounds are in the joined film, dB
from the usual; `voice_tempo` - the narrator's pace, (64.7) `voice_tone` - its tone, (64.11) `voice_language` - the
language its lines are read in (GET /v1/sound names them).
POST /<id>/scenes/<n>/say - «Озвучить заново»: the scene's line gets its next reading (`say_take`) when the film is
joined. POST /<id>/music - «Сделать и послушать»: the film's
music made before the join ({film, tune: its file}); event film.tune (id, file) - it is made.

(Stage 51) `checks` - the film's switch, at its beginning and in PATCH: each scene filmed is looked at by the
director's model, one that is not good is filmed anew. The film says the scene looked at now (`checking`), a scene -
what the look said of it (`verdict`, `reason`, `tries`).

(63.1а) A scene's `takes` - the clips filmed for it, with the look's mark of each (`score`), the one it has marked
`now`; POST /<id>/scenes/<n>/take {job} - another of them is the scene's clip.
(63.1б) A scene's `edited` - its description is the person's own, and the look does not rewrite it: what the look
would film by is the scene's `proposed`; POST /<id>/shoot {scene, proposed: true} films the scene by it.
(63.1в) POST /<id>/scenes/<n>/look - «Проверить сцену»: the look at a scene already filmed, nothing filmed anew.
(63.1г) `retakes` - beside `checks`: the look films a bad take anew, or (false) only marks it; a take's `took` - how
long it took to film.
(63.1д) POST /<id>/scenes/<n>/rewrite {wish} - the director writes the scene anew by the person's wish, said in
their own language; the film is «writing» meanwhile, `checking` names the scene.
(64.0) A video model that wants full descriptions: the film's `appearance` - how it looks as a whole, in English
(PATCH changes it: the scenes described from then on are described with it); a scene's `brief` - the storyboard's
short prompt, `told_from` - '' while its full `prompt` is not written yet; `telling` - the scene described now.
(64.1) What makes the film, at its beginning and in PATCH: `model` - the video model, `voice_model`, `music_model`,
`effects_model` - its sound's (GET /v1/sound names them); '' - «Авто». `chosen` - what «Авто» took: {video | voice |
music | effects: {model}}.
(64.2) `chosen` says more: `why` - what the model was taken for, in the window's language; `better` - {model, why} a
voice not on this computer that would read this film better. `picking` - the director is choosing the models now.
(64.5) GET /<id>/wait - {shoot: [least, most], join}: the seconds «Снять всё» and «Собрать ролик» are going to take by
this computer's own measures; null - not measured here yet. (64.2, more) A
scene's `heard.made.by` - its sound was made by that model, not by the film's own.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import AfterValidator, BaseModel, Field

from common.i18n import tr

from .. import director as d
from ..auth import Client
from ..gpu_card import STUDIO, ask_as
from ..visual import SOUND_WORDS
from .llama import require_app

router = APIRouter(prefix="/v1/films")
Shape = Literal["wide", "tall", "square"]


def _length(seconds: int) -> int:
    if seconds and not d.FILM_S[0] <= seconds <= d.FILM_S[1]:
        raise ValueError(f"a film is {d.FILM_S[0]} to {d.FILM_S[1]} seconds long; 0 - as the director says")
    return seconds


Length = Annotated[int, AfterValidator(_length)]  # (64.12)


def _director(request: Request) -> d.Director:
    return request.app.state.director


def _refusal(exc: d.DirectorError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=str(exc))


async def _film(request: Request, film_id: str) -> dict:
    found = await request.app.state.db.acall(lambda conn: d.film(conn, film_id))
    if found is None:
        raise HTTPException(status_code=404, detail=tr("нет такого фильма"))
    return _director(request).shown(found)  # («доделки», after П11) with what its sound waits for


class Photo(BaseModel):
    """The product's photo: a PNG sent (base64), a picture of the Studio's (a job), a chat's (its sha256)."""

    photo_png: str = Field(default="", max_length=28_000_000)
    from_job: str = Field(default="", max_length=64)
    from_blob: str = Field(default="", max_length=64)


class New(Photo):
    idea: str = Field(min_length=1, max_length=4000)
    seconds: Length = 15
    shape: Shape = "wide"
    director: str = Field(default="", max_length=200)  # '' - the model of the role «Режиссёр»
    model: str = Field(default="", max_length=120)  # '' - the first video model that can film it
    checks: bool = True  # (51.1) each scene filmed is looked at by the director's model
    retakes: bool = True  # (63.1г) the look films a bad take anew; false - it only marks it
    sound: bool = True  # (52.6) the scenes are filmed with sound, when the video model films it
    voice: str = Field(default="", max_length=40)  # (53.3) the narrator's voice; '' - no narrator
    music: Literal["", "made"] = ""  # (53.4) music made by its description
    music_words: str = Field(default="", max_length=SOUND_WORDS)  # («доделки» П7) the hub's limit: it cut a longer one
    voice_model: str = Field(default="", max_length=60)  # (64.1) which model makes each sound; '' - «Авто»
    music_model: str = Field(default="", max_length=60)
    effects_model: str = Field(default="", max_length=60)


class Change(Photo):
    """Only what is named changes; `photo: ""` - the photo taken away."""

    idea: str | None = Field(default=None, max_length=4000)
    seconds: Length | None = None
    shape: Shape | None = None
    director: str | None = Field(default=None, max_length=200)
    model: str | None = Field(default=None, max_length=120)
    fade: float | None = Field(default=None, ge=d.FADE_S[0], le=d.FADE_S[1])
    checks: bool | None = None
    retakes: bool | None = None  # (63.1г)
    after: dict | None = None  # (63.1к) {size, motion}: «Улучшить ролик» by itself once the film is joined; {} - not
    sound: bool | None = None
    reshoot: bool | None = None  # (63.1ж) with `sound` changed: the scenes filmed are to be filmed anew
    photo: Literal[""] | None = None
    voice: str | None = Field(default=None, max_length=40)  # (53.3)
    music: Literal["", "made", "file"] | None = None  # (53.4)
    music_words: str | None = Field(default=None, max_length=SOUND_WORDS)  # («доделки» П7) as at its beginning
    music_path: str | None = Field(default=None, max_length=1000)  # the user's own file, on this computer
    # (63.2а) how loud the music and the scenes' sounds are in the joined film, dB from the usual
    music_db: float | None = Field(default=None, ge=d.LEVEL_DB[0], le=d.LEVEL_DB[1])
    effects_db: float | None = Field(default=None, ge=d.LEVEL_DB[0], le=d.LEVEL_DB[1])
    voice_tempo: float | None = Field(default=None, ge=d.TEMPO[0], le=d.TEMPO[1])  # (63.2в) the narrator's pace
    voice_tone: str | None = Field(default=None, max_length=20)  # (64.7) and tone: audio_cpp.TONES; '' - none
    # (64.11) and language: tongues.NAMES; '' - the idea's. Lines written already are put into it by the director first
    voice_language: str | None = Field(default=None, max_length=10)
    subtitles: bool | None = None  # (63.2з) the narrator's lines drawn into the joined film's picture
    bed_words: str | None = Field(default=None, max_length=SOUND_WORDS)  # (63.2ж) the surroundings' sound; '' - none
    appearance: str | None = Field(default=None, max_length=d.TEXT_CHARS["appearance"])  # (64.0) how the film looks
    voice_model: str | None = Field(default=None, max_length=60)  # (64.1) as at its beginning
    music_model: str | None = Field(default=None, max_length=60)
    effects_model: str | None = Field(default=None, max_length=60)


class Scene(BaseModel):
    """Only what is named changes; a seed of none or below 0 - a new one each time the scene is filmed. («Мелочи»
    С6) The texts' limits are the hub's own: it cut a longer one without a word."""

    words: str | None = Field(default=None, max_length=d.TEXT_CHARS["words"])
    prompt: str | None = Field(default=None, max_length=d.TEXT_CHARS["prompt"])
    mode: Literal["text", "picture", "continue", "frames"] | None = None
    seconds: float | None = Field(default=None, ge=d.SCENE_S[0], le=d.SCENE_S[1])
    seed: int | None = Field(default=None, lt=2**31)
    sound_words: str | None = Field(default=None, max_length=SOUND_WORDS)  # (52.6) what is heard in the scene
    say: str | None = Field(default=None, max_length=d.TEXT_CHARS["say"])  # (53.3) the narrator's line
    speaks: bool | None = None  # (57.4) the person in the frame says it: «Губы под голос» when the film is joined


class Wish(BaseModel):
    wish: str = Field(min_length=1, max_length=d.WISH_CHARS)  # (63.1д) what to change in the scene, in any language


class Take(BaseModel):
    job: str = Field(min_length=1, max_length=64)  # (63.1а) the take's clip: a job of the Studio's


class Shoot(BaseModel):
    scene: int | None = Field(default=None, ge=1)  # «Переснять» this one; none - all that are not filmed
    proposed: bool = False  # (63.1б) with `scene`: by the description the look proposed for it


class Join(BaseModel):
    fade: float | None = Field(default=None, ge=d.FADE_S[0], le=d.FADE_S[1])  # none - the film's own


@router.get("")
async def films(request: Request, client: Annotated[Client, Depends(require_app)], limit: int = 50) -> dict:
    found = await request.app.state.db.acall(lambda conn: d.films(conn, max(1, min(limit, 200))))
    return {"films": [_director(request).shown(f) for f in found]}


@router.post("")
async def create(request: Request, body: New, client: Annotated[Client, Depends(require_app)]) -> dict:
    try:
        return {"film": await _director(request).create(body.model_dump())}
    except d.DirectorError as exc:
        raise _refusal(exc) from exc


@router.get("/{film_id}")
async def one(request: Request, film_id: str, client: Annotated[Client, Depends(require_app)]) -> dict:
    return {"film": await _film(request, film_id)}


@router.get("/{film_id}/wait")
async def wait(request: Request, film_id: str, client: Annotated[Client, Depends(require_app)]) -> dict:
    try:
        return {"wait": await _director(request).wait(film_id)}
    except d.DirectorError as exc:
        raise _refusal(exc) from exc


@router.patch("/{film_id}")
async def change(request: Request, film_id: str, body: Change,
                 client: Annotated[Client, Depends(require_app)]) -> dict:  # fmt: skip
    try:
        return {"film": await _director(request).change(film_id, body.model_dump(exclude_unset=True))}
    except d.DirectorError as exc:
        raise _refusal(exc) from exc


@router.delete("/{film_id}")
async def remove(request: Request, film_id: str, client: Annotated[Client, Depends(require_app)]) -> dict:
    try:
        await _director(request).remove(film_id)
    except d.DirectorError as exc:
        raise _refusal(exc) from exc
    return {"deleted": film_id}


@router.post("/{film_id}/storyboard")
async def storyboard(request: Request, film_id: str, client: Annotated[Client, Depends(require_app)]) -> dict:
    """«Собрать сценарий»: the film as it begins to be written; the scenes come with film.changed."""
    try:
        return {"film": await _director(request).write(film_id, background=True)}
    except d.DirectorError as exc:
        raise _refusal(exc) from exc


@router.post("/{film_id}/advice")
async def advice(request: Request, film_id: str, client: Annotated[Client, Depends(require_app)]) -> dict:
    """(64.12) «Совет режиссёра»: the film as it begins to be advised; the advice comes with film.changed."""
    ask_as(STUDIO)  # the person's: a director on this computer answers from the card given away
    try:
        return {"film": await _director(request).advise(film_id, background=True)}
    except d.DirectorError as exc:
        raise _refusal(exc) from exc


@router.put("/{film_id}/scenes/{n}")
async def scene(request: Request, film_id: str, n: int, body: Scene,
                client: Annotated[Client, Depends(require_app)]) -> dict:  # fmt: skip
    try:
        return {"film": await _director(request).edit_scene(film_id, n, body.model_dump(exclude_unset=True))}
    except d.DirectorError as exc:
        raise _refusal(exc) from exc


@router.post("/{film_id}/scenes/{n}/take")
async def take(request: Request, film_id: str, n: int, body: Take,
               client: Annotated[Client, Depends(require_app)]) -> dict:  # fmt: skip
    """(63.1а) Another of the scene's takes is its clip from now on - the person's choice."""
    try:
        return {"film": await _director(request).choose_take(film_id, n, body.job)}
    except d.DirectorError as exc:
        raise _refusal(exc) from exc


@router.post("/{film_id}/scenes/{n}/say")
async def say_again(request: Request, film_id: str, n: int, client: Annotated[Client, Depends(require_app)]) -> dict:
    """(63.2в) «Озвучить заново»: the scene's line is read anew - another reading - when the film is joined next."""
    try:
        return {"film": await _director(request).say_again(film_id, n)}
    except d.DirectorError as exc:
        raise _refusal(exc) from exc


@router.post("/{film_id}/scenes/{n}/rewrite")
async def rewrite(request: Request, film_id: str, n: int, body: Wish,
                  client: Annotated[Client, Depends(require_app)]) -> dict:  # fmt: skip
    """(63.1д) A scene written anew by the person's wish: the film as the director begins; the scene comes with
    film.changed."""
    ask_as(STUDIO)  # the person's: a director on this computer answers from the card given away
    try:
        return {"film": await _director(request).rewrite_scene(film_id, n, body.wish)}
    except d.DirectorError as exc:
        raise _refusal(exc) from exc


@router.post("/{film_id}/scenes/{n}/look")
async def look(request: Request, film_id: str, n: int, client: Annotated[Client, Depends(require_app)]) -> dict:
    """(63.1в) «Проверить сцену»: the film as the look at the scene's take begins; what the look said comes with
    film.changed. Nothing is filmed anew."""
    ask_as(STUDIO)  # the person's: a director on this computer answers from the card given away
    try:
        return {"film": await _director(request).look_at(film_id, n)}
    except d.DirectorError as exc:
        raise _refusal(exc) from exc


@router.post("/{film_id}/music")
async def tune(request: Request, film_id: str, client: Annotated[Client, Depends(require_app)]) -> dict:
    """(63.2б) «Сделать и послушать»: the film's music made now, before the film is joined. `tune` - its file,
    relative to data/media, when it is there already; else '' - it is being made (the film «joining», `making`
    "music"), and film.tune {id, file} says when it is."""
    ask_as(STUDIO)  # the person's, in the Studio: the card given away is theirs again (48.9г; Б2)
    try:
        film, file = await _director(request).tune(film_id)
    except d.DirectorError as exc:
        raise _refusal(exc) from exc
    return {"film": film, "tune": file}


@router.post("/{film_id}/shoot")
async def shoot(request: Request, film_id: str, client: Annotated[Client, Depends(require_app)],
                body: Shoot | None = None) -> dict:  # fmt: skip
    ask_as(STUDIO)  # the person's, in the Studio: the card given away is theirs again (48.9г)
    try:
        began = await _director(request).shoot(film_id, only=body.scene if body else None,
                                               proposed=bool(body and body.proposed))  # fmt: skip
    except d.DirectorError as exc:
        raise _refusal(exc) from exc
    # (63.1з) who else holds the card as the shooting begins - a game, another program's model: the window says it
    return {"film": began, "card": request.app.state.card.other()}


@router.post("/{film_id}/stop")
async def stop(request: Request, film_id: str, client: Annotated[Client, Depends(require_app)]) -> dict:
    try:
        return {"film": await _director(request).stop(film_id)}
    except d.DirectorError as exc:
        raise _refusal(exc) from exc


@router.post("/{film_id}/join")
async def join(request: Request, film_id: str, client: Annotated[Client, Depends(require_app)],
               body: Join | None = None) -> dict:  # fmt: skip
    """«Собрать ролик»: the film as it begins to be joined; the file comes with film.changed."""
    ask_as(STUDIO)  # the person's, in the Studio: its added sound takes the card given away back (48.9г; Б2)
    try:
        return {"film": await _director(request).join(film_id, fade=body.fade if body else None)}
    except d.DirectorError as exc:
        raise _refusal(exc) from exc


@router.get("/{film_id}/file")
async def file(request: Request, film_id: str, client: Annotated[Client, Depends(require_app)]) -> FileResponse:
    path = _director(request).own((await _film(request, film_id))["file"])
    if path is None:
        raise HTTPException(status_code=404, detail=tr("ролик ещё не собран"))
    return FileResponse(path, media_type="video/mp4")


@router.get("/{film_id}/photo")
async def photo(request: Request, film_id: str, client: Annotated[Client, Depends(require_app)]) -> FileResponse:
    path = _director(request).own((await _film(request, film_id))["photo"])
    if path is None:
        raise HTTPException(status_code=404, detail=tr("у фильма нет фото товара"))
    return FileResponse(path, media_type="image/png")
