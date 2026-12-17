"""The hub's live events (WebSocket /v1/events) on a background thread, handed to the GUI as Qt signals.

The thread reconnects on its own. After a reconnect it asks for the stored events it missed (`since`), so a
finished answer or an error is never lost; streamed deltas are not stored, which is why the window reloads the
open chat when the connection comes back.
"""

from __future__ import annotations

import json
import logging
import threading
import time

from PySide6.QtCore import QThread, Signal
from websockets.exceptions import WebSocketException
from websockets.sync.client import connect

log = logging.getLogger("app.events")

TOPICS = [
    "chat.*",
    "models.*",
    "model.*",
    "memory.*",
    "mcp.*",
    "computer.*",
    "schedule.*",
    "mail.*",
    "connectors.*",  # (76.9) the catalog of connections; a chat's own (76.7)
    "sandbox.*",
    "goal.*",  # a chat's goal (D44)
    "proving.*",  # the proving ground and the models' exam (D45)
    "install.*",
    "gpu.*",  # the graphics card for models: programs moved, the switch (43.7)
    "visual.*",  # pictures: a job, its step and preview (29.5)
    "film.*",  # «Режиссёр»: a film and its scenes as they change (50.9)
    "sound.*",  # a film's added sound: the engine's parts as they are fetched (53.6)
    "enhance.*",  # «Улучшить ролик»: its parts as they are fetched (54.6)
    "fetch.*",  # a file by its link: how far it has come, done, failed (63.5)
    "setup.*",
    "release.*",  # AFO's own updates (10.4d)
    "tune.*",  # launch settings by measurement (15.2)
    "system.*",
    "secrets.*",
    "connections.*",
    "autostart.*",
    "llama_swap.*",
    "llama.*",
    "editor.command",
    "telegram.*",
    "budget.*",
    "project.*",
    "processes.*",
    "process.*",
    "port.*",
    "git.*",
    "terminal.*",
    "card.*",
    "note.*",
    "links.*",
    "link.*",
    "tools.*",  # ripgrep fetched by the hub (hub/ripgrep.py)
    "hub.*",
    "approval.*",
    "claude_code.*",
    "chatgpt.*",
    "file.*",
    "history.*",  # a project file's new versions (hub/history.py)
    "rules.*",
    "run.*",
    "agents.*",
    "agent.*",
    "programs.*",
    "program.*",
    "quick.*",  # (67.4) the answer of «Спросить AFO»: its pieces, its end, its error
    "privacy.*",  # (67.0б) «Только локальные модели» turned in this window or another
    "document.*",  # (71.7) a long document read as its message goes: how far it is
    "canvas.*",  # (72.2) a chat's canvas changed or deleted, here or in another window
    "council.*",  # (81.4) a council's answers as they come, its summary
    "personal.*",  # (83.3) «Фильтр личного»: names not looked for - said
    "knowledge.*",  # (84.5) «База знаний»: a folder's reading as it goes
    "transcript.*",  # (86.4) «Расшифровка»: a recording heard as it goes
    "dub.*",  # (87.6) «Перевести ролик»: a video being translated
    "voices.*",  # (88.3) «Свой голос»: a voice added or deleted
    "persona.*",  # (90.5) «Персонажи»: one made, changed or deleted
    "translation.*",  # (92.5) «Перевод документов»: its terms, how far, done
    "study.*",  # (93.4) «Учёба»: a set made part by part, the daily reminder
    "prompts.*",  # (94) «Запросы»: one saved, changed or deleted
    "presets.*",  # (80.4) the chats' named instructions changed: each place's list read anew
    "batch.*",  # (79.6) a batch: how far it went, its end
    "research.*",  # (77.6) a chat's research: its plan, how far it went, its report
    "speech.*",  # (74.2) a reading aloud: its pieces as they are ready, its end, its error, its stop
]
RECONNECT_S = 2.0
# (step О4) the link is up when the hub says `hub.subscribed` - after it replayed what the window missed; a hub that
# never says it (an older one) - this long after the window asked for its events
SUBSCRIBED_WAIT_S = 5.0


class EventThread(QThread):
    event = Signal(dict)
    connected = Signal(bool)

    def __init__(self, url: str, token: str, topics: list[str] | None = None, parent=None):
        super().__init__(parent)
        self._url = url
        self._token = token
        self._topics = topics or TOPICS
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()
        self.wait(5000)

    def run(self) -> None:
        last_id = 0  # the newest stored event already handed over; replays up to it are skipped
        while not self._stop.is_set():
            try:
                with connect(
                    self._url,
                    additional_headers={"Authorization": f"Bearer {self._token}"},
                    open_timeout=5,
                    close_timeout=1,
                    max_size=None,
                ) as ws:
                    hello = json.loads(ws.recv(timeout=5))
                    last_id = last_id or int(hello.get("payload", {}).get("last_event_id", 0))
                    ws.send(json.dumps({"op": "subscribe", "topics": self._topics, "since": last_id}))
                    # (step О4) «on line» only after the replay: said before it, the window took an answer whose end
                    # was still to be replayed for one the hub lost
                    waiting = time.monotonic() + SUBSCRIBED_WAIT_S
                    while not self._stop.is_set():
                        if waiting and time.monotonic() >= waiting:
                            waiting = 0.0
                            self.connected.emit(True)
                        try:
                            raw = ws.recv(timeout=0.5)
                        except TimeoutError:
                            continue
                        event = json.loads(raw)
                        event_id = event.get("id")
                        if event_id is not None:
                            if event_id <= last_id:
                                continue  # seen live before the subscription replayed it
                            last_id = event_id
                        if event.get("type") == "hub.subscribed":
                            if waiting:
                                waiting = 0.0
                                self.connected.emit(True)
                            continue
                        if event.get("type") == "pong":
                            continue
                        self.event.emit(event)
            except (OSError, TimeoutError, ValueError, WebSocketException) as exc:
                log.info("events: %s", exc.__class__.__name__ if not str(exc) else exc)
            if self._stop.is_set():
                break
            self.connected.emit(False)
            self._stop.wait(RECONNECT_S)
