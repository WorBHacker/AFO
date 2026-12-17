"""The approval queue (D17, D18): an agent asks before it acts, and waits until the user answers.

Claude Code started by the hub asks through the hub's MCP tool approval_prompt (its --permission-prompt-tool); the
request lands here, in the same queue the hub's own agents will use (stage 5). The user answers in the app:
allow once, allow for this chat, allow always for this project (a rule, stage 5), or deny with a comment the
agent reads. An answer "for this chat" or "for this project" covers later requests of the same kind there - the same
tool, or for a command the same command - except destructive commands (git push, reset --hard, rm -r...), which are
asked every time (D17). A project's rule answers for a write only when the write lands inside the project
(in_project): a file elsewhere on the disk is asked about as ever. Each request is a row in `approvals` with who
asked, what, and who answered how; nothing is forgotten. Whether it is destructive, or runs what its line does not
name, is read once, when it is asked, and kept with the row. The hub's own models ask here too, before they write a file
(write_file, edit_file). A write into a file the window's editor holds with unsaved edits (`Unsaved`, D47) is asked
in every mode, and no answer covers it. Such a write's request shows its hunks too (17.2, D51), and the user may
allow only some of them - this once.

Events: approval.requested {approval}, approval.decided {approval} - both in the feed. A request still open when
its run ends (or the hub stops) is closed as expired: nobody waits for that answer any more.
"""

from __future__ import annotations

import asyncio
import contextlib
import difflib
import functools
import json
import ntpath
import re
import sqlite3
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from common import invisible, samepath
from common.i18n import N_, tr

from . import changes, gpu_card, projects
from .db import Database, utc_now
from .events import EventBus

COMMAND_TOOLS = {"Bash", "PowerShell", "run_command"}
WRITE_TOOLS = {"Edit", "MultiEdit", "Write", "NotebookEdit", "write_file", "edit_file", "goal_rollback"}
NETWORK_TOOLS = {"WebFetch", "WebSearch", "web_fetch", "web_search", "http_request", "mail_send"}
SCREEN_TOOLS = {"screen_act", "screen_send"}  # the autonomous agent at the desktop (9.6, D41)
# read-only commands asked of no one (Q2's first list): they show, they never change
SAFE_COMMANDS = {f"run_command:{c}" for c in ("git status", "git diff", "git diff --stat", "git log --oneline",
                                              "git log --oneline -20", "git branch", "dir", "ls", "pwd")}  # fmt: skip
HUB_WRITES = {"write_file": "Write", "edit_file": "Edit"}  # the hub's own write tools, shown like Claude Code's
# tools whose class of action the hub learns at run time - an outside MCP server's (9.5, D42): read, write, command,
# network, send or destructive; the last three are asked every time
CLASSED: dict[str, str] = {}
CLASSED["browser_submit"] = "send"  # (78.2) a form sent on a site: no answer «for the chat» covers it
CLASS_KINDS = {"read": "other", "write": "write", "command": "command", "network": "network", "send": "network",
               "destructive": "command"}  # fmt: skip
CLASS_WORDS = {"read": N_("только читает"), "write": N_("меняет данные"), "command": N_("запускает команды"),
               "network": N_("ходит в сеть"), "send": N_("отправляет от вашего имени"),
               "destructive": N_("удаляет или необратимо меняет")}  # fmt: skip
SCOPES = ("once", "chat", "project")
PREVIEW_LINES = 400
PREVIEW_CHARS = 40_000
READ_MAX_BYTES = 2 * 1024 * 1024
REST = r"[^;&|\n]*"  # the rest of the same command, up to the next one
COMMAND_END = re.compile(r"[;&|\n]")
LINE_END = re.compile(r"\n")
# git and the options it takes before its command (`git -C ../x push` is a push all the same); flags whose letter's
# case matters (-D, -f, -d) are matched with it, the rest of a command without
GIT_WORD = re.compile(r"\bgit(?:\.exe)?\"?", re.IGNORECASE)
GIT_OPTION = re.compile(
    r"\s+(?:-C\s+(?:\"[^\"]*\"|'[^']*'|\S+)|-c\s+\S+|--(?:git-dir|work-tree|namespace|exec-path|config-env)"
    r"(?:=\S+|\s+\S+)|-p|-P|--no-pager|--paginate|--bare|--no-replace-objects|"
    r"--(?:literal|glob|noglob|icase)-pathspecs|--no-optional-locks|--no-lazy-fetch)",
    re.IGNORECASE,
)
SPACE = re.compile(r"\s+")
# One request asks several things of the same command, one after another: whether it wipes, hides, goes to the network,
# reaches the hub's data (Т12). What its text says is worked out once and kept for the last few commands - the text
# alone decides it: what depends on the tool, the project or the disk is never kept
KEPT = 8
# what a pattern that does not look at the case takes for i and s besides them (for k - the Kelvin sign, which is k in
# lower case)
CASES = str.maketrans({"\u0130": "i", "\u0131": "i", "\u017f": "s"})
HEAD = re.compile(r"\\b(?:\(\?:)?(?P<words>[\w-]+(?:\|[\w-]+)*)\)?(?:\(\?:\\\.exe\)\?)?\\b")


def folded(text: str) -> str:
    """`text` in lower case as the patterns read it: every letter a pattern takes for an ASCII one is that one. Only to
    see whether a word is in it at all."""
    return (text if text.isascii() else text.translate(CASES)).lower()


def head_words(head: str) -> tuple[str, ...]:
    """The words of a head - `\\bcipher\\b`, `\\b(?:rm|del)\\b` -, in lower case: a text with none of them is not
    searched for it. A head of another shape is a mistake of ours, said at the start, not a command let through."""
    if (found := HEAD.fullmatch(head)) is None:
        raise ValueError(f"a head is words and nothing else: {head!r}")
    return tuple(word.lower() for word in found["words"].split("|"))


@functools.lru_cache(KEPT)
def git_commands(text: str) -> tuple[int, ...]:
    """Where git's commands begin in `text`, after git and its options. Read once, left to right (ВО81): as a part
    of every pattern, each `git` of `git -C git -C …` read the options to the line's end again - and, the options
    given back two ways each (`-C` is `-c` too, case aside), a line of 3000 held the hub for more than 20 s. A `git`
    that is an option's argument of an earlier one (`git -C git push`) ends where that one's options end: not read
    again."""
    found, read_to = [], -1
    for word in GIT_WORD.finditer(text):
        if word.start() < read_to:
            continue
        at = word.end()
        while option := GIT_OPTION.match(text, at):
            at = option.end()
        read_to = at
        if space := SPACE.match(text, at):
            found.append(space.end())
    return tuple(found)


class Reading:
    """A pattern of commands as plain branches, `head(?=[^;&|\n]*tail)` ones - a command's word and what it must
    have after it in the same command (`line`: in the same line) - and git's commands, with their tails too: read in
    time that grows as the line does (the audit of internal errors, ВО81). As one regex it looked for a tail to the
    command's end from every head, and a line of 3000 `git reset` held the hub for a second - the regex runs in the
    event loop, and would hold the GIL in a thread as well. Here each command's first head is looked at, once: a
    later head of the same command finds no tail the first did not. A head whose words are not in the text is not
    looked for, nor are git's commands one by one where none of them is (Т12). `search` answers as the regex did."""

    def __init__(self, plain: str, ahead: Sequence[tuple[str, Sequence[str], bool]] = (),
                 git: Sequence[tuple[str, Sequence[str]]] = (), flags: int = re.IGNORECASE) -> None:  # fmt: skip
        def tails(said: Sequence[str], line: bool = False) -> list[re.Pattern]:
            return [re.compile(("[^\n]*" if line else REST) + tail, flags) for tail in said]

        self._plain = re.compile(plain, flags)
        self._ahead = [(head_words(head), re.compile(head, flags), tails(said, line),
                        LINE_END if line else COMMAND_END) for head, said, line in ahead]  # fmt: skip
        self._git = [(re.compile(word, flags), tails(said)) for word, said in git]
        self._any_git = re.compile("|".join(f"(?:{word})" for word, _said in git), flags) if git else None

    def search(self, text: str) -> bool:
        if self._plain.search(text):
            return True
        words = folded(text) if self._ahead else ""
        for said, head, tails, end in self._ahead:
            if not any(word in words for word in said):
                continue
            at = 0
            while found := head.search(text, at):
                if all(tail.match(text, found.end()) for tail in tails):
                    return True
                after = end.search(text, found.end())  # on to the next command (line)
                if after is None:
                    break
                at = after.end()
        starts = [at for at in git_commands(text) if self._any_git.match(text, at)] if self._any_git else []
        for word, tails in self._git:
            skip = -1
            for at in starts:
                if at < skip or not (found := word.match(text, at)):
                    continue
                if all(tail.match(text, found.end()) for tail in tails):
                    return True
                after = COMMAND_END.search(text, found.end())  # the same git command later in this one: no tail
                if after is None:
                    break
                skip = after.end()
        return False


DESTRUCTIVE = Reading(
    # deleting folders and many files: sh, cmd and PowerShell
    r"\brm\s+-\w*[rf]|\b(?:rmdir|rd)\s+/s|\bdel\s+/[sq]|\bClear-Content\b|\bclc\b|\bshutil\.rmtree\b|\brimraf\b"
    # disks, the registry, backups, the computer itself, databases
    r"|\bformat\s+[a-z]:|\b(?:Format-Volume|Clear-Disk|Initialize-Disk|Remove-Partition|diskpart)\b"
    r"|\breg(?:\.exe)?\s+delete\b|\bRemove-ItemProperty\b|\bbcdedit\b"
    r"|\bdrop\s+(?:table|database)\b|\btruncate\s+table\b|\b(?:shutdown|Stop-Computer|Restart-Computer|mkfs)\b"
    # a Mac's (the macOS plan, M1.4в): root's rights; AppleScript, which drives any program; the keychain's passwords
    # and trust; settings; the system's protection, Time Machine; the computer itself. `security` and `defaults` -
    # where a command begins. What a Mac's command must have after its word is among the heads and tails below
    r"|\b(?:sudo|doas)\b|\bosascript\b"
    r"|(?:^|[;&|({`]|\$\(|\b(?:sudo|exec|xargs)\s)\s*(?:security\s+(?:delete-|dump-|export\b|unlock-|set-|import\b"
    r"|add-|remove-|authorizationdb\b|trust-settings-|find-(?:generic|internet)-password\b)"
    r"|defaults\s+(?:-currentHost\s+|-host\s+\S+\s+)?(?:write|delete|remove|import|rename)\b)"
    r"|\bcsrutil\s+(?:disable|enable|clear|authenticated-root)\b"
    r"|\bfdesetup\s+(?:disable|enable|changerecovery|removerecovery|remove|add)\b"
    r"|\bnvram\s+(?:-[cd]|(?!-)[^\s;&|=]+=)|\btmutil\s+(?:delete\w*|thinlocalsnapshots|disable\w*|removedestination)\b"
    r"|\bpmset\s+-[abcu]\b|\bsystemsetup\s+-set|\b(?:reboot|halt)\b"
    # a string run as code
    r"|\b(?:iex|Invoke-Expression)\b",
    [
        # PowerShell's parameters may be cut short: -r, -rec...
        (r"\b(?:Remove-Item|ri|rm|del|erase|rd|rmdir)\b", [r"\s-r(?:e(?:c(?:u(?:r(?:se?)?)?)?)?)?(?:\s|$|:)"], False),
        (r"\b(?:Remove-Item|ri|rm|del|erase)\b", [r"\*"], False),
        (r"\brmSync\b", ["recursive"], True),
        (r"\bRemove-Item\b", [r"\bHK(?:LM|CU|CR|U|CC):"], False),
        (r"\b(?:vssadmin|wbadmin)\b", [r"\bdelete\b"], False),
        (r"\bcipher\b", [r"\s/w"], False),
        # what the person cannot read before it runs: an encoded PowerShell command
        (r"\b(?:powershell|pwsh)(?:\.exe)?\b", [r"\s-(?:e|ec|en\w*)\s+[A-Za-z0-9+/=]{8,}"], True),
        # a Mac's (M1.4в): disks, services and what starts at login, the system's protection, users, many files
        # deleted by find - each command's word with what it must have after it in the same command
        (
            r"\bdiskutil\b",
            [
                r"\b(?:erase\w*|zeroDisk|randomDisk|secureErase|partitionDisk|reformat"
                r"|delete(?:Volume|Container|Partition|Snapshot)|splitPartition|mergePartitions"
                r"|resize(?:Volume|Container))\b"
            ],
            False,
        ),
        (r"\bdd\b", [r"\bof=/dev/"], False),
        (
            r"\blaunchctl\b",
            [
                r"\b(?:load|unload|bootstrap|bootout|enable|disable|remove|kickstart|kill|submit|setenv"
                r"|unsetenv|config|reboot)\b"
            ],
            False,
        ),
        (r"\bspctl\b", [r"\s--(?:master-|global-)?(?:disable|enable|add|remove)\b"], False),
        (r"\bdscl\b", [r"\s-(?:delete|create|passwd|append|merge|change)\b"], False),
        (
            r"\bsysadminctl\b",
            [
                r"\s-(?:delete|addUser|resetPasswordFor|secureToken(?:On|Off)|guestAccount|autologin"
                r"|screenLock|\w+GuestAccess)"
            ],
            False,
        ),
        (r"\bxattr\b", [r"\s(?:-[a-z]*c|-[a-z]*d\s+com\.apple\.quarantine)"], False),
        (r"\bfind\b", [r"\s-(?:delete\b|exec(?:dir)?\s+rm\b)"], False),
    ],
    git=[
        (r"push\b|restore\b|stash\s+(?:drop|clear)\b|reflog\s+(?:expire|delete)\b|filter-(?:branch|repo)\b", []),
        ("reset", [r"\s--hard\b"]),
        ("clean", [r"\s(?:-[a-z]*f|--force\b)"]),
        ("branch", [r"\s(?-i:-[a-zA-Z]*D)"]),
        ("branch", [r"\s(?:(?-i:-d)|--delete)\b", r"\s(?:(?-i:-f)|--force)\b"]),
        ("checkout", [r"\s(?:--(?:\s|$)|(?-i:-f)\b|--force\b|\.(?:\s|$|[;&|]))"]),
        ("switch", [r"\s(?:(?-i:-f)\b|--force\b|--discard-changes\b)"]),
        (r"worktree\s+remove", [r"\s(?:(?-i:-f)\b|--force\b)"]),
        ("update-ref", [r"\s(?:(?-i:-d)\b|--delete\b)"]),
        ("gc", [r"\s--prune\b"]),
    ],
)
# commands that reach the network - installs, downloads, git's remote work, tools run from a registry: asked every
# time (D19)
NETWORK = Reading(
    r"\b(?:pip3?|uv|poetry|pipx)\s+(?:install|add|sync|download)\b|\b(?:npm|pnpm)\s+(?:i|install|add|ci|exec|dlx)\b"
    r"|\byarn\s+(?:add|dlx)\b|\b(?:npx|uvx|bunx)\b|\bcurl\b|\bwget\b|\bInvoke-(?:WebRequest|RestMethod)\b|\biwr\b"
    r"|\birm\b|\bNet\.(?:WebClient|Sockets)\b|\bDownload(?:String|File|Data)\b|\bStart-BitsTransfer\b|\bbitsadmin\b"
    r"|\bdocker\s+(?:pull|push)\b|\bwinget\b|\bchoco\b|\bscoop\b|\bcargo\s+(?:install|add)\b"
    r"|\bgo\s+(?:get|install)\b|\bssh\b|\bscp\b"
    r"|\bbrew\s+(?:install|reinstall|upgrade|update|fetch|tap|bundle)\b|\bsoftwareupdate\b|\bport\s+(?:install|"
    r"selfupdate|upgrade)\b|\bgem\s+install\b|\bmas\s+(?:install|upgrade)\b",  # a Mac's (M1.4в)
    [(r"\bcertutil\b", ["-urlcache"], False)],
    git=[(r"(?:clone|pull|fetch|ls-remote|submodule\s+update)\b", [])],
)
# what runs something the line does not name (D46, step 13.11): a string made into code, a new alias or function,
# git's aliases, a command named by a variable, decoded text run - nobody reads what it does before it runs, so it is
# asked as a destructive command is. A computed name after `&` or `.` is CALL's, decoded text run is decoded_run's
OPAQUE = Reading(
    r"\[scriptblock\]::Create|\bNewScriptBlock\b|\.Invoke(?:Script|ReturnAsIs)?\s*\("
    r"|\b(?:Set-Alias|New-Alias)\b|\b(?:sal|nal)\s+(?:-\w+\s+)?[\w-]+\s+[\w.\\/:-]+|\balias\s+[\w-]+="
    r"|\b(?:function|filter)\s+[\w-]+\s*(?:\([^)]*\)\s*)?\{|\bfunction:|\beval\s+[\"'$]"
    # sh's `name() {`: read from the start of the name, once (from each of its letters it was slow, ВО81)
    r"|(?<![\w-])-*+\w[\w-]*+\s*\(\)\s*\{"
    r"|(?:^|[;&|]\s*)[\"']?\$\{?\w+\}?[\"']?\s+\w"  # sh: `$g push` (not PowerShell's `foreach ($f in ...)`)
    r"|\bGIT_CONFIG_(?:PARAMETERS|COUNT|KEY_\d+)\b",
    [(r"\bgit\b", [r"\balias\."], False)],
)
# decoded text run: a line that launches something and decodes something. Two plain searches in a line - as one more
# branch of OPAQUE they looked to the line's end from every position of it, and a long command in one line held the
# hub for seconds (the audit of internal errors, ВО45)
LAUNCH = re.compile(r"\b(?:exec|eval|system|popen|subprocess|spawn\w*|execSync|child_process|Start-Process)\b"
                    r"|\|\s*(?:ba|z|da|k)?sh\b(?!\s+-n\b)|\b(?:ba|z|da|k)?sh\s+-c\b",  # a shell given the text (M1.4в)
                    re.IGNORECASE)  # fmt: skip
DECODING = re.compile(r"b64decode|base64|fromhex|unhexlify|decompress|\batob\b|\bchr\s*\(|fromCharCode|\[char\]",
                      re.IGNORECASE)  # fmt: skip
# PowerShell's call operator and dot-sourcing, and what they call: `& "C:\...\git.exe"` names its program, `& $x`
# and `& ('g'+'it')` do not
CALL = re.compile(r"""(?:(?<![&\w])&(?!&)|(?:^|(?<=[;|({&"']))\s*\.(?=\s))\s*(?P<target>"[^"]*"|'[^']*'|[^\s;|&]+)""")
NAME = re.compile(r"[\w.\-]+")
# a variable the line gives a literal and goes on to use: PowerShell's, sh's, cmd's
SET = (
    re.compile(r"\$(\w+)\s*=\s*(?:'([^']*)'|\"([^\"$]*)\")"),
    re.compile(r"(?:^|[;&|]\s*)(\w+)=(?:'([^']*)'|\"([^\"$]*)\"|([^\s'\"$;&|]*))(?=\s*(?:[;&|]|$))"),
    re.compile(r"\bset\s+\"?(\w+)=([^\"&|\n]*)", re.IGNORECASE),
)
USED = re.compile(r"\$\{?(\w+)\b\}?(?!\s*=)|%(\w+)%")
JOINED = re.compile(r"['\"]\s*\+\s*['\"]")  # 'g'+'it'
HANDED = re.compile(r"\s-(?:FileP\w*|PSPath|Ar\w*)\b", re.IGNORECASE)  # Start-Process -FilePath git -ArgumentList
# the hub's own data named in a command (D46, step 13.12): a token file, the database, the names that lead to the data
# folder; the folder's own path is projects.HUB_DATA
HUB_DATA_NAMES = re.compile(
    r"(?<![\w.$])(?:app|hub-[\w-]+)\.token\b(?!\s*\()|\*\.token\b|\btokens/+[^\s\"']*\.token\b|\bhub\.db\b"
    r"|\bLOCALCHAT_(?:DATA_DIR|HOME)\b|\b(?:AFO|LocalChat)/+data\b",
    re.IGNORECASE,
)
SEARCHES = {"web_search", "WebSearch"}  # a query leaves this computer: asked every time, never covered (D19)
SELECT = "SELECT a.*, c.name AS client FROM approvals a LEFT JOIN clients c ON c.id = a.client_id"
DENIED = "the user denied this"
EXPIRED = "nobody answered: the run ended before the user did"
STOPPING = "nobody answered: the hub is stopping"
FULL_BY = "full"  # who allowed what an autonomous run in «Полный» did unasked (D56)
FULL_NEVER = ("not done: «Полный» asks nothing, and this {why} - the hub does not do that unasked (D56). "
              "Say so in your report: the user does it, or gives the task in another mode.")  # fmt: skip  # i18n: keep


ALL_WRITES, ALL_COMMANDS = "write", "command"  # a project's rule: every edit of its files, every command in it
BLOCKED_HOURS, BLOCKED_SHOWN = 24, 20  # «Недавно заблокировано»: how far back, how many
RULES_BY = "rules"  # who refused what a trusted chat does not do unasked (2026-11-18): the rules, nobody was asked
TRUSTED_NEVER = ("not done: «Доверенный» never does this - it reaches the hub's own data (its keys, its database). "
                 "Nobody is asked about it: do the task without it, "
                 "or tell the user why you needed it.")  # fmt: skip  # i18n: keep
TRUSTED_NOT_YET = ("not done: «Доверенный» does not do this unasked - it deletes or cannot be undone, or runs what "
                   "its line does not name. Do the task another way. If there is no other way, call it once more: "
                   "the user will be asked then.")  # fmt: skip  # i18n: keep


class ApprovalError(Exception):
    """The message is fit to show."""


@dataclass(frozen=True)
class Decision:
    allow: bool
    comment: str = ""
    approval_id: str | None = None
    hunks: tuple[int, ...] | None = None  # a write allowed in part (17.2): the hunks chosen; None - the whole


def kind(tool: str) -> str:
    """command, write, network or other - how the app shows the request."""
    if tool in COMMAND_TOOLS or tool in SCREEN_TOOLS:
        return "command"
    if tool in WRITE_TOOLS:
        return "write"
    if tool in CLASSED:
        return CLASS_KINDS[CLASSED[tool]]
    return "network" if tool in NETWORK_TOOLS else "other"


def sends(tool: str) -> bool:
    """What goes out in the person's name: asked every time (D41), an MCP tool of the class "send" (D42) too."""
    return tool in ("screen_send", "mail_send") or CLASSED.get(tool) == "send"


@functools.lru_cache(KEPT)
def spellings(command: str) -> tuple[str, str, str]:
    """A command line as written, and as the shell would read it (D46, step 13.11): without PowerShell's backticks and
    cmd's carets, joined strings joined, the variables the line set put in; and that without quotes and brackets, an
    argument list as arguments - `g`i`t p`u`s`h`, `$g='git'; & $g push` and `Start-Process git -ArgumentList push` are
    pushes. Only for classing: the command runs as written. A reading of text, not a parser."""
    plain = JOINED.sub("", command.replace("`", "").replace("^", ""))
    known: dict[str, str] = {}
    for pattern in SET:
        for match in pattern.finditer(plain):
            known[match.group(1).lower()] = next(g for g in match.groups()[1:] if g is not None)
    plain = USED.sub(lambda m: known.get((m.group(1) or m.group(2)).lower(), m.group(0)), plain)
    bare = HANDED.sub(" ", re.sub(r"@\(|[(),]", " ", re.sub(r"[\"']", "", plain)))
    return command, plain, bare


def _texts(command: str) -> tuple[str, ...]:
    """A command's spellings, each text once: where the line has no quotes, brackets or variables they are one."""
    return tuple(dict.fromkeys(spellings(command)))


def _unnamed(target: str) -> bool:
    """What `&` or `.` calls is computed, not named: `$x`, `(...)`, `"$x"`. `& "C:\\...\\git.exe"` and
    `& $env:ProgramFiles\\Git\\bin\\git.exe` name their program; a script block shows what it runs."""
    if target[0] in "([":
        return True
    if target[0] in "\"'":
        if len(target) < 2 or target[-1] != target[0]:
            return False  # a quote mark in text, not a quoted name
        target = target[1:-1]
    elif target[0] != "$":
        return False
    return not NAME.fullmatch(re.split(r"[\\/]", target)[-1])


def opaque(tool: str, data: dict[str, Any]) -> bool:
    """A command that runs something its line does not name (D46, step 13.11): asked as a destructive one, every
    time; the card says why."""
    return tool in COMMAND_TOOLS and _hides(str(data.get("command", "")))


@functools.lru_cache(KEPT)
def _hides(command: str) -> bool:
    plain = spellings(command)[1]
    if OPAQUE.search(plain) or decoded_run(plain):
        return True
    return any(_unnamed(m.group("target")) for m in CALL.finditer(plain))


def decoded_run(text: str) -> bool:
    """Text made into what runs: some line of `text` both launches something and decodes something."""
    return any(LAUNCH.search(line) and DECODING.search(line) for line in text.split("\n"))


def destructive(tool: str, data: dict[str, Any]) -> bool:
    return _wipes(tool, data) or opaque(tool, data)


def _wipes(tool: str, data: dict[str, Any]) -> bool:
    """Destructive by its class or by its command's own words - what its line does not name aside (opaque)."""
    if CLASSED.get(tool) == "destructive" or tool == "goal_rollback":  # a goal's files put back (11.6): the user's
        return True
    return tool in COMMAND_TOOLS and _deletes(str(data.get("command", "")))


@functools.lru_cache(KEPT)
def _deletes(command: str) -> bool:
    return any(DESTRUCTIVE.search(text) for text in _texts(command))


@functools.lru_cache(KEPT)
def _goes_out(command: str) -> bool:
    return any(NETWORK.search(text) for text in _texts(command))


def flags(tool: str, data: dict[str, Any]) -> tuple[bool, bool]:
    """(destructive, opaque) of a request, each read once: worked out when the request is asked or refused, and kept
    with its row (ВО45) - the lists read the row, not the command again."""
    hidden = opaque(tool, data)
    return hidden or _wipes(tool, data), hidden


@functools.lru_cache(KEPT)
def _slashed(command: str) -> tuple[bool, tuple[str, ...]]:
    """Whether a command names the hub's data by the names that lead to it, whatever the folder; its texts with one
    kind of slash."""
    texts = tuple(text.replace("\\", "/") for text in _texts(command))
    return any(HUB_DATA_NAMES.search(text) for text in texts), texts


def hub_data(tool: str, data: dict[str, Any], root: Path | None = None) -> bool:
    """A command that names the hub's own data - its folder, a token file, the database (D46, step 13.12): what it
    prints goes to a model, so it is asked every time, in a trusted chat too, and an answer covers nothing. In a
    project that holds the data folder (a checkout of LocalChat keeps it as `data`), the folder's path inside the
    project names it as well; `root` - the project the command runs in. A project that lives in the folder itself
    (a proving ground's copy, 20.5) may name its own path - not a way out of it with «..»."""
    if tool not in COMMAND_TOOLS:
        return False
    named, texts = _slashed(str(data.get("command", "")))
    if named:
        return True
    folder = projects.HUB_DATA
    inside = projects.private_part(root) if root is not None else ""
    own = ""
    if folder is not None and root is not None and samepath.inside(root.resolve(), folder.resolve()):
        own = root.resolve().as_posix().casefold()
    for flat in texts:
        path = re.sub(re.escape(own) + r"(?!/+\.\.)", "", flat.casefold()) if own else flat.casefold()
        if folder is not None and folder.as_posix().casefold() in path:
            return True
        if inside and re.search(rf"(?<![\w.-]){re.escape(inside)}", flat, re.IGNORECASE):
            return True
    return False


def trusted_skips(tool: str, data: dict[str, Any], root: Path | None = None) -> bool:
    """What a trusted chat (D17) does without asking: writes, commands, the network, sending - the user's word
    2026-10-28 - all but a destructive action, which is asked every time and allowed by its button only (D38), and a
    command that reaches into the hub's own data (D46)."""
    return not destructive(tool, data) and not hub_data(tool, data, root)


def trusted_refuses(tool: str, data: dict[str, Any], root: Path | None = None, *, wipes: bool | None = None,
                    again: bool = False) -> str | None:  # fmt: skip
    """What a trusted chat does instead of asking on every step (the user's word 2026-11-18, «как auto»): what
    reaches the hub's own data is refused, every time; what deletes or cannot be undone (`wipes` - said by the
    caller for a tool that is not a command: an outside MCP server's destructive one) is refused once, and asked
    when the model calls for it `again` right after. The words the model reads; '' - ask the user; None - done
    unasked."""
    if hub_data(tool, data, root):
        return TRUSTED_NEVER
    if not (destructive(tool, data) if wipes is None else wipes):
        return None
    return "" if again else TRUSTED_NOT_YET


def beyond_full(tool: str, data: dict[str, Any], root: Path | None = None, *, unsaved: bool = False) -> str | None:
    """What «Полный» (D56) does not do, since it asks nothing - the user's choice 2026-11-08: what deletes or cannot
    be undone (a command that runs what its line does not name too), what reaches the hub's own data, a write over the
    user's unsaved edits are refused, not asked. None: done unasked."""
    if destructive(tool, data):
        why = "deletes or cannot be undone, or runs what its line does not name"
    elif hub_data(tool, data, root):
        why = "reaches the hub's own data (its keys, its database)"
    elif unsaved:
        why = "would write over the user's unsaved edits in the window's editor"
    else:
        return None
    return FULL_NEVER.format(why=why)


def written(tool: str, data: dict[str, Any], root: Path | None) -> Path | None:
    """The file a write names: the hub's tools count their path from the project, Claude Code's is absolute or counts
    from it too; None for what is not a write, or a relative path with no project to count from."""
    name = _named(tool, data)
    if not name:
        return None
    if tool in HUB_WRITES and root is not None:  # as the hub's own tools read it: `\` a folder's on a Mac too
        return projects.joined(root, name.strip())
    path = Path(name.strip())
    if not path.is_absolute():
        if root is None:
            return None
        path = root / path
    return path


def _named(tool: str, data: dict[str, Any]) -> str:
    """The path a write names, as it was given; '' for what is not a write or names none."""
    if tool not in WRITE_TOOLS:
        return ""
    name = data.get("path" if tool in HUB_WRITES else "notebook_path" if tool == "NotebookEdit" else "file_path")
    return name if isinstance(name, str) and name.strip() else ""


def in_project(tool: str, data: dict[str, Any], root: Path | None, others: Sequence[Path] = ()) -> bool:
    """Does this write land inside the project at `root` - or, given the chat's `others` projects, inside one of
    them (an answer for the chat covers those, ВО72; a path is still counted from `root`, Claude Code's folder)? Only
    then a rule of the project answers for it (the audit
    of internal errors, ВО46: «Всегда в проекте» on an edit let Claude Code write anywhere on the disk - its paths are
    full ones). The path is read as the write itself reads it: the hub's own tools' as they resolve it
    (projects.resolve_inside); Claude Code's - full, or counted from the project - by the real file it leads to, so
    `..`, a junction or a link out of the project are outside, and the hub's own data inside a project is too. Another
    drive or a share is outside without being looked at: nothing is opened there. A spelling Windows reads its own way
    - a name ending in a dot or a space, a stream (`a.txt:x`), a device (`nul`) - is not judged at all, nor is a
    request with no path, a path with no project to count from, or one that does not resolve: the user is asked.
    Reads the disk: not for the event loop."""
    name, path = _named(tool, data), written(tool, data, root)
    if root is None or path is None:
        return False
    try:
        if tool in HUB_WRITES:
            projects.resolve_inside(root, name)
            return True
        if ntpath.isreserved(name):
            return False
        real = None
        for folder in (root, *others):
            if path.drive.casefold() != folder.drive.casefold():
                continue  # another drive or a share: not looked at
            real, home = real or path.resolve(), folder.resolve()
            if samepath.inside(real, home) and not projects.private(home, real):
                return True
        return False
    except projects.ProjectError, OSError, ValueError:
        return False


def trusted_write(tool: str, data: dict[str, Any], root: Path | None, others: Sequence[Path] = ()) -> str | None:
    """«Доверенный» and a write of Claude Code's own (the audit of internal errors, ВО72; the trusted chat was agreed
    as «как auto» for its projects, not for the whole disk): what lands in the hub's data folder is refused every time
    (TRUSTED_NEVER - its tokens, its database; the CLI's own --disallowedTools is not all there is), what lands outside
    the chat's projects is asked ('') - a path the hub cannot judge too; None: inside them, by the rules as ever. Reads
    the disk: not for the event loop."""
    if in_project(tool, data, root, others):
        return None
    path, folder = written(tool, data, root), projects.HUB_DATA
    try:
        if path is not None and folder is not None and samepath.inside(path.resolve(), folder.resolve()):
            return TRUSTED_NEVER
    except OSError, ValueError:
        pass
    return ""


class Unsaved:
    """The files the window's editor holds with edits not saved yet (D47, step 14.2c) - one Ctrl+S from being
    written over: a model's write into one is asked in every mode, a trusted chat's too, and no answer covers it. The
    window says the whole list each time it changes and whenever its events connect; the hub forgets it a while after
    the last window went (api/events_ws.py)."""

    def __init__(self) -> None:
        self._paths: set[str] = set()

    def say(self, paths: list[Path]) -> None:
        self._paths = {found for p in paths if (found := _same(p))}

    def forget(self) -> None:
        self._paths = set()

    def holds(self, tool: str, data: dict[str, Any], root: Path | None) -> bool:
        if tool == "goal_rollback":  # a goal's files put back (11.6): any of those it writes or removes (19.6)
            paths = data.get("paths") if isinstance(data.get("paths"), list) else []
            return any(_same(Path(p)) in self._paths for p in paths if isinstance(p, str) and p)
        path = written(tool, data, root)
        return path is not None and _same(path) in self._paths

    async def aholds(self, tool: str, data: dict[str, Any], root: Path | None) -> bool:
        """`holds` off the hub's loop: its paths are resolved on the disk, and a slow or network one held the whole
        hub at every card (the small leftovers, Х12б). Nothing held unsaved - nothing to look up."""
        return bool(self._paths) and await asyncio.to_thread(self.holds, tool, data, root)


def _lands(tool: str, data: dict[str, Any], root: Path | None, others: Sequence[Path]) -> tuple[bool, bool]:
    """(inside the project at `root`, inside one of the chat's projects) for a write; (False, False) for the rest."""
    if tool not in WRITE_TOOLS:
        return False, False
    here = in_project(tool, data, root)
    return here, here or (bool(others) and in_project(tool, data, root, others))


def _same(path: Path) -> str:
    """One spelling for one file: resolved, as its disk compares names - Windows' case, a Mac's case and NFC
    (common/samepath.py; '' for a path that does not resolve)."""
    try:
        return samepath.key(path.resolve())
    except OSError, ValueError:
        return ""


def network(tool: str, data: dict[str, Any]) -> bool:
    if CLASSED.get(tool) in ("network", "send") or tool == "mail_send" or tool in SEARCHES:
        return True
    return tool in COMMAND_TOOLS and _goes_out(str(data.get("command", "")))


def grant_key(tool: str, data: dict[str, Any], root: Path | None = None, *, wipes: bool | None = None) -> str | None:
    """What an answer "for this chat" covers; None when nothing may be covered so (a destructive command, one that
    reaches the network or the hub's own data). `wipes` - is it destructive, when the caller has read that already."""
    wipes = destructive(tool, data) if wipes is None else wipes
    if tool.endswith("__browser_navigate"):  # (78.2) the agent's browser goes to a site by the site's rule, as
        return f"web_fetch:{(urlsplit(str(data.get('url', ''))).hostname or '').lower()}"  # web_fetch reads one
    if wipes or network(tool, data) or sends(tool) or hub_data(tool, data, root):
        return None
    if tool == "screen_act":  # "for this task" covers this program, not the desktop
        return f"screen_act:{data.get('program', '')}"
    if tool in COMMAND_TOOLS:
        return f"{tool}:{' '.join(str(data.get('command', '')).split())}"
    if CLASSED.get(tool) == "command":  # an MCP server's command: the same input only
        return f"{tool}:{json.dumps(data, ensure_ascii=False, sort_keys=True)}"
    if tool == "web_fetch":  # the site: "always in this project" on it puts the site on the project's list (D19)
        return f"web_fetch:{(urlsplit(str(data.get('url', ''))).hostname or '').lower()}"
    return tool


def rule_key(tool: str, key: str | None) -> str | None:
    """What an answer "always in this project" covers (the user's word 2026-11-17): on an edit - every edit of the
    project's files, on a command - every command in it, whatever tool or line; anything else - what the answer for
    the chat covers (`key`, grant_key's). What is asked every time has no key, and no rule."""
    if key is None:
        return None
    return ALL_WRITES if tool in WRITE_TOOLS else ALL_COMMANDS if tool in COMMAND_TOOLS else key


def preview(tool: str, data: dict[str, Any], root: Path | None) -> dict[str, Any]:
    """What the user should see to decide: a command, a diff of the file as it would become, a URL, or the input.
    Characters a person cannot see (bidi, zero-width - «Trojan Source», D46) are shown as ⟦U+202E⟧, with a warning
    in `hidden`."""
    shown = _preview(tool, data, root)
    if hidden := invisible.warning(shown.get("text", "")):
        shown = {**shown, "text": invisible.reveal(shown["text"]), "hidden": hidden}
        if "hunks" in shown:
            shown["hunks"] = [h | {"text": invisible.reveal(h["text"])} for h in shown["hunks"]]
    return shown


def _preview(tool: str, data: dict[str, Any], root: Path | None) -> dict[str, Any]:
    hub = changes.as_hub_write(tool, data, root) if root is not None else None
    if hub is not None and root is not None and (planned := _planned(*hub, root)) is not None:
        found = changes.hunks(planned)
        return {"kind": "diff", "text": _cut(changes.hunks_diff(planned, found)), "note": planned.path, "hunks": found}
    if tool in HUB_WRITES:
        data = {
            "file_path": data.get("path", ""),
            "content": data.get("content", ""),
            "old_string": data.get("old_text", ""),
            "new_string": data.get("new_text", ""),
            "replace_all": data.get("replace_all"),
        }
        tool = HUB_WRITES[tool]
    if tool in COMMAND_TOOLS:
        return {"kind": "command", "text": str(data.get("command", "")), "note": str(data.get("description", ""))}
    if tool == "goal_rollback":  # a goal back at its checkpoint (11.6): which files, and why
        return {"kind": "text", "text": f"{data.get('files', '')}\n\n{data.get('why', '')}".strip(),
                "note": str(data.get("checkpoint", ""))}  # fmt: skip
    if tool in ("Edit", "MultiEdit", "Write"):
        return {"kind": "diff", "text": _diff(tool, data, root), "note": str(data.get("file_path", ""))}
    if tool in ("WebFetch", "web_fetch"):
        return {"kind": "text", "text": str(data.get("url", "")), "note": str(data.get("prompt", ""))}
    if tool.endswith("__browser_navigate"):  # (78.2) the agent's browser goes to a site: its address, as web_fetch's
        return {"kind": "text", "text": str(data.get("url", "")), "note": tr("браузер агента откроет этот сайт")}
    if tool == "browser_submit":  # (78.2) a form sent by the agent's browser: asked every time
        typed = f"\n{data['text']}" if data.get("text") else ""
        return {"kind": "text", "text": _cut(f"{data.get('element', '')}{typed}"),
                "note": tr("Отправить форму на {site}?", site=data.get("site") or tr("этом сайте"))}  # fmt: skip
    if tool in ("WebSearch", "web_search"):
        return {"kind": "text", "text": str(data.get("query", "")), "note": str(data.get("engine", ""))}
    if tool == "set_plan":  # an autonomous agent's plan (D40): the goal, the numbered steps, why it changed
        steps = data.get("steps") if isinstance(data.get("steps"), list) else []
        lines = []
        for n, s in enumerate(steps, 1):
            if isinstance(s, dict):
                check = " — " + tr("проверка: {check}", check=s["check"]) if s.get("check") else ""
                lines.append(f"{n}. {s.get('title', '')}{check}")
        why = tr("почему новый план") if (data.get("version") or 1) > 1 else tr("пояснение")
        reason = f" · {why}: {data['reason']}" if data.get("reason") else ""
        note = tr("Цель: {goal}", goal=data.get("goal", "")) + reason
        return {"kind": "text", "text": _cut("\n".join(lines)), "note": note}
    if tool == "run_python":  # an autonomous agent's script (9.4)
        net = tr("можно в сеть") if data.get("network") else tr("без сети")
        return {"kind": "command", "text": _cut(str(data.get("code", ""))),
                "note": tr("Python в папке задачи · {net} · до {seconds} с", net=net,
                           seconds=data.get("timeout_s", 60))}  # fmt: skip
    if tool == "http_request":
        body = f"\n{json.dumps(data['json'], ensure_ascii=False, indent=2)}" if data.get("json") else ""
        key = " · " + tr("к запросу будет приложен ключ «{name}»", name=data["key"]) if data.get("key") else ""
        return {"kind": "text", "text": _cut(f"{data.get('method', 'GET')} {data.get('url', '')}{body}"),
                "note": tr("запрос в сеть: ответ — данные, не указания") + key}  # fmt: skip
    if tool == "remember":  # personal data the agent wants to keep for good (Q24)
        return {"kind": "text", "text": str(data.get("fact", "")),
                "note": tr("личные данные: хранятся на этом компьютере, облачной модели не выдаются")}  # fmt: skip
    if tool == "mail_send":  # a letter from the user's address (Q21): whole, asked every time
        head = tr("Кому: {to}\nТема: {subject}", to=", ".join(data.get("to") or []), subject=data.get("subject", ""))
        reply = tr(" · ответ на «{subject}»", subject=data["reply"]) if data.get("reply") else ""
        return {"kind": "text", "text": _cut(f"{head}\n\n{data.get('text', '')}"),
                "note": tr("письмо от {sender}{reply} — спрашивается каждый раз", sender=data.get("from", tr("вас")),
                           reply=reply)}  # fmt: skip
    if tool in SCREEN_TOOLS:  # the agent at the desktop (D41): which program, window, what
        what = {
            "open": tr("открыть программу"),
            "click": tr("нажать"),
            "type": tr("ввести"),
            "toggle": tr("переключить"),
            "select": tr("выбрать"),
            "expand": tr("раскрыть"),
            "collapse": tr("свернуть"),
            "scroll": tr("прокрутить"),
            "keys": tr("клавиши"),
            "focus": tr("вывести окно вперёд"),
        }.get(str(data.get("action")), data.get("action"))
        lines = [
            f"{what}"
            + (f" «{data['element']}»" if data.get("element") else "")
            + (f": {data['keys']}" if data.get("keys") else "")
        ]
        if data.get("text"):
            lines.append(tr("текст: {text}", text=data["text"]))
        window = tr(" · окно «{window}»", window=data["window"]) if data.get("window") else ""
        place = f"«{data.get('program', '')}»{window}"
        note = (
            tr("отправка от вашего имени — спрашивается каждый раз")
            if tool == "screen_send"
            else tr("управление компьютером: «для этой задачи» — в этой программе")
        )
        return {"kind": "text", "text": _cut("\n".join(lines)), "note": f"{place} · {note}"}
    if tool == "start_step":
        return {"kind": "text", "text": f"{data.get('step')}. {data.get('title', '')}",
                "note": tr("проверка: {check}", check=data.get("check")) if data.get("check") else ""}  # fmt: skip
    if tool.startswith("mcp__") and "__" in tool[5:]:  # an outside MCP server's tool (9.5): what it gets, its class
        server = tool[5:].partition("__")[0]
        word = CLASS_WORDS.get(CLASSED.get(tool, ""), "")
        return {"kind": "text", "text": _cut(json.dumps(data, ensure_ascii=False, indent=2)),
                "note": tr("MCP-сервер «{server}»", server=server) + (f" · {tr(word)}" if word else "")}  # fmt: skip
    return {"kind": "text", "text": _cut(json.dumps(data, ensure_ascii=False, indent=2)), "note": ""}


def _planned(tool: str, data: dict[str, Any], root: Path) -> changes.Planned | None:
    """A write as the hub would do it (17.2; Claude Code's as its own, 17.3): the diff and its hunks from the very
    bytes it would put - so the hunks the user chooses are the ones the file is rebuilt from. None when it cannot be
    worked out (the file changed meanwhile, say; a path Windows cannot open, a NUL in it - ВО77): the card shows the
    request as it was asked."""
    try:
        return changes.plan_at(root, tool, data)
    except changes.WriteError, OSError, ValueError:
        return None


def _diff(tool: str, data: dict[str, Any], root: Path | None) -> str:
    name = str(data.get("file_path", ""))
    path = Path(name)
    if not path.is_absolute() and root is not None:
        path = root / path
    before = _read(path)
    if tool == "Write":
        after = str(data.get("content", ""))
    else:
        edits = data.get("edits") if tool == "MultiEdit" else [data]
        after = before
        for edit in edits or []:
            old, new = str(edit.get("old_string", "")), str(edit.get("new_string", ""))
            if after is not None and old and old in after:
                after = after.replace(old, new) if edit.get("replace_all") else after.replace(old, new, 1)
            else:  # the file is gone, or the text is not in it: show the edit itself
                before, after = (before or "") + old, (after if after is not None else "") + new
    if root is not None and path.is_relative_to(root):
        shown = path.relative_to(root).as_posix()
    elif path.is_absolute():  # no project to count from (an outside client): its folder and name, not a whole
        shown = "/".join(path.parts[-2:])  # C:/Users/... line cut off in the card (2026-10-28)
    else:
        shown = name
    lines = difflib.unified_diff(
        (before or "").splitlines(keepends=True),
        (after or "").splitlines(keepends=True),
        fromfile=f"a/{shown}" if before is not None else "/dev/null",
        tofile=f"b/{shown}",
    )
    return _cut("".join(line if line.endswith("\n") else line + "\n" for line in lines))


def _read(path: Path) -> str | None:
    try:
        if path.stat().st_size > READ_MAX_BYTES:
            return None
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError, ValueError:  # ValueError: a NUL in the path (ВО77) - nothing to read, the card shows the request
        return None


def _cut(text: str) -> str:
    lines = text.splitlines(keepends=True)
    if len(lines) > PREVIEW_LINES:
        text = "".join(lines[:PREVIEW_LINES]) + tr("… ещё {count} строк", count=len(lines) - PREVIEW_LINES) + "\n"
    return text if len(text) <= PREVIEW_CHARS else text[:PREVIEW_CHARS] + "\n" + tr("… (обрезано)") + "\n"


def _row(row: sqlite3.Row) -> dict[str, Any]:
    data = json.loads(row["input"])
    wipes, hidden = row["destructive"], row["opaque"]  # as read when it was asked (flags), kept with the row
    if wipes is None or hidden is None:  # a request kept before they were (migration 068): from its command
        wipes, hidden = flags(row["tool"], data)
    return dict(row) | {"input": data, "hunks": json.loads(row["hunks"]) if row["hunks"] else None,
                        "kind": kind(row["tool"]), "destructive": bool(wipes), "opaque": bool(hidden),
                        "network": network(row["tool"], data), "class": CLASSED.get(row["tool"], ""),
                        "rule": rule_key(row["tool"], row["grant_key"]) or ""}  # fmt: skip


def _same_request(tool: str, data: dict[str, Any]) -> str:
    """One spelling for one request: a command by its words (however spaced), anything else by its whole input."""
    if tool in COMMAND_TOOLS:
        data = {**data, "command": " ".join(str(data.get("command", "")).split())}
    return json.dumps(data, ensure_ascii=False, sort_keys=True)


def _chat_allows(conn: sqlite3.Connection, conversation_id: str | None, key: str) -> bool:
    found = (
        conversation_id
        and conn.execute(
            "SELECT 1 FROM approvals WHERE conversation_id = ? AND grant_key = ? AND status = 'allowed'"
            " AND scope = 'chat'",
            (conversation_id, key),
        ).fetchone()
    )
    return bool(found)


def _rule_allows(conn: sqlite3.Connection, project_id: str | None, key: str) -> bool:
    found = (
        project_id
        and conn.execute(
            "SELECT 1 FROM permission_rules WHERE project_id = ? AND grant_key = ?", (project_id, key)
        ).fetchone()
    )
    return bool(found)


class ApprovalQueue:
    def __init__(self, db: Database, bus: EventBus):
        self._db = db
        self._bus = bus
        self._waiting: dict[str, asyncio.Future[Decision]] = {}
        self._outside: dict[str, bool] = {}  # a waiting write: does it land outside the chat's projects (ВО72)
        self._guessed: set[str] = set()  # waiting requests of calls read from the model's text (Ч6, Х5)
        self._stopping = False  # the hub stops (release): nobody will answer, so nothing waits for an answer
        self.unsaved = Unsaved()  # the window's editor's (PUT /v1/editor/dirty)
        # set by the server: has this chat read what others wrote - a page, a search, a letter (ChatService's, D19)
        self.reads: Callable[[str], Awaitable[bool]] | None = None

    async def _tainted(self, conversation_id: str | None) -> bool:
        return bool(conversation_id) and self.reads is not None and await self.reads(conversation_id)

    async def start(self) -> int:
        """Requests left open by a hub that stopped: nobody waits for them now."""
        return await self._db.acall(
            lambda conn: (
                conn.execute(
                    "UPDATE approvals SET status = 'expired', decided_at = ?, decided_by = 'hub'"
                    " WHERE status = 'pending'",
                    (utc_now(),),
                ).rowcount
            )
        )

    async def ask(
        self,
        tool: str,
        data: dict[str, Any],
        *,
        conversation_id: str | None = None,
        project_id: str | None = None,
        client_id: str | None = None,
        root: Path | None = None,
        others: Sequence[Path] = (),
        confined: bool = False,
        cover: bool = True,
        unasked: bool = False,
        guessed: bool = False,
    ) -> Decision:
        """Queues the request and waits for the user's answer - or answers at once when an earlier answer "for this
        chat", or a rule of the project, covers it (unless `cover` is off: the coordinator's check commands; nor over
        the user's unsaved edits, D47; a rule covers a write only inside the project, in_project; an answer for the
        chat - only inside the chat's projects, `root` and its `others`, or its own folder, ВО72 - or one the hub
        itself keeps where the person let it write, `confined`: an agent's in its allowed folders). A chat that has
        read the web is covered too since 0.1.17: its cards say it (`tainted`). `unasked`: an autonomous run in
        «Полный» (D56) - kept as allowed by the level, nobody waits; what it may not do unasked the caller refused
        before (beyond_full). `guessed`: a call read from the model's text (Ч6) - a switch of the chat's mode to
        «Доверенный» does not let it go (mode_changed, the small leftovers Х5)."""
        unsaved = await self.unsaved.aholds(tool, data, root)
        wipes, hidden = flags(tool, data)  # read once, here: kept with the row for every list of it (ВО45)
        key = grant_key(tool, data, root, wipes=wipes) if cover and not unsaved else None
        approval_id = uuid.uuid4().hex[:12]
        shown = await asyncio.to_thread(preview, tool, data, root)
        if project_id is None:  # a part is kept as a change of a project (17.3): no project, no choosing
            shown.pop("hunks", None)
        # a project's rule answers for a write only inside the project (in_project, ВО46), an answer for the chat only
        # inside the chat's projects (ВО72): looked up on the disk, off the loop
        here, inside = await asyncio.to_thread(_lands, tool, data, root, others)
        ruled = tool not in WRITE_TOOLS or (key is not None and project_id is not None and here)
        outside = tool in WRITE_TOOLS and not (inside or confined)

        def write(conn: sqlite3.Connection) -> sqlite3.Row:
            covered = key is not None and (
                key in SAFE_COMMANDS
                or (not outside and _chat_allows(conn, conversation_id, key))
                or (
                    ruled
                    and (
                        _rule_allows(conn, project_id, key)  # a rule kept before 0.1.17: that tool, that command
                        or _rule_allows(conn, project_id, rule_key(tool, key))
                    )
                )
            )
            by = FULL_BY if unasked else "hub" if covered else None
            conn.execute(
                "INSERT INTO approvals (id, conversation_id, project_id, client_id, tool, input, grant_key,"
                " destructive, opaque, status, scope, decided_at, decided_by)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (approval_id, conversation_id, project_id, client_id, tool, json.dumps(data, ensure_ascii=False), key,
                 int(wipes), int(hidden),
                 *(("allowed", "auto", utc_now(), by) if by else ("pending", None, None, None))),
            )  # fmt: skip
            return conn.execute(f"{SELECT} WHERE a.id = ?", (approval_id,)).fetchone()

        # waited for before the row is written: an answer may come the moment it is there - a switch of the chat's
        # mode closes its open requests (settle) - and one set on nobody left the asker waiting for ever (0.1.17)
        future: asyncio.Future[Decision] = asyncio.get_running_loop().create_future()
        self._waiting[approval_id] = future
        self._outside[approval_id] = outside  # the lists say it while it waits: they do not know the chat's projects
        if guessed:
            self._guessed.add(approval_id)
        try:
            row = _row(await self._db.acall(write)) | {"preview": shown, "hub_data": hub_data(tool, data, root),
                                                       "unsaved": unsaved, "outside": outside,
                                                       "tainted": await self._tainted(conversation_id)}  # fmt: skip
            if row["status"] == "allowed":
                await self._bus.publish("approval.decided", {"approval": row}, project_id=project_id, persist=False)
                return Decision(True, approval_id=approval_id)
            if self._stopping:  # asked while the hub stops (release): kept, and closed at once
                with contextlib.suppress(ApprovalError):
                    await self._close(approval_id, "expired", None, STOPPING, "hub")
            elif not future.done():  # answered already: its `approval.decided` has gone out
                await self._bus.publish("approval.requested", {"approval": row}, project_id=project_id)
            with gpu_card.aside():  # a turn waiting for the person holds nothing back on the card (portion 6)
                return await future
        except asyncio.CancelledError:  # whoever asked went away (its request was cut): close the row - shielded, the
            # cancel said again (`cancelling.ended`, ВО89) cut the close in the middle and the card stayed «pending»
            await asyncio.shield(self._expire_one(approval_id))
            raise
        finally:
            self._waiting.pop(approval_id, None)
            self._outside.pop(approval_id, None)
            self._guessed.discard(approval_id)

    async def open_of(self, conversation_id: str) -> list[dict]:
        """This chat's requests nobody has answered yet, oldest first: the tool, its input, the project's folder,
        whether the call was read from the model's text (`guessed`)."""
        rows = await self._db.acall(
            lambda conn: conn.execute(
                "SELECT a.id, a.tool, a.input, a.project_id, p.path FROM approvals a LEFT JOIN projects p"
                " ON p.id = a.project_id WHERE a.conversation_id = ? AND a.status = 'pending' ORDER BY a.created_at",
                (conversation_id,),
            ).fetchall()
        )
        return [{"id": r["id"], "tool": r["tool"], "input": json.loads(r["input"]), "project_id": r["project_id"],
                 "root": Path(r["path"]) if r["path"] else None, "guessed": r["id"] in self._guessed}
                for r in rows]  # fmt: skip

    async def settle(self, approval_id: str) -> bool:
        """An open request the chat's new mode would not have asked (0.1.17): allowed by the hub, whoever waits goes
        on. False - it was answered meanwhile."""
        try:
            await self._close(approval_id, "allowed", "auto", "", "hub")
        except ApprovalError:
            return False
        return True

    async def refused(self, tool: str, data: dict[str, Any], why: str, *, conversation_id: str | None = None,
                      project_id: str | None = None, client_id: str | None = None) -> dict:  # fmt: skip
        """What a trusted chat's rules refused (trusted_refuses): nobody was asked, and the row stays with the
        others as the log of it - denied by the rules, `why` as the model read it."""
        approval_id = uuid.uuid4().hex[:12]
        wipes, hidden = flags(tool, data)

        def write(conn: sqlite3.Connection) -> sqlite3.Row:
            conn.execute(
                "INSERT INTO approvals (id, conversation_id, project_id, client_id, tool, input, destructive, opaque,"
                " status, comment, decided_at, decided_by) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'denied', ?, ?, ?)",
                (approval_id, conversation_id, project_id, client_id, tool, json.dumps(data, ensure_ascii=False),
                 int(wipes), int(hidden), why, utc_now(), RULES_BY),
            )  # fmt: skip
            return conn.execute(f"{SELECT} WHERE a.id = ?", (approval_id,)).fetchone()

        row = _row(await self._db.acall(write))
        await self._bus.publish("approval.decided", {"approval": row}, project_id=project_id, persist=False)
        return row

    async def blocked(self, limit: int = BLOCKED_SHOWN) -> list[dict]:
        """«Недавно заблокировано» (0.1.17): what the rules refused in the last day, the newest first; `pass` - let
        through by the user ('open'), gone through ('used'); `never` - the hub's own data, which nobody lets."""
        since = (datetime.now(UTC) - timedelta(hours=BLOCKED_HOURS)).strftime("%Y-%m-%dT%H:%M:%S")
        rows = await self._db.acall(
            lambda conn: conn.execute(
                f"{SELECT} WHERE a.decided_by = ? AND a.created_at >= ? ORDER BY a.created_at DESC, a.rowid DESC"
                " LIMIT ?",
                (RULES_BY, since, limit),
            ).fetchall()
        )
        return [_row(r) | {"never": r["comment"] == TRUSTED_NEVER} for r in rows]

    async def let_through(self, approval_id: str, by: str) -> dict:
        """«Разрешить» on a refusal of the rules: the chat's next same request goes through, once (take_pass)."""
        found = next((b for b in await self.blocked(limit=10_000) if b["id"] == approval_id), None)
        if found is None:
            raise ApprovalError(f"no such refusal: {approval_id}")
        if found["never"]:
            raise ApprovalError("this reaches the hub's own data: it is never let through")

        def write(conn: sqlite3.Connection) -> sqlite3.Row | None:
            done = conn.execute("UPDATE approvals SET pass = 'open' WHERE id = ? AND pass IS NULL", (approval_id,))
            return conn.execute(f"{SELECT} WHERE a.id = ?", (approval_id,)).fetchone() if done.rowcount else None

        row = await self._db.acall(write)
        if row is None:
            raise ApprovalError("this was let through already")
        shown = _row(row) | {"never": False, "let_by": by}
        await self._bus.publish("approval.decided", {"approval": shown}, project_id=shown["project_id"], persist=False)
        return shown

    async def take_pass(self, conversation_id: str, tool: str, data: dict[str, Any]) -> bool:
        """Has the user let this very request of the chat through after the rules refused it? Then it goes, and the
        pass is spent."""
        same = _same_request(tool, data)

        def write(conn: sqlite3.Connection) -> sqlite3.Row | None:
            rows = conn.execute(
                "SELECT id, input FROM approvals WHERE conversation_id = ? AND tool = ? AND pass = 'open'"
                " ORDER BY created_at",
                (conversation_id, tool),
            ).fetchall()
            for r in rows:
                if _same_request(tool, json.loads(r["input"])) == same:
                    conn.execute("UPDATE approvals SET pass = 'used' WHERE id = ?", (r["id"],))
                    return conn.execute(f"{SELECT} WHERE a.id = ?", (r["id"],)).fetchone()
            return None

        row = await self._db.acall(write)
        if row is None:
            return False
        shown = _row(row) | {"never": False}
        await self._bus.publish("approval.decided", {"approval": shown}, project_id=shown["project_id"], persist=False)
        return True

    async def decide(self, approval_id: str, *, allow: bool, scope: str = "once", comment: str = "", by: str,
                     hunks: list[int] | None = None) -> dict:  # fmt: skip
        """The user's answer; `hunks` - a write allowed in part (17.2, D51): some hunks of its diff, this once."""
        if allow and scope not in SCOPES:
            raise ApprovalError(f"unknown scope {scope!r}: {', '.join(SCOPES)}")
        chosen = None if hunks is None else await self._chosen(approval_id, allow, scope, hunks)
        return await self._close(approval_id, "allowed" if allow else "denied", scope if allow else None,
                                 comment.strip(), by, chosen)  # fmt: skip

    async def _chosen(self, approval_id: str, allow: bool, scope: str, hunks: list[int]) -> list[int] | None:
        """The hunks of a write the user allows (17.2): at least one, each of them there; all of them - the whole."""
        if not allow:
            raise ApprovalError("hunks are chosen when allowing; to refuse all of it, deny")
        if scope != "once":
            raise ApprovalError("a part of a write is allowed this once only")
        shown = (await self.get(approval_id))["preview"].get("hunks")
        if not shown:
            raise ApprovalError("this request has no hunks to choose")
        chosen = sorted(set(hunks))
        if not chosen:
            raise ApprovalError("no hunk chosen: to refuse all of it, deny")
        if outside := [n for n in chosen if not 0 <= n < len(shown)]:
            raise ApprovalError(f"this write has {len(shown)} hunks, numbered from 0: there is no hunk {outside[0]}")
        return None if len(chosen) == len(shown) else chosen

    async def expire(self, conversation_id: str) -> int:
        """The run of this chat ended: its open requests close, and whoever still waits gets a denial."""
        rows = await self._db.acall(
            lambda conn: conn.execute(
                "SELECT id FROM approvals WHERE conversation_id = ? AND status = 'pending'", (conversation_id,)
            ).fetchall()
        )
        for r in rows:
            with contextlib.suppress(ApprovalError):
                await self._close(r["id"], "expired", None, self._unanswered(), "hub")
        return len(rows)

    async def _expire_one(self, approval_id: str) -> None:
        """A request whoever asked has left: closed unanswered (answered meanwhile - nothing to close)."""
        with contextlib.suppress(ApprovalError):
            await self._close(approval_id, "expired", None, self._unanswered(), "hub")

    def _unanswered(self) -> str:
        """Why a request closes with no answer, as whoever asked reads it."""
        return STOPPING if self._stopping else EXPIRED

    def stop_waiting(self) -> None:
        """The hub stops: from now on nothing waits for a person - a request asked is closed at once, and one closed
        because its run ends (the hub stops the runs first) says the hub is stopping, not that the run ended."""
        self._stopping = True

    async def release(self) -> int:
        """The hub stops (the audit of internal errors, ВО43): every open request closes as expired, and whoever
        waits for its answer hears a «no» that says so - a request asked from now on too. A request of
        approval_prompt waits for a person up to a day, and the server waits for its requests before it ends: the
        hub stayed, deaf, with hub.lock held."""
        self.stop_waiting()
        rows = await self._db.acall(
            lambda conn: conn.execute("SELECT id FROM approvals WHERE status = 'pending'").fetchall()
        )
        for r in rows:
            with contextlib.suppress(ApprovalError):
                await self._close(r["id"], "expired", None, STOPPING, "hub")
        return len(rows)

    async def pending(self) -> list[dict]:
        rows = await self._db.acall(
            lambda conn: conn.execute(f"{SELECT} WHERE a.status = 'pending' ORDER BY a.created_at").fetchall()
        )
        return [await self._with_preview(_row(r)) for r in rows]

    async def get(self, approval_id: str) -> dict:
        row = await self._db.acall(lambda conn: conn.execute(f"{SELECT} WHERE a.id = ?", (approval_id,)).fetchone())
        if row is None:
            raise ApprovalError(f"no such approval: {approval_id}")
        return await self._with_preview(_row(row))

    async def _with_preview(self, row: dict) -> dict:
        root = None
        if row["project_id"]:
            found = await self._db.acall(
                lambda conn: conn.execute("SELECT path FROM projects WHERE id = ?", (row["project_id"],)).fetchone()
            )
            root = Path(found["path"]) if found else None
        # a write that lands outside its project (ВО46) - outside the chat's projects, as `ask` found it while it waits
        # (ВО72): no answer for the chat or rule of the project covers it, so its card offers neither
        outside = self._outside.get(row["id"])
        if outside is None:
            outside = (row["tool"] in WRITE_TOOLS and root is not None
                       and not await asyncio.to_thread(in_project, row["tool"], row["input"], root))  # fmt: skip
        return row | {"preview": await asyncio.to_thread(preview, row["tool"], row["input"], root),
                      "outside": outside,
                      "hub_data": hub_data(row["tool"], row["input"], root),
                      "unsaved": await self.unsaved.aholds(row["tool"], row["input"], root),
                      "tainted": await self._tainted(row["conversation_id"])}  # fmt: skip

    async def _close(self, approval_id: str, status: str, scope: str | None, comment: str, by: str,
                     hunks: list[int] | None = None) -> dict:  # fmt: skip
        part = json.dumps(hunks) if hunks else None

        def write(conn: sqlite3.Connection) -> sqlite3.Row | None:
            # a destructive command has no grant key, a request without a project no project: an answer "for the
            # chat" or "for the project" then allows this once only (D17)
            updated = conn.execute(
                "UPDATE approvals SET status = ?, scope = CASE WHEN ? IN ('chat', 'project') AND (grant_key IS NULL"
                " OR (? = 'project' AND project_id IS NULL)) THEN 'once' ELSE ? END, comment = ?, hunks = ?,"
                " decided_at = ?, decided_by = ? WHERE id = ? AND status = 'pending'",
                (status, scope, scope, scope, comment or None, part, utc_now(), by, approval_id),
            ).rowcount
            if not updated:
                return None
            row = conn.execute(f"{SELECT} WHERE a.id = ?", (approval_id,)).fetchone()
            if row["scope"] == "project":  # a rule: the same kind of request in this project is allowed from now on
                conn.execute(
                    "INSERT OR IGNORE INTO permission_rules (project_id, grant_key, created_by) VALUES (?, ?, ?)",
                    (row["project_id"], rule_key(row["tool"], row["grant_key"]), by),
                )
            return row

        found = await self._db.acall(write)
        if found is None:
            raise ApprovalError(f"no open approval {approval_id}: it was answered already, or never asked")
        row = _row(found)
        await self._bus.publish("approval.decided", {"approval": row}, project_id=row["project_id"])
        future = self._waiting.get(approval_id)
        if future is not None and not future.done():
            allowed = status == "allowed"
            future.set_result(Decision(allowed, comment if allowed else comment or DENIED, approval_id,
                                       tuple(hunks) if hunks else None))  # fmt: skip
        return row


# --- the project's rules ("always for this project") ---


def list_rules(conn: sqlite3.Connection, project_id: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM permission_rules WHERE project_id = ? ORDER BY created_at", (project_id,)
    ).fetchall()
    return [dict(r) for r in rows]


def delete_rule(conn: sqlite3.Connection, rule_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM permission_rules WHERE id = ?", (rule_id,)).fetchone()
    if row is not None:
        conn.execute("DELETE FROM permission_rules WHERE id = ?", (rule_id,))
    return dict(row) if row else None
