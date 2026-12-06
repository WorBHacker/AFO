"""Only this computer's own programs may talk to the hub (D31).

A request whose Host is not this computer is refused: that is what a DNS-rebinding page sends. A
request carrying an Origin header is refused too: browsers add it to every cross-site request and
every WebSocket handshake, while the hub's clients (the app, Cline, Claude Code) send none.
"""

from __future__ import annotations

import logging

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from starlette.websockets import WebSocketClose

log = logging.getLogger("hub.security")


def hostname_of(host_header: str) -> str:
    """'127.0.0.1:8765' -> '127.0.0.1', '[::1]:8765' -> '::1', 'LocalHost' -> 'localhost'."""
    host = host_header.strip().lower()
    if host.startswith("["):
        return host[1 : host.find("]")] if "]" in host else host
    return host.rsplit(":", 1)[0] if host.count(":") == 1 else host


class LocalOnlyMiddleware:
    def __init__(self, app: ASGIApp, allowed_hostnames: frozenset[str], allowed_origins: frozenset[str]):
        self.app = app
        self.allowed_hostnames = allowed_hostnames
        self.allowed_origins = allowed_origins

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        reason = self.refusal(Headers(scope=scope))
        if reason is None:
            await self.app(scope, receive, send)
            return
        log.warning("refused %s %s: %s", scope["type"], scope.get("path", ""), reason)
        if scope["type"] == "http":
            await JSONResponse({"error": "forbidden", "detail": reason}, status_code=403)(scope, receive, send)
        else:
            await WebSocketClose(code=1008)(scope, receive, send)

    def refusal(self, headers: Headers) -> str | None:
        host = headers.get("host", "")
        if hostname_of(host) not in self.allowed_hostnames:
            return f"host {host!r} is not this computer"
        origin = headers.get("origin")
        if origin is not None and origin not in self.allowed_origins:
            return f"requests from web pages are not accepted (origin {origin!r})"
        return None


SETTINGS_MAX = 64 * 1024 * 1024  # a file of settings, as JSON in a request (the window takes a file up to 20 MB)
LIMITS = {"/v1/settings/import": SETTINGS_MAX}  # a path's beginning -> the most its body may be, in bytes


class BodyLimit:
    """A request body past its path's limit is refused by its length, with 413, before it is read (the settings'
    audit, Н69: a file of settings of a gigabyte was read whole into the hub's memory and parsed). A body sent
    without its length (chunked) is counted as it comes, up to the limit, and refused the same way past it; within
    it, what was read is given to the path as it came (N1 а)."""

    def __init__(self, app: ASGIApp, limits: dict[str, int] | None = None):
        self.app = app
        self.limits = LIMITS if limits is None else limits

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            path = scope.get("path", "")
            limit = next((most for start, most in self.limits.items() if path.startswith(start)), None)
            length = Headers(scope=scope).get("content-length", "")
            if limit is not None and length.isdigit() and int(length) > limit:
                await self.refuse(scope, receive, send, length, limit)
                return
            if limit is not None and not length.isdigit():
                read: list[Message] = []
                size = 0
                while True:
                    message = await receive()
                    read.append(message)
                    if message["type"] != "http.request":
                        break  # the client went away: the path hears it as it would have
                    size += len(message.get("body", b""))
                    if size > limit:
                        await self.refuse(scope, receive, send, f"over {size}", limit)
                        return
                    if not message.get("more_body", False):
                        break

                async def replay() -> Message:
                    return read.pop(0) if read else await receive()

                await self.app(scope, replay, send)
                return
        await self.app(scope, receive, send)

    @staticmethod
    async def refuse(scope: Scope, receive: Receive, send: Send, length: str, limit: int) -> None:
        from common.i18n import tr

        log.warning("refused %s: a body of %s bytes, past %s", scope.get("path", ""), length, limit)
        said = tr("запрос больше {size} МБ — такой файл AFO не читает", size=limit // (1024 * 1024))
        await JSONResponse({"detail": said}, status_code=413)(scope, receive, send)
