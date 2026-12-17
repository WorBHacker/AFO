"""A local model's launch settings in llama-swap's config.yaml (stage 8.5, D39, Q25): the text changed only where it
must, a model file's header, the memory estimate, and the API - a copy first, llama-swap reading the file again, the
copy back when it does not, or when the model does not start. A stand-in llama-swap reads the same file."""

import asyncio
import base64
import contextlib
import json
import os
import random
import re
import shlex
import struct
import subprocess
import sys
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar
from urllib.parse import unquote

import pytest
from starlette.testclient import TestClient

from app.ui import model_setup as ms
from common.gguf import GGUFError, header_info, model_info, read_header
from common.llama_memory import estimate, moe_load
from common.paths import data_paths
from hub import llama_config as lc
from hub import model_install as mi
from hub.api.llama import _files as lc_files
from hub.auth import create_client
from hub.chat import step_tokens
from hub.server import create_app
from hub.settings import HubSettings
from tests.stand_in import runs_python
from tests.test_visual import png

CONFIG = """# llama-swap: one address for every local model.
healthCheckTimeout: 900
startPort: 10001

macros:
  llama_server: '"D:/llama.cpp/llama-server.exe"'
  strata_py: "C:/Strata/python.exe"

models:
  "fast":
    name: "Fast (Strata)"
    cmd: |
      ${strata_py} strata.py serve
      --profile C:/Strata/launch/fast.json
      --host 127.0.0.1 --port ${PORT}
    # unloaded after 15 minutes without requests
    ttl: 900
    metadata:
      context: 65536

  "big":
    name: "Big model"
    cmd: |
      ${llama_server}
      -m "F:/models/big.gguf"
      --mmproj "F:/models/mmproj.gguf" --no-mmproj-offload
      -ngl 99 -fa on -c 32768 -ctk q8_0 -ctv q8_0 -np 1
      --jinja --temp 1.0
      --host 127.0.0.1 --port ${PORT}
    checkEndpoint: /health
    metadata:
      engine: llama.cpp
      context: 32768   # what the window shows

  "huge":
    name: "Huge, half in RAM"
    cmd: |
      ${llama_server} -m "F:/models/huge.gguf"
      --fit on -fa on -c 16384 --no-mmap
      --host 127.0.0.1 --port ${PORT}
"""


def test_the_settings_as_read_and_changed_only_where_they_must():
    big = lc.model_view(CONFIG, "big")
    assert (big["engine"], big["editable"], big["context"], big["gpu_layers"], big["cache_type"], big["parallel"],
            big["flash_attn"], big["ttl"]) == ("llama.cpp", True, 32768, "all", "q8_0", 1, "on", 0)  # fmt: skip
    assert big["file"] == "F:/models/big.gguf" and big["mmproj"] == "F:/models/mmproj.gguf" and not big["mmproj_on_gpu"]
    assert lc.model_view(CONFIG, "huge")["gpu_layers"] == "auto"
    fast = lc.model_view(CONFIG, "fast")
    assert (fast["engine"], fast["editable"], fast["ttl"]) == ("strata", False, 900)
    assert fast["profile"] == "C:/Strata/launch/fast.json"

    new = lc.edit(CONFIG, "big", {"context": 49152, "cache_type": "q4_0", "gpu_layers": 40, "parallel": 2,
                                  "flash_attn": "auto", "ttl": 600})  # fmt: skip
    changed = [(a, b) for a, b in zip(CONFIG.splitlines(), new.splitlines(), strict=False) if a != b]
    assert "      -ngl 40 -fa auto -c 49152 -ctk q4_0 -ctv q4_0 -np 2" in new.splitlines()
    assert "      context: 49152   # what the window shows" in new.splitlines()  # its comment stays
    assert '    ttl: 600\n    cmd: |\n      ${llama_server}' in new and len(new.splitlines()) == len(
        CONFIG.splitlines()) + 1 and changed  # fmt: skip
    rest = new.split('  "big":')[0]
    assert rest == CONFIG.split('  "big":')[0]  # the other models, macros and comments as they were
    assert lc.model_view(new, "big")["context"] == 49152

    huge = lc.edit(CONFIG, "huge", {"gpu_layers": "all"})
    assert "      -fa on -c 16384 --no-mmap -ngl 99" in huge.splitlines() and "--fit" not in huge.split('"huge"')[1]
    back = lc.edit(huge, "huge", {"gpu_layers": "auto"})
    assert lc.model_view(back, "huge")["gpu_layers"] == "auto" and "-ngl" not in back.split('"huge"')[1]
    no_timer = lc.edit(CONFIG, "fast", {"ttl": 0})  # never unloaded by a timer: the line goes
    assert "ttl:" not in no_timer.split('"fast"')[1].split('"big"')[0]
    for model, changes, said in (("fast", {"context": 1000}, "Strata"), ("big", {"cache_type": "q3"}, "KV"),
                                 ("big", {"context": 100}, "от 512"), ("big", {"gpu_layers": "most"}, "auto, all"),
                                 ("big", {"seed": 1}, "не меняется"), ("nope", {}, "нет модели")):  # fmt: skip
        with pytest.raises(lc.ConfigError, match=said):
            lc.edit(CONFIG, model, changes)


def gguf(path, keys, tensors=()):
    """A GGUF file's header with these keys (strings, ints, a long token list) and the table of these tensors (name,
    dimensions, ggml's type), and no weights."""

    def string(text):
        data = text.encode()
        return struct.pack("<Q", len(data)) + data

    out = b"GGUF" + struct.pack("<IQQ", 3, len(tensors), len(keys) + 1)
    for key, value in keys.items():
        out += string(key)
        if isinstance(value, str):
            out += struct.pack("<I", 8) + string(value)
        else:
            out += struct.pack("<II", 4, value)
    out += string("tokenizer.ggml.tokens") + struct.pack("<IIQ", 9, 8, 3) + b"".join(string(t) for t in "abc")
    for name, dims, kind in tensors:
        out += string(name) + struct.pack(f"<I{len(dims)}QIQ", len(dims), *dims, kind, 0)
    path.write_bytes(out + b"\0" * 1000)
    return path


def test_a_model_files_header_and_the_memory_it_takes(tmp_path):
    big = gguf(tmp_path / "big.gguf", {"general.architecture": "qwen35", "qwen35.block_count": 64,
                                       "qwen35.attention.head_count": 24, "qwen35.attention.head_count_kv": 4,
                                       "qwen35.attention.key_length": 256, "qwen35.attention.value_length": 256,
                                       "qwen35.embedding_length": 5120, "qwen35.full_attention_interval": 4,
                                       "qwen35.context_length": 262144})  # fmt: skip
    info = model_info(big)
    assert (info["layers"], info["kv_layers"], info["kv_heads"], info["key_length"], info["context_trained"]) == (
        64, 16, 4, 256, 262144)  # hybrid: a KV cache in every 4th layer only  # fmt: skip
    assert "tokenizer.ggml.tokens" not in read_header(big) and read_header(big)["general.architecture"] == "qwen35"
    (tmp_path / "not.gguf").write_bytes(b"PK\3\4")
    with pytest.raises(GGUFError, match="not a GGUF"):
        model_info(tmp_path / "not.gguf")

    info = {**info, "size_bytes": 12 * 1024**3}
    whole = estimate(info, context=32768, cache_type="q8_0", gpu_layers="all", mmproj_bytes=600 * 1024**2,
                     mmproj_on_gpu=False, vram_total_mib=16 * 1024)  # fmt: skip
    assert whole["verdict"] == "fits" and whole["kv_gb"] == 1.06 and whole["ram_gb"] == 0.6  # the projector in RAM
    assert estimate(info, context=262144, cache_type="f16", vram_total_mib=16 * 1024)["verdict"] == "over"
    assert estimate(info, context=32768, gpu_layers=30, vram_total_mib=16 * 1024)["verdict"] == "split"
    auto = estimate({**info, "size_bytes": 28 * 1024**3}, context=32768, gpu_layers="auto", vram_total_mib=16 * 1024)
    assert auto["verdict"] == "auto" and auto["vram_gb"] < 16 and auto["ram_gb"] > 10
    assert "из 16" in whole["text"] and "целиком" in whole["text"]


def test_the_draft_model_takes_its_share_of_the_memory(tmp_path):
    """42.2: a draft model for guessing ahead sits in the video memory beside the model - its weights, and a KV cache
    of its own for the model's whole context (b11899 has no context of the draft's own): Qwen3-0.6B's in f16 for 32
    thousand tokens is 3,5 GB, more than its weights. The estimate counts it, with the draft's cache type."""
    main = {"architecture": "qwen3", "layers": 36, "kv_layers": 36, "kv_heads": 8, "key_length": 128,
            "value_length": 128, "context_trained": 40960, "size_bytes": int(4.7 * 1024**3)}  # fmt: skip
    small = {**main, "layers": 28, "kv_layers": 28, "size_bytes": int(0.6 * 1024**3)}
    card = 12 * 1024
    alone = estimate(main, context=32768, cache_type="q8_0", vram_total_mib=card)
    assert alone["verdict"] == "fits" and "draft_gb" not in alone
    f16 = estimate(main, context=32768, cache_type="q8_0", vram_total_mib=card,
                   draft={"info": small, "gpu_layers": "auto", "cache_type": "f16"})  # fmt: skip
    q8 = estimate(main, context=32768, cache_type="q8_0", vram_total_mib=card,
                  draft={"info": small, "gpu_layers": "all", "cache_type": "q8_0"})  # fmt: skip
    assert f16["verdict"] == "over" and f16["draft_gb"] == 4.4  # 0,6 + 3,5 of its KV + its buffers
    assert q8["verdict"] == "fits" and q8["draft_gb"] == 2.8 and abs(q8["vram_gb"] - alone["vram_gb"] - 2.8) < 0.11
    assert "черновая модель 2.8 ГБ" in q8["text"] and "целиком" in q8["text"]
    assert "experts_gb" not in q8 and "эксперты" not in q8["text"]  # 44.1 found: a draft is not experts in RAM
    in_ram = estimate(main, context=32768, cache_type="q8_0", vram_total_mib=card,
                      draft={"info": small, "gpu_layers": 0, "cache_type": "q8_0"})  # fmt: skip
    assert in_ram["verdict"] == "split" and in_ram["vram_gb"] == alone["vram_gb"] and in_ram["ram_gb"] == 2.5
    placed = estimate(main, context=32768, cache_type="q8_0", gpu_layers="auto", vram_total_mib=card,
                      draft={"info": small, "gpu_layers": "auto", "cache_type": "f16"})  # fmt: skip
    assert placed["verdict"] == "auto" and placed["vram_gb"] == 11.0 and placed["ram_gb"] == 1.3  # the model's layers

    # the hub reads the draft's header beside the model's; the window and the words at loading count it
    fields = {"general.architecture": "qwen3", "qwen3.attention.head_count": 32, "qwen3.attention.head_count_kv": 8,
              "qwen3.attention.key_length": 128, "qwen3.attention.value_length": 128}  # fmt: skip
    gguf(tmp_path / "big.gguf", {**fields, "qwen3.block_count": 36})
    gguf(tmp_path / "draft.gguf", {**fields, "qwen3.block_count": 28})
    (tmp_path / "mmproj.gguf").write_bytes(b"\0" * 100)
    plain = CONFIG.replace("F:/models/", tmp_path.as_posix() + "/")
    draft_flags = f'--spec-type draft-simple -md "{tmp_path.as_posix()}/draft.gguf" -ctkd q8_0'
    text = plain.replace("-np 1\n", f"-np 1 {draft_flags}\n")
    view = {**lc.model_view(text, "big"), **lc_files(lc.model_view(text, "big"))}
    assert view["draft_info"]["layers"] == 28 and view["draft_info"]["size_bytes"] > 0
    form = ms.launch_draft(view)
    assert "черновая модель" in ms.launch_estimate(form, view, card)
    with_draft = mi._estimated(text, "big", card)
    assert with_draft["draft_gb"] > 0 and with_draft["vram_gb"] > mi._estimated(plain, "big", card)["vram_gb"]
    missing = text.replace("draft.gguf", "gone.gguf")  # its file away: the model's own estimate still
    assert "draft_gb" not in mi._estimated(missing, "big", card)
    assert lc_files(lc.model_view(missing, "big"))["draft_error"]


F32, Q4_K, Q6_K = 0, 12, 14  # ggml's types
MOE = {"general.architecture": "qwen3moe", "qwen3moe.block_count": 48, "qwen3moe.attention.head_count": 32,
       "qwen3moe.attention.head_count_kv": 4, "qwen3moe.attention.key_length": 128,
       "qwen3moe.attention.value_length": 128, "qwen3moe.embedding_length": 2048, "qwen3moe.context_length": 40960,
       "qwen3moe.expert_count": 128, "qwen3moe.expert_used_count": 8,
       "qwen3moe.expert_feed_forward_length": 768}  # fmt: skip
NOT_EXPERTS = 1_003_206_656  # what moe_tensors() has besides the experts, in bytes


def moe_tensors(layers=range(48), *, head=True, down=None):
    """Qwen3-30B-A3B's tensors as its Q4_K_M has them, near enough: in each layer the attention, the router, and its
    128 experts (gate, up, down) - most of the weights."""
    out = [("token_embd.weight", (2048, 151936), Q4_K), ("output_norm.weight", (2048,), F32),
           ("output.weight", (2048, 151936), Q6_K)] if head else []  # fmt: skip
    for i in layers:
        out += [(f"blk.{i}.attn_q.weight", (2048, 4096), Q4_K), (f"blk.{i}.attn_k.weight", (2048, 512), Q4_K),
                (f"blk.{i}.attn_v.weight", (2048, 512), Q6_K), (f"blk.{i}.attn_output.weight", (4096, 2048), Q4_K),
                (f"blk.{i}.ffn_gate_inp.weight", (2048, 128), F32),
                (f"blk.{i}.ffn_gate_exps.weight", (2048, 768, 128), Q4_K),
                (f"blk.{i}.ffn_up_exps.weight", (2048, 768, 128), Q4_K),
                (f"blk.{i}.ffn_down_exps.weight", (768, 2048, 128), down or (Q6_K if i % 2 else Q4_K))]  # fmt: skip
    return out


def test_moe_experts_in_ram_and_their_cache_on_the_card(tmp_path):
    """44.1: a Mixture-of-Experts model's experts are most of its weights, and each word uses few of them: llama.cpp
    keeps them in RAM (--cpu-moe, or those of the first N layers: --n-cpu-moe) and the rest on the graphics card -
    and a cache of the experts used most there too (--moe-cache-mib). The header's table of tensors says what the
    experts weigh in each layer; the estimate counts them where the launch keeps them: a model twice the card fits."""
    info = model_info(gguf(tmp_path / "moe.gguf", MOE, moe_tensors()))
    assert (info["experts"], info["experts_used"], info["mtp_layers"]) == (128, 8, 0)
    assert len(info["expert_bytes"]) == 48 and info["expert_bytes"][:2] == [339_738_624, 391_643_136]  # Q4_K, Q6_K
    experts = sum(info["expert_bytes"])
    header = info["size_bytes"] - experts - NOT_EXPERTS  # 44.2: what its table says it weighs - the file has none
    assert 0 < header < 64 * 1024 < (tmp_path / "moe.gguf").stat().st_size + 64 * 1024 < info["size_bytes"]
    card = 8 * 1024
    assert info["size_bytes"] > 2 * card * 1024**2

    def on(moe, **kw):
        return estimate(info, context=16384, cache_type="q8_0", vram_total_mib=card, moe=moe, **kw)

    assert on(None)["verdict"] == "over"
    out = on({"all": True, "layers": 0, "cache_mib": 0})
    assert (out["verdict"], out["vram_gb"], out["ram_gb"], out["experts_gb"]) == ("fits", 2.5, 16.3, 16.3)
    assert "эксперты MoE 16.3 ГБ в ОЗУ" in out["text"] and "целиком" not in out["text"]
    small = {**header_info({}), "layers": 1, "kv_layers": 1, "kv_heads": 4, "key_length": 128, "value_length": 128,
             "size_bytes": 1024**3}  # fmt: skip
    drafted = on({"all": True, "layers": 0, "cache_mib": 0}, draft={"info": small, "gpu_layers": "all"})
    assert (drafted["experts_gb"], drafted["ram_gb"], drafted["weights_gb"]) == (16.3, 16.3, out["weights_gb"])
    assert drafted["vram_gb"] > out["vram_gb"] + 1  # the draft on the card, the experts in RAM still
    assert on({"all": True, "layers": 0, "cache_mib": 0}, gpu_layers="auto")["verdict"] == "fits"
    by_layers = {n: on({"all": False, "layers": n, "cache_mib": 0})["verdict"] for n in (30, 36, 99)}
    assert by_layers == {30: "over", 36: "fits", 99: "fits"}  # those of the first 36 layers: the rest fits
    cached = on({"all": True, "layers": 0, "cache_mib": 4096})
    assert (cached["verdict"], cached["vram_gb"]) == ("fits", 6.5) and "кэш экспертов 4.0 ГБ" in cached["text"]
    assert on({"all": True, "layers": 0, "cache_mib": 6144})["verdict"] == "over"

    # a dense model has no experts; a type ggml's table here does not know - its share of the file's bytes
    assert "expert_bytes" not in model_info(gguf(tmp_path / "dense.gguf", {**MOE, "qwen3moe.expert_count": 0}))
    odd = model_info(gguf(tmp_path / "odd.gguf", MOE, moe_tensors(down=99)))
    assert len(odd["expert_bytes"]) == 48 and odd["expert_bytes"][0] >= 2 * 113_246_208

    # a model split into files (`-00001-of-00002.gguf`): its size and its experts are those of every part
    gguf(tmp_path / "moe-00001-of-00002.gguf", {**MOE, "split.count": 2}, moe_tensors(range(24)))
    gguf(tmp_path / "moe-00002-of-00002.gguf", {"split.no": 1, "split.count": 2},
         moe_tensors(range(24, 48), head=False))  # fmt: skip
    split = model_info(tmp_path / "moe-00001-of-00002.gguf")
    assert split["expert_bytes"] == model_info(tmp_path / "moe.gguf")["expert_bytes"]
    assert 0 < split["size_bytes"] - model_info(tmp_path / "moe.gguf")["size_bytes"] < 64 * 1024  # a header more
    dense = {**MOE, "qwen3moe.expert_count": 0, "split.count": 2}
    gguf(tmp_path / "dense-00001-of-00002.gguf", dense)
    gguf(tmp_path / "dense-00002-of-00002.gguf", {"split.no": 1, "split.count": 2})
    assert model_info(tmp_path / "dense-00001-of-00002.gguf")["size_bytes"] == sum(
        p.stat().st_size for p in tmp_path.glob("dense-0000*-of-00002.gguf"))  # fmt: skip

    # the launch's flags: the hub, the installer and the window count the experts where the command keeps them
    gguf(tmp_path / "big.gguf", MOE, moe_tensors())
    (tmp_path / "mmproj.gguf").write_bytes(b"\0" * 100)
    text = CONFIG.replace("F:/models/", tmp_path.as_posix() + "/").replace(
        "-ngl 99 -fa on", "-ngl 99 --cpu-moe --moe-cache-mib 512 -fa on")  # fmt: skip
    view = {**lc.model_view(text, "big"), **lc_files(lc.model_view(text, "big"))}
    assert moe_load(view) == {"all": True, "layers": 0, "cache_mib": 512}
    assert moe_load(lc.model_view(CONFIG, "big")) is None
    assert "experts_gb" in mi._estimated(text, "big", card)
    assert "experts_gb" not in mi._estimated(text.replace("--cpu-moe ", ""), "big", card)
    assert "эксперты MoE" in ms.launch_estimate(ms.launch_draft(view), view, card)


def test_the_experts_flags_in_the_config():
    """44.1: --cpu-moe has no value - written once, read, and taken off alone: not with the word after it, as a flag
    with a value is. The experts' cache only for a build that has --moe-cache-mib."""
    build = lc.parse_help(HELP)
    new = lc.edit(CONFIG, "big", {"cpu_moe": True, "moe_cache_mib": 4096}, build=build)
    assert "      -ngl 99 -fa on -c 32768 -ctk q8_0 -ctv q8_0 -np 1 --cpu-moe --moe-cache-mib 4096" in new.splitlines()
    view = lc.model_view(new, "big")
    assert (view["cpu_moe"], view["n_cpu_moe"], view["moe_cache_mib"], view["flash_attn"]) == (True, 0, 4096, "on")
    assert lc.edit(new, "big", {"cpu_moe": True}, build=build) == new  # once
    assert lc.edit(new, "big", {"cpu_moe": False, "moe_cache_mib": 0}) == CONFIG  # off: needs no build
    first = CONFIG.replace("-ngl 99 -fa on", "-ngl 99 --cpu-moe -fa on")
    assert lc.model_view(first, "big")["flash_attn"] == "on"
    assert lc.edit(first, "big", {"cpu_moe": False}) == CONFIG  # «-fa on» after it stays
    by_layers = lc.edit(CONFIG, "big", {"n_cpu_moe": 12})
    assert lc.model_view(by_layers, "big")["n_cpu_moe"] == 12 and not lc.model_view(by_layers, "big")["cpu_moe"]
    older = lc.parse_help(HELP.replace(MOE_CACHE_HELP, ""))
    for changes, how, said in (({"cpu_moe": 1}, build, "да или нет"), ({"moe_cache_mib": -1}, build, "от 0"),
                               ({"moe_cache_mib": 4096}, None, "кэша экспертов"),
                               ({"moe_cache_mib": 4096}, older, "кэша экспертов")):  # fmt: skip
        with pytest.raises(lc.ConfigError, match=said):
            lc.edit(CONFIG, "big", changes, build=how)
    # a build without the cache: llama-swap would not start the model with it - its flag goes, the rest stays
    with_cache = CONFIG.replace("-ngl 99 -fa on", "-ngl 99 --cpu-moe --moe-cache-mib 4096 -ncmoe 4 -fa on")
    assert lc.match_build(with_cache, build) == with_cache
    assert lc.match_build(with_cache, older) == CONFIG.replace("-ngl 99 -fa on", "-ngl 99 --cpu-moe -ncmoe 4 -fa on")


_noise = random.Random(7)
PICTURE = png(32, 32, lambda x, y: (_noise.randrange(256), _noise.randrange(256), _noise.randrange(256)))
GREY = png(32, 32, lambda x, y: (128, 128, 128))


def told(block):
    """What llama-swap tells of a model in /v1/models as `meta.llamaswap` (the real one, v267 on Windows, 2026-12-01):
    the block's `metadata:` as written - a number a number, a quoted one a string - and `type: model`; a block without
    `metadata:` - `{"type": "model"}` alone, no context (ВО17: the stand-in made one up from the command's `-c`, and
    a person's block looked like AFO's own). Read past the hub's own reader of the metadata."""

    def scalar(value):
        value = re.sub(r"\s+#.*$", "", value)
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            return value[1:-1]
        if re.fullmatch(r"-?\d+", value):
            return int(value)
        return {"true": True, "false": False}.get(value, value)

    at = next((i for i, line in enumerate(block) if re.fullmatch(r"\s{4}metadata:\s*(#.*)?", line)), len(block))
    meta = {}
    for line in block[at + 1 :]:
        if line.strip() and not line.startswith("     "):  # the block's next key: the metadata is over
            break
        if m := re.match(r"^\s{6}(\w+):\s*(.+?)\s*$", line):
            meta[m.group(1)] = scalar(m.group(2))
    return {**meta, "type": "model"}


class FakeLlamaSwap(BaseHTTPRequestHandler):
    """llama-swap as the hub sees it: the models of the config file as it is now (it rereads the file, like
    --watch-config), unless `frozen` - of each what its `metadata:` says (`told`); a chat completion that answers,
    or fails when the model does not start."""

    config = None
    frozen = None
    fail = False
    blank: ClassVar = False  # a picture model answers «success» with a flat grey picture (29.3): all, or those named
    asked: ClassVar[list] = []
    video: ClassVar[list] = []  # a video model's trial (29.8): vid_gen, then its job
    banner: ClassVar[list] = []  # the pieces of llama-swap's «loading model» lines before an answer (38.2)
    logs: ClassVar[dict] = {}  # each model's llama-server output, as llama-swap keeps it (/logs/stream/<id>, 0.1.12)
    held: ClassVar = None  # a picture being drawn (47.1): sd-server's txt2img answers once this Event is set
    filming: ClassVar = None  # a video being filmed (48's review): its job is «generating» until this Event is set
    answering: ClassVar = None  # a chat's answer (48's review): it comes once this Event is set
    unloaded: ClassVar[list] = []  # the unloads asked for (48.9г): /api/models/unload, or …/unload/<model>
    listed: ClassVar[list] = []  # the models named at each look at /v1/models (52.7): what the hub saw of a reload
    # (45.5) the file read only this long after it changed, as --watch-config polls and a running Strata ends first:
    # meanwhile the file read before is served, and a question meets the old group shutting down - 500
    reread_s: ClassVar[float] = 0.0
    read: ClassVar = None  # (the text served, since when the file differs from it)
    broken: ClassVar = False  # (45.5) an answer that breaks off before a word: 200, the stream ends with nothing
    # («Стабилизация» portion 7) the next this many questions meet llama-swap stopping its models - it rereads a file
    # another writer changed, or swaps one out (14.11, ten models added from the disk one after another)
    stopping: ClassVar[int] = 0
    # (ВО88) before it has noticed the change (`reread_s`) the real one runs the models of the file it read before -
    # no «group is shutting down»; and a model whose block, as served, has these words does not start
    unnoticed: ClassVar[bool] = False
    fails_on: ClassVar = None

    def log_message(self, *args):
        pass

    def _fails_as_served(self, model_id) -> bool:
        if self.fails_on is None:
            return False
        text = self._text()
        start, end = lc.model_blocks(text).get(model_id, (0, 0))
        return self.fails_on in "\n".join(text.splitlines()[start:end])

    def _text(self) -> str:
        now = self.config.read_text(encoding="utf-8-sig")  # the real one reads a file with the UTF-8 mark as usual
        served, since = FakeLlamaSwap.read or (now, None)
        if served != now and since is None:
            since = time.monotonic()
        if served != now and time.monotonic() - since >= self.reread_s:
            served, since = now, None
        FakeLlamaSwap.read = (served, since)
        return served

    def _rereading(self) -> bool:
        return self.reread_s > 0 and self._text() != self.config.read_text(encoding="utf-8-sig")

    def _stream_log(self, model_id):
        """llama-swap's log of a model: what it kept comes at once, then the stream waits for more."""
        self.send_response(200)
        self.send_header("content-type", "text/plain")
        self.end_headers()
        self.wfile.write(self.logs.get(model_id, "").encode())
        self.wfile.flush()
        time.sleep(1.5)

    def _send(self, status, body, kind="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("content-type", kind)
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/running":
            self._send(200, {"running": []})
            return
        if self.path.startswith("/logs/stream/"):
            self._stream_log(unquote(self.path.rsplit("/", 1)[1]))
            return
        if "/sdcpp/v1/jobs/" in self.path:
            from tests.test_visual import WEBP

            if self.filming is not None and not self.filming.is_set():
                self._send(200, {"id": "job_v", "status": "generating", "result": None})
                return
            self._send(200, {"id": "job_v", "status": "completed", "result": {
                "b64_json": base64.b64encode(WEBP).decode(), "frame_count": 9, "fps": 24}})  # fmt: skip
            return
        text = self.frozen or self._text()
        data = []
        lines = text.splitlines()
        for model_id, (start, end) in lc.model_blocks(text).items():
            view = lc.model_view(text, model_id)
            data.append({"id": model_id, "name": view["name"], "meta": {"llamaswap": told(lines[start:end])}})
        FakeLlamaSwap.listed.append([m["id"] for m in data])
        self._send(200, {"data": data})

    def do_POST(self):
        if self.path.startswith("/api/models/unload"):
            FakeLlamaSwap.unloaded.append(self.path)
            self._send(200, {"msg": "ok"})
            return
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        if self.path.endswith("/sdcpp/v1/vid_gen"):
            FakeLlamaSwap.video.append({**body, "path": self.path})
            self._send(202, {"id": "job_v", "status": "queued"})
            return
        FakeLlamaSwap.asked.append(body)
        if self.fail or self._fails_as_served(body.get("model")):
            self._send(502, {"error": "upstream command exited prematurely"})
            return
        if self.path == "/sdapi/v1/txt2img":  # a picture asked of the hub (29.4): drawn until `held` is set
            if self.held is not None:
                self.held.wait(30.0)
            self._send(200, {"images": [base64.b64encode(PICTURE).decode()]})
            return
        if self.path == "/v1/images/generations":  # a picture model's trial (29.3)
            blank = self.blank is True or (isinstance(self.blank, set) and body.get("model") in self.blank)
            picture = GREY if blank else PICTURE
            self._send(200, {"data": [{"b64_json": base64.b64encode(picture).decode()}]})
            return
        if self.answering is not None:
            self.answering.wait(30.0)
            if self.fail:  # it did not start after all, while the answer was held (48.9б4: a game took the memory)
                self._send(502, {"error": "upstream command exited prematurely"})
                return
        # (45.5) the real one's words, 2026-11-25 on the stand
        if (self._rereading() and not self.unnoticed) or FakeLlamaSwap.stopping > 0:
            FakeLlamaSwap.stopping = max(FakeLlamaSwap.stopping - 1, 0)
            self._send(500, {"src": "llama-swap", "error": {"message": "unspecific error: group is shutting down",
                                                            "code": "internal_error"}})  # fmt: skip
            return
        if self.broken:  # (45.5) the stand's Strata beside another program's model: «recovered from upstream
            self._send(200, b"", "text/event-stream")  # disconnection during streaming» - and nothing came
            return
        chunks = [
            *({"choices": [{"delta": {"reasoning_content": piece}}]} for piece in self.banner),
            {"choices": [{"delta": {"content": "на связи"}}]},
            {"choices": [{"delta": {}, "finish_reason": "stop"}], "usage": {"completion_tokens": 3}},
        ]
        self._send(200, ("".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n").encode(),
                   "text/event-stream")  # fmt: skip


@pytest.fixture
def hub(tmp_path, monkeypatch):
    config = tmp_path / "config.yaml"
    config.write_text(CONFIG, encoding="utf-8")
    gguf(tmp_path / "big.gguf", {"general.architecture": "x", "x.block_count": 8})
    monkeypatch.setenv(lc.CONFIG_ENV, str(config))
    FakeLlamaSwap.config, FakeLlamaSwap.frozen, FakeLlamaSwap.fail, FakeLlamaSwap.asked = config, None, False, []
    FakeLlamaSwap.blank, FakeLlamaSwap.video, FakeLlamaSwap.logs, FakeLlamaSwap.held = False, [], {}, None
    FakeLlamaSwap.filming = FakeLlamaSwap.answering = None
    FakeLlamaSwap.unloaded = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeLlamaSwap)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr("hub.llama_config.RELOAD_S", 2.0)
    # this stand-in reads the file at once: no wait for llama-swap's look at it (ВО18) - one test makes it, with
    # the stand-in rereading as --watch-config does
    monkeypatch.setattr("hub.llama_config.WATCH_S", 0.0)
    app = create_app(HubSettings(paths=data_paths(), llama_swap_url=f"http://127.0.0.1:{server.server_port}",
                                 status_interval_s=0, process_interval_s=0))  # fmt: skip
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        client.headers["Authorization"] = "Bearer " + (data_paths().tokens / "app.token").read_text(encoding="utf-8")
        client.portal.call(app.state.gateway.sync_catalog)
        client.config = config
        yield client
    server.shutdown()


def test_the_api_writes_with_a_copy_and_checks_llama_swap_read_it(hub):
    listed = hub.get("/v1/llama/models").json()
    assert [m["id"] for m in listed["models"]] == ["fast", "big", "huge"] and listed["backups"] == []
    assert listed["models"][1]["file_error"]  # big.gguf is not where the config says: the estimate waits
    done = hub.put("/v1/llama/models/big", json={"changes": {"context": 49152, "ttl": 300}}).json()
    assert done["changed"] and done["verified"] and done["backup"].startswith("config.yaml.bak-")
    assert (hub.config.parent / done["backup"]).read_text(encoding="utf-8") == CONFIG  # the file as it was
    assert lc.model_view(hub.config.read_text(encoding="utf-8"), "big")["context"] == 49152
    model = hub.get("/v1/models").json()["models"]
    assert next(m for m in model if m["id"] == "llama-swap/big")["capabilities"]["context"] == 49152  # re-synced
    assert hub.put("/v1/llama/models/fast", json={"changes": {"context": 1}}).status_code == 422

    FakeLlamaSwap.frozen = hub.config.read_text(encoding="utf-8")  # llama-swap stops reading the file
    before = hub.config.read_text(encoding="utf-8")
    refused = hub.put("/v1/llama/models/big", json={"changes": {"context": 65536}})
    assert refused.status_code == 502 and "конфиг возвращён" in refused.json()["detail"]
    assert hub.config.read_text(encoding="utf-8") == before  # the copy came back
    FakeLlamaSwap.frozen = None

    other = hub.app.state.db.call(lambda c: create_client(c, "cline"))
    assert hub.get("/v1/llama/models", headers={"Authorization": f"Bearer {other}"}).status_code == 403


def test_a_context_said_in_words_reaches_a_chat_as_no_number(hub):
    """(models step 12a) llama-swap tells a block's `metadata:` as written, and the hub passed its `context:` on to
    the model's capabilities as it came: a person's block with «context: много», or a quoted number, gave the chat a
    word, and a chat with a project, counting a quarter of the window for one answer, stopped with a TypeError. Now
    the context is a whole number of tokens, or none - and the chat takes its usual window."""
    text = CONFIG.replace("      context: 65536\n", '      context: "65536"\n')
    text = text.replace("      context: 32768   # what the window shows\n", "      context: много\n")
    hub.config.write_bytes(text.encode())
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    models = {m["id"]: m["capabilities"] for m in hub.get("/v1/models").json()["models"]}
    fast, big = models["llama-swap/fast"]["context"], models["llama-swap/big"]["context"]
    assert (fast, big) == (65536, None)
    assert (step_tokens(fast), step_tokens(big)) == (8192, 4096)


@contextlib.contextmanager
def config_on_a_slow_disk(monkeypatch, text, *, after_s=3.0):
    """llama-swap's config on a disk that answers slowly - a network share, a drive waking up - for real: a named pipe
    in the file's place; its reader gets the text `after_s` after it opened it (or when `go` is set). Yields (opened,
    go): the first is set once a reader has opened it."""
    import _winapi  # Windows' own: the tests that take it run there
    import ctypes
    from ctypes import wintypes

    name = rf"\\.\pipe\afo-config-{os.getpid()}-{time.monotonic_ns()}"
    pipe = _winapi.CreateNamedPipe(name, _winapi.PIPE_ACCESS_DUPLEX, _winapi.PIPE_WAIT, 1, 65536, 65536, 0,
                                   _winapi.NULL)  # bytes, not messages (PIPE_TYPE_BYTE is 0)  # fmt: skip
    opened, go = threading.Event(), threading.Event()

    def serve():
        try:
            with contextlib.suppress(OSError):  # one already there: ERROR_PIPE_CONNECTED
                _winapi.ConnectNamedPipe(pipe, False)
            opened.set()
            go.wait(after_s)
            _winapi.WriteFile(pipe, text.encode("utf-8"), False)
            ctypes.windll.kernel32.FlushFileBuffers(wintypes.HANDLE(pipe))  # the reader has it all
        finally:
            _winapi.CloseHandle(pipe)

    server = threading.Thread(target=serve, daemon=True)
    server.start()
    monkeypatch.setenv(lc.CONFIG_ENV, name)
    try:
        yield opened, go
    finally:
        go.set()
        server.join(10)


@pytest.mark.skipif(sys.platform != "win32", reason="a named pipe in a file's place is Windows'")
def test_the_config_on_a_slow_disk_holds_no_other_request(hub, tmp_path, monkeypatch):
    """(models step 12d) The launch settings' sheet read llama-swap's config in the hub's own loop - the list, a
    change, a copy back, the estimate -, and so did an install (the disk's room, the config): a config on a slow disk
    held every other request of the hub - the chats' too - for as long. Now they are read in a thread. The disk is
    real: a named pipe in the file's place, its answer held three seconds."""
    model = gguf(tmp_path / "mine.gguf", {"general.architecture": "x", "x.block_count": 8})

    def asks(method, path, **body):
        with contextlib.suppress(Exception):  # what comes after the slow read is not this test's: a pipe takes no copy
            getattr(hub, method)(path, **body)

    for method, path, body in (("put", "/v1/llama/models/big", {"json": {"changes": {"context": 49152}}}),
                               ("post", "/v1/install/local", {"json": {"path": str(model)}})):  # fmt: skip
        with config_on_a_slow_disk(monkeypatch, CONFIG) as (opened, _go):
            asking = threading.Thread(target=asks, args=(method, path), kwargs=body)
            asking.start()
            assert opened.wait(10), f"{path} did not read the config"
            began = time.monotonic()
            assert hub.get("/v1/install/jobs").status_code == 200
            took = time.monotonic() - began
        asking.join(30)
        assert took < 1.5, f"another request waited {took:.1f} s while {path} read the config"


# llama-swap's log of a model (/logs/stream/<id>): its llama-server's own words, as b11899 wrote them on the person's
# computer (2026-11-14) - a flag the build took away, a cache the model's head does not fit, Ollama's own file format
LOGS = {
    "flag": "error: invalid argument: --no-mmap\nerror: invalid argument: --no-mmap\n",
    "cache": "0.00.002.028 I srv  llama_server: initializing ...\n"
    "0.00.294.290 E llama_init_from_model: V cache type q8_0 with block size 32 does not divide n_embd_head_v=72\n"
    "0.00.316.001 E common_fit_params: encountered an error while trying to fit params to free device memory: failed "
    "to create llama_context from model\n"
    "1.43.237.179 E cmn  common_init_: failed to create context with model 'D:/m/k.gguf'\n"
    "1.43.239.814 E srv  server_run_i: exiting due to model loading error\n",
    "file": "0.00.002.028 I srv  llama_server: initializing ...\n"
    "0.00.222.198 E llama_model_load: error loading model: error loading model hyperparameters: key not found in "
    "model: gemma3.attention.layer_norm_rms_epsilon\n"
    "0.00.222.206 E llama_model_load_from_file_impl: failed to load model\n"
    "0.00.295.368 E srv  server_run_i: exiting due to model loading error\n",
    "memory": "0.00.002.028 I srv  llama_server: initializing ...\n"
    "0.01.100.000 E ggml_backend_cuda_buffer_type_alloc_buffer: allocating 9000.00 MiB on device 0: cudaMalloc "
    "failed: out of memory\n"
    "0.01.100.100 E llama_model_load: error loading model: unable to allocate CUDA0 buffer\n",
    # M2.3: a Mac's - the model loaded, the graphics' work did not get its memory (Metal's words)
    "metal": "0.00.002.028 I srv  llama_server: initializing ...\n"
    "0.02.000.000 E ggml_metal_synchronize: error: command buffer 0 failed with status 5\n"
    "0.02.000.001 E error: Insufficient Memory (00000008:kIOGPUCommandBufferCallbackErrorOutOfMemory)\n",
    "metal_load": "0.00.002.028 I srv  llama_server: initializing ...\n"
    "0.01.100.000 E ggml_metal_buffer_init: error: failed to allocate buffer, size = 9000.00 MiB\n"
    "0.01.100.100 E llama_model_load: error loading model: unable to allocate MTL0 buffer\n",
}


def test_why_a_model_did_not_start_in_llama_cpps_own_words(hub, monkeypatch):
    """0.1.12 (found 2026-11-14): llama-swap says only «upstream command exited prematurely», and AFO guessed «the
    file is damaged, too new or too big» - for a flag the build had taken away, a cache the model's head does not
    fit, Ollama's own file format. llama-swap keeps each model's llama-server output (/logs/stream/<id>, a stream
    that waits for more): the line that tells why, after the model's last start, goes with the error - to the
    window's check and trial, the install's trial, the chat and the tuning's check."""
    assert lc.cause(LOGS["flag"]) == "error: invalid argument: --no-mmap"
    assert lc.cause(LOGS["cache"]) == ("llama_init_from_model: V cache type q8_0 with block size 32 does not divide "
                                       "n_embd_head_v=72")  # fmt: skip
    assert lc.cause(LOGS["file"]) == ("llama_model_load: error loading model: error loading model hyperparameters: "
                                      "key not found in model: gemma3.attention.layer_norm_rms_epsilon")  # fmt: skip
    assert "cudaMalloc failed: out of memory" in lc.cause(LOGS["memory"])
    assert lc.cause(LOGS["file"] + LOGS["cache"]).startswith("llama_init_from_model")  # its last start's
    assert lc.cause("0.00.002.028 I srv  llama_server: initializing ...\n") == ""
    assert lc.hopeless(lc.cause(LOGS["file"])) and lc.hopeless(LOGS["flag"]) and lc.hopeless(LOGS["cache"])
    assert not lc.hopeless(lc.cause(LOGS["memory"]))  # a smaller context may fit
    metal = lc.cause(LOGS["metal"])  # M2.3: Metal's words for it, at the model's work and at its load
    assert metal == "error: Insufficient Memory (00000008:kIOGPUCommandBufferCallbackErrorOutOfMemory)"
    assert not lc.hopeless(metal)
    assert lc.cause(LOGS["metal_load"]).startswith("ggml_metal_buffer_init: error: failed to allocate buffer")

    monkeypatch.setattr(lc, "LOG_READ_S", 0.3)
    url = hub.app.state.settings.llama_swap_url
    FakeLlamaSwap.logs = {"big": LOGS["flag"]}
    started = time.monotonic()
    assert asyncio.run(lc.said(url, "big")) == "error: invalid argument: --no-mmap"
    assert time.monotonic() - started < 1.4  # the stream waits for more: what it kept is read, then let go
    assert asyncio.run(lc.said(url, "nobody")) == "" and asyncio.run(lc.said("http://127.0.0.1:9", "big")) == ""
    FakeLlamaSwap.fail = True
    trial = hub.post("/v1/llama/models/big/trial").json()
    assert not trial["ok"] and "llama.cpp: error: invalid argument: --no-mmap" in trial["error"]
    from hub import tuning

    checked = asyncio.run(tuning.Tuner(None, None, None, url=url, space=dict)._load("big"))
    assert not checked["ok"] and "llama.cpp: error: invalid argument: --no-mmap" in checked["error"]


def test_a_model_that_does_not_start_gets_its_old_settings_back(hub):
    assert hub.post("/v1/llama/models/big/trial").json()["ok"]  # the settings as they are: it answers
    asked = FakeLlamaSwap.asked[-1]
    assert asked["model"] == "big" and asked["messages"][-1]["content"].startswith("Ответь одним")
    hub.put("/v1/llama/models/big", json={"changes": {"gpu_layers": 120}})
    FakeLlamaSwap.fail = True
    trial = hub.post("/v1/llama/models/big/trial").json()
    assert not trial["ok"] and trial["restored"].startswith("config.yaml.bak-")
    assert hub.config.read_text(encoding="utf-8") == CONFIG  # back as before the change
    FakeLlamaSwap.fail = False
    copies = hub.get("/v1/llama/models").json()["backups"]
    back = hub.post("/v1/llama/restore", json={"backup": copies[0]}).json()
    assert back["verified"] and hub.config.read_text(encoding="utf-8") == CONFIG
    assert hub.post("/v1/llama/restore", json={"backup": "../hub.db"}).status_code == 404


def test_the_copies_of_the_config_are_listed_off_the_hubs_loop(hub, monkeypatch):
    """N1 г: the copies beside config.yaml were looked for in the hub's event loop - at each listing of the models'
    settings and at «Вернуть»: a folder on a sleeping disk or a network held every request meanwhile. They are looked
    for in a worker thread now."""
    looked_in: list[int] = []
    backups = lc.backups

    def watched(path):
        looked_in.append(threading.get_ident())
        return backups(path)

    monkeypatch.setattr(lc, "backups", watched)
    loop = hub.portal.call(threading.get_ident)
    done = hub.put("/v1/llama/models/big", json={"changes": {"gpu_layers": 120}}).json()  # a copy, and the listing
    assert done["backup"] in hub.get("/v1/llama/models").json()["backups"]
    back = hub.post("/v1/llama/restore", json={"backup": done["backup"]})
    assert back.status_code == 200, back.text
    assert len(looked_in) >= 4 and loop not in looked_in, f"{looked_in.count(loop)} of {len(looked_in)} in the loop"


def test_a_copy_not_in_utf8_is_not_put_back_and_said_so(hub):
    """(models step 12c) A copy of config.yaml saved since in the computer's own encoding (an editor opened it): the
    trial of settings that did not start took it back with the reader that refuses such a file - a 500, the trial's
    answer lost; and «Вернуть» of it read it as UTF-8 - a 500 too. Each is said in words now, and the file is not
    touched."""
    done = hub.put("/v1/llama/models/big", json={"changes": {"gpu_layers": 120}}).json()
    copy = hub.config.parent / done["backup"]
    ansi = CONFIG.replace("one address for every local model", "один адрес для всех моделей").encode("cp1251")
    copy.write_bytes(ansi)
    written = hub.config.read_bytes()
    FakeLlamaSwap.fail = True
    trial = hub.post("/v1/llama/models/big/trial")
    assert trial.status_code == 200, trial.text
    assert not trial.json()["ok"] and "UTF-8" in trial.json()["not_restored"], trial.json()
    assert hub.config.read_bytes() == written
    FakeLlamaSwap.fail = False
    refused = hub.post("/v1/llama/restore", json={"backup": done["backup"]})
    assert refused.status_code == 422 and "не в UTF-8" in refused.json()["detail"], refused.text
    assert hub.config.read_bytes() == written


def test_a_trial_past_the_video_memory_says_so(hub, tmp_path):
    """Past the video memory a model still starts on Windows - the NVIDIA driver lends it shared memory - and answers
    several times slower: live (stage 28) an 8B at 262144 tokens answered «на связи» at 16 tok/s instead of 83, and the
    trial said only that. Now it says what the window's estimate says, too."""
    model = gguf(tmp_path / "eight.gguf", {"general.architecture": "x", "x.block_count": 8, "x.attention.head_count": 8,
                                          "x.attention.head_count_kv": 8, "x.attention.key_length": 128,
                                          "x.attention.value_length": 128, "x.embedding_length": 1024,
                                          "x.context_length": 262144})  # fmt: skip
    hub.config.write_text(CONFIG.replace("F:/models/big.gguf", model.as_posix()), encoding="utf-8")
    hub.app.state.status.latest = {"gpu": {"vram_total_mib": 4096}}
    fits = hub.post("/v1/llama/models/big/trial").json()  # 32768 tokens: its KV cache ≈ 0.5 GB
    assert fits["ok"] and "over" not in fits
    hub.put("/v1/llama/models/big", json={"changes": {"context": 196608}})  # ≈ 3.2 GB, with the buffers past 4 GB
    over = hub.post("/v1/llama/models/big/trial").json()
    assert over["ok"] and "не поместится в видеопамять" in over["over"] and "restored" not in over  # it does answer
    hub.app.state.status.latest = None  # no video card known: nothing to say
    assert "over" not in hub.post("/v1/llama/models/big/trial").json()


def test_a_one_line_command_is_read_not_edited(tmp_path, monkeypatch):
    """2026-10-28: llama-swap takes `cmd: <one line>` too; such a model shows in the window (not editable, said why)
    and a block the hub cannot read at all no longer makes the whole list of launch settings fail."""
    short = '  "short":\n    name: "Short"\n    cmd: ${llama_server} -m "F:/models/s.gguf" -c 4096 --port ${PORT}\n'
    text = CONFIG + "\n" + short
    view = lc.model_view(text, "short")
    assert view["engine"] == "llama.cpp" and view["editable"] is False and "одну строку" in view["problem"]
    assert '"D:/llama.cpp/llama-server.exe" -m "F:/models/s.gguf" -c 4096' in view["command"]
    assert lc.model_view(text, "big")["editable"] is True  # the others as before
    broken = text + '\n  "odd":\n    name: "Odd"\n    proxy: http://127.0.0.1:9999\n'
    config = tmp_path / "config.yaml"
    config.write_text(broken, encoding="utf-8")
    monkeypatch.setenv(lc.CONFIG_ENV, str(config))
    app = create_app(HubSettings(paths=data_paths(), llama_swap_url="http://127.0.0.1:9", status_interval_s=0,
                                 process_interval_s=0))  # fmt: skip
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        client.headers["Authorization"] = "Bearer " + (data_paths().tokens / "app.token").read_text(encoding="utf-8")
        listed = {m["id"]: m for m in client.get("/v1/llama/models").json()["models"]}
    assert list(listed) == ["fast", "big", "huge", "short", "odd"]
    assert listed["big"]["editable"] and not listed["short"]["editable"]
    assert listed["odd"]["editable"] is False and "cmd" in listed["odd"]["problem"]
    odd_first = (
        'models:\n  "odd":\n    proxy: http://127.0.0.1:9999\n\n'
        '  "m":\n    cmd: |\n      "D:/llama.cpp/llama-server.exe" -m "F:/m.gguf" --port ${PORT}\n'
    )
    assert lc.server_command(odd_first) == '"D:/llama.cpp/llama-server.exe"'  # no macro: a model's, past "odd"


ADDED = '  "added":\n    cmd: |\n      ${llama_server} -m "F:/models/added.gguf"\n      --host 127.0.0.1 --port ${PORT}'


def test_one_models_lines_put_back_and_what_others_changed_stays():
    """34.4 (2026-11-08, the user's config): «Подбор параметров» took its change back by copying the whole file as it
    was before its write - and an install's model, added meanwhile, was gone with it. Now only its model's lines go
    back; a model that is not in the config any more stays out."""
    changed = lc.edit(CONFIG, "big", {"ubatch": 1024, "threads": 16})
    assert lc.with_block(changed, "big", CONFIG) == CONFIG  # nothing else changed: the file as it was
    added = lc.add_model(changed, "added", ADDED)
    back = lc.with_block(added, "big", CONFIG)
    assert back == lc.add_model(CONFIG, "added", ADDED)  # its own lines as they were, the new model kept
    gone = lc.remove_model(changed, "big")
    assert lc.with_block(gone, "big", CONFIG) == gone


def test_the_config_is_changed_by_one_writer_at_a_time():
    """34.4: an install and «Подбор параметров» each read the file, changed it and wrote it - the second over the
    first. One lock in the hub (per event loop: tests run several) - the second waits until the first is done."""
    order = []

    async def writer(name, hold):
        async with lc.writing():
            order.append(f"{name} in")
            await asyncio.sleep(hold)
            order.append(f"{name} out")

    async def both():
        assert lc.writing() is lc.writing()
        await asyncio.gather(writer("install", 0.1), writer("tuning", 0))

    asyncio.run(both())
    assert order == ["install in", "install out", "tuning in", "tuning out"]
    asyncio.run(both())  # another loop: a lock of its own


@pytest.mark.skipif(os.name != "nt", reason="Windows refuses os.replace under a reader; a Mac does not")
def test_a_write_waits_out_a_reader_of_the_file(tmp_path, monkeypatch):
    """2026-11-12 (found by a test that failed once): Windows refuses os.replace while another program has the file
    open for reading - llama-swap rereads the config right after the hub writes it, and an install failed with
    «[WinError 5] Отказано в доступе». The write and the copy back wait the reader out; one that never lets go
    leaves the file as it was and no part beside it."""
    path = tmp_path / "config.yaml"
    path.write_text(CONFIG, encoding="utf-8")

    def held(seconds):
        opened = threading.Event()

        def reader():
            with path.open(encoding="utf-8") as file:
                file.read()
                opened.set()
                time.sleep(seconds)

        thread = threading.Thread(target=reader)
        thread.start()
        assert opened.wait(5)
        return thread

    new = lc.edit(CONFIG, "big", {"context": 49152})
    reading = held(0.4)
    backup = lc.write(path, new)
    reading.join()
    written = path.read_text(encoding="utf-8")
    assert written == new and lc.model_view(written, "big")["context"] == 49152 and list(lc.model_blocks(written)) == [
        "fast", "big", "huge"]  # fmt: skip
    assert backup.read_text(encoding="utf-8") == CONFIG
    reading = held(0.4)
    lc.restore(path, backup)
    reading.join()
    assert path.read_text(encoding="utf-8") == CONFIG

    monkeypatch.setattr(lc, "REPLACE_WAITS_S", (0.01, 0.01))
    reading = held(1.0)
    with pytest.raises(PermissionError):
        lc.write(path, new)
    reading.join()
    assert path.read_text(encoding="utf-8") == CONFIG and not path.with_name("config.yaml.part").exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows refuses to open a file while os.replace puts another in its place")
def test_a_read_waits_out_a_write_putting_its_text_in_place(tmp_path):
    """Problem 192 (the design session's whole run, 2026-12-07): Windows refuses to open the file in the moment
    another write's os.replace puts its text in place - `read` raised PermissionError, and the install read it as
    «нет конфига llama-swap — сначала нужен мастер первого запуска» (409): a second /v1/install/local failed while
    the first one's worker wrote the config. A read waits that moment out, as a write waits a reader out."""
    path = tmp_path / "config.yaml"
    other = lc.edit(CONFIG, "big", {"context": 49152})
    path.write_bytes(CONFIG.encode("utf-8"))
    stop, replaced = threading.Event(), [0]

    def writer():  # another write's last step, again and again - a part put in the file's place - with a breath
        part = path.with_name("config.yaml.part")  # between them, as writes come (without one each try of a read
        while not stop.is_set():  # may meet the next write's moment: ~8 % of them on this PC)
            part.write_bytes((other if replaced[0] % 2 else CONFIG).encode("utf-8"))
            try:
                os.replace(part, path)
                replaced[0] += 1
            except PermissionError:  # the read below has the file open: the write's own wait, not this test's
                pass
            time.sleep(0.005)

    thread = threading.Thread(target=writer)
    thread.start()
    reads, deadline = 0, time.monotonic() + 2.0
    try:
        while time.monotonic() < deadline:
            assert lc.read(path) in (CONFIG, other)  # the old code: PermissionError within the first second
            reads += 1
    finally:
        stop.set()
        thread.join()
    assert reads > 1000 and replaced[0] > 100, (reads, replaced[0])


def test_two_writes_in_one_second_keep_two_copies(tmp_path):
    """The audit of internal errors, ВО87: a copy was named to the second, and a second write in the same second
    wrote its copy over the first's - an install's picture model does so (`_configure_pictures`: its old block out,
    llama-swap's reread, the new block in): llama-swap refusing the new block, «the file as it was» came back without
    the model's old block. Each write keeps a copy of its own: a name taken already gets `-02`, `-03`…, still in
    order."""
    path = tmp_path / "config.yaml"
    path.write_bytes(CONFIG.encode("utf-8"))
    second = datetime(2026, 12, 6, 10, 15, 0)
    without = lc.remove_model(CONFIG, "huge")
    first = lc.write(path, without, now=second)
    then = lc.write(path, lc.edit(without, "big", {"context": 8192}), now=second)
    assert first != then and lc.backups(path) == [first, then], lc.backups(path)
    assert first.read_bytes() == CONFIG.encode("utf-8") and then.read_bytes() == without.encode("utf-8")
    lc.restore(path, first)
    assert path.read_bytes() == CONFIG.encode("utf-8")
    assert lc.write(path, without, now=second).name == "config.yaml.bak-2026-12-06-101500-03"
    assert lc.write(path, CONFIG, now=second.replace(second=1)) == lc.backups(path)[-1]  # the next second's: last


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows refuses to delete a file another program has open")
def test_an_old_copy_held_open_does_not_undo_a_write(tmp_path):
    """ВО87, the other half: the old copies are cleared after the new text is in place - and one another program held
    open (an editor, an antivirus) made the write raise PermissionError: its caller took the file for not written
    (the window's 500 with the file changed, the tuning's «failed»). The copy stays for the next write, said in the
    log; the write is done. The holder is real: the copy open for reading."""
    path = tmp_path / "config.yaml"
    path.write_bytes(CONFIG.encode("utf-8"))
    for n in range(lc.KEEP_BACKUPS):
        lc.write(path, lc.edit(CONFIG, "big", {"context": 1024 * (n + 1)}), now=datetime(2026, 12, 6, 10, 0, n))
    oldest = lc.backups(path)[0]
    new = lc.edit(CONFIG, "big", {"context": 49152})
    with oldest.open("rb"):
        backup = lc.write(path, new, now=datetime(2026, 12, 6, 10, 1, 0))
    assert path.read_text(encoding="utf-8") == new and backup.exists() and oldest.exists()
    lc.write(path, CONFIG, now=datetime(2026, 12, 6, 10, 2, 0))  # let go: the next write clears it
    assert not oldest.exists() and len(lc.backups(path)) == lc.KEEP_BACKUPS


def test_a_config_kept_with_crlf_lines_keeps_them(hub):
    """ВО85 (models step 6): a config.yaml whose lines end in CRLF - Windows' own way, as Notepad and many editors keep
    it - was read without the CR, and AFO's write gave it back with LF: every line of the file changed for one setting,
    and a person comparing it with their own copy saw the whole file as new. Now a file that had CRLF keeps it; the
    copy beside it is the file as it was; llama-swap reads the change as before."""
    crlf = CONFIG.replace("\n", "\r\n").encode("utf-8")
    hub.config.write_bytes(crlf)
    done = hub.put("/v1/llama/models/big", json={"changes": {"context": 49152}}).json()
    assert done["changed"] and done["verified"], done
    data = hub.config.read_bytes()
    assert data.count(b"\n") == data.count(b"\r\n") == crlf.count(b"\r\n"), "a line without its CR"
    assert data == lc.edit(CONFIG, "big", {"context": 49152}).replace("\n", "\r\n").encode("utf-8")
    assert (hub.config.parent / done["backup"]).read_bytes() == crlf  # the file as it was, byte for byte
    assert lc.model_view(lc.read(hub.config), "big")["context"] == 49152


def test_two_writes_in_one_second_keep_a_copy_each(tmp_path):
    """Found at M1.7 on a Mac: the copy beside the file was named by the second - a write in the same second (the
    launch sheet's, then an install's) wrote its copy over the one before, and a failed trial of the sheet's settings
    took back the install's copy: the sheet's settings stayed. Each write keeps its own copy, the oldest go first."""
    path = tmp_path / "config.yaml"
    path.write_text(CONFIG, encoding="utf-8")
    now = datetime(2026, 12, 5, 4, 30, 7)
    sheet, install = (lc.edit(CONFIG, "big", {"context": c}) for c in (49152, 65536))
    first = lc.write(path, sheet, now=now)
    second = lc.write(path, install, now=now)
    assert first != second and first.read_text(encoding="utf-8") == CONFIG
    assert second.read_text(encoding="utf-8") == sheet and path.read_text(encoding="utf-8") == install
    for _ in range(lc.KEEP_BACKUPS):
        lc.write(path, CONFIG, now=now)
    kept = lc.backups(path)
    assert len(kept) == lc.KEEP_BACKUPS and first not in kept and second not in kept


# llama-server --help of b11899 (2026-11-13) - its own lines, those of the options a launch with speculative decoding
# takes, out of 750
KINDS = ("none,draft-simple,draft-eagle3,draft-mtp,draft-dflash,draft-dspark,ngram-simple,ngram-map-k,"
         "ngram-map-k4v,ngram-mod,ngram-cache")  # fmt: skip
MOE_CACHE_HELP = """\
--moe-cache-mib N                       GPU cache size in MiB for the MoE experts kept in the CPU. with
                                        multiple GPUs, it is split among them like the layers (--tensor-split)
                                        (default: 0, disabled)
                                        (env: LLAMA_ARG_MOE_CACHE_MIB)
"""
HELP = f"""----- common params -----

-h,    --help, --usage                  print usage and exit
-c,    --ctx-size N                     size of the prompt context (default: 0, 0 = loaded from model)
                                        (env: LLAMA_ARG_CTX_SIZE)
-fa,   --flash-attn [on|off|auto]       set Flash Attention use ('on', 'off', or 'auto', default: 'auto')
                                        (env: LLAMA_ARG_FLASH_ATTN)
-cmoe, --cpu-moe                        keep all Mixture of Experts (MoE) weights in the CPU
                                        (env: LLAMA_ARG_CPU_MOE)
-ncmoe, --n-cpu-moe N                   keep the Mixture of Experts (MoE) weights of the first N layers in the
                                        CPU
                                        (env: LLAMA_ARG_N_CPU_MOE)
{MOE_CACHE_HELP}-ngl,  --gpu-layers, --n-gpu-layers N   max. number of layers to store in VRAM, either an exact number,
                                        'auto', or 'all' (default: auto)
                                        (env: LLAMA_ARG_N_GPU_LAYERS)
-m,    --model FNAME                    model path to load
                                        (env: LLAMA_ARG_MODEL)
--spec-draft-type-k, -ctkd, --cache-type-k-draft TYPE
                                        KV cache data type for K for the draft model
                                        allowed values: f32, f16, bf16, q8_0, q4_0, q4_1, iq4_nl, q5_0, q5_1
                                        (default: f16)
--spec-draft-type-v, -ctvd, --cache-type-v-draft TYPE
                                        KV cache data type for V for the draft model
                                        allowed values: f32, f16, bf16, q8_0, q4_0, q4_1, iq4_nl, q5_0, q5_1
                                        (default: f16)

----- speculative params -----

--spec-draft-n-max N                    number of tokens to draft for speculative decoding (default: 3)
                                        (env: LLAMA_ARG_SPEC_DRAFT_N_MAX)
--spec-draft-n-min N                    minimum number of draft tokens to use for speculative decoding
                                        (default: 0)
                                        (env: LLAMA_ARG_SPEC_DRAFT_N_MIN)
--spec-draft-ngl, -ngld, --gpu-layers-draft, --n-gpu-layers-draft N
                                        max. number of draft model layers to store in VRAM, either an exact
                                        number, 'auto', or 'all' (default: auto)
                                        (env: LLAMA_ARG_N_GPU_LAYERS_DRAFT)
--spec-draft-model, -md, --model-draft FNAME
                                        draft model for speculative decoding (default: unused)
                                        (env: LLAMA_ARG_SPEC_DRAFT_MODEL)
--spec-type {KINDS}
                                        comma-separated list of types of speculative decoding to use (default:
                                        none)

--draft, --draft-n, --draft-max N       the argument has been removed. use --spec-draft-n-max or
                                        --spec-ngram-mod-n-max
                                        (env: LLAMA_ARG_DRAFT_MAX)
--draft-min, --draft-n-min N            the argument has been removed. use --spec-draft-n-min or
                                        --spec-ngram-mod-n-min
                                        (env: LLAMA_ARG_DRAFT_MIN)
--spec-ngram-size-n N                   the argument has been removed. use the respective
                                        --spec-ngram-*-size-n or --spec-ngram-mod-n-match

----- example-specific params -----
"""


def help_server(folder, help_text=HELP):
    """A llama-server that only says its --help - a real process (a .cmd: Windows starts it as a program); each run
    leaves a line in runs.txt."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "help.py").write_text("import pathlib, sys\n"
                                    "with open(pathlib.Path(__file__).with_name('runs.txt'), 'a') as f:\n"
                                    "    f.write('run\\n')\n"
                                    f"sys.stdout.write({help_text!r})\n", encoding="utf-8")  # fmt: skip
    return runs_python(folder, "llama-server", "help.py")


def test_the_speculative_flags_are_the_builds_own(tmp_path):
    """42.1: guessing ahead (speculative decoding) is told by flags whose names change between llama.cpp's builds -
    b11899 took away --draft-max, and without `--spec-type` a draft model is loaded and not used. The hub reads them
    from the --help of the build in the config, once per file, and writes each as that build spells it."""
    server = help_server(tmp_path / "b11899")
    build = lc.server_flags(server)
    assert build["spec_types"][:2] == ("none", "draft-simple") and "ngram-mod" in build["spec_types"]
    assert {"--draft", "--draft-max", "--draft-min"} <= build["removed"]
    assert "--spec-draft-n-max" not in build["removed"]
    assert {"-md", "--model-draft", "-ngld", "-ctkd"} <= build["known"]
    assert lc.server_flags(server) is build and (tmp_path / "b11899" / "runs.txt").read_text().count("run") == 1
    assert lc.server_flags(tmp_path / "nowhere" / "llama-server.exe") is None
    (tmp_path / "broken").mkdir()
    (tmp_path / "broken" / "llama-server.exe").write_bytes(b"MZ")  # not a program that runs
    assert lc.server_flags(tmp_path / "broken" / "llama-server.exe") is None

    assert lc.model_view(CONFIG, "big")["spec"] == {"type": "", "draft": "", "draft_gpu_layers": "auto",
                                                    "draft_max": 0, "draft_cache_type": ""}  # fmt: skip
    draft = {"spec_type": "draft-simple", "draft_model": "F:/models/small draft.gguf", "draft_gpu_layers": "all",
             "draft_max": 8, "draft_cache_type": "q8_0"}  # fmt: skip
    new = lc.edit(CONFIG, "big", draft, build=build)
    assert ('      -ngl 99 -fa on -c 32768 -ctk q8_0 -ctv q8_0 -np 1 --spec-type draft-simple'
            ' -md "F:/models/small draft.gguf" -ngld 99 --spec-draft-n-max 8 -ctkd q8_0 -ctvd q8_0'
            in new.splitlines())  # fmt: skip
    assert lc.model_view(new, "big")["spec"] == {"type": "draft-simple", "draft": "F:/models/small draft.gguf",
                                                 "draft_gpu_layers": "all", "draft_max": 8,
                                                 "draft_cache_type": "q8_0"}  # fmt: skip
    assert new.split('  "big":')[0] == CONFIG.split('  "big":')[0]  # the other models as they were
    ngram = lc.model_view(lc.edit(new, "big", {"spec_type": "ngram-mod"}, build=build), "big")["spec"]
    assert ngram == {"type": "ngram-mod", "draft": "", "draft_gpu_layers": "auto", "draft_max": 0,
                     "draft_cache_type": ""}  # fmt: skip
    assert lc.edit(new, "big", {"spec_type": "none"}, build=build) == CONFIG  # off: each of its flags away
    for changes, how, said in ((draft, None, "не умеет"), ({**draft, "spec_type": "draft-magic"}, build, "none или"),
                               ({"spec_type": "draft-simple"}, build, "файл черновой"),
                               ({**draft, "draft_max": 0}, build, "от 1 до 64"),
                               ({**draft, "draft_cache_type": "q3"}, build, "KV")):  # fmt: skip
        with pytest.raises(lc.ConfigError, match=said):
            lc.edit(CONFIG, "big", changes, build=how)


def test_an_mtp_head_in_a_file_of_its_own(tmp_path):
    """44.7: the layers that guess ahead (MTP) also come in a file of their own beside a model that has none -
    ggml-org's `mtp-<model>.gguf`: the model's header with one block more, and only that block's tensors (and the
    vocabulary's). llama.cpp takes it as the draft of draft-mtp (`-md`, as `--mtp` with `-hf` does). Its header says
    so - not a whole model with such a layer of its own, a small draft of a Qwen3.5 family has one too - and its KV
    cache is of that one layer. The config keeps the file while the kind is draft-mtp; draft-mtp written without one
    is the model's own layer - the file goes."""
    head_keys = {**MOE, "qwen3moe.block_count": 49, "qwen3moe.nextn_predict_layers": 1}
    nextn = [("blk.48.nextn.eh_proj.weight", (4096, 2048), Q4_K), ("blk.48.nextn.enorm.weight", (2048,), F32)]
    head = model_info(gguf(tmp_path / "mtp-moe.gguf", head_keys, moe_tensors([48]) + nextn))
    assert (head["mtp_head"], head["mtp_layers"], head["layers"], head["kv_layers"]) == (True, 1, 49, 1)
    whole = model_info(gguf(tmp_path / "whole.gguf", head_keys, moe_tensors(range(49)) + nextn))
    assert "mtp_head" not in whole and whole["kv_layers"] == 49
    assert head["size_bytes"] * 10 < whole["size_bytes"]  # one block and the vocabulary
    dense = {"general.architecture": "qwen35", "qwen35.block_count": 65, "qwen35.nextn_predict_layers": 1,
             "qwen35.attention.head_count": 24, "qwen35.attention.head_count_kv": 4,
             "qwen35.full_attention_interval": 4}  # fmt: skip
    dense_head = model_info(gguf(tmp_path / "mtp-dense.gguf", dense, [
        ("token_embd.weight", (5120, 4096), Q4_K), ("blk.64.attn_q.weight", (5120, 6144), Q4_K),
        ("blk.64.nextn.eh_proj.weight", (10240, 5120), Q4_K)]))  # fmt: skip
    assert dense_head["mtp_head"] and dense_head["kv_layers"] == 1  # no experts: its table is read all the same
    assert "mtp_head" not in model_info(gguf(tmp_path / "glm.gguf", dense))  # a header without tensors: no head

    build = lc.parse_help(HELP)
    file = "F:/models/drafts/mtp-moe.gguf"
    new = lc.edit(CONFIG, "big", {"spec_type": "draft-mtp", "draft_model": file, "draft_gpu_layers": "all"},
                  build=build)  # fmt: skip
    assert " -np 1 --spec-type draft-mtp" in new and f'-md "{file}" -ngld 99' in new
    assert lc.model_view(lc.edit(new, "big", {"draft_max": 4}, build=build), "big")["spec"]["draft"] == file
    own = lc.model_view(lc.edit(new, "big", {"spec_type": "draft-mtp"}, build=build), "big")["spec"]
    assert (own["type"], own["draft"], own["draft_gpu_layers"]) == ("draft-mtp", "", "auto")
    assert lc.edit(new, "big", {"spec_type": "none"}, build=build) == CONFIG


def full_help(*configs):
    """b11899's --help, whole enough: HELP and the options these configs' models use - but not --no-mmap, --mlock,
    --mmap: the build took them away for --load-mode and says nothing of them (0.1.12)."""
    used = {t for text in configs for line in text.splitlines() for t in line.split() if lc._OPTION.fullmatch(t)}
    options = "".join(f"{flag} X                               an option\n" for flag in sorted(used - set(lc.RENAMED)))
    return HELP + options + "-t,    --threads N                      threads\n-lm,   --load-mode MODE   loading mode\n"


FULL_HELP = full_help(CONFIG)


def test_flags_a_build_took_away_without_a_word():
    """0.1.12 (found 2026-11-14 in the user's AFO 0.1.11): b11899 took away --no-mmap (and --mlock, --mmap) for
    --load-mode and its --help says nothing of them - llama-server refuses the model («invalid argument: --no-mmap»),
    and match_build (42.1) took off only what the help calls removed. Now a known rename is written as the build takes
    it and any other option it does not know goes with its value - only in the commands of the config's own
    llama-server, and only when its help was read whole (its basic options are in it)."""
    full = lc.parse_help(FULL_HELP)
    text = CONFIG.replace("--fit on -fa on -c 16384 --no-mmap",
                          "--fit on -fa on -c 16384 --no-mmap --mlock --log-colors --bogus 3 -t 8")  # fmt: skip
    fork = ('  "fork":\n    name: "A fork\'s own"\n    cmd: |\n      "D:/fork/llama-server.exe" -m "F:/f.gguf"'
            " --no-mmap --fork-only 2\n      --host 127.0.0.1 --port ${PORT}\n\n")  # fmt: skip
    text = text.replace('  "huge":', fork + '  "huge":')
    assert lc.unknown_flags(text, full) == {"huge": ["--no-mmap", "--mlock", "--log-colors", "--bogus"]}
    new = lc.match_build(text, full)
    assert "      --fit on -fa on -c 16384 --load-mode none --load-mode mlock -t 8" in new.splitlines()
    assert lc.unknown_flags(new, full) == {} and lc.match_build(new, full) == new
    assert lc.model_view(new, "big") == lc.model_view(text, "big")  # what the build knows stays as it was
    assert "--no-mmap --fork-only 2" in new  # another llama-server's command: its own flags
    small = lc.parse_help(HELP)  # a help that has not even --port: not read whole - nothing taken off
    assert lc.match_build(CONFIG, small) == CONFIG and lc.unknown_flags(CONFIG, small) == {}


# the reasoning part of Qwen3.8's chat template (RVN Q8_0, read from the user's file 2026-11-14): any depth but its own
# three is an exception, and llama.cpp answers 500; Flash-Next's takes «high» for «xhigh» first
QWEN38 = """{%- if enable_thinking is undefined or enable_thinking is true %}
    {%- set resolved_reasoning_effort = reasoning_effort|default('xhigh') %}
    {%- if resolved_reasoning_effort not in ('xhigh', 'medium', 'low') %}
        {{- raise_exception('Unexpected reasoning effort ' ~ reasoning_effort ~ '. Supported types are xhigh.') }}
    {%- endif %}
{%- endif %}"""
FLASH_NEXT = QWEN38.replace("    {%- if resolved_reasoning_effort not in",
                            "    {%- if resolved_reasoning_effort == 'high' %}\n"
                            "        {%- set resolved_reasoning_effort = 'xhigh' %}\n    {%- endif %}\n"
                            "    {%- if resolved_reasoning_effort not in")  # fmt: skip
GPT_OSS = "{%- if reasoning_effort is defined %}{{- 'Reasoning: ' + reasoning_effort }}{%- endif %}"


def test_the_reasoning_depths_a_models_chat_template_takes():
    """0.1.13 (found 2026-11-14: «Глубина: максимальная» with Qwen3.8 RVN - «Jinja Exception: Unexpected reasoning
    effort max»): the depths a template checks reasoning_effort against, in the hub's names, weakest first; a template
    that names none takes any word, or does not read it."""
    assert lc.template_efforts(QWEN38) == ["low", "medium", "xhigh"]
    assert lc.template_efforts(FLASH_NEXT) == ["low", "medium", "xhigh"]
    listed = "{%- if reasoning_effort in ['minimal', 'low', 'high'] %}x{% endif %}"
    assert lc.template_efforts(listed) == ["low", "high"]  # «minimal» is not one of the hub's
    for template in (GPT_OSS, "{{ messages }}", "", "{%- set x = join(['a']) %}"):
        assert lc.template_efforts(template) == []


def test_each_models_depths_from_its_file_or_its_template_file(tmp_path):
    """The template llama-server runs: the command's --chat-template-file, else its --chat-template, else the one in
    the model's file (its header only); none with --no-jinja. Read once per file, again when the file changes."""
    qwen = gguf(tmp_path / "qwen.gguf", {"general.architecture": "qwen35", "tokenizer.chat_template": QWEN38})
    plain = gguf(tmp_path / "plain.gguf", {"general.architecture": "llama"})  # no template of its own
    own = tmp_path / "own.jinja"
    own.write_bytes(FLASH_NEXT.replace("'low'", "'low', 'max'").encode())

    def model(name, flags):
        return (f'  "{name}":\n    cmd: |\n      ${{llama_server}}\n      {flags}\n'
                "      --host 127.0.0.1 --port ${PORT}\n\n")  # fmt: skip

    config = tmp_path / "config.yaml"
    check = QWEN38.splitlines()[2]  # the line that names the three, as a --chat-template of its own
    config.write_bytes(CONFIG.replace('  "big":', model("qwen", f'-m "{qwen.as_posix()}" --jinja')
                                      + model("own", f'-m "{qwen.as_posix()}" --chat-template-file "{own.as_posix()}"')
                                      + model("inline", f'-m "{plain.as_posix()}" --chat-template "{check}"')
                                      + model("legacy", f'-m "{qwen.as_posix()}" --no-jinja')
                                      + model("plain", f'-m "{plain.as_posix()}"')
                                      + model("gone", '-m "F:/nowhere/gone.gguf"')
                                      + '  "big":').encode())  # fmt: skip
    found = lc.efforts_now(config)
    assert found == {"qwen": ["low", "medium", "xhigh"], "own": ["low", "medium", "xhigh", "max"],
                     "inline": ["low", "medium", "xhigh"]}  # fmt: skip
    assert asyncio.run(lc.model_efforts(config)) == found

    own.write_bytes(GPT_OSS.encode())  # the template file changed: read anew
    os.utime(own, ns=(time.time_ns(), time.time_ns() + 10**9))
    assert "own" not in lc.efforts_now(config)
    config.unlink()  # no config: nothing known, no error
    assert asyncio.run(lc.model_efforts(config)) == {}


TOOLS_TEMPLATE = ("{%- if tools %}{{- '<tools>' }}{%- for tool in tools %}{{- tool | tojson }}{%- endfor %}"
                  "{{- '</tools>' }}{%- endif %}"
                  "{%- for message in messages %}{{- message.content }}{%- endfor %}")  # fmt: skip


def test_each_local_model_says_whether_its_chat_template_takes_tools(tmp_path):
    """«Стабилизация», portion 6 (the user's words: «В списке моделей нет отметки, какие умеют работать с
    инструментами»): a llama.cpp model takes tools when the template it runs reads them - its --chat-template-file,
    else the one in its file; not with --no-jinja; not known - a built-in template's name, a file that cannot be
    read - not said. The same reading as the depths: once per file."""
    assert lc.template_tools(TOOLS_TEMPLATE) and lc.template_tools("{% for tool in tools -%}x{% endfor %}")
    for template in (QWEN38, "{{ messages }}", "Use the tools you are given.", ""):
        assert not lc.template_tools(template)
    takes = gguf(tmp_path / "takes.gguf", {"general.architecture": "qwen35", "tokenizer.chat_template": TOOLS_TEMPLATE})
    plain = gguf(tmp_path / "plain.gguf", {"general.architecture": "llama", "tokenizer.chat_template": QWEN38})
    own = tmp_path / "own.jinja"
    own.write_bytes(TOOLS_TEMPLATE.encode())

    def model(name, flags):
        return (f'  "{name}":\n    cmd: |\n      ${{llama_server}}\n      {flags}\n'
                "      --host 127.0.0.1 --port ${PORT}\n\n")  # fmt: skip

    config = tmp_path / "config.yaml"
    config.write_bytes(CONFIG.replace('  "big":', model("takes", f'-m "{takes.as_posix()}" --jinja')
                                      + model("plain", f'-m "{plain.as_posix()}"')
                                      + model("own", f'-m "{plain.as_posix()}" --chat-template-file "{own.as_posix()}"')
                                      + model("legacy", f'-m "{takes.as_posix()}" --no-jinja')
                                      + model("named", f'-m "{takes.as_posix()}" --chat-template chatml')
                                      + model("gone", '-m "F:/nowhere/gone.gguf"')
                                      + '  "big":').encode())  # fmt: skip
    found = lc.tools_now(config)
    assert {k: found[k] for k in ("takes", "plain", "own", "legacy")} == {"takes": True, "plain": False, "own": True,
                                                                          "legacy": False}  # fmt: skip
    assert "named" not in found and "gone" not in found  # not known: not said
    assert asyncio.run(lc.model_tools(config)) == found
    config.unlink()
    assert asyncio.run(lc.model_tools(config)) == {}


def test_a_new_llama_cpp_gets_the_flags_it_takes_while_llama_swap_reads_the_file(tmp_path):
    """42.1: after the wizard updates llama.cpp, a flag the new build took away would stop llama-swap from starting
    the model. Under the lock the config's commands are written as the build spells them - the old name under its
    new one, the kinds of guessing it does not know and the flags it says were removed taken off - while llama-swap
    rereads the file the whole time (--watch-config): it sees the old file or the new one, never a part."""
    old = CONFIG.replace("      --jinja --temp 1.0\n",
                         "      --spec-type draft-simple,ngram-lookup --model-draft F:/models/draft.gguf\n"
                         "      --draft-max 8 --spec-ngram-size-n 4\n"
                         "      --draft-min 2 --jinja --temp 1.0\n")  # fmt: skip
    path = tmp_path / "config.yaml"
    path.write_text(old, encoding="utf-8")
    new = lc.match_build(old, lc.parse_help(HELP))
    seen, stop = [], threading.Event()

    def llama_swap():
        while not stop.is_set():
            with contextlib.suppress(OSError):  # the moment the file is replaced
                seen.append(path.read_text(encoding="utf-8"))
            time.sleep(0.002)

    reader = threading.Thread(target=llama_swap)
    reader.start()
    try:
        time.sleep(0.05)
        lc.write(path, new)
        deadline = time.monotonic() + 5
        while new not in seen and time.monotonic() < deadline:
            time.sleep(0.01)
    finally:
        stop.set()
        reader.join()
    assert set(seen) == {old, new}
    lines = new.split('  "big":')[1].split('  "huge":')[0].splitlines()
    assert "      --spec-type draft-simple --model-draft F:/models/draft.gguf" in lines  # a name the build takes stays
    # the old names under the new ones; a flag it took away that has none - off
    assert "      --spec-draft-n-max 8" in lines and "      --spec-draft-n-min 2 --jinja --temp 1.0" in lines
    assert lc.model_view(new, "big")["spec"] == {"type": "draft-simple", "draft": "F:/models/draft.gguf",
                                                 "draft_gpu_layers": "auto", "draft_max": 8,
                                                 "draft_cache_type": ""}  # fmt: skip

    def outside(text):
        head, rest = text.split('  "big":')
        return head + rest.split('  "huge":')[1]

    assert outside(new) == outside(old)  # the other models as they were
    assert lc.match_build(new, lc.parse_help(HELP)) == new  # the second time: nothing to change
    # a build that knows no guessing ahead: each of its flags off, lines left empty away, the rest as it was
    bare = lc.match_build(old, lc.parse_help(HELP.split("----- speculative params -----")[0]))
    assert lc.model_view(bare, "big")["spec"]["type"] == "" and "draft" not in bare.split('  "big":')[1]
    assert lc.model_view(bare, "big")["command"] == lc.model_view(CONFIG, "big")["command"]
    assert outside(bare) == outside(old)


def test_the_window_writes_the_experts_cache_by_the_builds_word(hub, tmp_path):
    """44.5: the experts' cache the window asks for is written only for a build that has --moe-cache-mib: the API asks
    the config's llama-server (its --help, once per file); a build without it - refused, the file as it was."""
    server = help_server(tmp_path / "b11899")
    text = CONFIG.replace('"D:/llama.cpp/llama-server.exe"', f'"{server.as_posix()}"')
    hub.config.write_text(text, encoding="utf-8")
    done = hub.put("/v1/llama/models/big", json={"changes": {"gpu_layers": "all", "cpu_moe": True,
                                                             "moe_cache_mib": 4096}})  # fmt: skip
    assert done.status_code == 200, done.text
    view = lc.model_view(hub.config.read_text(encoding="utf-8"), "big")
    assert (view["cpu_moe"], view["moe_cache_mib"]) == (True, 4096)
    older = HELP.replace(MOE_CACHE_HELP, "")
    (tmp_path / "b11899" / "help.py").write_text(f"import sys\nsys.stdout.write({older!r})\n", encoding="utf-8")
    server.write_text(server.read_text(encoding="utf-8") + "rem another build\n", encoding="utf-8")
    before = hub.config.read_text(encoding="utf-8")
    refused = hub.put("/v1/llama/models/big", json={"changes": {"moe_cache_mib": 2048}})
    assert refused.status_code == 422 and "кэша экспертов" in refused.json()["detail"]
    assert hub.config.read_text(encoding="utf-8") == before
    off = hub.put("/v1/llama/models/big", json={"changes": {"cpu_moe": False, "moe_cache_mib": 0}})
    assert off.status_code == 200 and not lc.model_view(hub.config.read_text(encoding="utf-8"), "big")["cpu_moe"]


def test_a_model_under_a_new_id_and_name():
    """36.1 (2026-11-08): a model added under its file's name gets its own: the block's key, its name and the name in
    its description; every other line as it was."""
    block = ('  "sha256-aa":\n    name: "Source"\n    description: "Source: файл на этом компьютере, добавлен AFO."\n'
             '    cmd: |\n      ${llama_server} -m "C:/b/sha256-aa"\n'
             '      --host 127.0.0.1 --port ${PORT}')  # fmt: skip
    text = lc.add_model(CONFIG, "sha256-aa", block)
    new = lc.rename_model(text, "sha256-aa", "gemma4-12b", "gemma4:12b")
    assert new == text.replace('"sha256-aa":', '"gemma4-12b":').replace('name: "Source"', 'name: "gemma4:12b"').replace(
        '"Source: файл', '"gemma4:12b: файл')  # fmt: skip
    assert lc.model_view(new, "gemma4-12b")["file"] == "C:/b/sha256-aa"
    with pytest.raises(lc.ConfigError):
        lc.rename_model(text, "nope", "x", "x")
    with pytest.raises(lc.ConfigError):
        lc.rename_model(text, "sha256-aa", "big", "x")  # taken
    grouped = text + 'groups:\n  main:\n    members:\n      - "sha256-aa"\n'
    with pytest.raises(lc.ConfigError):
        lc.rename_model(grouped, "sha256-aa", "x", "x")  # llama-swap would refuse a group with a member gone


def test_a_command_afo_does_not_read_breaks_nothing_else(hub):
    """The audit of internal errors, part 3, step 3.6 (ВО16): `-ngl all` in one model's command - b11899 takes the
    word, its own --help says so (HELP) - was an `int("all")`: a ValueError where only ConfigError is caught. The whole
    list of launch settings answered 500, no local model said whether it takes tools or which depths, the commands
    could not be fitted to a new llama.cpp. The same with `-c 32k`, `-np auto`, and a file saved not in UTF-8. Now the
    words the build takes for the layers are read; a number the hub does not read is kept as written and its field
    marked (`as_written`) - it comes back to the file unchanged when another field is saved; a file not in UTF-8 is
    shown, and not changed. The file is on the disk, another thread reads it while the hub writes."""
    odd = CONFIG.replace("-ngl 99 -fa on -c 32768", "-ngl all -fa on -c 32k").replace(
        "--fit on -fa on -c 16384 --no-mmap",
        '-ngl auto -fa on -c 16384 -np auto -t many --chat-template "{%- if tools %}t{%- endif %}"')  # fmt: skip
    assert odd.count("32k") == 1 and odd.count("-np auto") == 1
    hub.config.write_bytes(odd.encode())
    stop, torn = threading.Event(), []

    def reader():  # another program reads the file all the while, as llama-swap's --watch-config does
        while not stop.is_set():
            with contextlib.suppress(OSError):
                text = hub.config.read_bytes().decode("utf-8")
                if list(lc.model_blocks(text)) != ["fast", "big", "huge"]:
                    torn.append(text)
            time.sleep(0.005)

    reading = threading.Thread(target=reader)
    reading.start()
    try:
        listed = hub.get("/v1/llama/models")
        assert listed.status_code == 200, listed.text
        models = {m["id"]: m for m in listed.json()["models"]}
        assert list(models) == ["fast", "big", "huge"]  # the others are there too
        big, huge = models["big"], models["huge"]
        assert (big["gpu_layers"], big["context"], big["as_written"]) == ("all", 0, {"context": "32k"})
        assert (huge["gpu_layers"], huge["context"], huge["parallel"], huge["threads"]) == ("auto", 16384, 1, 0)
        assert huge["as_written"] == {"parallel": "auto", "threads": "many"}
        assert "as_written" not in models["fast"] and "problem" not in listed.json()
        done = hub.put("/v1/llama/models/big", json={"changes": {"cache_type": "q4_0", "ttl": 300}})
        assert done.status_code == 200 and done.json()["changed"] and done.json()["verified"], done.text
    finally:
        stop.set()
        reading.join()
    assert not torn, "a reader saw the file half written"
    written = hub.config.read_bytes().decode("utf-8")
    assert "      -ngl all -fa on -c 32k -ctk q4_0 -ctv q4_0 -np 1" in written.splitlines()  # as written: unchanged
    assert written.split('  "huge":')[1] == odd.split('  "huge":')[1]
    assert asyncio.run(lc.model_tools(hub.config)) == {"huge": True}  # one odd command hid every model's
    assert lc.match_build(written, lc.parse_help(full_help(written))) == written  # a new llama.cpp: nothing to fit

    # a block of AFO's Strata: its metadata's numbers, a comment after one
    strata = CONFIG.replace("      context: 65536\n", '      context: 64k\n      parallel: 2  # two chats\n'
                                                       '      localchat_install: "i1"\n')  # fmt: skip
    fast = lc.model_view(strata, "fast")
    assert (fast["strata"]["context"], fast["strata"]["parallel"], fast["as_written"]) == (0, 2, {"context": "64k"})

    # the file saved in the computer's own encoding (a comment in Russian): shown, and not changed
    FakeLlamaSwap.frozen = written  # llama-swap goes on with the file it read
    ansi = written.replace("one address for every local model", "один адрес для всех моделей").encode("cp1251")
    hub.config.write_bytes(ansi)
    listed = hub.get("/v1/llama/models")
    assert listed.status_code == 200, listed.text
    assert [m["id"] for m in listed.json()["models"]] == ["fast", "big", "huge"] and "UTF-8" in listed.json()["problem"]
    refused = hub.put("/v1/llama/models/big", json={"changes": {"cache_type": "f16"}})
    assert refused.status_code == 422 and "UTF-8" in refused.json()["detail"], refused.text
    assert hub.config.read_bytes() == ansi and not lc.backups(hub.config)[1:]  # not a byte of it, no copy made
    assert asyncio.run(lc.model_tools(hub.config)) == {"huge": True}


# --- a model's command read and changed as llama-swap reads it (the audit of internal errors, part 4: ВО19, ВО20) ---

# what a person writes to switch a model's thinking off: a JSON in double quotes, its own quotes escaped
KWARGS = '--chat-template-kwargs "{\\"enable_thinking\\":false}"'


def windows_words(command):
    """A command line split into its words by Windows itself (CommandLineToArgvW): what a program started with it
    gets."""
    import ctypes  # this helper's only

    shell32, count = ctypes.windll.shell32, ctypes.c_int()
    shell32.CommandLineToArgvW.restype = ctypes.POINTER(ctypes.c_wchar_p)
    shell32.CommandLineToArgvW.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_int)]
    ctypes.windll.kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    words = shell32.CommandLineToArgvW(command, ctypes.byref(count))
    try:
        return [words[i] for i in range(count.value)]
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.cast(words, ctypes.c_void_p))


def the_program_gets(text, model_id):
    """The words llama-swap starts a model's program with, read from the file past the hub's reader of commands - as
    the real llama-swap was seen to read a `cmd: |` block (v267 on Windows, 2026-12-01): a line that is only a comment
    is thrown away, a `\\` at a line's end is taken off, the lines are one command, split as Windows splits it."""
    lines = text.splitlines()
    key = lines.index(f'  "{model_id}":')
    head = next(i for i in range(key + 1, len(lines)) if lines[i].strip() == "cmd: |")
    deep = len(lines[head]) - len(lines[head].lstrip())
    kept = []
    for line in lines[head + 1 :]:
        if line.strip() and len(line) - len(line.lstrip()) <= deep:
            break
        said = line.strip()
        if not said.startswith("#"):
            kept.append(said[:-1] + " " if said.endswith("\\") else said)
    command = " ".join(kept)
    for name, value in lc.macros(text).items():
        command = command.replace(f"${{{name}}}", value)
    if os.name != "nt":  # M2.3: llama-swap on a Mac - shlex.Posix.Split (internal/config/commands.go), a POSIX shell's
        return shlex.split(command)  # words: quotes and `\` as sh takes them, `'` a quote too
    return windows_words(command)


def line_with(text, word):
    return next(line for line in text.splitlines() if word in line)


def saved_under_a_reader(path, text):
    """The text written over the file (llama_config.write) while another thread reads the file the whole time, as
    llama-swap's --watch-config does: what it saw."""
    seen, stop = [], threading.Event()

    def llama_swap():
        while not stop.is_set():
            with contextlib.suppress(OSError):  # the moment the file is replaced
                seen.append(path.read_bytes().decode("utf-8"))
            time.sleep(0.002)

    reader = threading.Thread(target=llama_swap)
    reader.start()
    try:
        time.sleep(0.05)
        lc.write(path, text)
        deadline = time.monotonic() + 5
        while text not in seen and time.monotonic() < deadline:
            time.sleep(0.01)
    finally:
        stop.set()
        reader.join()
    return seen


def test_a_changed_flag_changes_only_its_own_word_in_the_line(tmp_path):
    """The audit of internal errors, part 4, step 4.4 (ВО20): every rewrite split a line of a command into words and
    joined them back with single spaces - fitting the commands to a new llama.cpp («Обновить движок», the hub's
    start), a change of any flag of the line. `"{\\"enable_thinking\\":false}"` was read as two words, and the space
    put between them made the key « enable_thinking»: the model started and went on thinking, without a word. A
    person's alignment - two spaces, a tab - went too. Now a word changed, taken off or added leaves every other byte
    of its line, a line no flag of which changed is not written anew, and `\\"` inside double quotes is a quote
    character of the word, as llama-swap gives it to the program. The file is on the disk, another thread reads it
    while it is written."""
    flags = f"      -ngl 99  -fa on\t-c 32768   {KWARGS} -ctk q8_0 -ctv q8_0 -np 1  "
    text = CONFIG.replace("      -ngl 99 -fa on -c 32768 -ctk q8_0 -ctv q8_0 -np 1", flags).replace(
        "      --jinja --temp 1.0", "      --jinja   --draft-max 8  --temp 1.0")  # fmt: skip
    assert text.count(KWARGS) == 1 and text.count("--draft-max 8") == 1
    path = tmp_path / "config.yaml"
    path.write_bytes(text.encode())
    build = lc.parse_help(HELP)

    # a new llama.cpp that took --draft-max away: its new name in that word's place, nothing else of the file
    fitted = lc.match_build(text, build)
    assert line_with(fitted, "--chat-template-kwargs") == flags
    assert fitted == text.replace("--draft-max 8", "--spec-draft-n-max 8")
    assert lc.match_build(fitted, build) == fitted
    # a flag it took away with nothing for it, on the JSON's own line: its two words go, a gap with each
    removed = fitted.replace(f"   {KWARGS}", f" --spec-ngram-size-n 4   {KWARGS}")
    assert removed != fitted and lc.match_build(removed, build) == fitted
    assert set(saved_under_a_reader(path, fitted)) == {text, fitted}

    # the window changes the flags beside the JSON: their words only
    new = lc.edit(fitted, "big", {"context": 49152, "parallel": 2})
    assert line_with(new, "--chat-template-kwargs") == flags.replace("32768", "49152").replace("-np 1", "-np 2")
    assert new == fitted.replace("32768", "49152").replace("-np 1", "-np 2")
    assert set(saved_under_a_reader(path, new)) == {fitted, new}
    on_disk = path.read_bytes().decode("utf-8")
    assert on_disk == new and list(lc.model_blocks(on_disk)) == ["fast", "big", "huge"]
    # a flag taken off - its words and one gap; a new one - after the line's last word
    auto = lc.edit(fitted, "big", {"gpu_layers": "auto"})
    changed = line_with(auto, "--chat-template-kwargs")
    assert changed == flags.replace("-ngl 99  ", "").replace("-np 1", "-np 1 --fit on")
    assert auto.replace(changed, flags) == fitted
    # nothing asked for, or what the file says already: not a byte changes
    same = {"context": 32768, "gpu_layers": "all", "flash_attn": "on", "cache_type": "q8_0", "parallel": 1}
    assert lc.edit(fitted, "big", {}) == fitted and lc.edit(fitted, "big", same) == fitted

    # the words as the program gets them: the JSON whole, its quotes plain - and the flags after it
    view = lc.model_view(on_disk, "big")
    words = lc.arguments(view["command"])
    assert '{"enable_thinking":false}' in words and words == the_program_gets(on_disk, "big")
    assert (view["context"], view["parallel"], view["cache_type"]) == (49152, 2, "q8_0")
    # a JSON with spaces and a flag's name inside is one word all the same: the flag after it is the one read and set
    spaced = on_disk.replace(KWARGS, '--chat-template-kwargs "{\\"enable_thinking\\": false, \\"note\\": \\"-np 4\\"}"')
    view = lc.model_view(spaced, "big")
    assert view["parallel"] == 2 and "as_written" not in view
    assert lc.arguments(view["command"]) == the_program_gets(spaced, "big")
    assert '{"enable_thinking": false, "note": "-np 4"}' in lc.arguments(view["command"])
    assert lc.edit(spaced, "big", {"parallel": 3}) == spaced.replace("-np 2", "-np 3")


# blocks written by hand, as the finding's (ВО19): a comment line above the real one, lines that end in `\`, a flag
# given twice; a `#` inside a line is not a comment for llama-swap
BY_HAND = """
  "commented":
    name: "A comment above the real line"
    cmd: |
      ${llama_server} -m "F:/models/c.gguf"
      # -c 8192 -ngl 20   --draft-max 8
      -c 4096 -ngl 10 -fa on
        # by hand: do not move
      --host 127.0.0.1 --port ${PORT} # tail
    metadata:
      context: 4096

  "continued":
    name: "Lines that end in a backslash"
    cmd: |
      ${llama_server} \\
      -m "F:/models/k.gguf" \\
      -c \\
      8192 -fa on \\
      -t \\
      8 \\
      --draft-max \\
      4 \\
      --spec-ngram-size-n \\
      3 \\
      --host 127.0.0.1 --port ${PORT}
    metadata:
      context: 8192

  "twice":
    name: "A flag given twice"
    cmd: |
      ${llama_server} -m "F:/models/t.gguf"
      -c 4096 -ngl 10 -t 4
      --jinja --ctx-size 8192 -t 8
      --host 127.0.0.1 --port ${PORT}
    metadata:
      context: 8192

  "bare":
    name: "No flag of the window's yet"
    cmd: |
      ${llama_server} -m "F:/models/b.gguf" --jinja \\
      # -np 4
      --host 127.0.0.1 --port ${PORT}
"""


def test_a_command_is_read_and_changed_as_llama_swap_reads_it(tmp_path):
    """The audit of internal errors, part 4, step 4.3 (ВО19): in a `cmd: |` block written by hand the hub took a
    comment line and a `\\` at a line's end for the command's own words. The sheet showed `-c 8192 -ngl 20` of a
    comment above the real line; a save changed the comment and said «записано» while llama-server went on with the
    old numbers; a new flag was put after a line's `\\` - the program got a `\\` for a word and the model did not
    start; of a flag given twice the first was read and changed, and llama.cpp takes the last. Now the command is
    read as the real llama-swap was seen to read it (v267, 2026-12-01): a line that is only a comment is none of it -
    not read, not changed, no place for a new flag; a `\\` at a line's end is taken off - a flag and its value may
    stand on two lines; a `#` inside a line is a word; the last of a repeated flag is the one read and set, and each
    of them goes when the flag is taken off. The file is on the disk, another thread reads it while it is written;
    what the program would get is read from it past the hub's reader (the_program_gets)."""
    from hub import tuning  # its launch of a model past llama-swap reads the command with the same reader

    text = CONFIG + BY_HAND
    models = ("commented", "continued", "twice", "bare")
    path = tmp_path / "config.yaml"
    path.write_bytes(text.encode())
    assert list(lc.model_blocks(text)) == ["fast", "big", "huge", *models]

    # read: the real numbers, and the command as llama-swap would run it
    commented, continued, twice = (lc.model_view(text, model) for model in models[:3])
    assert (commented["context"], commented["gpu_layers"]) == (4096, 10)
    assert (continued["context"], continued["threads"], continued["flash_attn"]) == (8192, 8, "on")
    assert continued["spec"]["draft_max"] == 4 and "as_written" not in continued
    assert (twice["context"], twice["threads"], twice["gpu_layers"]) == (8192, 8, 10)
    for model in models:
        view = lc.model_view(text, model)
        assert view["editable"] and lc.arguments(view["command"]) == the_program_gets(text, model)
        assert "\\" not in view["command"] and "8192 -ngl 20" not in view["command"] and "-np 4" not in view["command"]
    assert lc.arguments(commented["command"])[-3:] == ["${PORT}", "#", "tail"]  # a `#` inside a line: the program's

    def saved(new, model, before=text):
        """A change written to the file beside its reader; the words the program would get after it - the same by
        the hub's reader and past it."""
        path.write_bytes(before.encode())
        assert set(saved_under_a_reader(path, new)) == {before, new}
        on_disk = path.read_bytes().decode("utf-8")
        assert on_disk == new and list(lc.model_blocks(on_disk)) == ["fast", "big", "huge", *models]
        words = the_program_gets(on_disk, model)
        assert lc.arguments(lc.model_view(on_disk, model)["command"]) == words
        return words

    def after(words, flag):
        return [words[i + 1] for i, word in enumerate(words) if word == flag]

    # a comment line above the real one: the real line changes, the comment not by a byte; a new flag - to a real line
    new = lc.edit(text, "commented", {"context": 16384, "gpu_layers": 30})
    assert new == text.replace("-c 4096 -ngl 10 -fa on", "-c 16384 -ngl 30 -fa on").replace(
        "      context: 4096", "      context: 16384")  # fmt: skip
    words = saved(new, "commented")
    assert (after(words, "-c"), after(words, "-ngl")) == (["16384"], ["30"])
    auto = lc.edit(text, "commented", {"gpu_layers": "auto", "parallel": 2})
    assert auto == text.replace("-c 4096 -ngl 10 -fa on", "-c 4096 -fa on --fit on -np 2")
    alone = text.replace("-c 4096 -ngl 10 -fa on", "-c 4096 -ngl 10 -fa")  # a flag that ends its line with no value:
    given = lc.edit(alone, "commented", {"flash_attn": "off"})  # the next line's --host is not its value
    assert given == alone.replace("-c 4096 -ngl 10 -fa", "-c 4096 -ngl 10 -fa off")
    bare = lc.edit(text, "bare", {"parallel": 2})  # the line before --host is a comment: the one before it, in its `\`
    assert bare == text.replace('"F:/models/b.gguf" --jinja \\', '"F:/models/b.gguf" --jinja -np 2 \\')
    assert after(saved(bare, "bare"), "-np") == ["2"]

    # lines that end in `\`: a value on the next line is the flag's; a new flag stands before the `\`, and before a
    # flag whose value is on the next line; a flag taken off takes its value from the next line with it
    changes = {"context": 16384, "gpu_layers": 20, "threads": 0}
    new = lc.edit(text, "continued", changes)
    assert new == text.replace(
        "      -c \\\n      8192 -fa on \\", "      -ngl 20 -c \\\n      16384 -fa on \\").replace(
        "      -t \\\n      8 \\", "       \\\n       \\").replace(
        '      context: 8192\n\n  "twice"', '      context: 16384\n\n  "twice"')  # fmt: skip
    words = saved(new, "continued")
    assert words == ["D:/llama.cpp/llama-server.exe", "-m", "F:/models/k.gguf", "-ngl", "20", "-c", "16384", "-fa",
                     "on", "--draft-max", "4", "--spec-ngram-size-n", "3", "--host", "127.0.0.1", "--port",
                     "${PORT}"]  # fmt: skip
    # the tuning's own launch of the model with these settings: the same words
    assert tuning.spec_command(text, "continued", changes, None, 4321) == [w.replace("${PORT}", "4321") for w in words]
    off = lc.edit(text, "continued", {"spec_type": "none"})  # guessing ahead off: --draft-max and the 4 under it
    assert off == text.replace("      --draft-max \\\n      4 \\", "       \\\n       \\")
    assert "--draft-max" not in saved(off, "continued") and "4" not in the_program_gets(off, "continued")

    # a flag given twice: the last is the one llama.cpp takes - set there; taken off - each of them
    new = lc.edit(text, "twice", {"context": 16384, "threads": 0})
    assert new == text.replace("-c 4096 -ngl 10 -t 4", "-c 4096 -ngl 10").replace(
        "--jinja --ctx-size 8192 -t 8", "--jinja --ctx-size 16384").replace(
        '      context: 8192\n\n  "bare"', '      context: 16384\n\n  "bare"')  # fmt: skip
    words = saved(new, "twice")
    assert (after(words, "-c"), after(words, "--ctx-size"), "-t" in words) == (["4096"], ["16384"], False)
    view = lc.model_view(new, "twice")
    assert (view["context"], view["threads"]) == (16384, 0)

    # nothing asked for: not a byte
    assert all(lc.edit(text, model, {}) == text for model in models)
    assert lc.edit(text, "twice", {"context": 8192, "threads": 8, "gpu_layers": 10}) == text

    # a new llama.cpp: the comment lines stay as they are, a flag's value is taken from the next line with it
    build = lc.parse_help(HELP)
    fitted = lc.match_build(text, build)
    assert fitted == text.replace("      --draft-max \\", "      --spec-draft-n-max \\").replace(
        "      --spec-ngram-size-n \\\n      3 \\\n", "")  # fmt: skip
    assert lc.match_build(fitted, build) == fitted
    words = saved(fitted, "continued")
    assert after(words, "--spec-draft-n-max") == ["4"] and "3" not in words and "--draft-max" not in words

    # a picture model's flags (with_flags): one named only in a comment is not there yet; it goes before the `\`
    pictures = text + ('\n  "pictures":\n    cmd: |\n      ${sd_server} \\\n      --diffusion-model "F:/p.gguf" \\\n'
                       "      # --max-vram 8\n      --listen-ip 127.0.0.1 --listen-port ${PORT}\n")  # fmt: skip
    given = lc.with_flags(pictures, "pictures", ["--max-vram", "12", "--diffusion-model", "F:/other.gguf"])
    assert given == pictures.replace('"F:/p.gguf" \\', '"F:/p.gguf" --max-vram 12 \\')
    assert lc.with_flags(given, "pictures", ["--max-vram", "12"]) == given


QUOTED = """
  "single":
    name: "Quotes of all kinds"
    cmd: |
      ${llama_server} -m 'F:/models/a b.gguf'
      --alias="a b" -c 8192 "a b"c a\\"b
      --host 127.0.0.1 --port ${PORT}
"""


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' own split of a command line")
def test_a_commands_words_are_read_as_windows_splits_them(tmp_path):
    """The audit of internal errors, ВО84 (the real llama-swap v267 on Windows): `-m 'F:/a b.gguf'` - the program gets
    two words, `'F:/a` and `b.gguf'` (Windows takes a single quote for a letter), and AFO read one, `F:/a b.gguf`: the
    sheet showed a file the program never got, the memory was estimated by it, and the tuning started llama-server
    with words llama-swap does not give it. Beside it a quote inside a word (`--alias="a b"`, `"a b"c`) and `a\\"b`
    outside quotes. Now the words are read by Windows' own rules - the same as a real program started with the line
    gets, and as the system's own CommandLineToArgvW splits it -, and the sheet says why the file is not there: the
    single quotes."""
    text = CONFIG + QUOTED
    view = lc.model_view(text, "single")
    words = lc.arguments(view["command"])
    assert words == the_program_gets(text, "single")
    probe = tmp_path / "argv.py"
    probe.write_text("import json, sys\nprint(json.dumps(sys.argv[1:]))\n", encoding="utf-8")
    line = f'"{sys._base_executable}" "{probe}" {view["command"].split(" ", 1)[1]}'  # the program's own word: python
    assert json.loads(subprocess.run(line, capture_output=True, text=True, check=True).stdout) == words[1:]
    assert words[1:9] == ["-m", "'F:/models/a", "b.gguf'", "--alias=a b", "-c", "8192", "a bc", 'a"b']
    assert view["file"] == "'F:/models/a" and view["context"] == 8192 and view["editable"]
    assert "одинарные кавычки" in view["problem"]
    assert "problem" not in lc.model_view(text, "big")
    new = lc.edit(text, "single", {"gpu_layers": 20})  # a change beside them leaves every word as it was
    changed = lc.arguments(lc.model_view(new, "single")["command"])
    assert changed == the_program_gets(new, "single") and "-ngl" in changed
    assert [w for w in changed if w not in ("-ngl", "20")] == words


SPLIT_QUOTE = """
  "split":
    name: "A path over two lines"
    cmd: |
      ${llama_server} -m "F:/models/a
      b.gguf" -c 8192
      --host 127.0.0.1 --port ${PORT}
"""


def test_a_quote_carried_over_to_the_next_line_is_said_in_words():
    """ВО84, its rest: llama-swap reads a `cmd` block's lines as one command, and AFO read each line on its own - a
    quote opened on one line and closed on the next (`-m "F:/models/a` / `b.gguf"`) gave the sheet the file
    `F:/models/a`, and a change wrote its words into lines as AFO split them. Now such a command is said in words: not
    shown as settings, not changed - config.yaml is edited by hand; the other models are read as before."""
    text = CONFIG + SPLIT_QUOTE
    with pytest.raises(lc.ConfigError, match="кавычка переходит на другую строку"):
        lc.model_view(text, "split")  # the old code: the file `F:/models/a`, editable
    with pytest.raises(lc.ConfigError, match="кавычка переходит на другую строку"):
        lc.edit(text, "split", {"gpu_layers": 20})
    assert lc.model_view(text, "big")["editable"] and lc.server_command(text) == "${llama_server}"
    closing = CONFIG + SPLIT_QUOTE.replace('-m "F:/models/a\n      b.gguf"', '-m "F:/models/a b.gguf"')
    assert lc.model_view(closing, "split")["file"] == "F:/models/a b.gguf"  # one line: read as before


def test_a_commands_words_on_macos_are_read_as_a_posix_shell_splits_them():
    """ВО84, the other system (the macOS port, M1-M5): llama-swap there splits a command as a POSIX shell does -
    single quotes quote, a backslash takes the next character. AFO reads it so there, as Python's shlex does."""
    import shlex

    for command in ("x -m 'F:/a b.gguf' -c 1", 'x --alias="a b" "a b"c d', "x a\\ b 'it'\\''s' \"q\\\"t\" \"b\\\\s\"",
                    "x \"keep\\x\" 'no \\ escape' --t \"{\\\"a\\\": 1}\"\t-n"):  # fmt: skip
        assert lc.arguments(command, windows=False) == shlex.split(command), command


# --- what llama-swap tells of a model, and when a write counts as read (the audit of internal errors, part 4: ВО17,
# ВО18) ---

BIG_METADATA = "    metadata:\n      engine: llama.cpp\n      context: 32768   # what the window shows\n"
OWN = CONFIG.replace(BIG_METADATA, "")  # "big" as a person writes a model: no `metadata:`, as "huge" has none
END = "    checkEndpoint: /health\n"  # the last line of "big" then
NEW_METADATA = "    metadata:\n      context: 49152\n"


def block_of(text, model_id):
    start, end = lc.model_blocks(text)[model_id]
    return text.splitlines()[start:end]


def test_a_new_context_is_written_into_the_blocks_metadata():
    """The audit of internal errors, part 4, step 4.1 (ВО17): llama-swap tells a model's context only when its block's
    `metadata:` has `context:` - AFO's own blocks have it, a person's have not. A change of the context wrote `-c N`
    and left the metadata as it was: a block without the line told no context, one with a quoted number («"32768"»)
    told the old one - and the hub, waiting for llama-swap to tell N, took the change back. Now a new context is
    written there too: over the number where the line is (quoted or not, its comment kept), as a new line where
    `metadata:` has none, with `metadata:` itself at the block's end where there is none - and every other byte of
    the file stays. What llama-swap would tell is read past the hub's reader (`told`)."""
    assert OWN != CONFIG and OWN.count(END) == 1 and told(block_of(OWN, "big")) == {"type": "model"}
    assert told(block_of(CONFIG, "big")) == {"engine": "llama.cpp", "context": 32768, "type": "model"}
    more = OWN.replace("-c 32768", "-c 49152")

    # no `metadata:`: made at the block's end - before the blank line and the next model, and a comment about it
    new = lc.edit(OWN, "big", {"context": 49152})
    assert new == more.replace(END, END + NEW_METADATA)
    assert told(block_of(new, "big")) == {"context": 49152, "type": "model"}
    assert [told(block_of(new, m)).get("context") for m in ("fast", "huge")] == [65536, None]  # the others' as before
    noted = OWN.replace('\n  "huge":', '\n  # the next one is half in RAM\n\n  "huge":')
    assert noted != OWN and lc.edit(noted, "big", {"context": 49152}) == noted.replace("-c 32768", "-c 49152").replace(
        END, END + NEW_METADATA)  # fmt: skip
    inside = OWN.replace(END, END + "    # checked by hand\n")  # a comment of the block's own: the metadata after it
    assert lc.edit(inside, "big", {"context": 49152}) == inside.replace("-c 32768", "-c 49152").replace(
        "    # checked by hand\n", "    # checked by hand\n" + NEW_METADATA)  # fmt: skip

    # the file's last block: with a newline at the file's end and without, before blank lines, a comment, a section
    last = "    metadata:\n      context: 32768"
    huge = CONFIG.replace("-c 16384", "-c 32768")
    assert lc.edit(CONFIG, "huge", {"context": 32768}) == huge + last + "\n"
    assert lc.edit(CONFIG[:-1], "huge", {"context": 32768}) == huge + last
    assert lc.edit(CONFIG + "\n\n", "huge", {"context": 32768}) == huge + last + "\n\n\n"
    groups = "\n# who works with whom\ngroups:\n  pair:\n    members: [big, huge]\n"
    assert lc.edit(CONFIG + groups, "huge", {"context": 32768}) == huge + last + "\n" + groups
    assert told(block_of(huge + last + "\n" + groups, "huge")) == {"context": 32768, "type": "model"}

    # `metadata:` without the line: added after its last one - also where it is empty, or not the block's last key
    bare = CONFIG.replace("      context: 32768   # what the window shows\n", "")
    assert lc.edit(bare, "big", {"context": 49152}) == bare.replace("-c 32768", "-c 49152").replace(
        "      engine: llama.cpp\n", "      engine: llama.cpp\n      context: 49152\n")  # fmt: skip
    empty = OWN.replace(END, END + "    metadata:   # nothing yet\n")
    assert lc.edit(empty, "big", {"context": 49152}) == empty.replace("-c 32768", "-c 49152").replace(
        "    metadata:   # nothing yet\n", "    metadata:   # nothing yet\n      context: 49152\n")  # fmt: skip
    first = OWN.replace(END, "    metadata:\n      engine: llama.cpp\n\n" + END)
    assert lc.edit(first, "big", {"context": 49152}) == first.replace("-c 32768", "-c 49152").replace(
        "      engine: llama.cpp\n\n", "      engine: llama.cpp\n      context: 49152\n\n")  # fmt: skip

    # the line is there: its number - a quoted one too, which llama-swap tells as a string - and nothing else of it
    for written in ('"32768"', "'32768'", "32768", "8192", "32k"):
        was = CONFIG.replace("context: 32768   # what", f"context: {written}   # what")
        new = lc.edit(was, "big", {"context": 49152})
        assert new == CONFIG.replace("32768", "49152"), written
        assert told(block_of(new, "big"))["context"] == 49152
    # ... on the key's own line, as a person may write it
    for written, after in (("{context: 32768}", "{context: 49152}"), ("{}", "{context: 49152}"),
                           ('{engine: "llama.cpp", context: "32768"}  # by hand',
                            '{engine: "llama.cpp", context: 49152}  # by hand'),
                           ("{vision: true}", "{context: 49152, vision: true}")):  # fmt: skip
        was = OWN.replace(END, END + f"    metadata: {written}\n")
        assert lc.edit(was, "big", {"context": 49152}) == more.replace(END, END + f"    metadata: {after}\n"), written
    # keys deeper than AFO writes them: the metadata as deep as the block's `cmd:`
    deep = ('models:\n  "deep":\n      cmd: |\n        "D:/llama.cpp/llama-server.exe" -m "F:/models/d.gguf" -c 4096\n'
            "        --host 127.0.0.1 --port ${PORT}\n")  # fmt: skip
    assert lc.edit(deep, "deep", {"context": 8192}) == deep.replace("-c 4096", "-c 8192") + (
        "      metadata:\n        context: 8192\n")  # fmt: skip

    # nothing new asked for: not a byte - no metadata made for a context the command has already, none for a change
    # of another setting; a line that says another number than the command is set right
    assert lc.edit(OWN, "big", {}) == OWN and lc.edit(OWN, "big", {"context": 32768}) == OWN
    assert lc.edit(OWN, "big", {"gpu_layers": 40, "context": 32768}) == OWN.replace("-ngl 99", "-ngl 40")
    quoted = CONFIG.replace("context: 32768   # what", 'context: "32768"   # what')
    assert lc.edit(quoted, "big", {"context": 32768}) == quoted and lc.edit(CONFIG, "big", {"context": 32768}) == CONFIG
    apart = CONFIG.replace("context: 32768   # what", "context: 8192   # what")
    assert lc.edit(apart, "big", {"context": 32768}) == CONFIG
    # what the hub waits for llama-swap to tell after a write: the metadata's context as the file has it
    assert [lc.told_context(text, "big") for text in (CONFIG, quoted, OWN, bare, empty)] == [
        "32768", "32768", None, None, None]  # fmt: skip
    assert lc.told_context(OWN.replace(END, END + "    metadata: {context: 8192}\n"), "big") == "8192"
    assert lc.told_context(CONFIG, "huge") is None and lc.told_context(CONFIG, "fast") == "65536"


def test_a_new_context_of_a_persons_own_block_is_taken(hub, monkeypatch):
    """The audit of internal errors, part 4, step 4.1 (ВО17), through the hub and the stand-in llama-swap, which
    tells of a model what its `metadata:` says and nothing more - as the real one (v267, 2026-12-01). «huge» is a
    block written by hand, without `metadata:`: its new context waited 15 s for llama-swap to tell a context it never
    tells, and came back with 502 «llama-swap не принял правку (ещё не перечитал файл) — конфиг возвращён»."""
    import httpx  # this test's only: what the stand-in tells, asked past the hub

    def tells(model_id):
        listed = httpx.get(hub.app.state.settings.llama_swap_url + "/v1/models").json()["data"]
        return next(m for m in listed if m["id"] == model_id)["meta"]["llamaswap"]

    def catalog(model_id):
        models = hub.get("/v1/models").json()["models"]
        return next(m for m in models if m["id"] == f"llama-swap/{model_id}")["capabilities"]["context"]

    assert tells("huge") == {"type": "model"} and catalog("huge") is None
    done = hub.put("/v1/llama/models/huge", json={"changes": {"context": 32768}})
    assert done.status_code == 200, done.json()
    assert done.json()["changed"] and done.json()["verified"] and done.json()["problem"] == ""
    text = hub.config.read_text(encoding="utf-8")
    assert text == CONFIG.replace("-c 16384", "-c 32768") + "    metadata:\n      context: 32768\n"
    assert tells("huge") == {"context": 32768, "type": "model"} and catalog("huge") == 32768
    # another setting of it, with the context it has: nothing new for llama-swap to tell - and no wait for it
    done = hub.put("/v1/llama/models/huge", json={"changes": {"context": 32768, "gpu_layers": 20}})
    assert done.status_code == 200 and done.json()["verified"], done.json()
    assert lc.model_view(hub.config.read_text(encoding="utf-8"), "huge")["gpu_layers"] == 20

    # a number a person put in quotes: llama-swap tells it as a string
    hub.config.write_text(CONFIG.replace("context: 32768   # what", 'context: "32768"   # what'), encoding="utf-8")
    assert tells("big")["context"] == "32768"
    done = hub.put("/v1/llama/models/big", json={"changes": {"gpu_layers": 40}})
    assert done.status_code == 200 and done.json()["verified"], done.json()
    assert tells("big")["context"] == "32768"  # not the hub's to rewrite while the context is not changed
    done = hub.put("/v1/llama/models/big", json={"changes": {"context": 49152}})
    assert done.status_code == 200 and done.json()["verified"], done.json()
    assert tells("big")["context"] == 49152 and catalog("big") == 49152

    # llama-swap that does not read the file: as before - the copy back, in words
    before = hub.config.read_text(encoding="utf-8")
    monkeypatch.setattr(FakeLlamaSwap, "frozen", before)
    refused = hub.put("/v1/llama/models/huge", json={"changes": {"context": 65536}})
    assert refused.status_code == 502 and "конфиг возвращён" in refused.json()["detail"]
    assert hub.config.read_text(encoding="utf-8") == before


WATCH_S, RELOAD_S = lc.WATCH_S, lc.RELOAD_S  # the real waits: the `hub` fixture's are 0 and 2 s


def test_a_change_counts_as_read_when_llama_swap_could_have_read_it(hub, monkeypatch):
    """The audit of internal errors, part 4, step 4.2 (ВО18): llama-swap looks at its file every 2 s (the real one,
    2026-12-01: a change was seen 0.4-1.4 s after the write). A change that is no new context has no sign of its own
    in llama-swap's list, and the hub said «verified» at once - before llama-swap had read the file: «Проверить
    запуск» right after the save met llama-swap stopping its models («group is shutting down») and the good change
    was taken back - or was answered by the model still loaded with the old settings, a false «ok». Now such a write
    counts as read not sooner than llama-swap could have looked at the file (WATCH_S, the tuning's own wait), a copy
    put back too; and a trial that meets «shutting down» all the same is asked once more before it is judged. The
    stand-in rereads the file 2 s after it changed, as --watch-config."""
    monkeypatch.setattr(lc, "WATCH_S", WATCH_S)
    monkeypatch.setattr(lc, "RELOAD_S", RELOAD_S)
    for name, value in (("reread_s", 2.0), ("read", None), ("stopping", 0)):
        monkeypatch.setattr(FakeLlamaSwap, name, value)

    def read_by_llama_swap():
        return (FakeLlamaSwap.read or ("", None))[0]

    assert hub.post("/v1/llama/models/big/trial").json()["ok"]  # loaded with the settings as they are
    started = time.monotonic()
    done = hub.put("/v1/llama/models/big", json={"changes": {"gpu_layers": 40}}).json()
    took = time.monotonic() - started
    assert done["changed"] and done["verified"]
    written = hub.config.read_text(encoding="utf-8")
    trial = hub.post("/v1/llama/models/big/trial").json()  # at once, as the window's «Проверить запуск»
    assert trial["ok"] and "restored" not in trial, trial
    assert hub.config.read_text(encoding="utf-8") == written and lc.model_view(written, "big")["gpu_layers"] == 40
    assert hub.app.state.llama_trial is None  # it starts with them: the copy is let go
    assert 2.0 <= took < 2.0 + WATCH_S + 2, f"the save took {took:.2f} s"
    # a copy put back: no other sign of a reread either
    back = hub.post("/v1/llama/restore", json={"backup": done["backup"]}).json()
    assert back["verified"] and hub.config.read_text(encoding="utf-8") == CONFIG
    assert read_by_llama_swap() == CONFIG, "«verified» before llama-swap had read the copy put back"
    # a new context is its own sign, as before: «verified» once llama-swap tells it
    done = hub.put("/v1/llama/models/big", json={"changes": {"context": 49152}}).json()
    assert done["verified"] and read_by_llama_swap() == hub.config.read_text(encoding="utf-8")

    # llama-swap still stopping its models when the trial comes: asked once more after a pause - then it is judged
    monkeypatch.setattr(lc, "WATCH_S", 0.0)
    monkeypatch.setattr(FakeLlamaSwap, "reread_s", 0.0)
    monkeypatch.setattr("hub.api.llama.TRIAL_RETRY_S", 0.2)
    hub.put("/v1/llama/models/big", json={"changes": {"gpu_layers": 30}})
    written = hub.config.read_text(encoding="utf-8")
    monkeypatch.setattr(FakeLlamaSwap, "stopping", 1)
    asked = len(FakeLlamaSwap.asked)
    trial = hub.post("/v1/llama/models/big/trial").json()
    assert trial["ok"] and "restored" not in trial and len(FakeLlamaSwap.asked) - asked == 2, trial
    assert hub.config.read_text(encoding="utf-8") == written
    # twice in a row: a failure as before - the change is taken back
    done = hub.put("/v1/llama/models/big", json={"changes": {"gpu_layers": 20}}).json()
    monkeypatch.setattr(FakeLlamaSwap, "stopping", 2)
    asked = len(FakeLlamaSwap.asked)
    trial = hub.post("/v1/llama/models/big/trial").json()
    assert not trial["ok"] and "shutting down" in trial["error"] and trial["restored"] == done["backup"], trial
    assert len(FakeLlamaSwap.asked) - asked == 2 and hub.config.read_text(encoding="utf-8") == written
    # a model that does not start is not asked twice
    hub.put("/v1/llama/models/big", json={"changes": {"gpu_layers": 20}})
    monkeypatch.setattr(FakeLlamaSwap, "fail", True)
    asked = len(FakeLlamaSwap.asked)
    trial = hub.post("/v1/llama/models/big/trial").json()
    assert not trial["ok"] and trial["restored"] and len(FakeLlamaSwap.asked) - asked == 1


def test_a_llama_swap_that_does_not_answer_is_not_waited_for_longer(monkeypatch):
    """ВО18, the other side: the wait for llama-swap's look at the file is made only when llama-swap answers - a hub
    without one (it is not started yet, or has fallen) keeps a write as before, after the same time."""
    monkeypatch.setattr(lc, "RELOAD_S", 0.5)
    started = time.monotonic()
    assert asyncio.run(lc.reloaded("http://127.0.0.1:9", ["big"], watch_s=30.0)) == (False, "llama-swap не отвечает")
    assert time.monotonic() - started < 10.0


def test_the_models_templates_are_read_from_a_config_that_begins_with_the_utf8_mark(tmp_path):
    """The audit of internal errors, ВО23, the two readers step 4.6 left: the depths of reasoning and whether a
    template takes tools were read from the file's bytes as they are - in a file saved with the UTF-8 mark `models:`
    on the first line was not found, and every local model lost both."""
    qwen = gguf(tmp_path / "qwen.gguf", {"general.architecture": "qwen35", "tokenizer.chat_template": QWEN38})
    config = tmp_path / "config.yaml"
    command = ["      D:/llama.cpp/llama-server.exe", f'      -m "{qwen.as_posix()}" --jinja']
    body = "\n".join(["models:", '  "qwen":', "    cmd: |", *command, "      --host 127.0.0.1 --port ${PORT}", ""])
    config.write_bytes(body.encode())
    efforts, tools = lc.efforts_now(config), lc.tools_now(config)
    assert efforts == {"qwen": ["low", "medium", "xhigh"]} and set(tools) == {"qwen"}
    config.write_bytes(lc.MARK + body.encode())
    assert lc.efforts_now(config) == efforts and lc.tools_now(config) == tools
    assert asyncio.run(lc.model_efforts(config)) == efforts and asyncio.run(lc.model_tools(config)) == tools
