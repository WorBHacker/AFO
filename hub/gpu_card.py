"""Who holds the graphics card (stage 48's review, finding 2): one at a time on it - a job of the Studio (a picture or a
video) or an install's trial - and whether local chats wait for it too.

A holder takes the card in one step with the checks before it: `try_take` has no `await`, so nothing else runs on the
hub's loop between a check (tuning measures? a chat answers?) and the take - an install's trial waited for the card
once and a Studio's video came in between (the review: «между `_card` и записью конфига задание Студии успевает
начаться»). The others wait until it is given (`take`). Held from chats (`chats`), a local chat model's
answer waits at `gate` - llama-swap would swap the holder's model out under it; a holder whose own requests go through
that gate (a chat model's trial) does not hold the card from chats, or it would wait for itself.

After 48.8 this becomes the card's one owner - chat, tuning, trial, Studio, «Выгрузить» (48.9).

The local requests (48.9а) - whoever asks a model on the card, waiting at the gate too - are counted here, with who
asks: tuning and an install's trial wait for them (a cloud chat is not one). The llama-swap provider counts each of its
requests; a local chat model's turn counts from its start to its end (between its requests its model stays for the
next), the editor's completion as a whole (its fill in the middle goes through llama-swap's /upstream, past the gate).
Who asks is named in the context (`ASKER`): a turn, a completion, a request of the hub's API sets it for what it
does - the tasks it starts too.

The order of seniority (48.9б1, the user's word): the person now (a chat's message, the Studio, their buttons) > their
work without them (an agent, a schedule, the editor's completion, an outside client) > an install's trial > tuning. A
holder says how it is stopped (`stop`); a senior that needs the card - taking it, or asking at the gate - stops a
junior holding it and waits until it is given. The interrupted is not failed and keeps nothing: tuning measures again
later, an install's trial is «ждёт пробного запуска» again (48.9в), both as background work. Tuning holds the card
(TUNE) from local requests too - llama-bench and llama-server run past llama-swap.

One rule of quiet for background work (48.9б2) - automatic tuning, a stopped one, a deferred trial: the card has been
still for QUIET_S (`Quiet`) - no local request, nobody holding it, its load under BUSY_PCT, no game on it even at low
load (in its menu, paused), nor another program's model (after 45.5, the user's word «Ждать, как игру»). A download
is not on the card. Started by the person's button, it goes once the card is still (`still`); stopped by a senior, it
is background work - else it would come back at each message, and the models go to and fro. A game begun while
tuning or a trial goes on does not stop it, but what it found beside the game is not kept (48.9б4, `Played`): it is
stopped work - nothing written, back in the queue as background work.

«Выгрузить» goes through the owner (48.9г): «the card is needed by me now». Whoever holds it is stopped - the Studio's
job as by ✕, a trial put off, tuning stopped - and the card is given to the person (`give_away`): until their next
action of rank 1 (`take_back` - a chat's message, the Studio, their buttons) nobody takes it - background work, and the
person's work without them neither: at the gate it waits, with words. A hub restarted forgets it. Removing a model
stops the holder working with it (`let_go`), the card not given. «Продолжить» (48.9д, `go_on`) gives it back: what
waited goes on at once, in the order of seniority - the Studio's queue, the person's work without them, then background
work, which does not wait QUIET_S then: the card still is enough.

The person's work without them on local models goes through one queue (61.8, `lane`): an agent's run (a task of a
batch too), a goal's turn, the judge's question - one at a time, in the order they came; its model stays on the card
for the whole of it instead of being swapped for another's at each request. The person's own chat is never in it
(48.9б1): it goes at once. And while the person's own local turn goes on (a chat's answer with its tools, counted
from its start to its end - `turn`), that work waits before each of its requests («Стабилизация», portion 6, found at
61.8: between its requests and theirs llama-swap swapped the two models to and fro) - not while the turn itself waits
for the person or for that work (`aside`: an approval, a question, its delegated tasks), or it would wait for
itself.

The person's own local turns on different models take the card by turns, each a whole answer (66.4, `by_turns`): two
chats side by side, two models, and llama-swap swapped them at each request of either - a model loaded again before
every step. Before each of its local requests a turn of the person waits while another of theirs works with another
local model - till that one ends or waits aside -, then holds its own model till its end or its own wait aside. The
same model is no swap: both go on, llama-server queues them."""

from __future__ import annotations

import asyncio
import contextlib
import sys
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextvars import ContextVar

from common.i18n import N_, tr

STUDIO = "studio"  # the Studio's job: a picture or a video
SOUND = "sound"  # a film's added sound (53.2): the voice, music, a scene's sounds - audio.cpp, past llama-swap
TRIAL = "trial"  # an install's trial - and its requests (48.9а)
TUNE = "tune"  # tuning's measuring and its check (48.9б1)
# who asks a local model (48.9а)
CHAT = "chat"  # a person's message (the window, Telegram) and its answer with tools
BUTTON = "button"  # a person's button: «Проверить», a settings' trial, «Набросать карточку», a goal's draft, Ctrl+I
AGENT = "agent"  # an agent's run, an autonomous run, a goal's turn, a task on a schedule
COMPLETION = "completion"  # the editor's grey text
OPENAI = "openai"  # an outside client through /v1/openai
ASKER: ContextVar[str] = ContextVar("asker", default=AGENT)  # nobody named: a person's unattended work
# the turn counted on the card in this context (`GpuCard.turn`) - on which card, whose, the turn; None - none, or a
# cloud one
HELD: ContextVar[tuple[GpuCard, str, Turn] | None] = ContextVar("held", default=None)
# a Mac (M3.1): no graphics card - the queue's words name the chip's graphics
MAC = sys.platform == "darwin"
STOP_UNKNOWN = N_("остановка видео не подтверждена. Локальные задачи ждут выгрузки модели")


class Stood:
    """How long a turn has stood aside (`aside`), in seconds: waiting for the person or for its delegated tasks is
    not its work, and its time limit does not count it (the agents' audit, #9). Apart (`gate_s`): how long its local
    requests waited at the card's gate (`GpuCard.gate`) - nor is that a goal's minutes (ВО101)."""

    def __init__(self) -> None:
        self.seconds = 0.0
        self.gate_s = 0.0
        self.gating: float | None = None  # since when a request of it waits at the gate now

    def gated(self) -> float:
        """Its time at the gate so far, a wait going on now in it (a goal's watch reads it as the turn goes on)."""
        return self.gate_s + (time.monotonic() - self.gating if self.gating is not None else 0.0)


STOOD: ContextVar[Stood | None] = ContextVar("stood", default=None)  # the turn's own (hub/chat.py `_run`)
# what work without the person waiting for their local turn says (portion 6)
PERSON_WORDS = (N_("графика чипа отвечает в вашем чате — продолжу после его ответа") if MAC else
                N_("видеокарта отвечает в вашем чате — продолжу после его ответа"))  # fmt: skip
# (66.4) what a chat of the person's waits with: another of theirs answers on the card with another model - its whole
# answer first; the same model answers another chat - llama-server answers one request at a time (-np 1)
OTHER_CHAT_WORDS = (N_("графика чипа отвечает в чате «{title}» другой моделью — ответ начнётся после него") if MAC else
                    N_("видеокарта отвечает в чате «{title}» другой моделью — ответ начнётся после него"))  # fmt: skip
SHARED_WORDS = N_("модель отвечает и в чате «{title}» — ответ начнётся, когда она освободится")
QUIET_S = 180.0  # background work waits for the card still this long (48.9б2): time to think of the next message
BUSY_PCT = 15  # the card at this much load or more works for someone - a game, another program
# each holder's and asker's rank: 1 the person now, 2 their work without them, 3 an install's trial, 4 tuning (48.9б1)
RANKS = {CHAT: 1, BUTTON: 1, STUDIO: 1, SOUND: 1, AGENT: 2, COMPLETION: 2, OPENAI: 2, TRIAL: 3, TUNE: 4}
# what waits while the card is the person's (48.9г)
GIVEN_WORDS = N_("графика чипа отдана — „Продолжить“") if MAC else N_("видеокарта отдана — „Продолжить“")
# why a local chat waits, in words - who holds the card from it: the Studio only for a video; a trial of a picture or
# video model (2б) and tuning while they let go (48.9в, 48.9б1)
CARD_WORDS = {STUDIO: N_("видеокарта снимает видео — ответ начнётся после него"),
              SOUND: N_("видеокарта озвучивает фильм — ответ начнётся после этого"),
              TRIAL: N_("видеокарта откладывает пробный запуск новой модели — ответ начнётся сразу после"),
              TUNE: N_("видеокарта останавливает подбор параметров — ответ начнётся сразу после")}  # fmt: skip
MAC_WORDS = {STUDIO: N_("графика чипа снимает видео — ответ начнётся после него"),
             SOUND: N_("графика чипа озвучивает фильм — ответ начнётся после этого"),
             TRIAL: N_("графика чипа откладывает пробный запуск новой модели — ответ начнётся сразу после"),
             TUNE: N_("графика чипа останавливает подбор параметров — ответ начнётся сразу после")}  # fmt: skip
WORDS = MAC_WORDS if MAC else CARD_WORDS


def rank(who: str) -> int:
    """`who`'s place on the card (48.9б1); one not ranked - as a person's unattended work."""
    return RANKS.get(who, RANKS[AGENT])


def senior(who: str, than: str) -> bool:
    """Whether `who` comes before `than` on the card."""
    return rank(who) < rank(than)


@contextlib.contextmanager
def named(who: str) -> Iterator[None]:
    """The local requests made in this scope - and in the tasks started in it - are `who`'s. In a coroutine, not an
    async generator: its end may come in another context."""
    token = ASKER.set(who)
    try:
        yield
    finally:
        ASKER.reset(token)


def ask_as(who: str) -> None:
    """The local requests of this request to the hub's API are `who`'s: its task is its own, the answer's stream
    too (it starts from it)."""
    ASKER.set(who)


class GpuCard:
    def __init__(self) -> None:
        self.holder = ""  # who holds the card now - STUDIO, TRIAL, TUNE - or nobody
        self._unconfirmed: tuple[str, float] | None = None
        self.free = asyncio.Event()  # local chats go on: the card is not held from them
        self.free.set()
        self._given = asyncio.Event()  # the card was let go: those waiting for it look again
        self._given.set()
        self._stop: Callable[[], None] | None = None  # how the holder is stopped by a senior (48.9б1)
        self.model = ""  # the model the holder works with, when it says (48.9г: a model removed stops it)
        self.note = ""  # the holder's own words for a chat that waits (50.7: a film, scene after scene); "" - WORDS
        self.given = False  # «Выгрузить» (48.9г): the person's until their next action
        self._back = asyncio.Event()  # not given: those waiting for the person's card look again
        self._back.set()
        self.pushed_at = 0.0  # when «Продолжить» was said (48.9д): background work begun before it goes once still
        self.on_change: Callable[[], None] | None = None  # set by the server: the window hears of «отдана» (48.9д)
        self.on_take: list[Callable[[str], None]] = []  # (68.7) told who takes the card: the talk's server makes room
        self.asked: dict[str, int] = {}  # who asks the local models now -> how many (48.9а)
        # set by the server (48.9б2): the card's load now, % - the status monitor's look; what else is on it - 43.6's:
        # a game (48.9б3: one Windows or 43.6 knows, or drawing now - not a launcher by its folder's name) or another
        # program's model (after 45.5) - {"kind": "game" | "drawing" | "program", "name", "gib"?}, None - nothing;
        # «drawing» - no known game, drawing hard now (portion 11)
        self.load: Callable[[], float | None] = lambda: None
        self.fresh_load: Callable[[], bool] = lambda: True
        self.other: Callable[[], dict | None] = lambda: None
        # when what `other` says was looked at (time.monotonic, 43.6's look every CHECK_S); by default now
        self.looked: Callable[[], float] = time.monotonic
        # the person's work without them on local models, one at a time (61.8): a run, a goal's turn, the judge
        self.lane = asyncio.Semaphore(1)
        self._person = asyncio.Event()  # no local request or turn of the person now (portion 6): their work goes on
        self._person.set()
        self._aside: dict[str, int] = {}  # turns of `asked` waiting aside now (`aside`) -> how many
        self._answers = 0  # local chat models' answers going on now: past the gate, at llama-swap (`answering`)
        self._silent = asyncio.Event()  # none of them: one who unloads every model goes on (`after_answers`)
        self._silent.set()
        self._hushed = 0  # (О4) how many times their count has come to none: `after_answers(once=True)` looks at it
        # (66.4) the person's local turns working now -> their model; a turn waiting aside or at `by_turns` holds none
        self._holding: dict[Turn, str] = {}
        self._held_moved = asyncio.Event()  # set when a turn lets its model go: those waiting look again

    @contextlib.asynccontextmanager
    async def unattended(self, local: bool = True) -> AsyncIterator[None]:
        """Work without the person in this scope - on a local model (`local`), after the one before it in `lane`."""
        if not local:
            yield
            return
        await self.lane.acquire()
        try:
            yield
        finally:
            self.lane.release()

    def still(self) -> bool:
        """Nothing on the card now (48.9б2): no local request, nobody holds it, its load under BUSY_PCT, no game on
        it - one in its menu or paused loads it little and comes back any moment -, nor another program's model
        (after 45.5: it loads the card little between its answers)."""
        load = self.load()
        return (not self.asked and not self.holder and not self.given and (load is None or load < BUSY_PCT)
                and not self.other())  # fmt: skip

    @contextlib.contextmanager
    def asking(self, who: str | None = None) -> Iterator[None]:
        """A local request - or a turn, a completion - goes on in this scope: counted as `who`'s (by default, whose
        the context says)."""
        who = who or ASKER.get()
        self._count(who, 1)
        try:
            yield
        finally:
            self._count(who, -1)

    @contextlib.contextmanager
    def turn(self, who: str, local: bool, conversation: str = "") -> Iterator[Turn]:
        """A chat's turn - its answer with its tools - counted on the card as `who`'s from start to end when its model
        is local (48.9а); what it waits for in the middle - the person, its delegated tasks - it waits for in `aside`
        (portion 6). Its model changed midway - the planner's plan made, the spare taking over - the count follows
        (`Turn.relocal`, the agents' audit, A7). In a coroutine, not an async generator (HELD is reset in the context
        it was set in)."""
        counted = Turn(self, who, local, conversation)
        token = HELD.set((self, who, counted) if local else None)
        if local:
            self._count(who, 1)
        try:
            yield counted
        finally:
            if counted.local:
                self._count(who, -1)
            self.let_model_go(counted)
            HELD.reset(token)

    def other_model(self, turn: Turn, model: str) -> Turn | None:
        """(66.4) Another of the person's local turns working now with another model than `model`."""
        return next((t for t, m in self._holding.items() if t is not turn and m != model), None)

    async def by_turns(self, turn: Turn, model: str, cancel: asyncio.Event,
                       told: Callable[[Turn], Awaitable[None]]) -> None:  # fmt: skip
        """(66.4) Before each local request of the person's turn: while another of theirs works with another local
        model, it waits for that turn's end - or its wait aside - whole (`told` once for each turn it waits for); then
        it holds its own model, till its end or its own wait aside. The user's «Стоп» ends the wait."""
        said: Turn | None = None
        while not cancel.is_set():
            moved = self._held_moved  # taken before the look: a change while `told` is said is not missed
            other = self.other_model(turn, model)
            if other is None:
                self._holding[turn] = model
                return
            if other is not said:
                said = other
                await told(other)
            await _either(cancel, moved)

    def let_model_go(self, turn: Turn) -> None:
        """(66.4) The turn ends, or waits aside: those waiting for its model look again."""
        if self._holding.pop(turn, None) is not None:
            self._held_moved.set()
            self._held_moved = asyncio.Event()

    @contextlib.contextmanager
    def answering(self) -> Iterator[None]:
        """A local chat model's answer goes on in this scope - past the gate, asked of llama-swap (the Studio's
        audit, Б11). `asked` counts it from before the gate: one waiting there for the card would be waited for by
        the card's holder, for ever."""
        self._answers += 1
        self._silent.clear()
        try:
            yield
        finally:
            self._answers -= 1
            if not self._answers:
                self._hushed += 1
                self._silent.set()

    async def after_answers(self, cancel: asyncio.Event, told: Callable[[bool], Awaitable[None]] | None = None, *,
                            once: bool = False) -> None:  # fmt: skip
        """Until no local chat model's answer goes on - or the work's «Стоп» (the Studio's audit, Б11). For the one
        that holds the card from chats and is about to unload every model llama-swap holds - «Улучшить ролик», a
        piece of sound: new answers wait at the gate, but the unload cut the one going on in the middle of a word
        (the live check with a real model, 2026-12-05: the stream ended with no [DONE]). («Доделки» П11) `told` -
        True when it has to wait, False once the wait is over: the window says what the work waits for - it said «в
        очереди» and «0 %». (О4, the live check of 2026-12-07) `once` - only the answers going on now, until their
        count has come to none once: for one that does not hold the card from chats (a picture), whose wait the new
        answers passing the gate meanwhile - an agent's run, request after request - would make endless."""
        if not self._answers or cancel.is_set():
            return
        hushed = self._hushed
        if told is not None:
            await told(True)
        while self._answers and not cancel.is_set() and not (once and self._hushed != hushed):
            await _either(cancel, self._silent)
        if told is not None:
            await told(False)

    def person_busy(self) -> bool:
        """A local request or turn of the person goes on (portion 6)."""
        return not self._person.is_set()

    async def after_person(self, cancel: asyncio.Event) -> None:
        """Work without the person, before its next local request: until no local turn of theirs goes on - or the
        user stops it (portion 6)."""
        while not self._person.is_set() and not cancel.is_set():
            await _either(cancel, self._person)

    def _count(self, who: str, by: int, counts: dict[str, int] | None = None) -> None:
        """`who` asks the local models `by` more (or fewer) - or, in `_aside`, waits aside: whether the person is at
        work on them now follows. Tuning and a trial look at `asked` alone: a turn waiting aside holds them back."""
        counts = self.asked if counts is None else counts
        if (left := counts.get(who, 0) + by) > 0:
            counts[who] = left
        else:
            counts.pop(who, None)
        if any(rank(asker) == 1 and n > self._aside.get(asker, 0) for asker, n in self.asked.items()):
            self._person.clear()
        else:
            self._person.set()

    def try_take(self, holder: str, *, chats: bool = False, stop: Callable[[], None] | None = None,
                 model: str = "") -> bool:  # fmt: skip
        """The card for `holder` if nobody holds it - at once, with no `await` between the look and the take; `chats` -
        local chat models wait for it too; `stop` - how a senior stops it (48.9б1; said again, it changes nothing);
        `model` - the one it works with (48.9г). A junior holding the card is stopped here - the caller looks again
        once it is given. Given to the person, nobody takes it (48.9г): their own action takes it back first."""
        if self.given or self._unconfirmed:
            return False
        if self.holder:
            self._stop_for(holder)
            return False
        self.holder, self._stop, self.model = holder, stop, model
        self._given.clear()
        if chats:
            self.free.clear()
        for heard in list(self.on_take):  # (68.7) the talk's server on the card makes room for whoever takes it
            heard(holder)
        return True

    async def take(self, holder: str, *, chats: bool = False, stop: Callable[[], None] | None = None,
                   model: str = "") -> None:  # fmt: skip
        """The card for `holder`, once the one holding it lets it go - a junior is stopped first; given to the person
        - once they take it back."""
        while not self.try_take(holder, chats=chats, stop=stop, model=model):
            await (self._back.wait() if self.given else self._given.wait())

    def keep_on(self, holder: str, *, chats: bool, model: str) -> None:
        """`holder` has the card already and begins another work on it (a film's next scene on a card kept since
        the job before): what it said when it took the card is said anew - the model it works with now, and local
        chats wait if this work needs them to (the Studio's audit, А4). A gate closed by the work before stays
        closed: it opens when the card is given. One that does not hold the card changes nothing."""
        if self.holder != holder:
            return
        self.model = model
        if chats:
            self.free.clear()

    def give(self, holder: str) -> None:
        """`holder` lets the card go; one that does not hold it changes nothing."""
        if self.holder != holder:
            return
        self.holder, self._stop, self.model, self.note = "", None, "", ""
        if self._unconfirmed:
            return
        self.free.set()
        self._given.set()

    def unconfirmed(self, model: str) -> None:
        """A video may still be running. Even a manual request waits for evidence of unload."""
        self._unconfirmed = model, time.monotonic()
        self.free.clear()
        self._given.clear()

    def observed(self, began: float, local: dict) -> None:
        """Ignore a status request already in flight at the failed stop, and an unreachable engine."""
        if not self._unconfirmed or not local.get("reachable"):
            return
        model, since = self._unconfirmed
        if began <= since or any(not row.get("model") or row["model"] == model for row in local["running"]):
            return
        self._unconfirmed = None
        if not self.holder:
            self.free.set()
            self._given.set()

    def give_away(self) -> None:
        """«Выгрузить» (48.9г): whoever holds the card is stopped - whatever its rank - and the card is the person's."""
        self.given = True
        self._back.clear()
        if self.holder and self._stop is not None:
            self._stop()
        self.changed()

    def take_back(self) -> None:
        """The person's own action (48.9г: rank 1): the card given to them is theirs to use - and everyone's again."""
        if self.given:
            self.given = False
            self._back.set()
            self.changed()

    def go_on(self) -> None:
        """«Продолжить» (48.9д): the card given back, and what waited goes on at once - background work too."""
        self.pushed_at = time.monotonic()
        self.take_back()

    def state(self) -> dict[str, bool]:
        return {"given": self.given}

    def changed(self) -> None:
        """«Отдана» or the Studio's queue held came or went: the window is told (48.9д)."""
        if self.on_change is not None:
            self.on_change()

    def let_go(self, model_id: str) -> None:
        """A model removed (48.9г): the holder working with it stops, as by «Выгрузить»; the card is not given."""
        if self.holder and self.model == model_id and self._stop is not None:
            self._stop()

    async def until_let_go(self, seconds: float) -> None:
        """Until nobody holds the card - `seconds` at most."""
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._given.wait(), seconds)

    def _stop_for(self, who: str) -> None:
        """`who` needs the card: a junior holding it is stopped - and gives it once it has let go (48.9б1)."""
        if self.holder and self._stop is not None and senior(who, self.holder):
            self._stop()

    def words(self) -> str:
        """What a local chat waiting at the gate is told: who holds the card from it - or that it is the person's
        (48.9г: their work without them waits)."""
        if self._unconfirmed:
            return tr(STOP_UNKNOWN)
        if self.given and rank(ASKER.get()) > 1:
            return tr(GIVEN_WORDS)
        if self.holder not in WORDS or self.free.is_set():
            return ""
        return self.note or tr(WORDS[self.holder])

    async def gate(self, cancel: asyncio.Event) -> bool:
        """A local chat model's answer waits here while the card is held from chats (the llama-swap provider asks
        before each); whether it waited. A junior holding it - tuning, an install's trial - is stopped first (48.9б1,
        48.9в), a chat model's trial too, which does not hold the card from chats: its question is let go and
        llama-swap's queue is the asker's. Given to the person (48.9г): their own request takes it back, their work
        without them waits until they do. The user's «Стоп» ends the wait. The wait is the turn's `Stood.gate_s`
        (ВО101); two requests of it waiting at once - one clock."""
        stood = STOOD.get()
        if stood is None or stood.gating is not None:
            return await self._gate(cancel)
        stood.gating = time.monotonic()
        try:
            return await self._gate(cancel)
        finally:
            stood.gate_s += time.monotonic() - stood.gating
            stood.gating = None

    async def _gate(self, cancel: asyncio.Event) -> bool:
        who, waited = ASKER.get(), False
        if self.given and rank(who) == 1:
            self.take_back()
        if self.given:
            waited = True
            await _either(cancel, self._back)
            if cancel.is_set():
                return True
        self._stop_for(who)
        if self.free.is_set():
            return waited
        await _either(cancel, self.free)
        return True


class Turn:
    """A turn counted on the card (`GpuCard.turn`): whether its model is local now; its chat (66.4: what one waiting for
    it is told)."""

    def __init__(self, card: GpuCard, who: str, local: bool, conversation: str = "") -> None:
        self._card, self._who, self.local, self.conversation = card, who, local, conversation

    def relocal(self, local: bool) -> None:
        """Its model is local now, or not: counted on the card from here on, or let go (A7). Called in the turn's
        own context - HELD is that context's -, not while it waits aside."""
        if local == self.local:
            return
        self.local = local
        self._card._count(self._who, 1 if local else -1)
        HELD.set((self._card, self._who, self) if local else None)
        if not local:  # (66.4) a cloud model now: the card's model is not its
            self._card.let_model_go(self)


@contextlib.contextmanager
def aside() -> Iterator[None]:
    """The turn counted in this context waits here for the person - an approval, a question - or for work without
    them (its delegated tasks): meanwhile it does not hold that work back, or it would wait for itself (portion 6).
    Nested, or with no local turn here - nothing."""
    stood, began = STOOD.get(), time.monotonic()
    try:
        with _aside_on_the_card():
            yield
    finally:
        if stood is not None:  # the same turn's clock, whichever task of it waited
            stood.seconds += time.monotonic() - began


@contextlib.contextmanager
def _aside_on_the_card() -> Iterator[None]:
    held = HELD.get()
    if held is None:
        yield
        return
    card, who, turn = held
    HELD.set(None)  # one inside it lets nothing go again; what it starts holds nothing of this turn's
    card._count(who, 1, card._aside)
    card.let_model_go(turn)  # (66.4) another chat's model may go meanwhile: its next request waits for it again
    try:
        yield
    finally:
        card._count(who, -1, card._aside)
        HELD.set(held)


async def _either(cancel: asyncio.Event, event: asyncio.Event) -> None:
    """Until `event` is set or the user stops."""
    stopping = asyncio.ensure_future(cancel.wait())
    waiting = asyncio.ensure_future(event.wait())
    try:
        await asyncio.wait({stopping, waiting}, return_when=asyncio.FIRST_COMPLETED)
    finally:  # the one waiting cancelled too (the hub closes): its two waits do not stay behind it
        for each in (stopping, waiting):
            each.cancel()


class Quiet:
    """Whether the card has been still for QUIET_S, as one waiter looks at it - each look, every few seconds (48.9б2).
    Counted from the waiter's start: a stopped one does not come back at once."""

    def __init__(self, card: GpuCard) -> None:
        self._card = card
        self._since = self._began = time.monotonic()

    def look(self) -> bool:
        """Whether it goes now - once still after «Продолжить» said since it began (48.9д)."""
        now = time.monotonic()
        if not self._card.fresh_load() or not self._card.still():
            self._since = now
            return False
        return self._card.pushed_at >= self._began or now - self._since >= QUIET_S


class Played:
    """Whether a game - or another program's model (after 45.5) - was on the card while tuning or a trial had it
    (48.9б4): the work does not give way to a game begun meanwhile - the quiet is looked at before it starts -, but what
    it found then is not kept: its numbers, its verdict were the game's too. `look` - now, or once since it began;
    `watch` looks every few seconds beside the work (43.6 looks at the programs every CHECK_S: a game shorter than that
    may pass unseen). Only a look at the programs made since the work began counts: an older one does not know what
    the work itself loaded - AFO's own model, loaded just as another's left, was read as that other's while the card's
    use went up (the live check after 45.5)."""

    def __init__(self, card: GpuCard) -> None:
        self._card = card
        self._since = time.monotonic()
        self.seen = False

    def look(self) -> bool:
        self.seen = self.seen or (self._card.looked() >= self._since and bool(self._card.other()))
        return self.seen

    async def watch(self, every: float) -> None:
        while not self.look():
            await asyncio.sleep(every)
