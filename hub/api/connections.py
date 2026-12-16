"""/v1/connections - API keys, tokens and addresses (D13) behind the user's password. The desktop app only.

GET lists them: set or not, an address as it is, a key's last four characters while unlocked - never a key. A change
needs the password: POST /unlock gives a ticket the app sends as X-LocalChat-Unlock with each change; it lapses after
ten minutes without use, and POST /lock ends it at once. Changing a provider's key refreshes the model catalog, so
its models appear or disappear with it. Wrong passwords go to the event feed (connections.denied).

(69.8) GET/PUT /telegram/settings - what the bot does: the model of the chat «Telegram», the model of the tasks from
Telegram, «В Telegram только уведомления»; the GET also names the chat «Telegram» and the schedules any message to
the bot starts. A change needs the password, as the bot's token does; it goes to the feed (telegram.settings).
"""

from __future__ import annotations

import asyncio
import json
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field

from common.i18n import tr

from .. import connections as conns
from .. import privacy, schedule, store
from ..auth import APP_CLIENT, Client
from ..db import utc_now
from ..secrets import unkept
from ..telegram import LINK_TTL_S, linked_chat, new_link_code, unlink
from ..telegram_chat import CONVERSATION_KEY as TG_CONVERSATION
from ..telegram_chat import MODEL_KEY as TG_MODEL
from ..telegram_chat import chosen_model
from ..telegram_commands import AGENT_KEY as TG_AGENT
from ..telegram_commands import agent_model
from .deps import require_client

SYNC_WAIT_S = 20.0  # a key saved: its provider's models are asked this long (the window waits 30 s)

router = APIRouter(prefix="/v1/connections")

Ticket = Annotated[str | None, Header(alias=conns.UNLOCK_HEADER)]


class NewPassword(BaseModel):
    password: str = Field(min_length=1, max_length=200)
    old: str = Field(default="", max_length=200)


class Password(BaseModel):
    password: str = Field(max_length=200)


class Value(BaseModel):
    value: str = Field(min_length=1, max_length=20_000)  # a service account's key file is ~2.4K (stage 30)


class Chosen(BaseModel):
    ids: list[str] = Field(max_length=500)


def _app_only(client: Client) -> None:
    if client.name != APP_CLIENT:
        raise HTTPException(status_code=403, detail="only the desktop app manages connections")


def unkept_said(state, answer: dict[str, Any]) -> dict[str, Any]:
    """The answer to a change that gave the store of secrets something - a key, the mail's password, an MCP server's
    environment -, with `kept: False` when Windows' store did not open: it works, and is gone with the hub, and the
    window says so, not «сохранено» (ВО48; ВО115 - only the connections' own keys said it)."""
    if unkept(state.secrets):
        answer["kept"] = False
    return answer


def _refused(exc: conns.LockError) -> HTTPException:
    detail = {"message": str(exc), "code": exc.code, "retry_after": exc.retry_after}
    return HTTPException(status_code=exc.status, detail=detail)


async def _open(request: Request, client: Client, ticket: str | None) -> None:
    """The app, unlocked: a change may go through."""
    _app_only(client)
    try:
        request.app.state.lock.check(ticket)
    except conns.LockError as exc:
        raise _refused(exc) from exc


def _connection(name: str) -> conns.Connection:
    try:
        return conns.known(name)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


async def _denied(request: Request, exc: conns.LockError) -> None:
    if exc.code in ("wrong_password", "wait"):
        await request.app.state.bus.publish("connections.denied", {"wait": exc.retry_after})


@router.get("")
async def list_connections(request: Request, client: Annotated[Client, Depends(require_client)],
                           ticket: Ticket = None) -> dict:  # fmt: skip
    _app_only(client)
    state = request.app.state
    unlocked = state.lock.is_open(ticket)
    found, chat = await state.db.acall(
        lambda conn: (conns.rows(state.secrets, conn, unlocked=unlocked), linked_chat(conn))
    )
    lost = unkept(state.secrets)  # Windows' store did not open: keys live until the hub's restart only (ВО48)
    return {"password": state.lock.has_password, "unlocked": unlocked, "connections": found,
            "telegram": {"linked": chat is not None}, "storage": {"kept": not lost, "detail": lost}}  # fmt: skip


@router.post("/password")
async def set_password(body: NewPassword, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    """The first password, or a new one (with the old). Every open window is locked again."""
    _app_only(client)
    lock = request.app.state.lock
    had = lock.has_password
    try:
        await asyncio.to_thread(lock.set_password, body.password, body.old)
    except conns.LockError as exc:
        await _denied(request, exc)
        raise _refused(exc) from exc
    await request.app.state.bus.publish("connections.password", {"changed": had})
    return {"password": True}


@router.post("/unlock")
async def unlock(body: Password, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    _app_only(client)
    try:
        ticket = await asyncio.to_thread(request.app.state.lock.unlock, body.password)
    except conns.LockError as exc:
        await _denied(request, exc)
        raise _refused(exc) from exc
    return {"ticket": ticket, "valid_s": conns.TICKET_S}


@router.post("/lock")
async def lock(request: Request, client: Annotated[Client, Depends(require_client)], ticket: Ticket = None) -> dict:
    _app_only(client)
    request.app.state.lock.lock(ticket)
    return {"unlocked": False}


@router.post("/telegram/link")
async def telegram_link(request: Request, client: Annotated[Client, Depends(require_client)],
                        ticket: Ticket = None) -> dict:  # fmt: skip
    """A one-time code for "/link <code>" to the user's bot: the chat that sends it gets the approvals (D21)."""
    await _open(request, client, ticket)
    code = await request.app.state.db.acall(new_link_code)
    return {"code": code, "valid_s": LINK_TTL_S}


@router.delete("/telegram/link")
async def telegram_unlink(request: Request, client: Annotated[Client, Depends(require_client)],
                          ticket: Ticket = None) -> dict:  # fmt: skip
    await _open(request, client, ticket)
    await request.app.state.db.acall(unlink)
    await request.app.state.bus.publish("telegram.unlinked", {})
    return {"linked": False}


class TelegramSettings(BaseModel):
    notices_only: bool | None = None  # (69.8) «В Telegram только уведомления»
    model: str | None = Field(default=None, max_length=300)  # the chat «Telegram»'s; "" - «Модель нового чата»
    agent: str | None = Field(default=None, max_length=300)  # the tasks from Telegram's; "" - «Новые агенты»


def _telegram_settings(conn) -> dict[str, Any]:
    """What the bot does with a message (69.4, 69.5), the switch of 69.8, the chat «Telegram» (its mark in the list),
    and the schedules that start on any message to the bot - each question would start them (В2: the window offers a
    word)."""
    cid = _kept(conn, TG_CONVERSATION)
    return {"notices_only": privacy.notices_only(conn), "model": _kept(conn, TG_MODEL) or "",
            "agent": _kept(conn, TG_AGENT) or "", "uses": {"model": chosen_model(conn), "agent": agent_model(conn)},
            "conversation_id": cid if cid and store.conversation_exists(conn, cid) else None,
            "any_message": [{"id": s["id"], "title": s["title"]} for s in schedule.schedules(conn)
                            if s["enabled"] and (s["trigger"] or {}).get("kind") == "telegram"
                            and not str((s["trigger"] or {}).get("contains") or "").strip()]}  # fmt: skip


def _kept(conn, key: str) -> Any:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return json.loads(row["value"]) if row else None


@router.get("/telegram/settings")
async def telegram_settings(request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    _app_only(client)
    return await request.app.state.db.acall(_telegram_settings)


@router.put("/telegram/settings")
async def set_telegram_settings(body: TelegramSettings, request: Request, client: Annotated[Client, Depends(
                                require_client)], ticket: Ticket = None) -> dict:  # fmt: skip
    """A change - behind the password, as the bot's token and its link are: it decides what goes to Telegram."""
    await _open(request, client, ticket)

    def write(conn) -> dict[str, Any]:
        for key, value in ((TG_MODEL, body.model), (TG_AGENT, body.agent)):
            if value is None:
                continue
            if value and store.get_model(conn, value) is None:
                raise HTTPException(status_code=422, detail=tr("нет такой модели: {model}", model=value))
            if value:
                conn.execute("INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) ON CONFLICT (key) DO"
                             " UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
                             (key, json.dumps(value), utc_now()))  # fmt: skip
            else:
                conn.execute("DELETE FROM settings WHERE key = ?", (key,))
        if body.notices_only is not None:
            privacy.store_notices_only(conn, body.notices_only)
        return _telegram_settings(conn)

    answer = await request.app.state.db.acall(write)
    await request.app.state.bus.publish("telegram.settings", answer)
    return answer


@router.put("/{name}")
async def set_connection(name: str, body: Value, request: Request, client: Annotated[Client, Depends(require_client)],
                         ticket: Ticket = None) -> dict:  # fmt: skip
    await _open(request, client, ticket)
    connection = _connection(name)
    try:
        value = conns.clean_value(connection, body.value)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    state = request.app.state
    if connection.kind == "address":
        await state.db.acall(lambda conn: conns.set_address(conn, name, value))
    else:
        state.secrets.set(name, value)
    result = await _changed(request, connection, is_set=True)
    return result if connection.kind == "address" else unkept_said(state, result)  # an address: the database's


@router.delete("/{name}")
async def delete_connection(name: str, request: Request, client: Annotated[Client, Depends(require_client)],
                            ticket: Ticket = None) -> dict:  # fmt: skip
    await _open(request, client, ticket)
    connection = _connection(name)
    state = request.app.state
    if connection.kind == "address":
        await state.db.acall(lambda conn: conns.set_address(conn, name, None))
    else:
        state.secrets.delete(name)
    return await _changed(request, connection, is_set=False)


@router.get("/{name}/models")
async def provider_models(name: str, request: Request, client: Annotated[Client, Depends(require_client)]) -> dict:
    """Everything a provider with too many models (OpenRouter) has, and which ones the user chose to offer."""
    from ..gateway.base import ProviderError

    _app_only(client)
    connection = _chooser(name)
    state = request.app.state
    provider = state.gateway.provider(connection.provider)
    if provider is None:
        raise HTTPException(status_code=404, detail="this provider is not in the hub")
    try:
        everything = await provider.everything()
    except ProviderError as exc:
        raise HTTPException(status_code=502, detail=exc.detail) from exc
    chosen = set(await state.db.acall(lambda conn: conns.chosen_models(conn, connection.provider)))
    return {"models": [{**m, "chosen": m["id"] in chosen} for m in everything], "chosen": sorted(chosen)}


@router.put("/{name}/models")
async def choose_models(name: str, body: Chosen, request: Request, client: Annotated[Client, Depends(require_client)],
                        ticket: Ticket = None) -> dict:  # fmt: skip
    """The models to offer; the catalog follows at once."""
    await _open(request, client, ticket)
    connection = _chooser(name)
    state = request.app.state
    ids = await state.db.acall(lambda conn: conns.set_chosen_models(conn, connection.provider, body.ids))
    catalog = await state.gateway.sync_catalog()
    await state.bus.publish("models.synced", catalog)
    return {"chosen": ids, "catalog": catalog}


def _chooser(name: str) -> conns.Connection:
    connection = _connection(name)
    if not connection.choose:
        raise HTTPException(status_code=404, detail=f"{tr(connection.title)}: its models are not chosen by hand")
    return connection


@router.post("/{name}/check")
async def check_connection(name: str, request: Request, client: Annotated[Client, Depends(require_client)],
                           ticket: Ticket = None) -> dict:  # fmt: skip
    """Tries the connection the way the hub uses it: lists the provider's models, searches, asks the bot its name."""
    await _open(request, client, ticket)
    connection = _connection(name)
    ok, detail = await _try(request, connection)
    return {"name": name, "ok": ok, "detail": detail}


async def _changed(request: Request, connection: conns.Connection, *, is_set: bool) -> dict[str, Any]:
    state = request.app.state
    title = tr(connection.title)
    await state.bus.publish("secrets.changed", {"name": connection.name, "title": title, "set": is_set})
    result: dict[str, Any] = {"name": connection.name, "set": is_set}
    if connection.provider:
        # (the settings' audit, Н30) its own provider only, and not longer than the window waits: every provider
        # was asked, one after another, and the window gave up - «хаб не отвечает» - with the key saved
        try:
            result["catalog"] = await asyncio.wait_for(state.gateway.sync_catalog(only=connection.provider),
                                                       SYNC_WAIT_S)  # fmt: skip
        except TimeoutError:
            said = tr("{name}: не ответил за {seconds} с", name=connection.provider, seconds=f"{SYNC_WAIT_S:g}")
            result["catalog"] = {"synced": 0, "providers": 1, "errors": said}
        await state.bus.publish("models.synced", result["catalog"])
    return result


async def _try(request: Request, connection: conns.Connection) -> tuple[bool, str]:
    from .. import websearch
    from ..gateway.base import ProviderError

    state = request.app.state
    if connection.kind == "address":
        is_set = bool(await state.db.acall(lambda conn: conns.address(conn, connection.name)))
    else:
        is_set = bool(state.secrets.get(connection.name))
    if not is_set:
        return False, tr("не задан: проверять нечего")
    if connection.provider:
        provider = state.gateway.provider(connection.provider)
        if provider is None:
            return False, tr("адаптера этого поставщика в хабе нет")
        try:
            if hasattr(provider, "check_key"):  # a provider whose list of models is open without a key (OpenRouter)
                await provider.check_key()
            models = await provider.list_models()
        except ProviderError as exc:
            return False, exc.detail
        if not models:
            return False, tr("ключ принят, но моделей нет")
        return True, tr("ключ работает: моделей — {count}", count=len(models))
    engines = {conns.BRAVE_SEARCH_KEY: "brave", conns.TAVILY_API_KEY: "tavily", conns.SEARXNG_URL: "searxng"}
    if connection.name in engines:
        engine = engines[connection.name]
        try:
            found = await websearch.search("AFO", engine=engine, store=state.secrets, db=state.db, count=3)
        except websearch.SearchError as exc:
            return False, str(exc)
        return True, tr("поиск работает: результатов — {count}", count=len(found))
    if connection.name == conns.HUGGINGFACE_TOKEN:
        from .. import hf

        try:
            who = await hf.whoami(state.secrets.get(connection.name))
        except hf.HubError as exc:
            return False, str(exc)
        return True, tr("токен принят: {who}", who=who)
    if connection.name == conns.TELEGRAM_TOKEN:
        try:
            me = await state.telegram.me()
        except LookupError:
            return False, tr("токен не задан")
        except Exception as exc:  # the Bot API's refusal or the network's trouble, said briefly
            return False, f"Telegram: {exc}"
        return True, tr("бот @{name} на связи", name=me.get("username", "?"))
    return False, tr("проверки для этого подключения нет")
