"""/v1/visual - pictures (D55, stage 29.4; hub/visual.py). The desktop app's, like the installs of picture models.

GET /models - the picture models installed and the one a picture is drawn with by default; POST /images - a picture
asked for (a job, drawn in turn); GET /jobs - the latest; GET /jobs/<id>; POST /jobs/<id>/cancel - «Стоп»; DELETE
/jobs/<id> - deleted for good, with its files (2026-11-25);
POST /videos - a video (29.8а, Wan2.2; a job like a picture's); POST /improve - «Улучшить ролик» (54.5): a video
of the Studio's or a film's improved, a job too; GET /jobs/<id>/file - the picture itself (PNG; a
video - WebP); GET /improve/frame - (56) a frame of the video to be improved, to click the object on; GET
/jobs/<id>/mp4 - a video's MP4 (29.8в, ffmpeg; 48.12: the window plays it); GET
/pictures/<sha256> - a picture a chat holds (data/blobs, 29.6: a model drew it), /pictures/<sha256>/mp4 - a chat's
video as MP4 (48.12). Events: visual.changed (a job), visual.progress (step and preview), visual.deleted ({id}).
"""

from __future__ import annotations

import asyncio
import re
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from common.i18n import tr
from common.picture_sizes import GUIDANCE, SECONDS, STEPS

from .. import director
from .. import visual as v
from ..auth import Client
from ..gpu_card import STUDIO, ask_as
from .llama import require_app

router = APIRouter(prefix="/v1/visual")


def _visual(request: Request) -> v.Visual:
    return request.app.state.visual


def _refusal(exc: v.VisualError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=str(exc))


@router.get("/models")
async def models(request: Request, client: Annotated[Client, Depends(require_app)]) -> dict:
    return await _visual(request).models()


class Own(BaseModel):
    """A picture or video model's own settings («Стабилизация», portion 5): those not given - as it was installed;
    no seed - a new one each time."""

    steps: int | None = Field(default=None, ge=STEPS[0], le=STEPS[1])
    cfg: float | None = Field(default=None, ge=GUIDANCE[0], le=GUIDANCE[1])
    negative: str = Field(default="", max_length=2000)
    seed: int | None = Field(default=None, ge=0, lt=2**31)


@router.put("/models/{model_id}/own")
async def set_own(request: Request, model_id: str, body: Own,
                  client: Annotated[Client, Depends(require_app)]) -> dict:  # fmt: skip
    try:
        return {"own": await _visual(request).set_own(model_id, body.model_dump())}
    except v.VisualError as exc:
        raise _refusal(exc) from exc


@router.delete("/models/{model_id}/own")
async def drop_own(request: Request, model_id: str, client: Annotated[Client, Depends(require_app)]) -> dict:
    """«Как было»: the model as it was installed."""
    try:
        return {"own": await _visual(request).set_own(model_id, None)}
    except v.VisualError as exc:
        raise _refusal(exc) from exc


class Image(BaseModel):
    prompt: str = Field(min_length=1, max_length=4000)
    negative: str = Field(default="", max_length=2000)
    model: str = Field(default="", max_length=120)
    width: int = Field(default=0, ge=0, le=4096)  # 0: the model's own size
    height: int = Field(default=0, ge=0, le=4096)
    # none or below 0: a new one; (the Studio's audit, А7) not one the database cannot hold - the hub failed
    seed: int | None = Field(default=None, lt=2**31)
    conversation_id: str | None = Field(default=None, max_length=64)
    # «По картинке» (29.6б): one source - a job's picture, a chat's (sha256), a PNG sent (base64) - and how much to
    # change it (0.1-0.95; 0.6 unless said); the size then follows its shape
    from_job: str = Field(default="", max_length=64)
    from_blob: str = Field(default="", max_length=64)
    from_png: str = Field(default="", max_length=28_000_000)
    strength: float | None = None


@router.post("/images")
async def image(request: Request, body: Image, client: Annotated[Client, Depends(require_app)]) -> dict:
    ask_as(STUDIO)  # the person's, in the Studio: the card given away is theirs again (48.9г)
    try:
        return {"job": await _visual(request).draw(body.model_dump(), client.name)}
    except v.VisualError as exc:
        raise _refusal(exc) from exc


class Video(BaseModel):
    """A video (29.8а): its shape, how long, «Качественнее» - the family's own larger size; (48.5) by a picture - its
    first frame, as «По картинке» takes one (a job's picture, a chat's, a PNG sent; (50.3) a video's last frame) -
    and the last frame too; (50.4) its own steps and guidance - none: the ones the model was installed with; (52.3)
    with sound - when the model films it - and what is heard."""

    prompt: str = Field(min_length=1, max_length=4000)
    negative: str = Field(default="", max_length=2000)
    model: str = Field(default="", max_length=120)
    shape: Literal["wide", "tall", "square"] = "wide"
    seconds: float = Field(default=2.0, ge=SECONDS[0], le=SECONDS[1])
    hd: bool = False
    seed: int | None = Field(default=None, lt=2**31)
    steps: int | None = Field(default=None, ge=STEPS[0], le=STEPS[1])
    cfg: float | None = Field(default=None, ge=GUIDANCE[0], le=GUIDANCE[1])
    conversation_id: str | None = Field(default=None, max_length=64)
    sound: bool = True
    sound_words: str = Field(default="", max_length=v.SOUND_WORDS)
    from_job: str = Field(default="", max_length=64)
    from_blob: str = Field(default="", max_length=64)
    from_png: str = Field(default="", max_length=28_000_000)
    last_job: str = Field(default="", max_length=64)
    last_blob: str = Field(default="", max_length=64)
    last_png: str = Field(default="", max_length=28_000_000)


@router.post("/videos")
async def video(request: Request, body: Video, client: Annotated[Client, Depends(require_app)]) -> dict:
    ask_as(STUDIO)  # the person's, in the Studio: the card given away is theirs again (48.9г)
    try:
        job = await _visual(request).video(body.model_dump(), client.name)
    except v.VisualError as exc:
        raise _refusal(exc) from exc
    # (63.1з) who else holds the card as the video is asked for - a game, another program's model: the window says it
    return {"job": job, "card": request.app.state.card.other()}


class Click(BaseModel):
    """(63.3в) A further click on the frame clicked: `keep` - another thing, or another part of it, picked too;
    not `keep` - what is not the object: taken away."""

    x: float = Field(ge=0.0, le=1.0)
    y: float = Field(ge=0.0, le=1.0)
    keep: bool = True


class Subject(BaseModel):
    """(56) «Только предмет»: where the object was clicked - `share` of the video's length, `x`, `y` of the frame;
    (63.3в) `more` - the further clicks on that frame."""

    share: float = Field(ge=0.0, le=1.0)
    x: float = Field(ge=0.0, le=1.0)
    y: float = Field(ge=0.0, le=1.0)
    more: list[Click] = Field(default_factory=list, max_length=7)


class Draw(BaseModel):
    """(58) «Заменить предмет» (`object`), «Заменить фон» (`background`) - where the object was clicked, what to
    draw; «Формат» (`edges`) - the format the edges are drawn to; (59) «Перерисовать всё» (`motion`) - the whole
    video by its depth and the words. `fast` - «Быстрее», else «Тщательнее». (63.3в) `more` - the further clicks
    on the frame clicked (an object, the background). (63.3г) `sample` - a picture of what the object is replaced
    with, a file on this computer: the hub copies it for the job."""

    kind: Literal["object", "background", "edges", "motion"]
    words: str = Field(default="", max_length=500)
    fast: bool = True
    share: float | None = Field(default=None, ge=0.0, le=1.0)
    x: float | None = Field(default=None, ge=0.0, le=1.0)
    y: float | None = Field(default=None, ge=0.0, le=1.0)
    more: list[Click] = Field(default_factory=list, max_length=7)
    canvas: Literal["9:16", "1:1", "16:9"] | None = None
    sample: str = Field(default="", max_length=1000)


class Lips(BaseModel):
    """(57) «Губы под голос»: the video's own sound (`clip`), or a voice's file on this computer (`file`, its path -
    the hub copies it for the job)."""

    voice: Literal["clip", "file"]
    path: str = Field(default="", max_length=1000)


class Camera(BaseModel):
    """(59) «Камера»: the video filmed anew along one of ReCamMaster's moves; `words` - what is in it (unless said,
    its own); (63.3з) `amount` - how far of its way the move goes, 0.1 to 1 (none: the whole way)."""

    move: Literal["pan_right", "pan_left", "tilt_up", "tilt_down", "zoom_in", "zoom_out", "rise", "sink", "arc_left",
                  "arc_right"]  # fmt: skip
    words: str = Field(default="", max_length=500)
    amount: float | None = Field(default=None, ge=0.1, le=1.0)


class Improve(BaseModel):
    """«Улучшить ролик» (54.5): a video of the Studio's or a film's joined one; twice as large (fast or with
    details), 60 frames a second or slowed, only the object clicked (56), an object, the background or the edges
    drawn anew (58), the mouth to a voice (57), another camera's move (59) - any of them, or several (`select`,
    `draw`, `lips`, `camera` - one of them). (63.3а) `stretch` - a slowed video keeps its sound, stretched with
    it: without it a slowed video has none."""

    from_job: str = Field(default="", max_length=64)
    film: str = Field(default="", max_length=64)
    size: Literal["sharp", "detail"] | None = None
    motion: Literal["fps60", "slow2", "slow4"] | None = None
    stretch: bool = False
    select: Subject | None = None
    draw: Draw | None = None
    lips: Lips | None = None
    camera: Camera | None = None


@router.post("/improve")
async def improve(request: Request, body: Improve, client: Annotated[Client, Depends(require_app)]) -> dict:
    ask_as(STUDIO)  # the person's, in the Studio: the card given away is theirs again (48.9г)
    try:
        return {"job": await _visual(request).improve(body.model_dump(), client.name)}
    except v.VisualError as exc:
        raise _refusal(exc) from exc


@router.get("/improve/frame")
async def improve_frame(request: Request, client: Annotated[Client, Depends(require_app)],
                        share: Annotated[float, Query(ge=0.0, le=1.0)], from_job: str = "",
                        film: str = "") -> Response:  # fmt: skip
    """(56) «Только предмет»: a frame of the video to be improved - `share` of its length - as a JPEG; the window
    shows it, the object is clicked on it."""
    try:
        data = await _visual(request).frame({"from_job": from_job[:64], "film": film[:64]}, share)
    except v.VisualError as exc:
        raise _refusal(exc) from exc
    return Response(data, media_type="image/jpeg")


Share = Annotated[float, Query(ge=0.0, le=1.0)]


def _clicks(said: str) -> list[dict]:
    """(63.3в) `more` of a query - "x,y,1;x,y,0" - as the further clicks; not that - refused."""
    try:
        return [{"x": float(x), "y": float(y), "keep": {"1": True, "0": False}[keep]}
                for x, y, keep in (one.split(",") for one in said.split(";") if one)]  # fmt: skip
    except ValueError, KeyError:
        raise HTTPException(status_code=422, detail=tr("нет такого улучшения")) from None


@router.get("/improve/outline")
async def improve_outline(request: Request, client: Annotated[Client, Depends(require_app)], share: Share, x: Share,
                          y: Share, from_job: str = "", film: str = "",
                          more: Annotated[str, Query(max_length=200)] = "") -> Response:  # fmt: skip
    """(63.3б) What a click picks, before the video is made: the frame of /improve/frame with the object at (`x`,
    `y`) - shares of the frame - as it is and the rest darkened, a JPEG. SAM 2.1 at that one frame, on the processor:
    seconds, the card not taken; a newer look stops the one before (409 «остановлено»). (63.3в) `more` - the further
    clicks on the frame, "x,y,1;x,y,0": 1 - picked too, 0 - taken away."""
    try:
        data = await _visual(request).outline({"from_job": from_job[:64], "film": film[:64]}, share, x, y,
                                              _clicks(more))  # fmt: skip
    except v.VisualError as exc:
        raise _refusal(exc) from exc
    return Response(data, media_type="image/jpeg")


@router.get("/improve/depth")
async def improve_depth(request: Request, client: Annotated[Client, Depends(require_app)], share: Share,
                        from_job: str = "", film: str = "") -> Response:  # fmt: skip
    """(63.3е) What «Перерисовать всё» draws by, before the video is made: the depth of the frame of /improve/frame -
    gray, near bright -, a JPEG. «Глубина кадра» at that one frame, on the processor: the card not taken."""
    try:
        data = await _visual(request).depth({"from_job": from_job[:64], "film": film[:64]}, share)
    except v.VisualError as exc:
        raise _refusal(exc) from exc
    return Response(data, media_type="image/jpeg")


@router.get("/jobs")
async def jobs(request: Request, client: Annotated[Client, Depends(require_app)], limit: int = 50) -> dict:
    limit = max(1, min(limit, 500))

    def listed(conn) -> list[dict]:
        # (63.1и) not the films' own clips - a scene's other takes, a clip with its lips made: «Режиссёр» shows them
        hidden = director.service_jobs(conn)
        return [j for j in v.jobs(conn, min(limit + len(hidden), 1000)) if j["id"] not in hidden][:limit]

    found = await request.app.state.db.acall(listed)
    return {"jobs": [_visual(request).shown(j) for j in found]}  # («доделки» П11) with what one waits for


async def _job(request: Request, job_id: str) -> dict:
    found = await request.app.state.db.acall(lambda conn: v.job(conn, job_id))
    if found is None:
        raise HTTPException(status_code=404, detail=tr("нет такой картинки"))
    return _visual(request).shown(found)


@router.get("/jobs/{job_id}")
async def one(request: Request, job_id: str, client: Annotated[Client, Depends(require_app)]) -> dict:
    return {"job": await _job(request, job_id)}


@router.post("/jobs/{job_id}/cancel")
async def cancel(request: Request, job_id: str, client: Annotated[Client, Depends(require_app)]) -> dict:
    try:
        return {"job": await _visual(request).cancel(job_id)}
    except v.VisualError as exc:
        raise _refusal(exc) from exc


@router.delete("/jobs/{job_id}")
async def remove(request: Request, job_id: str, client: Annotated[Client, Depends(require_app)]) -> dict:
    """A picture or a video deleted for good (2026-11-25): its files and its row - not one going on, not a film's
    scene's clip, not the source of an improvement going on (409, in words)."""
    try:
        await _visual(request).remove(job_id)
    except v.VisualError as exc:
        raise _refusal(exc) from exc
    return {"deleted": job_id}


@router.get("/jobs/{job_id}/file")
async def file(request: Request, job_id: str, client: Annotated[Client, Depends(require_app)]) -> FileResponse:
    path = _visual(request).file(await _job(request, job_id))
    if path is None:
        raise HTTPException(status_code=404, detail=tr("картинки ещё нет"))
    # a video: WebP - or, with sound (52.3), WebM
    return FileResponse(path, media_type=v.clip_type(path) or "application/octet-stream")


@router.get("/jobs/{job_id}/mp4")
async def mp4(request: Request, job_id: str, client: Annotated[Client, Depends(require_app)]) -> FileResponse:
    """A video's MP4 (29.8в): made the first time it is asked for - ffmpeg fetched first, ~86 MB, once."""
    try:
        path = await _visual(request).mp4(await _job(request, job_id))
    except v.VisualError as exc:
        raise _refusal(exc) from exc
    return FileResponse(path, media_type="video/mp4")


@router.get("/pictures/{name}")
async def picture(request: Request, name: str, client: Annotated[Client, Depends(require_app)]) -> FileResponse:
    """A picture a chat holds (data/blobs, by its sha256; 29.6) - only a picture: other files sent with messages are
    not given here."""
    path = request.app.state.chat.blobs / name if re.fullmatch(r"[0-9a-f]{64}", name) else None
    kind = await asyncio.to_thread(v.picture_type, path) if path is not None else None
    if kind is None:
        raise HTTPException(status_code=404, detail=tr("нет такой картинки"))
    return FileResponse(path, media_type=kind)


@router.get("/pictures/{name}/mp4")
async def picture_mp4(request: Request, name: str, client: Annotated[Client, Depends(require_app)]) -> FileResponse:
    """The MP4 of a video a chat holds (48.12): its card in the window plays it - made once, ffmpeg as for a job's."""
    if not re.fullmatch(r"[0-9a-f]{64}", name):
        raise HTTPException(status_code=404, detail=tr("нет такой картинки"))
    try:
        path = await _visual(request).blob_mp4(request.app.state.chat.blobs, name)
    except v.VisualError as exc:
        raise _refusal(exc) from exc
    return FileResponse(path, media_type="video/mp4")
