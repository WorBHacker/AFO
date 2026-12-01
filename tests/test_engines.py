"""The engines for a computer that has none yet (stage 10.2, D37, Q19): which llama.cpp build its graphics card wants,
which GitHub release holds it, the archives unpacked safely, and llama-swap's first config."""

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
                                               "why": "видеокарта AMD или Intel: сборка с Vulkan"}  # fmt: skip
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
    cuda = engines.pick_llama_cpp(releases, "cuda-13")
    assert cuda["tag"] == "b11946" and [a["name"] for a in cuda["assets"]] == [
        "llama-b11946-bin-win-cuda-13.4-x64.zip", "cudart-llama-bin-win-cuda-13.4-x64.zip"]  # fmt: skip
    assert cuda["assets"][0]["sha256"] == "a" * 64
    assert engines.pick_llama_cpp(releases, "cpu")["tag"] == "b11950"  # the newest that has it
    assert [a["name"] for a in engines.pick_llama_cpp(releases, "vulkan")["assets"]] == [
        "llama-b11946-bin-win-vulkan-x64.zip"]  # fmt: skip
    no_runtime = [release("b1", "llama-b1-bin-win-cuda-12.4-x64.zip")]
    assert engines.pick_llama_cpp(no_runtime, "cuda-12") is None  # useless without the CUDA runtime
    swap = engines.pick_llama_swap(release("v268", "llama-swap_268_linux_amd64.tar.gz",
                                           "llama-swap_268_windows_amd64.zip"))  # fmt: skip
    assert swap["tag"] == "v268" and swap["assets"][0]["name"] == "llama-swap_268_windows_amd64.zip"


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


def test_archives_unpack_inside_their_folder_and_the_first_config(tmp_path):
    good = tmp_path / "good.zip"
    with zipfile.ZipFile(good, "w") as zf:
        zf.writestr("llama-server.exe", b"MZ")
        zf.writestr("ggml-cuda.dll", b"MZ")
    folder = tmp_path / "engines" / "llama.cpp" / "b1-cuda-13"
    assert sorted(engines.unpack(good, folder)) == ["ggml-cuda.dll", "llama-server.exe"]
    assert engines.server_in(folder) == folder / "llama-server.exe"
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
