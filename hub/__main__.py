"""Hub command line.

python -m hub                         start the hub (same as `serve`)
python -m hub stop                    stop the running hub gracefully
python -m hub token create NAME       register a client and print its token once
python -m hub token create NAME --local   ...for a client that only works with local models (D32)
python -m hub token create NAME --save    ...into data/tokens/NAME.token instead of printing it
python -m hub token list              list clients
python -m hub token revoke NAME       the client's token stops working
python -m hub mcp --client NAME       the stdio adapter to the hub's MCP, for clients that only speak stdio (D32)
python -m hub telegram link           a one-time code: "/link <code>" to your bot links your chat (D21)
python -m hub telegram status | unlink
python -m hub key status              which API keys and tokens are set (never their values)
python -m hub key set NAME            store one in the system's secret store (typed hidden; the connections'
                                      password first, once there is one)
python -m hub key delete NAME         remove it
python -m hub connections reset       a forgotten password: remove it together with every saved connection
python -m hub db restore              the copies of the database (daily, before migrations); NAME restores one while
                                      the hub is stopped, the database it replaces kept as a copy too
"""

from __future__ import annotations

import argparse
import contextlib
import json
import logging
import os
import sqlite3
import sys
import time
from dataclasses import replace
from pathlib import Path

from common import __version__, crashes, i18n, shellpath
from common.i18n import tr
from common.logging_setup import setup_logging
from common.paths import DataPaths

from . import backup, language
from .auth import APP_CLIENT, create_client, list_clients, revoke_client
from .db import Database, SchemaMismatch, read_only, utc_now
from .secret_filter import clean
from .settings import HubSettings
from .singleton import AlreadyRunning, InstanceLock

EXIT_ALREADY_RUNNING = 3
EXIT_PORT_BUSY = 4
STOP_TIMEOUT_S = 20
# how long POST /v1/shutdown may take to answer: it ends the answers going on first (ChatService.stop waits for them)
ASK_TIMEOUT_S = 30
# how long the server waits for its requests in work once it is told to end; then they are cut off. What waits for a
# person is let go before that (server.release_waiting): without a limit one request held the hub for ever (ВО43)
GRACE_S = 5
MAC = sys.platform == "darwin"  # the system's secret store is the Keychain (M1.6)


def serve(settings: HubSettings) -> int:
    log = setup_logging("hub", redact=clean)
    shellpath.adopt()  # a Mac: the login shell's PATH - git, node, claude (M1.5в); started by the window, it has it
    paths = settings.paths.ensure()
    lock = InstanceLock(paths.hub_lock)
    try:
        lock.acquire()
    except AlreadyRunning:
        log.error("a hub is already running (lock %s); this copy exits", paths.hub_lock)
        return EXIT_ALREADY_RUNNING
    watch_for_crashes(paths)
    try:
        settings = _listening(settings, log)
        if settings is None:
            return EXIT_PORT_BUSY
        info = {
            "pid": os.getpid(),
            "host": settings.host,
            "port": settings.port,
            "version": __version__,
            "started_at": utc_now(),
        }
        paths.hub_info.write_text(json.dumps(info, indent=2), encoding="utf-8")
        log.info(
            "AFO hub %s starting on http://%s:%s, data in %s",
            __version__,
            settings.host,
            settings.port,
            paths.root,
        )
        _run_uvicorn(settings)
        return 0
    finally:
        paths.hub_info.unlink(missing_ok=True)
        lock.release()


def watch_for_crashes(paths: DataPaths) -> None:
    """A native crash (in tree-sitter, winpty, SQLite: not in Python) leaves the Python stacks in
    data/logs/hub-crash.log; without it the hub just disappears, and hub.log says nothing (D46). Only a record the hub
    did not live through counts as a crash (common/crashes.py, 23.2)."""
    crashes.watch(paths.logs / "hub-crash.log")


def _run_uvicorn(settings: HubSettings) -> None:
    import uvicorn

    from .server import create_app

    # per-request lines would flood the log: the status monitor asks llama-swap every couple of seconds
    for noisy in ("uvicorn.access", "httpx", "httpx2", "anthropic"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    app = create_app(settings)
    config = uvicorn.Config(
        app,
        host=settings.host,
        port=settings.port,
        log_config=None,  # uvicorn's loggers go to our handlers (common.logging_setup)
        ws="websockets-sansio",
        lifespan="on",
        timeout_graceful_shutdown=GRACE_S,
    )
    server = uvicorn.Server(config)
    app.state.request_shutdown = lambda: setattr(server, "should_exit", True)
    server.run()


def _listening(settings: HubSettings, log: logging.Logger) -> HubSettings | None:
    """The port the hub listens on (43.9): its own, or - another program holds it (a Docker container on 8765 at the
    author's) - a free one after it, where it stays next time too (autostart.hub_port). hub.json says where; the
    window and the stdio adapter read it. None: none of them is free."""
    from . import autostart

    wanted = settings.port
    kept = autostart.kept_hub_port(settings.paths.db, wanted)
    port = autostart.hub_port(settings.host, wanted, kept)
    if port is None:
        log.error("port %s:%s and the next %s are taken by other programs", settings.host, wanted,
                  autostart.PORTS_TRIED)  # fmt: skip
        return None
    if port == wanted:
        return settings
    if port == kept:
        log.info("the hub listens on %s, where it moved before: port %s was another program's", port, wanted)
    else:
        log.info("port %s is taken by another program: the hub listens on %s", wanted, port)
    return replace(settings, port=port, wanted_port=wanted)


def _running_hub(settings: HubSettings) -> tuple[str, str] | None:
    """The running hub's base URL and the app token, from hub.json; None when no hub has written one."""
    paths = settings.paths
    try:
        info = json.loads(paths.hub_info.read_text(encoding="utf-8"))
        token = (paths.tokens / f"{APP_CLIENT}.token").read_text(encoding="utf-8").strip()
    except OSError, ValueError:
        return None
    return f"http://{info['host']}:{info['port']}", token


def _hub_process(settings: HubSettings):
    """The running hub's process, by the pid in hub.json (psutil's: it tells the process from a later one with its
    number); None when it is not read or the process is gone."""
    import psutil

    try:
        return psutil.Process(int(json.loads(settings.paths.hub_info.read_text(encoding="utf-8"))["pid"]))
    except OSError, ValueError, KeyError, TypeError, psutil.Error:
        return None


def _ended(process, lock_path: Path) -> bool:
    """Has the hub asked to stop ended: its process gone, and hub.lock free for the next hub. The lock is tried only
    once the process is gone, and let go at once - a hub starting meanwhile is not turned away by this look. A hub
    that has ended, and whose end the process that started it has not collected yet (a zombie: on a Mac, not on
    Windows), is gone: psutil calls it running (the macOS plan, M1.3а)."""
    if process is not None and _runs(process):
        return False
    lock = InstanceLock(lock_path)
    try:
        lock.acquire()
    except AlreadyRunning:
        return False
    lock.release()
    return True


def _runs(process) -> bool:
    import psutil

    try:
        return process.is_running() and process.status() != psutil.STATUS_ZOMBIE
    except psutil.Error:
        return False


def stop(settings: HubSettings) -> int:
    """Asks the running hub to stop, as the app client, and waits until its process has ended and hub.lock is free
    (the audit of internal errors, ВО43): a hub that no longer answers may still be ending - or held by something -
    and until its lock is free the next hub leaves at once, and the installer cannot replace the program's files."""
    import httpx

    hub = _running_hub(settings)
    if hub is None:
        print(tr("Хаб не запущен (нет hub.json или токена приложения)"), file=sys.stderr)
        return 1
    base, token = hub
    process = _hub_process(settings)  # before it is asked: a hub that stops removes hub.json
    try:
        response = httpx.post(f"{base}/v1/shutdown", headers={"Authorization": f"Bearer {token}"},
                              timeout=ASK_TIMEOUT_S)  # fmt: skip
    except httpx.HTTPError:
        print(tr("Хаб не отвечает на {address}", address=base), file=sys.stderr)
        return 1
    if response.status_code != 202:
        print(tr("Хаб отказал: {status} {text}", status=response.status_code, text=response.text), file=sys.stderr)
        return 2
    deadline = time.monotonic() + STOP_TIMEOUT_S
    while time.monotonic() < deadline:
        if _ended(process, settings.paths.hub_lock):
            print(tr("Хаб остановлен"))
            return 0
        time.sleep(0.2)
    print(tr("Хаб не остановился за {seconds} с", seconds=STOP_TIMEOUT_S), file=sys.stderr)
    return 2


def let_go(python: Path | None = None) -> int:
    """Before the installer replaces or removes the program's files (10.4c): every other process run by this
    installed program's Python - the window, a hub that did not stop - is ended. Only the embedded Python of an
    installed AFO (its ._pth beside it), on a Mac AFO.app's (M4.2: the link in its Contents/MacOS, its Info.plist
    naming AFO; the processes' file is the one the link leads to, the window's - AFO.app's launcher, Python running
    inside it, M5.4д): a checkout's Python is shared with other programs."""
    import psutil

    from .release import launcher_app, mac_app

    python = python or Path(sys.executable)
    here = python.resolve().parent
    app = mac_app(python) if sys.platform == "darwin" else None
    if not (any(here.glob("python*._pth")) or app):
        print(tr("Это не установленная программа: её процессы не ищу"), file=sys.stderr)
        return 1

    def ours(exe: str) -> bool:
        if Path(exe).resolve().parent == here:
            return True
        window = launcher_app(exe) if app is not None else None
        return window is not None and window.resolve() == app.resolve()

    mine = []
    for process in psutil.process_iter(["exe"]):
        exe = process.info.get("exe")
        if process.pid != os.getpid() and exe and ours(exe):
            mine.append(process)
    for process in mine:
        with contextlib.suppress(psutil.Error):
            process.terminate()
    _, alive = psutil.wait_procs(mine, timeout=5)
    for process in alive:  # a Mac's SIGTERM waits while a hub is still stopping (uvicorn): ended as Windows ends it
        with contextlib.suppress(psutil.Error):
            process.kill()
    psutil.wait_procs(alive, timeout=5)
    return 0


def token_command(settings: HubSettings, args: argparse.Namespace) -> int:
    paths = settings.paths.ensure()
    db = Database(paths.db)
    try:
        backup.ready_for_a_command(db, paths.backups)  # not a database of another AFO, nor brought up (ВО110)
        if args.action == "create":
            try:
                token = db.call(lambda conn: create_client(conn, args.name, cloud=not args.local))
            except sqlite3.IntegrityError:
                print(tr("Клиент {name} уже есть", name=repr(args.name)), file=sys.stderr)
                return 1
            kind = tr("локальный") if args.local else tr("облачный (D32)")
            if args.save:
                saved = save_token(paths, args.name, token)
                print(tr("Клиент {name}, {kind}. Токен сохранён в {path}", name=repr(args.name), kind=kind, path=saved))
                print(tr("Переходник stdio для него: python -m hub mcp --client {name}", name=args.name))
            else:
                print(tr("Клиент {name}, {kind}. Токен показывается один раз:\n{token}", name=repr(args.name),
                         kind=kind, token=token))  # fmt: skip
        elif args.action == "list":
            for c in db.call(list_clients):
                state = tr("отозван {when}", when=c.revoked_at) if c.revoked_at else tr("активен")
                kind = tr("облачный") if c.cloud else tr("локальный")
                print(tr("{name:20} {kind:10} создан {when}  {state}", name=c.name, kind=kind, when=c.created_at,
                         state=state))  # fmt: skip
        elif args.action == "revoke":
            if not db.call(lambda conn: revoke_client(conn, args.name)):
                print(tr("Активного клиента {name} нет", name=repr(args.name)), file=sys.stderr)
                return 1
            if args.name != APP_CLIENT:
                (paths.tokens / f"{args.name}.token").unlink(missing_ok=True)
            print(tr("Токен клиента {name} отозван", name=repr(args.name)))
        return 0
    finally:
        db.close()


def save_token(paths: DataPaths, name: str, token: str) -> Path:
    """data/tokens/NAME.token, where the stdio adapter finds it: a client's config then holds no secret."""
    target = paths.tokens / f"{name}.token"
    tmp = target.with_suffix(".tmp")
    tmp.write_text(token, encoding="utf-8")
    os.replace(tmp, target)
    return target


BRIDGE_LOGS = 32  # bridges at once with a log each; more than that share the last one


def bridge_log(logs: Path) -> tuple[str, InstanceLock | None]:
    """The log of this `python -m hub mcp` and the lock that keeps it this bridge's: hub-mcp, and hub-mcp-2,
    hub-mcp-3… for the bridges beside it. Every client program starts a bridge of its own, and all wrote one
    hub-mcp.log: at 5 MB a log is changed for a new one by renaming it, and Windows renames no file another process
    holds open - the log of several bridges could not be changed. The lock is a file's, as the hub's own (D28): the
    system drops it with the process, and the name is the next bridge's - the files do not multiply."""
    name = "hub-mcp"
    for number in range(1, BRIDGE_LOGS + 1):
        name = "hub-mcp" if number == 1 else f"hub-mcp-{number}"
        lock = InstanceLock(logs / f"{name}.lock")
        try:
            lock.acquire()
        except AlreadyRunning, OSError:
            continue
        return name, lock
    return name, None


def mcp_command(settings: HubSettings, args: argparse.Namespace) -> int:
    from .mcp_stdio import main as adapter

    paths = settings.paths.ensure()
    name, _held = bridge_log(paths.logs)  # held as long as the log is open: until the process ends
    setup_logging(name, console=False, redact=clean, paths=paths)  # stdout is the protocol's; nothing else goes there
    return adapter(paths, args.client)


def telegram_command(settings: HubSettings, args: argparse.Namespace) -> int:
    from .secrets import default_secret_store
    from .telegram import TOKEN, linked_chat, new_link_code, unlink

    paths = settings.paths.ensure()
    db = Database(paths.db)
    try:
        backup.ready_for_a_command(db, paths.backups)  # not a database of another AFO, nor brought up (ВО110)
        store = default_secret_store()
        has_token = bool(store.get(TOKEN))
        if args.action in ("link", "unlink") and not _password_given(store):
            return 1
        if args.action == "link":
            code = db.call(new_link_code)
            if not has_token:
                print(tr("Сначала токен бота: python -m hub key set telegram_bot_token (бота создаёт @BotFather)"))
            print(tr("Отправьте своему боту в Telegram: /link {code}  (код действует 10 минут)", code=code))
        elif args.action == "unlink":
            db.call(unlink)
            print(tr("Чат отвязан: бот больше никому не пишет"))
        else:
            chat = db.call(linked_chat)
            token = tr("задан") if has_token else tr("не задан")
            print(tr("токен: {token}; чат: {chat}", token=token, chat=chat if chat is not None else tr("не привязан")))
        return 0
    finally:
        db.close()


def key_command(settings: HubSettings, args: argparse.Namespace) -> int:
    """API keys and tokens live in the OS secret store (D13); this command never prints a value. An address
    (SearXNG) is set in the window."""
    from .connections import CONNECTIONS, clean_value
    from .secrets import KeyringSecretStore, default_secret_store

    secret = {c.name: c for c in CONNECTIONS if c.kind != "address"}
    store = default_secret_store()
    if args.action == "status":
        for c in secret.values():
            state = tr("задан") if store.get(c.name) else tr("не задан")
            print(f"{c.name:22} {state:9} {tr(c.title)}: {tr(c.purpose)}")
        return 0
    if args.name not in secret:
        print(tr("Неизвестный ключ {name}. Известные: {known}", name=repr(args.name), known=", ".join(secret)),
              file=sys.stderr)  # fmt: skip
        return 1
    if not isinstance(store, KeyringSecretStore):
        said = (tr("Связка ключей недоступна, ключ не сохранён (подробности в логе)") if MAC else
                tr("Хранилище секретов Windows недоступно, ключ не сохранён (подробности в логе)"))  # fmt: skip
        print(said, file=sys.stderr)
        return 1
    if not _password_given(store):
        return 1
    if args.action == "set":
        chosen = secret[args.name]
        value = _read_secret(tr("{title} — {purpose} (ввод скрыт): ", title=tr(chosen.title),
                                purpose=tr(chosen.purpose)))  # fmt: skip
        if not value:
            print(tr("Пустое значение, ничего не сохранено"), file=sys.stderr)
            return 1
        try:
            value = clean_value(secret[args.name], value)
        except ValueError as exc:
            print(tr("Не сохранено: {error}", error=exc), file=sys.stderr)
            return 1
        store.set(args.name, value)
        print(tr("Ключ {name} сохранён в Связке ключей", name=args.name) if MAC else
              tr("Ключ {name} сохранён в диспетчере учётных данных Windows", name=args.name))  # fmt: skip
    else:
        print(tr("Ключ {name} удалён", name=args.name) if store.delete(args.name) else
              tr("Ключ {name} и не был задан", name=args.name))  # fmt: skip
    _refresh_catalog(settings)
    return 0


def _password_given(store) -> bool:
    """Once the connections have a password (D13), the console asks it too before a change."""
    from .connections import PASSWORD, password_matches

    raw = store.get(PASSWORD)
    if not raw:
        return True
    if not password_matches(json.loads(raw), _read_secret(tr("Пароль подключений (ввод скрыт): "))):
        print(tr("Неверный пароль. Забыли его — python -m hub connections reset"), file=sys.stderr)
        return False
    return True


def connections_command(settings: HubSettings, args: argparse.Namespace) -> int:
    """A forgotten password: it goes with every saved connection, so nothing set under it stays behind."""
    from .connections import CONNECTIONS, reset
    from .secrets import KeyringSecretStore, default_secret_store

    store = default_secret_store()
    if not isinstance(store, KeyringSecretStore):
        print(tr("Связка ключей недоступна (подробности в логе)") if MAC else
              tr("Хранилище секретов Windows недоступно (подробности в логе)"), file=sys.stderr)  # fmt: skip
        return 1
    titles = ", ".join(tr(c.title) for c in CONNECTIONS)
    print(tr("Будут удалены пароль подключений и все сохранённые подключения ({titles}).", titles=titles))
    word = tr("СБРОС")  # what the person types to go on, in their language
    if _read_secret(tr("Чтобы продолжить, напишите {word}: ", word=word)).casefold() != word.casefold():
        print(tr("Ничего не изменено"))
        return 1
    paths = settings.paths.ensure()
    db = Database(paths.db)
    try:
        backup.ready_for_a_command(db, paths.backups)  # not a database of another AFO, nor brought up (ВО110)
        removed = db.call(lambda conn: reset(store, conn))
    finally:
        db.close()
    print(tr("Пароль сброшен; удалены: {removed}. Новый пароль задаётся в окне",
             removed=", ".join(removed) or tr("ничего не было задано")))  # fmt: skip
    _refresh_catalog(settings)
    return 0


def db_command(settings: HubSettings, args: argparse.Namespace) -> int:
    """The copies of the database; with a name, that copy back in its place. Only while no hub runs: its lock is
    held here for the time of the restore, so none starts meanwhile (the window would start one)."""
    paths = settings.paths.ensure()
    found = backup.restorable(paths.backups)
    if not args.name:
        if not found:
            print(tr("Копий базы нет ({folder})", folder=paths.backups))
            return 0
        print(tr("Копии базы в {folder}, старые выше:", folder=paths.backups))
        for copy in found:
            print(backup.describe(copy))
        print(tr("Восстановить: python -m hub db restore ИМЯ — при остановленном хабе"))
        return 0
    chosen = next((p for p in found if p.name == args.name), None)
    if chosen is None:
        print(tr("Копии {name} нет в {folder}", name=repr(args.name), folder=paths.backups), file=sys.stderr)
        return 1
    lock = InstanceLock(paths.hub_lock)
    try:
        lock.acquire()
    except AlreadyRunning:
        print(tr("Хаб работает. Остановите его (python -m hub stop) и закройте окно AFO: оно запускает хаб само"),
              file=sys.stderr)  # fmt: skip
        return EXIT_ALREADY_RUNNING
    try:
        kept = backup.restore(chosen, paths.db, paths.backups)
    except (OSError, sqlite3.Error, ValueError) as exc:
        print(tr("База не восстановлена: {error}", error=exc), file=sys.stderr)
        return 1
    finally:
        lock.release()
    print(tr("База восстановлена из {name}", name=chosen.name))
    if kept is not None:
        print(tr("Прежняя база сохранена как {name}: вернуть её — python -m hub db restore {name}", name=kept.name))
    return 0


def _read_secret(prompt: str) -> str:
    """Hidden input at a console; a plain line from a pipe (for scripts)."""
    import getpass

    if sys.stdin is not None and sys.stdin.isatty():
        return getpass.getpass(prompt).strip()
    return sys.stdin.readline().strip() if sys.stdin is not None else ""


def _refresh_catalog(settings: HubSettings) -> None:
    """A running hub re-reads its providers now; otherwise the catalog refreshes when the hub starts."""
    import httpx

    hub = _running_hub(settings)
    if hub is None:
        print(tr("Хаб не запущен: каталог моделей обновится при его запуске"))
        return
    base, token = hub
    try:
        response = httpx.post(f"{base}/v1/models/sync", headers={"Authorization": f"Bearer {token}"}, timeout=30)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        print(tr("Хаб не обновил каталог ({error}); можно повторить: POST /v1/models/sync", error=exc), file=sys.stderr)
        return
    body = response.json()
    enabled = [m["id"] for m in body.get("models", []) if m.get("enabled")]
    print(tr("Каталог хаба обновлён, доступно моделей: {count}", count=len(enabled)))
    if body.get("errors"):
        print(tr("Ошибки поставщиков: {errors}", errors=body["errors"]), file=sys.stderr)


def _utf8_pipes() -> None:
    """Output that goes to a pipe or a file is UTF-8, not the Windows code page; a console is left alone."""
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure") and not stream.isatty():
            stream.reconfigure(encoding="utf-8")


def speak(settings: HubSettings) -> str:
    """The console's language, before any text is made: the one the window chose (the hub keeps a copy in its
    database, read here without changing it), else as i18n.chosen() finds it."""
    saved = None
    with contextlib.suppress(Exception):  # no database yet, an older one, a locked file: as if none was chosen
        conn = read_only(settings.paths.db)
        try:
            saved = language.saved(conn)
        finally:
            conn.close()
    return i18n.set_language(i18n.chosen(saved))


def main(argv: list[str] | None = None) -> int:
    _utf8_pipes()
    settings = HubSettings.from_env()
    speak(settings)
    parser = argparse.ArgumentParser(prog="python -m hub", description="AFO hub")
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("serve", help="start the hub")
    stopping = commands.add_parser("stop", help="stop the running hub gracefully")
    stopping.add_argument("--program", action="store_true",
                          help="then end the installed program's other processes (the installer, 10.4c)")  # fmt: skip
    token = commands.add_parser("token", help="client tokens (D31)")
    actions = token.add_subparsers(dest="action", required=True)
    create = actions.add_parser("create", help="register a client and print its token once")
    create.add_argument("name")
    create.add_argument("--local", action="store_true", help="the client only works with local models")
    create.add_argument("--save", action="store_true", help="write the token to data/tokens/NAME.token")
    actions.add_parser("list", help="list clients")
    revoke = actions.add_parser("revoke", help="stop a client's token from working")
    revoke.add_argument("name")
    telegram = commands.add_parser("telegram", help="approvals from your Telegram bot (D21)")
    telegram.add_argument("action", choices=("link", "status", "unlink"))
    mcp = commands.add_parser("mcp", help="the stdio adapter to the hub's MCP (D32)")
    mcp.add_argument("--client", required=True, help="the client whose token data/tokens/NAME.token holds")
    key = commands.add_parser("key", help="API keys in the system's store: Windows' Credential Manager, a Mac's "
                              "Keychain (D13)")  # fmt: skip
    key_actions = key.add_subparsers(dest="action", required=True)
    key_actions.add_parser("status", help="which keys are set")
    key_set = key_actions.add_parser("set", help="store a key (typed hidden, or one line from a pipe)")
    key_set.add_argument("name")
    key_delete = key_actions.add_parser("delete", help="remove a key")
    key_delete.add_argument("name")
    connections = commands.add_parser("connections", help="the connections' password (D13)")
    connections.add_argument("action", choices=("reset",))
    database = commands.add_parser("db", help="the database's copies (D29, D46)")
    database.add_argument("action", choices=("restore",))
    database.add_argument("name", nargs="?", help="the copy to restore; without it, the list of copies")
    args = parser.parse_args(argv)
    try:
        return _run(settings, args)
    except SchemaMismatch as exc:  # a newer AFO's database, or another build's, or one the hub brings up (ВО110)
        print(tr("Не сделано: {error}", error=exc), file=sys.stderr)
        return 2


def _run(settings: HubSettings, args: argparse.Namespace) -> int:
    if args.command == "token":
        return token_command(settings, args)
    if args.command == "key":
        return key_command(settings, args)
    if args.command == "connections":
        return connections_command(settings, args)
    if args.command == "db":
        return db_command(settings, args)
    if args.command == "stop":
        stopped = stop(settings)
        return let_go() if args.program else stopped
    if args.command == "mcp":
        return mcp_command(settings, args)
    if args.command == "telegram":
        return telegram_command(settings, args)
    return serve(settings)


if __name__ == "__main__":
    raise SystemExit(main())
