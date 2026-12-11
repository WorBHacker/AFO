"""Models already on this computer (step 15.1, D49): GGUF files on the drives, found in the background - the system's
own folders and links to other folders skipped, a model's parts one model, a vision projector with the model beside
it, Ollama's models through its manifests - listed, and added to llama-swap where they lie, without a copy; removing
such a model takes its config entry away and never its file."""

import json
import os
import struct
import sys
import threading
import time
from pathlib import Path

import pytest

from common import gguf
from hub import llama_config as lc
from hub import model_install as mi
from hub import model_scan
from tests.folder_link import folder_link
from tests.test_llama_config import FakeLlamaSwap
from tests.test_model_install import CONFIG, fake_hub, hub, tiny_gguf, wait_for  # noqa: F401 - the fixtures


def put(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def test_the_models_on_a_drive(tmp_path):
    root = tmp_path / "D"
    put(root / "models" / "Qwen3-8B-Q4_K_M.gguf", tiny_gguf(120_000))
    put(root / "models" / "deep" / "Big-Q8_0-00001-of-00002.gguf", tiny_gguf(100_000))
    put(root / "models" / "deep" / "Big-Q8_0-00002-of-00002.gguf", b"\1" * 100_000)
    put(root / "lmstudio" / "gemma-3-4b-it-Q4_K_M.gguf", tiny_gguf(110_000))
    put(root / "lmstudio" / "mmproj-gemma-3-4b-it-F16.gguf", tiny_gguf(60_000))
    put(root / "small" / "vocab.gguf", tiny_gguf(2_000))  # too small: a vocabulary, not a model
    put(root / "Windows" / "System32" / "x.gguf", tiny_gguf(120_000))  # the system's own folders are skipped
    put(root / "$Recycle.Bin" / "S-1-5" / "old.gguf", tiny_gguf(120_000))
    put(root / "models" / "broken.gguf", b"not a gguf" * 20_000)  # not GGUF inside
    put(root / "models" / "mtp-Qwen3-8B-Q4_K_M.gguf", tiny_gguf(60_000))  # a speculative draft: no model alone
    put(root / "embed" / "nomic-embed-text-v1.5.Q4_K_M.gguf", tiny_gguf(80_000))  # embeddings: not for chats
    put(root / "work" / ".venv" / "Lib" / "site-packages" / "x" / "y.gguf", tiny_gguf(120_000))  # Python's own
    # a picture model's files (29.3): its diffusion GGUF has no layers in the header, umt5 is a text encoder
    put(root / "pictures" / "z_image_turbo-Q4_K.gguf", tiny_gguf(120_000, layers=0))
    put(root / "pictures" / "umt5-xxl-encoder-Q4_K_M.gguf", tiny_gguf(120_000, layers=24, architecture="t5encoder"))
    seen = []
    found = model_scan.scan([root], min_bytes=50_000, report=lambda folders, models, drive: seen.append(drive))
    by = {m["name"]: m for m in found}
    assert sorted(by) == ["Big-Q8_0", "Qwen3-8B-Q4_K_M", "gemma-3-4b-it-Q4_K_M"]
    big = by["Big-Q8_0"]
    assert Path(big["path"]).name == "Big-Q8_0-00001-of-00002.gguf" and big["size"] == 200_000
    assert len(big["files"]) == 2 and big["quant"] == "Q8_0" and big["layers"] == 8 and big["source"] == "file"
    assert Path(by["gemma-3-4b-it-Q4_K_M"]["projector"]).name == "mmproj-gemma-3-4b-it-F16.gguf"
    assert by["Qwen3-8B-Q4_K_M"]["projector"] == "" and by["Qwen3-8B-Q4_K_M"]["context_trained"] == 16384
    assert seen and set(seen) == {str(root)}  # the window sees it go, and on which drive
    stop = threading.Event()
    stop.set()
    assert model_scan.scan([root], min_bytes=50_000, cancel=stop) == []


def test_a_link_to_another_folder_is_not_followed(tmp_path):
    root = tmp_path / "D"
    put(root / "models" / "One-Q4_K_M.gguf", tiny_gguf(120_000))
    folder_link(root / "models", root / "link")  # the same folder once more, by a link
    assert [m["name"] for m in model_scan.scan([root], min_bytes=50_000)] == ["One-Q4_K_M"]


@pytest.mark.skipif(sys.platform != "darwin", reason="a Mac's disks: its home folder and /Volumes")
def test_a_macs_search_goes_through_its_home_folder_and_its_other_disks(tmp_path, monkeypatch):
    """M2.4 (the live check): a Mac has no drive letters - the search went through nothing, only Ollama's models were
    found. A Mac's: its home folder (LM Studio's `~/.lmstudio`, Downloads, own folders) and each other disk in
    /Volumes - not the boot disk's link there (it is `/`), not Time Machine's; in the home folder other programs'
    data is passed by - Library (macOS guards their containers and would ask), Photos, Music, TV, the Trash."""
    home, volumes = tmp_path / "home", tmp_path / "Volumes"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(model_scan, "VOLUMES", volumes)
    put(home / ".lmstudio" / "models" / "lmstudio-community" / "Qwen3-8B-GGUF" / "Qwen3-8B-Q4_K_M.gguf",
        tiny_gguf(120_000))  # fmt: skip
    put(home / "Downloads" / "gemma-3-4b-it-Q4_K_M.gguf", tiny_gguf(110_000))
    put(home / "work" / "Library" / "Own-Q4_K_M.gguf", tiny_gguf(110_000))  # a folder of their own named so: looked at
    for skipped in ("Library/Containers/app", "Pictures/Photos Library.photoslibrary", "Music", "Movies", ".Trash"):
        put(home / skipped / "Hidden-Q4_K_M.gguf", tiny_gguf(110_000))
    put(volumes / "External" / "models" / "Big-Q8_0.gguf", tiny_gguf(100_000))
    put(tmp_path / "boot" / "Boot-Q4_K_M.gguf", tiny_gguf(100_000))
    folder_link(tmp_path / "boot", volumes / "Macintosh HD")  # the boot disk's own entry: a link to `/`
    put(volumes / ".timemachine" / "snapshot" / "Old-Q4_K_M.gguf", tiny_gguf(100_000))
    assert model_scan.default_roots() == [home, volumes / "External"]
    found = model_scan.scan(model_scan.default_roots(), min_bytes=50_000, skip=model_scan.skipped())
    assert [m["name"] for m in found] == ["Big-Q8_0", "gemma-3-4b-it-Q4_K_M", "Own-Q4_K_M", "Qwen3-8B-Q4_K_M"]


def _text(text: str) -> bytes:
    data = text.encode()
    return struct.pack("<Q", len(data)) + data


def _key(name: str, kind: int, value: bytes) -> bytes:
    return _text(name) + struct.pack("<I", kind) + value


def _number(name: str, value: int) -> bytes:
    return _key(name, 4, struct.pack("<I", value))


def _gguf(keys: list[bytes], tensors: tuple[bytes, ...] = (), size: int = 120_000) -> bytes:
    out = b"GGUF" + struct.pack("<IQQ", 3, len(tensors), len(keys)) + b"".join(keys) + b"".join(tensors)
    return out + b"\0" * (size - len(out))


def _tensor(name: str, kind: int, *dims: int) -> bytes:
    return _text(name) + struct.pack(f"<I{len(dims)}QIQ", len(dims), *dims, kind, 0)


# a model's own keys, as tiny_gguf writes them - and headers that are GGUF by their first bytes and odd after (ВО29),
# each with what Python said of it before: not GGUFError, so nobody caught it
KEYS = [_key("general.architecture", 8, _text("tiny")), _number("tiny.block_count", 8),
        _number("tiny.context_length", 16384), _number("tiny.embedding_length", 256),
        _number("tiny.attention.head_count", 4)]  # fmt: skip
ODD = {
    # an array of an array of an array…, 5000 deep: RecursionError
    "deep": _gguf([_key("general.tags", 9, struct.pack("<IQ", 9, 1) * 5000 + struct.pack("<IQ", 4, 0)), *KEYS]),
    # the layers said in words: ValueError of int("eight")
    "words": _gguf([KEYS[0], _key("tiny.block_count", 8, _text("eight")), *KEYS[2:]]),
    # a size that is no number: ValueError of int(nan)
    "nan": _gguf([*KEYS, _key("tiny.attention.key_length", 6, struct.pack("<f", float("nan")))]),
    # numbers nobody needs, 2**62 of them: skipped by a seek past anything a file can be - OverflowError
    "far": _gguf([_key("tokenizer.ggml.scores", 9, struct.pack("<IQ", 10, 1 << 62)), *KEYS]),
    # experts in block ten million: a list of ten million layers, and «a model»
    "tall": _gguf([*KEYS, _number("tiny.expert_count", 4)], (_tensor("blk.10000000.ffn_up_exps.weight", 0, 4, 4),)),
    # a tensor of 2**512 values: OverflowError, «int too large to convert to float»
    "vast": _gguf([*KEYS, _number("tiny.expert_count", 4)],
                  (_tensor("blk.0.ffn_up_exps.weight", 0, *[(1 << 64) - 1] * 8),)),
}  # fmt: skip
# experts, and a tensor of a type ggml has added since with nothing in it: ZeroDivisionError - it weighs nothing
EMPTY = _gguf([*KEYS, _number("tiny.expert_count", 4)], (_tensor("blk.0.ffn_up_exps.weight", 99, 0, 256),))


def said_of(path: Path) -> str:
    try:
        gguf.model_info(path)
    except Exception as exc:
        return type(exc).__name__
    return "a model"


def test_a_file_with_an_odd_header_is_not_a_model_and_the_search_goes_on(tmp_path):
    """ВО29: one file whose header is GGUF by its first bytes and odd after them broke the whole search on the drives:
    the reader said RecursionError, ValueError, OverflowError or ZeroDivisionError, and everybody catches GGUFError.
    Any oddity of a header is GGUFError: the file is not a model, the one beside it is found."""
    root = tmp_path / "D"
    put(root / "models" / "Good-Q4_K_M.gguf", tiny_gguf(120_000))
    empty = put(root / "models" / "Empty-Q4_K_M.gguf", EMPTY)
    for name, data in ODD.items():
        put(root / "models" / f"{name}-Q4_K_M.gguf", data)
    assert {name: said_of(root / "models" / f"{name}-Q4_K_M.gguf") for name in ODD} == dict.fromkeys(ODD, "GGUFError")
    assert (said_of(root / "models" / "Good-Q4_K_M.gguf"), said_of(empty)) == ("a model", "a model")
    assert gguf.model_info(empty)["expert_bytes"] == [0]
    assert [m["name"] for m in model_scan.scan([root], min_bytes=50_000)] == ["Empty-Q4_K_M", "Good-Q4_K_M"]


def test_an_array_longer_than_its_file_is_refused_before_it_is_read(tmp_path):
    """ВО29: an array that says it has 2**40 numbers was read number by number to the end of the file - 24 MB took
    17 s and 194 MB of memory, in the search of every drive. The count is held against what is left of the file
    before anything of it is read; and numbers by the million that do fit are no layer's sizes - nobody needs them:
    passed over at once, as the vocabulary's are, the model is a model."""
    longer = put(tmp_path / "longer.gguf", _gguf([_key("general.tags", 9, struct.pack("<IQ", 0, 1 << 40)), *KEYS],
                                                 size=16 << 20))  # fmt: skip
    numbers = struct.pack("<IQ", 0, 12_000_000) + bytes(12_000_000)
    fits = put(tmp_path / "fits.gguf", _gguf([_key("general.tags", 9, numbers), *KEYS], size=16 << 20))
    began = time.monotonic()
    assert (said_of(longer), said_of(fits)) == ("GGUFError", "a model")
    head = gguf.read_header(fits)
    assert head["general.tags"] is None and head["tiny.block_count"] == 8
    assert (took := time.monotonic() - began) < 2.0, f"the files were read value by value: {took:.1f} s"


def test_ollamas_models_by_their_manifests(tmp_path):
    home = tmp_path / ".ollama" / "models"
    model, lens, other = ("sha256:" + c * 64 for c in "abc")
    put(home / "blobs" / model.replace(":", "-"), tiny_gguf(120_000))
    put(home / "blobs" / lens.replace(":", "-"), tiny_gguf(60_000))
    put(home / "blobs" / other.replace(":", "-"), tiny_gguf(130_000))

    def manifest(*layers):
        return json.dumps({"layers": [{"mediaType": f"application/vnd.ollama.image.{kind}", "digest": digest}
                                      for kind, digest in layers]}).encode()  # fmt: skip

    put(home / "manifests" / "registry.ollama.ai" / "library" / "gemma3" / "4b",
        manifest(("model", model), ("projector", lens), ("template", other)))  # fmt: skip
    put(home / "manifests" / "hf.co" / "unsloth" / "Qwen3-GGUF" / "Q4_K_M", manifest(("model", other)))
    put(
        home / "manifests" / "registry.ollama.ai" / "library" / "gone" / "latest",
        manifest(("model", "sha256:" + "f" * 64)),
    )
    found = {m["name"]: m for m in model_scan.ollama(home)}
    assert sorted(found) == ["gemma3:4b", "hf.co/unsloth/Qwen3-GGUF:Q4_K_M"]  # a blob not there: not a model
    gemma = found["gemma3:4b"]
    assert Path(gemma["path"]).name == "sha256-" + "a" * 64 and Path(gemma["projector"]).name == "sha256-" + "b" * 64
    assert gemma["source"] == "ollama" and gemma["size"] == 120_000 and gemma["layers"] == 8
    assert found["hf.co/unsloth/Qwen3-GGUF:Q4_K_M"]["quant"] == "Q4_K_M"


def test_found_models_are_listed_and_added_where_they_lie(hub, tmp_path, monkeypatch):  # noqa: F811
    drive = tmp_path / "E"
    model = put(drive / "LLM" / "Mine-Q8_0.gguf", tiny_gguf(340_000))
    put(drive / "LLM" / "notes.txt", b"x")
    monkeypatch.setattr(model_scan, "default_roots", lambda: [drive])
    monkeypatch.setattr(model_scan, "MIN_BYTES", 50_000)
    monkeypatch.setattr(model_scan, "ollama_home", lambda: None)
    assert hub.get("/v1/install/found").json()["models"] == []
    assert hub.post("/v1/install/found/scan").json()["job"]["status"] == "scanning"
    deadline = time.monotonic() + 20
    while (shown := hub.get("/v1/install/found").json())["job"]["status"] == "scanning":
        assert time.monotonic() < deadline
        time.sleep(0.05)
    assert shown["job"]["status"] == "done" and [m["name"] for m in shown["models"]] == ["Mine-Q8_0"]
    entry = shown["models"][0]
    assert entry["verdict"] == "gpu" and entry["in_config"] == "" and entry["path"] == str(model)

    asked = len(FakeLlamaSwap.asked)
    job = hub.post("/v1/install/local", json={"path": str(model)}).json()["job"]
    assert job["files"][0]["done"] and not job["own_files"]
    added = wait_for(hub, job["id"], "added", "failed")
    assert added["status"] == "added", added["error"]
    assert added["trial"] == {} and len(FakeLlamaSwap.asked) == asked  # 34.5: nothing loaded until it is asked
    view = lc.model_view(hub.config.read_text(encoding="utf-8"), added["model_id"])
    assert view["file"] == str(model).replace("\\", "/")  # where it lies: no copy
    assert hub.get("/v1/install/found").json()["models"][0]["in_config"] == added["model_id"]
    assert "llama-swap/" + added["model_id"] in {m["id"] for m in hub.get("/v1/models").json()["models"]}
    again = hub.post("/v1/install/local", json={"path": str(model)})
    assert again.status_code == 409 and "уже" in again.json()["detail"]
    for wrong in (str(drive / "LLM" / "notes.txt"), str(drive / "none.gguf"), "relative.gguf"):
        assert hub.post("/v1/install/local", json={"path": wrong}).status_code == 422
    assert hub.post(f"/v1/install/jobs/{job['id']}/trial").json()["job"]["status"] == "trialwait"  # its own button
    done = wait_for(hub, job["id"], "done", "failed")
    assert done["status"] == "done", done["error"]
    assert done["trial"]["tries"][0]["ok"] and FakeLlamaSwap.asked[-1]["model"] == done["model_id"]
    assert hub.post(f"/v1/install/jobs/{job['id']}/trial").status_code == 409  # tried already

    gone = hub.delete(f"/v1/install/models/{done['model_id']}").json()["job"]
    assert gone["status"] == "removed" and model.read_bytes()[:4] == b"GGUF"  # the person's file stays
    assert hub.config.read_text(encoding="utf-8") == CONFIG
    # what was found is kept until the next search: a hub started again lists it
    hub.app.state.scanner.models = []
    hub.app.state.scanner.load(hub.app.state.db.call(model_scan.saved))
    assert [m["name"] for m in hub.get("/v1/install/found").json()["models"]] == ["Mine-Q8_0"]


def test_the_hubs_search_passes_an_odd_file_by_and_adding_it_is_refused_in_words(hub, tmp_path,  # noqa: F811
                                                                                  monkeypatch):  # fmt: skip
    """ВО29 through the hub: «Найти модели на компьютере» ended «failed» with Python's raw words and an empty list,
    and «Добавить файл…» of such a file was a 500. The search finds the model beside them; the file is «не модель
    GGUF», 422."""
    drive = tmp_path / "E"
    put(drive / "LLM" / "Good-Q8_0.gguf", tiny_gguf(340_000))
    odd = [put(drive / "LLM" / f"{name}-Q8_0.gguf", data) for name, data in ODD.items()]
    monkeypatch.setattr(model_scan, "default_roots", lambda: [drive])
    monkeypatch.setattr(model_scan, "MIN_BYTES", 50_000)
    monkeypatch.setattr(model_scan, "ollama_home", lambda: None)
    hub.post("/v1/install/found/scan")
    deadline = time.monotonic() + 30
    while (shown := hub.get("/v1/install/found").json())["job"]["status"] == "scanning":
        assert time.monotonic() < deadline
        time.sleep(0.05)
    assert (shown["job"]["status"], shown["job"]["error"]) == ("done", "")
    assert [m["name"] for m in shown["models"]] == ["Good-Q8_0"]
    for path in odd:
        refused = hub.post("/v1/install/local", json={"path": str(path)})
        assert refused.status_code == 422 and "не модель GGUF" in refused.json()["detail"], (path.name, refused.text)
    assert hub.get("/v1/install/jobs").json()["jobs"] == []


def test_an_ollama_model_is_named_by_ollama_not_by_its_file(hub, tmp_path):  # noqa: F811
    """34.2 (2026-11-08, the user's screenshot): Ollama keeps a model as a blob named by its sha256, and an id made of
    the file's name was «sha256-» and 64 characters - in llama-swap's config and in the window. The id comes from the
    name the list shows; a blob added as a file (no name from the list) - from the name in its header."""
    assert mi.local_id("hf.co/IlyaGusev/saiga_nemo_12b-GGUF:Q4_K_M") == "saiga_nemo_12b-gguf-q4_k_m"
    assert mi.local_id("mistral-nemo:latest") == "mistral-nemo" and mi.local_id("gemma3:4b") == "gemma3-4b"
    assert mi.local_id("Qwen3-8B-Q4_K_M") == "qwen3-8b-q4_k_m" and mi.local_id("··") == "model"
    blobs = tmp_path / ".ollama" / "models" / "blobs"
    saiga = put(blobs / ("sha256-" + "a" * 64), tiny_gguf(120_000))
    other = put(blobs / ("sha256-" + "b" * 64), tiny_gguf(120_000))
    name = "hf.co/IlyaGusev/saiga_nemo_12b-GGUF:Q4_K_M"
    job = hub.post("/v1/install/local", json={"path": str(saiga), "name": name}).json()["job"]
    assert (job["model_id"], job["name"]) == ("saiga_nemo_12b-gguf-q4_k_m", name)
    plain = hub.post("/v1/install/local", json={"path": str(other)}).json()["job"]  # «Добавить файл…»: no name
    assert plain["model_id"] == "tiny"  # the header's name, not «sha256-…»
    for each in (job, plain):
        assert wait_for(hub, each["id"], "added", "failed")["status"] == "added"
    assert {"saiga_nemo_12b-gguf-q4_k_m", "tiny"} <= set(lc.model_blocks(hub.config.read_text(encoding="utf-8")))


def test_a_model_gone_from_the_config_shows_it_and_comes_back(hub, tmp_path):  # noqa: F811
    """34.4 (2026-11-08): tuning wrote over the config, and three models added meanwhile were gone from it -
    «установлена» in «Установки», and «Добавить» on their files said «эта модель уже добавлена». Such an install says
    it is not in the config; «Вернуть в llama-swap» writes it again; «Добавить» its file works - the old row goes."""
    model = put(tmp_path / "E" / "LLM" / "Mine-Q8_0.gguf", tiny_gguf(340_000))

    def drop(model_id):
        hub.config.write_text(lc.remove_model(hub.config.read_text(encoding="utf-8"), model_id), encoding="utf-8")

    def listed(job_id):
        return next((j for j in hub.get("/v1/install/jobs").json()["jobs"] if j["id"] == job_id), None)

    job = hub.post("/v1/install/local", json={"path": str(model), "name": "Mine-Q8_0"}).json()["job"]
    done = wait_for(hub, job["id"], "added", "failed")
    assert done["status"] == "added" and done["lost"] is False
    drop(done["model_id"])
    assert listed(job["id"])["lost"] is True
    hub.post(f"/v1/install/jobs/{job['id']}/resume")  # «Вернуть в llama-swap»
    back = wait_for(hub, job["id"], "added", "failed")
    assert back["status"] == "added" and not back["lost"]
    assert back["model_id"] in lc.model_blocks(hub.config.read_text(encoding="utf-8"))

    drop(back["model_id"])
    again = hub.post("/v1/install/local", json={"path": str(model), "name": "Mine-Q8_0"})
    assert again.status_code == 200, again.json()
    new = wait_for(hub, again.json()["job"]["id"], "added", "failed")
    assert new["status"] == "added" and new["model_id"] in lc.model_blocks(hub.config.read_text(encoding="utf-8"))
    assert listed(job["id"]) is None and model.exists()  # the old row is gone from the list; the file stays
    refused = hub.post(f"/v1/install/jobs/{new['id']}/resume")  # in the config: nothing to bring back
    assert refused.status_code == 409


def test_models_added_are_tried_by_the_button_one_at_a_time_in_order(hub, tmp_path):  # noqa: F811
    """34.5 (2026-11-08, the user's word: «когда я добавляю модели они сразу начинают процесс пробного запуска это
    неправильно ведь я могу что-то делать во время этого … чтобы пробный запуск шёл по тем кого первым я добавил по
    порядку»): «Добавить» only writes a model into the config - «добавлена, не проверена», nothing loaded, nothing
    measured. «Пробный запуск» tries those added one after another, in the order they were added (the queue went by
    the row's last change), each after a chat's answer; «Остановить» takes back those not begun; a hub that stopped
    meanwhile finds them added again."""
    installer, db = hub.app.state.installer, hub.app.state.db

    def add(*names):
        jobs = [hub.post("/v1/install/local", json={"path": str(put(tmp_path / "E" / f"{n}-Q8_0.gguf",
                tiny_gguf(120_000))), "name": f"{n}-Q8_0"}).json()["job"] for n in names]  # fmt: skip
        for job in jobs:
            assert wait_for(hub, job["id"], "added", "failed")["status"] == "added"
        return jobs

    def status(job):
        return next(j for j in hub.get("/v1/install/jobs").json()["jobs"] if j["id"] == job["id"])["status"]

    asked = len(FakeLlamaSwap.asked)
    jobs = add("A", "B", "C")
    # the worker says «added» and then looks once more for work before it ends: under a full run's load the test
    # asked in between (2026-11-12, the end of stage 40)
    deadline = time.monotonic() + 5
    while installer.busy() and time.monotonic() < deadline:
        time.sleep(0.02)
    assert len(FakeLlamaSwap.asked) == asked and not installer.busy() and not hub.app.state.tuner.state_job()["queue"]
    installer.card.asked["chat"] = 1  # a local chat answers: the trials wait for it
    queued = hub.post("/v1/install/trial").json()["jobs"]
    assert [(j["id"], j["status"]) for j in queued] == [(j["id"], "trialwait") for j in jobs]
    db.call(lambda c: c.execute("UPDATE model_installs SET updated_at = '2099-01-01T00:00:00.000Z' WHERE id = ?",
                                (jobs[0]["id"],)))  # the first added, changed last  # fmt: skip
    time.sleep(0.5)
    assert len(FakeLlamaSwap.asked) == asked
    installer.card.asked.pop("chat")
    for job in jobs:
        assert wait_for(hub, job["id"], "done", "failed")["status"] == "done"
    assert [a["model"] for a in FakeLlamaSwap.asked[asked:]] == [j["model_id"] for j in jobs]  # in the order added
    assert hub.post("/v1/install/trial").json()["jobs"] == []  # none left untried

    late = add("D", "E")
    installer.card.asked["chat"] = 1
    hub.post("/v1/install/trial")
    assert wait_for(hub, late[0]["id"], "trialwait")
    asked = len(FakeLlamaSwap.asked)
    stopped = hub.post("/v1/install/trial/stop").json()["jobs"]
    assert {j["id"] for j in stopped} == {j["id"] for j in late}
    for job in late:
        assert wait_for(hub, job["id"], "added", "failed")["status"] == "added"
    installer.card.asked.pop("chat")
    time.sleep(0.5)
    assert len(FakeLlamaSwap.asked) == asked and [status(j) for j in late] == ["added", "added"]

    db.call(lambda c: c.execute("UPDATE model_installs SET status = 'trialwait' WHERE id = ?", (late[1]["id"],)))
    hub.portal.call(installer.start)  # the hub stopped while it waited: added again, not «на паузе»
    assert status(late[1]) == "added"


def manifest_of(digest: str) -> bytes:
    return json.dumps({"layers": [{"mediaType": "application/vnd.ollama.image.model", "digest": digest}]}).encode()


def test_ollamas_own_name_of_each_model_file(tmp_path, monkeypatch):
    home = tmp_path / ".ollama" / "models"
    monkeypatch.setenv(model_scan.OLLAMA_ENV, str(home))
    assert model_scan.ollama_names() == {}  # no Ollama here
    one, two = "sha256:" + "a" * 64, "sha256:" + "b" * 64
    library = home / "manifests" / "registry.ollama.ai" / "library"
    for digest in (one, two):
        put(home / "blobs" / digest.replace(":", "-"), b"GGUF")
    put(library / "gemma4" / "latest", manifest_of(one))
    put(library / "gemma4" / "12b", manifest_of(one))  # two tags of one file: not «latest» when there is another
    put(library / "mistral-nemo" / "latest", manifest_of(two))

    def at(digest):
        return os.path.normcase(os.path.normpath(home / "blobs" / digest.replace(":", "-")))

    assert model_scan.ollama_names() == {at(one): "gemma4:12b", at(two): "mistral-nemo:latest"}


def test_ollama_models_added_under_their_files_get_their_own_names(hub, tmp_path, monkeypatch):  # noqa: F811
    """36.1 (2026-11-08, the user's word: «имя модели не становится собой а остаётся их имена из файла»): models added
    before 34.2 kept the file's sha256 as their id, or the header's word for a name («Source»), and «Вернуть в
    llama-swap» brought them back the same. At the hub's start each gets Ollama's own name - in the config (a copy of it
    beside), its install, and all that names it: usage, settings, tuning's results. Its file stays where it is."""
    home = tmp_path / ".ollama" / "models"
    monkeypatch.setenv(model_scan.OLLAMA_ENV, str(home))
    installer, tuner, db = hub.app.state.installer, hub.app.state.tuner, hub.app.state.db
    digests = {"gemma4/12b": "a", "mistral-nemo/latest": "b", "gone-from-ollama/1": "c"}
    blobs, library = {}, home / "manifests" / "registry.ollama.ai" / "library"
    for tag, c in digests.items():
        blobs[tag] = put(home / "blobs" / ("sha256-" + c * 64), tiny_gguf(120_000))
        put(library / tag, manifest_of("sha256:" + c * 64))

    def added(tag):  # as before 34.2: under the file's name
        job = hub.post("/v1/install/local", json={"path": str(blobs[tag]), "name": blobs[tag].name}).json()["job"]
        assert wait_for(hub, job["id"], "added", "failed")["status"] == "added"
        return job

    def row(job):
        return next(j for j in hub.get("/v1/install/jobs").json()["jobs"] if j["id"] == job["id"])

    def config():
        return hub.config.read_text(encoding="utf-8")

    gemma, mistral, unknown = (added(tag) for tag in digests)
    old = gemma["model_id"]
    assert old == blobs["gemma4/12b"].name
    (library / "gone-from-ollama" / "1").unlink()  # Ollama no longer knows this one: it keeps what it has
    hub.config.write_text(lc.remove_model(config(), mistral["model_id"]), encoding="utf-8")  # gone from the config
    db.call(lambda c: c.execute("INSERT INTO usage (model_id, input_tokens) VALUES (?, 5)", (f"llama-swap/{old}",)))
    tuner.results[old] = {"status": "better"}

    renamed = hub.portal.call(installer.name_ollama_models)
    assert sorted(renamed) == sorted([(old, "gemma4-12b"), (mistral["model_id"], "mistral-nemo")])
    assert (row(gemma)["model_id"], row(gemma)["name"]) == ("gemma4-12b", "gemma4:12b")
    blocks, view = lc.model_blocks(config()), lc.model_view(config(), "gemma4-12b")
    assert "gemma4-12b" in blocks and old not in blocks and view["name"] == "gemma4:12b"
    assert view["file"] == blobs["gemma4/12b"].as_posix() and blobs["gemma4/12b"].exists()
    assert old in lc.backups(hub.config)[-1].read_text(encoding="utf-8")  # a copy of the config as it was, beside it
    assert db.call(lambda c: c.execute("SELECT model_id FROM usage").fetchone()[0]) == "llama-swap/gemma4-12b"
    assert tuner.results == {"gemma4-12b": {"status": "better"}}
    assert unknown["model_id"] in lc.model_blocks(config()) and row(unknown)["model_id"] == unknown["model_id"]
    listed = {m["id"] for m in hub.get("/v1/models").json()["models"]}
    assert "llama-swap/gemma4-12b" in listed and f"llama-swap/{old}" not in listed

    assert (row(mistral)["model_id"], row(mistral)["lost"]) == ("mistral-nemo", True)  # no block: only its row
    hub.post(f"/v1/install/jobs/{mistral['id']}/resume")  # «Вернуть в llama-swap» - under its own name now
    back = wait_for(hub, mistral["id"], "added", "failed")
    assert back["status"] == "added" and lc.model_view(config(), "mistral-nemo")["name"] == "mistral-nemo:latest"

    backups = len(lc.backups(hub.config))
    assert hub.portal.call(installer.name_ollama_models) == []  # all named: the config is not touched
    assert len(lc.backups(hub.config)) == backups

    fresh = put(home / "blobs" / ("sha256-" + "d" * 64), tiny_gguf(120_000))
    put(library / "qwen3.5" / "2b", manifest_of("sha256:" + "d" * 64))
    job = hub.post("/v1/install/local", json={"path": str(fresh)}).json()["job"]  # «Добавить файл…»: no list's name
    assert (job["model_id"], job["name"]) == ("qwen3.5-2b", "qwen3.5:2b")  # Ollama's, not the header's «Tiny»


def test_a_draft_of_an_ollama_model_follows_it_to_its_own_name(hub, tmp_path, monkeypatch):  # noqa: F811
    """ВО92 (models step 9): a downloaded draft remembers by id the models that wait for it and those it helped; the
    model given Ollama's own name at the hub's start (36.1) stayed there under its old id - its tuning under the new
    one found no draft to measure, and the next look at the drafts saw no model of the config wait for one or be
    helped by it, and deleted both from the disk. Now they follow the model to its new name."""
    home = tmp_path / ".ollama" / "models"
    monkeypatch.setenv(model_scan.OLLAMA_ENV, str(home))
    installer = hub.app.state.installer
    blob = put(home / "blobs" / ("sha256-" + "a" * 64), tiny_gguf(120_000))
    put(home / "manifests" / "registry.ollama.ai" / "library" / "gemma4" / "12b", manifest_of("sha256:" + "a" * 64))
    job = hub.post("/v1/install/local", json={"path": str(blob), "name": blob.name}).json()["job"]
    assert wait_for(hub, job["id"], "added", "failed")["status"] == "added" and job["model_id"] == blob.name
    waited = put(tmp_path / "drafts" / "waited.gguf", tiny_gguf(60_000))
    helper = put(tmp_path / "drafts" / "helper.gguf", tiny_gguf(60_000))
    installer._drafts = {
        str(waited): {"repo": "test/Draft", "file": waited.name, "sha256": "", "size": 1, "waiting": [blob.name]},
        str(helper): {"repo": "test/Draft", "file": helper.name, "sha256": "", "size": 1, "helped": [blob.name]},
    }
    assert hub.portal.call(installer.name_ollama_models) == [(blob.name, "gemma4-12b")]
    assert hub.portal.call(installer.draft_paths, "gemma4-12b", blob) == [waited]  # its tuning measures it
    hub.portal.call(installer.prune_drafts)
    assert waited.is_file() and helper.is_file()  # a model of the config waits for one, the other helped it
    saved = hub.app.state.db.call(lambda c: mi._setting(c, mi.DRAFTS_SETTING))
    assert (saved[str(waited)]["waiting"], saved[str(helper)]["helped"]) == (["gemma4-12b"], ["gemma4-12b"])
