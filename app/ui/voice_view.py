"""Settings → «Голос» (68.6): what the hub keeps of the person's dictation. The language it is heard in - «Как язык
окна» unless chosen (the decision В3 of stage 68) - with the recogniser that hears it: here, on its way (how far), or
not here with «Скачать», which goes as «Звук фильма…» fetches a part; and the person's own words - what the recogniser
writes for a word and how it is to be written (common/own_words.py: what is wrong said at once, before it is sent).
The chat's microphone and the dictation by the key hear the same language and the same words: the hub changes each
phrase it hears. The key and how it is held are the window's own (app/ui/dictation.py).

A change goes to the hub at once; while one is on its way the next waits, and the latest state is sent after it -
two at a time could arrive the other way round and leave the older one kept."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QObject, Signal, Slot

from common import i18n, own_words, tongues
from common.i18n import decimal, tr
from common.plain_errors import plain

if TYPE_CHECKING:
    from .controller import Controller


def weight(size: object) -> str:
    """A model's size as the hub says it: «422 МБ», «1,1 ГБ»."""
    size = int(size or 0)
    if size < 2**30:
        return tr("{size} МБ", size=round(size / 2**20))
    return tr("{size} ГБ", size=decimal(f"{size / 2**30:.1f}"))


class VoiceView(QObject):
    changed = Signal()

    def __init__(self, app: Controller):
        super().__init__(app)
        self.app = app
        self._state: dict[str, Any] = {}  # the hub's: language, words, languages ({} - not asked yet)
        self._language = ""
        self._words: list[dict[str, str]] = []
        self._sounds: dict[str, Any] = {}  # the engine of sound and its parts (/v1/sound): the recognisers' state
        self._saving = False
        self._wanted: dict[str, Any] = {}  # changed while a save was on its way: sent after it

    # ================= for QML =================

    @Property(bool, notify=changed)
    def loaded(self) -> bool:
        return bool(self._state)

    @Property(str, notify=changed)
    def language(self) -> str:
        return self._language

    def _part(self, code: str) -> dict[str, Any]:
        """The part of the engine of sound that hears this language, as the hub has it now; {} - not said yet."""
        part = next((t["part"] for t in self._state.get("languages") or [] if t["id"] == code), "")
        return next((p for p in self._sounds.get("parts") or [] if p["id"] == part), {}) if part else {}

    def _note(self, code: str) -> str:
        """Who hears a language, and whether it is here: «GigaAM v3 · установлена»."""
        part = self._part(code)
        if not part:
            return ""
        name = next((m["name"] for m in part.get("models") or [] if m["id"] == part.get("model")), part.get("name", ""))
        state = {"ready": tr("установлена"), "loading": tr("скачивается")}.get(part.get("state", ""))
        return f"{name} · {state or tr('не скачана, {size}', size=weight(part.get('size')))}"

    @Property(list, notify=changed)
    def languageChoices(self) -> list:
        """«Как язык окна» first, then the languages a dictation is heard in, each with who hears it; [] - the hub
        has not said yet."""
        if not self._state:
            return []
        window = i18n.language()
        return [{"id": "", "name": tr("Как язык окна — {language}", language=tongues.name(window)),
                 "note": self._note(window), "selected": not self._language},
                *({"id": t["id"], "name": t["name"], "note": self._note(t["id"]), "selected": t["id"] == self._language}
                  for t in self._state.get("languages") or [])]  # fmt: skip

    @Property(str, notify=changed)
    def languageName(self) -> str:
        return next((c["name"] for c in self.languageChoices if c["selected"]), "")

    @Property("QVariantMap", notify=changed)
    def hearer(self) -> dict:
        """The recogniser of the language heard now: its name, its part's, ready / loading (how far) / missing (its
        size), why its download failed; {} - not said yet."""
        part = self._part(self._language or i18n.language())
        if not part:
            return {}
        name = next((m["name"] for m in part.get("models") or [] if m["id"] == part.get("model")), part.get("name", ""))
        total, got = int(part.get("total") or part.get("size") or 0), int(part.get("got") or 0)
        return {"id": part.get("model", ""), "name": name, "part": part.get("name", ""), "state": part.get("state", ""),
                "size": weight(part.get("size")), "percent": round(100.0 * got / total) if total else 0,
                "error": plain(part.get("error") or "")}  # fmt: skip

    @Property(list, notify=changed)
    def words(self) -> list:
        return [dict(w) for w in self._words]

    # ================= from the hub =================

    @Slot()
    def load(self) -> None:
        """The page shown: the dictation as the hub keeps it, and the engine's parts."""
        if self.app.client is None:
            return
        client, app = self.app.client, self.app
        app._call(client.dictation, self._take,
                  lambda e: app.show_error(tr("Не прочитать настройки голоса: {error}", error=e)))  # fmt: skip
        app._call(client.sound, self._take_sound, lambda _e: None)  # without it the recogniser is not named

    def _take(self, state: dict[str, Any]) -> None:
        if self._saving or self._wanted:  # a change of the person's is on its way: theirs is the newer
            return
        self._state = state or {}
        self._language = str(self._state.get("language") or "")
        self._words = [{"heard": str(w["heard"]), "written": str(w["written"])} for w in self._state.get("words") or []]
        self.changed.emit()

    def _take_sound(self, state: dict[str, Any]) -> None:
        self._sounds = state or {}
        self.changed.emit()

    def on_event(self, kind: str, payload: dict[str, Any]) -> None:
        if kind == "sound.changed":  # a part's download: how far, done, stopped
            self._take_sound(payload)

    # ================= the person's changes =================

    def _save(self, change: dict[str, Any]) -> None:
        self._wanted.update(change)
        if not self._saving:
            self._send()

    def _send(self) -> None:
        body, self._wanted = self._wanted, {}
        self._saving = True

        def done(state: dict[str, Any]) -> None:
            self._saving = False
            if self._wanted:
                self._send()
            else:
                self._take(state)

        def failed(error: Exception) -> None:
            self._saving, self._wanted = False, {}
            self.app.show_error(tr("Не сохранить настройки голоса: {error}", error=error))
            self.load()  # back to what the hub keeps

        if not self.app._call(lambda: self.app.client.set_dictation(**body), done, failed):
            self._saving, self._wanted = False, {}

    @Slot(str)
    def setLanguage(self, code: str) -> None:
        """«Язык диктовки»: one of the languages listed, or "" - the window's."""
        known = {t["id"] for t in self._state.get("languages") or []}
        if code == self._language or (code and code not in known):
            return
        self._language = code
        self.changed.emit()
        self._save({"language": code})

    @Slot(str, str, result=str)
    def addWord(self, heard: str, written: str) -> str:
        """«Добавить»: "" - kept (a word heard alike before is written the new way now); else what is wrong."""
        try:
            words = own_words.checked([*self._words, {"heard": heard, "written": written}])
        except own_words.OwnWordsError as exc:
            return str(exc)
        self._words = words
        self.changed.emit()
        self._save({"words": [dict(w) for w in words]})
        return ""

    @Slot(int)
    def removeWord(self, index: int) -> None:
        if 0 <= index < len(self._words):
            del self._words[index]
            self.changed.emit()
            self._save({"words": [dict(w) for w in self._words]})

    @Slot()
    def getModel(self) -> None:
        """«Скачать»: the recogniser of the language heard now - as «Звук фильма…» fetches a part."""
        if (found := self.hearer) and found["state"] == "missing":
            self.app.film_view.getSound(found["id"])

    @Slot()
    def stopModel(self) -> None:
        if (found := self.hearer) and found["state"] == "loading":
            self.app.film_view.stopSound(found["id"])
