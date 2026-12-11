"""A Mac's programs for the agent (the macOS plan, M5.2в): what a look finds - the .app bundles a person starts, named
as their Mac shows them -, the windows of programs it missed, the program a link opens with, starting one, the folders
watched for new ones and an .app added by hand. The real Mac is read; the bundles made here are real folders."""

import asyncio
import os
import plistlib
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from common.paths import data_paths
from hub import computer as pc
from hub import programs
from hub.db import Database, migrate
from hub.programs import Found
from hub.server import create_app
from hub.settings import HubSettings

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="a Mac's programs")


def user_language() -> str:
    """The user's first language, read apart from AFO's own code."""
    out = subprocess.run(["defaults", "read", "-g", "AppleLanguages"], capture_output=True, text=True).stdout
    return (re.findall(r'"?([A-Za-z]{2,3})[-_"\n,]', out) or ["en"])[0]


def bundle(folder: Path, name: str, info: dict, *, script: str = "#!/bin/sh\nexit 0\n",
           strings: dict[str, str] | None = None, table: dict | None = None) -> Path:  # fmt: skip
    """A real .app bundle: Info.plist, its executable, its localized names (an .lproj's InfoPlist.strings in UTF-16,
    as Xcode writes them, or an InfoPlist.loctable, as Apple's own apps keep them)."""
    app = folder / f"{name}.app"
    (app / "Contents" / "MacOS").mkdir(parents=True)
    (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps(info))
    if info.get("CFBundleExecutable"):
        exe = app / "Contents" / "MacOS" / info["CFBundleExecutable"]
        exe.write_text(script)
        exe.chmod(0o755)
    for lang, said in (strings or {}).items():
        lproj = app / "Contents" / "Resources" / f"{lang}.lproj"
        lproj.mkdir(parents=True)
        (lproj / "InfoPlist.strings").write_text(f'/* names */\n"CFBundleDisplayName" = "{said}";\n', "utf-16")
    if table is not None:
        (app / "Contents" / "Resources").mkdir(parents=True, exist_ok=True)
        (app / "Contents" / "Resources" / "InfoPlist.loctable").write_bytes(plistlib.dumps(table))
    return app


TOOL = {"CFBundleIdentifier": "uz.example.tool", "CFBundleExecutable": "tool", "CFBundleName": "Tool",
        "CFBundleShortVersionString": "2.5", "CFBundlePackageType": "APPL",
        "NSHumanReadableCopyright": "Copyright © 2020–2026 Example LLC. All rights reserved."}  # fmt: skip


def test_an_app_bundle_says_its_name_publisher_and_version(tmp_path):
    """A program of a Mac is its .app: its bundle id (what its windows are known by), its executable (what runs), its
    name as the user's Mac shows it - the bundle's own words in their language -, its maker from its copyright line,
    its version. What runs only in the background, or has nothing to run, is no program a person starts."""
    from hub import programs_mac as mac

    tool = bundle(tmp_path, "Tool", TOOL, strings={"ru": "Инструмент"})
    found = mac.mac_app(tool, ["ru", "en"])
    exe = str(tool / "Contents" / "MacOS" / "tool")
    assert found == Found("aumid:uz.example.tool", "Инструмент", "desktop", exe=exe, folder=str(tool),
                          aumid="uz.example.tool", publisher="Example LLC", version="2.5")  # fmt: skip
    assert mac.mac_app(tool, ["en"]).name == "Tool" and mac.mac_app(tool, ["uz", "en"]).name == "Tool"
    table = {"ru": {"CFBundleDisplayName": "Телефон"}, "ru~mac": {"CFBundleDisplayName": "Настройки\xa0Mac"},
             "en": {"CFBundleDisplayName": "Settings"}}  # Apple's: a Mac's own name before an iPhone's  # fmt: skip
    apple = bundle(tmp_path, "Apple Like", {**TOOL, "CFBundleIdentifier": "uz.example.loc", "CFBundleExecutable": "x"},
                   table=table)  # fmt: skip
    assert mac.mac_app(apple, ["ru"]).name == "Настройки Mac" and mac.mac_app(apple, ["en"]).name == "Settings"
    plain = bundle(tmp_path, "Plain", {"CFBundleIdentifier": "uz.example.plain", "CFBundleExecutable": "plain"})
    assert mac.mac_app(plain, ["ru"]) == Found("aumid:uz.example.plain", "Plain", "desktop",
                                               exe=str(plain / "Contents" / "MacOS" / "plain"), folder=str(plain),
                                               aumid="uz.example.plain")  # fmt: skip
    hidden = bundle(tmp_path, "Agent", {**TOOL, "CFBundleIdentifier": "uz.example.agent", "LSBackgroundOnly": True})
    empty = bundle(tmp_path, "Empty", {"CFBundleIdentifier": "uz.example.empty"})
    assert mac.mac_app(hidden, ["ru"]) is None and mac.mac_app(empty, ["ru"]) is None
    assert mac.mac_app(tmp_path / "Nothing.app", ["ru"]) is None
    for line, maker in (("© 2012-2024 Google LLC", "Google LLC"), ("Copyright (c) 2019 Some One", "Some One"),
                        ("Copyright © 2026 Apple Inc. Все права защищены.", "Apple Inc."), ("", ""),
                        ("Made with love", ""),
                        ("Copyright © 2026 Apple Inc. Tutti i diritti riservati.", "Apple Inc."),
                        ("Πνευματικά δικαιώματα © 2026 Apple Inc. Με επιφύλαξη κάθε δικαιώματος.", "Apple Inc."),
                        ("\u200fCopyright © 2026 Apple, Inc.\u200e، جميع الحقوق محفوظة.", "Apple, Inc."),
                        ("Copyright © 2026 Apple Inc. สงวนสิทธิ์ทุกประการ", "Apple Inc."),
                        ("Copyright 2020 Foo GmbH, all rights reserved", "Foo GmbH"),
                        ("© 2024 Foo Co. Ltd. All rights reserved.", "Foo Co. Ltd."),
                        ("Copyright © 2001 Example Corporation.", "Example Corporation")):  # fmt: skip
        assert mac.publisher_of(line) == maker, line
    # the Mac's own: System Settings' line in every language it has - one maker, however the rest is worded
    settings = plistlib.loads(Path("/System/Applications/System Settings.app/Contents/Resources/InfoPlist.loctable")
                              .read_bytes())  # fmt: skip
    makers = {mac.publisher_of(words["NSHumanReadableCopyright"]) for words in settings.values()
              if words.get("NSHumanReadableCopyright")}  # fmt: skip
    assert makers <= {"Apple Inc.", "Apple, Inc."}, makers


def test_a_macs_look_finds_the_programs_a_person_starts():
    """The real look: the Mac's own programs are there with their bundle ids and executables, named as the user's
    Mac names them (their own tables), Finder among them; each once; AFO itself never."""
    from hub import programs_mac as mac

    found = programs.scan()
    assert found and len({f.key for f in found}) == len(found)
    by_id = {f.aumid: f for f in found}
    calculator = by_id["com.apple.calculator"]
    assert calculator.key == "aumid:com.apple.calculator" and calculator.kind == "desktop"
    assert calculator.exe == "/System/Applications/Calculator.app/Contents/MacOS/Calculator"
    assert calculator.folder == "/System/Applications/Calculator.app" and calculator.version
    names = plistlib.loads(Path("/System/Applications/Calculator.app/Contents/Resources/InfoPlist.loctable")
                           .read_bytes())  # fmt: skip
    lang = user_language()
    said = (names.get(f"{lang}~mac") or names.get(lang) or {}).get("CFBundleDisplayName") or "Calculator"
    assert calculator.name == " ".join(said.split())
    settings = by_id["com.apple.systempreferences"]  # its line, as the user's Mac words it (or none at all)
    assert settings.publisher in ("Apple Inc.", "Apple, Inc.", ""), settings
    if mac._localized(Path(settings.folder), mac.languages()).get("NSHumanReadableCopyright") or plistlib.loads(
        (Path(settings.folder) / "Contents" / "Info.plist").read_bytes()
    ).get("NSHumanReadableCopyright"):
        assert settings.publisher, settings  # fmt: skip
    assert "com.apple.finder" in by_id and mac.BUNDLE_ID not in by_id
    assert all(os.path.isfile(f.exe) for f in found if f.kind == "desktop")
    assert not [f.exe for f in found if mac.system_part(f.exe)]  # none of macOS's own parts (M5.4)


def test_a_window_of_a_program_the_look_missed_is_offered(tmp_path):
    """A window open of a program no folder holds (one run from Downloads): offered as its .app, by its bundle id;
    a bare interpreter's window (python, AFO's own window among them) is no program of its own."""
    from hub import programs_mac as mac

    tool = bundle(tmp_path, "Tool", TOOL, strings={"ru": "Инструмент"})
    calculator = "/System/Applications/Calculator.app/Contents/MacOS/Calculator"
    known = [Found("aumid:com.apple.calculator", "Calculator", "desktop", exe=calculator, aumid="com.apple.calculator")]
    windows = [{"exe": str(tool / "Contents" / "MacOS" / "tool"), "aumid": "uz.example.tool"},
               {"exe": calculator, "aumid": "com.apple.calculator"}, {"exe": sys.executable, "aumid": ""},
               {"exe": str(tool / "Contents" / "MacOS" / "tool"), "aumid": "uz.example.tool"}]  # fmt: skip
    offered = mac.from_mac_windows(windows, known, ["ru"])
    assert offered == [Found("aumid:uz.example.tool", "Инструмент", "window", exe=windows[0]["exe"],
                             folder=str(tool), aumid="uz.example.tool", publisher="Example LLC",
                             version="2.5")]  # fmt: skip


# parts of macOS itself with windows of their own - the Mac's question about a permission, its notification center,
# the login window, Ticket Viewer: no program a person starts
SYSTEM_PARTS = ("/System/Library/PrivateFrameworks/UniversalAccess.framework/Versions/A/Resources/"
                "universalAccessAuthWarn.app", "/System/Library/CoreServices/CoreServicesUIAgent.app",
                "/System/Library/CoreServices/UserNotificationCenter.app",
                "/System/Library/CoreServices/loginwindow.app",
                "/System/Library/CoreServices/Applications/Ticket Viewer.app")  # fmt: skip
TICKET_VIEWER = Path(SYSTEM_PARTS[-1])


def executable(app: Path) -> tuple[str, str]:
    """An .app's executable and bundle id, read apart from AFO's own code."""
    info = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
    return str(app / "Contents" / "MacOS" / info["CFBundleExecutable"]), info["CFBundleIdentifier"]


def test_the_macs_own_parts_are_no_programs_of_the_person(tmp_path):
    """M5.4: the Mac's question about a permission (universalAccessAuthWarn) stood among the programs offered to the
    agent - and in «Полный» one nobody decided is the agent's. A part of macOS itself is no program a person starts:
    what runs from /System/Library is never offered, Finder alone is a program; Ticket Viewer linked into a folder of
    the user's is still the Mac's own. This Mac's real bundles."""
    from hub import programs_mac as mac

    parts = [executable(Path(app)) for app in SYSTEM_PARTS if Path(app).is_dir()]
    assert len(parts) >= 4, parts
    (tmp_path / "Viewer.app").symlink_to(TICKET_VIEWER)
    linked = str(tmp_path / "Viewer.app" / "Contents" / "MacOS" / Path(executable(TICKET_VIEWER)[0]).name)
    tool = bundle(tmp_path, "Tool", TOOL)
    windows = [{"exe": exe, "aumid": aumid} for exe, aumid in
               [*parts, (linked, "com.apple.Ticket-Viewer"), executable(mac.FINDER),
                (str(tool / "Contents" / "MacOS" / "tool"), "uz.example.tool")]]  # fmt: skip
    offered = mac.from_mac_windows(windows, [], ["en"])
    assert sorted(f.aumid for f in offered) == ["com.apple.finder", "uz.example.tool"]
    assert [mac.system_part(w["exe"]) for w in windows] == [True] * (len(parts) + 1) + [False, False]
    assert mac.system_part(parts[-1][0].lower())  # a Mac's disk takes either case
    assert not mac.system_part("/System/Applications/Calculator.app/Contents/MacOS/Calculator")
    assert not mac.system_part("") and not mac.system_part("/System/Library-x/Tool.app/Contents/MacOS/tool")


def test_the_agent_never_gets_the_macs_own_parts_and_its_settings_only_by_the_users_word(tmp_path):
    """allowed_program on a Mac (M5.4): a part of macOS itself is never the agent's - not when a look before found its
    window, not when it was added and allowed by hand. «Системные настройки» and «Пароли» hold the Mac's own keys: in
    «Полный» (a program nobody decided counts) they are the agent's only by the user's own «Разрешена» - by their id
    or by their executable (added by hand). The next look keeps no row of the part's window, its executable there."""
    warn, viewer = executable(Path(SYSTEM_PARTS[0])), executable(TICKET_VIEWER)
    calculator, settings, passwords = (executable(Path(f"/System/Applications/{name}.app"))
                                       for name in ("Calculator", "System Settings", "Passwords"))  # fmt: skip

    def found(program: tuple[str, str], name: str, kind: str = "desktop") -> Found:
        exe, aumid = program
        return Found(f"aumid:{aumid.lower()}", name, kind, exe=exe, folder=str(Path(exe).parents[2]), aumid=aumid)

    looked = [found(calculator, "Калькулятор"), found(settings, "Системные настройки"), found(passwords, "Пароли")]
    db = Database(tmp_path / "hub.db")
    db.call(migrate)

    def decide(conn, name: str) -> None:
        row = conn.execute("SELECT id FROM programs WHERE name = ?", (name,)).fetchone()
        programs.decide(conn, row["id"], "allow", "app", "t1")

    def before(conn) -> None:  # what a hub before M5.4 kept: the question's window, Ticket Viewer added by hand
        programs.apply_scan(conn, [*looked, found(warn, "universalAccessAuthWarn", "window")], "t1")
        programs.add_manual(conn, viewer[0], "Ticket Viewer", "t1")
        programs.add_manual(conn, passwords[0], "Пароли вручную", "t1")
        decide(conn, "universalAccessAuthWarn")  # the worst: allowed
        decide(conn, "Ticket Viewer")

    db.call(before)

    def allowed(program: tuple[str, str], undecided: bool = True, aumid: str | None = None) -> str | None:
        exe, bundle_id = program
        said = db.call(lambda c: programs.allowed_program(c, exe=exe, aumid=bundle_id if aumid is None else aumid,
                                                          undecided=undecided))  # fmt: skip
        return said and said["name"]

    assert allowed(calculator) == "Калькулятор" and allowed(calculator, undecided=False) is None
    assert allowed(warn) is None and allowed(warn, undecided=False) is None  # allowed - and never
    assert allowed(viewer) is None and allowed(viewer, aumid="") is None and allowed(viewer, undecided=False) is None
    assert allowed(settings) is None and allowed(passwords) is None and allowed(passwords, aumid="") is None
    db.call(lambda c: (decide(c, "Системные настройки"), decide(c, "Пароли вручную")))
    assert allowed(settings) == allowed(settings, undecided=False) == "Системные настройки"
    assert allowed(passwords, aumid="") == "Пароли вручную" and allowed(passwords, undecided=False) == "Пароли вручную"
    db.call(lambda c: programs.apply_scan(c, looked, "t2"))  # the question's window is never offered again
    rows = {row["name"]: row for row in db.call(programs.list_programs)}
    assert rows["universalAccessAuthWarn"]["removed"] and not rows["Калькулятор"]["removed"]
    assert not rows["Ticket Viewer"]["removed"]  # the user's own: a look never removes it - it is just never allowed
    db.close()


def test_a_link_opens_with_the_program_the_mac_gives_its_scheme():
    """open_program's link (tg://…) may be opened only by the allowed program itself: the program the Mac opens the
    scheme with (LaunchServices) - its executable, the one its windows' process runs; '' for a scheme nothing opens."""
    handler = pc.link_handler("mailto")
    app = Path(handler).parent.parent.parent
    info = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
    assert handler == str(app / "Contents" / "MacOS" / info["CFBundleExecutable"]) and app.suffix == ".app"
    schemes = {s.lower() for t in info.get("CFBundleURLTypes", []) for s in t.get("CFBundleURLSchemes", [])}
    assert "mailto" in schemes
    assert pc.link_handler("no-such-scheme-of-afo") == ""


def test_a_mac_starts_a_program_by_its_bundle(tmp_path):
    """open_program on a Mac: the program's .app is opened as Finder opens it (LaunchServices), not its executable
    run by hand; a bare executable is not started. The bundle here runs in the background only - it takes nobody's
    front - and writes that it ran."""
    mark = tmp_path / "ran.txt"
    probe = bundle(tmp_path, "Probe", {"CFBundleIdentifier": f"uz.example.probe{os.getpid()}",
                                       "CFBundleExecutable": "probe", "LSBackgroundOnly": True},
                   script=f'#!/bin/sh\necho ran > "{mark}"\n')  # fmt: skip
    pc.start_file(str(probe / "Contents" / "MacOS" / "probe"))
    end = time.monotonic() + 20
    while not mark.exists() and time.monotonic() < end:
        time.sleep(0.2)
    assert mark.read_text().strip() == "ran"
    with pytest.raises(pc.ScreenError):
        pc.start_file("/usr/bin/true")


def test_a_new_app_in_a_programs_folder_brings_a_look_soon(tmp_path, monkeypatch):
    """The catalog watches the folders a Mac's programs are put in (the Start menu's folders on Windows): an .app
    dropped there brings a look in a few seconds. The real file system's events (FSEvents) - a folder of the test's
    own stands for /Applications."""
    from hub import programs_mac as mac

    monkeypatch.setattr(mac, "app_folders", lambda: [tmp_path])

    async def scenario() -> list[str]:
        catalog = programs.ProgramCatalog(None, None, 0)
        catalog._loop = asyncio.get_running_loop()
        asked = []
        catalog.soon = lambda: asked.append("soon")
        catalog._watch_start_menu()
        try:
            await asyncio.sleep(1.0)
            (tmp_path / "notes.txt").write_text("not a program")
            bundle(tmp_path, "New", TOOL)
            for _ in range(50):
                if asked:
                    break
                await asyncio.sleep(0.2)
            return asked
        finally:
            await catalog.stop()

    assert asyncio.run(scenario())


def test_an_app_is_added_by_hand(tmp_path):
    """A program the look does not see, picked by the user: on a Mac its .app - known then by its executable, named as
    the Mac names it."""
    from hub import programs_mac as mac

    tool = bundle(tmp_path, "Tool", TOOL, strings={"ru": "Инструмент"})
    app = create_app(HubSettings(paths=data_paths(), llama_swap_url="http://127.0.0.1:9", status_interval_s=0,
                                 process_interval_s=0))  # fmt: skip
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        client.headers["Authorization"] = "Bearer " + (data_paths().tokens / "app.token").read_text(encoding="utf-8")
        added = client.post("/v1/programs", json={"path": str(tool)})
        assert added.status_code == 201, added.text
        program = added.json()
        assert program["kind"] == "manual" and program["exe"] == str(tool / "Contents" / "MacOS" / "tool")
        assert program["name"] == mac.mac_app(tool, mac.languages()).name
        assert client.post("/v1/programs", json={"path": str(tool)}).status_code == 200  # already there
        (tmp_path / "Folder.app").mkdir()
        assert client.post("/v1/programs", json={"path": str(tmp_path / "Folder.app")}).status_code == 422


def test_a_macs_own_part_is_not_added_by_hand(tmp_path):
    """«Добавить .app…» with a part of macOS itself (M5.4): refused, and the window is told what it is, by its name -
    nothing added; the same part linked into a folder of the user's too."""
    from hub import programs_mac as mac

    (tmp_path / "Viewer.app").symlink_to(TICKET_VIEWER)
    name = mac.mac_app(TICKET_VIEWER, mac.languages()).name
    app = create_app(HubSettings(paths=data_paths(), llama_swap_url="http://127.0.0.1:9", status_interval_s=0,
                                 process_interval_s=0))  # fmt: skip
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        client.headers["Authorization"] = "Bearer " + (data_paths().tokens / "app.token").read_text(encoding="utf-8")
        for path in (TICKET_VIEWER, tmp_path / "Viewer.app"):
            refused = client.post("/v1/programs", json={"path": str(path)})
            assert refused.status_code == 422, refused.text
            detail = refused.json()["detail"]
            assert (detail["code"], detail["name"]) == ("system_part", name), detail
            assert f"«{name}» is a part of macOS itself" in detail["message"]
        listed = client.get("/v1/programs").json()["programs"]
        assert not [p for p in listed if "Ticket Viewer" in p["exe"]]
