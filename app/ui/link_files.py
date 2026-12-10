"""The files fetched by their links, for the window (stage 63.5). The hub fetches a file (hub/fetched.py: the web's
rules, the limits, the cloud's own ways); this asks it, listens to its word (`fetch.changed`) and tells whoever asked:
the composer's row of a file, the Studio's picture, «Режиссёр»'s photo and music. Fetched, the file lies on this
computer (`path`) and is taken as one chosen from the disk.

The fetch is named here, before the hub is asked: its first word may come over the events' link before the answer to
the request does. A fetch not heard of for a while is asked about - the events' link may have dropped meanwhile."""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from PySide6.QtCore import QObject, QTimer

from common.i18n import tr

from ..hub_client import HubError

if TYPE_CHECKING:
    from .controller import Controller

QUIET_S = 3.0  # a fetch going on that the hub said nothing of for this long is asked about
LOOK_MS = 1000


def site_of(link: str) -> str:
    """What a link's row is called until the hub names the file: the link's site, else the link's beginning."""
    try:
        host = urlsplit(link if "://" in link else f"//{link}").hostname
    except ValueError:
        host = None
    return host or link[:60]


def coming(what: str, fetch: dict[str, Any]) -> str:
    """A fetch going on, in words for a button or a line: `what` («Скачиваю картинку») and how much has come - of
    how much, when the site says how large its file is."""
    from .controller import file_size  # the controller makes this module's object: not at its import

    got, total = int(fetch.get("got") or 0), int(fetch.get("total") or 0)
    if total:
        return tr("{what}: {got} из {size}", what=what, got=file_size(got), size=file_size(total))
    return tr("{what}: {got}", what=what, got=file_size(got)) if got else what


class LinkFiles(QObject):
    """`start(key, url, kind, told)`: the hub fetches the file, `told(fetch)` on the window's thread with each word of
    it - loading (`name`, `got`, `total`), done (`path`), failed (`error`). `drop(key)`: not wanted any more -
    nothing more is told, the hub stops the fetch and takes its file away."""

    def __init__(self, app: Controller):
        super().__init__(app)
        self.app = app
        self._told: dict[str, Callable[[dict[str, Any]], None]] = {}
        self._heard: dict[str, float] = {}  # when each fetch going on was last heard of
        self._asked: set[str] = set()  # those asked about now
        self._look = QTimer(self)
        self._look.setInterval(LOOK_MS)
        self._look.timeout.connect(self._ask_the_quiet)

    @staticmethod
    def new_key() -> str:
        return uuid.uuid4().hex

    def start(self, key: str, url: str, kind: str, told: Callable[[dict[str, Any]], None]) -> None:
        client = self.app.client
        self._told[key] = told
        self._heard[key] = time.monotonic()
        if client is None:
            self._say(self._failed(key, tr("нет связи с хабом")))
            return
        self.app.bg.run(lambda: client.fetch_link(url, kind, key), self._say,
                        lambda error: self._say(self._failed(key, str(error))))  # fmt: skip
        self._look.start()

    def drop(self, key: str) -> None:
        self._forget(key)
        client = self.app.client
        if client is not None and key:
            self.app.bg.run(lambda: client.drop_fetch(key), None, lambda _error: None)

    def stop_all(self) -> None:
        """The window closes: the fetches still going on are nobody's - the hub stops them."""
        for key in list(self._told):
            self.drop(key)

    def on_event(self, kind: str, payload: dict[str, Any]) -> None:
        if kind == "fetch.changed":
            self._say(payload.get("fetch") or {})

    @staticmethod
    def _failed(key: str, why: str) -> dict[str, Any]:
        return {"id": key, "state": "failed", "error": why, "name": "", "got": 0, "total": 0, "path": "",
                "picture": False}  # fmt: skip

    def _forget(self, key: str) -> None:
        self._told.pop(key, None)
        self._heard.pop(key, None)
        if not self._told:
            self._look.stop()

    def _say(self, fetch: dict[str, Any]) -> None:
        key = str(fetch.get("id") or "")
        told = self._told.get(key)
        if told is None:  # dropped, or its last word has been told already
            return
        self._heard[key] = time.monotonic()
        if fetch.get("state") != "loading":
            self._forget(key)
        told(fetch)

    def _ask_the_quiet(self) -> None:
        client, now = self.app.client, time.monotonic()
        if client is None:
            return
        for key, heard in list(self._heard.items()):
            if now - heard < QUIET_S or key in self._asked:
                continue
            self._asked.add(key)

            def answered(fetch: dict[str, Any], key: str = key) -> None:
                self._asked.discard(key)
                self._say(fetch)

            def refused(error: Exception, key: str = key) -> None:
                self._asked.discard(key)
                if isinstance(error, HubError) and error.status == 404:  # the hub was started anew: its fetch is gone
                    self._say(self._failed(key, tr("хаб перезапускался — скачайте файл ещё раз")))
                elif key in self._heard:
                    self._heard[key] = time.monotonic()  # the hub does not answer now: asked again later

            self.app.bg.run(lambda key=key: client.fetch_state(key), answered, refused)
