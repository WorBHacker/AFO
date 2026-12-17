"""AFO's own updates in the window (step 10.4d): Settings → «О программе» says which AFO this is and whether a newer
one is out, downloads it on a click and installs it after a question - the window closes and opens again on the new
version. A newer version is said once in the status line; a checkout of the code is told to update with git."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QObject, Signal, Slot

from common.i18n import tr

if TYPE_CHECKING:
    from .controller import Controller

TOLD_KEY = "release/told"  # in app.ini: the version the status line has already told of


def status_text(state: dict[str, Any], size: str) -> str:
    """The line under the version in Settings."""
    job = state.get("job") or {}
    status, current, latest = job.get("status"), state.get("current", ""), state.get("latest", "")
    if status == "updated" and not state.get("newer"):  # a newer one out already says itself (below)
        return tr("AFO обновлена до {version}", version=job.get("version", current))
    if status == "failed":
        return job.get("error", "")
    if status == "downloading":
        return tr("Скачивается AFO {version}…", version=job.get("version", latest))
    if status == "ready":
        ready = tr("AFO {version} скачана — можно ставить", version=job.get("version", latest))
        if state.get("newer") and latest and job.get("version") and job["version"] != latest:  # Н16: found since
            ready += tr("; вышла и AFO {latest}", latest=latest)
        return ready
    if status == "installing":
        return tr("Ставится AFO {version}: окно закроется и откроется снова", version=job.get("version", latest))
    if state.get("newer"):
        return tr("Есть AFO {latest} ({size}) — у вас {current}", latest=latest, size=size, current=current)
    if state.get("error"):
        return tr("Не удалось проверить обновления: {error}", error=state["error"])
    if state.get("checked"):
        return tr("AFO {version} — самая новая версия", version=current)
    # before a check: says what it is - a bare «AFO 0.1.0» under «Обновления» read as an update offered (Д16.3)
    return tr("Установлена AFO {version}, обновления ещё не проверялись", version=current) if current else ""


class ReleaseView(QObject):
    changed = Signal()

    def __init__(self, app: Controller):
        super().__init__(app)
        self.app = app
        self._state: dict[str, Any] = {}
        self._checking = False
        self._auto_asked: bool | None = None  # a pick of the auto-check on its way to the hub
        self._auto_next: bool | None = None  # a pick made meanwhile: sent after that one's answer

    # ================= for QML =================

    @Property(str, notify=changed)
    def text(self) -> str:
        from .chat_pane import file_size

        return status_text(self._state, file_size(int(self._state.get("size") or 0)))

    @Property(str, notify=changed)
    def note(self) -> str:
        """A checkout told to update with git; and the window and the hub of two AFO versions (the settings' audit,
        Н22: after `git pull` and a restart of the window alone the sheet's top line was the window's version, the
        update state under it the hub's)."""
        from common import __version__

        notes = []
        hub = self._state.get("current", "")
        if hub and hub != __version__:
            notes.append(tr("Окно — AFO {window}, хаб — AFO {hub}: остановите хаб («Настройки → Хаб и хранение → "
                            "Остановить хаб и выйти») и запустите AFO снова, чтобы версии совпали.", window=__version__,
                            hub=hub))  # fmt: skip
        if self._state.get("newer") and self._state.get("installed") is False:
            notes.append(tr("Это рабочая копия AFO: обновите её через git pull."))
        return " ".join(notes)

    @Property(bool, notify=changed)
    def known(self) -> bool:
        """The hub has said its update state: before it the auto-check shows neither choice (the settings' audit,
        Н18)."""
        return bool(self._state)

    @Property(str, notify=changed)
    def latest(self) -> str:
        return self._state.get("latest", "")

    @Property(str, notify=changed)
    def notesUrl(self) -> str:
        return self._state.get("url", "") if self._state.get("newer") else ""

    def _status(self) -> str:
        return (self._state.get("job") or {}).get("status", "idle")

    @Property(bool, notify=changed)
    def canDownload(self) -> bool:
        """«Скачать AFO {latest}»: a newer one out and nothing on its way - or one downloaded that is older than it
        (the settings' audit, Н16: a check found 0.1.20 with 0.1.19 ready, and 0.1.20 could not be fetched until
        0.1.19 was installed)."""
        job = self._state.get("job") or {}
        older = self._status() == "ready" and job.get("version") != self._state.get("latest")
        return bool(self._state.get("newer") and self._state.get("installed")) and (older or self._status() in (
            "idle", "failed", "cancelled", "updated"))  # updated: to the version before this newer one  # fmt: skip

    @Property(bool, notify=changed)
    def canInstall(self) -> bool:
        return bool(self._state.get("installed")) and self._status() == "ready"

    @Property(bool, notify=changed)
    def busy(self) -> bool:
        return self._status() in ("downloading", "installing")

    @Property(bool, notify=changed)
    def downloading(self) -> bool:
        return self._status() == "downloading"

    @Property(bool, notify=changed)
    def failed(self) -> bool:
        return self._status() == "failed"

    @Property(float, notify=changed)
    def progress(self) -> float:
        job = self._state.get("job") or {}
        return job.get("done", 0) / job["total"] if job.get("total") else 0.0

    @Property(bool, notify=changed)
    def auto(self) -> bool:
        """The hub's - or the last pick, on its way (the settings' audit, Н23)."""
        if self._auto_next is not None:
            return self._auto_next
        if self._auto_asked is not None:
            return self._auto_asked
        return self._state.get("auto", True) is not False

    @Property(bool, notify=changed)
    def checking(self) -> bool:
        """«Проверить обновления» asked, not answered: the button says «Проверяю…» and is off (the settings' audit,
        Н17: nothing was seen for up to 30 s, and each click more sent a check)."""
        return self._checking

    # ================= the hub =================

    def _set(self, state: dict[str, Any]) -> None:
        self._state = state
        self.changed.emit()
        job = state.get("job") or {}
        told = str(self.app.settings.value(TOLD_KEY, "") or "")
        if job.get("status") == "updated" and told != "updated " + job.get("version", ""):
            self.app.settings.setValue(TOLD_KEY, "updated " + job.get("version", ""))
            self.app.flash(tr("AFO обновлена до {version}", version=job.get("version", "")))
        elif state.get("newer") and state.get("auto") is not False and told != state.get("latest"):
            self.app.settings.setValue(TOLD_KEY, state.get("latest", ""))
            self.app.flash(tr("Есть AFO {version} — «Настройки → О программе»", version=state.get("latest", "")))

    def _ask_hub(self, call) -> None:
        """No hub: said, as every button of the window says it (the settings' audit, Н18: nothing happened)."""
        self.app.call_or_fail(call, self._set, lambda e: self.app.show_error(tr("Обновление AFO: {error}", error=e)))

    @Slot()
    def load(self) -> None:
        if self.app.client is not None:
            self.app._call(lambda: self.app.client.release(), self._set, lambda _e: None)

    @Slot()
    def check(self) -> None:
        """One check at a time, said while it goes (Н17)."""
        if self._checking:
            return
        self._checking = True
        self.changed.emit()

        def end() -> None:
            self._checking = False
            self.changed.emit()

        def failed(error: Exception) -> None:
            end()
            self.app.show_error(tr("Обновление AFO: {error}", error=error))

        self.app.call_or_fail(lambda: self.app.client.release_check(), lambda state: (end(), self._set(state)), failed)

    @Slot()
    def download(self) -> None:
        self._ask_hub(lambda: self.app.client.release_download())

    @Slot()
    def cancel(self) -> None:
        self._ask_hub(lambda: self.app.client.release_cancel())

    @Slot()
    def install(self) -> None:
        # the version downloaded - the newest found may be newer since (the settings' audit, Н16)
        version = (self._state.get("job") or {}).get("version") or self._state.get("latest", "")

        def decide(yes: bool | None) -> None:
            if yes:
                self._ask_hub(lambda: self.app.client.release_install())

        words = tr("AFO закроется, поставит новую версию и откроется снова. Разговоры, проекты и модели останутся; "
                   "задачи агента, которые идут сейчас, прервутся.")  # fmt: skip
        self.app._ask(tr("Установить AFO {version}?", version=version), words, tr("Установить"), decide)

    @Slot(bool)
    def setAuto(self, on: bool) -> None:
        """One pick on its way at a time, the last one made meanwhile after it: two side by side could cross - the
        hub keep the first, or the window show the first answer after the second (the settings' audit, Н23)."""
        if self._auto_asked is not None:
            self._auto_next = on
            self.changed.emit()
            return
        self._auto_asked = on
        self.changed.emit()

        def after() -> None:
            self._auto_asked, following, self._auto_next = None, self._auto_next, None
            if following is not None and following != (self._state.get("auto", True) is not False):
                self.setAuto(following)
            else:
                self.changed.emit()

        def failed(error: Exception) -> None:
            self.app.show_error(tr("Обновление AFO: {error}", error=error))
            after()

        self.app.call_or_fail(lambda: self.app.client.set_release_auto(on), lambda state: (self._set(state), after()),
                              failed)  # fmt: skip

    def on_event(self, kind: str, payload: dict[str, Any]) -> None:
        job = payload.get("job")
        if kind == "release.changed" and job and job.get("status") == "downloading" and self._state:
            self._state = {**self._state, "job": job}  # progress: no call to the hub for it
            self.changed.emit()
        else:
            self.load()
