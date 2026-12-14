"""«Улучшить ролик» in the window (stage 54.6): a video of the Studio's or a film's joined one - twice as large (fast
or with details) and/or 60 frames a second or slowed; (56) only the object clicked on a frame of it, the rest dark;
(57) the mouth of the face in it made to say its own sound or a voice's file; (59) the whole video drawn anew by its
depth and the words.
The sheet: what to do with it, the parts that do it - each
fetched once by a click, how far, «Стоп» -, and «Улучшить»: a job of the Studio's queue, which goes on there as a
video does and ends as a new video beside the source. The hub improves (hub/enhance.py, hub/visual.py); this asks
and shows."""

from __future__ import annotations

import math
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot

from common.i18n import N_, tr

if TYPE_CHECKING:
    from .controller import Controller

SIZES = [("", N_("Как есть")), ("sharp", N_("×2 быстро")), ("detail", N_("×2 с дорисовкой"))]
MOTIONS = [("", N_("Как есть")), ("fps60", N_("60 к/с")), ("slow2", N_("Медленнее ×2")), ("slow4", N_("Медленнее ×4"))]
SLOWED = ("slow2", "slow4")
# (63.3а) a slowed video's sound: none - slowed with the picture it goes low and drawn out - or stretched, its pitch
# kept
SLOW_SOUNDS = [("", N_("Без звука")), ("stretch", N_("Растянуть звук"))]
# (56) SAM 2.1: the object clicked, alone; (58) VACE: the object clicked, or all but it, drawn anew; (59) the whole
# video drawn anew by its depth
SUBJECTS = [("", N_("Весь кадр")), ("select", N_("Только предмет")), ("object", N_("Заменить предмет")),
            ("background", N_("Заменить фон")), ("motion", N_("Перерисовать всё"))]  # fmt: skip
CLICKED = ("select", "object", "background")  # what is clicked on a frame first
# (63.3в) what the next click on the frame does once something is picked: picks anew, adds another thing or part to
# what is picked, takes away what was picked for nothing; so many further clicks at most, as the hub takes them
CLICKS = [("pick", N_("Выбирает заново")), ("add", N_("Добавляет")), ("drop", N_("Убирает"))]
MORE_CLICKS = 7
FORMATS = [("", N_("Как есть")), ("9:16", "9:16"), ("1:1", "1:1"), ("16:9", "16:9")]  # (58) the edges drawn
SPEEDS = [("fast", N_("Быстрее")), ("careful", N_("Тщательнее"))]  # (58) the person chooses: 58.1 saw no difference
DRAWN = {"object": N_("Замена предмета"), "background": N_("Замена фона"), "motion": N_("Перерисовка всего")}
# (58.1) a window of VACE's 81 frames, minutes: «Быстрее» 20 steps, «Тщательнее» 25 - the load and the VAE with them
WINDOW_MIN = {True: 7.1, False: 8.7}
# (57) MuseTalk: the mouth to the video's own sound, or to a voice's file chosen on this computer
LIPS = [("", N_("Как есть")), ("clip", N_("Под звук ролика")), ("file", N_("Под файл…"))]
VOICE_FILES = (".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg", ".opus")  # as the hub takes them
SAMPLE_FILES = (".png", ".jpg", ".jpeg", ".webp")  # (63.3г) a sample picture of what an object is replaced with
DEPTH_MOMENT = 0.5  # (63.3е) the frame whose depth «Перерисовать всё» shows: the video's middle
# (59) ReCamMaster's moves, as the hub names them; its 81 frames - another count is RIFE's («Плавность»); ≈ 21 min
# (59.1: 25 steps of 44 s, the text and the model loaded)
CAMERAS = [("", N_("Как есть")), ("pan_right", N_("Панорама вправо")), ("pan_left", N_("Панорама влево")),
           ("tilt_up", N_("Наклон вверх")), ("tilt_down", N_("Наклон вниз")), ("zoom_in", N_("Наезд")),
           ("zoom_out", N_("Отъезд")), ("rise", N_("Подъём")), ("sink", N_("Спуск")), ("arc_left", N_("Облёт влево")),
           ("arc_right", N_("Облёт вправо"))]  # fmt: skip
# (63.3з) how far of its way a move goes: the less the camera moves, the less of the frame is made up
CAMERA_AMOUNTS = [("1", N_("Полностью")), ("0.75", N_("На три четверти")), ("0.5", N_("Вполовину")),
                  ("0.25", N_("На четверть"))]  # fmt: skip
CAMERA_FRAMES, CAMERA_MIN = 81, 21
CAMERA_SIZE = (832, 480)  # its only frame: a larger video comes back smaller - or (63.3ж) enlarged by the same job
# (56 probe) the models loaded ≈ 20 s, then ≈ 0.23 s a frame: the face's points 0.15, the mouth and its pasting 0.08
LIPS_LOAD_S, LIPS_FRAME_S = 20.0, 0.25


def improvement(how: dict[str, Any] | None) -> str:
    """What an improved video is, in words - «Только предмет · ×2 быстро · 60 к/с»; "" - not an improved one."""
    if not how:
        return ""
    words = [tr(SUBJECTS[1][1])] if how.get("select") else []
    if camera := how.get("camera"):  # (59)
        words.append(tr("Камера: {move}", move=next((tr(n) for k, n in CAMERAS if k and k == camera.get("move")),
                                                    camera.get("move", ""))))  # fmt: skip
    if how.get("lips"):
        words.append(tr("Губы под голос"))
    if draw := how.get("draw"):
        kind = draw.get("kind")
        words.append(tr(DRAWN[kind]) if kind in DRAWN else tr("Формат {canvas}", canvas=draw.get("canvas", "")))
    words += [tr(n) for k, n in SIZES if k and k == how.get("size")]
    words += [tr(n) for k, n in MOTIONS if k and k == how.get("motion")]
    return " · ".join(words + ([tr("звук растянут")] if how.get("stretch") else []))  # (63.3а)


VACE_FRAMES = {"9:16": (480, 832), "1:1": (624, 624), "16:9": (832, 480)}  # as the hub's `enhance.CANVASES`


def stretched(side: tuple[int, int], canvas: str) -> bool:
    """(63.3д) Whether the edges drawn for this format are smaller than the new frame: VACE draws them at its own
    size, and the new frame keeps the video's width (a video wider than the format) or its height - as the hub's
    `enhance.canvas_of`. A size not known (a film's) - the usual ones are larger."""
    width, height = side
    vw, vh = VACE_FRAMES[canvas]
    if not width or not height:
        return True
    return (width if width / height > vw / vh else height * vw / vh) > vw


def subsampled(fps: int) -> bool:
    """(58) «Быстрее» draws this video at 16 frames a second, RIFE the rest - as the hub's `enhance.stride`: 24, 32."""
    return fps > 16 and (fps * 2) % 16 == 0


def needed(size: str, motion: str, subject: str = "", canvas: str = "", fast: bool = False, fps: int = 24,
           lips: str = "", camera: str = "", frames: int = 0) -> list[str]:  # fmt: skip
    """The parts a choice takes: (59) «Камера» - with «Замена и дорисовка» (its umT5 and VAE) and «Плавность» for a
    video not of its 81 frames; «Выделение предмета» for the object (alone, or replaced), (59) «Глубина кадра» for
    the whole video drawn anew, «Замена и дорисовка» to draw anew, (57) «Губы под голос», the size's own,
    «Плавность» for any motion and for «Быстрее» drawing fewer frames - in the order they work, each once."""
    drawing = subject in DRAWN or bool(canvas)
    parts = ["camera" if camera else "", "replace" if camera else "",
             "smooth" if camera and frames != CAMERA_FRAMES else "",
             "select" if subject in CLICKED else "", "depth" if subject == "motion" else "",
             "replace" if drawing else "", "lips" if lips else "", size,
             "smooth" if motion or (drawing and fast and subsampled(fps)) else ""]  # fmt: skip
    return list(dict.fromkeys(p for p in parts if p))


def lips_minutes(frames: int) -> int:
    """(57) How long MuseTalk takes at a video of `frames` frames, about, in whole minutes."""
    return max(1, math.ceil((LIPS_LOAD_S + LIPS_FRAME_S * frames) / 60))


def minutes(frames: int, fps: int, fast: bool) -> int:
    """(58) How long VACE draws a video of `frames` frames, about: its windows of 81 - those of «Быстрее» at 16 a
    second - by 58.1's minutes. Cuts not counted: a window each shot more."""
    step = fps / 16 if fast and subsampled(fps) else 1
    moments = math.ceil(max(frames - 1, 0) / step) + 1
    return math.ceil((1 + math.ceil(max(moments - 81, 0) / 72)) * WINDOW_MIN[fast])


class EnhanceView(QObject):
    changed = Signal()
    partsChanged = Signal()  # the parts' rows alone: not built anew at each change

    def __init__(self, app: Controller):
        super().__init__(app)
        self.app = app
        self._state: dict[str, Any] = {}  # the parts as the hub has them (/v1/enhance)
        self._load_error = ""  # (step О6) why the hub did not give them at the last asking
        self._parts: list[dict[str, Any]] = []
        self._target: dict[str, str] = {}  # what is improved: {"from_job": id} or {"film": id}
        self._title = ""
        self._size, self._motion = "", ""
        self._stretch = False  # (63.3а) a slowed video keeps its sound, stretched
        # (56) «Только предмет»: the moment of the video shown (a share of its length), its frame - the n-th one the
        # provider was given, 0: none yet -, where the object was clicked on it, what the frame's fetch says
        self._subject, self._moment, self._point = "", 0.0, None
        self._frame, self._asked, self._frame_note = 0, 0, ""
        # the pictures the provider's one slot (`pick`) held, counted: each shown under a number of its own - the
        # frame to click on, the look at what is picked, (63.3е) a frame's depth
        self._slot = 0
        # (63.3е) «Перерисовать всё»: the depth of a frame from the video's middle - the number it is shown under
        # (0: none), what its asking says, whether it was asked
        self._depth, self._depth_note, self._depth_asked = 0, "", False
        # (63.3б) what the click picks, shown on the frame: whether the frame shown is that picture, and whether it
        # was asked of the hub for the point as it is
        self._outlined, self._outline_asked = False, False
        # (63.3в) the further clicks on the frame - (x, y, kept) each - and what the next click does (CLICKS)
        self._more: list[tuple[float, float, bool]] = []
        self._click = "pick"
        # (58) the format the edges are drawn to, what to draw, «Быстрее» or not; the video's rate and length
        self._canvas, self._words, self._fast = "", "", True
        self._fps, self._frames = 24, 0
        # (57) «Губы»: "" | clip | file, the voice's file, whether the video has sound (None - not known)
        self._lips, self._voice, self._sound = "", "", None
        # (59) «Камера»: "" | a move; whether the video is wide (its frame is ReCamMaster's 832 × 480)
        self._camera, self._wide = "", True
        # (63.3ж) the video's own frame (0 × 0 - not known: a film's); whether «×2 быстро» was set by the camera
        self._side, self._camera_size = (0, 0), False
        self._amount = "1"  # (63.3з) how far of its way the camera's move goes: one of CAMERA_AMOUNTS
        self._sample = ""  # (63.3г) «Заменить предмет»: a sample picture of what it is replaced with - its file

    def _drawing(self) -> bool:
        return self._subject in DRAWN or bool(self._canvas)

    def _wanted(self) -> list[str]:
        return needed(self._size, self._motion, self._subject, self._canvas, self._fast, self._fps, self._lips,
                      self._camera, self._frames)  # fmt: skip

    def _chosen(self) -> bool:
        return bool(self._size or self._motion or self._subject or self._canvas or self._lips or self._camera)

    def _larger(self) -> bool:
        """(63.3ж) The video has more in its frame than the camera's 832 × 480: filmed anew it comes back smaller."""
        return self._side[0] * self._side[1] > CAMERA_SIZE[0] * CAMERA_SIZE[1]

    # ================= for QML =================

    @Property(list, notify=changed)
    def cameras(self) -> list:
        return [{"id": k, "name": tr(n)} for k, n in CAMERAS]

    @Property(str, notify=changed)
    def camera(self) -> str:
        return self._camera

    @Property(list, notify=changed)
    def cameraAmounts(self) -> list:
        return [{"id": k, "name": tr(n)} for k, n in CAMERA_AMOUNTS]

    @Property(str, notify=changed)
    def cameraAmount(self) -> str:
        return self._amount

    @Property(bool, notify=changed)
    def canCamera(self) -> bool:
        """(59) «Камера» - for a video of the Studio's: a film has cuts, and ReCamMaster films one shot."""
        return "from_job" in self._target

    @Property(list, notify=changed)
    def lipsChoices(self) -> list:
        return [{"id": k, "name": tr(n)} for k, n in LIPS]

    @Property(str, notify=changed)
    def lips(self) -> str:
        return self._lips

    @Property(str, notify=changed)
    def voiceName(self) -> str:
        """(57) The voice's file chosen - its name; "" - none."""
        return Path(self._voice).name if self._lips == "file" and self._voice else ""

    @Property(bool, notify=changed)
    def hasVoice(self) -> bool:
        """(57) A voice's file was chosen before: «Под файл…» takes it again - no dialog («Другой файл…» changes it)."""
        return bool(self._voice)

    @Property(str, notify=changed)
    def sampleName(self) -> str:
        """(63.3г) The sample picture chosen for «Заменить предмет» - its name; "" - none."""
        return Path(self._sample).name if self._sample else ""

    def _film_photo(self) -> Path | None:
        """(63.3г) The product's photo of the film whose video is improved - the nearest sample there is."""
        return self.app.film_view._photo_file() if "film" in self._target else None

    @Property(bool, notify=changed)
    def hasFilmPhoto(self) -> bool:
        return self._film_photo() is not None

    @Property(list, notify=changed)
    def formats(self) -> list:
        return [{"id": k, "name": tr(n)} for k, n in FORMATS]

    @Property(str, notify=changed)
    def format(self) -> str:
        return self._canvas

    @Property(list, notify=changed)
    def speeds(self) -> list:
        return [{"id": k, "name": tr(n)} for k, n in SPEEDS]

    @Property(str, notify=changed)
    def speed(self) -> str:
        return "fast" if self._fast else "careful"

    @Property(bool, notify=changed)
    def drawing(self) -> bool:
        """(58) VACE draws: «Заменить предмет», «Заменить фон», a format, (59) «Перерисовать всё» - the words, the
        speed shown."""
        return self._drawing()

    @Property(bool, notify=changed)
    def clicks(self) -> bool:
        """The choice is of something on a frame: the frame shown, to click on (59: not «Перерисовать всё»)."""
        return self._subject in CLICKED

    @Property(str, notify=changed)
    def words(self) -> str:
        return self._words

    @Property(str, notify=changed)
    def wordsHint(self) -> str:
        if self._subject == "object":
            return tr("На что заменить — например, «красная керамическая кружка»")
        if self._subject == "background":
            return tr("Какой фон — например, «песчаный пляж с пальмами»")
        if self._subject == "motion":
            return tr("Каким сделать ролик — например, «медный чайник в избе при свече, ночь»")
        return tr("Что вокруг — можно не писать: возьмётся описание ролика")

    @Property(list, notify=changed)
    def clickModes(self) -> list:
        return [{"id": k, "name": tr(n)} for k, n in CLICKS]

    @Property(str, notify=changed)
    def clickMode(self) -> str:
        return self._click

    @Property(list, notify=changed)
    def morePoints(self) -> list:
        """(63.3в) The further clicks, for their marks on the frame: where, and whether it adds or takes away."""
        return [{"x": x, "y": y, "keep": keep} for x, y, keep in self._more]

    @Property(str, notify=changed)
    def pickHint(self) -> str:
        if self._point is not None and self._click == "add":  # (63.3в)
            return tr("Щёлкните по тому, что добавить к выделенному, — другому предмету или его части: например, "
                      "по руке, которая держит кружку.")  # fmt: skip
        if self._point is not None and self._click == "drop":
            return tr("Щёлкните по тому, что выделилось зря, — оно уйдёт из выделения.")
        if self._subject == "background":
            return tr("Щёлкните по тому, что оставить, — человеку или предмету; всё остальное станет новым фоном. "
                      "Не видно здесь — передвиньте ползунок к другому моменту ролика.")  # fmt: skip
        return tr("Щёлкните по предмету на кадре. Не видно его здесь — передвиньте ползунок к другому моменту ролика.")

    @Property(str, notify=changed)
    def speedNote(self) -> str:
        """(58) What each speed costs - this video's minutes when its length is known; the choice is the person's."""
        if self._frames:
            fast, careful = (minutes(self._frames, self._fps, f) for f in (True, False))
            said = tr("Этот ролик: быстрее — около {fast} мин, тщательнее — около {careful} мин.", fast=fast,
                      careful=careful)  # fmt: skip
        else:
            said = tr("Около 1,5 мин на секунду ролика быстрее, около 3 мин — тщательнее.")
        how = (tr("Быстрее — 20 шагов, 16 кадров в секунду, остальные досчитывает «Плавность».")
               if subsampled(self._fps) else tr("Быстрее — 20 шагов."))  # fmt: skip
        return " ".join([said, how, tr("Тщательнее — 25 шагов, каждый кадр. На пробе разницы на глаз не было.")])

    @Property(str, notify=changed)
    def title(self) -> str:
        return self._title

    @Property(list, notify=changed)
    def sizes(self) -> list:
        return [{"id": k, "name": tr(n)} for k, n in SIZES]

    @Property(list, notify=changed)
    def motions(self) -> list:
        return [{"id": k, "name": tr(n)} for k, n in MOTIONS]

    @Property(str, notify=changed)
    def size(self) -> str:
        return self._size

    @Property(str, notify=changed)
    def motion(self) -> str:
        return self._motion

    @Property(bool, notify=changed)
    def slowed(self) -> bool:
        """(63.3а) The choice slows a video that has sound (or may have: a film's is not known here) - what becomes
        of the sound is asked."""
        return self._motion in SLOWED and self._sound is not False

    @Property(list, notify=changed)
    def slowSounds(self) -> list:
        return [{"id": k, "name": tr(n)} for k, n in SLOW_SOUNDS]

    @Property(str, notify=changed)
    def slowSound(self) -> str:
        return "stretch" if self._stretch else ""

    @Property(list, notify=changed)
    def subjects(self) -> list:
        return [{"id": k, "name": tr(n)} for k, n in SUBJECTS]

    @Property(str, notify=changed)
    def subject(self) -> str:
        return self._subject

    @Property(float, notify=changed)
    def moment(self) -> float:
        return self._moment

    @Property(str, notify=changed)
    def frame(self) -> str:
        """The frame to click the object on - the provider's; "" until it came."""
        return f"image://pictures/pick/{self._frame}" if self._frame else ""

    @Property(str, notify=changed)
    def frameNote(self) -> str:
        return self._frame_note

    @Property(str, notify=changed)
    def depthFrame(self) -> str:
        """(63.3е) The depth of a frame from the video's middle - what «Перерисовать всё» draws by; "" until it
        came. The provider's same slot as the frame to click on: the two are never shown together."""
        return f"image://pictures/pick/{self._depth}" if self._depth and self._subject == "motion" else ""

    @Property(str, notify=changed)
    def depthNote(self) -> str:
        return self._depth_note if self._subject == "motion" else ""

    @Property(bool, notify=changed)
    def picked(self) -> bool:
        return self._point is not None

    @Property(bool, notify=changed)
    def outlined(self) -> bool:
        """(63.3б) The frame shown is the hub's look at the click: what is picked as it is, the rest darkened."""
        return self._outlined and self._point is not None

    @Property(float, notify=changed)
    def pointX(self) -> float:
        return self._point[0] if self._point else 0.0

    @Property(float, notify=changed)
    def pointY(self) -> float:
        return self._point[1] if self._point else 0.0

    @Property(list, notify=partsChanged)
    def parts(self) -> list:
        return self._parts

    def _part(self, part: str) -> dict[str, Any]:
        return next((p for p in self._state.get("parts") or [] if p["id"] == part), {})

    @Property(str, notify=changed)
    def need(self) -> str:
        """What stands between the choice and «Улучшить»; "" - nothing."""
        if not self._target:
            return ""
        if not self._chosen():
            return tr("Выберите, что сделать с роликом")
        if self._lips == "file" and not self._voice:
            return tr("Выберите файл с голосом")
        if self._lips == "clip" and self._sound is False:
            return tr("В ролике нет звука — выберите файл с голосом")
        if self._camera and not self._wide:
            return tr("«Камера» — только для горизонтального ролика")
        for part in self._wanted():
            found = self._part(part)
            name = found.get("name") or part
            if found.get("state") == "unavailable":
                return tr("«{name}» на этом компьютере не работает: {why}", name=name, why=found.get("why", ""))
            if found.get("state") == "loading":
                return tr("«{name}» скачивается…", name=name)
            if found.get("state") != "ready":
                return tr("Сначала скачайте «{name}» — ниже", name=name)
        if self._subject in CLICKED and self._point is None:
            return tr("Щёлкните по предмету на кадре")
        if self._subject == "motion" and not self._words.strip():
            return tr("Напишите, каким сделать ролик")
        if self._subject in DRAWN and not self._words.strip():
            return tr("Напишите, на что заменить")
        return ""

    @Property(bool, notify=changed)
    def canStart(self) -> bool:
        return bool(self._target) and self._chosen() and not self.need

    @Property(str, notify=changed)
    def note(self) -> str:
        """What the choice does, besides the new video beside the source."""
        notes = []
        if self._camera:  # (59.1: the room around the man drawn as it would be; 832 × 480, 81 frames)
            notes.append(tr("Ролик переснимется: камера пойдёт по-новому, а то, чего не было в кадре, дорисуется."))
            if self._size:  # (63.3ж) enlarged back by the same job
                notes.append(tr("Кадр станет 832 × 480 и тем же заданием увеличится вдвое — до 1664 × 960; длина и "
                                "звук останутся."))  # fmt: skip
            elif self._larger():
                notes.append(tr("Кадр станет 832 × 480 — меньше нынешнего {width} × {height}: выберите «×2 быстро» "
                                "в «Размере», и ролик увеличится обратно тем же заданием. Длина и звук останутся.",
                                width=self._side[0], height=self._side[1]))  # fmt: skip
            else:
                notes.append(tr("Кадр станет 832 × 480, длина и звук останутся."))
            notes.append(tr("Около {minutes} мин.", minutes=CAMERA_MIN))
        if self._lips:
            if self._lips == "clip":
                notes.append(tr("Рот человека в кадре задвигается под голос — звук ролика."))
            else:
                notes.append(tr("Рот человека в кадре задвигается под голос из файла; он же станет звуком ролика."))
            notes.append(tr("Нужно одно лицо в кадре; кадры, где лица нет, останутся как были."))
            if self._frames:
                notes.append(tr("Около {minutes} мин.", minutes=lips_minutes(self._frames)))
        if self._subject == "select":
            notes.append(tr("Останется только предмет, по которому вы щёлкнули, — всё вокруг станет тёмным. "
                            "Предмет найдётся на всём ролике, до и после этого кадра."))  # fmt: skip
        if self._subject == "object":
            notes.append(tr("Предмет, по которому вы щёлкнули, нарисуется заново по вашим словам на всём ролике; "
                            "всё остальное останется как было. Что держит предмет, но не названо словами, может "
                            "нарисоваться как попало."))  # fmt: skip
            if self._sample:  # (63.3г; the probe of 58: a sample gave the look - colour and shape -, not the drawing)
                notes.append(tr("Фото-образец передаст общий вид — цвет и форму, — но не точный рисунок и не "
                                "надписи; слова всё равно нужны."))  # fmt: skip
        if self._subject == "background":
            notes.append(tr("Всё, кроме того, по чему вы щёлкнули, нарисуется заново по вашим словам — и руки "
                            "тоже, если они не выделены."))  # fmt: skip
        if self._subject == "motion":  # (59.1: a hand and a kettle became a copper kettle; a sample gave its colour)
            notes.append(tr("Весь ролик нарисуется заново по вашим словам: движение и очертания останутся, всё "
                            "остальное станет новым — лица, надписи и товар тоже."))  # fmt: skip
        if self._canvas:
            notes.append(tr("Ролик останется в середине кадра {canvas}, края вокруг дорисуются.",
                            canvas=self._canvas))  # fmt: skip
            if stretched(self._side, self._canvas):  # (63.3д; DirectorIssues, problem 35)
                if self._part("sharp").get("state") == "ready":
                    notes.append(tr("Дорисованные края увеличатся «Быстрым увеличением», чтобы не быть мягче "
                                    "середины."))  # fmt: skip
                else:
                    notes.append(tr("Края рисуются в малом размере и будут мягче середины; чтобы этого не было, "
                                    "скачайте «Быстрое увеличение» — ниже."))  # fmt: skip
        if self._size == "detail":
            notes.append(tr("С дорисовкой — дольше быстрого и только для роликов обычного размера, до 832 × 480."))
        if self._motion in SLOWED:
            if self._stretch and self.slowed:  # (63.3а; DirectorIssues Э: twice is bearable, four times worse)
                notes.append(tr("Звук растянется вместе с роликом, голоса не станут ниже; при замедлении в 4 раза "
                                "он звучит заметно хуже."))  # fmt: skip
            else:
                notes.append(tr("Замедленный ролик — без звука."))
        if self._draws_letters():
            notes.append(tr("В ролик вшиты субтитры: их буквы нарисуются заново вместе с картинкой и могут "
                            "исказиться. Лучше выключить «Субтитры» в «Звуке фильма», собрать ролик и улучшать его "
                            "без них."))  # fmt: skip
        notes.append(tr("Готовый ролик появится в «Последних» «Студии» рядом с исходным; исходный не меняется."))
        return " ".join(notes)

    def _draws_letters(self) -> bool:
        """(64.7; DirectorIssues, problem 242) The film's subtitles are in its picture, and the choice draws the picture
        anew - all of it, all but what was clicked, the edges around it, its detail: the letters with it."""
        film = self.app.film_view.open_film() if "film" in self._target else {}
        drawn = self._subject in ("motion", "background") or self._canvas or self._size == "detail"
        read = film.get("subtitles") and film.get("voice") and film.get("id") == self._target.get("film")
        return bool(drawn and read)

    def _parts_now(self) -> list[dict[str, Any]]:
        """The parts: what each is for, whether it is here, how far its download is, whether the choice needs it."""
        from .install_view import gb, part_loading  # here: it imports the Studio's view, which imports this one

        wanted, parts = self._wanted(), []
        for p in self._state.get("parts") or []:
            size = gb(p["size"])
            if p["state"] == "ready":  # (56.6) what it takes: an engine on PyTorch - more than it brings
                note = tr("установлено · {size}", size=gb(p.get("disk") or p["size"]))
            elif p["state"] == "loading":
                note = part_loading(p)  # its speed and time left too (2026-11-27)
            elif p["state"] == "unavailable":
                note = p.get("why") or ""
            elif p.get("error"):
                note = p["error"]
            elif p.get("disk", 0) > p["size"] * 1.2:  # (56) an engine on PyTorch unpacks to more than it brings
                note = tr("не установлено · {size}, на диске ≈ {disk}", size=size, disk=gb(p["disk"]))
            else:
                note = tr("не установлено · {size}", size=size)
            parts.append({"id": p["id"], "name": p["name"], "about": p["about"], "state": p["state"], "note": note,
                          "percent": round(100 * p["got"] / p["total"]) if p.get("total") else 0,
                          "failed": p["state"] in ("missing", "unavailable") and bool(p.get("error") or p.get("why")),
                          "needed": p["id"] in wanted, "getText": tr("Скачать {size}", size=size)})  # fmt: skip
        return parts

    @Slot()
    def load_parts(self) -> None:
        """The parts, asked of the hub - «Установки» lists those that are here (portion 5); «Повторить» of the sheet
        when they did not come (step О6)."""
        if self.app.client is None:
            return

        def came(state: dict[str, Any]) -> None:
            self._load_error = ""
            self._take(state)

        def refused(error: Exception) -> None:
            self._load_error = str(error)
            self.changed.emit()

        self.app._call(lambda: self.app.client.enhance(), came, refused)

    @Property(str, notify=changed)
    def loadError(self) -> str:
        """(step О6) Why the parts are not listed, in words - the hub did not give them; "" - they came."""
        return tr("Не узнать, что нужно для улучшения: {error}", error=self._load_error) if self._load_error else ""

    def _take(self, state: dict[str, Any]) -> None:
        self._state = state or {}
        parts = self._parts_now()
        if parts != self._parts:
            self._parts = parts
            self.partsChanged.emit()
        self.changed.emit()
        self._outline()  # (63.3б) «Выделение предмета» came meanwhile: what the click picks is shown now
        self._see_depth()  # (63.3е) and «Глубина кадра»: what the whole video is drawn by

    # ================= what the person does =================

    def _open(self, target: dict[str, str], title: str, *, fps: int = 24, frames: int = 0,
              sound: bool | None = None, wide: bool = True, side: tuple[int, int] = (0, 0)) -> None:  # fmt: skip
        self._target, self._title, self._size, self._motion = target, title, "", ""
        self._stretch, self._side, self._camera_size, self._amount = False, side, False, "1"
        self._outlined, self._outline_asked, self._more, self._click = False, False, [], "pick"
        self._subject, self._moment, self._point, self._frame, self._frame_note = "", 0.0, None, 0, ""
        self._depth, self._depth_note, self._depth_asked = 0, "", False
        self._canvas, self._words, self._fast, self._fps, self._frames = "", "", True, fps, frames
        self._lips, self._voice, self._sound = "", "", sound
        self._camera, self._wide, self._sample = "", wide, ""
        self._asked += 1  # a frame of the video before is not this one's
        self._take(self._state)
        self.load_parts()

    @Slot()
    def openStudio(self) -> None:
        """«Улучшить…» under the Studio's video shown."""
        job = self.app.visual_view.shown_job()
        if job.get("kind") == "video" and job.get("status") == "done" and job.get("id"):
            heard = bool(job.get("sound")) or bool((job.get("enhance") or {}).get("sound"))
            side = (int(job.get("width") or 0), int(job.get("height") or 0))
            self._open({"from_job": job["id"]}, tr("Ролик: {prompt}", prompt=job.get("prompt", "")),
                       fps=int(job.get("fps") or 24), frames=int(job.get("frames") or 0), sound=heard,
                       wide=side[0] > side[1], side=side)  # fmt: skip

    @Slot()
    def openFilm(self) -> None:
        """«Улучшить…» of the film open, joined - 24 frames a second, its length its own."""
        film = self.app.film_view.open_film()
        if film.get("id") and film.get("file"):
            self._open({"film": film["id"]}, tr("Фильм: {idea}", idea=film.get("idea", "")),
                       frames=round(float(film.get("seconds") or 0) * 24))  # fmt: skip

    @Slot(str)
    def setSize(self, size: str) -> None:
        self._size = size if size in {k for k, _n in SIZES} else ""
        self._camera_size = False  # (63.3ж) the person's own choice now
        self._take(self._state)

    @Slot(str)
    def setMotion(self, motion: str) -> None:
        """(57) Slowed - without sound: not with «Губы»."""
        self._motion = motion if motion in {k for k, _n in MOTIONS} else ""
        if self._motion in SLOWED:
            self._lips = ""
        else:
            self._stretch = False  # (63.3а) a slowed video's alone
        self._take(self._state)

    @Slot(str)
    def setSlowSound(self, sound: str) -> None:
        """(63.3а) «Без звука» | «Растянуть звук» - of a slowed video."""
        self._stretch = sound == "stretch" and self._motion in SLOWED
        self._take(self._state)

    @Slot(str)
    def setSubject(self, subject: str) -> None:
        """(56) «Весь кадр» | «Только предмет» | (58) «Заменить предмет» | «Заменить фон» | (59) «Перерисовать
        всё» - the frame to click on asked of the hub the first time it is needed. An object, the background, the
        whole video - not with a format: one drawing at a time; (57) nor with «Губы». (63.3е) «Перерисовать всё»
        shows a frame's depth in the provider's slot of the frame to click on: the one that leaves is forgotten -
        the clicks with the frame -, asked anew when it is wanted again."""
        before = self._subject
        self._subject = subject if subject in {k for k, _n in SUBJECTS} else ""
        if self._subject:
            self._canvas, self._lips = "", ""
            self._camera_off()
        if self._subject == "motion" and before != "motion":
            self._frame, self._frame_note, self._point, self._more, self._click = 0, "", None, [], "pick"
            self._outlined, self._outline_asked = False, False
        elif before == "motion" and self._subject != "motion":
            self._depth, self._depth_note, self._depth_asked = 0, "", False
        self._take(self._state)
        if self._subject in CLICKED and not self._frame and self._target:
            self._fetch_frame()

    def _camera_off(self) -> None:
        """«Камера» taken off by another choice - and (63.3ж) the size it brought with it."""
        self._camera = ""
        if self._camera_size:
            self._size, self._camera_size = "", False

    def _see_depth(self) -> None:
        """(63.3е; DirectorIssues, problem 41) What «Перерисовать всё» draws by, before the video is made: the hub's
        «Глубина кадра» looks at a frame from the video's middle - on the processor, a second or two - and its
        picture is shown: near bright, far dark. Asked once, when that part is here; not shown - said in its place."""
        if (self._depth_asked or self._subject != "motion" or not self._target
                or self._part("depth").get("state") != "ready"):  # fmt: skip
            return
        self._depth_asked = True
        self._asked += 1
        asked, target = self._asked, dict(self._target)
        self._depth_note = tr("Смотрю, по каким очертаниям модель будет рисовать…")
        self.changed.emit()

        def got(data: bytes) -> None:
            if asked == self._asked:
                self.app.visual_view.provider.pick = data
                self._slot += 1
                self._depth, self._depth_note = self._slot, ""
                self.changed.emit()

        def failed(error: Exception) -> None:
            if asked == self._asked:
                self._depth_note = tr("Не показать глубину кадра: {error}", error=error)
                self.changed.emit()

        if not self.app._call(lambda: self.app.client.improve_depth(target, DEPTH_MOMENT), got, failed):
            self._depth_note = ""  # no hub: said by the window already
            self.changed.emit()

    @Slot(str)
    def setFormat(self, canvas: str) -> None:
        """(58) «Как есть» | 9:16 | 1:1 | 16:9 - the edges drawn; only for the whole frame; (57) not with «Губы»."""
        self._canvas = canvas if canvas in {k for k, _n in FORMATS} else ""
        if self._canvas:
            self._subject, self._lips = "", ""
            self._camera_off()
        self._take(self._state)

    @Slot(str)
    def setLips(self, lips: str) -> None:
        """(57) «Как есть» | «Под звук ролика» | «Под файл…» (the file chosen by `chooseVoice`) - the face's mouth
        made to say it; one thing at a time with «Предмет» and «Формат», not slowed."""
        self._lips = lips if lips in {k for k, _n in LIPS} else ""
        if self._lips:
            self._subject, self._canvas = "", ""
            self._camera_off()
            if self._motion in ("slow2", "slow4"):
                self._motion = ""
        self._take(self._state)

    @Slot(str)
    def setCamera(self, camera: str) -> None:
        """(59) «Как есть» | one of ReCamMaster's moves - the video filmed anew; one thing at a time with «Предмет»,
        «Формат» and «Губы». (63.3ж) A video larger than its 832 × 480 comes back smaller: «×2 быстро» is set with
        the move - one job films it anew and enlarges it back - when that part is here and no size is chosen; the
        move taken off, the size it brought goes with it; a size the person chose stays theirs."""
        before = self._camera
        self._camera = camera if camera in {k for k, _n in CAMERAS} and self.canCamera else ""
        if self._camera:
            self._subject, self._canvas, self._lips = "", "", ""
            if (not before and not self._size and self._larger()
                    and self._part("sharp").get("state") == "ready"):  # fmt: skip
                self._size, self._camera_size = "sharp", True
        elif self._camera_size:
            self._size, self._camera_size = "", False
        self._take(self._state)

    @Slot(str)
    def setCameraAmount(self, amount: str) -> None:
        """(63.3з) How far of its way the move goes: «Полностью» | three quarters | a half | a quarter."""
        self._amount = amount if amount in {k for k, _n in CAMERA_AMOUNTS} else "1"
        self._take(self._state)

    @Slot(str)
    def chooseVoice(self, url: str) -> None:
        """(57) «Под файл…»: a voice's file of this computer - the hub copies it for the job."""
        path = QUrl(url).toLocalFile() if url.startswith("file:") else url
        if not path:
            return
        if Path(path).suffix.lower() not in VOICE_FILES:
            self.app.show_error(tr("Это не звук: подойдут {formats}", formats=", ".join(f[1:] for f in VOICE_FILES)))
            return
        self._voice = str(Path(path))  # as this computer writes it
        self.setLips("file")

    @Slot(str)
    def chooseSample(self, url: str) -> None:
        """(63.3г) «Фото-образец…»: a picture of this computer of what the object is replaced with - the hub copies
        it for the job."""
        path = QUrl(url).toLocalFile() if url.startswith("file:") else url
        if not path:
            return
        if Path(path).suffix.lower() not in SAMPLE_FILES:
            self.app.show_error(tr("Это не картинка: подойдут {formats}",
                                   formats=", ".join(f[1:] for f in SAMPLE_FILES)))  # fmt: skip
            return
        self._sample = str(Path(path))  # as this computer writes it
        self._take(self._state)

    @Slot()
    def useFilmPhoto(self) -> None:
        """(63.3г) «Фото товара фильма» - the film's own photo as the sample."""
        photo = self._film_photo()
        if photo is not None:
            self._sample = str(photo)
            self._take(self._state)

    @Slot()
    def clearSample(self) -> None:
        self._sample = ""
        self._take(self._state)

    @Slot(str)
    def setWords(self, words: str) -> None:
        self._words = words[:500]
        self._take(self._state)

    @Slot(str)
    def setSpeed(self, speed: str) -> None:
        """(58) «Быстрее» | «Тщательнее» - the person's choice."""
        self._fast = speed != "careful"
        self._take(self._state)

    @Slot(float)
    def setMoment(self, share: float) -> None:
        """(56) Another moment of the video - its frame; the point clicked on the one before is no more."""
        share = min(max(float(share), 0.0), 1.0)
        if not self._target or (share == self._moment and self._frame):
            return
        self._moment, self._point = share, None
        self._outlined, self._outline_asked, self._more, self._click = False, False, [], "pick"
        self._take(self._state)
        self._fetch_frame()

    @Slot(str)
    def setClickMode(self, mode: str) -> None:
        """(63.3в) What the next click on the frame does: picks anew | adds | takes away."""
        self._click = mode if mode in {k for k, _n in CLICKS} else "pick"
        self.changed.emit()

    @Slot(float, float)
    def pick(self, x: float, y: float) -> None:
        """(56) The object clicked: where on the frame shown, shares of its width and height. (63.3б) What it picks
        is asked of the hub at once and shown on the frame (`_outline`). (63.3в) With something picked the click
        does what `clickMode` says: picks anew - the clicks before forgotten -, adds a thing to what is picked, or
        takes away; MORE_CLICKS of those at most - one more is said and not taken."""
        if not self._frame:
            return
        spot = (min(max(float(x), 0.0), 1.0), min(max(float(y), 0.0), 1.0))
        if self._click == "pick" or self._point is None:
            self._point, self._more = spot, []
        elif len(self._more) >= MORE_CLICKS:
            self.app.flash(tr("Больше щелчков не добавить: их уже {count}. Чтобы начать сначала — «Выбирает "
                              "заново».", count=MORE_CLICKS + 1))  # fmt: skip
            return
        else:
            self._more = [*self._more, (*spot, self._click == "add")]
        self._outlined, self._outline_asked = False, False
        self._take(self._state)

    def _outline(self) -> None:
        """(63.3б; DirectorIssues, problem 30) What the click picks, before the video is made: the hub's SAM 2.1
        looks at the frame clicked - seconds, on the processor - and its picture, the object as it is and the rest
        darkened, takes the frame's place. Asked once for a point, when «Выделение предмета» is here; a later ask - a
        click elsewhere, another moment - wins. Not shown - said on the frame; the click itself stays."""
        if (self._outline_asked or self._point is None or not self._frame or self._subject not in CLICKED
                or not self._target or self._part("select").get("state") != "ready"):  # fmt: skip
            return
        self._outline_asked = True
        self._asked += 1
        asked, target, share, (x, y) = self._asked, dict(self._target), self._moment, self._point
        more = tuple(self._more)  # (63.3в) what the further clicks add and take away is in the picture
        self._frame_note = tr("Смотрю, что выделится…")
        self.changed.emit()

        def got(data: bytes) -> None:
            if asked == self._asked:
                self.app.visual_view.provider.pick = data
                self._slot += 1
                self._frame, self._frame_note, self._outlined = self._slot, "", True
                self.changed.emit()

        def failed(error: Exception) -> None:
            if asked == self._asked:
                self._frame_note = tr("Не показать, что выделится: {error}", error=error)
                self.changed.emit()

        if not self.app._call(lambda: self.app.client.improve_outline(target, share, x, y, more), got, failed):
            self._frame_note = ""  # no hub: said by the window already
            self.changed.emit()

    def _fetch_frame(self) -> None:
        """The frame of the moment, from the hub - the one the engine will be given; a later ask wins."""
        self._asked += 1
        asked, target, share = self._asked, dict(self._target), self._moment
        self._frame_note = tr("Беру кадр…")
        self.changed.emit()

        def got(data: bytes) -> None:
            if asked == self._asked:
                self.app.visual_view.provider.pick = data
                self._slot += 1
                self._frame, self._frame_note = self._slot, ""
                self.changed.emit()

        def failed(error: Exception) -> None:
            if asked == self._asked:
                self._frame_note = tr("Кадр не взять: {error}", error=error)
                self.changed.emit()

        if not self.app._call(lambda: self.app.client.improve_frame(target, share), got, failed):
            self._frame_note = ""  # no hub: said by the window already
            self.changed.emit()

    def _part_call(self, call, failed: str) -> None:
        self.app._call(call, self._take, lambda e: self.app.show_error(tr(failed, error=e)))

    @Slot(str)
    def getPart(self, part: str) -> None:
        """«Скачать»: the part's program and its model, in the background (enhance.changed)."""
        self._get(part, agreed=False)

    def _get(self, part: str, *, agreed: bool) -> None:
        def failed(error: Exception) -> None:  # (62) a licence that forbids commercial use: asked first
            if not self.app.asked_licence(error, lambda: self._get(part, agreed=True)):
                self.app.show_error(tr("Не скачать: {error}", error=error))

        self.app._call(lambda: self.app.client.install_enhance(part, licence_ok=agreed), self._take, failed)

    @Slot(str)
    def stopPart(self, part: str) -> None:
        self._part_call(lambda: self.app.client.stop_enhance(part), N_("Не остановить: {error}"))

    @Slot(str)
    def removePart(self, part: str) -> None:
        """A part off the disk - asked first."""
        name = self._part(part).get("name") or part
        self.app._ask(tr("Удалить «{name}»?", name=name),
                      tr("Программа и её модель удалятся с диска. Понадобятся снова — скачаются заново."),
                      tr("Удалить"),
                      lambda yes: self._part_call(lambda: self.app.client.remove_enhance(part),
                                                  N_("Не удалить: {error}")) if yes else None)  # fmt: skip

    @Slot()
    def start(self) -> None:
        """«Улучшить»: a job into the Studio's queue - it goes on there; the sheet closes."""
        if not self.canStart:
            return
        spec: dict[str, Any] = {**self._target, "size": self._size or None, "motion": self._motion or None}
        if self._stretch and self.slowed:  # (63.3а)
            spec["stretch"] = True
        clicked = {"share": round(self._moment, 4), "x": round(self._point[0], 4),
                   "y": round(self._point[1], 4)} if self._point is not None else {}  # fmt: skip
        if clicked and self._more:  # (63.3в) the further clicks: picked too, or taken away
            clicked["more"] = [{"x": round(x, 4), "y": round(y, 4), "keep": keep} for x, y, keep in self._more]
        if self._subject == "select" and clicked:
            spec["select"] = clicked
        elif self._subject == "motion":  # (59) nothing clicked
            spec["draw"] = {"kind": "motion", "words": self._words.strip(), "fast": self._fast}
        elif self._subject in DRAWN and clicked:  # (58)
            spec["draw"] = {"kind": self._subject, "words": self._words.strip(), "fast": self._fast, **clicked}
            if self._subject == "object" and self._sample:  # (63.3г) what it is replaced with - by a picture too
                spec["draw"]["sample"] = self._sample
        elif self._canvas:
            spec["draw"] = {"kind": "edges", "canvas": self._canvas, "words": self._words.strip(), "fast": self._fast}
        if self._camera:  # (59) its words - the video's own, the hub's; (63.3з) how far - unless the whole way
            spec["camera"] = {"move": self._camera} | ({"amount": float(self._amount)} if self._amount != "1" else {})
        if self._lips == "clip":  # (57)
            spec["lips"] = {"voice": "clip"}
        elif self._lips == "file":
            spec["lips"] = {"voice": "file", "path": self._voice}

        def started(result: dict[str, Any]) -> None:
            job = result.get("job") or {}
            self.app.visual_view.queued(job)
            said = (tr("Улучшаю — ход виден в очереди «Студии»") if "from_job" in spec
                    else tr("Улучшаю — ход виден под фильмом"))  # fmt: skip
            self.app.flash(f"{said}. {job['note']}" if job.get("note") else said)  # (57) a voice longer or shorter

        self.app.call_or_fail(lambda: self.app.client.visual_improve(spec), started,
                              lambda e: self.app.show_error(tr("Не улучшить: {error}", error=e)))  # fmt: skip

    # ================= the hub's events =================

    def on_event(self, kind: str, payload: dict[str, Any]) -> None:
        if kind == "enhance.changed":  # a part's download: how far, done, stopped
            self._take(payload)
