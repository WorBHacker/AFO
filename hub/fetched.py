"""A file fetched by its link (stage 63.5; the user's word of 2026-12-08: «нужна поддержка облачных файлов»). The
person gives a link - any address of a file, or a cloud's share link (hub/share_links.py makes it the address its
file comes from) -, and the hub fetches the file into the data folder: data/fetched/<id>/<the file's name>. No
account is signed in to: the link must be one anyone who has it may open. From there it is a file on this computer
as any other the person chooses: the window sends it with a message, the Studio takes it as a picture, «Режиссёр» as
the product's photo or the film's music.

The request goes by the web tool's rules through the web tool's own code (hub/web.py: `reach`): only http and https,
never this computer or its local network, the name looked up once and its checked address reached, each redirect
checked as the link was. Nothing of the person or the project goes with it: no cookie, no key, the program's plain
name. The file is never run and never unpacked; what it is for (`kind`) says how large it may be (LIMITS). A page in
place of a file, a file too large, a site that refuses - said in the person's words (`error`); a fetch stopped or
failed leaves nothing on the disk, and what a hub that died left half fetched goes when the next one starts.

Nothing is kept in the database: a fetch lives in memory until the window takes it away (`remove`) or the hub stops;
the files left behind go by the term of the other working copies (hub/retention.py). The window is told by
`fetch.changed` {fetch}; the id is the window's own when it names one - its row is there before the hub answers.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import shutil
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

import httpx

from common.i18n import tr

from . import attachments, share_links, web
from .cancelling import ended
from .events import EventBus

log = logging.getLogger(__name__)

# how large a file may be, by what it is fetched for: a message's file and a picture - as the hub takes a file sent
# with a message; music - as «Режиссёр» takes the person's own (director.MUSIC_BYTES: a test keeps the two in step)
LIMITS = {"file": attachments.MAX_BYTES, "picture": attachments.MAX_BYTES, "music": 200 << 20}
MOST = 4  # fetches going on at once
TOTAL_S = 30 * 60.0  # one fetch, whole: a site may send a byte now and then for hours
TICK_S = 0.2  # how often a fetch going on is told to the window
PIECE = 1 << 20  # written to the disk a megabyte at a time, off the loop
PAGE_BYTES = 256 << 10  # of a cloud's page or answer read: its question about a large file, where the file is
ROOM = 200 << 20  # left free on the disk after a fetch
ID = re.compile(r"[0-9a-f]{32}")
PART = ".part"  # a file while it comes
# the ending of a file whose name has none, by what the site says it is - of the kinds AFO reads
ENDINGS = {
    "image/png": ".png", "image/jpeg": ".jpg", "image/gif": ".gif", "image/webp": ".webp", "image/bmp": ".bmp",
    "application/pdf": ".pdf", "text/plain": ".txt", "text/csv": ".csv", "text/markdown": ".md",
    "application/json": ".json", "audio/mpeg": ".mp3", "audio/wav": ".wav", "audio/x-wav": ".wav",
    "audio/wave": ".wav", "audio/mp4": ".m4a", "audio/x-m4a": ".m4a", "audio/aac": ".aac", "audio/flac": ".flac",
    "audio/x-flac": ".flac", "audio/ogg": ".ogg", "audio/opus": ".opus",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": ".pptx",  # read since 71.1
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",  # 71.2
}  # fmt: skip
PAGES = (".html", ".htm", ".xhtml")  # a file that is a page itself: asked for by its name
_STAR = re.compile(r"filename\*\s*=\s*([^';]*)'[^']*'([^;]+)", re.I)
_NAMED = re.compile(r'(?<![\w*])filename\s*=\s*(?:"((?:[^"\\]|\\.)*)"|([^;]+))', re.I)


class FetchError(Exception):
    """A file that cannot be fetched as asked; the message is for the window."""

    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status


def said_name(disposition: str) -> str:
    """The name a site gives the file (Content-Disposition): `filename*` - any language, RFC 5987 - before
    `filename`; '' - none said."""
    if found := _STAR.search(disposition):
        with contextlib.suppress(LookupError, UnicodeDecodeError):
            return unquote(found.group(2).strip(), encoding=found.group(1).strip() or "utf-8", errors="strict")
    found = _NAMED.search(disposition)
    if found is None:
        return ""
    # a quoted name's own escapes alone (\" and \\): any other backslash is a folder's of Windows, cut off with it
    name = re.sub(r'\\(["\\])', r"\1", found.group(1)) if found.group(1) is not None else found.group(2).strip()
    with contextlib.suppress(UnicodeError):  # UTF-8 sent as it is, read as Latin-1 on the way: a Russian name
        name = name.encode("latin-1").decode("utf-8")
    return name


def name_of(disposition: str, url: str, kind: str) -> str:
    """The file's name on the disk: the one the site gives, else the link's last part - made a name Windows takes
    (`attachments.file_names`); one with no ending gets its kind's, when the site says a kind AFO reads."""
    name = said_name(disposition) or unquote(urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1])
    name = attachments.file_names([name or "file"])[0]
    ending = ENDINGS.get(kind.split(";")[0].strip().lower(), "")
    return name + ending if ending and not Path(name).suffix else name


def is_page(kind: str, head: bytes, name: str) -> bool:
    """Whether what came is a web page and not the file asked for: the site says so, or its first bytes do - unless
    the file is a page by its own name."""
    if name.lower().endswith(PAGES):
        return False
    return "html" in kind.lower() or head.lstrip()[:15].lower().startswith((b"<!doctype html", b"<html"))


def megabytes(size: int) -> str:
    return f"{max(1, round(size / (1 << 20)))}"


class Fetched:
    """The fetches: one begun (`begin`), looked at (`state`), taken away - stopped, its file gone (`remove`)."""

    def __init__(self, bus: EventBus, folder: Path):
        self._bus = bus
        self.folder = folder
        self._fetches: dict[str, dict[str, Any]] = {}
        self._tasks: dict[str, asyncio.Task] = {}

    async def start(self) -> int:
        """What a hub that died left half fetched - a folder with a file still coming, or an empty one - goes; a
        file fetched whole stays for the message it was fetched for. How many went."""

        def clean() -> int:
            gone = 0
            for folder in self.folder.iterdir() if self.folder.is_dir() else ():
                files = list(folder.iterdir()) if folder.is_dir() else None
                if files is not None and (not files or any(p.name.endswith(PART) for p in files)):
                    shutil.rmtree(folder, ignore_errors=True)
                    gone += 1
            return gone

        return await asyncio.to_thread(clean)

    async def close(self) -> None:
        """The hub stops: the fetches going on stop with it, no half of a file left."""
        going = [f for f in self._fetches.values() if f["state"] == "loading"]
        await ended(*self._tasks.values())
        for fetch in going:
            await asyncio.to_thread(shutil.rmtree, self.folder / fetch["id"], True)

    @staticmethod
    def shown(fetch: dict[str, Any]) -> dict[str, Any]:
        """A fetch as the window is told it: id, url, kind, name, got and total (bytes; 0 - the site did not say),
        state - loading | done | failed, error - why not, path - the file on this computer, once done -, picture."""
        return {k: fetch[k] for k in ("id", "url", "kind", "name", "got", "total", "state", "error", "path",
                                      "picture")}  # fmt: skip

    def state(self, fetch_id: str) -> dict[str, Any] | None:
        found = self._fetches.get(fetch_id)
        return self.shown(found) if found is not None else None

    async def _changed(self, fetch: dict[str, Any]) -> None:
        await self._bus.publish("fetch.changed", {"fetch": self.shown(fetch)}, persist=False)

    async def begin(self, url: str, kind: str = "file", fetch_id: str = "") -> dict[str, Any]:
        """A file's fetch begun, in the background: the fetch as it begins. What is no link to a file - not an http
        or https address, this computer or its local network by its very name - is refused at once, in words; so is
        one more than MOST going on."""
        if kind not in LIMITS:
            raise FetchError(tr("нет такого вида файла"), 422)
        try:
            url = web.check_url(url)
        except web.Refused:
            raise FetchError(tr("это не ссылка на файл: нужен адрес, который начинается с https:// или http://"),
                             422) from None  # fmt: skip
        if web.local_by_name(web.site(url)):
            raise FetchError(self._local(url), 422)
        if fetch_id and (not ID.fullmatch(fetch_id) or fetch_id in self._fetches):
            raise FetchError(tr("такая загрузка уже есть"), 409)
        going = sum(1 for f in self._fetches.values() if f["state"] == "loading")
        if going >= MOST:
            raise FetchError(tr("уже скачивается файлов: {count} — дождитесь их или уберите один", count=going))
        # until the site names the file: the link's last part - a cloud's share link has none worth showing
        cloud = share_links.direct(url).cloud
        name = tr(share_links.CLOUDS[cloud]) if cloud else name_of("", url, "")
        fetch = {"id": fetch_id or uuid.uuid4().hex, "url": url, "kind": kind, "name": name,
                 "got": 0, "total": 0, "state": "loading", "error": "", "path": "", "picture": False}  # fmt: skip
        self._fetches[fetch["id"]] = fetch
        self._tasks[fetch["id"]] = asyncio.create_task(self._fetch(fetch))
        return self.shown(fetch)

    async def remove(self, fetch_id: str) -> None:
        """A fetch taken away: one going on is stopped, its file - whole or half - gone with its folder. One this
        hub does not know (the hub before it fetched the file) loses its folder all the same."""
        if not ID.fullmatch(fetch_id):
            return
        if (task := self._tasks.get(fetch_id)) is not None:
            await ended(task)
        self._fetches.pop(fetch_id, None)
        await asyncio.to_thread(shutil.rmtree, self.folder / fetch_id, True)

    @staticmethod
    def _local(url: str) -> str:
        return tr("{site} — этот компьютер или его локальная сеть: за файлом AFO туда не ходит", site=web.site(url))

    def _refusal(self, exc: web.Refused, url: str) -> str:
        """What the web's rules refused (`web.Refused`), in the person's words."""
        name = web.site(url)
        if exc.kind == "local":  # the link's own site by its addresses, or where that site sent on to
            return tr("ссылка ведёт на этот компьютер или в его локальную сеть: за файлом AFO туда не ходит")
        if exc.kind == "unknown":
            return tr("сайт {site} не найден — проверьте ссылку и интернет", site=name)
        if exc.kind == "redirects":
            return tr("слишком много переадресаций — файл не скачан")
        if exc.kind == "address":
            return tr("сайт отправил по адресу, с которого файл не скачать")
        return tr("файл не скачался: {error}", error=exc)

    @staticmethod
    def _answered(status: int, url: str, link: share_links.Link) -> str:
        """A site's refusal (its status), in the person's words; a cloud is named as people know it."""
        name = tr(share_links.CLOUDS[link.cloud]) if link.cloud else web.site(url)
        if status in (401, 403):
            return tr("{site} не отдаёт файл без входа — откройте доступ по ссылке «всем, у кого есть ссылка»",
                      site=name)  # fmt: skip
        if status in (404, 410):
            return tr("файла по ссылке нет — проверьте ссылку")
        if status == 429:
            return tr("{site} просит подождать: слишком много запросов — попробуйте позже", site=name)
        return tr("{site} ответил ошибкой {status} — файл не скачан", site=name, status=status)

    async def _fetch(self, fetch: dict[str, Any]) -> None:
        """One fetch, from its first request to its last word: done, or failed with why - then nothing of it is left
        on the disk. Cancelled (`remove`, `close`) - it says nothing more, and whoever cancelled takes the folder."""
        folder, why = self.folder / fetch["id"], ""
        try:
            async with asyncio.timeout(TOTAL_S):
                await self._load(fetch, folder)
        except TimeoutError:
            why = tr("файл не скачался за {minutes} мин — сайт отдаёт его слишком медленно",
                     minutes=round(TOTAL_S / 60))  # fmt: skip
        except web.Refused as exc:
            why = self._refusal(exc, fetch["url"])
        except FetchError as exc:
            why = str(exc)
        except httpx.HTTPError as exc:
            why = tr("файл не скачался: {error}", error=str(exc) or type(exc).__name__)
        except OSError as exc:
            why = tr("файл не записан на диск: {error}", error=exc.strerror or exc)
        except Exception:
            log.exception("fetch %s", fetch["id"])
            why = tr("внутренняя ошибка хаба — подробности в журнале")
        finally:
            self._tasks.pop(fetch["id"], None)
        if why:
            await asyncio.to_thread(shutil.rmtree, folder, True)
            fetch |= {"state": "failed", "error": why, "path": ""}
        await self._changed(fetch)

    async def _load(self, fetch: dict[str, Any], folder: Path) -> None:
        """The file of `fetch` into its folder. A cloud's share link goes its cloud's way (hub/share_links.py): the
        cloud is asked where the file is (`asks`), Google's question about a large file is answered - once."""
        limit, link = LIMITS[fetch["kind"]], share_links.direct(fetch["url"])
        url, answer = link.url, link.cloud == "google"
        await self._changed(fetch)
        async with web.client() as http:
            if link.asks:
                url = await self._where(http, url, link)
            while True:
                async with web.reach(http, url, "AFO") as (ended_at, response):
                    if response.status_code >= 400:
                        raise FetchError(self._answered(response.status_code, ended_at, link))
                    kind = response.headers.get("content-type", "")
                    name = name_of(response.headers.get("content-disposition", ""), ended_at, kind)
                    if is_page(kind, b"", name):  # a cloud's page: its question about the file, or no file at all
                        page = await self._some(response, PAGE_BYTES) if answer else b""
                        said = share_links.confirmed(page.decode("utf-8", "replace"), ended_at) if answer else None
                        if said is None:
                            raise FetchError(self._page(link))
                        url, answer = said, False
                        continue
                    total = int(size) if (size := response.headers.get("content-length", "")).isdigit() else 0
                    if total > limit:
                        raise FetchError(self._large(limit))
                    await asyncio.to_thread(folder.mkdir, parents=True, exist_ok=True)
                    free = (await asyncio.to_thread(shutil.disk_usage, folder)).free
                    if free < total + ROOM:
                        raise FetchError(tr("на диске мало места: нужно {need} МБ, свободно {free} МБ",
                                            need=megabytes(total + ROOM), free=megabytes(free)))  # fmt: skip
                    fetch |= {"name": name, "total": total}
                    target = folder / name
                    await self._body(fetch, response, target.with_name(target.name + PART), kind, limit, link)
                break
        await asyncio.to_thread(target.with_name(target.name + PART).replace, target)
        fetch |= {"state": "done", "path": str(target), "total": fetch["got"]}

    @staticmethod
    async def _some(response: httpx.Response, most: int) -> bytes:
        """The beginning of an answer's body, `most` bytes of it at most."""
        body = bytearray()
        async for chunk in response.aiter_bytes():
            body += chunk
            if len(body) >= most:
                break
        return bytes(body[:most])

    async def _where(self, http: httpx.AsyncClient, url: str, link: share_links.Link) -> str:
        """Where the file is, as its cloud says when asked (`Link.asks`) - by the same rules as the fetch itself; the
        address it names is checked as any other when the fetch goes there."""
        async with web.reach(http, url, "AFO") as (ended_at, response):
            if response.status_code >= 400:
                raise FetchError(self._answered(response.status_code, ended_at, link))
            answer = await self._some(response, PAGE_BYTES)
        href = share_links.href_of(answer)
        if href is None:
            raise FetchError(tr("{cloud} не назвал адрес файла — проверьте, что ссылка ведёт на файл и открыта всем",
                                cloud=tr(share_links.CLOUDS[link.cloud])))  # fmt: skip
        return href

    @staticmethod
    def _large(limit: int) -> str:
        return tr("файл больше {size} МБ — такой большой AFO здесь не берёт", size=limit >> 20)

    async def _body(self, fetch: dict[str, Any], response: httpx.Response, part: Path, kind: str, limit: int,
                    link: share_links.Link) -> None:  # fmt: skip
        """The answer's body into `part`, a megabyte at a time off the loop; the window told as it comes. Looked at
        as it begins: a page is no file; counted as it comes: one that said no length is cut at the limit."""
        handle = await asyncio.to_thread(part.open, "wb")
        held, said, writing = bytearray(), 0.0, None
        try:
            async for chunk in response.aiter_bytes():
                if not fetch["got"]:
                    if is_page(kind, chunk, fetch["name"]):
                        raise FetchError(self._page(link))
                    fetch["picture"] = attachments.picture_type(chunk) is not None
                fetch["got"] += len(chunk)
                if fetch["got"] > limit:
                    raise FetchError(self._large(limit))
                held += chunk
                if len(held) >= PIECE:
                    writing = asyncio.ensure_future(asyncio.to_thread(handle.write, bytes(held)))
                    held.clear()
                    await asyncio.shield(writing)
                if (now := time.monotonic()) - said >= TICK_S:
                    said = now
                    await self._changed(fetch)
            if not fetch["got"]:
                raise FetchError(tr("по ссылке пустой файл"))
            if held:
                writing = asyncio.ensure_future(asyncio.to_thread(handle.write, bytes(held)))
                await asyncio.shield(writing)
        finally:
            if writing is not None and not writing.done():  # stopped in the middle of a write: the thread ends it
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await asyncio.wait({writing}, timeout=5.0)
            handle.close()

    @staticmethod
    def _page(link: share_links.Link) -> str:
        """A page came in place of the file: a cloud's - its file is closed to others, or the link is a folder's."""
        if link.cloud:
            cloud = tr(share_links.CLOUDS[link.cloud])
            return tr("по ссылке открылась страница «{cloud}», а не файл: откройте доступ «всем, у кого есть "
                      "ссылка» и дайте ссылку на сам файл, а не на папку", cloud=cloud)  # fmt: skip
        return tr("по ссылке открылась страница, а не файл — нужна прямая ссылка на сам файл")
