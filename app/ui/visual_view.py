"""«Нарисовать» in the window (stage 29.5, D55): a description, the shape, «Быстрее ↔ Качественнее», the picture as it
is drawn - step and preview - and the result: «Ещё вариант», «Сохранить как…», the folder; the latest pictures
beside it. The chip «Нарисовать» in the chat's input opens it with what was typed.

«По картинке» (29.6б): the picture shown («По этой картинке»), a file («Выбрать картинку…» - any picture Qt reads,
sent as PNG), or a chat's (a click on it there) is the source, with «Чуть / Заметно / Сильно»; the hub sizes the
picture by its shape. Only models of several steps draw from a source.

A picture that did not come out goes a rung lower by itself in the hub (29.4б); the sheet says how - «меньшим
размером», «моделью …» - and before the next one shows where it will begin: the model that comes out here in place of
the chosen one, no more pixels than came out.

The hub draws (hub/visual.py); this asks and shows. Pictures reach QML through an image provider
(image://pictures/...): the preview's JPEG from the progress events, a result's PNG fetched once and kept.

A video (48.12) plays in Qt Multimedia's player (VideoPlayer.qml) from its MP4, which the hub makes from the WebP
the first time it is shown - the player goes to any frame of it and keeps none; the WebP plays until then.

(66.8) Two Studios side by side: each area of the Studio has its own form and canvas (`VisualView`, a place's); the
hub's models, its latest jobs - the queue and «Последние» -, their progress and the pictures kept are everyone's
(`VisualJobs`, the controller's), read through each view by the names one view had.
"""

from __future__ import annotations

import base64
import os
import re
import shutil
import threading
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QBuffer, QByteArray, QIODevice, QObject, QSize, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices, QImage
from PySide6.QtQuick import QQuickImageProvider

from common.i18n import N_, decimal, tr
from common.picture_sizes import CPU_PIXELS, GUIDANCE, SHAPES, STEPS, clip_of, fit, size_for, video_size
from common.plain_errors import plain
from hub.gpu_card import GIVEN_WORDS

from ..hub_client import HubError
from .enhance_view import improvement
from .link_files import LinkFiles, coming
from .models import RowModel

if TYPE_CHECKING:
    from .chat_pane import ChatPane
    from .controller import Controller

SHAPE_NAMES = [("square", N_("Квадрат")), ("wide", N_("Широкая")), ("tall", N_("Высокая"))]
QUALITY = [("fast", N_("Быстрее")), ("quality", N_("Качественнее"))]
STATUS = {"queued": N_("в очереди"), "running": N_("рисую"), "done": N_("готово"), "failed": N_("не вышло"),
          "cancelled": N_("остановлено")}  # fmt: skip
# («доделки» П11) «Улучшить» or a piece of sound that waits for a local chat's answer to end (the hub's `waits`); (О4)
# a picture or a video too
WAITS_CHAT = N_("ждёт конца ответа чата")
REFINING = 70  # (Д15.8) percent of its steps past which a job with no preview is «доводится»
CARD_FLASH_MS = 12000  # (63.1з) who else holds the card: long enough to read and to close that program
RECENT = 30  # the Studio's gallery (48.7в) - and its queue: the jobs going on are among the latest
BLOBS = 16  # the chats' pictures the window keeps as the hub gave them: the last shown
# the queue's strip and «Последние» row by row (the Studio's audit, Б19); key: the job's id
QUEUE_ROLES = ["key", "kind", "prompt", "words", "percent"]
RECENT_ROLES = ["key", "prompt", "source", "chosen", "video"]
GALLERY = [("all", N_("Всё")), ("image", N_("Картинки")), ("video", N_("Видео"))]  # 48.7в
MODES = [("picture", N_("Картинка")), ("video", N_("Видео")), ("audio", N_("Аудио"))]  # 29.8б; (portion 5) «Аудио»
NO_KIND = {"picture": N_("Модели для картинок ещё нет — щелчок откроет «Установки»"),
           "video": N_("Модели для видео ещё нет — щелчок откроет «Установки»")}  # fmt: skip
# a video by words, by a picture (its first frame), by two frames (48.7б) - as its model films (the hub's `modes`):
# the switch's short word (the Studio's column is narrow), the model menu's whole one
VIDEO_MODES = [("text", N_("Описание"), N_("по описанию")), ("picture", N_("Кадр"), N_("по картинке")),
               ("frames", N_("Два кадра"), N_("по двум кадрам"))]  # fmt: skip
LENGTHS = [("1", N_("1 с")), ("2", N_("2 с")), ("3", N_("3 с"))]
CHIP_S = 2.0  # a Mac's chip (M3.1, the hub's visual.MAC_VIDEO_S): a clip this long at most, and no HD
STRENGTHS = [("little", N_("Чуть"), 0.3), ("some", N_("Заметно"), 0.6), ("much", N_("Сильно"), 0.85)]
_TIER = {"fast": ("main", "light", "quality"), "quality": ("quality", "main", "light")}
TUNING = ("steps", "cfg", "negative", "seed")  # a model's own settings («Стабилизация», portion 5), the hub's OWN_KEYS
SEEDS = 2**31  # a seed: 0 up to this, not it
# (63.4в) a model's own settings far from what it is made for: twice the steps or half of them; guidance this far
# from its own - as far as the director's look may take a scene's (hub/director.py, CFG_ROOM)
STEPS_FAR = 2
GUIDANCE_FAR = 2.0
NEGATIVE = 2000  # the hub's longest negative
PROMPT = 4000  # the hub's longest description of a picture or a video (hub/api/visual.py)
SOUND_WORDS = 600  # the hub's longest «что слышно» (hub.visual.SOUND_WORDS)
SAMPLE = 2048  # a picture from the disk goes to the hub no larger than this on its longer side: it sizes it anyway
DIRECTOR = "director"  # «Вручную | Режиссёр» (50.9; film_view.KINDS): the director's film of scenes


def pick_model(models: list[dict[str, Any]], default: str, quality: str) -> dict[str, Any] | None:
    """«Быстрее» - the hub's default (the tier this computer draws fast); «Качественнее» - the quality one if there."""
    if quality == "fast":
        found = next((m for m in models if m["model_id"] == default), None)
        if found:
            return found
    order = _TIER.get(quality, _TIER["fast"])
    return min(models, key=lambda m: order.index(m["tier"]) if m["tier"] in order else len(order), default=None)


def seconds_text(seconds: float | None) -> str:
    if seconds is None:
        return ""
    return tr("{seconds} с", seconds=f"{seconds:.1f}".replace(".", ",") if seconds < 10 else round(seconds))


def clock_text(seconds: float) -> str:
    """The time a video has taken so far (48's review): 1:07, 1:02:05."""
    hours, rest = divmod(int(seconds), 3600)
    return f"{hours}:{rest // 60:02d}:{rest % 60:02d}" if hours else f"{rest // 60}:{rest % 60:02d}"


def filming(step: tuple[int, int], seconds: float | None) -> str:
    """A video going on, in words (48's review): its step out of its steps - or, its model giving none (HunyuanVideo
    1.5), the time it has taken; "" with neither yet."""
    if step[1]:
        return tr("{doing}: шаг {step} из {steps}", doing=tr("снимаю"), step=step[0], steps=step[1])
    if seconds is not None:
        return tr("{doing}: {time}", doing=tr("снимаю"), time=clock_text(seconds))
    return ""


class PictureProvider(QQuickImageProvider):
    """image://pictures/preview/<id>/<n> - the picture as it is drawn; image://pictures/job/<id> - a finished one;
    image://pictures/blob/<sha256> - one a chat holds (29.6: a model drew it), asked of the hub the first time - on
    QML's loading thread, the chat's frame is asynchronous; image://pictures/source/<n>, …/last/<n> - a Studio's
    sample and a video's last frame (66.8: each area of the Studio its own)."""

    def __init__(self):
        super().__init__(QQuickImageProvider.ImageType.Image)
        # (66.8) the pictures as they are drawn, by the job's id - a job's own: two canvases may show two jobs, and a
        # job's preview is no other's (the Studio's audit, Б13); kept while it goes on
        self.previews: dict[str, bytes] = {}
        self.pictures: dict[str, bytes] = {}  # the Studio's, by the job's id: those it shows (`VisualJobs.prune`)
        # the chats' pictures shown last, the latest at the end - no more than BLOBS (the Studio's audit, Б19: every
        # one ever shown was kept); filled on QML's loading thread, read on the window's - under the lock
        self.blobs: dict[str, bytes] = {}
        self._lock = threading.Lock()
        self.fetch: Callable[[str], bytes] | None = None  # a chat's picture from the hub
        # «По картинке»: the samples shown (29.6б), a video's last frames (48.7б) - (66.8) each area's, by its own key
        self.samples: dict[str, bytes] = {}
        self.pick = b""  # (56) «Только предмет»: the frame the object is clicked on

    def blob(self, key: str) -> bytes:
        """A chat's picture, if it is among those kept - the latest shown from now on; b"" - not kept."""
        with self._lock:
            data = self.blobs.pop(key, b"")
            if data:
                self.blobs[key] = data
            return data

    def _keep_blob(self, key: str, data: bytes) -> None:
        with self._lock:
            self.blobs.pop(key, None)
            self.blobs[key] = data
            while len(self.blobs) > BLOBS:
                del self.blobs[next(iter(self.blobs))]

    def requestImage(self, picture_id: str, size: QSize, requested: QSize) -> QImage:
        kind, _, key = picture_id.partition("/")
        if kind == "blob":
            data = self.blob(key)
            if not data and self.fetch is not None:
                try:
                    data = self.fetch(key)
                except HubError:
                    data = b""
                if data:
                    self._keep_blob(key, data)
        elif kind in ("source", "last"):
            data = self.samples.get(key, b"")
        elif kind == "pick":
            data = self.pick
        elif kind == "preview":  # <the job's id>/<its preview's number>
            data = self.previews.get(key.partition("/")[0], b"")
        else:
            data = self.pictures.get(key, b"")
        image = QImage()
        image.loadFromData(data)
        return shrunk(image, requested)


def shrunk(image: QImage, wanted: QSize) -> QImage:
    """A picture no larger than an Image's `sourceSize` asks («Стабилизация», portion 5: a chat's picture was held
    and drawn at its whole size, 1344 × 768 and more, shown 420 wide): its shape kept, never made larger; nothing
    asked - as it is."""
    width, height = wanted.width(), wanted.height()
    if image.isNull() or (width <= 0 and height <= 0):
        return image
    if width > 0 and height > 0:
        fits = image.width() <= width and image.height() <= height
        return image if fits else image.scaled(width, height, Qt.AspectRatioMode.KeepAspectRatio,
                                               Qt.TransformationMode.SmoothTransformation)  # fmt: skip
    smooth = Qt.TransformationMode.SmoothTransformation
    if width > 0:
        return image if image.width() <= width else image.scaledToWidth(width, smooth)
    return image if image.height() <= height else image.scaledToHeight(height, smooth)


LOUD = ".webm"  # a clip with sound (52.5): the engine's WebM - no picture to QML; its poster lies beside it
IMPROVED = ".mp4"  # an improved video (54.5): an MP4 itself - no picture to QML either; its poster lies beside it


def still_of(clip: Path) -> Path:
    """What the window shows of a clip as a picture - in its lists, in the player until the MP4 plays: a silent
    clip's WebP itself, a clip with sound's poster, which the hub makes with its MP4 (52.3), an improved video's
    poster (54.5)."""
    return clip.with_suffix(".jpg") if clip.suffix in (LOUD, IMPROVED) else clip


def sample_png(path: str) -> tuple[bytes, str] | None:
    """A picture file as it is sent to the hub - a sample, a video's frame, a film's photo: a PNG, its longer side
    no more than SAMPLE (its shape kept; a smaller one as it is), and that PNG in base64; None - Qt does not read
    the file. For a pool thread: a large photo takes seconds."""
    image = QImage(path)
    if image.isNull():
        return None
    if max(image.width(), image.height()) > SAMPLE:
        image = image.scaled(SAMPLE, SAMPLE, Qt.AspectRatioMode.KeepAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)  # fmt: skip
    array = QByteArray()
    buffer = QBuffer(array)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    data = bytes(array.data())
    return data, base64.b64encode(data).decode()


def card_taken(other: dict[str, Any] | None) -> str:
    """(63.1з; DirectorIssues, Н2) What the person is told as a video or a film's shooting begins while another
    program holds the graphics card - the hub's word with its answer (`card`): a game, a program drawing hard now,
    another program's model and what it holds. "" - nobody else is on the card."""
    if not other:
        return ""
    name = other.get("name") or tr("другая программа")
    if other.get("kind") == "game":
        first = tr("На видеокарте игра {name}.", name=name)
    elif other.get("kind") == "drawing":
        first = tr("{name} сейчас нагружает видеокарту.", name=name)
    else:
        first = tr("Видеокарту занимает {name} — {gib} ГБ.", name=name, gib=decimal(f"{other.get('gib') or 0:g}"))
    return tr("{first} Съёмка может идти медленнее или не выйти — закройте эту программу или подождите.", first=first)


def too_long(what: str, text: str, limit: int) -> str:
    """Words for a text longer than the hub takes - said before anything is sent, and nothing is cut (the Studio's
    audit, Б12: the window had no limits and showed the hub's refusal as it came); "" - it fits."""
    if len(text) <= limit:
        return ""
    return tr("{what} длиннее {limit} знаков (сейчас {now}) — сократите его", what=what, limit=limit, now=len(text))


def improving(step: tuple[int, int], waits: str = "") -> str:
    """A video being improved, in words (54.6): how far, out of 100. («Доделки» П11) `waits` - "chat": it waits for
    a local chat's answer to end before the models are unloaded - it said «улучшаю…», 0 %."""
    if waits == "chat":
        return tr(WAITS_CHAT)
    if step[1]:
        return tr("улучшаю: {percent}%", percent=round(100 * step[0] / step[1]))
    return tr("улучшаю…")


class VisualJobs(QObject):
    """(66.8) What the window's Studios share - each area of the Studio has its own form and canvas (`VisualView`),
    which reads these through itself by the names one view had: the hub's picture and video models, its latest jobs
    (the queue among them, «Последние»), each job's progress and preview, the pictures the window keeps, the players'
    volume, the chats' videos. The hub's events come here (`on_event`); each view hears of a change."""

    changed = Signal()
    # a job's progress alone - its step, its time, its wait, the preview -: each view re-reads what shows it alone
    # (Design.md, Д9.1: its `progressChanged`), and the Python that follows it - «Режиссёр» (a scene's step), the
    # capsule; never rung with `changed`, which they hear apart
    stepped = Signal()
    # (Design.md, Д9.6) what the director's view (film_view.py) reads of the Studio, each rung after the `changed` of
    # its change: the jobs - their states, the latest, a video's MP4 made or not -, and the video models. A form's
    # typing and switches ring its own view's `changed` alone: each letter of the description re-read the whole
    # director's view
    jobsChanged = Signal()
    videoModelsChanged = Signal()

    def __init__(self, app: Controller):
        super().__init__(app)
        self.app = app
        self.provider = PictureProvider()
        self.provider.fetch = self._picture
        self._models: list[dict[str, Any]] = []
        self._default = ""
        self._loaded = False
        self._load_error = ""  # why the models did not come at the last `load` (the Studio's audit, А1)
        self._list_error = ""  # (step О6) why the latest jobs did not come
        self._recent: list[dict[str, Any]] = []
        # (the Studio's audit, А2) the latest jobs being read from the hub - how many requests are on their way -, and
        # what came meanwhile (id -> the job, None: deleted): newer than what such a request read, it goes over its
        # answer
        self._listing = 0
        self._heard: dict[str, dict[str, Any] | None] = {}
        self._fetching: set[str] = set()
        # the jobs «готово» whose picture the hub does not have (404: its cleaning took the file) - not asked for at
        # every `load` again (the Studio's audit, А6)
        self._gone: set[str] = set()
        self._videos: list[dict[str, Any]] = []
        self._volume, self._muted = 1.0, False  # the players' (52.5): one for the Studios, «Режиссёр» and a chat
        self._progress: dict[str, tuple[int, int]] = {}  # each job's step of its steps (48.7в: the queue)
        self._clock: dict[str, float] = {}  # a video's time so far, its model giving no step (48's review)
        self._waits: dict[str, str] = {}  # («доделки» П11) what a job waits for, as its progress says: "chat"
        self._preview = 0  # bumped with each preview: QML asks the provider again
        self._samples = 0  # (66.8) the number of the last sample kept: each its own key in the provider
        self._held = False  # the hub's queue waits for the person after «Выгрузить» (48.9д): its words change
        self._chip = False  # (M3.1) the hub's status says the computer films on a Mac's chip
        app.statusChanged.connect(self._held_changed)
        self._making: set[str] = set()  # the videos whose MP4 the hub is making for the player (48.12)
        self._unplayable: dict[str, str] = {}  # those it could not make: why
        self._chat_videos: set[str] = set()  # the videos chats have shown (48.12): their MP4s wanted

    def views(self) -> list[VisualView]:
        """Each place's Studio - its form and its canvas (66.8), in the places' order."""
        return [v for p in self.app.panes if (v := getattr(p, "visual_view", None)) is not None]

    def prune(self) -> None:
        """After every change but a job's step - each view's (`VisualView._follow`): of the pictures kept, those shown
        alone (the Studio's audit, Б19: the bytes of every picture ever drawn stayed while the window was open) - and
        the samples no area shows (66.8)."""
        wanted = self._wanted()
        for job_id in [k for k in self.provider.pictures if k not in wanted]:
            self.provider.pictures.pop(job_id, None)
        self._gone &= wanted
        held = set()
        for view in self.views():
            for sample in (view._source, view._last):
                kind, _, key = sample.get("shown", "").removeprefix("image://pictures/").partition("/")
                if kind in ("source", "last"):
                    held.add(key)
        for key in [k for k in self.provider.samples if k not in held]:
            self.provider.samples.pop(key, None)

    def _wanted(self) -> set[str]:
        """The jobs whose pictures the window shows: the latest, the ones on the canvases, the samples'."""
        out = {j["id"] for j in self._recent}
        for view in self.views():
            out |= {view._job.get("id", ""), view._source.get("from_job", "")}
        return out

    def keep_sample(self, data: bytes) -> str:
        """(66.8) A sample's or a last frame's picture, kept for QML under a key of its own: its address's last part."""
        self._samples += 1
        key = str(self._samples)
        self.provider.samples[key] = data
        return key

    # ================= what every Studio shows the same =================

    @Slot(float)
    def setVolume(self, volume: float) -> None:
        """The players' volume, 0 to 1; moved - the sound is on again."""
        self._volume, self._muted = max(0.0, min(1.0, float(volume))), False
        self.changed.emit()

    @Slot(bool)
    def setMuted(self, muted: bool) -> None:
        self._muted = bool(muted)
        self.changed.emit()

    def playable(self, key: str, mp4: Path, make: Callable[[], Any], webp: str) -> str:
        """A video's MP4 as a file's URL, if the hub has made it; else the hub is asked (once) - after the binding
        that asked has been worked out - and "" for now: the player shows the first frame, still (48.12.8). None
        made: the WebP's URL - it plays, as Qt reads it, without seeking."""
        if mp4.is_file():
            return QUrl.fromLocalFile(str(mp4)).toString()
        if key in self._unplayable:
            return webp
        if key not in self._making and key not in self._unplayable and self.app.client is not None:
            self._making.add(key)

            def made(_data: bytes) -> None:
                self._making.discard(key)
                if not mp4.is_file():  # a hub with another data folder: nothing here to play
                    self._unplayable[key] = tr("MP4 нет в папке данных")
                self.changed.emit()
                self.jobsChanged.emit()

            def failed(error: Exception) -> None:
                self._making.discard(key)
                self._unplayable[key] = str(error)
                self.changed.emit()
                self.jobsChanged.emit()

            def ask() -> None:
                self.app._call(make, made, failed)
                self.changed.emit()  # its note: being made
                self.jobsChanged.emit()

            QTimer.singleShot(0, ask)
        return ""

    def play_note(self, key: str) -> str:
        if key in self._unplayable:
            return tr("без перемотки: {error}", error=self._unplayable[key])
        if key in self._making:
            return tr("готовлю перемотку… В первый раз AFO скачает ffmpeg (~86 МБ)")  # the clip plays meanwhile
        return ""

    def blob_url(self, blob: str) -> str:
        """A video a chat holds (29.8б), as a file: the hub keeps it in data/blobs on this computer."""
        return QUrl.fromLocalFile(str(self.app.paths.blobs / blob)).toString() if blob else ""

    def show_video(self, blob: str) -> None:
        """A chat's video card shown (48.12): its MP4 is wanted - `chat_videos` has it once the hub has made it."""
        if re.fullmatch(r"[0-9a-f]{64}", blob) and blob not in self._chat_videos:
            self._chat_videos.add(blob)
            self.changed.emit()

    def chat_videos(self) -> dict:
        """The videos chats show (48.12), each {mp4: its MP4's URL - the hub makes it as the video is filmed
        (48.12.8), an older one's from the chat's copy when shown -, "" until then, the copy's if none can be made;
        note: why it does not seek yet}."""
        out = {}
        for blob in self._chat_videos:
            key, webp = f"blob/{blob}", self.blob_url(blob)
            mp4 = self.playable(key, self.app.paths.blobs / f"{blob}.mp4",
                            lambda blob=blob: self.app.client.visual_picture_mp4(blob), webp)  # fmt: skip
            out[blob] = {"mp4": mp4, "note": self.play_note(key) if mp4 in ("", webp) else ""}
        return out

    def _held_changed(self) -> None:
        held, chip = bool(self.app.status.get("studioHeld")), bool(self.app.status.get("unified"))
        if (held, chip) != (self._held, self._chip):
            self._held, self._chip = held, chip
            for view in self.views():
                view._fit_length()
            self.changed.emit()

    def kinds(self) -> list[str]:
        """What there is to make (48.8): pictures with a picture model, videos with a video model."""
        return [k for k, _n in MODES if k != "audio" and (self._videos if k == "video" else self._models)]

    @property
    def queue(self) -> list[dict[str, Any]]:
        """The jobs going on (48.7в) - the hub's queue, as they came: each how far it is; ✕ cancels it."""
        out = []
        for j in self._recent:
            if j["status"] not in ("queued", "running"):
                continue
            video = j.get("kind") == "video"
            step, steps = self._progress.get(j["id"], (0, 0))
            if j["status"] == "queued" and not steps:  # after «Выгрузить» it waits for the person (48.9д)
                words = tr(GIVEN_WORDS) if self.app.status.get("studioHeld") else tr("в очереди")
            elif j.get("enhance"):  # a video being improved (54.6)
                words = improving((step, steps), self._waits.get(j["id"], ""))
            elif self._waits.get(j["id"]) == "chat":  # (О4) a picture or a video waits for a local chat's answer
                words = tr(WAITS_CHAT)
            elif video:
                words = filming((step, steps), self._clock.get(j["id"])) or tr("снимаю")
            else:
                doing = tr("рисую")
                words = tr("{doing}: шаг {step} из {steps}", doing=doing, step=step, steps=steps) if steps else doing
            out.append({"id": j["id"], "kind": "video" if video else "image", "prompt": j.get("prompt", ""),
                        "words": words, "percent": round(100.0 * step / steps, 1) if steps else 0.0})  # fmt: skip
        return out

    def video_file(self, found: dict[str, Any]) -> Path | None:
        """A finished video's WebP: the hub's file on this computer (data/media)."""
        if found.get("kind") != "video" or found.get("status") != "done" or not found.get("file"):
            return None
        path = self.app.paths.media / found["file"]
        return path if path.is_file() else None

    # ---- for the director's films (50.9): a scene's clip is a video of the Studio's ----

    def video_models(self) -> list[dict[str, Any]]:
        return self._videos

    def latest(self) -> list[dict[str, Any]]:
        """The latest jobs, the newest first - the queue's among them (54.6: a film's improved videos)."""
        return self._recent

    def queued(self, job: dict[str, Any]) -> None:
        """A job the hub took from elsewhere - an improved video (54.6) - among the latest: the queue shows it."""
        self._keep(job)
        self.changed.emit()
        self.jobsChanged.emit()

    def step_of(self, job_id: str) -> tuple[int, int]:
        """A job's step out of its steps; (0, 0) - none said yet."""
        return self._progress.get(job_id, (0, 0))

    def waits_of(self, job_id: str) -> str:
        """(«Доделки» П11) What a job waits for, as its progress says: "chat" - a local chat's answer to end; ""."""
        return self._waits.get(job_id, "")

    @property
    def on_chip(self) -> bool:
        """(64.8) A Mac's chip, as the hub's status says: every Studio's and «Режиссёр»'s - a film of four scenes of
        2 s at most there (film_view)."""
        return self._chip

    def clock_of(self, job_id: str) -> float | None:
        """The time a video has taken so far, its model giving no step."""
        return self._clock.get(job_id)

    def video_times(self, model: str, limit: int = 3) -> list[tuple[float, int]]:
        """The latest videos filmed here by this model, each (how long it took, its frames): what its frame costs on
        this computer. (64.5) Another model's say nothing of it: one films ten times faster than another. (64.8) Nor do
        its own from before it got the small decoder (`since`)."""
        since = next((m.get("since") or "" for m in self._videos if m["model_id"] == model), "")
        done = [j for j in self._recent if j.get("kind") == "video" and j["status"] == "done"
                and j.get("model_id") == model and j.get("seconds") and j.get("frames")
                and (j.get("created_at") or "") >= since]  # fmt: skip
        return [(float(j["seconds"]), int(j["frames"])) for j in done[:limit]]

    def _picture(self, blob: str) -> bytes:
        client = self.app.client
        return client.visual_picture(blob) if client is not None else b""

    def _took(self, job: dict[str, Any]) -> bool:
        """A job as the hub has it now - from its event, from the answer of «Стоп», of a new job, of one asked for:
        among the latest and, on a canvas, there (the Studio's audit, А2: only the events were taken, and a job the
        hub's restart failed with no event stayed «рисую…» for ever). False, and nothing taken: it is older than what
        is known of it (`updated_at`) - an answer that came after the event of a later change."""
        job_id = job.get("id")
        if not job_id:
            return False
        holders = [v for v in self.views() if v._job.get("id") == job_id]
        known = next((j for j in self._recent if j["id"] == job_id), None)
        if known is None and holders:
            known = holders[0]._job
        if known is not None and job.get("updated_at", "") < known.get("updated_at", ""):
            return False
        self._keep(job)
        if job.get("status") not in ("queued", "running"):
            self._ended(job_id)
        elif job.get("waits"):  # («доделки», after П11) one asked for alone says its wait too
            self._waits[job_id] = str(job["waits"])
        for view in holders:
            view._job = job
        if job.get("status") == "done" and job.get("kind") != "video":
            self._fetch(job_id)
        return True

    def _ended(self, job_id: str) -> None:
        """A job that goes on no more: its step, its time, its wait and its preview are no one's."""
        self._progress.pop(job_id, None)
        self._clock.pop(job_id, None)
        self._waits.pop(job_id, None)
        self.provider.previews.pop(job_id, None)

    # ================= model's own settings («Стабилизация», portion 5) =================

    def save_own(self, model: dict[str, Any], own: dict[str, Any]) -> None:
        """A model's own settings to the hub; shown at once - and, not taken, the hub's again. A model is every
        Studio's (66.8): each shows them."""
        before, model["own"] = model.get("own") or {}, own
        self.changed.emit()
        model_id = model["model_id"]

        def saved(result: dict[str, Any]) -> None:
            model["own"] = result.get("own") or {}
            self.changed.emit()

        def failed(error: Exception) -> None:
            model["own"] = before
            self.app.show_error(tr("Настройки модели не сохранены: {error}", error=error))
            self.changed.emit()

        values = {k: own.get(k) for k in TUNING} | {"negative": own.get("negative") or ""} if own else None
        self.app._call(lambda: self.app.client.visual_own(model_id, values), saved, failed)

    # ================= loading =================

    def load(self) -> None:
        if self.app.client is None:
            return
        self._unplayable.clear()  # the Studio opened again: an MP4 not made is asked for again (ffmpeg not fetched)

        def models(data: dict[str, Any]) -> None:
            self._models, self._default, self._loaded = data.get("models", []), data.get("default", ""), True
            self._videos, self._load_error = data.get("videos") or [], ""
            for view in self.views():  # each form's mode, model and way of filming as there are models for them now
                view._models_came()
            self.changed.emit()
            self.videoModelsChanged.emit()

        def jobs(data: dict[str, Any]) -> None:
            self._list_error = ""
            self._listed(data.get("jobs") or [])
            self.changed.emit()
            self.jobsChanged.emit()

        def no_jobs(error: Exception) -> None:
            self._listing -= 1
            if not self._listing:
                self._heard = {}
            self._list_error = str(error)
            self.changed.emit()

        def no_models(error: Exception) -> None:
            self._load_error = str(error)
            self.changed.emit()

        self.app._call(lambda: self.app.client.visual_models(), models, no_models)
        self._listing += 1
        self.app._call(lambda: self.app.client.visual_jobs(RECENT), jobs, no_jobs)

    def _listed(self, jobs: list[dict[str, Any]]) -> None:
        """The hub's latest jobs, read: the list of the latest - and the jobs on the canvases as the hub has them now
        (the Studio's audit, А2: the canvas was left as it was, «рисую…» for ever after the hub restarted -
        `Visual.start` fails the jobs in the base with no event). What came while the list was on its way stays: a
        job begun or deleted meanwhile, a later state of one (`updated_at`)."""
        self._listing -= 1
        heard = self._heard
        if not self._listing:
            self._heard = {}
        known = {j["id"]: j for j in self._recent}
        listed = [j for j in jobs if heard.get(j["id"], j) is not None]  # not one deleted meanwhile
        fresh = [j for i, j in heard.items() if j is not None and i not in {j["id"] for j in listed}]
        latest = []
        for j in [*fresh, *listed][:RECENT]:
            before = known.get(j["id"])
            older = before is not None and j.get("updated_at", "") < before.get("updated_at", "")
            latest.append(before if older else j)
        self._recent = latest
        for j in latest:
            if j["status"] not in ("queued", "running"):
                self._ended(j["id"])
            elif j.get("waits"):  # («доделки», after П11) the hub's list says the wait too: a window opened meanwhile
                self._waits[j["id"]] = str(j["waits"])
            if j["status"] == "done" and j.get("kind") != "video":  # a video plays from its file (29.8б)
                self._fetch(j["id"])
        for view in self.views():
            shown = view._job.get("id")
            now = next((j for j in latest if j["id"] == shown), None)
            if now is not None and now is not view._job:
                view._job = now
            elif shown and now is None and view.busy:  # not among the latest any more: what became of it
                self._ask_job(shown)

    def _ask_job(self, job_id: str) -> None:
        """One job asked of the hub - one on a canvas, thought to be going on, that the list did not have; a job the
        hub does not know is forgotten."""

        def got(result: dict[str, Any]) -> None:
            if self._took((result or {}).get("job") or {}):
                self.changed.emit()
                self.jobsChanged.emit()

        def failed(error: Exception) -> None:
            if getattr(error, "status", None) == 404:
                self._forget(job_id)

        self.app._call(lambda: self.app.client.visual_job(job_id), got, failed)

    def _fetch(self, job_id: str) -> None:
        if job_id in self.provider.pictures or job_id in self._fetching or job_id in self._gone:
            return
        self._fetching.add(job_id)

        def keep(data: bytes) -> None:
            self._fetching.discard(job_id)
            if job_id in self._wanted():  # not one that left the latest meanwhile
                self.provider.pictures[job_id] = data
                self.changed.emit()

        def failed(error: Exception) -> None:
            self._fetching.discard(job_id)
            if getattr(error, "status", None) == 404 and job_id in self._wanted():  # no such file: not a lost link
                self._gone.add(job_id)

        self.app._call(lambda: self.app.client.visual_file(job_id), keep, failed)

    def _keep(self, job: dict[str, Any]) -> None:
        """A job among the latest: a new one first, a known one where it was (48.7в: the queue keeps its order)."""
        if not job.get("id"):
            return
        if self._listing:  # the list is being read: this is newer than what the hub read for it
            self._heard[job["id"]] = job
        at = next((i for i, j in enumerate(self._recent) if j["id"] == job["id"]), None)
        if at is None:
            self._recent = [job, *self._recent][:RECENT]
        else:
            self._recent[at] = job

    def png_of(self, url: str, then: Callable[[bytes, str], None],
               lastly: Callable[[], None] | None = None) -> None:  # fmt: skip
        """A picture file - any Qt reads - made a PNG no larger than SAMPLE on a pool thread (the Studio's audit,
        Б12: read, encoded and turned into base64 on the window's thread, whole - a phone's photo held the window,
        and its PNG was more than the hub takes); then `then(the PNG, its base64)` on the window's. Said when it does
        not open. No hub is asked: it goes with no hub too. `lastly` (63.5) - once the file is not needed any more,
        made a PNG or not: a file fetched by a link is taken away."""
        path = QUrl(url).toLocalFile() if url.startswith("file:") else url

        def done(made: tuple[bytes, str] | None) -> None:
            if made is None:
                self.app.show_error(tr("Не открыть картинку: {path}", path=path))
            else:
                then(*made)
            if lastly is not None:
                lastly()

        def failed(_error: Exception) -> None:
            self.app.show_error(tr("Не открыть картинку: {path}", path=path))
            if lastly is not None:
                lastly()

        self.app.bg.run(lambda: sample_png(path), done, failed)

    # ================= a job stopped, hidden, forgotten =================

    def cancel(self, job_id: str) -> None:
        """✕ of a job in the queue (48.7в)."""
        if any(j["id"] == job_id and j["status"] in ("queued", "running") for j in self._recent):
            self._cancel(job_id)

    def _cancel(self, job_id: str) -> None:
        """«Стоп» / ✕ to the hub. Its answer is the job as it is now - one waiting «остановлено» at once, one the
        hub's restart failed «не вышло» - and is taken (the Studio's audit, А2: it was dropped, and so was any
        error); what the hub refuses is said; a job it does not know any more is forgotten."""

        def stopped(result: dict[str, Any]) -> None:
            if self._took((result or {}).get("job") or {}):
                self.changed.emit()
                self.jobsChanged.emit()

        def failed(error: Exception) -> None:
            self.app.show_error(tr("Не остановить: {error}", error=error))
            if getattr(error, "status", None) == 404:
                self._forget(job_id)

        self.app._call(lambda: self.app.client.visual_cancel(job_id), stopped, failed)

    def hide(self, job_ids: set[str]) -> None:
        """(63.1и; DirectorIssues, problem 38) A film's own clips - a scene's takes beside the one it has, a clip
        with its lips made - are no videos of the Studio's list: out of the latest, as the hub's list leaves
        them out. Their files and what the window keeps of them stay: «Режиссёр» shows and plays them."""
        if not any(j["id"] in job_ids for j in self._recent):
            return
        self._recent = [j for j in self._recent if j["id"] not in job_ids]
        for view in self.views():
            if view._job.get("id") in job_ids:
                view._show({})
        self.changed.emit()
        self.jobsChanged.emit()

    def _forget(self, job_id: str) -> None:
        """A job deleted (2026-11-25: here, or `visual.deleted` from the hub): out of the latest, the canvases and
        what the window kept of it - and, a sample of «По картинке», no sample any more (the Studio's audit, Б15: it
        stayed, and «Нарисовать» was refused «нет такой картинки»)."""
        if self._listing and job_id:  # the list is being read: its answer may still have it
            self._heard[job_id] = None
        self._recent = [j for j in self._recent if j["id"] != job_id]
        self.provider.pictures.pop(job_id, None)
        self._ended(job_id)
        self._making.discard(job_id)
        self._unplayable.pop(job_id, None)
        for view in self.views():
            if view._source.get("from_job") == job_id:
                view._source = {}
            if view._job.get("id") == job_id:
                view._show({})
        self.changed.emit()
        self.jobsChanged.emit()

    # ================= a chat's pictures =================

    def save_chat_picture(self, blob: str, url: str) -> None:
        """(«Стабилизация» portion 7) «Сохранить как…» of a chat's picture opened large in the chat: a PNG where the
        person said - as the hub keeps it, or (a cloud model's JPEG or WebP) made PNG."""
        path = QUrl(url).toLocalFile() if url.startswith("file:") else url
        if not re.fullmatch(r"[0-9a-f]{64}", blob) or not path:
            return
        if not path.lower().endswith(".png"):
            path += ".png"

        def keep(data: bytes) -> None:
            def write() -> None:  # off the window's thread (step О5 в), as the Studio's other saves (Б12)
                if data.startswith(b"\x89PNG"):
                    Path(path).write_bytes(data)
                    return
                image = QImage()
                if not image.loadFromData(data) or not image.save(path, "PNG"):
                    raise OSError(tr("картинку не прочесть"))

            self.app.save_copy(write, path)

        def failed(error: Exception) -> None:
            self.app.show_error(tr("Не сохранить: {error}", error=error))

        if data := self.provider.blob(blob):  # shown in the chat: already here
            keep(data)
        else:
            self.app._call(lambda: self._picture(blob), keep, failed)

    def open_folder(self) -> None:
        """The folder the hub keeps its pictures in (data/media)."""
        folder = self.app.paths.media
        os.makedirs(folder, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    # ================= the hub's events =================

    def on_event(self, kind: str, payload: dict[str, Any]) -> None:
        if kind == "visual.deleted":  # (2026-11-25) here or in another window
            self._forget(str(payload.get("id") or ""))
            return
        if kind == "visual.progress":  # what shows progress alone is read again (Д9.1: `stepped`, not `changed`)
            job_id = str(payload.get("id") or "")
            self._progress[job_id] = (int(payload.get("step") or 0), int(payload.get("steps") or 0))  # the queue's
            # («доделки» П11) what it waits for: said while it waits, nothing with its next progress
            self._waits[job_id] = str(payload.get("waits") or "")
            if payload.get("seconds") is not None:
                self._clock[job_id] = float(payload["seconds"])
            if any(v._job.get("id") == job_id for v in self.views()):  # on a canvas: its picture as it is drawn
                try:
                    preview = base64.b64decode(payload.get("preview") or "")
                except ValueError:  # binascii.Error is one
                    preview = b""
                if preview:
                    self.provider.previews[job_id], self._preview = preview, self._preview + 1
            self.stepped.emit()
            return
        if self._took(payload.get("job") or {}):
            self.changed.emit()
            self.jobsChanged.emit()


class VisualView(QObject):
    """(66.8) A place's Studio: its form - the description, picture or video, the shape, the model, the sample - and
    its canvas, the job on it, with the queue's strip and «Последние» as its area shows them. Two areas of the Studio
    side by side, each its own; what the Studios share (`VisualJobs`) is read through here too, by the names one view
    had. «Режиссёр», «Аудио» and a job on a canvas are shown in one area at a time: chosen where another area shows it,
    that area is the active one; held by a place whose area shows something else now, it is let go there."""

    changed = Signal()
    # (Design.md, Д9.1) What shows a job's progress - its words, its percent, the preview, the queue - has its own
    # notify: a step re-reads those alone (with `changed` each step of a picture, twice a second, re-read the whole
    # Studio - its form, its lists, its model menu - and «Режиссёр» with it). They read the job's state too: every
    # `changed` rings this as well
    progressChanged = Signal()

    def __init__(self, app: Controller, pane: ChatPane):
        super().__init__(pane)
        self.app = app
        self.pane = pane  # the place whose area shows it (66.8)
        self.jobs = app.visual_jobs
        self._prompt = ""
        self._shape = "square"
        self._quality = "fast"
        self._job: dict[str, Any] = {}  # the job on the canvas
        self._source: dict[str, str] = {}  # «По картинке»: {from_job | from_blob | from_png: value, shown: url}
        self._coming: dict[str, str] = {}  # (63.5) «Картинка по ссылке…»: the sample being fetched - {key, text}
        self._strength = "some"
        self._mode = "picture"  # or video (29.8б), or audio (portion 5)
        self._length = "2"
        self._sound = True  # «Со звуком» (52.5): a model that films it films with it unless switched off
        self._sound_words = ""  # «Звук»: what is heard
        self._model = ""  # the model chosen in the Studio (48.7б): "" - «Авто», as «Быстрее ↔ Качественнее» says
        self._video_mode = "text"  # by words, by a picture, by two frames (48.7б)
        self._last: dict[str, str] = {}  # a video's last frame: {last_job | last_blob | last_png: value, shown: url}
        self._gallery = "all"  # the gallery: all, pictures or videos (48.7в)
        self._kind = "manual"  # (50.9) «Вручную» or «Режиссёр» - (66.8) shown in one area at a time
        # (the Studio's audit, Б19) the queue's strip and «Последние», row by row: a list given to its view anew with
        # every change - each step of a picture - took the view back to its start and read every thumbnail again
        self.queue_rows = RowModel(self, QUEUE_ROLES)
        self.recent_rows = RowModel(self, RECENT_ROLES)
        self.jobs.changed.connect(self.changed)
        self.jobs.stepped.connect(self.progressChanged)
        self.changed.connect(self._follow)
        self.changed.connect(self.progressChanged)
        self.progressChanged.connect(self._follow_queue)
        if self.jobs._loaded:  # a place opened after the models came: a mode there is a model for
            self._models_came()
        self._fit_length()
        self._follow()
        self._follow_queue()

    # what every Studio shares, read here by the names one view had
    provider = property(lambda self: self.jobs.provider)
    _models = property(lambda self: self.jobs._models)
    _videos = property(lambda self: self.jobs._videos)
    _default = property(lambda self: self.jobs._default)
    _recent = property(lambda self: self.jobs._recent)
    _chip = property(lambda self: self.jobs._chip)
    _clock = property(lambda self: self.jobs._clock)
    _waits = property(lambda self: self.jobs._waits)
    _gone = property(lambda self: self.jobs._gone)

    @property
    def _step(self) -> tuple[int, int]:
        """The step of the job on the canvas out of its steps, while it goes on; (0, 0) - none said, or it ended."""
        if self._job.get("status") not in ("queued", "running"):
            return (0, 0)
        return self.jobs.step_of(self._job.get("id", ""))

    def _follow_queue(self) -> None:
        """The queue's strip row by row as the jobs going on are now - at each change, and at each step of a job
        (Д9.1). It shows the jobs besides the one on the canvas (Design.md, Д10.9): that one is the canvas's own - its
        orb or its picture, its line, the form's «Стоп»."""
        others = [q for q in self.queue if not q["shown"]]
        self.queue_rows.arrange([{"key": q["id"], **{k: q[k] for k in QUEUE_ROLES[1:]}} for q in others])

    def _follow(self) -> None:
        """After every change but a job's step: «Последние» row by row as the list is now, and of the pictures kept -
        those shown alone (`VisualJobs.prune`): another job on its canvas, its sample cleared, let what it held go."""
        self.recent_rows.arrange([{"key": r["id"], **{k: r[k] for k in RECENT_ROLES[1:]}} for r in self.recent])
        self.jobs.prune()

    # ---- (66.8) shown in one area at a time: «Режиссёр», «Аудио», a job on a canvas ----

    def _here(self) -> bool:
        """Its area shows the Studio now - in the main window, where the Studio is."""
        return self.pane._kind == "studio" and self.pane in self.app.main.places

    def _holds(self, what: str) -> bool:
        """`what` - "director", "audio" or a job's id - is this place's, shown by its area or not."""
        if what == DIRECTOR:
            return self._kind == DIRECTOR
        if what == "audio":
            return self._mode == "audio"
        return bool(what) and self._job.get("id") == what

    def _shows(self, what: str) -> bool:
        """Its area shows `what` now: the Studio, and in it «Режиссёр», or «Аудио» by hand, or the job on the canvas."""
        if not self._holds(what) or not self._here():
            return False
        if what == DIRECTOR:
            return self.kind == DIRECTOR
        return self.kind != DIRECTOR and (what == "audio" or self._mode != "audio")

    def _shown_in(self, what: str) -> VisualView | None:
        """Another area of the window that shows `what` now: it is the active one, not this one that shows it too."""
        return next((v for v in self.jobs.views() if v is not self and v._shows(what)), None)

    def _claim(self, what: str) -> None:
        """`what` is this place's now: the places that held it unseen let it go."""
        for view in self.jobs.views():
            if view is not self and view._holds(what):
                view._let_go(what)

    def _let_go(self, what: str) -> None:
        if what == DIRECTOR:
            self._kind = "manual"
        elif what == "audio":
            kinds = self._kinds()
            self._mode, self._model = (kinds[0] if kinds else "picture"), ""
            self._fit_video_mode()
        else:
            self._show({})
        self.changed.emit()
        if what == DIRECTOR:
            self.app.film_view.changed.emit()

    def close(self) -> None:
        """(66.8) Its place is closed: a sample being fetched by its link is not waited for - the hub forgets it."""
        if key := self._coming.get("key"):
            self._coming = {}
            self.app.links.drop(key)

    def _models_came(self) -> None:
        """The models read: no video model - pictures; (48.8) no picture model - videos; a model gone (removed) -
        «Авто» again (48.7б); the way of filming as the model films."""
        kinds = self._kinds()
        if self._mode not in [*kinds, "audio"]:
            self._mode = kinds[0] if kinds else "picture"
        if not self._chosen():
            self._model = ""
        self._fit_video_mode()

    def _fit_length(self) -> None:
        if self._chip and float(self._length) > CHIP_S:  # a Mac's chip (M3.1)
            self._length = f"{CHIP_S:g}"

    # ================= for QML =================

    @Property(QObject, constant=True)
    def queueRows(self) -> RowModel:
        return self.queue_rows

    @Property(QObject, constant=True)
    def recentRows(self) -> RowModel:
        return self.recent_rows

    @Property(str, notify=changed)
    def kind(self) -> str:
        """(50.9) «Вручную» or «Режиссёр» - a film is filmed by a video model: without one there is nothing else."""
        return self._kind if self._videos else "manual"

    @Slot(str)
    def setKind(self, kind: str) -> None:
        """«Вручную | Режиссёр»: (66.8) «Режиссёр» is one - shown in another area, that area is the active one."""
        kind = DIRECTOR if kind == DIRECTOR else "manual"
        if kind == DIRECTOR and self._kind != DIRECTOR:
            there = self._shown_in(DIRECTOR)
            if there is not None:
                self.app.show_place(there.pane)
                return
            self._claim(DIRECTOR)
        self._kind = kind
        self.changed.emit()
        self.app.film_view.changed.emit()  # «Режиссёр» shown: its view asks for the films (`load`)

    @Property(str, notify=changed)
    def prompt(self) -> str:
        return self._prompt

    @Property(list, notify=changed)
    def shapes(self) -> list:
        return [{"id": k, "name": tr(n)} for k, n in SHAPE_NAMES]

    @Property(str, notify=changed)
    def shape(self) -> str:
        return self._shape

    @Property(list, notify=changed)
    def qualities(self) -> list:
        return [{"id": k, "name": tr(n)} for k, n in QUALITY]

    @Property(str, notify=changed)
    def quality(self) -> str:
        return self._quality

    @Property(bool, notify=changed)
    def choice(self) -> bool:
        """«Быстрее ↔ Качественнее» only when there is something to choose between - a video: its family's size or
        its larger one; pictures: «Авто» among several (48.7б: a model chosen - nothing to choose)."""
        return self._mode == "video" or (not self._model and len(self._models) > 1)

    # ---- the Studio's choices (48.7б) ----

    def _kind_models(self) -> list[dict[str, Any]]:
        return self._videos if self._mode == "video" else self._models

    def _chosen(self) -> dict[str, Any] | None:
        """The model chosen by name, of this mode's kind; None - «Авто»."""
        return next((m for m in self._kind_models() if self._model and m["model_id"] == self._model), None)

    def _hd(self) -> bool:
        """A video's «Качественнее» - the family's larger size; not on a Mac's chip (M3.1: hours)."""
        return self._quality == "quality" and not self._chip

    def _video_model(self) -> dict[str, Any] | None:
        """The video's model: the one chosen, or (Авто) the first that films as asked."""
        chosen = self._chosen()
        if chosen is not None:
            return chosen
        return next((m for m in self._videos if self._video_mode in (m.get("modes") or ["text"])),
                    self._videos[0] if self._videos else None)  # fmt: skip

    @Property(list, notify=changed)
    def modelChoices(self) -> list:
        """The models of the mode: «Авто» first, then each installed."""
        auto = tr("как скажет «Быстрее ↔ Качественнее»") if self._mode != "video" else tr("первая, что так снимает")
        return [{"id": "", "name": tr("Авто"), "note": auto, "selected": not self._chosen()},
                *({"id": m["model_id"], "name": m["name"], "selected": m["model_id"] == self._model,
                   "note": " · ".join(tr(whole) for k, _n, whole in VIDEO_MODES if k in (m.get("modes") or ["text"]))
                   if self._mode == "video" else ""} for m in self._kind_models())]  # fmt: skip

    @Property(str, notify=changed)
    def modelName(self) -> str:
        chosen = self._chosen()
        return chosen["name"] if chosen else tr("Авто")

    @Property(list, notify=changed)
    def videoModes(self) -> list:
        """How a video may be made: as the chosen model films - «Авто»: as one of them does."""
        chosen = self._chosen() if self._mode == "video" else None
        allowed = {k for m in ([chosen] if chosen else self._videos) for k in (m.get("modes") or ["text"])}
        return [{"id": k, "name": tr(n)} for k, n, _whole in VIDEO_MODES if k in allowed]

    @Property(str, notify=changed)
    def videoMode(self) -> str:
        return self._video_mode

    @Property(bool, notify=changed)
    def hasLast(self) -> bool:
        return bool(self._last)

    @Property(str, notify=changed)
    def lastSource(self) -> str:
        return self._last.get("shown", "")

    def _kinds(self) -> list[str]:
        """What there is to make (48.8): pictures with a picture model, videos with a video model."""
        return self.jobs.kinds()

    @Property(list, notify=changed)
    def modes(self) -> list:
        """The switch's choices: pictures and videos, always («Стабилизация» 2026-11-27, «нет переключателя
        картинка/видео»: with one kind's models alone it was hidden, 48.8); a kind without a model says so, and a
        click on it offers one (`pickMode`)."""
        kinds = self._kinds()
        return [{"id": k, "name": tr(n), "tip": "" if k in kinds or k == "audio" else tr(NO_KIND[k])} for k, n in MODES]

    @Slot(str)
    def pickMode(self, mode: str) -> None:
        """The switch clicked: a kind there is a model for - made so; one without - «Установки» with its models."""
        kinds = self._kinds()
        if mode in dict(MODES) and mode != "audio" and kinds and mode not in kinds:
            self.app.install_view.offer("video" if mode == "video" else "image")
            return
        self.setMode(mode)

    @Property(str, notify=changed)
    def mode(self) -> str:
        return self._mode

    @Property(bool, notify=changed)
    def hasVideo(self) -> bool:
        return bool(self._videos)

    @Property(list, notify=changed)
    def lengths(self) -> list:
        return [{"id": k, "name": tr(n)} for k, n in LENGTHS if not self._chip or float(k) <= CHIP_S]

    @Property(str, notify=changed)
    def length(self) -> str:
        return self._length

    @Property(bool, notify=changed)
    def canSound(self) -> bool:
        """Whether the video asked for can have sound (52.5): its model films it."""
        model = self._video_model() if self._mode == "video" else None
        return bool(model and model.get("sound"))

    @Property(bool, notify=changed)
    def sound(self) -> bool:
        return self._sound

    @Slot(bool)
    def setSound(self, on: bool) -> None:
        self._sound = bool(on)
        self.changed.emit()

    @Property(str, notify=changed)
    def soundWords(self) -> str:
        return self._sound_words

    @Slot(str)
    def setSoundWords(self, words: str) -> None:
        self._sound_words = words
        self.changed.emit()

    @Property(float, notify=changed)
    def volume(self) -> float:
        return self.jobs._volume

    @Property(bool, notify=changed)
    def muted(self) -> bool:
        return self.jobs._muted

    @Slot(float)
    def setVolume(self, volume: float) -> None:
        """The players' volume, 0 to 1 - every player's, the Studios', «Режиссёр»'s and the chats'."""
        self.jobs.setVolume(volume)

    @Slot(bool)
    def setMuted(self, muted: bool) -> None:
        self.jobs.setMuted(muted)

    def _video_file(self, found: dict[str, Any]) -> Path | None:
        return self.jobs.video_file(found)

    @Property(str, notify=changed)
    def videoFile(self) -> str:
        """The video shown (29.8б): the hub's WebP - «Сохранить как», the gallery's first frame, the player's still
        until its MP4 is made (48.12.8), and what it plays if none can be; of a clip with sound (52.5) - its
        poster."""
        path = self._video_file(self._job)
        return QUrl.fromLocalFile(str(still_of(path))).toString() if path is not None else ""

    @Property(bool, notify=changed)
    def videoLoud(self) -> bool:
        """Whether the video shown is saved as MP4 only: it has sound (52.5) - its own file is the engine's WebM -,
        or it is an improved one (54.5), an MP4 itself."""
        path = self._video_file(self._job)
        return path is not None and path.suffix in (LOUD, IMPROVED)

    @Property(str, notify=changed)
    def videoMp4(self) -> str:
        """What the player plays (48.12): the video's MP4 - Qt's FFmpeg goes to any frame of it, not of the WebP -
        made by the hub right after it is filmed (48.12.8), an older one's the first time it is shown, beside the
        WebP; "" until then; the WebP itself if none can be made."""
        path = self._video_file(self._job)
        if path is None:
            return ""
        job_id = self._job["id"]
        return self.jobs.playable(job_id, path.with_suffix(".mp4"), lambda: self.app.client.visual_mp4(job_id),
                                  QUrl.fromLocalFile(str(still_of(path))).toString())  # fmt: skip

    @Property(str, notify=changed)
    def videoNote(self) -> str:
        """Why the video shown does not seek yet: its MP4 being made, or not made."""
        return self.jobs.play_note(self._job.get("id", "")) if self._video_file(self._job) is not None else ""

    @Slot(str, result=str)
    def blobUrl(self, blob: str) -> str:
        """A video a chat holds (29.8б), as a file: the hub keeps it in data/blobs on this computer."""
        return self.jobs.blob_url(blob)

    @Slot(str)
    def showVideo(self, blob: str) -> None:
        """A chat's video card shown (48.12): its MP4 is wanted - `chatVideos` has it once the hub has made it."""
        self.jobs.show_video(blob)

    @Property("QVariantMap", notify=changed)
    def chatVideos(self) -> dict:
        return self.jobs.chat_videos()

    @Property(bool, notify=changed)
    def hasSource(self) -> bool:
        return bool(self._source)

    @Property(str, notify=changed)
    def sourceSource(self) -> str:
        return self._source.get("shown", "")

    @Property(list, notify=changed)
    def strengths(self) -> list:
        return [{"id": k, "name": tr(n)} for k, n, _v in STRENGTHS]

    @Property(str, notify=changed)
    def strength(self) -> str:
        return self._strength

    @Property(bool, notify=changed)
    def loaded(self) -> bool:
        return self.jobs._loaded

    @Property(str, notify=changed)
    def loadError(self) -> str:
        """Why the Studio is not loaded, in words - the hub did not give its models (the Studio's audit, А1: the
        screen stayed empty with no word); "" - loaded, or not asked yet."""
        error = self.jobs._load_error
        return tr("Студия не загрузилась: {error}", error=error) if error else ""

    @Property(str, notify=changed)
    def listError(self) -> str:
        """(step О6) Why «Последние» and the queue are empty, in words - the hub did not give its jobs; "" - they
        came, or not asked yet."""
        error = self.jobs._list_error
        return tr("Последние не загрузились: {error}", error=error) if error else ""

    @Property(bool, notify=changed)
    def hasModels(self) -> bool:
        """A model to make anything with - a picture's or (48.8: video models alone) a video's."""
        return bool(self._models or self._videos)

    @Property(str, notify=changed)
    def modelText(self) -> str:
        if self._mode == "video":
            model = self._video_model()
            if model is None:
                return ""
            if self._video_mode != "text":  # by a picture (48.7б): the picture's shape - the hub sizes it
                how = tr("по двум кадрам") if self._video_mode == "frames" else tr("по картинке")
                text = tr("{name} · {how} · {seconds} с", name=model["name"], how=how, seconds=self._length)
            else:
                width, height = video_size(self._shape, self._hd(),
                                           clip_of(model.get("clip")))  # the family's own (48.3)  # fmt: skip
                text = tr("{name} · {width} × {height} · {seconds} с", name=model["name"], width=width,
                          height=height, seconds=self._length)  # fmt: skip
            if not self._chip:
                return text
            # a Mac's chip (M3.1): how long, before it is filmed - (64.8) by what turns its frames
            return tr("{text} — графика чипа снимает его около получаса", text=text) if model.get("vae_cpu") else tr(
                "{text} — графика чипа снимает его минуты", text=text)  # fmt: skip
        model, width, height, why = self._plan()
        if model is None:
            return why
        if self._source:
            return tr("{name} · по картинке", name=model["name"])
        text = tr("{name} · {width} × {height}", name=model["name"], width=width, height=height)
        return tr("{text} — {why}", text=text, why=why) if why else text

    @Property(bool, notify=changed)
    def busy(self) -> bool:
        return self._job.get("status") in ("queued", "running")

    @Property(str, notify=progressChanged)
    def statusText(self) -> str:
        status, how = self._job.get("status", ""), self._how()
        waits = self._waits.get(self._job.get("id", ""), "")
        if not status:
            return ""
        if status == "running" and self._job.get("enhance"):  # a video being improved (54.6)
            return improving(self._step, waits)
        if status == "running" and waits == "chat":  # (О4) a picture or a video waits for a local chat's answer
            return tr("{text} — {how}", text=tr(WAITS_CHAT), how=how) if how else tr(WAITS_CHAT)
        if status == "running" and self._job.get("kind") == "video":  # its step, or its time (48's review)
            return filming(self._step, self._clock.get(self._job.get("id", ""))) or tr("снимаю видео…")
        if status == "running" and self._step[1]:
            text = tr("рисую: шаг {step} из {steps}", step=self._step[0], steps=self._step[1])
            return tr("{text} — {how}", text=text, how=how) if how else text
        if status == "running" and how:
            return tr("не вышло — пробую {how}", how=how)
        if status == "done":
            text = tr("готово за {time}", time=seconds_text(self._job.get("seconds")))
            how = how or improvement(self._job.get("enhance"))  # (54.6) what was done to it
            return tr("{text} — {how}", text=text, how=how) if how else text
        if status == "failed":  # the engine's refusal plainly (DirectorIssues 193в): «llama-swap не ответил (…)»
            return tr("не вышло: {error}", error=plain(self._job.get("error", "")))
        return tr(STATUS[status]) if status in STATUS else status

    @Property(str, notify=progressChanged)
    def workWords(self) -> str:
        """The words under the orb while the job on the empty canvas goes (Design.md, Д10.9): its step - or its time
        - once known, said there and not in a line over the canvas as well; before that, what it is doing."""
        if not self.busy:
            return ""
        video, running = self.shownVideo, self._job.get("status") == "running"
        if video:
            going = filming(self._step, self._clock.get(self._job.get("id", ""))) if running else ""
        else:  # a picture's step, or the rung lower it went to after a try that did not come out
            going = self.statusText if running and (self._step[1] or self._how()) else ""
        if not going:
            return tr("Снимаю видео — это минута или больше…") if video else tr("Загружаю модель…")
        if self.refining and self._step[1] and self.statusTone == "" and not self._job.get("enhance"):
            # (Д15.8) its last steps: the picture is there, its details are brought out - the card shows it so
            going = tr("довожу детали: шаг {step} из {steps}", step=self._step[0], steps=self._step[1])
        return going[:1].upper() + going[1:]

    @Property(bool, notify=progressChanged)
    def refining(self) -> bool:
        """(Design.md, Д15.8) The job on the canvas is in its last part: what there is of the picture is seen - its
        preview has come - or, with none to see (a video), it is past REFINING of its steps. The card of the work
        (WorkCard.qml) shows what there is under its dots, the dots fainter."""
        if self._job.get("status") != "running":
            return False
        return self._job.get("id", "") in self.provider.previews or self.percent >= REFINING

    @Property(str, notify=changed)
    def shownPrompt(self) -> str:
        """The description of the job on the canvas - not what stands in the form now, which may be the next one's."""
        return str(self._job.get("prompt") or "")

    @Property(int, notify=changed)
    def shownWidth(self) -> int:
        """The frame of the job on the canvas, in pixels; 0 - the hub has not said (a picture by a picture: the
        hub sizes it by the source's shape)."""
        return int(self._job.get("width") or 0)

    @Property(int, notify=changed)
    def shownHeight(self) -> int:
        return int(self._job.get("height") or 0)

    @Property(str, notify=progressChanged)
    def statusTone(self) -> str:
        """The status line's colour by the job's state (step О6: it was chosen by the words «не вышло», and their
        English differs): «error» - failed, or gone a rung lower after a try that did not come out; "" - else."""
        job = self._job
        status = job.get("status", "")
        lower = status == "running" and not job.get("enhance") and job.get("kind") != "video" and not self._step[1]
        lower = lower and not self._waits.get(job.get("id", ""))  # (О4) a rung lower that waits for a chat says that
        return "error" if status == "failed" or (lower and self._how()) else ""

    @Property(str, notify=changed)
    def failure(self) -> str:
        """Why the job on the canvas did not come out, for the canvas's middle - whole and wrapped there (the Studio's
        audit, Б19: the status line, one line, cut it); "" - it did not fail."""
        return self.statusText if self._job.get("status") == "failed" else ""

    @Property(float, notify=progressChanged)
    def percent(self) -> float:
        return round(100 * self._step[0] / self._step[1], 1) if self._step[1] else 0.0

    @Property(str, notify=progressChanged)
    def pictureSource(self) -> str:
        """What the big frame shows: the preview while it is drawn, then the picture."""
        job_id = self._job.get("id", "")
        if self._job.get("status") == "done" and job_id in self.provider.pictures:
            return f"image://pictures/job/{job_id}"
        if self.busy and job_id in self.provider.previews:  # this job's own (the Studio's audit, Б13; 66.8)
            return f"image://pictures/preview/{job_id}/{self.jobs._preview}"
        return ""

    @Property(bool, notify=changed)
    def done(self) -> bool:
        if self._job.get("kind") == "video":
            return self._video_file(self._job) is not None
        return self._job.get("status") == "done" and self._job.get("id", "") in self.provider.pictures

    @Property(bool, notify=changed)
    def failed(self) -> bool:
        """The picture or video on the canvas did not come out - the hub restarted meanwhile, the engine refused: it
        can be asked again («Повторить», the user's word at 48.10: there was no button under it at all). Not one being
        improved - «Улучшить ролик» has its own sheet; not one of the other kind than the canvas makes now."""
        job = self._job
        return job.get("status") == "failed" and not job.get("enhance") and (
            (job.get("kind") == "video") == (self._mode == "video"))  # fmt: skip

    @Slot()
    def retry(self) -> None:
        """«Повторить»: the job that did not come out, asked again - its description and its seed; the rest as the
        canvas has it (its model, the first frame, the shape)."""
        if not self.failed:
            return
        self._prompt = self._job.get("prompt") or self._prompt
        seed = self._job.get("seed")
        self._start(seed=int(seed) if isinstance(seed, int) else -1)

    @Property(list, notify=changed)
    def recent(self) -> list:
        """The gallery: the latest pictures and videos done - all, or one kind (48.7в); this canvas's job chosen."""
        out = []
        for j in self._recent:
            if j["status"] != "done" or self._gallery not in ("all", "video" if j.get("kind") == "video" else "image"):
                continue
            if (video := self._video_file(j)) is not None:  # its first frame (29.8б)
                out.append({"id": j["id"], "prompt": j["prompt"], "chosen": j["id"] == self._job.get("id"),
                            "source": QUrl.fromLocalFile(str(still_of(video))).toString(), "video": True})  # fmt: skip
            elif j["id"] in self.provider.pictures:
                out.append({"id": j["id"], "prompt": j["prompt"], "source": f"image://pictures/job/{j['id']}",
                            "chosen": j["id"] == self._job.get("id"), "video": False})  # fmt: skip
        return out

    @Property(bool, notify=changed)
    def shownVideo(self) -> bool:
        """Whether the job on the canvas is a video - not the mode chosen for the next one (48.7в)."""
        return self._job.get("kind") == "video"

    @Property(bool, notify=changed)
    def improvingShown(self) -> bool:
        """The video shown being improved (Design.md, Д10.5): a job of «Улучшить…» goes on it - the player dims, the
        glowing figure over it."""
        shown = self._job.get("id")
        going = (j for j in self._recent if j.get("status") in ("queued", "running"))
        return bool(shown) and any((j.get("enhance") or {}).get("job") == shown for j in going)

    @Property(list, notify=changed)
    def galleryFilters(self) -> list:
        return [{"id": k, "name": tr(n)} for k, n in GALLERY]

    @Property(str, notify=changed)
    def gallery(self) -> str:
        return self._gallery

    @Property(bool, notify=changed)
    def onChip(self) -> bool:
        """A Mac's chip (M3.1): a short small clip, and no other video family than Wan2.2-TI2V-5B."""
        return self._chip

    @Property(list, notify=progressChanged)
    def queue(self) -> list:
        """The jobs going on (48.7в) - the hub's queue, every Studio's: each how far it is, the one on this canvas
        marked (its strip shows the others); ✕ cancels it."""
        shown = self._job.get("id")
        return [{**q, "shown": q["id"] == shown} for q in self.jobs.queue]

    def _plan(self) -> tuple[dict[str, Any] | None, int, int, str]:
        """What the next picture is drawn with: the model (the one that comes out here in place of the chosen), its
        size in this shape (no more pixels than come out here), and why it is not the chosen one as it is. From a
        source (29.6б): a model of several steps; its size - the hub's, by the source's shape."""
        chosen = self._chosen()  # the Studio's (48.7б); none - «Авто»
        if self._source:
            followers = [m for m in self._models if int(m.get("steps") or 0) >= 2]
            model = chosen if chosen in followers else pick_model(followers, self._default, self._quality)
            if model is None:
                return None, 0, 0, tr("По картинке рисуют модели в несколько шагов: поставьте FLUX.2-klein или "
                                      "Z-Image-Turbo")  # fmt: skip
            return model, 0, 0, ""
        model = chosen or pick_model(self._models, self._default, self._quality)
        if model is None:
            return None, 0, 0, ""
        why, wanted = "", model.get("instead")
        base = next((m for m in self._models if wanted and m.get("cpu_id") == wanted), None)
        if base is not None:  # the card draws nothing here: its block on the processor (29.4в)
            width, height = fit(*size_for(self._shape, base["size"]), CPU_PIXELS)
            why = tr("рисует процессор: видеокарта здесь не вышла") if base is model else tr(
                "{model} здесь не выходит — рисует процессор", model=model["name"])  # fmt: skip
            return {**base, "model_id": wanted}, width, height, why
        instead = next((m for m in self._models if m["model_id"] == wanted), None)
        if instead is not None:
            why, model = tr("{model} здесь не выходит", model=model["name"]), instead
        width, height = size_for(self._shape, model["size"])
        fitted = fit(width, height, int(model.get("pixels") or 0))
        if fitted != (width, height) and not why:
            why = tr("крупнее здесь не выходит")
        return model, fitted[0], fitted[1], why

    def _how(self) -> str:
        """How the picture shown went a rung lower (29.4б): its model or size against its first try; "" if it did
        not."""
        tries = self._job.get("tries") or []
        if not tries:
            return ""
        model_id, first = self._job.get("model_id"), tries[0]
        base = next((m for m in self._models if model_id and m.get("cpu_id") == model_id), None)
        if base is not None and model_id != first.get("model_id"):  # its block on the processor (29.4в)
            if base["model_id"] == first.get("model_id"):
                return tr("процессором")
            return tr("моделью {name} на процессоре", name=base["name"])
        if model_id != first.get("model_id"):
            name = next((m["name"] for m in self._models if m["model_id"] == model_id), model_id)
            return tr("моделью {name}", name=name)
        width, height = self._job.get("width"), self._job.get("height")
        if (width, height) != (first.get("width"), first.get("height")):
            return tr("меньшим размером, {width} × {height}", width=width, height=height)
        return ""

    # ---- what the others read of it, and of every Studio (the director's films, «Улучшить», the capsule) ----

    def video_models(self) -> list[dict[str, Any]]:
        return self.jobs.video_models()

    def latest(self) -> list[dict[str, Any]]:
        return self.jobs.latest()

    def queued(self, job: dict[str, Any]) -> None:
        self.jobs.queued(job)

    def hide(self, job_ids: set[str]) -> None:
        self.jobs.hide(job_ids)

    def on_event(self, kind: str, payload: dict[str, Any]) -> None:
        self.jobs.on_event(kind, payload)

    def shown_job(self) -> dict[str, Any]:
        """The job on the canvas (54.6: «Улучшить…» improves it); {} - none."""
        return self._job

    def open_job(self, job_id: str) -> None:
        """A job of the Studio's on its canvas - from «Режиссёр» (54.6: a film's improved video): one of the latest,
        or asked of the hub. (66.8) On another area's canvas - that area is the active one. The canvas taken by a job
        going on: said (the Studio's audit, Б17)."""
        there = self._shown_in(job_id)
        if there is not None:
            self.app.show_place(there.pane)
            return
        if self.busy:
            self._say_busy()
            return
        found = next((j for j in self._recent if j["id"] == job_id), None)
        if found is not None:
            self.pick(job_id)
            return

        def got(result: dict[str, Any]) -> None:
            job = result.get("job") or {}
            if job.get("id") and not self.busy and self._shown_in(job["id"]) is None:
                self.jobs._keep(job)
                self._claim(job["id"])
                self._show(job)
                self._prompt = job.get("prompt", "")
                self.jobs.changed.emit()
                self.jobs.jobsChanged.emit()

        self.app._call(lambda: self.app.client.visual_job(job_id), got, lambda _e: None)

    def _say_busy(self) -> None:
        """Why a click that would put another job on the canvas opens nothing (the Studio's audit, Б17: it was
        silent, and the thumbnails look clickable)."""
        self.app.flash(tr("Сейчас идёт работа — откроется, когда она закончится или после «Стоп»"), ms=4000)

    def _show(self, job: dict[str, Any]) -> None:
        """Another job on the canvas, or {} - none. Its step and its preview are its own (the Studio's audit, Б13: the
        previous picture's preview stood under a new job, under a video for the whole filming; 66.8: by its id)."""
        self._job = job

    # ================= a model's own settings («Стабилизация», portion 5) =================

    def _tuned_model(self) -> dict[str, Any] | None:
        """The model whose own settings the Studio shows: the video's, or the one the picture is drawn with - its
        block on the processor is its model's."""
        if self._mode == "audio":
            return None
        if self._mode == "video":
            return self._video_model()
        model = self._plan()[0]
        if model is None:
            return None
        return next((m for m in self._models if m["model_id"] == model["model_id"]
                     or (m.get("cpu_id") and m["cpu_id"] == model["model_id"])), None)  # fmt: skip

    @Property("QVariantMap", notify=changed)
    def tuning(self) -> dict:
        """«Настройки модели»: its own steps, guidance («сила подсказки»), negative and seed as text - "" for those
        not set; beside them what it was installed with; `own` - whether any is set («Как было» then). (63.4в)
        `madeFor` - the values it is made for, in words; `far` - which of the person's own are far from them."""
        model = self._tuned_model()
        if model is None:
            return {}
        own = model.get("own") or {}
        return {"model": model["model_id"], "name": model["name"], "own": bool(own),
                "steps": str(own.get("steps") or ""), "cfg": f"{own['cfg']:g}" if own.get("cfg") is not None else "",
                "negative": str(own.get("negative") or ""),
                "seed": str(own["seed"]) if own.get("seed") is not None else "",
                "stepsHint": str(model.get("steps") or ""),
                "cfgHint": f"{float(model.get('cfg') or 1.0):g}",
                "madeFor": made_for(model), "far": far_from(model, own)}  # fmt: skip

    @Slot(str, str)
    def setTuning(self, key: str, text: str) -> None:
        """One of the model's own settings, as typed: "" - as it was installed (the seed: a new one each time); one
        that will not do - said, and the one kept shown again."""
        model = self._tuned_model()
        if model is None or key not in TUNING:
            return
        own, text = dict(model.get("own") or {}), text.strip()
        try:
            value = _tuning_value(key, text) if text else None
        except ValueError as exc:
            self.app.flash(str(exc), error=True, ms=4000)
            self.changed.emit()
            return
        if value is None:
            own.pop(key, None)
        else:
            own[key] = value
        if own != (model.get("own") or {}):
            self.jobs.save_own(model, own)

    @Slot()
    def resetTuning(self) -> None:
        """«Как было»: the model as it was installed."""
        model = self._tuned_model()
        if model is not None and model.get("own"):
            self.jobs.save_own(model, {})

    # ================= loading =================

    @Slot(str)
    def open(self, prompt: str) -> None:
        """The sheet opened - from the chip, with what was typed in the chat's input: a picture by hand, whatever the
        Studio was left on (`_by_hand`)."""
        if prompt.strip():
            self._prompt = prompt.strip()
        self._by_hand()
        self.load()

    def _by_hand(self) -> None:
        """«Нарисовать» from a chat - the chip of its input, «Нарисовать по ней» of its picture - is a picture made by
        hand (the Studio's audit, Б16: the Studio opened as it was left - «Аудио» hid the description, «Режиссёр»
        stood in place of the canvas, «Видео» took the chat's picture for a first frame). Video models alone: a
        video, as `setMode` falls back."""
        self.setKind("manual")
        self.setMode("picture")

    @Slot()
    def load(self) -> None:
        """The models and the latest jobs, every Studio's."""
        self.jobs.load()

    # ================= drawing =================

    @Slot(str)
    def setPrompt(self, prompt: str) -> None:
        self._prompt = prompt
        self.changed.emit()

    @Slot(str)
    def setShape(self, shape: str) -> None:
        self._shape = shape if shape in SHAPES else "square"
        self.changed.emit()

    @Slot(str)
    def setQuality(self, quality: str) -> None:
        self._quality = quality if quality in _TIER else "fast"
        self.changed.emit()

    @Slot(str)
    def setMode(self, mode: str) -> None:
        kinds = self._kinds()
        # 48.8: videos alone - a video; (portion 5) «Аудио» needs no picture or video model
        wanted = mode if mode in kinds or mode == "audio" else (kinds[0] if kinds else "picture")
        if wanted == "audio" and self._mode != "audio":  # (66.8) «Аудио» is one: where another area shows it
            there = self._shown_in("audio")
            if there is not None:
                self.app.show_place(there.pane)
                return
            self._claim("audio")
        if wanted != self._mode:  # a picture model is no video model: «Авто» again (48.7б)
            self._model = ""
        self._mode = wanted
        self._fit_video_mode()
        self.changed.emit()

    @Slot(str)
    def setModel(self, model_id: str) -> None:
        """The Studio's model (48.7б): one installed of this mode's kind, or "" - «Авто»."""
        self._model = model_id if any(m["model_id"] == model_id for m in self._kind_models()) else ""
        self._fit_video_mode()
        self.changed.emit()

    @Slot(str)
    def setVideoMode(self, mode: str) -> None:
        """By words, by a picture, by two frames (48.7б) - as the model films."""
        if mode in {m["id"] for m in self.videoModes}:
            self._video_mode = mode
        if self._video_mode != "frames":
            self._last = {}
        self.changed.emit()

    def _fit_video_mode(self) -> None:
        """A video model that does not film as chosen: its first way, and no last frame unless by two frames."""
        allowed = [m["id"] for m in self.videoModes]
        if allowed and self._video_mode not in allowed:  # the nearest it films: two frames - by the first one
            near = {"frames": ("picture", "text"), "picture": ("frames", "text"), "text": ("picture", "frames")}
            self._video_mode = next((m for m in near[self._video_mode] if m in allowed), allowed[0])
        if self._video_mode != "frames":
            self._last = {}

    @Slot(str)
    def setLength(self, length: str) -> None:
        self._length = length if length in {k for k, _n in LENGTHS} else "2"
        self._fit_length()
        self.changed.emit()

    @Slot()
    def draw(self) -> None:
        """«Нарисовать» / «Снять видео»: the seed - the model's own, or a new one (the hub's, portion 5)."""
        self._start(seed=None)

    @Slot()
    def again(self) -> None:
        """«Ещё вариант»: the same description, a new seed - of the kind that is on the frame (the Studio's audit,
        Б14: it made what the switch said - a video by a picture's words, a picture under a video). The switch goes
        to that kind first: the left column shows what is being made; no model of that kind any more - «Установки»
        offers one (`pickMode`), nothing is made of the other kind. Its description is the frame's too (step О5 а):
        what the field holds may be typed for the next one."""
        if self._job.get("id"):
            wanted = "video" if self._job.get("kind") == "video" else "picture"
            if self._mode != wanted:
                self.pickMode(wanted)
            if self._mode != wanted:
                return
        self._start(seed=-1, prompt=(self._job.get("prompt") or None) if self._job.get("id") else None)

    def _start(self, *, seed: int | None, prompt: str | None = None) -> None:
        """`prompt`: the description to make it by - none, the field's."""
        words = (self._prompt if prompt is None else prompt).strip()
        if self._mode == "audio":  # its own button (AudioView.make)
            return
        if self._mode == "video":
            self._film(seed=seed, words=words)
            return
        model, width, height, _why = self._plan()
        if not words or model is None or self._refused(tr("Описание"), words, PROMPT):
            return
        spec = {"prompt": words, "model": model["model_id"], "seed": seed}
        if self._source:  # its shape sizes it, in the hub (29.6б)
            spec |= {k: v for k, v in self._source.items() if k != "shown"}
            spec["strength"] = next(v for k, _n, v in STRENGTHS if k == self._strength)
        else:
            spec |= {"width": width, "height": height}
        self._send(spec, video=False)

    def _send(self, spec: dict[str, Any], *, video: bool) -> None:
        """A job to the hub: on the canvas - or (48.7в) one already drawn there, into the hub's queue, the canvas
        kept; the queue shows it."""
        queued = self.busy
        if self.pane.currentId:  # (66.8) its place's chat - the active place's, as the press in its area made it
            spec["conversation_id"] = self.pane.currentId
        if not queued:
            self._show({"status": "queued", "prompt": spec["prompt"], **({"kind": "video"} if video else {})})
            self.changed.emit()

        def started(result: dict[str, Any]) -> None:
            job = result.get("job") or {}
            if said := card_taken(result.get("card")):  # (63.1з) another program holds the card: said at once
                self.app.flash(said, ms=CARD_FLASH_MS)
            # among the latest as it came: the queue keeps the hub's order. Not over a later state of it - «рисую»
            # by an event that outran this answer went back to «в очереди» (the Studio's audit, А2)
            self.jobs._took(job)
            if not queued:
                self._show(next((j for j in self._recent if j["id"] == job.get("id")), job))
            self.jobs.changed.emit()
            self.jobs.jobsChanged.emit()

        def failed(error: Exception) -> None:
            if not queued:
                self._show({})
            self.app.show_error(tr("Не снять видео: {error}", error=error) if video else tr(
                "Не нарисовать: {error}", error=error))  # fmt: skip
            self.changed.emit()

        if video:
            self.app.call_or_fail(lambda: self.app.client.visual_video(spec), started, failed)
        else:
            self.app.call_or_fail(lambda: self.app.client.visual_draw(spec), started, failed)

    def _refused(self, what: str, text: str, limit: int) -> bool:
        """Whether a text is longer than the hub takes - then said, and nothing is sent (`too_long`)."""
        if said := too_long(what, text, limit):
            self.app.flash(said, error=True, ms=6000)
        return bool(said)

    def _film(self, *, seed: int | None, words: str) -> None:
        """A video (29.8б): the description (`words`), the shape, how long, «Качественнее» - the family's larger size;
        (48.7б) its model as chosen, by a picture - the first frame as «По картинке» takes one - and by two frames."""
        model = self._video_model()
        if not words or model is None or self._refused(tr("Описание"), words, PROMPT):
            return
        heard = self._sound_words.strip() if model.get("sound") and self._sound else ""  # sent only then
        if self._refused(tr("Описание звука"), heard, SOUND_WORDS):
            return
        if self._video_mode != "text" and not self._source:
            self.app.flash(tr("Выберите первый кадр"), ms=2500)
            return
        spec = {"prompt": words, "model": model["model_id"], "shape": self._shape,
                "seconds": float(self._length), "hd": self._hd(), "seed": seed}  # fmt: skip
        if model.get("sound"):  # (52.5) «Со звуком» and what is heard; a model without is not asked of it
            spec["sound"] = self._sound
            if self._sound and self._sound_words.strip():
                spec["sound_words"] = self._sound_words.strip()
        if self._video_mode != "text":  # the first frame; its shape - the video's, in the hub
            spec |= {k: v for k, v in self._source.items() if k != "shown"}
        if self._video_mode == "frames" and self._last:
            spec |= {k: v for k, v in self._last.items() if k != "shown"}
        self._send(spec, video=True)

    # ================= «По картинке» (29.6б) =================

    def _use(self, kind: str, value: str, data: bytes | None = None, shown: str = "") -> None:
        if data is not None:  # (66.8) its own key: another area's sample is not this one's
            shown = f"image://pictures/source/{self.jobs.keep_sample(data)}"
        self._source = {kind: value, "shown": shown}
        if self._mode == "video" and self._video_mode == "text":  # a first frame chosen: a video by it (48.7б)
            self.setVideoMode("picture")
        self.changed.emit()

    @Slot()
    def fromThis(self) -> None:
        """«По этой картинке»: the picture shown is the source."""
        job_id = self._job.get("id", "")
        data = self.provider.pictures.get(job_id)
        if data and self._job.get("status") == "done":
            self._use("from_job", job_id, data)

    @Slot(str)
    def fromChat(self, blob: str) -> None:
        """A picture in a chat (a click on it there) is the source - of a picture made by hand (`_by_hand`)."""
        if blob:
            self._by_hand()
            self._use("from_blob", blob, shown=f"image://pictures/blob/{blob}")

    @Slot(str)
    def chooseSource(self, url: str) -> None:
        """«Выбрать картинку…»: any picture Qt reads, sent as PNG - the sample once it is prepared (`png_of`)."""
        self.png_of(url, lambda data, png: self._use("from_png", png, data))

    @Property(str, notify=changed)
    def sourceComing(self) -> str:
        """«Картинка по ссылке…» (63.5): the hub is fetching the sample - «Скачиваю картинку: 1,2 МБ из 3 МБ»; '' -
        none is on its way."""
        return self._coming.get("text", "")

    @Slot(str)
    def sourceByLink(self, link: str) -> None:
        """«Картинка по ссылке…» (63.5): a picture of a cloud by its share link, or any picture by its address. The
        hub fetches it (hub/fetched.py: within a picture's limit), and it is the sample as one chosen from the disk
        (`chooseSource`); its fetched copy is not kept. One at a time."""
        link = link.strip()
        if not link or self._coming:
            return
        self._coming = {"key": LinkFiles.new_key(), "text": tr("Скачиваю картинку")}
        self.changed.emit()
        self.app.links.start(self._coming["key"], link, "picture", self._source_fetched)

    def _source_fetched(self, fetch: dict[str, Any]) -> None:
        key = self._coming.get("key")
        if not key or fetch.get("id") != key:
            return
        if fetch.get("state") == "loading":
            self._coming["text"] = coming(tr("Скачиваю картинку"), fetch)
            self.changed.emit()
            return
        self._coming = {}
        self.changed.emit()
        if fetch.get("state") != "done":
            self.app.links.drop(key)  # the hub forgets it
            self.app.show_error(tr("Картинка по ссылке не скачалась: {why}", why=fetch.get("error", "")))
            return
        self.png_of(fetch["path"], lambda data, png: self._use("from_png", png, data),
                    lastly=lambda: self.app.links.drop(key))  # fmt: skip

    @Slot()
    def clearSource(self) -> None:
        self._source = {}
        self.changed.emit()

    @Slot(str)
    def chooseLast(self, url: str) -> None:
        """A video's last frame (48.7б): any picture Qt reads, sent as PNG - once it is prepared (`png_of`)."""

        def took(data: bytes, png: str) -> None:
            self._last = {"last_png": png, "shown": f"image://pictures/last/{self.jobs.keep_sample(data)}"}
            self.changed.emit()

        self.png_of(url, took)

    @Slot()
    def clearLast(self) -> None:
        self._last = {}
        self.changed.emit()

    def png_of(self, url: str, then: Callable[[bytes, str], None],
               lastly: Callable[[], None] | None = None) -> None:  # fmt: skip
        self.jobs.png_of(url, then, lastly)

    @Slot(str)
    def setStrength(self, strength: str) -> None:
        self._strength = strength if strength in {k for k, _n, _v in STRENGTHS} else "some"
        self.changed.emit()

    @Slot()
    def stop(self) -> None:
        job_id = self._job.get("id")
        if job_id and self.busy:
            self.jobs._cancel(job_id)

    @Slot(str)
    def cancelJob(self, job_id: str) -> None:
        """✕ of a job in the queue (48.7в)."""
        self.jobs.cancel(job_id)

    @Slot(str)
    def remove(self, job_id: str) -> None:
        """«Удалить» (2026-11-25): the picture or video shown ("") - or one of the latest, by its ✕ - deleted for good,
        asked first. The video shown is let go before the hub deletes it - on every canvas that holds it: Windows
        keeps a file being played. What the hub refuses - a film's scene, one going on - is said, and it is shown
        again."""
        job_id = job_id or self._job.get("id", "")
        found = next((j for j in self._recent if j["id"] == job_id), None)
        if found is None and self._job.get("id") == job_id:
            found = self._job
        if not job_id or found is None or self.app.client is None:
            return
        title = tr("Удалить видео?") if found.get("kind") == "video" else tr("Удалить картинку?")

        def decide(yes: bool | None) -> None:
            if not yes:
                return
            holders = [v for v in self.jobs.views() if v._job.get("id") == job_id]
            for view in holders:  # the player lets its file go
                view._show({})
                view.changed.emit()

            def failed(error: Any) -> None:
                if any(j["id"] == job_id for j in self._recent):
                    for view in holders:
                        if not view._job:
                            view._show(found)
                            view.changed.emit()
                self.app.show_error(tr("Не удалено: {error}", error=error))

            self.app._call(lambda: self.app.client.visual_delete(job_id), lambda _r: self.jobs._forget(job_id),
                           failed)  # fmt: skip

        self.app._ask(title, tr("Файл удалится с диска — вернуть его будет нельзя."), tr("Удалить"), decide)

    @Slot(str)
    def setGallery(self, kind: str) -> None:
        self._gallery = kind if kind in {k for k, _n in GALLERY} else "all"
        self.changed.emit()

    @Slot(str)
    def pick(self, job_id: str) -> None:
        """One of the latest pictures to the big frame. (66.8) On another area's canvas - that area is the active one.
        The frame taken by a job going on: said (the Studio's audit, Б17)."""
        found = next((j for j in self._recent if j["id"] == job_id), None)
        if found is None:
            return
        if job_id != self._job.get("id") and (there := self._shown_in(job_id)) is not None:
            self.app.show_place(there.pane)
            return
        if self.busy:
            if job_id != self._job.get("id"):
                self._say_busy()
            return
        self._claim(job_id)
        self._show(found)
        self._prompt = found.get("prompt", "")
        self.changed.emit()

    @Slot(str)
    def saveAs(self, url: str) -> None:
        video = self._video_file(self._job)  # a video: its WebP as it is (29.8б), or MP4 from the hub (29.8в)
        target = QUrl(url).toLocalFile() if url.startswith("file:") else url
        if video is not None and target and (video.suffix != ".webp" or not target.lower().endswith(".webp")):
            self._save_mp4(self._job["id"], target if target.lower().endswith(".mp4") else target + ".mp4")
            return
        data = b"" if video is not None else self.provider.pictures.get(self._job.get("id", ""))
        path = QUrl(url).toLocalFile() if url.startswith("file:") else url
        if not path:
            return
        if video is None and not data:  # said, not silent (step О6)
            self.app.show_error(tr("Не сохранить: картинки нет в окне — её файл не пришёл из хаба"))
            return
        suffix = ".webp" if video is not None else ".png"
        if not path.lower().endswith(suffix):
            path += suffix
        # the copy - off the window's thread (the Studio's audit, Б12)
        if video is not None:
            self.app.save_copy(lambda: shutil.copyfile(video, path), path)
        else:
            self.app.save_copy(lambda: Path(path).write_bytes(data), path)

    @Slot(str, str)
    def saveChatPicture(self, blob: str, url: str) -> None:
        """(«Стабилизация» portion 7) «Сохранить как…» of a chat's picture opened large in the chat."""
        self.jobs.save_chat_picture(blob, url)

    def _save_mp4(self, job_id: str, path: str) -> None:
        """MP4 (29.8в): made in the hub with ffmpeg - the first time it fetches ffmpeg, ~86 MB."""
        self.app.flash(tr("Готовлю MP4… В первый раз AFO скачает ffmpeg (~86 МБ)"))

        def keep(data: bytes) -> None:  # written off the window's thread (step О5 в)
            self.app.save_copy(lambda: Path(path).write_bytes(data), path)

        def failed(error: Exception) -> None:
            self.app.show_error(tr("Не сделать MP4: {error}", error=error))

        self.app._call(lambda: self.app.client.visual_mp4(job_id), keep, failed)

    @Slot()
    def openFolder(self) -> None:
        """The folder the hub keeps its pictures in (data/media)."""
        self.jobs.open_folder()


def made_for(model: dict[str, Any]) -> str:
    """(63.4в; DirectorIssues, problem 45) The values a picture or video model is made for, in a line under its own
    settings - the hub's `made`: what its install says, and nothing where it says nothing."""
    made, values = model.get("made") or {}, []
    if made.get("steps"):
        values.append(tr("шаги — {steps}", steps=made["steps"]))
    if made.get("cfg") is not None:
        values.append(tr("сила подсказки — {cfg}", cfg=decimal(f"{made['cfg']:g}")))
    return tr("Модель сделана для этих значений: {values}.", values=", ".join(values)) if values else ""


def far_from(model: dict[str, Any], own: dict[str, Any]) -> str:
    """(63.4в) What the person's own settings of a model are far from, a sentence each; "" - near enough, or the
    model says nothing of what it is made for. Steps: STEPS_FAR times more or fewer. Guidance: above 1 for a model
    made for 1 - the fast, distilled ones: the engine counts each step twice then, with the description and without -,
    else more than GUIDANCE_FAR away. What comes of it is said as what may happen: nobody tried each model."""
    made, said = model.get("made") or {}, []
    steps, wanted = own.get("steps"), made.get("steps")
    if steps and wanted and steps >= wanted * STEPS_FAR:
        said.append(tr("Шагов {own}, а модель сделана для {made}: работа пойдёт дольше, а лучше может не стать.",
                       own=steps, made=wanted))  # fmt: skip
    elif steps and wanted and steps * STEPS_FAR <= wanted:
        said.append(tr("Шагов {own}, а модель сделана для {made}: результат может выйти недорисованным.",
                       own=steps, made=wanted))  # fmt: skip
    cfg, guidance = own.get("cfg"), made.get("cfg")
    if cfg is not None and guidance is not None:
        mine, its = decimal(f"{float(cfg):g}"), decimal(f"{float(guidance):g}")
        if guidance <= 1.0 < cfg:
            said.append(tr("Сила подсказки {own}, а модель сделана для {made}: каждый шаг будет считаться дважды, а "
                           "результат может испортиться.", own=mine, made=its))  # fmt: skip
        elif abs(cfg - guidance) > GUIDANCE_FAR:
            said.append(tr("Сила подсказки {own} далеко от {made}, для которой модель сделана: результат может "
                           "испортиться.", own=mine, made=its))  # fmt: skip
    return " ".join(said)


def _tuning_value(key: str, text: str) -> int | float | str:
    """A model's own setting from what was typed; ValueError with words for one that will not do."""
    if key == "negative":
        return text[:NEGATIVE]
    if key == "cfg":
        try:
            value = float(text.replace(",", "."))
        except ValueError:
            value = 0.0
        if not GUIDANCE[0] <= value <= GUIDANCE[1]:
            raise ValueError(tr("Сила подсказки — число от {low:g} до {high:g}", low=GUIDANCE[0], high=GUIDANCE[1]))
        return round(value, 2)
    low, high = (STEPS[0], STEPS[1]) if key == "steps" else (0, SEEDS - 1)
    if not re.fullmatch(r"\d{1,10}", text) or not low <= int(text) <= high:
        raise ValueError(tr("Шаги — целое число от {low} до {high}", low=low, high=high) if key == "steps" else tr(
            "Зерно — целое число от 0 до {high}", high=high))  # fmt: skip
    return int(text)
