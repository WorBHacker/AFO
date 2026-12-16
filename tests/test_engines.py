"""The engines for a computer that has none yet (stage 10.2, D37, Q19): which llama.cpp build its graphics card wants,
which GitHub release holds it, the archives unpacked safely, and llama-swap's first config."""

import io
import os
import stat
import subprocess
import sys
import tarfile
import zipfile
from datetime import datetime

import pytest

from common.hardware import build_for
from common.paths import DataPaths
from hub import diagnostics, engines, hf
from hub import llama_config as lc


def release(tag, *names, draft=False):
    return {"tag_name": tag, "draft": draft, "assets": [
        {"name": n, "browser_download_url": f"https://github.com/x/{n}", "size": 10, "digest": "sha256:" + "a" * 64}
        for n in names]}  # fmt: skip


def test_the_build_a_graphics_card_wants():
    rtx = {"name": "RTX 5080", "vendor": "nvidia", "vram_gib": 15.9}
    igpu = {"name": "Intel(R) Graphics", "vendor": "intel", "vram_gib": 2.0}
    radeon = {"name": "Radeon RX 9070", "vendor": "amd", "vram_gib": 16.0}
    assert build_for([rtx, igpu], {"cuda": 13030})["build"] == "cuda-13"
    assert build_for([rtx], {"cuda": 12080})["build"] == "cuda-12"
    assert build_for([rtx], None)["build"] == "vulkan"  # the driver did not answer
    assert build_for([radeon, igpu], None) == {"build": "vulkan", "card": "Radeon RX 9070",
                                               "why": "видеокарта AMD или Intel: сборка с Vulkan",
                                               "options": {"cuda-13": "нужна видеокарта NVIDIA",
                                                           "cuda-12": "нужна видеокарта NVIDIA", "vulkan": "",
                                                           "cpu": ""}}  # fmt: skip
    assert build_for([igpu], None)["build"] == "cpu"  # an integrated card sharing 2 GB of RAM: no faster
    assert build_for([], None)["build"] == "cpu"


def test_the_release_that_holds_the_build():
    releases = [
        {"tag_name": "v0.7.0", "assets": []},  # not a build
        release("b11950", "llama-b11950-bin-win-cpu-x64.zip"),  # the CUDA archives are not up yet
        release("b11946", "llama-b11946-bin-win-cuda-12.4-x64.zip", "llama-b11946-bin-win-cuda-13.4-x64.zip",
                "llama-b11946-bin-win-cuda-13.4-arm64.zip", "cudart-llama-bin-win-cuda-13.4-x64.zip",
                "cudart-llama-bin-win-cuda-12.4-x64.zip", "llama-b11946-bin-win-vulkan-x64.zip"),
    ]  # fmt: skip
    cuda = engines.pick_llama_cpp(releases, "cuda-13", system="windows")  # Windows' archives on each system
    assert cuda["tag"] == "b11946" and [a["name"] for a in cuda["assets"]] == [
        "llama-b11946-bin-win-cuda-13.4-x64.zip", "cudart-llama-bin-win-cuda-13.4-x64.zip"]  # fmt: skip
    assert cuda["assets"][0]["sha256"] == "a" * 64
    assert engines.pick_llama_cpp(releases, "cpu", system="windows")["tag"] == "b11950"  # the newest that has it
    assert [a["name"] for a in engines.pick_llama_cpp(releases, "vulkan", system="windows")["assets"]] == [
        "llama-b11946-bin-win-vulkan-x64.zip"]  # fmt: skip
    no_runtime = [release("b1", "llama-b1-bin-win-cuda-12.4-x64.zip")]
    assert engines.pick_llama_cpp(no_runtime, "cuda-12", system="windows") is None  # useless without the CUDA runtime
    swap = engines.pick_llama_swap(release("v268", "llama-swap_268_linux_amd64.tar.gz",
                                           "llama-swap_268_windows_amd64.zip"), system="windows")  # fmt: skip
    assert swap["tag"] == "v268" and swap["assets"][0]["name"] == "llama-swap_268_windows_amd64.zip"


def test_a_macs_release_is_its_one_arm64_archive():
    """M2.3: llama.cpp gives a Mac one arm64 archive - Metal and the processor in one program: both builds take it;
    a CUDA or Vulkan build is none of a Mac's. llama-swap's is its darwin arm64 tar.gz, not the Intel one."""
    releases = [
        release("b11950", "llama-b11950-bin-win-cpu-x64.zip"),  # the Mac's archive is not up yet
        release("b11946", "llama-b11946-bin-macos-x64.tar.gz", "llama-b11946-bin-macos-arm64.tar.gz",
                "llama-b11946-bin-win-vulkan-x64.zip", "llama-b11946-xcframework.zip"),
    ]  # fmt: skip
    metal = engines.pick_llama_cpp(releases, "metal", system="mac")
    assert metal["tag"] == "b11946" and metal["build"] == "metal"
    assert [a["name"] for a in metal["assets"]] == ["llama-b11946-bin-macos-arm64.tar.gz"]
    assert metal["assets"][0]["sha256"] == "a" * 64
    assert engines.pick_llama_cpp(releases, "cpu", system="mac")["assets"] == metal["assets"]
    assert engines.pick_llama_cpp(releases, "vulkan", system="mac") is None
    assert engines.pick_llama_cpp(releases, "metal", system="windows") is None
    assert engines.pick_llama_cpp([release("b2", "llama-b1-bin-macos-arm64.tar.gz")], "metal", system="mac") is None
    swap = engines.pick_llama_swap(release("v279", "llama-swap_279_darwin_amd64.tar.gz",
                                           "llama-swap_279_darwin_arm64.tar.gz", "llama-swap_279_windows_amd64.zip"),
                                   system="mac")  # fmt: skip
    assert swap["tag"] == "v279" and [a["name"] for a in swap["assets"]] == ["llama-swap_279_darwin_arm64.tar.gz"]
    assert engines.pick_llama_swap(release("v279", "llama-swap_279_windows_amd64.zip"), system="mac") is None


def tar_gz(path, members):
    """A tar.gz as llama.cpp's and llama-swap's release jobs pack one: (name, kind, data or a link's target, mode)."""
    with tarfile.open(path, "w:gz") as tf:
        for name, kind, data, mode in members:
            info = tarfile.TarInfo(name)
            info.mode = mode
            if kind == "dir":
                info.type = tarfile.DIRTYPE
                tf.addfile(info)
            elif kind in ("symlink", "hardlink"):
                info.type = tarfile.SYMTYPE if kind == "symlink" else tarfile.LNKTYPE
                info.linkname = data
                tf.addfile(info)
            elif kind == "device":
                info.type = tarfile.CHRTYPE
                tf.addfile(info)
            else:
                info.size = len(data)
                tf.addfile(info, io.BytesIO(data))
    return path


MAC_BUILD = [
    ("llama-b1", "dir", None, 0o755),
    ("llama-b1/llama-server", "file", b"\xcf\xfa\xed\xfe", 0o755),
    ("llama-b1/libggml-metal.0.dylib", "file", b"\xcf\xfa\xed\xfe", 0o644),
    ("llama-b1/libggml-metal.dylib", "symlink", "libggml-metal.0.dylib", 0o755),
    ("llama-b1/LICENSE", "file", b"MIT", 0o644),
]


@pytest.mark.skipif(sys.platform == "win32", reason="a Mac's archive: its links and its bit to run are not Windows'")
def test_a_macs_archive_keeps_its_programs_bit_and_its_libraries_links(tmp_path):
    """M2.3: llama.cpp's macOS archive keeps its files in `llama-b…/`, its libraries behind links: llama-server comes
    out a program to run, the links as links (inside the folder), and running_build sees the Metal build."""
    archive = tar_gz(tmp_path / "llama-b1-bin-macos-arm64.tar.gz", MAC_BUILD)
    folder = tmp_path / "engines" / "llama.cpp" / "b1-metal"
    names = engines.unpack(archive, folder)
    assert "llama-b1/llama-server" in names
    server = folder / "llama-b1" / "llama-server"
    assert os.access(server, os.X_OK) and not os.access(folder / "llama-b1" / "LICENSE", os.X_OK)
    link = folder / "llama-b1" / "libggml-metal.dylib"
    assert (
        link.is_symlink() and os.readlink(link) == "libggml-metal.0.dylib" and link.read_bytes() == b"\xcf\xfa\xed\xfe"
    )
    if sys.platform == "darwin":
        assert engines.server_in(folder) == server  # one folder down, as the archive keeps it
    assert engines.running_build(server) == {"tag": "b1", "build": "metal"}
    program = [("llama-swap", "file", b"\xcf\xfa\xed\xfe", 0o755), ("LICENSE.md", "file", b"MIT", 0o644)]
    swap = tar_gz(tmp_path / "llama-swap_279_darwin_arm64.tar.gz", program)
    assert sorted(engines.unpack(swap, tmp_path / "swap")) == ["LICENSE.md", "llama-swap"]
    assert os.access(tmp_path / "swap" / "llama-swap", os.X_OK)
    if sys.platform == "darwin":
        assert engines.swap_in(tmp_path / "swap") == tmp_path / "swap" / "llama-swap"


@pytest.mark.parametrize(
    "bad",
    [("../outside.txt", "file", b"x", 0o644), ("llama-b1/evil", "symlink", "../../outside.txt", 0o755),
     ("llama-b1/evil", "symlink", "/etc/passwd", 0o755), ("llama-b1/evil", "hardlink", "../../outside.txt", 0o644),
     ("llama-b1/tty", "device", None, 0o644)],
    ids=["a name above", "a link out", "a link to the root", "a hard link out", "a device"],
)  # fmt: skip
def test_a_tar_member_that_leaves_the_folder_refuses_the_whole_archive(tmp_path, bad):
    """M2.3: a member that would be written outside the folder, a link that leads out of it, a device - the archive
    is refused before a file of it is written (the good ones before the bad one too)."""
    archive = tar_gz(tmp_path / "llama-b1-bin-macos-arm64.tar.gz", [*MAC_BUILD, bad])
    folder = tmp_path / "engines" / "llama.cpp" / "b1-metal"
    with pytest.raises(engines.EngineError, match="вне папки"):
        engines.unpack(archive, folder)
    assert list(folder.iterdir()) == [] and not (tmp_path / "engines" / "outside.txt").exists()


def test_a_broken_tar_gz_is_said_so(tmp_path):
    archive = tmp_path / "llama-b1-bin-macos-arm64.tar.gz"
    archive.write_bytes(b"\x1f\x8b\x08\x00broken")
    with pytest.raises(engines.EngineError, match="не читается"):
        engines.unpack(archive, tmp_path / "x")
    swap = tar_gz(tmp_path / "llama-swap_279_darwin_arm64.tar.gz", [("README.md", "file", b"#", 0o644)])
    engines.unpack(swap, tmp_path / "swap")
    with pytest.raises(engines.EngineError, match=engines.SWAP):
        engines.swap_in(tmp_path / "swap")


def test_the_picture_engines_pinned_build():
    """29.3 (D55): stable-diffusion.cpp's build AFO was checked on (29.1) - not its newest: it publishes several a day,
    and some are broken. CUDA comes with its runtime; Vulkan and the processor's alone."""
    sha = engines.SD_TAG.rsplit("-", 1)[1]
    pinned = release(engines.SD_TAG, f"sd-master-{sha}-bin-win-cuda12-x64.zip", "cudart-sd-bin-win-cu12-x64.zip",
                     f"sd-master-{sha}-bin-win-vulkan-x64.zip", f"sd-master-{sha}-bin-win-cpu-x64.zip",
                     f"sd-master-{sha}-bin-win-rocm-10.1.0-x64.zip",
                     f"sd-master-{sha}-bin-Linux-Ubuntu-26.04-x86_64.zip")  # fmt: skip
    cuda = engines.pick_sd_cpp(pinned, "cuda12")
    assert cuda["tag"] == engines.SD_TAG and [a["name"] for a in cuda["assets"]] == [
        f"sd-master-{sha}-bin-win-cuda12-x64.zip", "cudart-sd-bin-win-cu12-x64.zip"]  # fmt: skip
    assert [a["name"] for a in engines.pick_sd_cpp(pinned, "vulkan")["assets"]] == [
        f"sd-master-{sha}-bin-win-vulkan-x64.zip"]  # fmt: skip
    assert [a["name"] for a in engines.pick_sd_cpp(pinned, "cpu")["assets"]] == [f"sd-master-{sha}-bin-win-cpu-x64.zip"]
    assert engines.pick_sd_cpp(release(engines.SD_TAG, f"sd-master-{sha}-bin-win-cuda12-x64.zip"), "cuda12") is None
    assert engines.pick_sd_cpp(release("master-1060-0000000", "sd-master-0000000-bin-win-cpu-x64.zip"), "cpu") is None


def test_a_macs_picture_engine_is_its_one_arm64_zip():
    """M3.1: stable-diffusion.cpp's macOS archive on the pinned tag - Metal and the processor in one program, named by
    the macOS of the machine that built it (it drifts from release to release), no runtime beside it; its sd-server
    has no `.exe`. The build «metal» says it is a Mac's: data, not this system's name (M2.2)."""
    sha = engines.SD_TAG.rsplit("-", 1)[1]
    mac = f"sd-master-{sha}-bin-Darwin-macOS-26.7.2-arm64.zip"
    pinned = release(engines.SD_TAG, "sd-master-0000000-bin-Darwin-macOS-27.0-arm64.zip",
                     f"sd-master-{sha}-bin-win-cpu-x64.zip", mac)  # fmt: skip
    found = engines.pick_sd_cpp(pinned, "metal")
    assert (found["tag"], found["build"], [a["name"] for a in found["assets"]]) == (engines.SD_TAG, "metal", [mac])
    assert engines.pick_sd_cpp(release(engines.SD_TAG, f"sd-master-{sha}-bin-win-cpu-x64.zip"), "metal") is None
    assert [a["name"] for a in engines.pick_sd_cpp(pinned, "cpu")["assets"]] == [f"sd-master-{sha}-bin-win-cpu-x64.zip"]
    assert engines.sd_program("metal") == "sd-server" and engines.sd_program("cuda12") == "sd-server.exe"


@pytest.mark.skipif(sys.platform == "win32", reason="a program's bit to run: Windows has none")
def test_a_zip_made_on_a_mac_keeps_its_programs_bit(tmp_path):
    """M3.1: sd.cpp's Mac archive is a zip - and `zipfile` writes every file without the bit to run its Unix maker
    kept in it: sd-server would not start («Permission denied»). A program made on Unix comes out one to run; a
    file not one to run there, or one from an archive made on Windows, stays as it is."""
    archive = tmp_path / "sd.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        for name, system, mode, data in (("sd-server", 3, 0o755, b"#!/bin/sh\necho drawn\n"),
                                         ("LICENSE.txt", 3, 0o644, b"MIT"),
                                         ("start-server.bat", 0, 0o755, b"#!/bin/sh\necho no\n")):  # fmt: skip
            member = zipfile.ZipInfo(name)
            member.create_system, member.external_attr = system, (stat.S_IFREG | mode) << 16
            zf.writestr(member, data)
    folder = tmp_path / "engines" / "stable-diffusion.cpp" / "master-1-metal"
    engines.unpack(archive, folder)
    server = engines.sd_server_in(folder, "metal")
    assert server == folder / "sd-server"
    assert subprocess.run([server], capture_output=True, text=True, timeout=30).stdout == "drawn\n"  # it runs
    assert not os.access(folder / "LICENSE.txt", os.X_OK) and not os.access(folder / "start-server.bat", os.X_OK)
    with pytest.raises(engines.EngineError, match=r"sd-server\.exe"):
        engines.sd_server_in(folder, "cuda12")  # a Windows build's program is another


def test_archives_unpack_inside_their_folder_and_the_first_config(tmp_path):
    good = tmp_path / "good.zip"
    with zipfile.ZipFile(good, "w") as zf:
        zf.writestr(engines.SERVER, b"MZ")  # llama-server.exe on Windows; a Mac's is named without .exe (M2.3)
        zf.writestr("ggml-cuda.dll", b"MZ")
    folder = tmp_path / "engines" / "llama.cpp" / "b1-cuda-13"
    assert sorted(engines.unpack(good, folder)) == sorted(["ggml-cuda.dll", engines.SERVER])
    assert engines.server_in(folder) == folder / engines.SERVER
    evil = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil, "w") as zf:
        zf.writestr("../../outside.txt", b"x")
    with pytest.raises(engines.EngineError, match="вне папки"):
        engines.unpack(evil, tmp_path / "x")
    assert not (tmp_path / "outside.txt").exists()

    config = tmp_path / "engines" / "llama-swap" / "config.yaml"
    engines.write_config(config, folder / "llama-server.exe")
    text = config.read_text(encoding="utf-8")
    assert lc.model_blocks(text) == {} and lc.server_command(text) == "${llama_server}"
    assert lc.macros(text)["llama_server"].endswith('b1-cuda-13/llama-server.exe"')
    with pytest.raises(engines.EngineError, match="не трогаю"):
        engines.write_config(config, folder / "llama-server.exe")


def test_an_archive_without_its_sha256_is_not_put_in(tmp_path):
    """The audit (D46): a release GitHub gave no digest for is refused, as ripgrep's is - nothing is downloaded."""
    asset = {"name": "llama-b1-bin-win-cpu-x64.zip", "url": "https://github.com/x/a.zip", "size": 10, "sha256": None}
    with pytest.raises(engines.EngineError, match="контрольную сумму"):
        engines.fetch([asset], tmp_path / "dl", tmp_path / "engine", report=lambda n, t: None, cancel=None)
    assert not (tmp_path / "dl").exists()


@pytest.mark.parametrize(
    ("override", "used"),
    [(None, "https://huggingface.co"), ("https://mirror.example/", "https://mirror.example"),
     ("http://127.0.0.1:9001", "http://127.0.0.1:9001"), ("http://mirror.example", "https://huggingface.co"),
     ("ftp://x", "https://huggingface.co")],
)  # fmt: skip
def test_download_addresses_from_the_environment_are_https_or_this_computer(override, used):
    assert hf.safe_base(override, "https://huggingface.co") == used


def yaml_reads(text: str, key: str) -> str:
    """The value of the line `key: '…'` as a YAML reader takes a single-quoted scalar (PyYAML is not among the
    project's packages; the same text was read by it once, by hand): `''` inside is one `'`, a lone `'` ends it, and
    only a comment may follow - anything else it refuses («expected <block end>, but found '<scalar>'»), and
    llama-swap does not start."""
    line = next(line for line in text.splitlines() if line.strip().startswith(f"{key}:"))
    value = line.split(":", 1)[1].strip()
    assert value.startswith("'"), line
    out, at = [], 1
    while True:
        end = value.find("'", at)
        assert end != -1, f"not YAML: {line!r} - the quote is never closed"
        out.append(value[at:end])
        if value[end + 1 : end + 2] != "'":
            break
        out.append("'")
        at = end + 2
    rest = value[end + 1 :].strip()
    assert not rest or rest.startswith("#"), f"not YAML: {line!r} - after the closing quote comes {rest!r}"
    return "".join(out)


def test_an_apostrophe_in_the_engines_folder_leaves_the_first_config_valid(tmp_path):
    """The audit of internal errors, ВО22: the wizard's config has llama-server's path inside YAML single quotes, and
    the profile of a user named O'Brien put a lone `'` there - llama-swap did not read the file and did not start.
    Now it is doubled, as YAML asks, and the hub reads it back as one: the program it looks for is the one there."""
    assert yaml_reads("  a: 'it''s'   # ok", "a") == "it's"  # the reader itself: YAML's own doubling
    with pytest.raises(AssertionError, match="not YAML"):
        yaml_reads("  a: 'it's'", "a")
    server = tmp_path / "O'Brien" / "engines" / "llama.cpp" / "b1-cpu" / "llama-server.exe"
    server.parent.mkdir(parents=True)
    server.write_bytes(b"MZ")
    config = tmp_path / "O'Brien" / "engines" / "llama-swap" / "config.yaml"
    engines.write_config(config, server)
    text = config.read_text(encoding="utf-8")
    assert yaml_reads(text, "llama_server") == f'"{server.as_posix()}"'  # the old code: «not YAML»
    assert lc.macros(text)["llama_server"] == f'"{server.as_posix()}"'
    assert lc.server_of(text) == server and lc.server_of(text).is_file()
    # a model's command gets the macro's value as llama-swap puts it there: the program with one apostrophe
    block = lc.model_block("a", name="A", description="", server=lc.server_command(text), model="a.gguf",
                           context=4096, gpu_layers="auto")  # fmt: skip
    command = lc.model_view(lc.add_model(text, "a", block), "a")["command"]
    assert lc.arguments(command)[0] == server.as_posix()
    # the next build's path over it (the update): the whole value goes, doubled quote and all
    newer = server.parents[1] / "b2-cpu" / "llama-server.exe"
    updated = lc.set_macro(text, "llama_server", engines.macro_of(newer))
    assert yaml_reads(updated, "llama_server") == f'"{newer.as_posix()}"' and lc.server_of(updated) == newer
    assert updated.replace("b2-cpu", "b1-cpu") == text
    # what `strata_block` wrote before is written by the same function: an entry of `env` with an apostrophe
    strata = lc.strata_block("s", name="S", description="", command=["python.exe", "strata.py"], profile="p.yaml",
                             env=["HF_HOME=C:\\Users\\O'Brien\\hf"], context=4096)  # fmt: skip
    assert "      - 'HF_HOME=C:\\Users\\O''Brien\\hf'" in strata.splitlines()
    assert engines.single_quoted("it's") == "'it''s'"


def test_the_utf8_mark_is_not_the_configs_text_and_a_write_keeps_it(tmp_path, monkeypatch):
    """The audit of internal errors, ВО23: a config saved by PowerShell 5.1 or the old Notepad begins with the UTF-8
    mark (BOM). It is not a letter of the first line: `read` and `shown` give the text without it - every reader of
    the config goes through them - and `write` begins the file with it again when the file it replaces had one; a
    file without it gets none, a text that has one gets no second, and `restore` puts the copy back byte for byte."""
    mark = b"\xef\xbb\xbf"
    text = 'models:\n  "a":\n    cmd: |\n      llama-server -m a.gguf\n'
    path = tmp_path / "config.yaml"
    path.write_bytes(mark + text.encode("utf-8"))
    assert lc.read(path) == text  # the old code: '\ufeff' before `models:` - «в config.yaml нет раздела models»
    assert lc.shown(path) == (text, "") and set(lc.model_blocks(lc.read(path))) == {"a"}
    new = text.replace("a.gguf", "b.gguf")
    backup = lc.write(path, new, now=datetime(2026, 1, 1, 0, 0, 1))
    assert backup.read_bytes() == mark + text.encode("utf-8")  # the copy: the file as it was
    assert path.read_bytes() == mark + new.encode("utf-8") and lc.read(path) == new
    assert lc.fingerprint(lc.read(path)) == lc.fingerprint(new)  # a writer knows its own write by this
    lc.write(path, "\ufeff" + text, now=datetime(2026, 1, 1, 0, 0, 2))  # a text with the mark: no second one
    assert path.read_bytes() == mark + text.encode("utf-8")
    lc.restore(path, backup)
    assert path.read_bytes() == backup.read_bytes()

    plain = tmp_path / "plain" / "config.yaml"  # no mark: none comes
    plain.parent.mkdir()
    plain.write_bytes(text.encode("utf-8"))
    kept = lc.write(plain, new, now=datetime(2026, 1, 1, 0, 0, 3))
    assert plain.read_bytes() == new.encode("utf-8") and kept.read_bytes() == text.encode("utf-8")
    lc.write(plain, "\ufeff" + text, now=datetime(2026, 1, 1, 0, 0, 4))  # a copy's text with its mark (the window's
    assert plain.read_bytes() == mark + text.encode("utf-8")  # «Вернуть копию»): the mark comes with it
    lc.restore(plain, kept)
    assert plain.read_bytes() == text.encode("utf-8")  # the copy's bytes: no mark where the copy had none

    path.write_bytes(mark + "models:\n  # caf\xe9\n".encode("cp1252"))  # not UTF-8 after the mark
    seen, problem = lc.shown(path)
    assert seen.startswith("models:\n") and "\ufffd" in seen and "UTF-8" in problem  # shown all the same
    with pytest.raises(lc.ConfigError, match="UTF-8"):
        lc.read(path)
    assert not [p.name for p in tmp_path.rglob("*.part")]
    # the archive for support has the text as the hub shows it - of such a file too (it was an error out of it)
    monkeypatch.setenv(lc.CONFIG_ENV, str(path))
    with zipfile.ZipFile(diagnostics.report(DataPaths(tmp_path / "data").ensure(), [])) as zf:
        assert zf.read("llama-swap/config.yaml").decode("utf-8") == seen
