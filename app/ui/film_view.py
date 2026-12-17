"""«Режиссёр» in the Studio (stage 50.9): a film of scenes. Left - the product's photo, the idea, the length, the shape,
«Собрать сценарий»; the centre - the scenes' cards (the clip's first frame, what happens, «Изменить», «Переснять»),
the player - a scene's clip or the joined film -, «Снять всё», «Собрать ролик», and how long is left. (51.4) «Проверять
сцены»: the director's model looks at each scene filmed - a card says what it said, and why a scene is filmed anew.
(53.6) «Звук фильма…»: the sound added when the film is joined - the narrator's voice, the music (by its description
or the user's own file) - and the parts of the engine of sound, each fetched by a click; a scene's sheet has the
narrator's line. (64.1) «Модели фильма…»: which model films the scenes, reads the narrator's lines, makes the music and
the scenes' sounds - each «Авто» or one of those there are, fetched there too. (64.2) Of «Авто» it is said what was
taken and why - the director's word or the hub's -, and which voice, not on this computer, would read this film better.
(64.12) A new film is asked about first: is it heard, and in what language the narrator speaks (`soundAnswer`). Its
length is any number of seconds, typed (`length`), or none - the director says it; «Совет режиссёра» (`advise`) - how it
would make the film, a row for each thing, taken one by one or all at once (`advice`).

The hub does it all (hub/director.py): this asks and shows. A film's changes come with `film.changed`. A scene's clip
is a video of the Studio's: its step, its time and its MP4 for the player are the Studio view's
(app/ui/visual_view.py), whose jobs' and video models' changes are this view's too - not its form's (Д9.6). This
view's own form - its idea typed letter by letter, the music's words - rings its own signal, not the whole view (Д9.7).
"""

from __future__ import annotations

import shutil
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot

from common import spoken, tongues
from common.i18n import N_, decimal, tr
from common.picture_sizes import FILM_SECONDS, can_film, clip_of, film_model, scene_modes, video_size
from common.plain_errors import plain

from ..hub_client import HubClient, HubError
from .enhance_view import improvement
from .install_view import gb, part_loading
from .link_files import LinkFiles, coming
from .models import ITEM_ROLES, RowModel
from .visual_view import (
    CARD_FLASH_MS,
    CHIP_S,
    SOUND_WORDS,
    STATUS,
    WAITS_CHAT,
    card_taken,
    improving,
    seconds_text,
    still_of,  # fmt: skip
    too_long,
)

if TYPE_CHECKING:
    from .controller import Controller

KINDS = [("manual", N_("Вручную")), ("director", N_("Режиссёр"))]
# (64.12) the first question of a film: is it heard? With a narrator, with sounds and music alone, or silent
ANSWERS = [("voice", N_("С диктором")), ("sounds", N_("Без слов")), ("none", N_("Без звука"))]
ADVICE = {"length": N_("Длительность"), "shape": N_("Форма кадра"), "voice": N_("Голос диктора"),
          "music": N_("Музыка"), "subtitles": N_("Субтитры"), "idea": N_("Идея подробнее")}  # fmt: skip
SHAPE_NAMES = [("wide", N_("Широкая")), ("tall", N_("Высокая")), ("square", N_("Квадрат"))]
SCENE_MODES = {"picture": N_("по фото"), "continue": N_("продолжение"), "frames": N_("к фото"),
               "text": N_("по описанию")}  # fmt: skip
SCENE_LENGTHS = [("2", N_("2 с")), ("3", N_("3 с")), ("4", N_("4 с")), ("5", N_("5 с"))]
# a Mac's chip (64.8; the hub's director.CHIP): a film of four scenes of two seconds at most, each filmed for minutes
CHIP_FILM_S = int(4 * CHIP_S)
CHIP_NOTE = N_("На Mac — до четырёх сцен по 2 секунды. Каждая снимается несколько минут, и Mac в это время занят.")
JOINTS = [("cut", N_("Встык")), ("fade", N_("Плавно"))]
RETAKES = [("yes", N_("Переснимать брак")), ("no", N_("Только отмечать"))]  # (63.1г) what the look does with a bad take
# (63.1к) what is done with the joined film by itself: «Улучшить ролик» with these - the hub's `after`
# the names are short: the four stand in one row of the navigator
AFTERS = [("", N_("Как есть")), ("sharp", N_("Больше ×2")), ("fps60", N_("60 к/с")), ("both", N_("Оба"))]
AFTER = {"": {}, "sharp": {"size": "sharp"}, "fps60": {"motion": "fps60"},
         "both": {"size": "sharp", "motion": "fps60"}}  # fmt: skip
MUSICS = [("", N_("Нет")), ("made", N_("По описанию")), ("file", N_("Свой файл"))]  # (53.6) the film's music
LEVEL_DB = (-12.0, 12.0)  # (63.2а) how far a level of the film's mix goes from the usual, dB: as the hub's
# (63.2в) the narrator's pace, of the voice's own: the hub keeps the number (films.voice_tempo)
TEMPOS = [("0.9", N_("Медленнее")), ("1", N_("Как читает")), ("1.1", N_("Быстрее"))]
SAY_CPS = 12.0  # (63.2г) characters a second the narrator's voices read: the hub's audio_cpp.SPEECH_CPS
SAY_OVER_S = 0.5  # a line read this much longer than its scene goes is said in the scene's sheet
FADE_S = 0.5  # «Плавно»: a cross-fade at each joint
# (63.5) what of a film comes by a link: what the hub fetches it as (its limit), the words while it comes and when not
LINKED = {"photo": ("picture", N_("Скачиваю фото"), N_("Фото по ссылке не скачалось: {why}")),
          "music": ("music", N_("Скачиваю музыку"), N_("Музыка по ссылке не скачалась: {why}"))}  # fmt: skip
BUSY = ("writing", "filming", "joining")
# (64.1) what of a film is made by a model of the person's choice: its name on a switch, in a line, the film's field of
# the choice and the hub's name for it in a request
MADE = [("video", N_("Видео"), N_("видео: {name}")), ("voice", N_("Голос"), N_("голос: {name}")),
        ("music", N_("Музыка"), N_("музыка: {name}")), ("effects", N_("Звуки"), N_("звуки сцен: {name}"))]  # fmt: skip
MODEL_FIELD = {"video": "model_id", "voice": "voice_model", "music": "music_model", "effects": "effects_model"}
APPEARANCE_CHARS = 800  # (64.0д) the hub's own limit of «Облик ролика» (hub/director.py, TEXT_CHARS)


def length_text(seconds: float) -> str:
    """A scene's length: «4 с», «4,7 с»."""
    whole = round(seconds)
    return tr("{seconds} с", seconds=whole if abs(seconds - whole) < 0.05 else f"{seconds:.1f}".replace(".", ","))


def left_text(seconds: float) -> str:
    """How long is left, roughly: «меньше минуты», «3 мин», «1 ч 5 мин»."""
    minutes = round(seconds / 60)
    if minutes < 1:
        return tr("меньше минуты")
    if minutes < 60:
        return tr("{minutes} мин", minutes=minutes)
    return tr("{hours} ч {minutes} мин", hours=minutes // 60, minutes=minutes % 60)


def between_text(least: float, most: float) -> str:
    """(64.5) «≈ 6-12 мин»: how long something is going to take, at least and at most; one figure when they are one."""
    low, high = round(least / 60), round(most / 60)
    if low == high or high < 1:
        return "≈ " + left_text(most)
    if high < 60:
        return tr("≈ {least}–{most} мин", least=max(1, low), most=high) if high > 1 else "≈ " + left_text(most)
    return tr("≈ от {least} до {most}", least=left_text(least), most=left_text(most))


class FilmView(QObject):
    changed = Signal()
    scenesChanged = Signal()  # the cards alone: a list given anew takes the row back to its start
    partsChanged = Signal()  # the parts of the engine of sound alone: their rows are not built anew at each change
    # (Design.md, Д9.1) what shows the shooting's progress - its words, its percent, the improved videos' rows - alone:
    # a scene's step re-reads those, not the whole «Режиссёр» (its menus, its cards, its sound). Every `changed` rings
    # it too: they read the film's state as well
    progressChanged = Signal()
    # (Design.md, Д9.7) the form's own fields - the film's idea, typed letter by letter, the music's words - and what
    # only they change, whether «Собрать сценарий» may be pressed, alone: a letter re-reads those, not the whole
    # «Режиссёр» (some 140 getters a letter, its scenes' cards built anew). Every `changed` rings it too: a film
    # opened brings its own idea, and `canWrite` reads the film's state and who writes the script
    formChanged = Signal()
    # (64.12) the form's smaller parts, each alone for the same reason: the length typed; why «Собрать сценарий» may not
    # be pressed; what of the director's advice is taken (its rows are built anew with the list)
    lengthChanged = Signal()
    needChanged = Signal()
    adviceChanged = Signal()
    appearanceChanged = Signal()  # (64.0д) «Облик ролика» as it is typed, alone - as the form's own fields (Д9.7)
    linkChanged = Signal()  # (63.5) «По ссылке…» alone: how far its file has come - not read at each letter typed

    def __init__(self, app: Controller):
        super().__init__(app)
        self.app = app
        self.studio = app.visual_jobs  # (66.8) what every Studio shares
        # (Design.md, Д9.6) of the Studio, what this view reads alone: its jobs - a scene's job's state, its MP4 made,
        # the times its videos took, the improved videos - and its video models. Not its form: each letter typed in
        # its description, each switch, re-read the whole «Режиссёр» and built its scenes' cards anew
        self.studio.jobsChanged.connect(self.changed.emit)
        self.studio.videoModelsChanged.connect(self.changed.emit)
        self._chip = False  # (64.8) a Mac's chip, as the form was told of it last
        app.statusChanged.connect(self._chip_changed)
        self.studio.stepped.connect(self.progressChanged)  # a scene's step, an improved video's (Д9.1)
        app.modelChanged.connect(self.changed.emit)  # the models that may write the script
        self.changed.connect(self._sync_cards)
        self.changed.connect(self._sync_parts)
        self.changed.connect(self.progressChanged)
        self.changed.connect(self.formChanged)
        self.changed.connect(self.lengthChanged)
        self.changed.connect(self.needChanged)
        self.changed.connect(self.adviceChanged)
        self.changed.connect(self.appearanceChanged)
        # (step О5 б) the improved videos' rows change in place: a list handed to the view whole made every row anew
        # at each step of the Studio's queue
        self.improved_model = RowModel(self, ITEM_ROLES)
        self.progressChanged.connect(self._follow_improved)
        self._load_errors: dict[str, str] = {}  # (step О6) what the hub refused at the last `load`: «films», «sound»
        self._films: list[dict[str, Any]] = []
        self._film: dict[str, Any] = {}  # the film open; {} - a new one, not begun in the hub
        self._idea = ""
        self._length = ""  # (64.12) seconds, as they are typed; "" - the director says how long the film is
        self._answered = False  # (64.12) the person has said whether the film is heard; one begun has its answer
        self._unheard: dict[str, Any] = {}  # what «Без звука» took away: back with another answer
        self._held = False  # (64.12) «Без слов» was answered, and what was heard then is switched off since
        self._shape = "wide"
        self._photo: dict[str, str] = {}  # a photo chosen, not sent yet: {png: base64, shown: url}
        self._linking: dict[str, str] = {}  # (63.5) «По ссылке…»: what the hub is fetching - {key, what, text}
        self._no_photo = False  # the film's photo taken away, not sent yet
        self._joint = "cut"
        self._checks = True  # «Проверять сцены» of a film not begun yet; one begun has its own
        self._retakes = True  # (63.1г) «Переснимать брак», the same way
        self._director = ""  # «Сценарий пишет» of a film not begun yet: a model, "" - the role's
        self._sound = True  # «Со звуком» (52.6), the same way
        # (53.6) the added sound of a film not begun yet: the narrator's voice, the music - its kind, its
        # description, the user's own file (a path: sent once the film is begun)
        self._voice, self._music, self._music_words, self._music_path = "", "", "", ""
        self._music_db, self._effects_db = 0.0, 0.0  # (63.2а) the mix's levels of a film not begun yet
        self._tempo = 1.0  # (63.2в) the narrator's pace of a film not begun yet
        self._tone = ""  # (64.7) and its tone
        self._language = ""  # (64.11) and the language it reads in; "" - the idea's
        self._wait: dict[str, Any] = {}  # (64.5) {shoot, join}: how long the film open is going to take, by the hub
        self._wait_of: tuple[Any, ...] = ()  # the film, as it was, that this is of
        self._subtitles = False  # (63.2з) the narrator's lines as subtitles, of a film not begun yet
        self._bed_words = ""  # (63.2ж) the sound of the surroundings under the whole film, the same way
        self._appearance = ""  # (64.0д) «Облик ролика» as it is typed: the film's own, or a change not saved yet
        # (63.2б) the films' music made to be heard before the join: film -> (the words it is made by, its file)
        self._tunes: dict[str, tuple[str, str, str]] = {}  # and (64.1) the model that made it
        self._sounds: dict[str, Any] = {}  # the engine of sound and its parts, as the hub has them (/v1/sound)
        self._parts: list[dict[str, Any]] = []  # «Звук фильма…»: each part as the model that makes it for this film
        self._part_models: list[dict[str, Any]] = []  # (64.1) every model of sound: «Установки» lists them
        # (64.1) «Модели фильма…» of a film not begun yet: part -> its model, "" - «Авто»; and the part being chosen
        self._picked = dict.fromkeys(MODEL_FIELD, "")
        self._model_part = "video"
        self.model_rows = RowModel(self, ITEM_ROLES)  # its rows change in place: a download's every step is a change
        self.changed.connect(self._follow_models)
        self._shown = 0  # the scene in the player; 0 - the joined film
        self._run: set[int] = set()  # the scenes of the shooting going on: «ещё ≈» counts them
        self._asking = False  # a request of this view's is on its way
        self._cards: list[dict[str, Any]] = []
        # (the Studio's audit, Б19) the list of films being read - how many requests are on their way -, and what
        # came meanwhile (id -> the film, None: deleted): newer than what such a request read
        self._listing = 0
        self._came: dict[str, dict[str, Any] | None] = {}

    # ================= for QML =================

    @Property(bool, notify=changed)
    def available(self) -> bool:
        """A film is filmed by a video model: without one there is nothing to switch to."""
        return bool(self.studio.video_models())

    @Property(list, notify=changed)
    def kinds(self) -> list:
        return [{"id": k, "name": tr(n)} for k, n in KINDS]

    @Property(str, notify=changed)
    def kind(self) -> str:
        """«Вручную» or «Режиссёр» of the Studio the window serves - (66.8) each area of the Studio has its own, and
        «Режиссёр» is shown in one of them at a time (`VisualView.setKind`)."""
        return self.app.visual_view.kind

    @Property(str, notify=formChanged)
    def idea(self) -> str:
        return self._idea

    # ---- (64.12) is it heard, and how long is it ----

    def _bounds(self) -> tuple[int, int]:
        """(64.12) A film's length, seconds, at least and at most; (64.8) a Mac's chip films four scenes of 2 s."""
        return (FILM_SECONDS[0], CHIP_FILM_S) if self.studio.on_chip else FILM_SECONDS

    def _fitting(self, length: str) -> str:
        """The length a film keeps - written before, or on another computer - but for one longer than a Mac's chip
        films (64.8): the longest it does. "" - the director says it, here too."""
        high = self._bounds()[1]
        return str(high) if self.studio.on_chip and length.isdecimal() and int(length) > high else length

    def _chip_changed(self) -> None:
        """The hub's first status says what computer it is: the form's length is bounded by it."""
        if self.studio.on_chip != self._chip:
            self._chip = self.studio.on_chip
            wrong = self._seconds() is None
            self._length = self._fitting(self._length)
            self.lengthChanged.emit()
            if wrong != (self._seconds() is None):
                self.formChanged.emit()
                self.needChanged.emit()

    @Property(list, notify=changed)
    def soundAnswers(self) -> list:
        return [{"id": k, "name": tr(n)} for k, n in ANSWERS]

    @Property(str, notify=changed)
    def soundAnswer(self) -> str:
        """The film's first question, «Нужен ли звук?»: voice - with a narrator, sounds - sounds and music alone, none -
        silent; "" - a new film nobody has answered it of. Read off the film's sound itself. Its last sound switched
        off by its own switch, the answer stays «Без слов» (`_held`): the person may be on the way to a film with
        music alone, and the switch would go from under the mouse."""
        if not self.hasFilm and not self._answered:
            return ""
        if self.voice:
            return "voice"
        return "sounds" if self._audible() or self._held else "none"

    def _audible(self) -> bool:
        """Something but a narrator is heard in the film."""
        return bool(self.sound or self.music or self.bedWords)

    @Property(str, notify=changed)
    def soundAnswerNote(self) -> str:
        """What the answer means for the film; of a film not asked yet - why it is asked first."""
        if self.soundAnswer == "sounds" and not self._audible():
            return tr("Сейчас в ролике ничего не слышно: включите звуки сцен или выберите музыку в «Звук фильма…».")
        return tr({"": N_("С этого начинается ролик: от звука зависят сценарий и длительность."),
                   "voice": N_("Диктор читает текст, который напишет режиссёр. Под ним — музыка и звуки сцен."),
                   "sounds": N_("Без речи: только звуки сцен и музыка, если её выбрать."),
                   "none": N_("Ролик совсем без звука.")}[self.soundAnswer])  # fmt: skip

    @Property(list, notify=changed)
    def soundNeeds(self) -> list:
        """The parts of sound this answer needs and this computer has not: a voice that knows the narrator's language
        and who checks its words in it; the maker of the scenes' sounds, for a video model that films without."""
        answer, wanted = self.soundAnswer, set()
        if answer == "voice":
            wanted = {"voice", self._hears()}
        elif answer == "sounds" and self.sound and not self._films_sound():
            wanted = {"effects"}
        tongue, rows = self._tongue(), []
        for part in self._parts:
            if part["id"] not in wanted:
                continue
            now = self._sound_model(part["id"])
            if part["id"] == "voice" and tongue and tongue not in (now.get("languages") or (tongue,)):
                now = next((m for m in self._sound_models("voice") if tongue in (m.get("languages") or ())), now)
            if now and now["state"] != "ready":
                rows.append({**self._model_row(now), "id": part["id"], "model": now["id"],
                             "name": f"{part['name']} — {now['name']}: {now['about']}"})  # fmt: skip
        return rows

    def _hold(self, answered: dict[str, Any] | None = None) -> None:
        """A switch of the film's sound is about to be turned: the answer of a film that is heard stays, whatever is
        left of its sounds (`soundAnswer`); with another answer (`answered`) it does not."""
        self._held = not answered and self.soundAnswer in ("voice", "sounds")

    def _tongue(self) -> str:
        """The language the narrator reads this film in, as far as it is known; "" - it is not."""
        scenes = [s.get("say") or "" for s in self._scenes()]
        return tongues.of_film(self._film.get("idea") or "" if self.hasFilm else self._idea, scenes,
                               self.narratorLanguage)  # fmt: skip

    def _hears(self) -> str:
        """The part that checks the narrator's words by ear in its language; "" - nothing here hears it."""
        told = {t["id"]: t.get("hears", "") for t in self._sounds.get("tongues") or []}
        return told.get(self._tongue(), "")

    @Slot(str)
    def setSoundAnswer(self, answer: str) -> None:
        """«Нужен ли звук?»: with a narrator - the voice it had, else the first; silent - no voice, no music, no sounds,
        and all of them back with another answer. A film begun is told at once; scenes filmed with sound already - the
        person says whether they are filmed anew, as of «Звуки сцен»."""
        was = self.soundAnswer
        if answer not in dict(ANSWERS) or answer == was or self.busy:
            return
        fields: dict[str, Any] = {}
        if answer == "none":
            self._unheard = {"music": self.music, "bed_words": self.bedWords, "voice": self.voice}
            fields = {"voice": "", "music": "", "bed_words": ""}
        else:
            if was == "none":
                fields = {k: v for k, v in self._unheard.items() if v and k != "voice"}
            voices = [v["id"] for v in self._sounds.get("voices") or []]
            named = self.voice or self._unheard.get("voice") or next(iter(voices), "ryan")
            fields["voice"] = named if answer == "voice" else ""
        sound = self.sound if was in ("voice", "sounds") and answer != "none" else answer != "none"
        if answer == "sounds" and not (sound or self.music or self.bedWords):
            sound = True  # a film of no words, its scenes' sounds off and no music, would be silent
        self._answered, self._held = True, False
        if not self.hasFilm:
            self._voice, self._music = fields.get("voice", self._voice), fields.get("music", self._music)
            self._bed_words, self._sound = fields.get("bed_words", self._bed_words), sound
            self.changed.emit()
        elif sound != self.sound:
            self._ask_sound(sound, fields)
        else:
            self._tell(fields, N_("Звук не переключить: {error}"))

    @Property(str, notify=lengthChanged)
    def length(self) -> str:
        """The film's length as it is typed, seconds; "" - the director says it."""
        return self._length

    def _seconds(self) -> int | None:
        """The length typed: 0 - left to the director; None - not a film's length."""
        if not self._length:
            return 0
        seconds, (low, high) = int(self._length) if self._length.isdecimal() else 0, self._bounds()
        return seconds if low <= seconds <= high else None

    @Property(bool, notify=lengthChanged)
    def lengthWrong(self) -> bool:
        return self._seconds() is None

    @Property(int, notify=lengthChanged)
    def longest(self) -> int:
        return self._bounds()[1]

    @Property(str, notify=lengthChanged)
    def lengthNote(self) -> str:
        """Under «Длительность»: what it may be, who says it when it is not typed, how long it takes to film here.
        (64.8) On a Mac's chip - why its film is short, unless the time to film it is known."""
        seconds, (low, high) = self._seconds(), self._bounds()
        chip = self.studio.on_chip
        if seconds is None:
            return tr(CHIP_NOTE) if chip else tr("Ролик — от {low} до {high} секунд.", low=low, high=high)
        if not seconds:
            usual = tr("От {low} до {high} секунд, любое число. Пусто — длительность назовёт режиссёр по вашей идее.",
                       low=low, high=high)  # fmt: skip
            return tr(CHIP_NOTE) if chip else usual
        took = self._video_times()
        if not took or not any(frames for _t, frames in took):
            return tr(CHIP_NOTE) if chip else tr("От {low} до {high} секунд, любое число.", low=low, high=high)
        work = sum(t for t, _f in took) / sum(f for _t, f in took) * self._fps() * seconds
        return tr("Снимать такой ролик здесь — ≈ {time}, без пересъёмок.", time=left_text(work))

    @Slot(str)
    def setLength(self, length: str) -> None:
        """«Длительность», as it is typed: the form's own, as the idea is."""
        length = "".join(length.split())
        if length != self._length:
            wrong, self._length = self._seconds() is None, length
            self.lengthChanged.emit()
            if wrong != (self._seconds() is None):
                self.formChanged.emit()  # whether «Собрать сценарий» may be pressed
                self.needChanged.emit()
            if self._film.get("advice"):
                self.adviceChanged.emit()

    @Slot(int)
    def stepLength(self, by: int) -> None:
        """«−» and «+» beside the length: a second less or more; from nothing typed - from a usual film's length."""
        (low, high), seconds = self._bounds(), int(self._length) if self._length.isdecimal() else 15 - by
        self.setLength(str(min(high, max(low, seconds + by))))

    @Property(str, notify=needChanged)
    def needText(self) -> str:
        """Why «Собрать сценарий» may not be pressed yet, the first thing that is missing; "" - it may, or the film is
        at work."""
        if self.busy:
            return ""
        if not self.soundAnswer:
            return tr("Сначала ответьте, нужен ли ролику звук.")
        if not self._idea.strip():
            return tr("Напишите, о чём ролик.")
        if self.lengthWrong:
            low, high = self._bounds()
            return tr("Ролик — от {low} до {high} секунд.", low=low, high=high)
        return "" if self._writer() else tr("Выберите модель, которая напишет сценарий.")

    # ---- (64.12) what the director advises ----

    @Property(bool, notify=changed)
    def advising(self) -> bool:
        return bool(self._film.get("advising"))

    @Property(str, notify=adviceChanged)
    def adviseText(self) -> str:
        return tr("Спросить ещё раз") if self.advice else tr("Совет режиссёра")

    def _taken(self, aspect: str, value: Any) -> bool:
        """Whether the film is already as this advice says."""
        if aspect == "length":
            return self._length == str(value)
        if aspect == "idea":
            return " ".join(self._idea.split()) == value
        if aspect == "music":
            return self.music == "made" and self.musicWords == value if value else not self.music
        return {"shape": self._shape, "voice": self.voice, "subtitles": self.subtitles}[aspect] == value

    @Property(list, notify=adviceChanged)
    def advice(self) -> list:
        """The director's advice, a row for each thing: {id, name, value - in words, why, taken - the film is so
        already}. What is no more of this film - a voice of one without a narrator - is left out."""
        told, rows = self._film.get("advice") or {}, []
        for aspect, name in ADVICE.items():
            said = told.get(aspect) or {}
            if "value" not in said or (aspect in ("voice", "subtitles") and not self.voice) or (
                    aspect == "music" and self.soundAnswer == "none"):  # fmt: skip
                continue
            value = said["value"]
            if aspect == "length":
                words = length_text(value)
            elif aspect == "shape":
                words = tr(dict(SHAPE_NAMES)[value])
            elif aspect == "voice":
                words = next((v["name"] for v in self._sounds.get("voices") or [] if v["id"] == value), value)
            elif aspect == "subtitles":
                words = tr("нужны") if value else tr("не нужны")
            else:  # the music's words are English, as its model wants them: what they mean is said beside
                words = said.get("said") or value or tr("не нужна")
            rows.append({"id": aspect, "name": tr(name), "value": words, "why": said.get("why") or "",
                         "taken": self._taken(aspect, value)})  # fmt: skip
        return rows

    @Property(bool, notify=adviceChanged)
    def adviceLeft(self) -> bool:
        """Something of the advice is not taken: «Принять всё» has what to do."""
        return any(not row["taken"] for row in self.advice)

    @Slot()
    def advise(self) -> None:
        """«Совет режиссёра»: the film begun, or its own changed, and the director asked how it would make it. Nothing
        is changed by itself."""
        if self.canWrite:
            self._send(lambda client, film_id: client.advise_film(film_id), N_("Совет не получить: {error}"))

    @Slot(str)
    def takeAdvice(self, aspect: str) -> None:
        """«Принять» of one row; "" - of all that are not taken yet. What the film itself has is told to the hub in one
        request, the form's own - the length, the shape, the idea - goes with «Собрать сценарий»."""
        told, fields = self._film.get("advice") or {}, {}
        if self.busy:
            return
        for row in self.advice:
            if row["taken"] or aspect not in ("", row["id"]):
                continue
            value = told[row["id"]]["value"]
            if row["id"] == "length":
                self._length = str(value)
            elif row["id"] == "idea":
                self._idea = value
            elif row["id"] == "shape":
                self._shape = value
            elif row["id"] == "music":
                fields |= {"music": "made", "music_words": value} if value else {"music": ""}
            else:
                fields[row["id"]] = value
        if fields:
            self._tell(fields, N_("Совет не принять: {error}"))
        else:
            self.changed.emit()

    def _tell(self, fields: dict[str, Any], failed: str) -> None:
        """The film begun told what of it has changed, in one request."""
        film_id = self._film["id"]
        self._request(lambda: self.app.client.update_film(film_id, fields), failed)

    @Property(list, notify=changed)
    def shapes(self) -> list:
        return [{"id": k, "name": tr(n)} for k, n in SHAPE_NAMES]

    @Property(str, notify=changed)
    def shape(self) -> str:
        return self._shape

    def _photo_file(self) -> Path | None:
        """The film's photo as the hub keeps it (data/media, this computer), unless taken away here."""
        name = "" if self._no_photo else self._film.get("photo", "")
        path = self.app.paths.media / name if name else None
        return path if path is not None and path.is_file() else None

    @Property(bool, notify=changed)
    def hasPhoto(self) -> bool:
        return bool(self._photo) or self._photo_file() is not None

    @Property(str, notify=changed)
    def photoSource(self) -> str:
        if self._photo:
            return self._photo["shown"]
        path = self._photo_file()
        return QUrl.fromLocalFile(str(path)).toString() if path is not None else ""

    @Property(float, notify=changed)
    def photoFrame(self) -> float:
        """(DirectorIssues: problem 268, recommendation Т50) The film's frame, its width to its height, as its video
        model films the shape chosen: the engine crops the photo to it, and the form shows what is left of it."""
        width, height = video_size(self.shape, False, clip_of((self._model() or {}).get("clip")))
        return width / height

    @Property(bool, notify=changed)
    def hasFilm(self) -> bool:
        return bool(self._film.get("id"))

    @Property(list, notify=changed)
    def filmChoices(self) -> list:
        """The films, the newest first, and a new one before them."""
        new = {"id": "", "name": tr("Новый ролик"), "note": "", "icon": "plus", "selected": not self.hasFilm}
        return [new, *({"id": f["id"], "name": " ".join(f["idea"].split())[:60],
                        "selected": f["id"] == self._film.get("id"),
                        "note": tr("{seconds} с · сцен: {scenes}", seconds=f["seconds"], scenes=len(f["scenes"]))
                        if f["seconds"] else tr("сценария ещё нет")}
                       for f in self._films)]  # fmt: skip

    @Property(str, notify=changed)
    def filmName(self) -> str:
        return " ".join(self._film["idea"].split())[:40] if self.hasFilm else tr("Новый ролик")

    def _scenes(self) -> list[dict[str, Any]]:
        return self._film.get("scenes") or []

    @Property(bool, notify=changed)
    def busy(self) -> bool:
        return self._asking or self._film.get("status") in BUSY

    @Property(str, notify=changed)
    def state(self) -> str:
        """draft, writing, ready, filming, joining; "" - a film not begun."""
        return self._film.get("status", "")

    @Property(bool, notify=formChanged)
    def canWrite(self) -> bool:
        return (bool(self._idea.strip()) and not self.busy and bool(self._writer())
                and (self._answered or bool(self._film)) and self._seconds() is not None)  # fmt: skip

    # ---- who writes the script («Стабилизация» 2026-11-27: «во вкладке "Режиссёр" … нет выбора роли») ----

    @Property(str, notify=changed)
    def director(self) -> str:
        """The model this film's script is written by; "" - the role «Режиссёр»'s."""
        return str(self._film.get("director") or "") if self.hasFilm else self._director

    def _writer(self) -> str:
        """Who writes it now: the film's model while it is offered, else the role's; "" - nobody."""
        chosen = self.director
        return chosen if chosen in self.app.models else self.app.role_model("director")

    @Property(bool, notify=changed)
    def translates(self) -> bool:
        """(64.7; DirectorIssues, problem 215) Whether what the engine of sound is to make may be described in any
        language: the director's model puts it into English (63.2к). With none the fields ask for English."""
        return bool(self._writer())

    @Property(bool, notify=changed)
    def soundTranslates(self) -> bool:
        """The same of a scene's sound: the one the video model films goes to it as it is written."""
        return self.translates and not self._films_sound()

    @Property(str, notify=changed)
    def directorName(self) -> str:
        writer = self._writer()
        return (self.app.models.get(writer) or {}).get("name") or writer if writer else tr("модель не выбрана")

    @Property(list, notify=changed)
    def directorItems(self) -> list:
        """«Сценарий пишет»: the role's model first, then every model offered (Claude Code - an agent - not)."""
        role = self.app.role_model("director")
        named = (self.app.models.get(role) or {}).get("name", "")
        chosen = self.director if self.director in self.app.models else ""
        # (Д16.3) no check of its own beside the chosen one's, and «не выбрана» said once: the name says it
        items = [{"id": "", "name": tr("Как в «Ролях»: {name}", name=named or tr("не выбрана")), "icon": "layers",
                  "note": tr("модель роли «Режиссёр»") if named else tr("выбирается в «Модели» → «Роли»"),
                  "selected": not chosen}]  # fmt: skip
        for model_id, model in self.app.models.items():
            if model.get("provider") == "claude-code" or not model.get("enabled", True):
                continue
            sees = (model.get("capabilities") or {}).get("vision")
            items.append({"id": model_id, "name": model.get("name") or model_id,
                          "icon": "cloud" if model.get("locality") == "cloud" else "cpu",
                          "note": tr("видит картинки") if sees else "", "selected": chosen == model_id})  # fmt: skip
        return items

    @Property(str, notify=changed)
    def directorNote(self) -> str:
        if not self._writer():
            return tr("Выберите модель, которая напишет сценарий: ей уходят идея и фото товара. Снимает модель видео "
                      "— сцена за сценой.")  # fmt: skip
        cloud = (self.app.models.get(self._writer()) or {}).get("locality") == "cloud"
        return tr("Модели уходят идея и фото товара{where}. Снимает модель видео — сцена за сценой.",
                  where=tr(" — в облако") if cloud else "")  # fmt: skip

    @Slot(str)
    def setDirector(self, model_id: str) -> None:
        """«Сценарий пишет»: a model, or "" - the role's. A film begun is told at once: its next script, and the look
        at each scene filmed (51.4), are that model's."""
        if (model_id and model_id not in self.app.models) or model_id == self.director or self.busy:
            return
        self._director = model_id
        if self.hasFilm:
            film_id = self._film["id"]
            self._request(lambda: self.app.client.update_film(film_id, {"director": model_id}),
                          N_("Модель сценария не выбрать: {error}"))  # fmt: skip
        else:
            self.changed.emit()

    @Property(str, notify=changed)
    def writeText(self) -> str:
        return tr("Переписать сценарий") if self._scenes() else tr("Собрать сценарий")

    @Property(bool, notify=changed)
    def hasScenes(self) -> bool:
        return bool(self._scenes())

    @Property(bool, notify=changed)
    def canShoot(self) -> bool:
        return not self.busy and any(s["status"] != "done" for s in self._scenes())

    @Property(str, notify=changed)
    def shootText(self) -> str:
        """«Снять всё» - or, some scenes filmed already, «Продолжить»."""
        return tr("Продолжить") if any(s["status"] == "done" for s in self._scenes()) else tr("Снять всё")

    @Property(bool, notify=changed)
    def canJoin(self) -> bool:
        scenes = self._scenes()
        return not self.busy and bool(scenes) and all(s["status"] == "done" for s in scenes)

    def _joined(self) -> Path | None:
        name = self._film.get("file", "")
        path = self.app.paths.media / name if name else None
        return path if path is not None and path.is_file() else None

    @Property(bool, notify=changed)
    def joined(self) -> bool:
        return self._joined() is not None

    @Property(list, notify=changed)
    def joints(self) -> list:
        return [{"id": k, "name": tr(n)} for k, n in JOINTS]

    @Property(str, notify=changed)
    def joint(self) -> str:
        return self._joint

    @Property(list, notify=changed)
    def afterChoices(self) -> list:
        return [{"id": k, "name": tr(n)} for k, n in AFTERS]

    @Property(str, notify=changed)
    def after(self) -> str:
        """(63.1к) What the film's joined video is improved by, by itself: "" - nothing, "sharp" - twice as large,
        "fps60" - smoother, "both". An improvement chosen past this window (another size) reads as nothing."""
        kept = {k: v for k, v in (self._film.get("after") or {}).items() if v}
        return next((choice for choice, spec in AFTER.items() if spec == kept), "")

    @Property(bool, notify=changed)
    def checks(self) -> bool:
        """«Проверять сцены» (51.4): the director's model looks at each scene filmed; one not good is filmed anew."""
        return bool(self._film.get("checks", self._checks)) if self.hasFilm else self._checks

    @Property(list, notify=changed)
    def retakeChoices(self) -> list:
        return [{"id": k, "name": tr(name)} for k, name in RETAKES]

    @Property(str, notify=changed)
    def retakes(self) -> str:
        """(63.1г) What the look does with a take that is not good: «Переснимать брак» ("yes") or «Только отмечать»
        ("no") - then nothing is filmed twice."""
        on = bool(self._film.get("retakes", self._retakes)) if self.hasFilm else self._retakes
        return "yes" if on else "no"

    @Property(str, notify=progressChanged)
    def checksTime(self) -> str:
        """(63.1г; DirectorIssues, problem 3) What the look's retakes cost, said under its switch: how many there
        were and how long they took - or, before any, how long one more take of a scene is. "" - nothing is known,
        or the look films nothing anew."""
        if not self.checks:
            return ""
        scenes = self._scenes()
        again = [(s["tries"], s.get("takes") or []) for s in scenes if s.get("tries")]
        if again:  # a scene's retakes are the last of its takes, as many as it was filmed anew
            took = sum(float(t.get("took") or 0) for tries, takes in again for t in takes[-tries:])
            count = sum(tries for tries, _takes in again)
            if took >= 1:
                return tr("Пересъёмок: {count} · они добавили ≈ {time}", count=count, time=left_text(took))
            return tr("Пересъёмок: {count}", count=count)
        if self.retakes == "no" or not scenes:
            return ""
        took = [(float(s["took"]), int(s["frames"])) for s in scenes if s.get("took") and s["status"] == "done"]
        took = took or self._video_times()
        if not took:
            return ""
        one = sum(t for t, _f in took) / sum(f for _t, f in took) * sum(s["frames"] for s in scenes) / len(scenes)
        return tr("Каждая пересъёмка сцены — ещё ≈ {time}", time=seconds_text(one) if one < 60 else left_text(one))

    def _films_sound(self) -> bool:
        return bool((self._model() or {}).get("sound"))

    def _part_ready(self, part: str) -> bool:
        return self._sound_model(part).get("state") == "ready"

    @Property(bool, notify=changed)
    def canSound(self) -> bool:
        """Whether the film's scenes can have sound: its video model films it (52.6) - or the engine of sound makes
        it for a scene filmed without («Звуки сцен» installed, 53.6)."""
        return self._films_sound() or self._part_ready("effects")

    @Property(bool, notify=changed)
    def sound(self) -> bool:
        """«Со звуком» (52.6): the scenes are filmed with sound, the director says what is heard in each."""
        return bool(self._film.get("sound", self._sound)) if self.hasFilm else self._sound

    @Property(str, notify=changed)
    def soundNote(self) -> str:
        """What «Со звуком» does - by who makes the scenes' sound."""
        if self._films_sound():
            return tr("Модель видео снимает сцены со звуком. Что слышно в сцене, пишет режиссёр; поправить — "
                      "«Изменить» у сцены. Если сцены уже сняты, выключатель спросит, переснять ли их.")  # fmt: skip
        return tr("Модель видео снимает без звука — звук каждой сцены делается по её «что слышно», когда ролик "
                  "собирается. Что слышно, пишет режиссёр; поправить — «Изменить» у сцены.")  # fmt: skip

    # ---- the added sound (53.6): the narrator, the music, the parts of the engine ----

    @Property(str, notify=changed)
    def voice(self) -> str:
        """The narrator's voice; "" - the film has no narrator."""
        return self._film.get("voice") or "" if self.hasFilm else self._voice

    @Property(list, notify=changed)
    def voiceChoices(self) -> list:
        now = self.voice
        none = {"id": "", "name": tr("Без диктора"), "note": "", "selected": not now}
        return [none, *({"id": v["id"], "name": v["name"], "note": "", "selected": v["id"] == now}
                        for v in self._sounds.get("voices") or [])]  # fmt: skip

    @Property(str, notify=changed)
    def voiceName(self) -> str:
        now = self.voice
        named = next((v["name"] for v in self._sounds.get("voices") or [] if v["id"] == now), now)
        return named if now else tr("Без диктора")

    @Property(list, notify=changed)
    def musics(self) -> list:
        return [{"id": k, "name": tr(n)} for k, n in MUSICS]

    @Property(str, notify=changed)
    def music(self) -> str:
        """The film's music: "" - none, "made" - by its description, "file" - the user's own."""
        return self._film.get("music") or "" if self.hasFilm else self._music

    @Property(str, notify=formChanged)
    def musicWords(self) -> str:
        return self._film.get("music_words") or "" if self.hasFilm else self._music_words

    @Property(bool, notify=changed)
    def hasMusicFile(self) -> bool:
        """The user's own music is chosen: the hub keeps its copy - or, a film not begun, the path is here."""
        return bool(self._film.get("music_file")) if self.hasFilm else bool(self._music_path)

    @Property(str, notify=changed)
    def musicFileName(self) -> str:
        if not self.hasMusicFile:
            return tr("файл не выбран")
        return tr("файл выбран") if self.hasFilm else Path(self._music_path).name

    @Property(str, notify=changed)
    def addedText(self) -> str:
        """The film's added sound in a line, beside «Звук фильма…»."""
        said = tr("диктор: {voice}", voice=self.voiceName) if self.voice else tr("без диктора")
        music = tr({"": N_("без музыки"), "made": N_("музыка по описанию"), "file": N_("своя музыка")}[self.music])
        return f"{said} · {music}"

    @Property(float, notify=changed)
    def musicDb(self) -> float:
        """(63.2а) How loud the film's music is in the joined film: dB from the usual level."""
        return float(self._film.get("music_db") or 0.0) if self.hasFilm else self._music_db

    @Property(float, notify=changed)
    def effectsDb(self) -> float:
        """(63.2а) How loud the scenes' sounds are in the joined film: dB from the usual level."""
        return float(self._film.get("effects_db") or 0.0) if self.hasFilm else self._effects_db

    @Slot(float, result=str)
    def levelText(self, db: float) -> str:
        """A level of the mix in words, beside its slider."""
        whole = round(db)
        if not whole:
            return tr("как обычно")
        return tr("громче на {db} дБ", db=whole) if whole > 0 else tr("тише на {db} дБ", db=-whole)

    # ---- (63.2б) heard before the join: the narrator's voice, the music ----

    @Property(str, notify=changed)
    def voiceSample(self) -> str:
        """The narrator's voice to be heard at once: the clip the voice reads by - the hub's own file, some ten
        seconds of that very voice; "" - no narrator, or a voice this program has no clip of."""
        if not self.voice:
            return ""
        from hub.audio_cpp import VOICE_CLIPS  # the program's own files; not at the window's start

        own = self.voice.removeprefix("own:") if self.voice.startswith("own:") else ""
        clip = Path(self.app.paths.root) / "voices" / f"{own}.wav" if own else VOICE_CLIPS / f"{self.voice}.wav"
        return QUrl.fromLocalFile(str(clip)).toString() if clip.is_file() else ""

    def _tune(self) -> Path | None:
        """The film's music as it was made to be heard - by the words the film has now and by the model that makes it
        now (64.1); None - not made, made by others, or gone from the disk."""
        words, name, by = self._tunes.get(self._film.get("id", ""), ("", "", ""))
        mine = words == self.musicWords and by == self._sound_model("music").get("id", "")
        path = self.app.paths.media / name if name and mine else None
        return path if path is not None and path.is_file() else None

    @Property(str, notify=changed)
    def tuneSource(self) -> str:
        path = self._tune() if self.music == "made" else None
        return QUrl.fromLocalFile(str(path)).toString() if path is not None else ""

    @Property(bool, notify=changed)
    def tuneMaking(self) -> bool:
        """The film's music is being made to be heard: the film is busy with that alone, and «Стоп» stops it."""
        return self._film.get("status") == "joining" and self._film.get("making") == "music"

    @Property(bool, notify=changed)
    def canTune(self) -> bool:
        """«Сделать и послушать» may be pressed: a film begun, with scenes - its music is as long as they are -,
        and the part that makes music here. Its words are looked at when it is pressed: they are being typed."""
        return (self.hasFilm and not self.busy and self.music == "made" and bool(self._scenes())
                and self._part_ready("music"))  # fmt: skip

    @Property(str, notify=changed)
    def tuneNote(self) -> str:
        """What stands beside «Сделать и послушать»: why it cannot be pressed, or what it does."""
        if self.tuneMaking:
            return tr("делаю музыку…")
        if not self.hasFilm or not self._scenes():
            return tr("после «Собрать сценарий»: музыка делается на длину ролика")
        if not self._part_ready("music"):
            return tr("нужна часть «Музыка» — «Скачать» ниже")
        if self._tune() is not None:
            return tr("сделана — она же пойдёт в ролик")
        return tr("около минуты; она же пойдёт в ролик")

    @Slot(str)
    def tune(self, words: str) -> None:
        """«Сделать и послушать»: the film's music by `words` - as they stand in the sheet, kept first when they are
        not the film's yet - made now by the hub; made already, it is here to be played at once."""
        words = " ".join(words.split())
        if not self.canTune:
            return
        if not words:
            self.app.flash(tr("Напишите, какая музыка нужна ролику"), error=True)
            return
        if said := too_long(tr("Описание музыки"), words, SOUND_WORDS):
            self.app.flash(said, error=True, ms=6000)
            return
        client, film_id, kept = self.app.client, self._film["id"], self.musicWords

        def ask() -> dict[str, Any]:
            if words != kept:
                client.update_film(film_id, {"music_words": words})
            return client.tune_film(film_id)

        def then(result: dict[str, Any]) -> None:
            self._music_words = words
            if result.get("tune"):
                self._tunes[film_id] = (words, result["tune"], self._sound_model("music").get("id", ""))

        self._request(ask, N_("Музыку не сделать: {error}"), then)

    def _pace(self) -> float:
        return float(self._film.get("voice_tempo") or 1.0) if self.hasFilm else self._tempo

    @Property(list, notify=changed)
    def tempos(self) -> list:
        return [{"id": k, "name": tr(n)} for k, n in TEMPOS]

    @Property(str, notify=changed)
    def tempo(self) -> str:
        """(63.2в) The narrator's pace, as its switch names it: the choice nearest to the film's own."""
        return min(TEMPOS, key=lambda choice: abs(float(choice[0]) - self._pace()))[0]

    @Property(list, notify=changed)
    def tones(self) -> list:
        """(64.7) «Тон диктора»: as the voice reads, and the tones the hub knows."""
        told = self._sounds.get("tones") or []
        return [{"id": "", "name": tr("Обычный")}, *({"id": t["id"], "name": t["name"]} for t in told)] if told else []

    @Property(str, notify=changed)
    def tone(self) -> str:
        return (self._film.get("voice_tone") or "") if self.hasFilm else self._tone

    def _toned(self) -> bool:
        """Whether the voice that reads this film reads in the tone chosen - in the film's language (64.11): one not
        taught it reads as ever."""
        return self._reads_toned(self._sound_model("voice"))

    def _reads_toned(self, model: dict[str, Any]) -> bool:
        """(64.11) ...a voice of the hub's list: a tone that spoils the words of a language is not asked of it there."""
        tongue = self._tongue()
        return self.tone in (model.get("tones") or ()) and tongue in ("", *(model.get("toned") or (tongue,)))

    @Property(str, notify=changed)
    def toneNote(self) -> str:
        """Under «Тон диктора»: the voice that reads this film has no such tone - which one has, (64.11) or that none
        has it in the film's language; "" - it has."""
        if not self.tone or not self.voice or self._toned():
            return ""
        now = self._sound_model("voice").get("name", "")
        able = next((m["name"] for m in self._sound_models("voice") if self._reads_toned(m)), "")
        if not now or not able:
            return tr("На языке этого ролика диктор читает только обычным тоном.") if now else ""
        return tr("{now} читает только обычным тоном. Выбранным читает {able} — её можно поставить и выбрать в «Модели "
                  "фильма…».", now=now, able=able)  # fmt: skip

    @Property(str, notify=changed)
    def narratorLanguage(self) -> str:
        """(64.11) «Язык диктора»: its code; "" - the language the idea is written in."""
        return (self._film.get("voice_language") or "") if self.hasFilm else self._language

    @Property(list, notify=changed)
    def languageChoices(self) -> list:
        """The idea's own, and the languages the hub's voices read in - a note by one that none of those on this
        computer knows; [] - the hub did not say."""
        told, now = self._sounds.get("tongues") or [], self.narratorLanguage
        here = [m for m in self._sound_models("voice") if m["state"] == "ready"]
        knows = {code for m in here for code in m.get("languages") or ()}
        items: list[dict[str, Any]] = [{"id": "", "name": tr("Как в идее"), "note": "", "selected": not now}]
        for i, t in enumerate(told):
            if i and t["id"] not in tongues.USUAL and told[i - 1]["id"] in tongues.USUAL:  # the rest, by the alphabet:
                items.append({"section": " ", "id": "", "name": ""})  # a line before them (Д16.2)
            items.append({"id": t["id"], "name": t["name"], "selected": t["id"] == now,
                          "note": tr("нужен другой голос") if knows and t["id"] not in knows else ""})  # fmt: skip
        return items if told else []

    @Property(str, notify=changed)
    def languageName(self) -> str:
        now = self.narratorLanguage
        return next((c["name"] for c in self.languageChoices if c["id"] == now), now)

    @Property(str, notify=changed)
    def languageNote(self) -> str:
        """Under the narrator's language, what the person should know of it: the voice that reads this film does not
        know it - which one does; (64.12) nobody here can check its words by ear, or the voice reads it worse than
        others - the person listens. "" - nothing of these."""
        now, code = self._sound_model("voice"), self._tongue()
        if not self.voice or not now or not code:
            return ""
        if code not in (now.get("languages") or (code,)):
            able = next((m["name"] for m in self._sound_models("voice") if code in (m.get("languages") or ())), "")
            return tr("{now} не знает этого языка. Его знает {able} — её можно поставить и выбрать в «Модели фильма…».",
                      now=now["name"], able=able) if able else ""  # fmt: skip
        if code in (now.get("weak") or ()):
            return tr("На этом языке {now} читает хуже, чем на других: программа перечитает неудачные реплики, но "
                      "прослушайте ролик сами.", now=now["name"])  # fmt: skip
        if self._sounds.get("tongues") and not self._hears():
            return tr("Слова на этом языке программа не может проверить на слух: прослушайте ролик сами.")
        return ""

    @Property(str, notify=formChanged)
    def bedWords(self) -> str:
        """(63.2ж) «Фон»: what is heard around, under the whole film - its description; "" - none."""
        return self._film.get("bed_words") or "" if self.hasFilm else self._bed_words

    @Property(bool, notify=changed)
    def subtitles(self) -> bool:
        """(63.2з) «Субтитры»: the narrator's lines are drawn into the joined film's picture as they are said."""
        return bool(self._film.get("subtitles")) if self.hasFilm else self._subtitles

    # ---- (64.0д) how the scenes are described ----

    def _typed(self, film: dict[str, Any]) -> bool:
        """«Облик ролика» on the screen is not the one `film` has: typed, not saved."""
        return " ".join(self._appearance.split()) != (film.get("appearance") or "")

    @Property(str, notify=appearanceChanged)
    def appearance(self) -> str:
        """«Облик ролика»: what is the same in every scene - the subject, the place, the light -, in English; the
        director writes it with the storyboard, and each scene is described with it. "" - a film without one."""
        return self._appearance

    @Property(bool, notify=changed)
    def hasAppearance(self) -> bool:
        return bool(self._film.get("appearance"))

    @Property(bool, notify=appearanceChanged)
    def appearanceTyped(self) -> bool:
        return self.hasAppearance and self._typed(self._film) and bool(self._appearance.strip())

    @Slot(str)
    def setAppearance(self, text: str) -> None:
        if text != self._appearance:
            self._appearance = text
            self.appearanceChanged.emit()

    @Slot()
    def saveAppearance(self) -> None:
        """The film's look as the person has changed it: the scenes filmed stay, those filmed from now on are
        described with it."""
        if not self.appearanceTyped or self.busy:
            return
        film_id, text = self._film["id"], " ".join(self._appearance.split())
        if said := too_long(tr("Облик ролика"), text, APPEARANCE_CHARS):
            self.app.flash(said, error=True, ms=6000)
            return
        self._request(lambda: self.app.client.update_film(film_id, {"appearance": text}),
                      N_("Облик ролика не сохранить: {error}"))  # fmt: skip

    @Slot(int, str, str, result=str)
    def promptNote(self, n: int, prompt: str, mode: str) -> str:
        """What a scene's sheet says under its description (DirectorIssues, problem 265): how many words it has and
        how many its video model is best given - `prompt` and `mode` as the sheet has them. A scene whose first
        frame is not filmed yet has the storyboard's short description: the full one is still to be written."""
        scene = next((s for s in self._scenes() if s["n"] == n), None)
        model = self._model()
        count = len(prompt.split())
        if scene is None or model is None or not count:
            return ""
        asks = (model.get("asks") or {}).get("told" if mode == "text" else "shown")
        if not asks:
            return tr("Слов: {count}.", count=count)
        waits = scene.get("brief") and not scene.get("told_from") and not scene.get("edited")
        if waits and " ".join(prompt.split()) == scene["prompt"] and scene["status"] != "done":
            return tr("Слов: {count}. Это краткий набросок: подробно режиссёр опишет сцену перед съёмкой, когда увидит "
                      "её первый кадр.", count=count)  # fmt: skip
        return tr("Слов: {count}. {name} лучше снимает по подробному описанию: {low}–{high} слов.", count=count,
                  name=model["name"], low=asks[0], high=asks[1])  # fmt: skip

    @Slot(int, str, str, bool, result=str)
    def sayNote(self, n: int, say: str, length: str, speaks: bool) -> str:
        """(63.2г; DirectorIssues: problems 21 and 37) What a scene's sheet says of a line too long for its scene,
        before the film is joined - it was found out from the joined film, or not at all: about how long the line
        is read, how long the scene goes (`length`: as the sheet has it, "" - as the scene is), and what follows -
        the last scene's line is cut with the film, a speaking scene's lips stop before the voice does, any other
        line goes on into the next scene. "" - the line has its room, or the film has no narrator."""
        scenes = self._scenes()
        scene = next((s for s in scenes if s["n"] == n), None)
        text = " ".join(say.split())
        if scene is None or not text or not self.voice:
            return ""
        have = float(length) if length else (scene["frames"] - 1) / self._fps()
        longer = next((t["longer"] for t in self._sounds.get("tones") or [] if t["id"] == self.tone), 1.0)
        need = spoken.letters(text) / SAY_CPS / self._pace() * (longer if self._toned() else 1.0)  # (64.7)
        if need <= have + SAY_OVER_S:
            return ""
        if n == scenes[-1]["n"]:
            then = tr("сцена последняя — реплика начнётся раньше неё, а не хватит места — ролик обрежет её конец")
        elif speaks:
            then = tr("губы остановятся раньше голоса")
        else:
            then = tr("диктор договорит уже в следующей сцене, и её реплика начнётся позже")
        return tr("Реплика читается около {need}, а сцена идёт {have}: {then}. Сократите реплику или сделайте "
                  "сцену длиннее.", need=length_text(need), have=length_text(have), then=then)  # fmt: skip

    @Property(bool, notify=changed)
    def addsSound(self) -> bool:
        """«Собрать ролик» makes sound too - a voice, music, the sounds of scenes filmed without: it takes longer,
        and it can be stopped."""
        made = self.sound and self._part_ready("effects") and not self._films_sound()
        return bool(self.voice or self.music or self.bedWords) or made

    @staticmethod
    def _model_row(m: dict[str, Any]) -> dict[str, Any]:
        """A model of sound: what it is, whether it is here, how far its download is."""
        size = gb(m["size"])
        if m["state"] == "ready":
            note = tr("установлено · {size}", size=size)
        elif m["state"] == "loading":
            note = part_loading(m)  # its speed and time left too (2026-11-27)
        else:
            note = plain(m.get("error") or "") or tr("не установлено · {size}", size=size)
        return {"id": m["id"], "name": m["name"], "about": m["about"], "state": m["state"], "note": note,
                "percent": round(100 * m["got"] / m["total"]) if m.get("total") else 0,
                "failed": m["state"] == "missing" and bool(m.get("error")),
                "getText": tr("Скачать {size}", size=size)}  # fmt: skip

    def _parts_now(self) -> list[dict[str, Any]]:
        """The parts of the engine of sound: what each is for, and how the model that makes it for this film stands
        (64.1: `model` - which that is: «Скачать», «Стоп» and «Удалить» are about it)."""
        parts = []
        for p in self._sounds.get("parts") or []:
            if m := self._sound_model(p["id"]):
                parts.append({**self._model_row(m), "id": p["id"], "model": m["id"], "name": p["name"],
                              "about": f"{m['name']}: {m['about']}"})  # fmt: skip
        return parts

    def _models_now(self) -> list[dict[str, Any]]:
        """(64.1) Every model of every part, each named with its part - for «Установки»."""
        return [{**self._model_row(m), "name": f"{p['name']} — {m['name']}"}
                for p in self._sounds.get("parts") or [] for m in p["models"]]  # fmt: skip

    def _sync_parts(self) -> None:
        """The parts' rows as they are now: the hub's downloads change them, and (64.1) the film's models."""
        now = self._parts_now(), self._models_now()
        if now != (self._parts, self._part_models):
            self._parts, self._part_models = now
            self.partsChanged.emit()

    @Property(list, notify=partsChanged)
    def soundParts(self) -> list:
        return self._parts

    @Property(bool, notify=changed)
    def soundEngine(self) -> bool:
        """The program of sound is here already; not yet - it comes with the first part."""
        return bool((self._sounds.get("engine") or {}).get("ready"))

    # ---- the film's words ----

    def _pictured(self) -> bool:
        """Whether the film has the product's photo - one begun: as the hub has it."""
        return bool(self._film.get("photo")) if self.hasFilm else self.hasPhoto

    def _model(self, named: str | None = None) -> dict[str, Any] | None:
        """The video model that films this film, as the hub takes it (`film_model`, 64.1: it was the first installed,
        whatever the hub filmed by) - or the one that would, were `named` chosen ("" - «Авто»); None - no video model
        is here, or the one chosen is not."""
        return film_model(self.studio.video_models(), self._pictured(),
                          self._chosen("video") if named is None else named, self._took("video"))  # fmt: skip

    def _fps(self) -> int:
        model = self._model()
        return int(self._film.get("fps") or clip_of(model.get("clip") if model else None)["fps"])

    # ---- (64.1) the models that make the film ----

    def _chosen(self, part: str) -> str:
        """The person's choice for a part of the film - video, voice, music, effects -; "" - «Авто»."""
        if part not in MODEL_FIELD:  # the listener: there is one
            return ""
        return str(self._film.get(MODEL_FIELD[part]) or "") if self.hasFilm else self._picked[part]

    def _took(self, part: str) -> str:
        """What «Авто» took for a part of this film already; "" - nothing yet."""
        return str(((self._film.get("chosen") or {}).get(part) or {}).get("model") or "")

    def _why(self, part: str) -> str:
        """(64.2) What «Авто» took the part's model for, in the window's language; "" - it did not say."""
        return str(((self._film.get("chosen") or {}).get(part) or {}).get("why") or "")

    def _undecided(self, part: str) -> bool:
        """(64.2) Whether the director is still to choose the part's model: «Авто», no storyboard yet, and more than
        one on this computer may be taken."""
        if self._chosen(part) or self._took(part) or self._scenes():
            return False
        if part == "video":
            need = "picture" if self._pictured() else "text"
            return sum(need in (m.get("modes") or ["text"]) for m in self.studio.video_models()) > 1
        return sum(m["state"] == "ready" and not m.get("terms") for m in self._sound_models(part)) > 1

    def _better(self) -> str:
        """(64.2) The voice that would read this film better than the one «Авто» had to take, in a line; "" - none."""
        if self._chosen("voice") or not self.voice:
            return ""
        said = ((self._film.get("chosen") or {}).get("voice") or {}).get("better") or {}
        model = next((m for m in self._sound_models("voice") if m["id"] == said.get("model")), None)
        return tr("голосу лучше подойдёт {name}: {why}", name=model["name"], why=said["why"]) if model else ""

    def _sound_models(self, part: str) -> list[dict[str, Any]]:
        return next((p["models"] for p in self._sounds.get("parts") or [] if p["id"] == part), [])

    def _sound_model(self, part: str, named: str | None = None) -> dict[str, Any]:
        """The model that makes a part of the film's sound, as the hub takes it (hub/sound.py, `makes`): the person's
        choice - or `named`, were it chosen -, else the one «Авто» took, while it is here, else the first that is; none
        is - the one on its way, else the part's first: what «Скачать» fetches. (64.12) Of the voices, one that knows
        the narrator's language goes before one that does not, as the hub has it. {} - the hub has not said yet."""
        models, named = self._sound_models(part), self._chosen(part) if named is None else named
        if named:
            return next((m for m in models if m["id"] == named), {})
        if part == "voice" and (tongue := self._tongue()):
            models = sorted(models, key=lambda m: tongue not in (m.get("languages") or (tongue,)))
        here = [m for m in models if m["state"] == "ready"]
        going = [m for m in models if m["state"] == "loading"]
        return next((m for m in here if m["id"] == self._took(part)), None) or next(iter([*here, *going, *models]), {})

    @Property(str, notify=changed)
    def modelsText(self) -> str:
        """What makes the film, in a line under «Модели фильма…»: the person's choices by name, the rest - «Авто»."""
        if self._chosen("video") and self._model() is None:
            return tr("Выбранной модели видео на компьютере больше нет — выберите другую.")
        said = []
        for part, _name, words in MADE:
            if self._chosen(part):
                model = self._model() if part == "video" else self._sound_model(part)
                said.append(tr(words, name=(model or {}).get("name") or self._chosen(part)))
        model = self._model()
        if not said:
            auto = tr("Авто: снимает {name}", name=model["name"]) if model else tr("Авто")
            if self._undecided("video"):  # (64.2)
                auto = tr("Авто: модели выберет режиссёр")
            elif model and self._why("video"):
                auto = tr("Авто — {name}: {why}", name=model["name"], why=self._why("video"))
            said.append(auto)
        elif len(said) < len(MADE):
            said.append(tr("остальное — авто"))
        if better := self._better():
            said.append(better)
        text = " · ".join(said)
        return text[:1].upper() + text[1:]

    @Property(list, notify=changed)
    def modelParts(self) -> list:
        return [{"id": part, "name": tr(name)} for part, name, _words in MADE]

    @Property(str, notify=changed)
    def modelPart(self) -> str:
        """The part whose models «Модели фильма…» shows."""
        return self._model_part

    @Slot(str)
    def showModels(self, part: str) -> None:
        if part in MODEL_FIELD and part != self._model_part:
            self._model_part = part
            self.changed.emit()

    @Property(str, notify=changed)
    def modelPartNote(self) -> str:
        """What the part shown is, and what another model of it costs the film."""
        return tr({"video": N_("Снимает все сцены ролика. Другая модель — снятые сцены переснимаются."),
                   "voice": N_("Читает реплики диктора. Другая модель — при сборке ролика реплики озвучатся заново."),
                   "music": N_("Делает музыку по описанию. Другая модель — при сборке ролика музыка сделается заново."),
                   "effects": N_("Делает звуки сцен, снятых без звука, и «Фон». Другая модель — при сборке ролика они "
                                 "сделаются заново.")}[self._model_part])  # fmt: skip

    @Property(QObject, constant=True)
    def modelRows(self) -> RowModel:
        """The models of the part shown: «Авто» first, then each there is."""
        return self.model_rows

    def _choices(self) -> list[dict[str, Any]]:
        """The rows of «Модели фильма…»: name, about, note, `chosen`, `can` - may be chosen now -, and a model of
        sound's download: `state`, `getText`, `percent`."""
        part, now = self._model_part, self._chosen(self._model_part)
        auto = (self._model("") if part == "video" else self._sound_model(part, "")) or {}
        here = bool(auto) and (part == "video" or auto["state"] == "ready")
        blank = {"state": "ready", "getText": "", "percent": 0, "failed": False}
        note = tr("сейчас — {name}", name=auto["name"]) if here else tr("ничего не установлено")
        if here and self._undecided(part):  # (64.2)
            note = tr("выберет режиссёр")
        elif here and self._why(part):
            note = tr("сейчас — {name}: {why}", name=auto["name"], why=self._why(part))
        if part == "voice" and (better := self._better()):
            note = f"{note} · {better}"
        rows = [{**blank, "id": "", "name": tr("Авто"), "chosen": not now, "can": True, "note": note,
                 "about": tr("режиссёр выбирает из установленных и говорит почему; взятая делает ролик до нового "
                             "сценария")}]  # fmt: skip
        if part == "video":
            for m in self.studio.video_models():
                modes = m.get("modes") or ["text"]
                films = ", ".join(tr(SCENE_MODES[k]) for k in ("text", "picture", "frames") if k in modes)
                able = can_film(modes, self._pictured())
                note = tr("снимает со звуком") if m.get("sound") else tr("снимает без звука")
                if not able:
                    note = tr("снимает только по картинке — добавьте фото товара")
                rows.append({**blank, "id": m["model_id"], "name": m["name"], "about": films, "can": able,
                             "chosen": m["model_id"] == now, "failed": not able, "note": note})  # fmt: skip
            return rows
        for m in self._sound_models(part):
            row = self._model_row(m)
            if not row["failed"]:
                licence = tr("{licence}: с условиями", licence=m["licence"]) if m.get("terms") else m["licence"]
                row["note"] = f"{row['note']} · {licence}"
            rows.append({**row, "chosen": m["id"] == now, "can": m["state"] == "ready"})
        return rows

    def _follow_models(self) -> None:
        self.model_rows.arrange([{"key": row["id"] or "auto", "row": row} for row in self._choices()])

    @Slot(str)
    def pickModel(self, model: str) -> None:
        """«Модели фильма…»: the model of the part shown, or "" - «Авто». A film begun is told at once. Another video
        model than the one that films it now films every scene anew - asked first when some are filmed; another model of
        sound - the joined file alone is forgotten."""
        part = self._model_part
        row = next((r for r in self._choices() if r["id"] == model), None)
        if row is None or not row["can"] or row["chosen"] or self.busy:
            return
        if part == "video" and any(s["status"] in ("done", "stale") for s in self._scenes()):
            now, then = self._model(), self._model(model)
            if then is not None and (now is None or now["model_id"] != then["model_id"]):
                self.app._ask(tr("Снимать другой моделью?"),
                              tr("В одном ролике все сцены снимает одна модель: {name} снимет их заново, снятые "
                                 "устареют. Если ей нужны другие описания, режиссёр напишет их сам — кроме тех, что "
                                 "исправили вы. Потом нажмите «Снять всё».", name=then["name"]),
                              tr("Переснять все"),
                              lambda yes: self._set_model(part, model) if yes else None)  # fmt: skip
                return
        self._set_model(part, model)

    def _set_model(self, part: str, model: str) -> None:
        if not self.hasFilm:  # kept for «Собрать сценарий»
            self._picked[part] = model
            self.changed.emit()
            return
        film_id, field = self._film["id"], "model" if part == "video" else MODEL_FIELD[part]
        self._request(lambda: self.app.client.update_film(film_id, {field: model}),
                      N_("Модель не выбрать: {error}"))  # fmt: skip

    @Slot()
    def moreModels(self) -> None:
        """«Другая модель видео…»: «Подборка» of «Установки», at its video models."""
        self.app.install_view.offer("video")

    def _video_times(self) -> list[tuple[float, int]]:
        """What the film's video model took here for its latest videos. While it films, the film names the model itself:
        asked at each step of a scene, `_model` would choose it anew of all there are, six times a step (Д9.1)."""
        films = str(self._film.get("model_id") or "") or self._took("video")
        if self._film.get("status") == "filming" and films:
            return self.studio.video_times(films)
        model = self._model()
        return self.studio.video_times(model["model_id"]) if model is not None else []

    def _ask_wait(self) -> None:
        """(64.5) The film open has changed and is not at work: the hub is asked how long its shooting and its joining
        are going to take now. A hub that does not say - an older one, gone - leaves the line without it."""
        film, client = self._film, self.app.client
        key = (film.get("id"), film.get("updated_at"), film.get("status"))
        if client is None or not film.get("scenes") or film.get("status") in BUSY or key == self._wait_of:
            return
        self._wait_of, self._wait = key, {}

        def came(said: dict[str, Any]) -> None:
            if self._wait_of == key:
                self._wait = said.get("wait") or {}
                self.changed.emit()

        self.app.call_or_fail(lambda: client.film_wait(film["id"]), came, lambda _exc: None)

    def _wait_text(self, what: str) -> str:
        """(64.5) How long `what` - "shoot" | "join" - is going to take, as the status line ends; '' - the hub has not
        said. By this computer's own measures alone: with none it is said that there are none."""
        if what not in self._wait:
            return ""
        known = self._wait[what]
        if what == "shoot":
            return " · " + (tr("снять — {time}", time=between_text(*known)) if known else
                            tr("сколько снимать, станет видно после первой сцены"))  # fmt: skip
        return " · " + (between_text(*known) if known else tr("сколько это займёт, здесь ещё не замерено"))

    def _left(self) -> float | None:
        """Seconds the shooting going on still takes: the frames left to film by what a frame took here - in this
        film's scenes, else in the Studio's latest videos; None - nothing filmed here yet to tell by."""
        scenes = self._scenes()
        took = [(float(s["took"]), int(s["frames"])) for s in scenes if s.get("took") and s["status"] == "done"]
        took = took or self._video_times()
        if not took:
            return None
        rate, left = sum(t for t, _f in took) / sum(f for _t, f in took), 0.0
        for s in scenes:
            if s["status"] == "done" or (self._run and s["n"] not in self._run):
                continue
            step, steps = self.studio.step_of(s.get("job_id") or "") if s["status"] == "filming" else (0, 0)
            left += s["frames"] * rate * (1 - step / steps if steps else 1.0)
        return left

    @Property(str, notify=progressChanged)
    def statusText(self) -> str:
        film, scenes = self._film, self._scenes()
        status = film.get("status", "")
        if status in ("writing", "filming") and film.get("telling"):  # (64.0)
            return tr("режиссёр описывает сцену {n} из {all}…", n=film["telling"], all=len(scenes))
        if status == "writing":
            if film.get("checking"):  # (63.1д) one scene written anew by the person's wish
                return tr("режиссёр переписывает сцену {n}…", n=film["checking"])
            if film.get("picking"):  # (64.2)
                return tr("режиссёр выбирает модели…")
            if film.get("putting"):  # (64.11)
                return tr("режиссёр переводит слова диктора…")
            if film.get("advising"):  # (64.12)
                return tr("режиссёр обдумывает ролик…")
            return tr("режиссёр пишет сценарий…")
        if status == "joining":
            if film.get("waits") == "chat":  # («доделки», after П11) its sound waits for a chat's answer to end
                return tr(WAITS_CHAT)
            if film.get("making") == "music":  # (63.2б) its music alone, to be heard: nothing is joined
                return tr("делаю музыку…")
            if self.voice and any(s.get("speaks") and s.get("say") for s in scenes):  # (57.4) MuseTalk: minutes
                return tr("делаю звук, губы под голос и склеиваю ролик…")
            return tr("делаю звук и склеиваю ролик…") if self.addsSound else tr("склеиваю ролик…")
        if status == "filming":
            if film.get("checking"):
                return tr("режиссёр смотрит сцену {n} из {all}…", n=film["checking"], all=len(scenes))
            now = next((s for s in scenes if s["status"] == "filming"), None)
            if now is None:
                return tr("снимаю…")
            text = tr("снимаю сцену {n} из {all}", n=now["n"], all=len(scenes))
            if now.get("tries"):
                text = tr("переснимаю сцену {n} из {all}", n=now["n"], all=len(scenes))
            step, steps = self.studio.step_of(now.get("job_id") or "")
            clock = self.studio.clock_of(now.get("job_id") or "")
            if self.studio.waits_of(now.get("job_id") or "") == "chat":  # (О4) its video waits for a chat's answer
                text = tr("{text} — {how}", text=text, how=tr(WAITS_CHAT))
            elif steps:
                text = tr("{text}: шаг {step} из {steps}", text=text, step=step, steps=steps)
            elif clock is not None:
                text = tr("{text}: {time}", text=text, time=f"{int(clock) // 60}:{int(clock) % 60:02d}")
            left = self._left()
            return tr("{text} · ещё ≈ {time}", text=text, time=left_text(left)) if left is not None else text
        if film.get("error"):  # the engine's refusal plainly (DirectorIssues 193в), as a scene's and a job's
            return plain(film["error"])
        if not scenes:
            return ""
        done = sum(s["status"] == "done" for s in scenes)
        if done < len(scenes):
            return tr("снято сцен: {done} из {all}", done=done, all=len(scenes)) + self._wait_text("shoot")
        if self._joined() is None:
            bad = ", ".join(str(s["n"]) for s in scenes if s.get("verdict") == "reject")
            return tr("все сцены сняты; проверку не прошли: {scenes} — посмотрите их", scenes=bad) if bad else tr(
                "все сцены сняты — соберите ролик") + self._wait_text("join")  # fmt: skip
        seconds = sum(s["frames"] - 1 for s in scenes) / self._fps() - film.get("fade", 0) * (len(scenes) - 1)
        return tr("ролик готов: {length}", length=length_text(seconds))

    @Property(bool, notify=changed)
    def failed(self) -> bool:
        """The status line says what did not come out."""
        return self._film.get("status") not in BUSY and bool(self._film.get("error"))

    @Property(float, notify=progressChanged)
    def percent(self) -> float:
        """How far the shooting is: the scenes filmed and the share of the one being filmed."""
        scenes = self._scenes()
        if self._film.get("status") != "filming" or not scenes:
            return 0.0
        done = float(sum(s["status"] == "done" for s in scenes))
        now = next((s for s in scenes if s["status"] == "filming"), None)
        step, steps = self.studio.step_of(now.get("job_id") or "") if now else (0, 0)
        return round(100 * (done + (step / steps if steps else 0.0)) / len(scenes), 1)

    # ---- the scenes ----

    def _clip(self, scene: dict[str, Any]) -> Path | None:
        """A scene's clip: the hub's WebP on this computer (data/media)."""
        path = self.app.paths.media / scene["clip"] if scene.get("clip") else None
        return path if path is not None and path.is_file() else None

    def _heard(self, scene: dict[str, Any]) -> tuple[str, str, bool]:
        """What sounds in a scene, for its card (53.15): (the line, the whole of it for a hint, whether it is not
        right). The hub's listener heard the sound the video model filmed (`own`) and the one the engine of sound
        made (`made`); the made one is in the film where there was no own sound, or in place of one that was not
        right (`replaced`). (64.2) A sound made by another model than the film's own says whose it is (`by`), the
        hint - what that model's licence asks. ('', '', False) - nothing was heard: no listener, a scene not filmed."""
        heard = scene.get("heard") or {}
        own, made = heard.get("own") or {}, heard.get("made") or {}
        if not own and not made:
            return "", "", False
        if own and not own.get("replaced"):  # the scene's own sound is the film's
            if not own.get("bad"):
                line = tr("Слышно: {heard}", heard=own["heard"])
                return line, line, False
            line = tr("Слышно: {heard} — не то: {bad}", heard=own["heard"], bad=own["bad"])
            if "replaced" not in own:
                hint = tr("{line}. При сборке ролика звук сцены будет сделан заново.", line=line)
            else:
                hint = tr("{line}. Сделанный заново звук вышел не лучше — оставлен звук модели видео.", line=line)
            return line, hint, True
        if made.get("out"):  # (63.2д) no take of the made sound was right: the scene goes into the film without it
            line = tr("Звук не получился: {bad} — в ролике сцена без него", bad=made.get("bad") or made["heard"])
            hint = tr("{line}. Вышло: {heard}. Напишите «что слышно» другими словами («Изменить» у сцены) — звук "
                      "сделается заново.", line=line, heard=made["heard"])  # fmt: skip
            return line, hint, True
        line = tr("Слышно: {heard}", heard=made["heard"])
        if made.get("bad"):
            line = tr("Слышно: {heard} — не то: {bad}", heard=made["heard"], bad=made["bad"])
        terms = ""
        if by := next((m for m in self._sound_models("effects") if m["id"] == made.get("by")), None):  # (64.2)
            line, terms = tr("{line} · сделала {name}", line=line, name=by["name"]), str(by.get("terms") or "")
        hint = line
        if own:
            line = tr("{line} · звук заменён", line=line)
            hint = tr("{line}. Модель видео сняла: {heard} — {bad}. Звук сцены сделан заново.", line=hint,
                      heard=own["heard"], bad=own["bad"])  # fmt: skip
        return line, f"{hint}. {terms}" if terms else hint, bool(made.get("bad"))

    @staticmethod
    def _takes(scene: dict[str, Any]) -> list[dict[str, Any]]:
        """(63.1а) The scene's takes for its sheet, the oldest first: «Дубль N» with the look's mark, when it gave
        one. Fewer than two - an empty list: there is nothing to choose from."""
        takes = scene.get("takes") or []
        if len(takes) < 2:
            return []
        shown = []
        for k, take in enumerate(takes, start=1):
            score = take.get("score")
            name = tr("Дубль {n}", n=k) if score is None else tr("Дубль {n} · {score} из 10", n=k,
                                                                 score=decimal(f"{score:g}"))  # fmt: skip
            shown.append({"id": take["job"], "name": name})
        return shown

    def _card(self, scene: dict[str, Any], fps: int) -> dict[str, Any]:
        status, clip = scene["status"], self._clip(scene)
        heard, hint, amiss = self._heard(scene)
        seconds = (scene["frames"] - 1) / fps
        verdict, reason, tries = scene.get("verdict", ""), scene.get("reason", ""), scene.get("tries", 0)
        rejected = status == "done" and verdict == "reject"
        lost = status == "done" and clip is None  # (step О6) filmed, its clip gone from the disk since
        if self._film.get("telling") == scene["n"]:  # (64.0)
            words = tr("режиссёр описывает…")
        elif self._film.get("checking") == scene["n"]:
            words = tr("режиссёр смотрит…")
        elif lost:
            words = tr("клипа нет на диске — переснимите")
        elif rejected:  # the take that stays is not good: the look's retakes are used up
            words = tr("не прошла проверку: {reason}", reason=reason)
        elif status == "done":
            took = scene.get("took")
            words = tr("снята за {time}", time=seconds_text(took) if took < 60 else left_text(took)) if took else tr(
                "снята")  # fmt: skip
            if verdict == "ok":
                words = tr("{words} · проверена, пересъёмок: {tries}", words=words, tries=tries) if tries else tr(
                    "{words} · проверена", words=words)  # fmt: skip
        elif status == "filming" and tries and reason:
            words = tr("переснимается: {reason}", reason=reason)
        elif status == "failed":
            words = tr("не вышла: {error}", error=plain(scene.get("error") or "") or tr("видео не снято"))
        else:
            words = tr({"new": N_("не снята"), "filming": N_("снимается…"),
                        "stale": N_("устарела — переснимите")}[status])  # fmt: skip
        whole = round(seconds)
        title = tr("{n} · {mode} · {length}", n=scene["n"], mode=tr(SCENE_MODES[scene["mode"]]),
                   length=length_text(seconds))  # fmt: skip
        speaks = bool(scene.get("speaks")) and bool(self.voice)  # (57.4) the person in the frame says the line
        if speaks:
            title = tr("{title} · говорит в кадре", title=title)
        return {"n": scene["n"], "mode": scene["mode"], "words": scene["words"], "prompt": scene["prompt"],
                "title": title, "speaks": bool(scene.get("speaks")),
                "length": str(whole) if abs(seconds - whole) < 0.05 else "", "status": status, "statusText": words,
                "failed": status == "failed" or rejected or lost, "filmed": clip is not None,
                "sound": scene.get("sound_words") or "", "say": scene.get("say") or "",
                "heard": heard, "heardHint": hint, "heardBad": amiss,
                # (63.1а) its takes, and which of them it has
                "takes": self._takes(scene), "take": scene.get("job_id") or "",
                "proposed": scene.get("proposed") or "",  # (63.1б) what the look would film a hand-written scene by
                "thumb": QUrl.fromLocalFile(str(still_of(clip))).toString() if clip is not None else "",
                "shootText": tr("Переснять") if clip is not None else tr("Снять")}  # fmt: skip

    def _sync_cards(self) -> None:
        fps = self._fps()
        cards = [self._card(s, fps) for s in self._scenes()]
        if cards != self._cards:
            self._cards = cards
            self.scenesChanged.emit()

    @Property(list, notify=scenesChanged)
    def scenes(self) -> list:
        return self._cards

    @Property(bool, notify=scenesChanged)
    def anyHeard(self) -> bool:
        """Whether a scene's card says what sounds in it (53.15): the cards are a line taller then."""
        return any(card["heard"] for card in self._cards)

    @Slot(int, result=list)
    def sceneModes(self, n: int) -> list:
        """How scene `n` may begin: as the film's video model films and whether there is a photo; the first scene
        goes on from nothing."""
        model = self._model()
        can = scene_modes((model or {}).get("modes") or ["text"], self.hasPhoto)
        return [{"id": m, "name": tr(SCENE_MODES[m])} for m in can if not (n == 1 and m in ("continue", "frames"))]

    @Property(list, notify=changed)
    def sceneLengths(self) -> list:
        chip = self.studio.on_chip
        return [{"id": k, "name": tr(name)} for k, name in SCENE_LENGTHS if not chip or float(k) <= CHIP_S]

    # ---- the player ----

    @Property(int, notify=changed)
    def shownScene(self) -> int:
        return self._shown

    def _shown_scene(self) -> dict[str, Any] | None:
        return next((s for s in self._scenes() if s["n"] == self._shown), None)

    @Property(str, notify=changed)
    def playSource(self) -> str:
        """What the player plays: the joined film - or the scene chosen: its MP4, which the hub makes as the scene
        is filmed, an older one's when first shown ("" until then; the WebP's own if none can be made)."""
        scene = self._shown_scene()
        if scene is None:
            path = self._joined()
            return QUrl.fromLocalFile(str(path)).toString() if path is not None else ""
        clip, job_id = self._clip(scene), scene.get("job_id") or ""
        if clip is None:
            return ""
        return self.studio.playable(job_id, clip.with_suffix(".mp4"), lambda: self.app.client.visual_mp4(job_id),
                                    QUrl.fromLocalFile(str(still_of(clip))).toString())  # fmt: skip

    @Property(str, notify=changed)
    def playFallback(self) -> str:
        """The scene's WebP - of a scene with sound, its poster (52.5): its first frame stands until the MP4 is
        there."""
        scene = self._shown_scene()
        clip = self._clip(scene) if scene is not None else None
        return QUrl.fromLocalFile(str(still_of(clip))).toString() if clip is not None else ""

    @Property(str, notify=changed)
    def playNote(self) -> str:
        scene = self._shown_scene()
        return self.studio.play_note(scene.get("job_id") or "") if scene is not None else ""

    # ================= loading =================

    @Slot()
    def load(self) -> None:
        """The Studio shown: the films as the hub has them; the first time - the newest one is opened."""
        if self.app.client is None:
            return

        def films(data: dict[str, Any]) -> None:
            self._load_errors.pop("films", None)
            self._listed(data.get("films") or [])
            self.changed.emit()

        def no_films(error: Exception) -> None:
            self._listing -= 1
            if not self._listing:
                self._came = {}
            self._load_errors["films"] = str(error)
            self.changed.emit()

        self._listing += 1
        self.app._call(lambda: self.app.client.films(), films, no_films)
        self.load_sound()

    @Property(str, notify=changed)
    def loadError(self) -> str:
        """(step О6) Why the films or the parts of sound are not shown, in words - the hub did not give them; "" -
        they came."""
        said = list(dict.fromkeys(self._load_errors.values()))
        return tr("«Режиссёр» не загрузился: {error}", error="; ".join(said)) if said else ""

    def _no_sound(self, error: Exception) -> None:
        self._load_errors["sound"] = str(error)
        self.changed.emit()

    def _listed(self, films: list[dict[str, Any]]) -> None:
        """The hub's films, read: each taken as any other answer is (`_take`: not over a later state of it that an
        event brought, `updated_at`), in the hub's order. What came while the list was on its way stays (the Studio's
        audit, Б19: the answer replaced everything - «пишу сценарий…» again over a script written meanwhile, a film
        begun meanwhile gone, a deleted one back). A film the list does not have, with nothing heard of it since:
        deleted while the window was away."""
        self._listing -= 1
        came = self._came
        if not self._listing:
            self._came = {}
        first = not self._films and not self.hasFilm
        listed = [f for f in films if came.get(f["id"], f) is not None]  # not one deleted meanwhile
        ids = [f["id"] for f in listed]
        fresh = [f for f in self._films if came.get(f["id"]) is not None and f["id"] not in ids]  # begun meanwhile
        for film in listed:
            self._take(film, by_itself=False)
        known = {f["id"]: f for f in self._films}
        self._films = [*fresh, *(known[film_id] for film_id in ids)]
        if self.hasFilm and not any(f["id"] == self._film["id"] for f in self._films):  # deleted meanwhile
            self._open({})
        elif first and self._films and not self.hasFilm and not self._idea.strip():
            self._open(self._films[0])

    def load_sound(self) -> None:
        """The engine of sound and its parts, asked of the hub - «Установки» lists those that are here (portion 5)."""
        if self.app.client is not None:
            self.app._call(lambda: self.app.client.sound(), self._take_sound, self._no_sound)

    def _take_sound(self, state: dict[str, Any]) -> None:
        """The engine of sound and its parts as the hub has them now (53.6)."""
        self._load_errors.pop("sound", None)
        self._sounds = state or {}
        self.changed.emit()

    def _open(self, film: dict[str, Any]) -> None:
        """A film on the screen - or {}: a new one; its own values in the fields."""
        self._film, self._photo, self._no_photo, self._shown, self._run = film, {}, False, 0, set()
        self._idea = film.get("idea", "")
        self._length = self._fitting(str(film.get("seconds") or ""))
        self._answered, self._unheard, self._held = False, {}, False
        self._shape = film.get("shape", "wide")
        self._joint = "fade" if film.get("fade") else "cut"
        self._checks = bool(film.get("checks", True))
        self._retakes = bool(film.get("retakes", True))
        self._director = str(film.get("director") or "")
        self._sound = bool(film.get("sound", True))
        self._voice, self._music = film.get("voice") or "", film.get("music") or ""
        self._music_words, self._music_path = film.get("music_words") or "", ""
        self._music_db, self._effects_db = float(film.get("music_db") or 0.0), float(film.get("effects_db") or 0.0)
        self._tempo = float(film.get("voice_tempo") or 1.0)
        self._tone = film.get("voice_tone") or ""
        self._language = film.get("voice_language") or ""
        self._subtitles = bool(film.get("subtitles"))
        self._bed_words = film.get("bed_words") or ""
        self._appearance = film.get("appearance") or ""
        self._picked = {part: str(film.get(field) or "") for part, field in MODEL_FIELD.items()}
        self._ask_wait()
        if not film.get("file"):  # not joined yet: its latest scene filmed plays
            filmed = [s["n"] for s in self._scenes() if s["status"] == "done" and self._clip(s) is not None]
            self._shown = filmed[-1] if filmed else 0

    def _take(self, film: dict[str, Any], *, by_itself: bool = True) -> None:
        """A film as the hub has it now: among the films, and - the one open - on the screen. What is typed in the
        fields stays: the hub's changes come while the person writes. `by_itself` - it came by an event or as a
        request's answer, not with the list of films: while that list is on its way, this is newer than it."""
        if by_itself and self._listing:
            self._came[film["id"]] = film
        at = next((i for i, f in enumerate(self._films) if f["id"] == film["id"]), None)
        if at is None:
            self._films.insert(0, film)
        elif film.get("updated_at", "") < self._films[at].get("updated_at", ""):
            return  # an answer that came after the event of a later change
        else:
            self._films[at] = film
        self.studio.hide(self._service(film))  # (63.1и) its own clips are not the Studio's to list
        if film["id"] != self._film.get("id"):
            return
        before = {s["n"]: s["status"] for s in self._scenes()}
        was, self._film = self._film, film
        if not self._typed(was):  # (64.0д) written by the director just now; what the person is typing stays
            self._appearance = film.get("appearance") or ""
        if self._length == str(was.get("seconds") or ""):  # (64.12) the length the director has said, the same way
            self._length = str(film.get("seconds") or "")
        for scene in film["scenes"]:  # a scene just filmed is shown; the film just joined - instead of any
            if scene["status"] == "done" and before.get(scene["n"], "done") != "done":
                self._shown = scene["n"]
        if (film["file"] and film["file"] != was.get("file")) or self._shown_scene() is None:
            self._shown = 0
        if film["status"] != "filming":
            self._run = set()
        self._ask_wait()

    @staticmethod
    def _service(film: dict[str, Any]) -> set[str]:
        """(63.1и; DirectorIssues, problem 38) The film's clips that are no videos of the Studio's list: a scene's
        takes beside the one it has, its clip with the lips made - as the hub leaves them out of its list."""
        hidden: set[str] = set()
        for scene in film.get("scenes") or []:
            hidden |= {t["job"] for t in scene.get("takes") or [] if not t.get("now")}
            hidden.add(str((scene.get("lips") or {}).get("job") or ""))
        return hidden - {""}

    def _request(self, call, failed: str, then=None) -> None:
        """A request about the film open: its answer - the film - is taken; what the hub refuses is said."""
        if self.app.client is None or self._asking:
            return
        self._asking = True
        self.changed.emit()

        def done(result: dict[str, Any]) -> None:
            self._asking = False
            if result.get("film"):
                self._take(result["film"])
            if then is not None:
                then(result)
            self.changed.emit()

        def error(exc: Exception) -> None:
            self._asking = False
            self.app.show_error(tr(failed, error=exc))
            self.changed.emit()

        self.app.call_or_fail(call, done, error)

    # ================= what the person does =================

    @Slot(str)
    def setKind(self, kind: str) -> None:
        """(66.8) Of the Studio the window serves: «Режиссёр» shown in another area - that area is the active one."""
        self.app.visual_view.setKind(kind)

    @Slot(str)
    def setIdea(self, idea: str) -> None:
        """The film's idea, at each letter typed: the form's own (Д9.7) - the rest of «Режиссёр» does not read it."""
        if idea == self._idea:
            return
        was, self._idea = self._idea, idea
        self.formChanged.emit()
        if bool(was.strip()) != bool(idea.strip()):
            self.needChanged.emit()
        if self._film.get("advice"):
            self.adviceChanged.emit()  # the idea advised may be this one, or no more
        # (64.12) the narrator of a film not begun speaks the idea's language: what it needs here, what is said of it
        if not self._film and self._voice and not self._language and tongues.one(was) != tongues.one(idea):
            self.changed.emit()

    @Slot(str)
    def setShape(self, shape: str) -> None:
        self._shape = shape if shape in {k for k, _n in SHAPE_NAMES} else "wide"
        self.changed.emit()

    @Slot(str)
    def setJoint(self, joint: str) -> None:
        self._joint = joint if joint in {k for k, _n in JOINTS} else "cut"
        self.changed.emit()

    @Slot(str)
    def setAfter(self, choice: str) -> None:
        """(63.1к) «После сборки»: what the joined film is improved by, by itself - told to the hub at once; it
        refuses what its parts are not here for, in words."""
        if choice == self.after or choice not in AFTER or self.busy or not self.hasFilm:
            return
        film_id = self._film["id"]
        self._request(lambda: self.app.client.update_film(film_id, {"after": AFTER[choice]}),
                      N_("Улучшение после сборки не выбрать: {error}"))  # fmt: skip

    @Slot(bool)
    def setChecks(self, on: bool) -> None:
        """«Проверять сцены»: a film begun is told at once - the next shooting goes by it; one not begun keeps it
        for «Собрать сценарий»."""
        if on == self.checks:
            return
        self._checks = on
        if self.hasFilm:
            film_id = self._film["id"]
            self._request(lambda: self.app.client.update_film(film_id, {"checks": on}),
                          N_("Проверку сцен не переключить: {error}"))  # fmt: skip
        else:
            self.changed.emit()

    @Slot(str)
    def setRetakes(self, choice: str) -> None:
        """(63.1г) «Переснимать брак» or «Только отмечать»: told to a film begun at once, as «Проверять сцены»."""
        on = choice == "yes"
        if choice == self.retakes or self.busy:
            return
        self._retakes = on
        if self.hasFilm:
            film_id = self._film["id"]
            self._request(lambda: self.app.client.update_film(film_id, {"retakes": on}),
                          N_("Проверку сцен не переключить: {error}"))  # fmt: skip
        else:
            self.changed.emit()

    @Slot(bool)
    def setSound(self, on: bool) -> None:
        """«Со звуком» (52.6): a film begun is told at once - the scenes filmed stay as they are, the next ones are
        filmed so; one not begun keeps it for «Собрать сценарий»."""
        if on != self.sound:
            self._ask_sound(on, {})

    def _ask_sound(self, on: bool, more: dict[str, Any]) -> None:
        """The film's scenes with sound or without; `more` - what else of its sound changes with it (64.12): the film's
        first question is answered anew."""
        self._hold(more)
        # (63.1ж; DirectorIssues, problem 13) scenes filmed by a model that films sound are of the film as it
        # sounded: the person says whether they are filmed anew - the switch acted on the next ones without a word
        if self.hasFilm and self._films_sound() and any(s["status"] == "done" for s in self._scenes()):
            title = tr("Переснять сцены со звуком?") if on else tr("Переснять сцены без звука?")
            text = (tr("Сцены сняты без звука. Переснять их все со звуком — или оставить как есть: тогда со звуком "
                       "будут только сцены, снятые после этого.") if on else
                    tr("Сцены сняты со звуком. Переснять их все без звука — или оставить как есть: тогда без звука "
                       "будут только сцены, снятые после этого."))  # fmt: skip
            self.app._ask(title, text, tr("Переснять все"), lambda choice: self._set_sound(on, choice, more),
                          other=tr("Оставить как есть"))  # fmt: skip
            return
        self._set_sound(on, None, more)

    def _set_sound(self, on: bool, reshoot: bool | None, more: dict[str, Any]) -> None:
        """«Со звуком» as the person answered: True - the scenes filmed are to be filmed anew, None - they stay,
        False - «Отмена»: the switch is as it was."""
        if reshoot is False:
            self.changed.emit()  # the switch on the screen goes back
            return
        self._sound = on
        if self.hasFilm:
            film_id = self._film["id"]
            fields = {"sound": on} | ({"reshoot": True} if reshoot else {}) | more
            self._request(lambda: self.app.client.update_film(film_id, fields),
                          N_("Звук не переключить: {error}"))  # fmt: skip
        else:
            self.changed.emit()

    def _added(self, fields: dict[str, Any], failed: str) -> None:
        """The film's added sound changed (53.6): a film begun is told at once - its joined file is another film
        now, the scenes stay; one not begun keeps it for «Собрать сценарий»."""
        if not self.hasFilm:
            self.changed.emit()
            return
        film_id = self._film["id"]
        self.app._call(lambda: self.app.client.update_film(film_id, fields),
                       lambda r: (self._take(r["film"]), self.changed.emit()),
                       lambda e: self.app.show_error(tr(failed, error=e)))  # fmt: skip

    @Slot(str)
    def setVoice(self, voice: str) -> None:
        """«Диктор»: a voice, or "" - no narrator."""
        if voice == self.voice or self.busy:
            return
        self._hold()
        self._voice = voice
        self._answered = True  # (64.12) chosen in «Звук фильма…»: the film is heard
        self._added({"voice": voice}, N_("Диктора не выбрать: {error}"))

    @Slot(str)
    def setMusic(self, music: str) -> None:
        """«Музыка»: none, by its description, the user's own file - that one when a file is chosen
        (`chooseMusic`)."""
        if music not in {k for k, _n in MUSICS} or music == self.music or self.busy:
            return
        if music == "file" and not self.hasMusicFile:
            return
        self._hold()
        self._music = music
        self._added({"music": music}, N_("Музыку не переключить: {error}"))

    @Slot(str)
    def setMusicWords(self, words: str) -> None:
        """What music the film needs, in words: the engine makes it by them."""
        words = " ".join(words.split())
        if words == self.musicWords or self.busy:
            return
        # («доделки», after П7) longer than the hub keeps: said before it is sent, as «Аудио» does - the hub's refusal
        # came after the sheet was closed
        if said := too_long(tr("Описание музыки"), words, SOUND_WORDS):
            self.app.flash(said, error=True, ms=6000)
            return
        self._music_words = words
        if not self.hasFilm:  # kept for «Собрать сценарий»: the form's own (Д9.7), nothing else shows the words
            self.formChanged.emit()
            return
        self._added({"music_words": words}, N_("Описание музыки не сохранить: {error}"))

    @Slot(str)
    def chooseMusic(self, url: str) -> None:
        """«Свой файл»: a sound file of this computer; the hub keeps its own copy beside the film."""
        path = QUrl(url).toLocalFile() if url.startswith("file:") else url
        if not path or self.busy:
            return
        path = str(Path(path))  # as this computer writes it
        self._music, self._music_path = "file", path
        self._added({"music_path": path}, N_("Файл музыки не взять: {error}"))

    def _level(self, name: str, db: float, failed: str) -> None:
        """(63.2а) A level of the film's mix chosen: whole dB within LEVEL_DB. The pieces of sound made stay - the
        next «Собрать ролик» only mixes them anew."""
        db = float(max(LEVEL_DB[0], min(LEVEL_DB[1], round(db))))
        if db == (self.musicDb if name == "music_db" else self.effectsDb) or self.busy:
            return
        setattr(self, f"_{name}", db)
        self._added({name: db}, failed)

    @Slot(float)
    def setMusicDb(self, db: float) -> None:
        self._level("music_db", db, N_("Громкость музыки не изменить: {error}"))

    @Slot(float)
    def setEffectsDb(self, db: float) -> None:
        self._level("effects_db", db, N_("Громкость звуков не изменить: {error}"))

    @Slot(str)
    def setTempo(self, tempo: str) -> None:
        """(63.2в) «Темп диктора»: the lines go slower or faster than the voice reads them, its pitch the same."""
        if tempo not in {k for k, _n in TEMPOS} or tempo == self.tempo or self.busy:
            return
        self._tempo = float(tempo)
        self._added({"voice_tempo": self._tempo}, N_("Темп диктора не изменить: {error}"))

    @Slot(str)
    def setTone(self, tone: str) -> None:
        """(64.7) «Тон диктора»: softly, joyfully - by a voice that was taught it."""
        if tone == self.tone or self.busy:
            return
        self._tone = tone
        self._added({"voice_tone": tone}, N_("Тон диктора не изменить: {error}"))

    @Slot(str)
    def setNarratorLanguage(self, code: str) -> None:
        """(64.11) «Язык диктора»: the director writes the lines in it, and puts those written already into it."""
        if code == self.narratorLanguage or self.busy:
            return
        self._language = code
        self._added({"voice_language": code}, N_("Язык диктора не изменить: {error}"))

    @Slot(str)
    def setBedWords(self, words: str) -> None:
        """(63.2ж) «Фон»: the sound of the surroundings under the whole film, in words - kept when the sheet closes,
        made when the film is joined; "" - none."""
        words = " ".join(words.split())
        if words == self.bedWords or self.busy:
            return
        if said := too_long(tr("Описание фона"), words, SOUND_WORDS):
            self.app.flash(said, error=True, ms=6000)
            return
        self._hold()
        self._bed_words = words
        if not self.hasFilm:  # kept for «Собрать сценарий»: the form's own, as the music's words
            self.formChanged.emit()
            return
        self._added({"bed_words": words}, N_("Описание фона не сохранить: {error}"))

    @Slot(bool)
    def setSubtitles(self, on: bool) -> None:
        """(63.2з) «Субтитры»: drawn into the picture at the next «Собрать ролик» - the sound made stays."""
        if on == self.subtitles or self.busy:
            return
        self._subtitles = on
        self._added({"subtitles": on}, N_("Субтитры не переключить: {error}"))

    @Slot(int)
    def sayAgain(self, n: int) -> None:
        """(63.2в) «Озвучить заново»: the scene's line as the hub has it gets another reading when the film is
        joined next - said in a line, the scene's sheet stays open."""
        if self.busy or not self.hasFilm:
            return
        film_id = self._film["id"]
        self._request(lambda: self.app.client.say_again(film_id, n), N_("Реплику не озвучить заново: {error}"),
                      lambda _r: self.app.flash(tr("Реплика сцены {n} прозвучит по-новому — нажмите «Собрать ролик»",
                                                   n=n), ms=5000))  # fmt: skip

    def _sound_part(self, call, failed: str) -> None:
        self.app._call(call, self._take_sound, lambda e: self.app.show_error(tr(failed, error=e)))

    @Slot(str)
    def getSound(self, model: str) -> None:
        """«Скачать»: a model of sound (64.1) - and, the first time, the program of sound."""
        self._get_sound(model, agreed=False)

    def _get_sound(self, model: str, *, agreed: bool) -> None:
        def failed(error: Exception) -> None:  # (62) a licence that forbids commercial use: asked first
            if not self.app.asked_licence(error, lambda: self._get_sound(model, agreed=True)):
                self.app.show_error(tr("Не скачать: {error}", error=error))

        self.app._call(lambda: self.app.client.install_sound(model, licence_ok=agreed), self._take_sound, failed)

    @Slot(str)
    def stopSound(self, model: str) -> None:
        self._sound_part(lambda: self.app.client.stop_sound(model), N_("Не остановить: {error}"))

    @Slot(str)
    def removeSound(self, model: str) -> None:
        """A model of sound off the disk - asked first."""
        name = next((m["name"] for m in self._part_models if m["id"] == model), model)
        self.app._ask(tr("Удалить «{name}»?", name=name),
                      tr("Файл модели удалится с диска. Понадобится снова — скачается заново."), tr("Удалить"),
                      lambda yes: self._sound_part(lambda: self.app.client.remove_sound(model),
                                                   N_("Не удалить: {error}")) if yes else None)  # fmt: skip

    @Slot(str)
    def choosePhoto(self, url: str) -> None:
        """«Фото товара…»: any picture Qt reads, sent as PNG with «Собрать сценарий» - the film's photo once it is
        prepared, off the window's thread and no larger than the Studio's samples (`png_of`; the Studio's audit,
        Б12)."""
        shown = url if url.startswith("file:") else QUrl.fromLocalFile(url).toString()

        def took(_data: bytes, png: str) -> None:
            self._photo, self._no_photo = {"png": png, "shown": shown}, False
            self.changed.emit()

        self.studio.png_of(url, took)

    @Slot()
    def clearPhoto(self) -> None:
        self._photo, self._no_photo = {}, True
        self.changed.emit()

    @Property(str, notify=linkChanged)
    def linkComing(self) -> str:
        """«По ссылке…» (63.5): what the hub is fetching for the film - «Скачиваю фото: 1,2 МБ из 3 МБ»; '' - none."""
        return self._linking.get("text", "")

    @Slot(str, str)
    def byLink(self, what: str, link: str) -> None:
        """«По ссылке…» (63.5): the product's photo (`what` "photo") or the film's own music ("music") from a cloud
        by its share link, or by any address of a file. The hub fetches it (hub/fetched.py: within a picture's limit,
        or music's) and it is taken as one chosen from the disk - `choosePhoto`, `chooseMusic`. One at a time. The
        fetched file stays where the hub put it: the photo shown is that file until the film keeps its own, the
        music's path goes to the hub once the film is begun; the hub's cleaning of old copies takes it in its time."""
        link = link.strip()
        if what not in LINKED or not link or self._linking or self.busy:
            return
        kind, going, _failed = LINKED[what]
        self._linking = {"key": LinkFiles.new_key(), "what": what, "text": tr(going)}
        self.linkChanged.emit()
        self.app.links.start(self._linking["key"], link, kind, self._link_fetched)

    def _link_fetched(self, fetch: dict[str, Any]) -> None:
        key, what = self._linking.get("key"), self._linking.get("what", "")
        if not key or fetch.get("id") != key:
            return
        _kind, going, failed = LINKED[what]
        if fetch.get("state") == "loading":
            self._linking["text"] = coming(tr(going), fetch)
            self.linkChanged.emit()
            return
        self._linking = {}
        self.linkChanged.emit()
        if fetch.get("state") != "done":
            self.app.links.drop(key)  # the hub forgets it
            self.app.show_error(tr(failed, why=fetch.get("error", "")))
        elif what == "photo":
            self.choosePhoto(fetch["path"])
        else:
            self.chooseMusic(fetch["path"])

    @Slot(str)
    def pick(self, film_id: str) -> None:
        """A film from the list, or "" - a new one."""
        if self.busy:
            return
        self._open(next((f for f in self._films if f["id"] == film_id), {}))
        self.changed.emit()

    @Slot()
    def write(self) -> None:
        """«Собрать сценарий»: the film begun (or its own changed) and the director asked. Scenes filmed already
        would be lost - asked first."""
        if not self.canWrite:
            return
        if any(s["status"] != "new" for s in self._scenes()):
            self.app._ask(tr("Переписать сценарий?"),
                          tr("Режиссёр напишет сцены заново — снятые сцены пропадут из ролика."), tr("Переписать"),
                          lambda yes: self._write() if yes else None)  # fmt: skip
        else:
            self._write()

    def _write(self) -> None:
        self._send(lambda client, film_id: client.write_film(film_id), N_("Сценарий не собрать: {error}"))

    def _send(self, work: Callable[[HubClient, str], dict[str, Any]], failed: str) -> None:
        """The form sent to the hub - a film begun with it, or its own changed -, then the `work` asked of the film: the
        storyboard, (64.12) the director's advice. `failed` - what is said when that did not begin."""
        client, film = self.app.client, self._film
        fields: dict[str, Any] = {"idea": self._idea.strip(), "seconds": self._seconds() or 0, "shape": self._shape,
                                  "checks": self.checks, "sound": self.sound, "director": self.director}  # fmt: skip
        if not film and not self.retakes:  # (63.1г) a film begun so: its look only marks the scenes
            fields["retakes"] = False
        if self._photo:
            fields["photo_png"] = self._photo["png"]
        elif self._no_photo:
            fields["photo"] = ""
        # (53.6) a film not begun: its narrator and music go with it; its own music file - once it is begun
        added = {"voice": self._voice, "music": self._music if self._music != "file" else "",
                 "music_words": self._music_words}  # fmt: skip
        # (64.1) and the models chosen for it; none - «Авто», the hub's own
        added |= {"model" if p == "video" else MODEL_FIELD[p]: m for p, m in self._picked.items() if m}
        own = self._music_path if self._music == "file" else ""
        # (63.2а) the mix's levels moved before the film is begun: the hub takes them of a film begun
        mixed = {k: v for k, v in (("music_db", self._music_db), ("effects_db", self._effects_db)) if v}
        if self._tempo != 1.0:  # (63.2в) the narrator's pace, the same way
            mixed["voice_tempo"] = self._tempo
        if self._tone:  # (64.7)
            mixed["voice_tone"] = self._tone
        if self._language:  # (64.11)
            mixed["voice_language"] = self._language
        if self._subtitles:  # (63.2з)
            mixed["subtitles"] = True
        if self._bed_words:  # (63.2ж)
            mixed["bed_words"] = self._bed_words

        def ask() -> dict[str, Any]:
            if not film.get("id"):
                made = client.new_film({k: v for k, v in (fields | added).items() if k != "photo"})["film"]
                if mixed:
                    made = client.update_film(made["id"], mixed)["film"]
                if own:
                    # the hub may refuse the file (no sound, too large) - the film is begun all the same: it is
                    # opened with the reason said, and the next click is about it (the Studio's audit, Б19: the
                    # screen stayed on «Новый ролик», and each click began one more draft in the hub)
                    try:
                        made = client.update_film(made["id"], {"music_path": own})["film"]
                    except HubError as exc:
                        return {"film": made, "error": exc, "said": N_("Файл музыки не взять: {error}")}
            else:
                new = {k: v for k, v in fields.items() if k in ("photo_png", "photo") or v != film.get(k)}
                made = client.update_film(film["id"], new)["film"] if new else film
            try:  # the film is there whatever the director says: the next «Собрать сценарий» is about it
                return {"film": work(client, made["id"])["film"]}
            except HubError as exc:
                return {"film": made, "error": exc}

        def then(result: dict[str, Any]) -> None:
            if not self.hasFilm:  # begun just now: as the hub has it by now
                self._film = next((f for f in self._films if f["id"] == result["film"]["id"]), result["film"])
                self._length = self._length or str(self._film.get("seconds") or "")  # (64.12) said by the director
            self._photo, self._no_photo = {}, False
            if result.get("error"):
                self.app.show_error(tr(result.get("said") or failed, error=result["error"]))

        self._request(ask, failed, then)

    @Slot()
    def shoot(self) -> None:
        """«Снять всё» and «Продолжить»: the scenes not filmed, in order."""
        if not self.canShoot:
            return
        film_id, self._run = self._film["id"], {s["n"] for s in self._scenes() if s["status"] != "done"}
        self._request(lambda: self.app.client.shoot_film(film_id), N_("Не снять: {error}"), self._card_said)

    def _card_said(self, answer: dict[str, Any]) -> None:
        """(63.1з) A shooting begun while another program holds the graphics card: the person is told at once -
        the clip may come out slowly or not at all, and it is theirs to close that program."""
        if said := card_taken(answer.get("card")):
            self.app.flash(said, ms=CARD_FLASH_MS)

    @Slot(int)
    def shootScene(self, n: int) -> None:
        """«Переснять» (a scene not filmed: «Снять») - that scene alone."""
        if self.busy or not self.hasFilm:
            return
        film_id, self._run = self._film["id"], {n}
        self._request(lambda: self.app.client.shoot_film(film_id, n), N_("Не снять: {error}"), self._card_said)

    @Slot(int, str)
    def rewriteScene(self, n: int, wish: str) -> None:
        """(63.1д) Scene `n` written anew by the director's model as the person asks, in their own words."""
        if self.busy or not self.hasFilm or not wish.strip():
            return
        film_id, self._run = self._film["id"], set()
        self._request(lambda: self.app.client.rewrite_scene(film_id, n, wish.strip()),
                      N_("Сцену не переписать: {error}"))  # fmt: skip

    @Slot(int)
    def lookScene(self, n: int) -> None:
        """(63.1в) «Проверить сцену»: the director's model looks at scene `n`'s take as it lies; nothing is filmed."""
        if self.busy or not self.hasFilm:
            return
        film_id, self._run = self._film["id"], set()
        self._request(lambda: self.app.client.look_scene(film_id, n), N_("Сцену не проверить: {error}"))

    @Slot(int)
    def shootProposed(self, n: int) -> None:
        """(63.1б) «Переснять по описанию режиссёра»: scene `n` filmed by what the look proposed for it."""
        if self.busy or not self.hasFilm:
            return
        film_id, self._run = self._film["id"], {n}
        self._request(lambda: self.app.client.shoot_proposed(film_id, n), N_("Не снять: {error}"),
                      self._card_said)  # fmt: skip

    @Slot(int, str)
    def chooseTake(self, n: int, job_id: str) -> None:
        """(63.1а) Another of scene `n`'s takes is its clip from now on - the hub says which scenes that leaves to be
        filmed anew."""
        if self.busy or not self.hasFilm:
            return
        film_id = self._film["id"]
        # the take chosen goes into the player
        self._request(lambda: self.app.client.choose_take(film_id, n, job_id), N_("Дубль не выбрать: {error}"),
                      lambda _answer: self.show(n))  # fmt: skip

    @Slot()
    def stop(self) -> None:
        """«Стоп»: the director's question let go, the scene being filmed stopped - or (53.6) the making of the
        film's added sound: the pieces made stay for the next «Собрать ролик»; (step О6, the hub's С8) a join with no
        added sound too."""
        status = self._film.get("status")
        if status in ("writing", "filming", "joining"):
            film_id = self._film["id"]
            self.app._call(lambda: self.app.client.stop_film(film_id), lambda r: (self._take(r["film"]),
                                                                                  self.changed.emit()),
                           lambda e: self.app.show_error(tr("Не остановить: {error}", error=e)))  # fmt: skip

    @Slot()
    def join(self) -> None:
        """«Собрать ролик»: the scenes into one MP4 - cut to cut, or «Плавно»."""
        if not self.canJoin:
            return
        film_id, fade = self._film["id"], FADE_S if self._joint == "fade" else 0.0
        self._request(lambda: self.app.client.join_film(film_id, fade), N_("Не собрать ролик: {error}"))

    @Slot(int, str, str, str, str, str, str, bool)
    def saveScene(self, n: int, words: str, prompt: str, mode: str, length: str, sound: str, say: str,
                  speaks: bool = False) -> None:  # fmt: skip
        """«Изменить» → «Сохранить»: what has changed of the scene - what happens, the description for the video
        model, how it begins, its length (`length`: whole seconds, "" - as it is), what is heard in it (52.6),
        what the narrator says over it (53.6), whether the person in its frame says it (57.4)."""
        scene = next((s for s in self._scenes() if s["n"] == n), None)
        if scene is None or self.busy:
            return
        fields: dict[str, Any] = {}
        if " ".join(words.split()) != scene["words"]:
            fields["words"] = words
        if " ".join(prompt.split()) != scene["prompt"]:
            fields["prompt"] = prompt
        if mode and mode != scene["mode"]:
            fields["mode"] = mode
        if length and round((scene["frames"] - 1) / self._fps(), 2) != float(length):
            fields["seconds"] = float(length)
        if " ".join(sound.split()) != (scene.get("sound_words") or ""):
            fields["sound_words"] = sound
        if " ".join(say.split()) != (scene.get("say") or ""):
            fields["say"] = say
        if self.voice and bool(speaks) != bool(scene.get("speaks")):
            fields["speaks"] = bool(speaks)
        if fields:
            film_id = self._film["id"]
            self._request(lambda: self.app.client.update_scene(film_id, n, fields), N_("Сцену не изменить: {error}"))

    @Slot(int)
    def show(self, n: int) -> None:
        """A scene's clip into the player; 0 - the joined film."""
        scene = next((s for s in self._scenes() if s["n"] == n), None)
        self._shown = n if scene is not None and self._clip(scene) is not None else 0
        self.changed.emit()

    # ---- (54.6) its joined video improved: the Studio's jobs of this film ----

    def open_film(self) -> dict[str, Any]:
        """The film open, joined (54.6: «Улучшить…» improves its video); {} - none."""
        return self._film if self._joined() is not None else {}

    def _improved(self) -> list[dict[str, Any]]:
        """The film's improved videos, the newest first: those the hub listed with the film, each as the Studio's
        queue has it now, and those sent since."""
        film_id = self._film.get("id")
        if not film_id:
            return []
        live = {j["id"]: j for j in self.studio.latest() if j.get("film_id") == film_id}
        listed = [live.pop(j["id"], j) for j in self._film.get("improved") or []]
        return [*live.values(), *listed]

    @Property(list, notify=progressChanged)
    def improved(self) -> list:
        """Each improved video in a line: what was done, how far (✕ while it goes), done - opened in the Studio."""
        out = []
        for j in self._improved():
            status, step = j.get("status", ""), self.studio.step_of(j["id"])
            if status == "running":
                state = improving(step, self.studio.waits_of(j["id"]))  # («доделки» П11) or what it waits for
            elif status == "failed":
                state = tr("не вышло: {error}", error=plain(j.get("error") or ""))
            else:
                state = tr(STATUS[status]) if status in STATUS else status
            here = bool(j.get("file")) and (self.app.paths.media / j["file"]).is_file()
            out.append({"id": j["id"], "what": improvement(j.get("enhance")) or tr("Улучшенный"), "state": state,
                        "going": status in ("queued", "running"), "done": status == "done" and here,
                        "failed": status == "failed",
                        "percent": round(100.0 * step[0] / step[1], 1) if step[1] else 0.0})  # fmt: skip
        return out

    @Property(QObject, constant=True)
    def improvedModel(self) -> RowModel:
        return self.improved_model

    def _follow_improved(self) -> None:
        """The improved videos' rows as they are now - at each change, and at each step of theirs (Д9.1)."""
        self.improved_model.arrange([{"key": j["id"], "row": j} for j in self.improved])

    @Slot(str)
    def openImproved(self, job_id: str) -> None:
        """«Открыть в «Студии»»: the improved video on the Studio's canvas - played, saved, improved again."""
        self.setKind("manual")
        self.app.visual_view.open_job(job_id)  # (66.8) the Studio the window serves

    @Slot(str)
    def saveAs(self, url: str) -> None:
        """«Сохранить как…»: the joined film, an MP4."""
        source, target = self._joined(), QUrl(url).toLocalFile() if url.startswith("file:") else url
        if not target:
            return
        if source is None:  # said, not silent (step О6)
            self.app.show_error(tr("Не сохранить: склеенного ролика нет на диске — соберите его заново"))
            return
        if not target.lower().endswith(".mp4"):
            target += ".mp4"
        # off the window's thread (the Studio's audit, Б12): a film is hundreds of megabytes
        self.app.save_copy(lambda: shutil.copyfile(source, target), target)

    @Slot()
    def remove(self) -> None:
        """«Удалить ролик» - asked first."""
        if not self.hasFilm or self.busy:
            return
        film_id = self._film["id"]

        def gone(_result: dict[str, Any]) -> None:
            self._dropped(film_id)

        self.app._ask(tr("Удалить ролик?"),
                      tr("Сценарий и склеенный ролик удалятся. Клипы сцен останутся в «Последних» Студии."),
                      tr("Удалить"),
                      lambda yes: self._request(lambda: self.app.client.delete_film(film_id) or {},
                                            N_("Не удалить ролик: {error}"), gone) if yes else None)  # fmt: skip

    def _dropped(self, film_id: str) -> None:
        """A film deleted - here, or `film.deleted` from the hub: out of the films (a list of them on its way may
        still have it), and a new one on the screen if it was the one open."""
        if self._listing and film_id:
            self._came[film_id] = None
        self._films = [f for f in self._films if f["id"] != film_id]
        if film_id and self._film.get("id") == film_id:
            self._open({})

    # ================= the hub's events =================

    def on_event(self, kind: str, payload: dict[str, Any]) -> None:
        if kind == "film.changed" and (payload.get("film") or {}).get("id"):
            self._take(payload["film"])
        elif kind == "film.deleted":
            self._dropped(str(payload.get("id") or ""))
        elif kind == "film.tune" and payload.get("id") and payload.get("file"):  # (63.2б) its music is made
            made = next((f for f in self._films if f["id"] == payload["id"]), {})
            by = str(made.get("music_model") or ((made.get("chosen") or {}).get("music") or {}).get("model") or "")
            self._tunes[str(payload["id"])] = (made.get("music_words") or "", str(payload["file"]),
                                               by or self._sound_model("music").get("id", ""))  # fmt: skip
        elif kind == "sound.changed":  # (53.6) a part's download: how far, done, stopped
            self._take_sound(payload)
            return
        else:
            return
        self.changed.emit()
