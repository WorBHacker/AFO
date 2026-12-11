"""The engines local models run on (stage 10.2, D37, Q19): a llama.cpp build and llama-swap, from their GitHub
releases, for a computer that has neither yet.

- llama.cpp publishes a build per commit, tagged `b<number>` and marked as a pre-release (`/releases/latest` is not
  one of them): the build AFO was checked on (`LLAMA_TAG`, 0.1.16 step 12а) is taken with the Windows archive for
  this computer - CUDA 13 or 12 for NVIDIA (with the CUDA runtime archive beside it), Vulkan for AMD and Intel, the
  processor's otherwise; gone from GitHub or without that archive - the newest `b…` release that has it. The newest
  one only when the person asks for it.
- llama-swap: its latest release's Windows archive.
- A Mac (M2.3): llama.cpp's one macOS arm64 archive - Metal and the processor in one program (the build «metal» or
  «cpu» says only where the models go) - and llama-swap's darwin arm64 one: tar.gz, unpacked with the programs' bit
  to run and the libraries' links, nothing leaving the folder; the programs are named without `.exe`.
- Each archive is checked against the sha256 GitHub publishes for it (`digest`), unpacked into a folder of its own
  (`<engines>/llama.cpp/b<number>-<build>`, `<engines>/llama-swap`), and llama-swap gets a config of its own that
  names llama-server in a macro - the installer (10.1) adds the models.
- stable-diffusion.cpp (pictures and videos, D55, 29.3): its sd-server, from the one release AFO was checked on - it
  publishes a build per commit, several a day, and some are broken (29.1); CUDA 12 for NVIDIA with its runtime
  beside it, Vulkan, the processor's. A Mac's (M3.1) - the build «metal»: the release's one macOS zip, Metal and the
  processor in one universal program, its sd-server without `.exe`; the zip's bit to run is kept (`unpack`). Into
  `<engines>/stable-diffusion.cpp/<tag>-<build>`.
"""

from __future__ import annotations

import os
import re
import shutil
import stat
import sys
import tarfile
import threading
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from common.i18n import tr

from . import hf

GITHUB_ENV = "LOCALCHAT_GITHUB_API"  # tests point it at a stand-in
GITHUB_API = "https://api.github.com"


def github_api() -> str:
    return hf.safe_base(os.environ.get(GITHUB_ENV), GITHUB_API)


LLAMA_CPP = "ggml-org/llama.cpp"
LLAMA_SWAP = "mostlygeek/llama-swap"
# the llama.cpp build AFO was checked on live (0.1.16, 12а): raised at each release, after the live check on the new
# one (TechDoc, «Выпуски»); several builds a day come out, and nobody ran AFO on them
LLAMA_TAG = "b11899"
ASSET = re.compile(r"^llama-(b\d+)-bin-win-(cuda-(\d+)\.(\d+)|vulkan|cpu)-x64\.zip$")
MAC_ASSET = re.compile(r"^llama-(b\d+)-bin-macos-arm64\.tar\.gz$")  # Metal and the processor, one program (M2.3)
MAC_BUILDS = ("metal", "cpu")
WINDOWS = sys.platform == "win32"
SYSTEM = "windows" if WINDOWS else "mac"  # whose archives are taken
SYSTEM_NAME = "Windows" if WINDOWS else "macOS"
SERVER = "llama-server.exe" if WINDOWS else "llama-server"  # the programs, as each system names them
SWAP = "llama-swap.exe" if WINDOWS else "llama-swap"
SD_CPP = "leejet/stable-diffusion.cpp"
SD_TAG = "master-1053-5a1ba5d"  # checked on 2026-11-07 (29.1, docs/visual.md §2a); a newer one after the same trials
SD_RUNTIME = "cudart-sd-bin-win-cu12-x64.zip"
# a Mac's (M3.1): one universal zip - Metal and the processor -, named by the macOS of the machine that built it
SD_MAC_ASSET = re.compile(r"^sd-master-([0-9a-f]{7})-bin-Darwin-macOS-[\d.]+-arm64\.zip$")
CONFIG = """# llama-swap: one OpenAI-compatible address (http://127.0.0.1:8080/v1) for every local model.
# Written by AFO's first-run wizard; models are added by {installer}. The model asked for is started,
# the one running before it stopped (one graphics card).

healthCheckTimeout: 600      # a large model's first load from disk can take minutes
startPort: 10001
globalTTL: 0                 # a model stays loaded until another one is asked for
logLevel: info

macros:
  llama_server: {server}

models:
"""


class EngineError(Exception):
    """A build cannot be found, fetched or unpacked; the message is for the window."""


async def github(http: httpx.AsyncClient, repo: str, path: str = "releases?per_page=30", *,
                 missing_ok: bool = False) -> Any:  # fmt: skip
    """GitHub's answer about a repository (its releases); `missing_ok` - None when there is none (404). Of the shape
    asked for (ВО93): a list of releases, or one release - a dict; another is said in words, as a page in its place."""
    try:
        wanted = {"Accept": "application/vnd.github+json", **hf.headers()}
        response = await http.get(f"{github_api()}/repos/{repo}/{path}", headers=wanted)
    except httpx.HTTPError as exc:
        raise EngineError(tr("нет связи с GitHub ({error})", error=exc.__class__.__name__)) from exc
    if response.status_code == 404 and missing_ok:
        return None
    if response.status_code != 200:
        if response.status_code == 403:
            raise EngineError(tr("GitHub ответил {status} — слишком много запросов, попробуйте через час",
                                 status=response.status_code))  # fmt: skip
        raise EngineError(tr("GitHub ответил {status}", status=response.status_code))
    try:
        found = response.json()
    except ValueError as exc:  # ВО33: a 200 that is a network's sign-in page, not GitHub's answer
        raise EngineError(tr("GitHub ответил не тем — похоже на страницу входа сети")) from exc
    if not isinstance(found, list if path.split("?", 1)[0] == "releases" else dict):
        raise EngineError(tr("GitHub ответил не тем — похоже на страницу входа сети"))
    return found


def _assets(release: Any) -> list[dict[str, Any]]:
    """(ВО93) A release's assets of their shape - a name and an address, words -; any other is passed over."""
    found = release.get("assets") if isinstance(release, dict) else None
    if not isinstance(found, list):
        return []
    return [a for a in found if isinstance(a, dict) and isinstance(a.get("name"), str)
            and isinstance(a.get("browser_download_url"), str)]  # fmt: skip


def _asset(asset: dict[str, Any]) -> dict[str, Any]:
    digest = str(asset.get("digest") or "")
    size = asset.get("size")
    return {"name": asset["name"], "url": asset["browser_download_url"],
            "size": size if isinstance(size, int) and not isinstance(size, bool) and size > 0 else 0,
            "sha256": digest.removeprefix("sha256:") if digest.startswith("sha256:") else None}  # fmt: skip


def pick_llama_cpp(releases: list[dict[str, Any]], build: str, *, system: str = "") -> dict[str, Any] | None:
    """The newest `b…` release with this build's archive: {tag, build, assets: [the archive, the CUDA runtime]}.
    `build`: cuda-13 | cuda-12 | vulkan | cpu on Windows; metal | cpu on a Mac - its one arm64 archive (M2.3).
    `system` - whose archives ('' - this one's)."""
    system = system or SYSTEM
    for release in releases:
        tag = release.get("tag_name") if isinstance(release, dict) else None  # (ВО93) one of another shape: passed
        if not isinstance(tag, str) or not re.fullmatch(r"b\d+", tag) or release.get("draft"):
            continue
        if system == "mac":
            archive = next((a for a in release.get("assets") or [] if (m := MAC_ASSET.match(a["name"]))
                            and m.group(1) == tag), None)  # fmt: skip
            if archive is not None and build in MAC_BUILDS:
                return {"tag": tag, "build": build, "assets": [_asset(archive)]}
            continue
        found = []
        for asset in _assets(release):
            match = ASSET.match(asset["name"])
            if not match or match.group(1) != tag:
                continue
            kind = match.group(2)
            if build.startswith("cuda-") and match.group(3) == build.removeprefix("cuda-"):
                found.append((int(match.group(4)), asset))
            elif kind == build:
                found.append((0, asset))
        if not found:
            continue
        minor, archive = max(found, key=lambda f: f[0])
        assets = [_asset(archive)]
        if build.startswith("cuda-"):
            runtime_name = f"cudart-llama-bin-win-cuda-{build.removeprefix('cuda-')}.{minor}-x64.zip"
            runtime = next((a for a in _assets(release) if a["name"] == runtime_name), None)
            if runtime is None:
                continue
            assets.append(_asset(runtime))
        return {"tag": tag, "build": build, "assets": assets}
    return None


def pick_llama_swap(release: dict[str, Any], *, system: str = "") -> dict[str, Any] | None:
    """llama-swap's archive for a system ('' - this one): Windows' zip, a Mac's darwin arm64 tar.gz (M2.3)."""
    system = system or SYSTEM
    wanted = (
        r"llama-swap_[\w.]+_windows_amd64\.zip" if system == "windows" else r"llama-swap_[\w.]+_darwin_arm64\.tar\.gz"
    )
    asset = next((a for a in _assets(release) if re.fullmatch(wanted, a["name"])), None)
    tag = release.get("tag_name") if isinstance(release, dict) else None
    return {"tag": tag if isinstance(tag, str) else "", "assets": [_asset(asset)]} if asset else None


def pick_sd_cpp(release: dict[str, Any], build: str) -> dict[str, Any] | None:
    """The pinned release's Windows archive for this build (cuda12 | vulkan | cpu) and, for CUDA, its runtime; a
    Mac's (metal, M3.1) - its one macOS zip: {tag, build, assets}; None when the release is another or lacks them."""
    if not isinstance(release, dict) or release.get("tag_name") != SD_TAG:
        return None
    if build == "metal":
        archive = next((a for a in _assets(release) if (m := SD_MAC_ASSET.match(a["name"]))
                        and m.group(1) == SD_TAG.rsplit("-", 1)[1]), None)  # fmt: skip
        return {"tag": SD_TAG, "build": build, "assets": [_asset(archive)]} if archive is not None else None
    named = {a["name"]: a for a in _assets(release)}
    archive = named.get(f"sd-master-{SD_TAG.rsplit('-', 1)[1]}-bin-win-{build}-x64.zip")
    runtime = named.get(SD_RUNTIME) if build == "cuda12" else None
    if archive is None or (build == "cuda12" and runtime is None):
        return None
    return {"tag": SD_TAG, "build": build, "assets": [_asset(a) for a in (archive, runtime) if a]}


async def sd_cpp_release(http: httpx.AsyncClient, build: str) -> dict[str, Any]:
    found = pick_sd_cpp(await github(http, SD_CPP, f"releases/tags/{SD_TAG}"), build)
    if found is None:
        raise EngineError(tr("в выпуске stable-diffusion.cpp {tag} нет сборки {build} для {system}", tag=SD_TAG,
                             build=build, system="macOS" if build == "metal" else "Windows"))  # fmt: skip
    return found


def sd_program(build: str) -> str:
    """sd-server as a build's archive names it: a Mac's (metal, M3.1) without `.exe`."""
    return "sd-server" if build == "metal" else "sd-server.exe"


def sd_server_in(folder: Path, build: str = "") -> Path:
    """sd-server in an unpacked stable-diffusion.cpp build - the program of that build's system."""
    program = sd_program(build)
    found = next(iter(sorted(folder.rglob(program), key=lambda p: len(p.parts))), None)
    if found is None:
        raise EngineError(tr("в {folder} нет {program}", folder=folder, program=program))
    return found


async def llama_cpp_release(http: httpx.AsyncClient, build: str, *, newest: bool = False) -> dict[str, Any]:
    """The llama.cpp build to put: {tag, build, assets, checked}. The one AFO was checked on (`LLAMA_TAG`); it gone
    from GitHub or without this build's archive - the newest that has it, `checked` false. `newest` - the newest of
    the latest releases (the person asked for it)."""
    if not newest:
        release = await github(http, LLAMA_CPP, f"releases/tags/{LLAMA_TAG}", missing_ok=True)
        found = pick_llama_cpp([release], build) if release else None
        if found is not None:
            return {**found, "checked": True}
    found = pick_llama_cpp(await github(http, LLAMA_CPP), build)
    if found is None:
        raise EngineError(tr("в последних выпусках llama.cpp нет сборки {build} для {system}", build=build,
                             system=SYSTEM_NAME))  # fmt: skip
    return {**found, "checked": found["tag"] == LLAMA_TAG}


async def llama_swap_release(http: httpx.AsyncClient) -> dict[str, Any]:
    found = pick_llama_swap(await github(http, LLAMA_SWAP, "releases/latest"))
    if found is None:
        raise EngineError(tr("в последнем выпуске llama-swap нет архива для {system}", system=SYSTEM_NAME))
    return found


def unpack(archive: Path, folder: Path) -> list[str]:
    """The archive's files into the folder (blocking); a name that would leave the folder is refused. A Mac's tar.gz
    (M2.3) - each file's bit to run kept, links among the libraries kept: one that leads out of the folder, a device
    or another odd member is refused before anything is written. A zip made on Unix (sd.cpp's for a Mac, M3.1) keeps
    its programs' bit to run off Windows - `zipfile` writes none."""
    folder.mkdir(parents=True, exist_ok=True)
    if archive.name.endswith((".tar.gz", ".tgz")):
        return _untar(archive, folder)
    root = folder.resolve()
    with zipfile.ZipFile(archive) as zf:
        for name in zf.namelist():
            target = (folder / name).resolve()
            if not target.is_relative_to(root):
                raise EngineError(tr("в архиве {archive} файл вне папки: {name}", archive=archive.name, name=name))
        zf.extractall(folder)
        if os.name != "nt":
            _keep_programs(zf, folder)
        return zf.namelist()


def _keep_programs(zf: zipfile.ZipFile, folder: Path) -> None:
    """A Unix maker's programs (its owner's bit to run) - the bit to run again; nothing else of the modes is taken."""
    for member in zf.infolist():
        mode = member.external_attr >> 16
        if member.create_system == 3 and stat.S_ISREG(mode) and mode & stat.S_IXUSR:
            path = folder / member.filename
            path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _untar(archive: Path, folder: Path) -> list[str]:
    try:
        with tarfile.open(archive, "r:gz") as tf:
            members = tf.getmembers()
            for member in members:  # all judged first: nothing written from an archive that has a bad one
                try:
                    tarfile.data_filter(member, str(folder))
                except tarfile.FilterError as exc:
                    raise EngineError(tr("в архиве {archive} файл вне папки: {name}", archive=archive.name,
                                         name=member.name)) from exc  # fmt: skip
            tf.extractall(folder, filter="data")  # the owner's bits as they are: a program stays one to run
    except (tarfile.TarError, EOFError) as exc:
        raise EngineError(tr("архив {archive} не читается: {error}", archive=archive.name, error=exc)) from exc
    return [m.name for m in members]


def fetch(assets: list[dict[str, Any]], downloads: Path, folder: Path, *, report: Callable[[int, int], None],
          cancel: threading.Event) -> None:  # fmt: skip
    """Each archive downloaded (sha256 checked - an archive GitHub gives none for is refused) and unpacked into
    `folder` (blocking: in a thread)."""
    missing = [a["name"] for a in assets if not a.get("sha256")]
    if missing:  # without it a changed or broken file would be run (D46): as ripgrep, nothing is put in
        raise EngineError(tr("GitHub не дал контрольную сумму для {files}: без неё программа не ставится — "
                             "попробуйте позже или выберите другую сборку", files=", ".join(missing)))  # fmt: skip
    total = sum(a["size"] for a in assets)
    base = 0
    downloads.mkdir(parents=True, exist_ok=True)
    for asset in assets:
        dest = downloads / asset["name"]
        if not (dest.exists() and dest.stat().st_size == asset["size"]):
            hf.download(asset["url"], dest, size=asset["size"], sha256=asset["sha256"], token=None,
                        report=lambda n, b=base: report(b + n, total), cancel=cancel)  # fmt: skip
        base += asset["size"]
        unpack(dest, folder)


def running_build(server: Path) -> dict[str, str] | None:
    """Which llama.cpp build a llama-server is - its tag (b<number>, from its folder) and kind (by the libraries
    beside it: CUDA 13 or 12, Vulkan, the processor's; a Mac's with Metal, M2.3); None when it is not there."""
    if not server.is_file():
        return None
    tag = next((m.group(1) for part in reversed(server.parent.parts) if (m := re.match(r"^(b\d+)", part))), "")
    names = {p.name.lower() for p in server.parent.iterdir()}
    if any(n.startswith("ggml-cuda") for n in names):
        build = "cuda-12" if any(re.match(r"(cudart|cublas)64_12", n) for n in names) else "cuda-13"
    elif any(n.startswith("ggml-vulkan") for n in names):
        build = "vulkan"
    elif any(n.startswith("libggml-metal") for n in names):
        build = "metal"
    else:
        build = "cpu"
    return {"tag": tag, "build": build}


def newer(latest: str, current: str) -> bool:
    numbers = [int(t[1:]) if re.fullmatch(r"b\d+", t or "") else -1 for t in (latest, current)]
    return numbers[0] > numbers[1] >= 0


def build_state(current: str, checked: str) -> str:
    """The running build against the one AFO was checked on (12а): checked | older | newer | unknown (its tag is not
    read - a folder without `b<number>`)."""
    if not re.fullmatch(r"b\d+", current or ""):
        return "unknown"
    if current == checked:
        return "checked"
    return "older" if newer(checked, current) else "newer"


def advice(server: Path | None) -> str:
    """Where a build with what this llama.cpp lacks is got (12д), by its number against the checked one: older - the
    checked one («Обновить движок»); the checked one or newer - the newest («Поставить самую новую»); a build whose
    number is not known - the wizard. Blocking: a look at the build's folder. In the window's words (DirectorIssues
    193): the advice stands in the models' sheet - «версия движка», no build number (the wizard says it under
    «Подробнее»)."""
    running = running_build(server) if server else None
    state = build_state((running or {}).get("tag", ""), LLAMA_TAG)
    if state == "older":
        return tr("поставьте проверенную версию движка: «Обновить движок» в «Первом запуске»")
    if state in ("checked", "newer"):
        return tr("нужна версия движка новее: «Поставить самую новую» в «Первом запуске»")
    return tr("обновите движок в «Первом запуске»")


def server_in(folder: Path) -> Path:
    """llama-server in an unpacked build (at its top or one folder down: a Mac's archive keeps it in `llama-b…`)."""
    found = next(iter(sorted((p for p in folder.rglob(SERVER) if p.is_file()), key=lambda p: len(p.parts))), None)
    if found is None:
        raise EngineError(tr("в {folder} нет {program}", folder=folder, program=SERVER))
    return found


def swap_in(folder: Path) -> Path:
    """llama-swap's program in its unpacked archive (at its top: goreleaser packs no folder)."""
    found = next(iter(sorted((p for p in folder.rglob(SWAP) if p.is_file()), key=lambda p: len(p.parts))), None)
    if found is None:
        raise EngineError(tr("в архиве llama-swap нет {program} ({folder})", program=SWAP, folder=folder))
    return found


def single_quoted(value: str) -> str:
    """A YAML single-quoted scalar: the value as it is - a Windows path's backslashes, double quotes - with each `'`
    doubled (the audit of internal errors, ВО22: a lone one, from the profile of a user named O'Brien, made the
    config no YAML at all - llama-swap did not start). `llama_config.macros` reads it back as one."""
    return "'" + value.replace("'", "''") + "'"


def macro_of(server: Path) -> str:
    """The value of a macro that names a program: its path in double quotes - spaces in it - inside single ones."""
    return single_quoted('"' + str(server).replace("\\", "/") + '"')


def write_config(path: Path, server: Path) -> None:
    """llama-swap's first config: no models yet, llama-server in the macro the installer looks for. An existing
    config is never overwritten."""
    if path.exists():
        raise EngineError(tr("{path} уже есть — его не трогаю", path=path))
    path.parent.mkdir(parents=True, exist_ok=True)
    text = CONFIG.format(server=macro_of(server), installer=tr("«Установка моделей»"))
    path.write_bytes(text.encode("utf-8"))


def remove_tree(folder: Path) -> None:
    shutil.rmtree(folder, ignore_errors=True)
