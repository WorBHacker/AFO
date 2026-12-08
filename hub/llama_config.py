"""llama-swap's config.yaml as the window edits it (stage 8.5, D39, Q25): a local model's launch settings - context,
layers on the GPU, KV cache type, flash attention, parallel slots, and `ttl` (unload after idle seconds).

The hub changes only those, in the text itself, and leaves every other line - comments, macros, other models - as
it was. Each write is preceded by a copy beside the file (config.yaml.bak-<date-time>, the last ten kept); llama-swap
reloads the file by itself (--watch-config), and the write counts only when llama-swap lists every model again -
otherwise the copy comes back. Models served by Strata are only shown: their profiles are Strata's to write; their
`ttl` is llama-swap's and can be set. One writer at a time in the hub (`writing`, 34.4): an install, the tuning and
the window each read the file, change it and write it under one lock - else the second writes over the first.
"""

from __future__ import annotations

import asyncio
import contextlib
import glob
import hashlib
import itertools
import logging
import os
import re
import shutil
import subprocess
import time
import weakref
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from common.efforts import own_efforts
from common.gguf import read_header
from common.i18n import N_, tr
from common.paths import PROJECT_ROOT, engines_home

from . import engines, runtimes

log = logging.getLogger("hub.llama_config")
CONFIG_ENV = "LOCALCHAT_LLAMA_SWAP_CONFIG"
CONFIG_SETTING = "llama_swap.config"  # the file chosen in the window (the settings table)
DEFAULT_CONFIG = PROJECT_ROOT.parent / "llama-swap" / "config.yaml"
configured: Path | None = None  # the chosen file, as the hub read it from its settings
FOUND_SETTING = "llama_swap.found_config"  # the running llama-swap's config, kept (hub/autostart.py)
found: Path | None = None
KEEP_BACKUPS = 10
# a write's os.replace refused while another program reads the file (Windows): tried again after these, ~3 s in all
REPLACE_WAITS_S = (0.05, 0.1, 0.2, 0.4, 0.8, 1.6)
# (problem 192) a read refused in the moment another write's os.replace puts its text in place (Windows): that moment
# is short - tried again after these, ~0.4 s in all (a reader on the hub's loop is not held longer)
READ_WAITS_S = (0.01, 0.03, 0.1, 0.25)
RELOAD_S = 15.0  # llama-swap rereads the file within a second or two (--watch-config)
# llama-swap --watch-config looks at the file every 2 s (the real one, 2026-12-01: a change was seen 0.4-1.4 s after
# the write): a write that nothing in its list tells from the file before it counts as read after this long (ВО18)
WATCH_S = 3.0
NOT_ANSWERING = N_("llama-swap не отвечает")  # what reloaded() says, in the language: compared as tr(NOT_ANSWERING)

# the launch settings: the flags that carry each (the first is written when the flag is new)
FLAGS = {
    "context": ("-c", "--ctx-size"),
    "gpu_layers": ("-ngl", "--n-gpu-layers", "--gpu-layers"),
    "fit": ("--fit",),
    "flash_attn": ("-fa", "--flash-attn"),
    "cache_k": ("-ctk", "--cache-type-k"),
    "cache_v": ("-ctv", "--cache-type-v"),
    "parallel": ("-np", "--parallel"),
    "batch": ("-b", "--batch-size"),  # these four: what the tuning by measurement sets (15.2)
    "ubatch": ("-ub", "--ubatch-size"),
    "threads": ("-t", "--threads"),
    "n_cpu_moe": ("-ncmoe", "--n-cpu-moe"),
    # a Mixture-of-Experts model's experts (44.1): all in RAM - a flag without a value - and their cache on the card
    "cpu_moe": ("-cmoe", "--cpu-moe"),
    "moe_cache_mib": ("--moe-cache-mib",),
    "mmproj": ("--mmproj",),
    "model": ("-m", "--model"),
    # guessing ahead (speculative decoding, 42.1): their names change between llama.cpp's builds - b11899 took away
    # --draft-max - so each is written as the build in the config spells it (server_flags); the old names are read
    "spec_type": ("--spec-type",),
    "draft_model": ("-md", "--spec-draft-model", "--model-draft"),
    "draft_gpu_layers": ("-ngld", "--spec-draft-ngl", "--gpu-layers-draft", "--n-gpu-layers-draft"),
    "draft_max": ("--spec-draft-n-max", "--draft-max", "--draft", "--draft-n"),
    "draft_min": ("--spec-draft-n-min", "--draft-min", "--draft-n-min"),
    "draft_cache_k": ("-ctkd", "--spec-draft-type-k", "--cache-type-k-draft"),
    "draft_cache_v": ("-ctvd", "--spec-draft-type-v", "--cache-type-v-draft"),
}
DRAFT = ("draft_model", "draft_gpu_layers", "draft_max", "draft_min", "draft_cache_k", "draft_cache_v")
SPEC = ("spec_type", *DRAFT)
SPEC_CHANGES = ("spec_type", "draft_model", "draft_gpu_layers", "draft_max", "draft_cache_type")
_SPEC_FAMILY = re.compile(r"^--(?:spec-|draft)")  # a flag of guessing ahead the hub does not set itself
HELP_TIMEOUT_S = 30.0
COUNTS = {"batch": (32, 65536), "ubatch": (32, 65536), "threads": (1, 512), "n_cpu_moe": (1, 999)}  # 0: llama.cpp's
MOE = ("cpu_moe", "n_cpu_moe", "moe_cache_mib")
SWITCHES = ("cpu_moe",)  # flags without a value
MOE_CACHE_MAX_MIB = 1 << 20
CACHE_TYPES = ("f16", "bf16", "q8_0", "q5_1", "q5_0", "q4_1", "q4_0")
SD_ENGINE = runtimes.SD  # a picture model's sd-server (D55, 29.3)
# how llama-swap splits a command into the program's words: by the rules of the system it runs on (the audit of
# internal errors, ВО84; the real one, v267 on Windows, 2026-12-01) - see `_scan`
WINDOWS = os.name == "nt"
_MODEL_KEY = re.compile(r'^  (?:"([^"]+)"|\'([^\']+)\'|([^\s:#][^:]*)):\s*(?:#.*)?$')


class ConfigError(ValueError):
    """The config cannot be read or changed as asked; the message says why, in words for the window."""


_writers: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock] = weakref.WeakKeyDictionary()


def writing() -> asyncio.Lock:
    """The lock a change of the config is made under (34.4): the file read, changed, written, and llama-swap's reading
    it again (or the copy back). One for the hub's loop - tests run several loops."""
    loop = asyncio.get_running_loop()
    lock = _writers.get(loop)
    if lock is None:
        lock = _writers[loop] = asyncio.Lock()
    return lock


def config_path() -> Path:
    """llama-swap's config: LOCALCHAT_LLAMA_SWAP_CONFIG; the file chosen in the window's settings (10.3); the one
    beside LocalChat's folder on the computer it was built on; the running llama-swap's, found and kept
    (hub/autostart.py); else the one the first-run wizard writes (10.2)."""
    if os.environ.get(CONFIG_ENV):
        return Path(os.environ[CONFIG_ENV])
    if configured is not None:
        return configured
    if DEFAULT_CONFIG.is_file():
        return DEFAULT_CONFIG
    return found if found is not None else engines_home() / "llama-swap" / "config.yaml"


def config_source() -> str:
    """Where config_path() comes from: env | chosen | found | default."""
    if os.environ.get(CONFIG_ENV):
        return "env"
    if configured is not None:
        return "chosen"
    return "found" if found is not None and not DEFAULT_CONFIG.is_file() else "default"


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def _section(lines: list[str], name: str) -> tuple[int, int] | None:
    """The lines of a top-level section (`models:`): from after its key to the next top-level key."""
    start = next((i for i, line in enumerate(lines) if re.match(rf"^{name}:\s*(#.*)?$", line)), None)
    if start is None:
        return None
    end = next((i for i in range(start + 1, len(lines)) if lines[i] and not lines[i][0].isspace()
                and not lines[i].startswith("#")), len(lines))  # fmt: skip
    return start + 1, end


def model_blocks(text: str) -> dict[str, tuple[int, int]]:
    """Each model's lines in the `models:` section: id -> (first line, end)."""
    lines = text.splitlines()
    section = _section(lines, "models")
    if section is None:
        raise ConfigError(tr("в config.yaml нет раздела models"))
    found: list[tuple[str, int]] = []
    for i in range(*section):
        match = _MODEL_KEY.match(lines[i])
        if match:
            found.append((next(g for g in match.groups() if g).strip(), i))
    out = {}
    for n, (model_id, start) in enumerate(found):
        end = found[n + 1][1] if n + 1 < len(found) else section[1]
        while end > start + 1 and not lines[end - 1].strip():
            end -= 1
        out[model_id] = (start, end)
    return out


def _scalar(value: str) -> str:
    """A value without its quotes, as YAML gives it to llama-swap: inside single quotes `''` is one `'` (ВО22:
    engines.single_quoted writes a path with an apostrophe so - left doubled, the program it names is not there)."""
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] == "'":
        return value[1:-1].replace("''", "'")
    return _unquote(value)


def macros(text: str) -> dict[str, str]:
    lines = text.splitlines()
    section = _section(lines, "macros")
    out = {}
    for i in range(*(section or (0, 0))):
        match = re.match(r"^\s+([\w-]+):\s*(.+?)\s*$", lines[i])
        if match:  # a comment after the value is not part of it
            out[match.group(1)] = _scalar(re.sub(r"\s+#.*$", "", match.group(2)))
    return out


def set_macro(text: str, name: str, value: str) -> str:
    """The config with one macro's value replaced (its comment kept); every other line as it was."""
    lines = text.splitlines()
    section = _section(lines, "macros")
    for i in range(*(section or (0, 0))):
        match = re.match(rf"^(\s+{re.escape(name)}:\s*)(\S.*?)(\s+#.*)?$", lines[i])
        if match:
            lines[i] = match.group(1) + value + (match.group(3) or "")
            return "\n".join(lines) + ("\n" if text.endswith("\n") else "")
    raise ConfigError(tr("в config.yaml нет макроса {name}", name=name))


def with_macro(text: str, name: str, value: str) -> str:
    """The config with a macro set: replaced where it is, else added at the end of `macros:` (the section made before
    `models:` when there is none); every other line as it was."""
    if name in macros(text):
        return set_macro(text, name, value)
    lines = text.splitlines()
    section = _section(lines, "macros")
    if section is None:
        at = next((i for i, line in enumerate(lines) if re.match(r"^models:\s*(#.*)?$", line)), None)
        if at is None:
            raise ConfigError(tr("в config.yaml нет раздела models"))
        lines[at:at] = ["macros:", f"  {name}: {value}", ""]
    else:
        at = section[1]
        while at > section[0] and not lines[at - 1].strip():
            at -= 1
        lines.insert(at, f"  {name}: {value}")
    return "\n".join(lines) + ("\n" if text.endswith("\n") else "")


def _cmd_lines(lines: list[str], start: int, end: int) -> tuple[int, int]:
    """The `cmd: |` block scalar of a model: its lines (the first after `cmd:` to the end of the indent)."""
    head = next((i for i in range(start, end) if re.match(r"^\s+cmd:\s*[|>]", lines[i])), None)
    if head is None:
        raise ConfigError(tr("у модели нет команды запуска (cmd: |)"))
    indent = len(lines[head]) - len(lines[head].lstrip()) + 1
    last = head + 1
    while last < end and (not lines[last].strip() or len(lines[last]) - len(lines[last].lstrip()) >= indent):
        last += 1
    while last > head + 1 and not lines[last - 1].strip():
        last -= 1
    return head + 1, last


def _command(lines: list[str], start: int, end: int) -> tuple[str, bool]:
    """A model's command and whether it is the `cmd: |` block the window edits - on one line, as llama-swap runs it
    (_Cmd, ВО19: without the comment lines and the `\\` at a line's end); a one-line `cmd: ...` (llama-swap takes it
    too) is read, not edited (2026-10-28: such a block made the whole list of launch settings fail)."""
    try:
        first, last = _cmd_lines(lines, start, end)
    except ConfigError:
        head = next((i for i in range(start, end) if re.match(r"^\s+cmd:\s*\S", lines[i])), None)
        if head is None:
            raise
        return _unquote(lines[head].split("cmd:", 1)[1].strip()), False
    return _Cmd(lines, first, last).said(), True


def _flag(tokens: list[str], names: tuple[str, ...]) -> int | None:
    """Where a flag is among a command's words, under any of its names: the last time it is given - the one
    llama.cpp takes (ВО19)."""
    return next((i for i in range(len(tokens) - 1, -1, -1) if tokens[i] in names), None)


def _scan(text: str, start: int = 0, end: int | None = None, *,
          windows: bool = WINDOWS) -> list[tuple[int, int, str]]:  # fmt: skip
    """The words of a command (_scanned)."""
    return _scanned(text, start, end, windows=windows)[0]


def _scanned(text: str, start: int = 0, end: int | None = None, *,
             windows: bool = WINDOWS) -> tuple[list[tuple[int, int, str]], bool]:  # fmt: skip
    """The words of a command (of `text[start:end]`) as llama-swap splits it for the program: each - where it begins
    and ends in the text, and what the program gets of it. On Windows by the system's own rules (CommandLineToArgvW;
    the audit of internal errors, ВО84): a double quote opens or closes a quoted part anywhere in a word
    (`--alias="a b"` is one word, `a b` in it); a backslash counts only before a quote - 2n of them are n and the quote
    opens or closes, 2n+1 are n and a quote of the word (ВО20: `"{\\"a\\":false}"` reaches the program as
    `{"a":false}`); `""` inside quotes is a quote of the word, and the quoted part ends there; a single quote is a
    letter like any other - `'F:/a b.gguf'` is two words, the quotes in them. Elsewhere (macOS) as a POSIX shell, as
    Python's shlex: single quotes quote, in double quotes a backslash takes a `"` or a `\\` after it, outside quotes any
    character. A quote left open runs to the end - the second of the answer: whether one was."""
    end = len(text) if end is None else end
    blank = " \t" if windows else " \t\r\n"
    out: list[tuple[int, int, str]] = []
    at, quote = start, ""
    while at < end:
        if text[at] in blank:
            at += 1
            continue
        begin, got, quote = at, [], ""
        while at < end and (quote or text[at] not in blank):
            char = text[at]
            if windows and char == "\\":
                after = at
                while after < end and text[after] == "\\":
                    after += 1
                count = after - at
                if after < end and text[after] == '"':
                    got.append("\\" * (count // 2) + ('"' if count % 2 else ""))
                    at = after + count % 2  # an even count: the quote opens or closes, next
                else:
                    got.append("\\" * count)
                    at = after
            elif windows and char == '"':
                if quote and text[at + 1 : at + 2] == '"':
                    got.append('"')
                    quote, at = "", at + 2
                else:
                    quote, at = "" if quote else '"', at + 1
            elif windows:
                got.append(char)
                at += 1
            elif quote == "'":
                quote, at = ("" if char == "'" else quote), at + 1
                got.append("" if char == "'" else char)
            elif quote == '"' and char == "\\" and text[at + 1 : at + 2] in ('"', "\\"):
                got.append(text[at + 1])
                at += 2
            elif quote == '"':
                quote, at = ("" if char == '"' else quote), at + 1
                got.append("" if char == '"' else char)
            elif char == "\\" and at + 1 < end:
                got.append(text[at + 1])
                at += 2
            elif char in "'\"":
                quote, at = char, at + 1
            else:
                got.append(char)
                at += 1
        out.append((begin, at, "".join(got)))
    return out, bool(quote)


def _words(command: str) -> list[str]:
    """A command's words as they are written, their quotes too (_scan): a flag is found among them by its name."""
    return [command[begin:end] for begin, end, _ in _scan(command)]


def _argument(word: str) -> str:
    """A command's word as the program gets it (_scan): a path with spaces without the quotes around it, a JSON for
    --chat-template-kwargs with its own quotes (ВО20)."""
    return " ".join(got for _, _, got in _scan(word))


def arguments(command: str, *, windows: bool = WINDOWS) -> list[str]:
    """A command's words as the program gets them (_scan) - on Windows, or `windows` False: as on macOS."""
    return [got for _, _, got in _scan(command, windows=windows)]


class _Row:
    """A line of a command as its words and every byte around them - its indent, the gaps between the words, its
    end (ВО20): a word changed, taken off or put in leaves the rest of the line as it was. Split and joined back with
    single spaces, a line lost a person's alignment - and got a space inside a word the hub read as two."""

    def __init__(self, line: str) -> None:
        body = line.rstrip()
        # a `\` at the line's end is no word: llama-swap takes it off, the next line goes on with the command (ВО19)
        found, self.open = _scanned(line, 0, len(body) - body.endswith("\\"))  # open: a quote runs on past its end
        self.words = [line[begin:end] for begin, end, _ in found]
        self.gaps = [line[a[1] : b[0]] for a, b in itertools.pairwise(found)]
        self.indent = line[: found[0][0]] if found else line[: len(line) - len(line.lstrip())]
        self.tail = line[found[-1][1] :] if found else line[len(self.indent) :]
        self.had = bool(found)  # a line emptied by a change, not one that had no words

    def said(self) -> str:
        """The line's words as they stand in it, without its indent and its end."""
        return "".join(w + g for w, g in zip(self.words, [*self.gaps, ""], strict=False))

    def text(self) -> str:
        return self.indent + self.said() + self.tail

    def drop(self, at: int, count: int = 1) -> None:
        """Words taken off, a gap with each: the one before it - after it for the line's first, whose indent stays."""
        for _ in range(min(count, len(self.words) - at)):
            del self.words[at]
            if self.gaps:
                del self.gaps[max(at - 1, 0)]

    def put(self, at: int, *words: str) -> None:
        """Words put in before the word at `at` (len(words): after the last), a space beside each."""
        for n, word in enumerate(words, at):
            if self.words:
                self.gaps.insert(max(n - 1, 0), " ")
            self.words.insert(n, word)


class _Cmd:
    """A model's `cmd: |` block as llama-swap reads it (ВО19; the real one, v267 on Windows, 2026-12-01): its lines
    are one command. A line that is only a comment is none of it - not read, not changed, no place for a new flag; a
    `#` inside a line is a word like any other. A `\\` at a line's end is taken off: a flag and its value may stand on
    two lines. Its words are counted through all its lines; changed, they are written back each into its own line
    (_Row). A quote opened on a line and closed on a later one (ВО84) is refused in words: llama-swap reads one word
    across the lines, and each line read on its own gives other words."""

    def __init__(self, lines: list[str], first: int, last: int) -> None:
        self.lines = lines
        self.rows = {i: _Row(lines[i]) for i in range(first, last) if not lines[i].lstrip().startswith("#")}
        spoken = [row for row in self.rows.values() if row.words]
        if any(row.open for row in spoken[:-1]):
            raise ConfigError(tr("кавычка переходит на другую строку — правьте config.yaml вручную"))

    def _places(self) -> list[tuple[_Row, int]]:
        return [(row, k) for row in self.rows.values() for k in range(len(row.words))]

    def words(self) -> list[str]:
        return [row.words[k] for row, k in self._places()]

    def said(self) -> str:
        """The command as llama-swap runs it, on one line: no comment lines, no `\\` at a line's end."""
        return " ".join(row.said() for row in self.rows.values() if row.words)

    def set(self, at: int, word: str) -> None:
        row, k = self._places()[at]
        row.words[k] = word

    def drop(self, at: int, count: int = 1) -> None:
        for row, k in reversed(self._places()[at : at + count]):
            row.drop(k)

    def put(self, at: int, *words: str) -> None:
        """Words put in after the word at `at`, in its line."""
        row, k = self._places()[at]
        row.put(k + 1, *words)

    def before(self, word: str) -> _Row | None:
        """The line a new flag goes to when it is the one before the line with `word` (--host: the options are above
        it): the last with words of its own there - else the command's last such; None - the command has no word."""
        rows = [row for row in self.rows.values() if row.words]
        above = list(itertools.takewhile(lambda row: word not in row.words, rows))
        return (above[-1] if above and len(above) < len(rows) else rows[-1]) if rows else None

    def home(self) -> _Row | None:
        """The line a new flag goes to: the one with the other options (-c / -ngl / -fa), else the one before --host."""
        options = tuple(name for setting in ("context", "gpu_layers", "flash_attn", "fit") for name in FLAGS[setting])
        named = next((row for row in self.rows.values() if _flag(row.words, options) is not None), None)
        return named or self.before("--host")

    def add(self, row: _Row | None, *words: str) -> None:
        """New words after a line's last one - before it when it is a flag whose value stands on the next line."""
        if row is None:
            raise ConfigError(tr("у модели нет команды запуска (cmd: |)"))
        last = next(n for n, (its, k) in enumerate(self._places()) if its is row and k == len(row.words) - 1)
        dangling = bool(_OPTION.fullmatch(row.words[-1])) and _has_value(self.words(), last)
        row.put(len(row.words) - dangling, *words)

    def save(self, *, emptied: bool = False) -> None:
        """The lines written back; `emptied` - a line that lost its every word goes (from the end: the lines before
        it keep their numbers)."""
        for i in sorted(self.rows, reverse=True):
            if emptied and self.rows[i].had and not self.rows[i].words:
                del self.lines[i]
            else:
                self.lines[i] = self.rows[i].text()


# --- what a llama-server build takes (42.1): its --help, read once per file ---

_OPTION = re.compile(r"--?[A-Za-z][\w-]*")
_builds: dict[tuple[str, int, float], dict[str, Any]] = {}


def parse_help(text: str) -> dict[str, Any]:
    """llama-server's --help read: each option with its synonyms (`groups`), every name (`known`), those it says
    were taken away (`removed`), and the kinds of guessing ahead `--spec-type` takes (`spec_types`)."""
    groups: list[tuple[str, ...]] = []
    removed: set[str] = set()
    kinds: tuple[str, ...] = ()
    about: list[str] = []

    def close() -> None:
        if groups and "has been removed" in " ".join(about):
            removed.update(groups[-1])
        about.clear()

    for line in text.splitlines():
        if line.startswith("-") and not line.startswith("---"):  # an option at its start; «-----» heads a part
            close()
            names, rest = [], line
            while match := _OPTION.match(rest):
                names.append(match.group(0))
                rest = rest[match.end() :]
                comma = re.match(r",\s*", rest)
                if comma is None:
                    break
                rest = rest[comma.end() :]
            groups.append(tuple(names))
            about.append(rest)
            if "--spec-type" in names and rest.split():
                kinds = tuple(rest.split()[0].split(","))
        elif line[:1].isspace():
            about.append(line)
        else:
            close()
    close()
    return {"groups": groups, "known": frozenset(n for g in groups for n in g), "removed": frozenset(removed),
            "spec_types": kinds}  # fmt: skip


def server_flags(server: Path) -> dict[str, Any] | None:
    """What this llama-server takes (parse_help of its --help), once per file (its size and time stay); None when
    it does not run - no such file, not a program. Blocking: in a thread."""
    try:
        stat = server.stat()
    except OSError:
        return None
    key = (str(server), stat.st_size, stat.st_mtime)
    if key in _builds:
        return _builds[key]
    try:
        done = subprocess.run([str(server), "--help"], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=HELP_TIMEOUT_S,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))  # fmt: skip
    except OSError, subprocess.SubprocessError:
        return None
    found = parse_help(done.stdout)
    if not found["groups"]:
        return None
    _builds[key] = found
    return found


def spelled(setting: str, build: dict[str, Any] | None) -> tuple[tuple[str, ...], str | None]:
    """A setting's flag: each name it may have in a command (the hub's and the build's synonyms), and the one this
    build takes (None: none of them); without a build - the hub's own first name."""
    ours = FLAGS[setting]
    if build is None:
        return ours, ours[0]
    every = tuple(dict.fromkeys([*ours, *(n for g in build["groups"] if set(g) & set(ours) for n in g)]))
    return every, next((n for n in every if n in build["known"] and n not in build["removed"]), None)


def _uses_draft(kinds: str) -> bool:
    """Whether these kinds of guessing ahead need a draft model of their own (`-md`); MTP is the model's own layer -
    or its head in a file of its own (44.7), which it may go without."""
    return any(k.startswith("draft-") and k != "draft-mtp" for k in kinds.split(","))


def _has_value(tokens: list[str], at: int) -> bool:
    return at + 1 < len(tokens) and not _OPTION.fullmatch(tokens[at + 1])


# flags a build took away without a word in its --help, and what it takes for them now (0.1.12: b11899's --load-mode -
# llama-server refused the person's model, «invalid argument: --no-mmap»)
RENAMED = {"--no-mmap": ("--load-mode", "none"), "--mlock": ("--load-mode", "mlock"), "--mmap": ("--load-mode", "mmap")}
WHOLE = ("-m", "-c", "--host", "--port")  # a help read whole has these: only then is a flag it lacks taken off


def _fitted(text: str, build: dict[str, Any]) -> Callable[[dict[str, Any]], bool]:
    """Whether a model's command is to be fitted to this build flag by flag (0.1.12): its help was read whole (WHOLE)
    and the command runs the config's own llama-server - a fork's under another macro keeps its own flags."""
    try:
        own = server_command(text)
    except ConfigError:
        return lambda view: False
    own = (macros(text).get(own.strip("${}"), "") if own.startswith("${") else own).strip("'\" ")
    if not own or not all(flag in build["known"] for flag in WHOLE):
        return lambda view: False
    return lambda view: bool(arguments(view["command"])) and Path(arguments(view["command"])[0]) == Path(own)


def unknown_flags(text: str, build: dict[str, Any]) -> dict[str, list[str]]:
    """The flags of each model's command this build does not take - unknown to its help or taken away by it - where
    the command is fitted to it (_fitted); {} - none."""
    fitted, out = _fitted(text, build), {}
    for view in _llama_views(text):
        if fitted(view):
            lost = [w for w in arguments(view["command"]) if _OPTION.fullmatch(w) and (
                w not in build["known"] or w in build["removed"])]  # fmt: skip
            if lost:
                out[view["id"]] = lost
    return out


def _llama_views(text: str) -> list[dict[str, Any]]:
    out = []
    for model_id in model_blocks(text):
        with contextlib.suppress(ConfigError):
            view = model_view(text, model_id)
            if runtimes.edits(view):
                out.append(view)
    return out


def match_build(text: str, build: dict[str, Any]) -> str:
    """The commands as this build takes them (42.1: after the wizard updates llama.cpp - a flag it took away stops
    llama-swap from starting the model): a flag of guessing ahead under the build's own name, the kinds it does not
    know left out (none left - guessing off); a flag it says was removed, or one of guessing ahead it does not know,
    taken off with its value; a line left empty goes. 0.1.12: a flag it took away without a word - under its new name
    (RENAMED), any other it does not know taken off with its value, where the command is fitted to it (_fitted). Only
    the commands the window edits; every other line as it was."""
    lines = text.splitlines()
    fitted = _fitted(text, build)
    for model_id, (start, end) in sorted(model_blocks(text).items(), key=lambda m: -m[1][0]):  # from the end
        try:
            view = model_view(text, model_id)
        except ConfigError:
            continue
        if not runtimes.edits(view):
            continue
        whole = fitted(view)
        first, last = _cmd_lines(lines, start, end)
        names = {setting: spelled(setting, build) for setting in SPEC}
        kinds = view["spec"]["type"]
        known = ",".join(k for k in kinds.split(",") if k in build["spec_types"] and k != "none") if kinds else ""
        if kinds and not known:  # nothing of it the build knows: guessing off, its draft too
            names = {setting: (every, None) for setting, (every, _) in names.items()}
        names.update({setting: spelled(setting, build) for setting in MOE})  # 44.1: the experts' flags it has
        # the command's words through all its lines (ВО19: a value may stand on the line after its flag, a comment
        # line is not the command's), each changed in its own place - the lines' other bytes stay (ВО20)
        cmd = _Cmd(lines, first, last)
        at = 0
        while at < len(tokens := cmd.words()):
            setting = next((s for s, (every, _) in names.items() if tokens[at] in every), None)
            if setting is not None and names[setting][1] is not None:
                if tokens[at] not in build["known"] or tokens[at] in build["removed"]:  # a name it takes stays
                    cmd.set(at, names[setting][1])
                if setting == "spec_type" and _has_value(tokens, at):
                    cmd.set(at + 1, known)
                at += 1
            elif setting is not None or tokens[at] in build["removed"] or (
                    _SPEC_FAMILY.match(tokens[at]) and tokens[at] not in build["known"]):  # fmt: skip
                alone = setting in SWITCHES or not _has_value(tokens, at)
                cmd.drop(at, 1 if alone else 2)
            elif whole and tokens[at] in RENAMED and tokens[at] not in build["known"] and (
                    RENAMED[tokens[at]][0] in build["known"]):  # fmt: skip
                name, value = RENAMED[tokens[at]]
                cmd.set(at, name)
                cmd.put(at, value)
                at += 2
            elif whole and _OPTION.fullmatch(tokens[at]) and tokens[at] not in build["known"]:
                cmd.drop(at, 2 if _has_value(tokens, at) else 1)
            else:
                at += 1
        cmd.save(emptied=True)
    out = "\n".join(lines) + ("\n" if text.endswith("\n") else "")
    if set(model_blocks(out)) != set(model_blocks(text)):
        raise ConfigError(tr("правка задела другие модели — не записано"))
    return out


def model_view(text: str, model_id: str) -> dict[str, Any]:
    """What the window shows of a model: its engine, files and launch settings (llama.cpp), or its profile (Strata).
    `as_written` - only when there is one: the settings whose number the hub did not read, each with its words."""
    blocks = model_blocks(text)
    if model_id not in blocks:
        raise ConfigError(tr("в config.yaml нет модели {model}", model=model_id))
    lines = text.splitlines()
    start, end = blocks[model_id]
    block = lines[start:end]
    cmd, edited_here = _command(lines, start, end)
    for name, value in macros(text).items():
        cmd = cmd.replace(f"${{{name}}}", value)
    tokens = _words(cmd)
    runtime = runtimes.engine_of(tokens, block)  # 45.1: llama.cpp, pictures (29.3), Strata or one AFO does not know
    engine = runtime.name

    def value(setting: str) -> str | None:
        at = _flag(tokens, FLAGS[setting])
        return _argument(tokens[at + 1]) if at is not None and at + 1 < len(tokens) else None

    # a number the hub does not read (`-c 32k`, `-np auto`; ВО16: it was a ValueError, and every model's list, tuning
    # and fitting to a build fell with it): the setting -> its words as written. The view has what stands for «not
    # said» there, the file keeps the words - no change of another setting touches them
    as_written: dict[str, str] = {}

    def count(setting: str, text: str | None, unsaid: int = 0) -> int:
        if not text:
            return unsaid
        try:
            return int(text)
        except ValueError:
            as_written[setting] = text
            return unsaid

    def placed(layers: str | None) -> str | int:
        """The layers on the graphics card: the words the build takes for them (b11899: auto, all), or a number."""
        if not layers or layers in ("auto", "all"):
            return layers or "auto"
        try:
            n = int(layers)
        except ValueError:
            as_written["gpu_layers"] = layers
            return "auto"
        return "all" if n >= 99 else n

    ttl = next((int(m.group(1)) for line in block if (m := re.match(r"^\s{4}ttl:\s*(\d+)", line))), 0)
    name = next((_unquote(m.group(1)) for line in block if (m := re.match(r"^\s{4}name:\s*(.+?)\s*$", line))),
                model_id)  # fmt: skip
    editable = runtime.flags and edited_here
    view: dict[str, Any] = {"id": model_id, "name": name, "engine": engine, "editable": editable, "ttl": ttl,
                            "command": cmd}  # fmt: skip
    # the problems the sheet shows beside the launch settings, in AFO's words (DirectorIssues 193б): the file by its
    # name is under the line's «Подробнее» (the window has its path from the listing)
    if runtime.flags and not edited_here:
        view["problem"] = tr("команда записана в одну строку — её настройки меняются в самом файле настроек движка")
    if WINDOWS and any(word.startswith("'") for word in tokens):  # ВО84: the file the sheet shows is not the program's
        said = tr("одинарные кавычки в команде на Windows не работают: движок передаёт программе то, что в них, по "
                  "частям и вместе с кавычками — замените их на двойные")  # fmt: skip
        view["problem"] = f"{view['problem']}; {said}" if view.get("problem") else said
    if engine == runtimes.STRATA:
        view["profile"] = value("model") or next((_argument(tokens[i + 1]) for i, t in enumerate(tokens)
                                                  if t == "--profile" and i + 1 < len(tokens)), "")  # fmt: skip
        meta = {m.group(1): _unquote(m.group(2)) for line in block
                if (m := re.match(r"^\s{6}(\w+):\s*(.+?)\s*$", line))}  # fmt: skip
        if meta.get("localchat_install"):  # 45.1в: AFO's own Strata installed it - the window changes these
            view["strata"] = {  # a comment after a number is not part of it
                "context": count("context", re.sub(r"\s+#.*$", "", meta.get("context") or "")),
                "kv": meta.get("kv") or "int8",
                "parallel": count("parallel", re.sub(r"\s+#.*$", "", meta.get("parallel") or "")),
                "drafting": meta.get("drafting") or "auto",
            }
    if runtime.flags:  # llama.cpp's flags (FLAGS)
        view.update({
            "file": value("model") or "",
            "mmproj": value("mmproj") or "",
            "mmproj_on_gpu": "--no-mmproj-offload" not in tokens,
            "context": count("context", value("context")),
            "gpu_layers": placed(value("gpu_layers")),  # none said: llama.cpp's own placing, with --fit or without
            "flash_attn": value("flash_attn") or "auto",
            "cache_type": value("cache_k") or "f16",
            "parallel": count("parallel", value("parallel"), 1),
            # 0: not in the command - llama.cpp's own (batch 2048, ubatch 512, threads by the processor, no experts on
            # the processor)
            "batch": count("batch", value("batch")),
            "ubatch": count("ubatch", value("ubatch")),
            "threads": count("threads", value("threads")),
            "n_cpu_moe": count("n_cpu_moe", value("n_cpu_moe")),
            "cpu_moe": _flag(tokens, FLAGS["cpu_moe"]) is not None,  # 44.1: no value - the word after it is another's
            "moe_cache_mib": count("moe_cache_mib", value("moe_cache_mib")),
            # guessing ahead (42.1): its kinds ('' - off), the draft model and how it runs
            "spec": {"type": value("spec_type") or "", "draft": value("draft_model") or "",
                     "draft_gpu_layers": _layers(value("draft_gpu_layers")), "draft_max": _whole(value("draft_max")),
                     "draft_cache_type": value("draft_cache_k") or ""},
        })  # fmt: skip
    if as_written:
        view["as_written"] = as_written
        view["unread"] = unread(view)  # the same as the command says it, for the window: «-c 32k, -np auto»
    return view


def unread(view: dict[str, Any]) -> str:
    """The settings of a view whose number the hub did not read (`as_written`), as the command says them: «-c 32k,
    -np auto»; '' - it read them all."""
    words = arguments(view.get("command") or "")
    return ", ".join(f"{next((w for w in words if w in FLAGS.get(setting, ())), setting)} {text}"
                     for setting, text in (view.get("as_written") or {}).items())  # fmt: skip


def _whole(value: str | None) -> int:
    return int(value) if value and value.isdigit() else 0


def _layers(value: str | None) -> str | int:
    """A draft's layers on the graphics card as the command has them: auto (none said), all, or a number."""
    if value in ("auto", "all"):
        return value
    if value is None or not value.isdigit():
        return "auto"
    return "all" if int(value) >= 99 else int(value)


def _advice_unknown() -> str:
    return engines.advice(None)  # the build not known: the wizard


def _check_spec(key: str, value: Any, build: dict[str, Any] | None, advice: Callable[[], str]) -> None:
    """A setting of guessing ahead (42.1), checked against the build that will run it; taking it off needs none
    (each of its flags goes under any name it has: 42.5, a draft's file gone). `advice` - where a build that can is
    got (12д)."""
    if key == "spec_type" and value == "none":
        return
    if build is None or spelled("spec_type", build)[1] is None:
        raise ConfigError(tr("эта сборка llama.cpp не умеет угадывать вперёд — {advice}", advice=advice()))
    if key == "spec_type":
        kinds = value.split(",") if isinstance(value, str) else []
        if value != "none" and (not kinds or any(k == "none" or k not in build["spec_types"] for k in kinds)):
            raise ConfigError(tr("угадывание вперёд: none или {kinds}",
                                 kinds=", ".join(k for k in build["spec_types"] if k != "none")))  # fmt: skip
    elif key == "draft_model" and (not isinstance(value, str) or not value.strip()):
        raise ConfigError(tr("черновая модель: путь к её файлу"))
    elif key == "draft_gpu_layers" and value not in ("auto", "all") and (
            isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 999):  # fmt: skip
        raise ConfigError(tr("слои черновой модели на видеокарте: auto, all или число от 0 до 999"))
    elif key == "draft_max" and (isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 64):
        raise ConfigError(tr("черновая модель угадывает за раз от 1 до 64 токенов"))
    elif key == "draft_cache_type" and value not in CACHE_TYPES:
        raise ConfigError(tr("сжатие KV-кэша черновой модели: одно из {types}", types=", ".join(CACHE_TYPES)))


def check_changes(changes: dict[str, Any], view: dict[str, Any], build: dict[str, Any] | None = None,
                  advice: Callable[[], str] = _advice_unknown) -> dict[str, Any]:  # fmt: skip
    """The settings asked for, checked; a Strata model takes only its ttl. Guessing ahead is checked against
    `build` - the server_flags of the llama-server in the config; `advice` - where a build that has what this one
    lacks is got (12д: engines.advice)."""
    allowed = runtimes.settings(view)  # 45.1: its engine's, the ttl only when the window does not change its command
    out: dict[str, Any] = {}
    for key, value in changes.items():
        if value is None:
            continue
        if key not in allowed:
            if not view["editable"]:
                raise ConfigError(tr("«{key}» у этой модели не меняется (её профиль пишет Strata)", key=key))
            raise ConfigError(tr("«{key}» у этой модели не меняется", key=key))
        if key in SPEC_CHANGES:
            _check_spec(key, value, build, advice)
        elif key in ("ttl", "context", "parallel"):
            if isinstance(value, bool) or not isinstance(value, int):
                raise ConfigError(tr("{key}: нужно целое число", key=key))
            low, high = {"ttl": (0, 7 * 86400), "context": (512, 4_194_304), "parallel": (1, 64)}[key]
            if not low <= value <= high:
                raise ConfigError(tr("{key}: от {low} до {high}", key=key, low=low, high=high))
        elif key in COUNTS:
            low, high = COUNTS[key]
            if isinstance(value, bool) or not isinstance(value, int) or not (value == 0 or low <= value <= high):
                raise ConfigError(tr("{key}: 0 (как решит llama.cpp) или от {low} до {high}", key=key, low=low,
                                     high=high))  # fmt: skip
        elif key == "gpu_layers":
            if value not in ("auto", "all") and (isinstance(value, bool) or not isinstance(value, int)
                                                 or not 0 <= value <= 999):  # fmt: skip
                raise ConfigError(tr("слои на видеокарте: auto, all или число от 0 до 999"))
        elif key == "cpu_moe" and not isinstance(value, bool):
            raise ConfigError(tr("все эксперты MoE в ОЗУ: да или нет"))
        elif key == "moe_cache_mib":
            if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= MOE_CACHE_MAX_MIB:
                raise ConfigError(tr("кэш экспертов MoE: от 0 до {high} МБ", high=MOE_CACHE_MAX_MIB))
            if value and (build is None or spelled("moe_cache_mib", build)[1] is None):
                raise ConfigError(tr("эта сборка llama.cpp не знает кэша экспертов MoE (--moe-cache-mib) — {advice}",
                                     advice=advice()))  # fmt: skip
        elif key == "flash_attn" and value not in ("on", "off", "auto"):
            raise ConfigError(tr("flash attention: on, off или auto"))
        elif key == "cache_type" and value not in CACHE_TYPES:
            raise ConfigError(tr("сжатие KV-кэша: одно из {types}", types=", ".join(CACHE_TYPES)))
        out[key] = value
    kinds = out.get("spec_type", view.get("spec", {}).get("type") or "none")
    if "spec_type" in out and _uses_draft(kinds) and not (out.get("draft_model") or view["spec"]["draft"]):
        raise ConfigError(tr("угадыванию черновой моделью нужен файл черновой модели"))
    return out


def _set_flag(lines: list[str], first: int, last: int, names: tuple[str, ...], value: str | None,
              write_as: str | None = None) -> None:  # fmt: skip
    """Sets (or with None removes) a flag and its value in the cmd lines (_Cmd: the command as llama-swap reads it):
    its own words, every other byte of their lines as it was (ВО20). Given more than once, the last is set - the one
    llama.cpp takes - and each is taken off, or the one before would come to count (ВО19). Its value is the word
    after it, on the next line too - when that is not another flag (_has_value: the next line's `--host` is not the
    value of a flag that ends this one). A new flag goes to the line with the other options (the one with -c / -ngl /
    -fa, else the one before --host), after its last word. `write_as` - the name to write it under (the build's own,
    42.1), also over another name it had."""
    cmd = _Cmd(lines, first, last)
    at = _flag(cmd.words(), names)
    if value is None:
        while at is not None:
            cmd.drop(at, 2 if _has_value(cmd.words(), at) else 1)
            at = _flag(cmd.words(), names)
    elif at is None:
        cmd.add(cmd.home(), write_as or names[0], value)
    else:
        if write_as:
            cmd.set(at, write_as)
        if _has_value(cmd.words(), at):
            cmd.set(at + 1, value)
        else:
            cmd.put(at, value)
    cmd.save()


def _set_switch(lines: list[str], first: int, last: int, names: tuple[str, ...], on: bool) -> None:
    """A flag without a value (--cpu-moe, 44.1) written once, or taken off alone - each time it is there: the word
    after it is another flag's."""
    cmd = _Cmd(lines, first, last)
    at = _flag(cmd.words(), names)
    if on and at is None:
        cmd.add(cmd.home(), names[-1])
    while not on and at is not None:
        cmd.drop(at)
        at = _flag(cmd.words(), names)
    cmd.save()


def _set_spec(lines: list[str], first: int, last: int, changes: dict[str, Any], view: dict[str, Any],
              build: dict[str, Any] | None) -> None:  # fmt: skip
    """Guessing ahead written (42.1): its kinds, and the draft model's flags while a kind takes one - off, each of
    its flags goes (no build: only off, under the names the hub knows). draft-mtp keeps a file - its head (44.7) -
    while the changes give one, or say nothing of the kind; written without one, it is the model's own layer."""
    kinds = changes.get("spec_type", view["spec"]["type"] or "none")
    given = changes.get("draft_model") if "spec_type" in changes else view["spec"]["draft"]
    head = "draft-mtp" in kinds.split(",") and bool(given)

    def put(setting: str, value: str | None) -> None:
        every, name = spelled(setting, build)
        _set_flag(lines, first, last, every, value, name)  # taken off: each one, under any name

    put("spec_type", None if kinds == "none" else kinds)
    if kinds == "none" or not (_uses_draft(kinds) or head):
        for setting in DRAFT:
            put(setting, None)
        return
    if "draft_model" in changes:
        put("draft_model", quoted(changes["draft_model"].replace(os.sep, "/")))
    if "draft_gpu_layers" in changes:
        layers = changes["draft_gpu_layers"]
        put("draft_gpu_layers", None if layers == "auto" else "99" if layers == "all" else str(layers))
    if "draft_max" in changes:
        put("draft_max", str(changes["draft_max"]))
    if "draft_cache_type" in changes:
        put("draft_cache_k", changes["draft_cache_type"])
        put("draft_cache_v", changes["draft_cache_type"])


# --- the context llama-swap tells of a model (ВО17): `context:` of the block's `metadata:`, and nothing else ---

_BARE = re.compile(r"\s*metadata:\s*(?:#.*)?")  # the key alone on its line: what it holds is on the lines under it
_INLINE = re.compile(r"^(\s*metadata:\s*\{)(.*)(\}\s*(?:#.*)?)$")  # `metadata: {…}`, all on the key's line
_TOLD = re.compile(r"""^(\s*context:[ \t]*)("[^"]*"|'[^']*'|[^\s#]*)""")
_TOLD_INLINE = re.compile(r"""((?<![\w-])context:\s*)("[^"]*"|'[^']*'|[^\s,}]*)""")


def _depth(line: str) -> int:
    return len(line) - len(line.lstrip())


def _says(line: str) -> bool:
    """A line that is not blank and not only a comment."""
    return bool(line.strip()) and not line.lstrip().startswith("#")


def _metadata(lines: list[str], start: int, end: int) -> tuple[int | None, list[int], int]:
    """A model's `metadata:` - what llama-swap tells of the model in its list (`meta.llamaswap`), as written: the
    key's line (None - the block has none), the lines under it that say something, and how deep the block's keys
    are - as deep as its `cmd:` (4 spaces as AFO writes them)."""
    deep = next((_depth(lines[i]) for i in range(start + 1, end) if re.match(r"^\s+cmd:", lines[i])), 4)
    key = next((i for i in range(start + 1, end) if re.match(rf"^\s{{{deep}}}metadata:(\s|$)", lines[i])), None)
    if key is None:
        return None, [], deep
    own = itertools.takewhile(lambda i: not _says(lines[i]) or _depth(lines[i]) > deep, range(key + 1, end))
    return key, [i for i in own if _says(lines[i])], deep


def _told_line(lines: list[str], key: int, said: list[int]) -> int | None:
    """The line of `context:` among a metadata's own keys; None - it has none, or is not written on lines of its own."""
    if not _BARE.fullmatch(lines[key]):
        return None
    return next((i for i in said if _depth(lines[i]) == _depth(lines[said[0]]) and _TOLD.match(lines[i])), None)


def told_context(text: str, model_id: str) -> str | None:
    """The context llama-swap tells of a model with this file (`meta.llamaswap.context`; the real one, v267,
    2026-12-01: the block's `metadata:` as written and nothing more - no word of the command's `-c`): the words of
    its `context:` without their quotes; None - the block says none (a person's own: AFO writes the line into the
    blocks it makes). What a write that changed it waits for (`reloaded`, ВО17)."""
    return _told(text.splitlines(), *model_blocks(text).get(model_id, (0, 0)))


def _told(lines: list[str], start: int, end: int) -> str | None:
    key, said, _ = _metadata(lines, start, end)
    if key is None:
        return None
    if inline := _INLINE.match(lines[key]):
        found = _TOLD_INLINE.search(inline.group(2))
    else:
        at = _told_line(lines, key, said)
        found = _TOLD.match(lines[at]) if at is not None else None
    return (_unquote(found.group(2)) or None) if found else None


def _tell_context(lines: list[str], start: int, end: int, context: int) -> int:
    """A model's context written where llama-swap reads it to tell (ВО17: the hub's catalog shows it, and a write of
    it is verified by it): over the words of `context:` in the block's `metadata:` - a quoted number too, the line's
    comment kept; as a new line after the metadata's last where it has none; with `metadata:` itself where the block
    has none - after the block's last line, before the blank lines and the comments on what comes next. A metadata
    written on its key's line some other way than `{…}` is left as it is. How many lines were added."""
    key, said, deep = _metadata(lines, start, end)
    if key is None:
        at = end
        while at > start + 1 and (not lines[at - 1].strip() or (
                not _says(lines[at - 1]) and _depth(lines[at - 1]) <= _depth(lines[start]))):  # fmt: skip
            at -= 1
        lines[at:at] = [f"{' ' * deep}metadata:", f"{' ' * (deep + 2)}context: {context}"]
        return 2
    if inline := _INLINE.match(lines[key]):
        head, inner, tail = inline.groups()
        if _TOLD_INLINE.search(inner):
            inner = _TOLD_INLINE.sub(lambda m: f"{m.group(1)}{context}", inner, count=1)
        else:
            inner = f"context: {context}" + (f", {inner.lstrip()}" if inner.strip() else "")
        lines[key] = head + inner + tail
        return 0
    if not _BARE.fullmatch(lines[key]):
        return 0
    at = _told_line(lines, key, said)
    if at is None:
        indent = " " * (_depth(lines[said[0]]) if said else deep + 2)
        lines.insert((said[-1] if said else key) + 1, f"{indent}context: {context}")
        return 1
    gap = "" if _TOLD.match(lines[at]).group(1)[-1:].isspace() else " "  # `context:` with nothing after it
    lines[at] = _TOLD.sub(lambda m: f"{m.group(1)}{gap}{context}", lines[at], count=1)
    return 0


def edit(text: str, model_id: str, changes: dict[str, Any], *, build: dict[str, Any] | None = None) -> str:
    """The config with this model's settings changed; every other line as it was. `build` - what the llama-server
    in the config takes (server_flags): guessing ahead is written only with it, under its names."""
    view = model_view(text, model_id)
    changes = check_changes(changes, view, build, lambda: engines.advice(server_of(text)))
    lines = text.splitlines()
    start, end = model_blocks(text)[model_id]
    if "ttl" in changes:
        at = next((i for i in range(start, end) if re.match(r"^\s{4}ttl:", lines[i])), None)
        if changes["ttl"] == 0 and at is not None:  # never unloaded by a timer: llama-swap's global setting
            del lines[at]
            end -= 1
        elif changes["ttl"]:
            line = f"    ttl: {changes['ttl']}"
            if at is not None:
                comment = re.search(r"\s+#.*$", lines[at])
                lines[at] = line + (comment.group(0) if comment else "")
            else:
                cmd_at = next(i for i in range(start, end) if re.match(r"^\s+cmd:", lines[i]))
                lines.insert(cmd_at, line)
                end += 1
    first, last = _cmd_lines(lines, start, end)
    if "context" in changes:
        _set_flag(lines, first, last, FLAGS["context"], str(changes["context"]))
        # what llama-swap tells about the model is its metadata's (the hub's catalog reads it, a write is verified by
        # it): a context that is new for the model is written there too - also where the block has no such line, a
        # person's own (ВО17) -, and a line that says another number is set right; else not a byte
        if changes["context"] != view["context"] or _told(lines, start, end) not in (None, str(changes["context"])):
            end += _tell_context(lines, start, end, changes["context"])
            first, last = _cmd_lines(lines, start, end)  # a metadata above the command: its lines moved down
    if "gpu_layers" in changes:
        layers = changes["gpu_layers"]
        if layers == "auto":
            _set_flag(lines, first, last, FLAGS["gpu_layers"], None)
            _set_flag(lines, first, last, FLAGS["fit"], "on")
        else:
            _set_flag(lines, first, last, FLAGS["fit"], None)
            _set_flag(lines, first, last, FLAGS["gpu_layers"], "99" if layers == "all" else str(layers))
    if "flash_attn" in changes:
        _set_flag(lines, first, last, FLAGS["flash_attn"], changes["flash_attn"])
    if "cache_type" in changes:
        _set_flag(lines, first, last, FLAGS["cache_k"], changes["cache_type"])
        _set_flag(lines, first, last, FLAGS["cache_v"], changes["cache_type"])
    if "parallel" in changes:
        _set_flag(lines, first, last, FLAGS["parallel"], str(changes["parallel"]))
    for key in COUNTS:
        if key in changes:
            _set_flag(lines, first, last, FLAGS[key], str(changes[key]) if changes[key] else None)
    if "cpu_moe" in changes:
        _set_switch(lines, first, last, FLAGS["cpu_moe"], changes["cpu_moe"])
    if "moe_cache_mib" in changes:  # checked: a build that has it
        cache = changes["moe_cache_mib"]
        _set_flag(lines, first, last, FLAGS["moe_cache_mib"], str(cache) if cache else None)
    if set(SPEC_CHANGES) & changes.keys():  # checked: without a build only taking it off
        _set_spec(lines, first, last, changes, view, build)
    out = "\n".join(lines) + ("\n" if text.endswith("\n") else "")
    if set(model_blocks(out)) != set(model_blocks(text)):  # the edit must leave every model in place
        raise ConfigError(tr("правка задела другие модели — не записано"))
    return out


def backups(path: Path) -> list[Path]:
    return sorted(path.parent.glob(f"{path.name}.bak-*"))


def fingerprint(text: str) -> str:
    """What tells a config's text from any other: a writer that remembers the file as it left it sees by this whether
    another has written it since (the audit of internal errors, ВО15)."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# the mark a UTF-8 file may begin with (BOM): PowerShell 5.1 and the old Notepad save with it, llama-swap reads such a
# file as usual. It is not a letter of the first line (ВО23: `models:` there was not found): the readers below give
# the text without it (the «utf-8-sig» codec leaves it out), `write` begins the file with it again
MARK = b"\xef\xbb\xbf"


def read(path: Path) -> str:
    """The config's text for one who will change the file (blocking), without the mark it may begin with (MARK). A
    file not in UTF-8 - ConfigError, in words (ВО16: it was a UnicodeDecodeError nobody caught): written back, its
    other bytes would not be as they were."""
    try:
        return _text(path)
    except UnicodeDecodeError as exc:
        raise ConfigError(tr("config.yaml сохранён не в UTF-8 — AFO его не меняет; сохраните файл в UTF-8")) from exc


def shown(path: Path) -> tuple[str, str]:
    """The config's text for one who only shows it, and what is wrong with the file ('' - nothing): one not in UTF-8
    is read all the same, each byte that is not a letter of it as «�» (blocking). Without the mark, as `read`."""
    try:
        return read(path), ""
    except ConfigError as exc:
        return _text(path, errors="replace"), str(exc)


def _text(path: Path, errors: str = "strict") -> str:
    """The file's text, without the mark (blocking). (Problem 192) Windows refuses to open the file in the moment
    another write's os.replace puts its text in place - the reader took that for no config («нет конфига llama-swap»,
    409, while an install's worker wrote it): that moment is waited out (READ_WAITS_S), as `_replace` waits a
    reader out. A file held from reading for longer - its PermissionError, as before."""
    for wait in READ_WAITS_S:
        try:
            return path.read_text(encoding="utf-8-sig", errors=errors)
        except PermissionError:
            time.sleep(wait)
    return path.read_text(encoding="utf-8-sig", errors=errors)


def free_copy(path: Path, now: datetime | None = None) -> Path:
    """A name for a copy of the file - `config.yaml.bak-<date-time>`, to the second -, taken by making the file
    (exclusive create): a second write in the same second gets `-02`, `-03`… (the audit of internal errors, ВО87, and
    found at M1.7 on a Mac: two writes in one second shared the name, the second's copy wrote over the first's - a
    failed trial took back the wrong one). After the last number of that second, not in a gap the oldest copies left:
    the order of the names, as `backups` sorts them, is the order of the writes. Empty until `write` fills it."""
    first = f"{path.name}.bak-{(now or datetime.now()).strftime('%Y-%m-%d-%H%M%S')}"

    def named(n: int) -> str:
        return first + (f"-{n:02d}" if n > 1 else "")

    taken = {copy.name for copy in path.parent.glob(glob.escape(first) + "*")}
    after = max((n for n in range(1, 100) if named(n) in taken), default=0)
    for n in range(after + 1, 100):
        backup = path.with_name(named(n))
        try:
            os.close(os.open(backup, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
        except FileExistsError:
            continue
        return backup
    raise ConfigError(tr("слишком много копий config.yaml за одну секунду"))


def write(path: Path, text: str, *, now: datetime | None = None, backup: Path | None = None) -> Path:
    """A copy of the file as it was beside it - under a name of its own (`free_copy`; `backup` - one taken for it
    already) -, then the new text in its place (whole or not at all). A file that began with the mark (MARK) begins
    with it again (ВО23): `read` gave its text without it, and the program the person saves the file with reads it by
    that mark; a text that has the mark itself - a copy's, read as it is - gets no second one. A file whose lines end
    in CRLF keeps them (ВО85: `read` gives the lines without the CR, and the file the person keeps in Windows' way
    came back with every line changed). The copies past the last KEEP_BACKUPS go after it; one another program holds
    stays for the next write (ВО87: its PermissionError, the new text in place, made the callers take the file for not
    written)."""
    backup = backup or free_copy(path, now)
    try:
        shutil.copy2(path, backup)
    except BaseException:
        with contextlib.suppress(OSError):  # the name let go: an empty copy is none
            backup.unlink()
        raise
    was = backup.read_bytes()  # the copy just made: the file as this write found it
    marked = was.startswith(MARK)
    if b"\r\n" in was and "\r" not in text:
        text = text.replace("\n", "\r\n")
    data = text.encode("utf-8")
    partial = path.with_name(f"{path.name}.part")
    partial.write_bytes(data if data.startswith(MARK) or not marked else MARK + data)
    _replace(partial, path)
    for old in backups(path)[:-KEEP_BACKUPS]:
        try:
            old.unlink(missing_ok=True)
        except OSError as exc:
            log.info("an old copy of the config stays for now: %s", exc)
    return backup


def restore(path: Path, backup: Path) -> None:
    """The copy back in the file's place (the copy itself stays)."""
    partial = path.with_name(f"{path.name}.part")
    shutil.copy2(backup, partial)
    _replace(partial, path)


def _replace(partial: Path, path: Path) -> None:
    """os.replace that waits a reader out (blocking: called in a thread). Windows refuses to replace a file open for
    reading (WinError 5: the reader did not share deleting it) - llama-swap rereads the config right after a write.
    When the reader does not let go, the file stays as it was and the part goes."""
    for wait in (*REPLACE_WAITS_S, None):
        try:
            os.replace(partial, path)
            return
        except PermissionError:
            if wait is None:
                partial.unlink(missing_ok=True)
                raise
            time.sleep(wait)


# --- why a model did not start, in its llama-server's own words (0.1.12) ---

LOG_READ_S = 1.5  # llama-swap's log of a model is a stream: what it kept comes at once, then it waits for more
LOG_MAX = 1 << 20
_START = "llama_server: initializing"  # b11899's first line of a llama-server run
_STAMP = re.compile(r"^\d+(?:\.\d+){3} [A-Z] +(?:[a-z]+ +)?")  # «0.00.222.198 E srv    » before each line
# what tells why, the most telling first: a flag the build does not know, a cache the model's head does not fit, a
# file it cannot read, the memory - then any failure to load
CAUSES = (
    re.compile(r"invalid argument"),
    re.compile(r"does not divide n_embd_head"),
    re.compile(
        r"key not found in model|wrong array length|unknown model architecture|invalid magic|"
        r"error loading model hyperparameters"
    ),
    # Metal's (M2.3): «Insufficient Memory (…kIOGPUCommandBufferCallbackErrorOutOfMemory)» at the model's work
    re.compile(r"(?i)out of memory|cudaMalloc failed|failed to allocate|unable to allocate|insufficient memory"),
    re.compile(r"error loading model|failed to load model|failed to create context"),
)
HOPELESS = re.compile("|".join(c.pattern for c in CAUSES[:3]))  # a smaller context does not help these


def cause(log: str) -> str:
    """The line of a model's log (its llama-server's own words) that says why its last start failed: after the last
    start, the most telling of CAUSES - of its kind the first, the others follow from it; '' - none."""
    lines = log.splitlines()
    start = max((i for i, line in enumerate(lines) if _START in line), default=0)
    words = [_STAMP.sub("", line).strip() for line in lines[start:]]
    for kind in CAUSES:
        found = next((w for w in words if kind.search(w)), None)
        if found:
            return found[:300]
    return ""


def hopeless(error: str) -> bool:
    """Whether llama.cpp's words say the model will not start with any context or layers: not the memory."""
    return bool(HOPELESS.search(error or ""))


async def said(base_url: str, model_id: str) -> str:
    """Why a model's last start failed, in its llama-server's own words (0.1.12: llama-swap says only «upstream
    command exited prematurely», and AFO guessed): the model's log llama-swap keeps - cause(); '' - llama-swap does
    not answer, or keeps nothing that tells."""
    return cause(await kept_log(base_url, model_id))


async def kept_log(base_url: str, model_id: str) -> str:
    """What llama-swap kept of a model's output (/logs/stream/<id>: a stream - what it kept comes at once, then it
    waits for more), read for LOG_READ_S; '' - llama-swap does not answer, or keeps nothing."""
    got = bytearray()
    url = f"{base_url.rstrip('/')}/logs/stream/{quote(model_id, safe='')}"
    timeout = httpx.Timeout(3.0, read=LOG_READ_S)
    try:
        async with (
            asyncio.timeout(LOG_READ_S + 3),
            httpx.AsyncClient(timeout=timeout) as http,
            http.stream("GET", url) as answer,
        ):
            if answer.status_code != 200:
                return ""
            async for chunk in answer.aiter_bytes():
                got += chunk
                if len(got) > LOG_MAX:
                    break
    except httpx.HTTPError, TimeoutError:  # the stream waits for more: what came is all it kept
        pass
    return got.decode("utf-8", "replace")


# --- the reasoning depths a model's chat template takes (0.1.13) ---

# a template that checks reasoning_effort against its own list - Qwen3.8's `not in ('xhigh', 'medium', 'low')` and an
# exception for any other, so llama.cpp answers 500 to «max» (found 2026-11-14): the words in its brackets
_EFFORT_CHECK = re.compile(r"reasoning_effort\b[^\n]*?\bin\s*[(\[]([^)\]\n]*)[)\]]")
_QUOTED = re.compile(r"['\"]([\w-]+)['\"]")
# («Стабилизация», portion 6) a template that reads the tools a request gives - `{% if tools %}`, `{% for tool in
# tools %}` - or writes the calls of its history (llama.cpp b11899, common/chat.cpp: then it describes the tools
# itself, «may produce bad results»); one that reads neither - the model never sees them
_TOOLS_READ = re.compile(r"\{[{%][^}]*?\btool(?:s|_calls)\b")
# a template's file (path, size, time) -> its depths and whether it takes tools
_TEMPLATES: dict[tuple[str, int, int], tuple[list[str], bool]] = {}


def template_efforts(template: str) -> list[str]:
    """The reasoning depths a chat template takes, in the hub's names, weakest first: those it checks reasoning_effort
    against; [] - it names none (it takes any word, or does not read it)."""
    for match in _EFFORT_CHECK.finditer(template):
        if named := own_efforts(_QUOTED.findall(match.group(1))):
            return named
    return []


def template_tools(template: str) -> bool:
    """Whether a chat template takes the tools of a request (portion 6): it reads them, or the calls."""
    return bool(_TOOLS_READ.search(template))


def _file_facts(path: Path, read: Callable[[Path], str]) -> tuple[list[str], bool] | None:
    """A template's depths and whether it takes tools, from a file, read once while its size and time stay; None -
    it cannot be read."""
    try:
        stat = path.stat()
        key = (str(path), stat.st_size, stat.st_mtime_ns)
        if key not in _TEMPLATES:
            template = read(path)
            _TEMPLATES[key] = (template_efforts(template), template_tools(template))
        return _TEMPLATES[key]
    except OSError, ValueError:  # gone, locked by another program, not a GGUF (GGUFError is a ValueError)
        return None


def _gguf_template(path: Path) -> str:
    """The chat template in a model file's header (after its vocabulary: a few MB read, the weights not)."""
    return str(read_header(path, ("tokenizer.chat_template",)).get("tokenizer.chat_template") or "")


def _command_facts(view: dict[str, Any]) -> tuple[list[str], bool | None]:
    """The depths of the template a llama.cpp model's command runs, and whether it takes tools: its
    --chat-template-file, else its --chat-template (a template's text, or a built-in's name - that names no depth,
    its tools not known), else the one in its file's header; neither without Jinja (--no-jinja: llama.cpp's own
    formatting, which reads no reasoning_effort and no tools). Tools not known (None): a file that cannot be read."""
    tokens = _words(view["command"])

    def value(flag: str) -> str | None:
        at = _flag(tokens, (flag,))
        return _argument(tokens[at + 1]) if at is not None and at + 1 < len(tokens) else None

    if _flag(tokens, ("--no-jinja",)) is not None:
        return [], False
    if (file := value("--chat-template-file")) is not None:
        facts = _file_facts(Path(file), lambda p: p.read_bytes().decode("utf-8", "replace"))
    elif (inline := value("--chat-template")) is not None:
        return template_efforts(inline), template_tools(inline) if "{" in inline else None
    elif view.get("file"):
        facts = _file_facts(Path(view["file"]), _gguf_template)
    else:
        return [], None
    return facts if facts is not None else ([], None)


def efforts_now(path: Path | None = None) -> dict[str, list[str]]:
    """Each llama.cpp model of the config whose chat template names the depths it takes, with them; a model whose
    template names none is not here. The config is read each time, a template once per file (_TEMPLATES)."""
    text = shown(path or config_path())[0]  # only read: a file not in UTF-8 too; without the mark (ВО23)
    out: dict[str, list[str]] = {}
    for model_id in model_blocks(text):
        with contextlib.suppress(ConfigError):
            view = model_view(text, model_id)
            if runtimes.templated(view) and (levels := _command_facts(view)[0]):
                out[model_id] = levels
    return out


def tools_now(path: Path | None = None) -> dict[str, bool]:
    """(portion 6) Each llama.cpp model of the config whose chat template is known: whether it takes tools. As
    efforts_now: the config read each time, a template once per file."""
    text = shown(path or config_path())[0]
    out: dict[str, bool] = {}
    for model_id in model_blocks(text):
        with contextlib.suppress(ConfigError):
            view = model_view(text, model_id)
            if runtimes.templated(view) and (takes := _command_facts(view)[1]) is not None:
                out[model_id] = takes
    return out


async def model_tools(path: Path | None = None) -> dict[str, bool]:
    """tools_now off the event loop; {} - no config yet, or one that cannot be read."""
    try:
        return await asyncio.to_thread(tools_now, path)
    except OSError, ValueError:
        return {}


async def model_efforts(path: Path | None = None) -> dict[str, list[str]]:
    """efforts_now off the event loop (a model file's header is read from its disk, a slow HDD among them); {} - no
    config yet, or one that cannot be read (ConfigError is a ValueError)."""
    try:
        return await asyncio.to_thread(efforts_now, path)
    except OSError, ValueError:
        return {}


async def reloaded(base_url: str, ids: list[str], context: tuple[str, int | str] | None = None, *,
                   timeout_s: float | None = None, gone: list[str] | None = None,
                   meta: tuple[str, dict[str, Any]] | None = None,
                   watch_s: float = 0.0) -> tuple[bool, str]:  # fmt: skip
    """Whether llama-swap read the file: it lists every model again (and the new context, when that changed) - and
    none of `gone`, the models taken out of the file (52.7): the one sign of a reread when no model is new. `meta`
    (45.5): a block written anew under the same name - its metadata as llama-swap passes it on (meta.llamaswap), each
    value as written, None - not there: until then llama-swap answers from the file it read before, and a question
    meets the old model shutting down («group is shutting down»). `context` - a model and the context its block's
    metadata says now (`told_context`; ВО17: llama-swap tells that and nothing of the command - one who waits for a
    context the metadata does not say waits for nothing), compared as text: a number a person put in quotes comes
    back as a string. `watch_s` (ВО18) - for a write that nothing in the list tells from the file before it (a
    flag changed, a copy put back: no model new or gone, no context or metadata told anew): llama-swap looks at its
    file every 2 s, and until then lists - and runs - what it read before; «yes» is then said not sooner than this
    long after the call, by its list asked for once more. A llama-swap that does not answer is waited for no longer
    than without it."""
    url = f"{base_url.rstrip('/')}/v1/models"
    started = time.monotonic()
    deadline = started + (timeout_s or RELOAD_S)
    seen = ""
    async with httpx.AsyncClient(timeout=3.0) as http:
        while time.monotonic() < deadline:
            try:
                listed = {m["id"]: m for m in (await http.get(url)).json().get("data", [])}
            except httpx.HTTPError, ValueError:
                seen = tr(NOT_ANSWERING)
            else:
                missing = [m for m in ids if m not in listed]
                said = context and (((listed.get(context[0]) or {}).get("meta") or {}).get("llamaswap") or {}).get(
                    "context")  # fmt: skip
                still = [m for m in gone or [] if m in listed]
                shown = (((listed.get(meta[0]) or {}).get("meta") or {}).get("llamaswap") or {}) if meta else {}
                fresh = meta is None or all(shown.get(k) is None if v is None else str(shown.get(k)) == str(v)
                                            for k, v in meta[1].items())  # fmt: skip
                told = context is None or (said is not None and str(said) == str(context[1]))
                if not missing and not still and told and fresh:
                    wait = started + watch_s - time.monotonic()
                    if wait <= 0:
                        return True, ""
                    await asyncio.sleep(wait)  # it answers: by then it has looked at the file - its list once more
                    deadline = time.monotonic() + (timeout_s or RELOAD_S)
                    continue
                seen = tr("llama-swap не видит: {models}", models=", ".join(missing)) if missing else \
                    tr("llama-swap ещё не перечитал файл")  # fmt: skip
            await asyncio.sleep(0.5)
    return False, seen


# --- a model the installer adds and takes away (stage 10.1): its own block at the end of `models:` ---


def server_command(text: str) -> str:
    """How this config starts llama-server: its macro (`${llama_server}`), else the program an llama.cpp model
    runs; a config without either has no llama.cpp to give a new model."""
    for name, value in macros(text).items():
        if "llama-server" in value:
            return f"${{{name}}}"
    for model_id in model_blocks(text):
        try:
            view = model_view(text, model_id)
        except ConfigError:  # a block it cannot read (a proxy, no cmd): the next one may tell
            continue
        if runtimes.of(view) is runtimes.LLAMA:
            program = next(t for t in _words(view["command"]) if runtimes.LLAMA.program in t)
            return program if program.startswith(("'", '"')) else f'"{program}"' if " " in program else program
    raise ConfigError(tr("в config.yaml нет llama-server: сначала нужна сборка llama.cpp (мастер первого запуска)"))


def server_of(text: str) -> Path | None:
    """llama-server's program the config runs (its macro's value, or a model's own); None when it names none."""
    try:
        command = server_command(text)
    except ConfigError:
        return None
    if command.startswith("${"):
        command = macros(text).get(command.strip("${}"), "")
    command = command.strip("'\" ")
    return Path(command) if command else None


def quoted(value: str) -> str:
    """A YAML double-quoted string with nothing to escape in it (llama-swap and this module's reader agree on it):
    double quotes become single ones, backslashes forward slashes."""
    return '"' + value.replace('"', "'").replace("\\", "/").replace("\n", " ") + '"'


def free_id(text: str, base: str) -> str:
    """A model id the config does not have yet: lower case letters, digits, dots, dashes."""
    slug = re.sub(r"[^a-z0-9._-]+", "-", base.lower()).strip("-.") or "model"
    taken = set(model_blocks(text))
    found, n = slug, 2
    while found in taken:
        found, n = f"{slug}-{n}", n + 1
    return found


def model_block(model_id: str, *, name: str, description: str, server: str, model: str, mmproj: str = "",
                mmproj_on_gpu: bool = True, context: int, gpu_layers: str | int, cache_type: str = "q8_0",
                ttl: int = 0, metadata: dict[str, Any] | None = None) -> str:  # fmt: skip
    """A llama.cpp model's block for `models:`, written the way the user's own models are: one option per line of
    the `cmd`, the metadata llama-swap passes on to the hub's catalog."""
    layers = "--fit on" if gpu_layers == "auto" else f"-ngl {99 if gpu_layers == 'all' else int(gpu_layers)}"
    lines = [f"  {quoted(model_id)}:", f"    name: {quoted(name)}", f"    description: {quoted(description)}"]
    if ttl:
        lines.append(f"    ttl: {ttl}")
    lines += ["    cmd: |", f"      {server}", f"      -m {quoted(model.replace(os.sep, '/'))}"]
    if mmproj:
        lines.append(f"      --mmproj {quoted(mmproj.replace(os.sep, '/'))}" + ("" if mmproj_on_gpu
                                                                             else " --no-mmproj-offload"))  # fmt: skip
    lines += [
        f"      {layers} -fa on -c {context} -ctk {cache_type} -ctv {cache_type} -np 1",
        "      --jinja",
        "      --host 127.0.0.1 --port ${PORT}",
        "    checkEndpoint: /health",
        "    metadata:",
        "      engine: llama.cpp",
        f"      context: {context}",
        f"      vision: {'true' if mmproj else 'false'}",
    ]
    for key, value in (metadata or {}).items():
        lines.append(f"      {key}: {quoted(str(value))}")
    return "\n".join(lines)


def strata_block(model_id: str, *, name: str, description: str, command: list[str], profile: str, env: list[str],
                 context: int, ttl: int = 0, metadata: dict[str, Any] | None = None) -> str:  # fmt: skip
    """(45.2в) A model of AFO's Strata: `serve --profile` of the run config Strata prepared, as the stand ran it under
    llama-swap (45.0) and the person's own Strata models are written; `env` - Strata's own folders and a PATH without
    another Strata (strata.serve_env), in single quotes: Windows' backslashes stay as they are."""
    program, script = (quoted(part.replace(os.sep, "/")) for part in command)
    lines = [f"  {quoted(model_id)}:", f"    name: {quoted(name)}", f"    description: {quoted(description)}"]
    if ttl:
        lines.append(f"    ttl: {ttl}")
    run = quoted(profile.replace(os.sep, "/"))
    lines += ["    cmd: |", f"      {program} {script} serve", f"      --profile {run}",
              "      --host 127.0.0.1 --port ${PORT}", "    env:"]  # fmt: skip
    lines += ["      - " + engines.single_quoted(entry) for entry in env]
    lines += ["    checkEndpoint: /health", "    metadata:", f"      engine: {runtimes.STRATA}",
              f"      context: {context}"]  # fmt: skip
    for key, value in (metadata or {}).items():
        lines.append(f"      {key}: {quoted(str(value))}")
    return "\n".join(lines)


def sd_block(model_id: str, *, name: str, description: str, server: str, files: dict[str, str], flags: list[str],
             metadata: dict[str, Any] | None = None) -> str:  # fmt: skip
    """A picture model's block (D55, 29.3): sd-server with its set of files (`--diffusion-model`, `--llm`, `--vae`…:
    the flag's name without its dashes -> the file) and its defaults; llama-swap waits for its list of models - it has
    no /health (29.1)."""
    lines = [f"  {quoted(model_id)}:", f"    name: {quoted(name)}", f"    description: {quoted(description)}",
             "    cmd: |", f"      {server}"]  # fmt: skip
    lines += [f"      --{flag} {quoted(path.replace(os.sep, '/'))}" for flag, path in files.items()]
    if flags:
        lines.append("      " + " ".join(flags))
    lines += ["      --listen-ip 127.0.0.1 --listen-port ${PORT}", "    checkEndpoint: /v1/models", "    metadata:",
              f"      engine: {SD_ENGINE}"]  # fmt: skip
    for key, value in (metadata or {}).items():
        lines.append(f"      {key}: {quoted(str(value))}")
    return "\n".join(lines)


def with_flags(text: str, model_id: str, flags: list[str]) -> str:
    """The config with a picture model's command given the flags (name, value, name, value…) it has none of
    («Стабилизация», 2026-11-20: room on the card for a video model installed before): after the flags on the line
    before `--listen-ip` - where `sd_block` writes them; a flag it has keeps its value; every other line as it was.
    The command as llama-swap reads it (_Cmd, ВО19): a flag named only in a comment line is not there, and the new
    ones stand in a line of the command, before its `\\`."""
    lines = text.splitlines()
    start, end = model_blocks(text)[model_id]
    cmd = _Cmd(lines, *_cmd_lines(lines, start, end))
    have = set(cmd.words())
    missing = [word for name, value in zip(flags[::2], flags[1::2], strict=True) if name not in have
               for word in (name, value)]  # fmt: skip
    if not missing:
        return text
    cmd.add(cmd.before("--listen-ip"), *missing)
    cmd.save()
    out = "\n".join(lines) + ("\n" if text.endswith("\n") else "")
    if set(model_blocks(out)) != set(model_blocks(text)):
        raise ConfigError(tr("правка задела другие модели — не записано"))
    return out


def _in_groups(lines: list[str], model_id: str) -> bool:
    """Whether a model is a member of a group: the top-level `groups:` (and `matrix:`), or llama-swap's own since v270,
    `routing:` (29.1) - a model gone from a group's members makes llama-swap refuse the config."""
    named = re.compile(rf"(?<![\w.-]){re.escape(model_id)}(?![\w.-])")  # a member: a list item or in [a, b]
    for key in ("groups", "matrix", "routing"):
        section = _section(lines, key)
        if section and any(named.search(line.split("#", 1)[0]) for line in lines[section[0] : section[1]]):
            return True
    return False


def add_model(text: str, model_id: str, block: str) -> str:
    """The config with a new model's block after the last model; every other line as it was."""
    if model_id in model_blocks(text):
        raise ConfigError(tr("модель {model} в config.yaml уже есть", model=model_id))
    lines = text.splitlines()
    section = _section(lines, "models")
    if section is None:
        raise ConfigError(tr("в config.yaml нет раздела models"))
    at = section[1]
    while at > section[0] and not lines[at - 1].strip():
        at -= 1
    tail = [""] if at < len(lines) else []
    lines[at:at] = ["", *block.splitlines(), *tail]
    out = "\n".join(lines) + "\n"
    if set(model_blocks(out)) != {*model_blocks(text), model_id}:
        raise ConfigError(tr("новая модель задела другие — не записано"))
    return out


def with_block(text: str, model_id: str, source: str) -> str:
    """The config with this model's lines as `source` has them (34.4: a change taken back while others changed the
    file meanwhile); a model gone from either - the config as it is."""
    blocks, theirs = model_blocks(text), model_blocks(source)
    if model_id not in blocks or model_id not in theirs:
        return text
    lines = text.splitlines()
    (start, end), (first, last) = blocks[model_id], theirs[model_id]
    lines[start:end] = source.splitlines()[first:last]
    out = "\n".join(lines) + ("\n" if text.endswith("\n") else "")
    if set(model_blocks(out)) != set(blocks):
        raise ConfigError(tr("правка задела другие модели — не записано"))
    return out


def rename_model(text: str, model_id: str, new_id: str, name: str) -> str:
    """The config with a model under a new id and name (36.1), its description saying the new name too; every other
    line as it was."""
    blocks = model_blocks(text)
    if model_id not in blocks:
        raise ConfigError(tr("в config.yaml нет модели {model}", model=model_id))
    if new_id in blocks:
        raise ConfigError(tr("модель {model} в config.yaml уже есть", model=new_id))
    lines = text.splitlines()
    if _in_groups(lines, model_id):
        raise ConfigError(tr("модель {model} входит в группу (groups:) — уберите её оттуда в config.yaml сами",
                             model=model_id))  # fmt: skip
    start, end = blocks[model_id]
    before = model_view(text, model_id)["name"]
    lines[start] = f"  {quoted(new_id)}:"
    for i in range(start + 1, end):
        if re.match(r"^\s{4}name:", lines[i]):
            lines[i] = f"    name: {quoted(name)}"
        elif re.match(r"^\s{4}description:", lines[i]):
            lines[i] = lines[i].replace(before, quoted(name)[1:-1], 1)
    out = "\n".join(lines) + ("\n" if text.endswith("\n") else "")
    if set(model_blocks(out)) != (set(blocks) - {model_id}) | {new_id}:
        raise ConfigError(tr("правка задела другие модели — не записано"))
    return out


def remove_model(text: str, model_id: str) -> str:
    """The config without this model's block (and the blank line before it)."""
    blocks = model_blocks(text)
    if model_id not in blocks:
        raise ConfigError(tr("в config.yaml нет модели {model}", model=model_id))
    lines = text.splitlines()
    if _in_groups(lines, model_id):
        raise ConfigError(tr("модель {model} входит в группу (groups:) — уберите её оттуда в config.yaml сами",
                             model=model_id))  # fmt: skip
    start, end = blocks[model_id]
    while start > 0 and not lines[start - 1].strip():
        start -= 1
    del lines[start:end]
    out = "\n".join(lines) + ("\n" if text.endswith("\n") else "")
    if set(model_blocks(out)) != set(blocks) - {model_id}:
        raise ConfigError(tr("удаление задело другие модели — не записано"))
    return out
