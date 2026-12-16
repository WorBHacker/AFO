"""Local models from Hugging Face into llama-swap (stage 10.1, D37): a repository's files as variants, each judged
against the computer's memory, the download that goes on after a broken connection and counts only with the right
sha256, the model's block in the config, the trial run that tries smaller settings, and removal. A stand-in
Hugging Face serves a tiny GGUF model; the stand-in llama-swap of the 8.5 tests reads the same config."""

import asyncio
import base64
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import socket
import stat
import struct
import sys
import threading
import time
import zipfile
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path, PurePosixPath
from typing import ClassVar
from urllib.parse import parse_qs, unquote, urlparse

import httpx
import pytest
from starlette.testclient import TestClient

from common import gguf, llama_memory, picture_sizes
from common.paths import HOME_ENV, data_paths, engines_home
from hub import engines, hf, tuning, visual
from hub import llama_config as lc
from hub import model_install as mi
from hub.auth import create_client
from hub.gpu_card import TUNE
from hub.server import create_app
from hub.settings import HubSettings
from tests.folder_link import folder_link, remove_folder_link
from tests.test_chat import WS_HOST, drain_until
from tests.test_llama_config import CONFIG, FakeLlamaSwap

GIB = 1024**3


def tiny_gguf(size: int, *, layers: int = 8, context: int = 16384, architecture: str = "tiny",
              tokens: list[str] | None = None, eos: int = 1, types: tuple[int, ...] = ()) -> bytes:  # fmt: skip
    """A GGUF file of `size` bytes: a real header (the architecture's keys, then a tokenizer list), then filler.
    `tokens` - a vocabulary of its own (42.3), with its kind and end token after the list, as llama.cpp writes them;
    `types` - a table of tensors of these ggml types (portion 9), one each."""

    def string(text):
        data = text.encode()
        return struct.pack("<Q", len(data)) + data

    def pair(key, value):
        return string(key) + (struct.pack("<I", 8) + string(value) if isinstance(value, str)
                              else struct.pack("<II", 4, value))  # fmt: skip

    a = architecture
    keys = {"general.architecture": a, "general.name": "Tiny", f"{a}.block_count": layers,
            f"{a}.context_length": context, f"{a}.embedding_length": 256, f"{a}.attention.head_count": 4,
            f"{a}.attention.head_count_kv": 2}  # fmt: skip
    after = {} if tokens is None else {"tokenizer.ggml.model": "gpt2", "tokenizer.ggml.eos_token_id": eos}
    words = list("abc") if tokens is None else tokens
    out = b"GGUF" + struct.pack("<IQQ", 3, len(types), len(keys) + 1 + len(after))
    out += b"".join(pair(key, value) for key, value in keys.items())
    out += string("tokenizer.ggml.tokens") + struct.pack("<IIQ", 9, 8, len(words)) + b"".join(map(string, words))
    out += b"".join(pair(key, value) for key, value in after.items())
    out += b"".join(string(f"blk.{i}.ffn_up.weight") + struct.pack("<I2QIQ", 2, 256, 256, kind, 0)
                    for i, kind in enumerate(types))  # fmt: skip
    return out + bytes(range(256)) * ((size - len(out)) // 256) + b"\0" * ((size - len(out)) % 256)


FILES = {
    "Tiny-Q4_K_M.gguf": tiny_gguf(180_000),
    "Tiny-Q8_0.gguf": tiny_gguf(340_000),
    "BF16/Tiny-BF16-00001-of-00002.gguf": tiny_gguf(320_000),
    "BF16/Tiny-BF16-00002-of-00002.gguf": b"\1" * 320_000,
    "mmproj-Tiny-Q8_0.gguf": tiny_gguf(50_000),
    "mtp-Tiny-Q8_0.gguf": tiny_gguf(20_000),  # a speculative draft: not a variant
    "README.md": b"# Tiny\n",
}
PARAMS = 320_000  # bits a weight: Q4_K_M 4.5, Q8_0 8.5, BF16 16
SEARCH = [  # what the stand-in Hugging Face's search finds: its tags, and gguf.total - the count it read (32.5)
    {"id": "test/Tiny-GGUF", "downloads": 10, "likes": 2, "trendingScore": 1, "createdAt": "2026-09-01T00:00:00.000Z",
     "lastModified": "2026-10-01T00:00:00.000Z", "tags": ["license:mit", "gguf", "conversational", "code"],
     "gguf": {"total": PARAMS}},
    {"id": "someone/Big-27B-MTP-GGUF", "downloads": 7, "likes": 1, "trendingScore": 3,
     "createdAt": "2026-09-03T00:00:00.000Z",
     "lastModified": "2026-10-02T00:00:00.000Z", "tags": ["gguf", "conversational", "image-text-to-text"],
     "gguf": {"total": 460_730_096}},  # the count read from its projector (32.4)
    {"id": "someone/Tiny-abliterated-GGUF", "downloads": 5, "likes": 9, "trendingScore": 2,
     "createdAt": "2026-09-02T00:00:00.000Z",
     "lastModified": "2026-10-03T00:00:00.000Z", "tags": ["gguf", "conversational"], "gguf": {"total": 2_000_000_000}},
]  # fmt: skip


def _zip(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buffer.getvalue()


# a picture model (29.3): its files in three repositories, and the picture engine's pinned release on GitHub
PICTURES = {"test/Clip-GGUF": {"clip-Q4_K_M.gguf": b"C" * 50_000},  # a video model (29.8)
            "test/Umt5-GGUF": {"umt5-Q4_K_M.gguf": b"U" * 40_000},
            "test/Draw-GGUF": {"draw-Q4_0.gguf": b"D" * 70_000},
            "test/Words-GGUF": {"words-Q4_K_M.gguf": b"W" * 60_000},
            "test/Vae": {"split_files/vae/vae.safetensors": b"V" * 30_000},
            "test/Sound-Vae": {"vae/clip_audio_vae.safetensors": b"A" * 20_000},  # a video family's sound (52.4)
            "test/Quick-Decoder": {"small.safetensors": b"S" * 3_000},  # a Mac's small decoder (64.8)
            # a found model of Draw's family (47.5), quantized by someone else: its variants, no encoder or VAE
            "someone/Draw-More-GGUF": {"draw-more-Q2_K.gguf": b"d" * 20_000, "draw-more-Q4_0.gguf": b"d" * 40_000,
                                       "draw-more-Q8_0.gguf": b"d" * 80_000,
                                       "draw-more-F16.gguf": b"d" * 160_000},
            # 48.2: a video model in two halves (Wan2.2 A14B: HighNoise and LowNoise), its set's and a found one's -
            # one half without its pair; and a repository of two models and an encoder (unsloth's LTX-2.3, MiniMax)
            "test/Pair-GGUF": {"HighNoise/pair-HighNoise-Q4_0.gguf": b"H" * 30_000,
                               "LowNoise/pair-LowNoise-Q4_0.gguf": b"L" * 30_000},
            "someone/Pair-More-GGUF": {"pair_high_noise_Q4_0.gguf": b"h" * 25_000,
                                       "pair_low_noise_Q4_0.gguf": b"l" * 25_000,
                                       "pair_high_noise_Q8_0.gguf": b"h" * 50_000,
                                       "pair_low_noise_Q8_0.gguf": b"l" * 50_000,
                                       "pair_high_noise_Q2_K.gguf": b"h" * 12_000},
            "someone/Film-Two-GGUF": {"film-dev-Q4_0.gguf": b"f" * 40_000, "film-dev-UD-Q4_0.gguf": b"f" * 44_000,
                                      "distilled/film-distilled-Q4_0.gguf": b"F" * 41_000,
                                      "encoder-Q4_K_M.gguf": b"E" * 30_000},
            # stage 48's review, finding 1: a pair whose halves have one name, each in its folder, of one size
            "someone/Same-Name-GGUF": {"HighNoise/same-Q4_0.gguf": b"h" * 30_000,
                                       "LowNoise/same-Q4_0.gguf": b"l" * 30_000},
            # the fix after 0.1.16: an encoder in a gated repository (LTX-2.5's, elix3r's): its files - with a token
            "someone/Closed-Words-GGUF": {"closed-words-Q4_K_M.gguf": b"c" * 30_000},
            # («Стабилизация» portion 7) a video model for AMD cards, gated (Harsha001's LTX-2.5 ROCmFPX, 23.11): a
            # patched sd.cpp's format beside a plain one, its encoder in that format too
            "someone/Film-ROCmFPX-GGUF": {"film-dev-Q4_0_ROCMFP4.gguf": b"r" * 40_000,
                                          "film-dev-Q4_0.gguf": b"f" * 39_000,
                                          "encoder-Q8_0_ROCMFPX.gguf": b"e" * 30_000}}  # fmt: skip
CLOSED = {"someone/Closed-Words-GGUF", "someone/Film-ROCmFPX-GGUF", "someone/Gated-Chat-GGUF"}  # gated: «auto» in its
# info, 401 for a file without the token that may read it
ACCEPTED: set[str] = set()  # (portion 7) gated ones whose terms the key's account has accepted: their files to any key
BASES = {"someone/Draw-More-GGUF": ["base_model:test/Draw", "base_model:quantized:test/Draw"],  # its tags (47.2)
         "someone/Pair-More-GGUF": ["base_model:quantized:test/Pair"],
         "someone/Same-Name-GGUF": ["base_model:quantized:test/Pair"],
         "someone/Film-Two-GGUF": ["base_model:quantized:test/Film"],
         "someone/Film-ROCmFPX-GGUF": ["base_model:quantized:test/Film"]}  # fmt: skip
RENAMED = {"test/Old-Words-GGUF": "test/Words-GGUF"}  # a renamed repository: Hugging Face's 307 to the new name (47.9)
# draft models guessing ahead (42.3): their vocabulary is the model's, or one token is another
WORDS = [f"w{i}" for i in range(400)]
DRAFTS = {
    "test/Small-GGUF": {
        "Small-Q8_0.gguf": tiny_gguf(40_000, tokens=WORDS),
        "Big-Q8_0.gguf": tiny_gguf(200_000, tokens=WORDS),
        "Head-Q8_0.gguf": tiny_gguf(30_000, tokens=WORDS),  # 44.8: an MTP head beside the model
    },
    "test/Other-GGUF": {"Other-Q8_0.gguf": tiny_gguf(40_000, tokens=[*WORDS[:200], "x", *WORDS[201:]])},
}
# (portion 7) a chat model's variants beside formats AFO's llama.cpp does not read: ik_llama.cpp's, one ggml dropped
ODD = {"someone/Odd-GGUF": {"Odd-Q4_K_M.gguf": tiny_gguf(60_000), "Odd-IQ4_KS.gguf": tiny_gguf(50_000),
                            "Odd-Q4_0_4_4.gguf": tiny_gguf(55_000)},
       "someone/Gated-Chat-GGUF": {"Chat-Q4_K_M.gguf": tiny_gguf(60_000)},  # (step 4) a gated chat model's
       # (portion 9) names as usual, weights not: a fork's type (ik_llama.cpp's are 137 on), one ggml no longer reads
       "someone/Strange-GGUF": {"Strange-Q4_K_M.gguf": tiny_gguf(60_000, types=(12, 12, 140)),
                                "Strange-Q4_0.gguf": tiny_gguf(55_000, types=(2, 31)),
                                "Strange-Q8_0.gguf": tiny_gguf(70_000, types=(8, 0, 1))}}  # fmt: skip
REPOS = {**PICTURES, **DRAFTS, **ODD}  # served beside the Tiny model's: their info, tree and files


def _unix_zip(files: dict[str, tuple[bytes, int]]) -> bytes:
    """A zip as a Mac's `zip` makes it (M3.1): each file's Unix mode kept in it - the program's bit to run."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        for name, (data, mode) in files.items():
            member = zipfile.ZipInfo(name)
            member.create_system, member.external_attr = 3, (stat.S_IFREG | mode) << 16
            zf.writestr(member, data)
    return buffer.getvalue()


ENGINE = {f"sd-master-{engines.SD_TAG.rsplit('-', 1)[1]}-bin-win-cuda12-x64.zip":
          _zip({"sd-server.exe": b"MZ server", "ggml-cuda.dll": b"MZ"}),
          "cudart-sd-bin-win-cu12-x64.zip": _zip({"cudart64_12.dll": b"MZ"}),
          f"sd-master-{engines.SD_TAG.rsplit('-', 1)[1]}-bin-win-cpu-x64.zip":
          _zip({"sd-server.exe": b"MZ cpu server", "ggml-cpu-x64.dll": b"MZ"})}  # fmt: skip
# a Mac's (M3.1): one universal zip - Metal and the processor -, its sd-server without `.exe`
MAC_ENGINE = {f"sd-master-{engines.SD_TAG.rsplit('-', 1)[1]}-bin-Darwin-macOS-26.7.2-arm64.zip":
              _unix_zip({"sd-server": (b"#!/bin/sh\necho metal server\n", 0o755),
                         "libstable-diffusion.dylib": (b"\xcf\xfa\xed\xfe", 0o644)})}  # fmt: skip


class FakeHub(BaseHTTPRequestHandler):
    """Hugging Face's API and file downloads as LocalChat uses them: search, a repository's info and tree, files by
    Range (redirected to a 'CDN' on another host name), a gated repository that wants a token."""

    port = 0
    break_after: ClassVar[dict] = {}  # file -> bytes sent before the connection breaks (once)
    corrupt: ClassVar[set] = set()  # files served with a wrong byte (their sha256 will not match)
    slow = 0.0  # seconds a chunk
    github_slow = None  # seconds a chunk of the engine's archives: GitHub slower than Hugging Face (after 0.1.16)
    cdn_auth: ClassVar[list] = []  # the Authorization header each CDN request came with
    ranges: ClassVar[list] = []
    spans: ClassVar[list] = []  # (file, start, end) of each Range request with an end (a piece, 2026-11-05)
    no_ranges = False  # a server that ignores Range: the whole file, 200
    first_byte_s = 0.0  # (portion 7) seconds before a file's answer begins: a slow line's, the CDN's first byte
    overlong = 0  # bytes a piece's answer goes on past the end asked for (32.1)
    slow_once: ClassVar[dict] = {}  # a Range's first byte -> seconds a chunk, once: one bad connection (after 0.1.16)
    break_once: ClassVar[dict] = {}  # a Range's first byte -> bytes sent before that connection breaks, once
    active = peak = 0  # CDN requests being served at once
    searches: ClassVar[list] = []  # the query of each search (32.5)
    picture_auth: ClassVar[list] = []  # the Authorization header of each picture file's request
    github_auth: ClassVar[list] = []  # and of each engine archive's (GitHub's: never Hugging Face's token)
    licence = "mit"  # the Tiny model's (62: one that forbids commercial use)
    seen: ClassVar[list] = []  # the path of every request (ВО27: none after the hub's stop)
    page = github_page = False  # (ВО33) a network's sign-in page, 200, in place of Hugging Face's answer and GitHub's
    # (ВО93) answers of the right shape with fields of another kind: Hugging Face's search, the Tiny model's info and
    # tree; GitHub's release of the picture engine - "list" in its place, or "assets" of other shapes
    odd = False
    github_odd = ""
    lock = threading.Lock()

    def log_message(self, *args):
        pass

    def _json(self, body, status=200):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        url = urlparse(self.path)
        path = unquote(url.path)
        FakeHub.seen.append(path)
        repo = "test/Tiny-GGUF"
        if (self.page and path.startswith("/api/")) or (self.github_page and path.startswith("/repos/")):
            data = b"<html><body>Sign in to this network to go on</body></html>"
            self.send_response(200)
            self.send_header("content-type", "text/html")
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if old := next((o for o in RENAMED if path.startswith((f"/api/models/{o}/", f"/{o}/"))
                        or path == f"/api/models/{o}"), None):  # fmt: skip
            self.send_response(307)  # as Hugging Face sends it: the same path under the new name, on its own host
            self.send_header("Location", self.path.replace(old, RENAMED[old], 1))
            self.send_header("content-length", "0")
            self.end_headers()
        elif path == "/api/models" and self.odd:
            self._json([{"id": "test/Odd-GGUF", "downloads": "много", "likes": [1], "trendingScore": "x",
                         "tags": ["gguf", 5, {"a": 1}], "lastModified": 5, "pipeline_tag": 7, "gguf": ["total"],
                         "cardData": "mit"}, 5])  # fmt: skip
        elif path == "/api/models":  # as Hugging Face filters: every tag, the words in the id, the count it read
            query = parse_qs(url.query)
            FakeHub.searches.append(query)
            words = query.get("search", [""])[0].lower()
            found = [m for m in SEARCH if all(t in m["tags"] for t in query["filter"]) and words in m["id"].lower()]
            if "num_parameters" in query:
                bounds = dict(b.split(":") for b in query["num_parameters"][0].split(","))
                low, high = int(bounds.get("min", 0)), int(bounds.get("max", 10**15))
                found = [m for m in found if low <= (m["gguf"].get("total") or 0) <= high]
            if "author" in query:  # who put it there (41.2)
                found = [m for m in found if m["id"].startswith(query["author"][0] + "/")]
            found.sort(key=lambda m: m[query["sort"][0]], reverse=True)
            self._json(found[: int(query["limit"][0])])
        elif path == "/api/whoami-v2":
            ok = self.headers.get("Authorization") == "Bearer hf_good"
            self._json({"name": "tester"} if ok else {"error": "Invalid credentials"}, 200 if ok else 401)
        elif path in (f"/api/models/{repo}", "/api/models/test/Gated-GGUF"):
            if path.endswith("Gated-GGUF") and self.headers.get("Authorization") != "Bearer hf_good":
                self._json({"error": "gated"}, 401)
                return
            if self.odd:
                self._json({"id": repo, "sha": "abc123", "gated": False, "downloads": "много", "likes": None,
                            "cardData": ["mit"], "tags": ["license:mit", 5, {"a": 1}], "lastModified": 5,
                            "pipeline_tag": 7, "gguf": {"total": "много", "architecture": 3,
                                                        "context_length": "много"}})  # fmt: skip
                return
            self._json({"id": path.removeprefix("/api/models/"), "sha": "abc123", "gated": False, "downloads": 10,
                        "cardData": {"license": self.licence}, "tags": [f"license:{self.licence}"],
                        "lastModified": "2026-10-01",
                        "gguf": {"total": PARAMS, "architecture": "tiny", "context_length": 16384}})  # fmt: skip
        elif path in (f"/api/models/{repo}/tree/main", "/api/models/test/Gated-GGUF/tree/main"):
            self._json([{"type": "file", "path": name, "size": len(data), "oid": "x",
                         **({"lfs": {"oid": hashlib.sha256(data).hexdigest(), "size": len(data)}}
                            if name.endswith(".gguf") else {"size": "big", "lfs": "x"} if self.odd else {})}
                        for name, data in FILES.items()])  # fmt: skip
        elif path.startswith(f"/{repo}/resolve/"):
            name = path.split("/resolve/", 1)[1].split("/", 1)[1]
            self.send_response(302)
            self.send_header("Location", f"http://localhost:{self.port}/cdn/{name}")
            self.send_header("content-length", "0")
            self.end_headers()
        elif path.startswith("/cdn/"):
            self._file(path.removeprefix("/cdn/"))
        elif picture := next((r for r in REPOS if path.startswith((f"/api/models/{r}", f"/{r}/"))), None):
            files = REPOS[picture]
            if path == f"/api/models/{picture}":
                licence = [] if picture in BASES else ["license:apache-2.0"]  # leejet's FLUX.3 klein says none (47.9)
                self._json({"id": picture, "sha": "def456", "tags": [*licence, *BASES.get(picture, [])],
                            **({"gated": "auto"} if picture in CLOSED else {})})  # fmt: skip
            elif path.startswith(f"/api/models/{picture}/tree/"):  # at main or at a commit (the fix after 0.1.17)
                # as Hugging Face lists a gated repository to one it does not let in (elix3r's, 2026-11-19): 64
                # asterisks in place of each sha256
                hidden = self._shut(picture)
                self._json([{"type": "file", "path": name, "size": len(data),
                             "lfs": {"oid": "*" * 64 if hidden else hashlib.sha256(data).hexdigest(),
                                     "size": len(data)}}
                            for name, data in files.items()])  # fmt: skip
            else:  # /<repo>/resolve/<commit>/<path>
                FakeHub.picture_auth.append(self.headers.get("Authorization"))
                if self._shut(picture):
                    self._json({"error": f"Access to model {picture} is restricted"}, 401)  # as Hugging Face says it
                    return
                self._send_file(path.split("/resolve/", 1)[1].split("/", 1)[1], files)
        elif path == f"/repos/{engines.SD_CPP}/releases/tags/{engines.SD_TAG}":
            assets = [{"name": name, "browser_download_url": f"http://127.0.0.1:{self.port}/gh/{name}",
                       "size": len(data), "digest": "sha256:" + hashlib.sha256(data).hexdigest()}
                      for name, data in (ENGINE | MAC_ENGINE).items()]  # fmt: skip
            if self.github_odd == "list":
                self._json([{"tag_name": engines.SD_TAG, "assets": assets}])
            elif self.github_odd == "assets":
                odd = [5, {"name": 7}, *({"name": a["name"]} for a in assets)]  # no address; a name not in words
                self._json({"tag_name": engines.SD_TAG, "assets": odd})
            else:
                self._json({"tag_name": engines.SD_TAG, "assets": assets})
        elif path.startswith("/gh/"):
            FakeHub.github_auth.append(self.headers.get("Authorization"))
            self._send_file(path.removeprefix("/gh/"), ENGINE | MAC_ENGINE, slow=self.github_slow)
        else:
            self._json({"error": "not found"}, 404)

    def _shut(self, repo):
        """A gated repository's files closed to this request: no key that may read them, its terms not accepted."""
        return repo in CLOSED and repo not in ACCEPTED and self.headers.get("Authorization") != "Bearer hf_good"

    def _file(self, name):
        with FakeHub.lock:
            FakeHub.active += 1
            FakeHub.peak = max(FakeHub.peak, FakeHub.active)
        if self.first_byte_s:
            time.sleep(self.first_byte_s)
        try:
            self._send_file(name)
        finally:
            with FakeHub.lock:
                FakeHub.active -= 1

    def _send_file(self, name, files=None, slow=None):
        slow = self.slow if slow is None else slow
        if files is None:
            FakeHub.cdn_auth.append(self.headers.get("Authorization"))
        data = (files or FILES)[name]
        if name in self.corrupt:
            data = data[:-1] + b"X"
        start, end = 0, len(data) - 1
        header_read = False  # (portion 9) the first bytes read for a header: not the download a break is meant for
        if self.headers.get("Range") and not self.no_ranges:
            first, _, last = self.headers["Range"].split("=")[1].partition("-")
            start = int(first)
            header_read = start == 0 and last == str(hf.HEADER_LIMIT - 1)
            slow = self.slow_once.pop(start, slow)
            if last:
                end = min(int(last) + self.overlong, len(data) - 1)
                FakeHub.spans.append((name, start, end))
            else:
                FakeHub.ranges.append((name, start))
            self.send_response(206)
            self.send_header("content-range", f"bytes {start}-{end}/{len(data)}")
        else:
            self.send_response(200)
        body = data[start : end + 1]
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        cut = None if header_read else self.break_after.pop(name, None)
        if cut is None and self.headers.get("Range") and not self.no_ranges and not header_read:
            cut = self.break_once.pop(start, None)
        for i in range(0, len(body), 16384):
            if cut is not None and i >= cut:
                self.close_connection = True
                self.connection.shutdown(socket.SHUT_RDWR)  # the connection breaks in the middle of the file
                return
            if slow:
                time.sleep(slow)
            try:
                self.wfile.write(body[i : i + 16384])
            except OSError:  # the reader had enough (a header read stops early)
                return


class QuietServer(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        pass  # a connection the test broke on purpose


@pytest.fixture
def fake_hub(monkeypatch):
    FakeHub.break_after, FakeHub.corrupt, FakeHub.slow, FakeHub.cdn_auth, FakeHub.ranges = {}, set(), 0.0, [], []
    FakeHub.spans, FakeHub.no_ranges, FakeHub.active, FakeHub.peak, FakeHub.overlong = [], False, 0, 0, 0
    FakeHub.slow_once, FakeHub.break_once, FakeHub.first_byte_s = {}, {}, 0.0
    FakeHub.picture_auth, FakeHub.github_auth, FakeHub.searches, FakeHub.github_slow = [], [], [], None
    FakeHub.licence, FakeHub.seen, FakeHub.page, FakeHub.github_page = "mit", [], False, False
    FakeHub.odd, FakeHub.github_odd = False, ""
    server = QuietServer(("127.0.0.1", 0), FakeHub)
    FakeHub.port = server.server_port
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv(hf.BASE_ENV, f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setattr(hf, "CHUNK", 32768)
    yield server
    server.shutdown()


SPACE = {
    "gpu": {"name": "RTX", "vram_total_mib": 16384, "vram_used_mib": 1024},
    "memory": {"ram_total_gib": 64.0, "ram_used_gib": 16.0},
    "local": {"reachable": True, "running": []},
}


def test_a_repositorys_files_as_variants_and_their_names():
    files = [{"path": n, "size": len(d), "sha256": "s"} for n, d in FILES.items()]
    files += [{"path": "Tiny-Q5_K_M-00001-of-00002.gguf", "size": 1}]  # its second part is missing: not offered
    found, projectors = hf.variants(files)
    assert [(v["quant"], len(v["files"])) for v in found] == [("Q4_K_M", 1), ("Q8_0", 1), ("BF16", 2)]
    assert [p["file"] for p in projectors] == ["mmproj-Tiny-Q8_0.gguf"]
    split_and_whole = [{"path": "m-q4_k_m.gguf", "size": 10}, {"path": "m-q4_k_m-00001-of-00002.gguf", "size": 6},
                       {"path": "m-q4_k_m-00002-of-00002.gguf", "size": 4}]  # fmt: skip
    assert [v["files"][0]["path"] for v in hf.variants(split_and_whole)[0]] == ["m-q4_k_m.gguf"]  # the one file
    names = {"Qwen3-Coder-30B-A3B-Instruct-UD-Q4_K_XL.gguf": "UD-Q4_K_XL", "gpt-oss-20b-MXFP4.gguf": "MXFP4",
             "x-IQ3_XXS.gguf": "IQ3_XXS", "qwen2.5-coder-7b-instruct-q8_0-00001-of-00003.gguf": "Q8_0",
             "Model-f16.gguf": "F16", "readme.gguf": ""}  # fmt: skip
    assert {name: hf.quant_of(name) for name in names} == names
    assert hf.summary({"id": "a/Qwen-27B-abliterated-GGUF", "tags": []})["unrestricted"]
    assert not hf.summary({"id": "ggml-org/gemma-4-E4B-it-GGUF", "tags": ["license:apache-2.0"]})["unrestricted"]


def test_a_model_file_named_imatrix_is_a_model():
    """32.3: «imatrix» anywhere in a file's name threw the model away as imatrix data ("no GGUF files in this
    repository" for cdiamond/Qwen3.8-27B-iMatrix-NVFP4-MTP-GGUF) - only the data goes now."""
    files = [{"path": path, "size": size} for path, size in (
        ("Qwen3.8-27B-iMatrix-NVFP4-MTP.gguf", 17_130_000_000), ("Model-IQ4_XS-imatrix-fromq8.gguf", 15_000_000_000),
        ("imatrix-agentic-v2.gguf", 9_000_000), ("imatrix.gguf", 8_000_000), ("Model.imatrix.gguf", 8_000_000),
        ("Model-imatrix.gguf", 8_000_000), ("mmproj-Qwen3.8-27B-F16.gguf", 930_000_000))]  # fmt: skip
    found, projectors = hf.variants(files)
    assert [(v["quant"], v["files"][0]["path"]) for v in found] == [
        ("IQ4_XS", "Model-IQ4_XS-imatrix-fromq8.gguf"), ("NVFP4", "Qwen3.8-27B-iMatrix-NVFP4-MTP.gguf")]  # fmt: skip
    assert [p["file"] for p in projectors] == ["mmproj-Qwen3.8-27B-F16.gguf"]


def test_the_parameter_count_by_the_name_when_hugging_face_read_a_projector():
    """32.4: Hugging Face reads a repository's parameter count from one of its GGUF files - for some, the vision
    projector or a draft (cdiamond/Qwen3.8-27B-iMatrix-NVFP4-MTP-GGUF: 0.46 billion, architecture «clip»): «≈ 297 bits
    a weight», and the choice by bits went off. When the name says more than twice as many, the name is taken."""
    repo = "cdiamond/Qwen3.8-27B-iMatrix-NVFP4-MTP-GGUF"
    files = [("Qwen3.8-27B-iMatrix-NVFP4-MTP.gguf", 17_130_000_000), ("mmproj-Qwen3.8-27B-F16.gguf", 930_000_000)]

    def answer(request):
        if request.url.path.endswith("/tree/main"):
            return httpx.Response(200, json=[{"type": "file", "path": p, "size": s, "lfs": {"oid": "0" * 64}}
                                             for p, s in files])  # fmt: skip
        return httpx.Response(200, json={"id": repo, "gguf": {"total": 460_730_096, "architecture": "clip"}})

    async def look():
        async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as http:
            return await hf.repository(http, repo)

    found = asyncio.run(look())
    assert found["params"] == 27_000_000_000 and [v["bits"] for v in found["variants"]] == [5.1]
    names = {"unsloth/Qwen3.8-27B-GGUF": 27_000_000_000, "ggml-org/Qwen3.5-0.8B-GGUF": 800_000_000,
             "x/SmolLM2-135M-Instruct-GGUF": 135_000_000, "unsloth/Qwen3-Coder-30B-A3B-Instruct-GGUF": 30_000_000_000,
             "x/Qwen2.5-7B-Instruct-1M-GGUF": 7_000_000_000, "ggml-org/gpt-oss-20b-GGUF": 20_000_000_000,
             "ggml-org/gemma-4-E4B-it-GGUF": 0, "x/Mixtral-8x7B-GGUF": 0}  # fmt: skip
    assert {name: hf.named_params(name) for name in names} == names
    assert hf.params_of({"id": "x/Qwen3-30B-A3B-GGUF", "gguf": {"total": 30_532_122_624}}) == 30_532_122_624
    assert hf.params_of({"id": "ggml-org/gemma-4-E4B-it-GGUF", "gguf": {"total": 7_518_000_000}}) == 7_518_000_000
    assert hf.params_of({"id": "x/SmolLM2-135M-GGUF"}) == 135_000_000 and hf.params_of({"id": "x/y"}) == 0


def test_a_sum_hugging_face_hides_is_no_sum(fake_hub):
    """The user's complaint (2026-11-19, AFO 0.1.17): LTX-2.5's encoder «файл пришёл повреждённым (sha256 не совпал)»
    four times, after 8,4 GB twice each. Hugging Face lists a gated repository's files to one it does not let in with
    64 asterisks in place of each sha256 (elix3r/gemma4-12b-with-proj-ltx-2.5-GGUF, looked at that day); the hub took
    them for a sum and checked the file against them. Now a hidden sum is no sum, the answer says Hugging Face hid
    them, and the sums of a repository's files at a commit are asked with the token."""
    closed, path = "someone/Closed-Words-GGUF", "closed-words-Q4_K_M.gguf"
    real = hashlib.sha256(PICTURES[closed][path]).hexdigest()

    async def look(repo, token):
        async with httpx.AsyncClient() as http:
            return await hf.files(http, repo, token), await hf.repository(http, repo, token)

    def sums(found):
        return [f["sha256"] for v in found["variants"] for f in v["files"]]

    listed, found = asyncio.run(look(closed, None))
    assert listed["files"][path]["sha256"] is None and sums(found) == [None], "a hidden sum taken for one"
    assert listed["hidden"] and found["hidden"]
    listed, found = asyncio.run(look(closed, "hf_good"))
    assert listed["files"][path]["sha256"] == real and sums(found) == [real]
    assert not listed["hidden"] and not found["hidden"]
    vae = "split_files/vae/vae.safetensors"
    listed, _ = asyncio.run(look("test/Vae", None))  # a repository open to all: its sums to anyone
    assert listed["files"][vae]["sha256"] == hashlib.sha256(PICTURES["test/Vae"][vae]).hexdigest()
    assert not listed["hidden"]

    async def at(token):
        async with httpx.AsyncClient() as http:
            return await hf.sums(http, closed, "def456", token)

    assert asyncio.run(at("hf_good")) == {path: real} and asyncio.run(at(None)) == {path: None}


def test_this_computer_against_a_model():
    space = mi.room(SPACE)
    assert (space["vram_gib"], space["ram_gib"]) == (15.0, 61.0)  # the computer's own, less the desktop's and Windows'
    swapped = mi.room({**SPACE, "local": {"running": [{"model": "big"}]}})
    assert swapped["vram_gib"] == 15.0 and swapped["loaded"] == ["big"]  # the loaded one would unload
    info = {"layers": 48, "kv_layers": 48, "kv_heads": 8, "key_length": 128, "value_length": 128,
            "context_trained": 131072}  # fmt: skip
    assert mi.verdict(8 * GIB, info, space) == "gpu"
    assert mi.verdict(20 * GIB, info, space) == "split" and mi.verdict(20 * GIB, info, space, moe=True) == "split_moe"
    assert mi.verdict(80 * GIB, info, space) == "no"
    assert mi.verdict(8 * GIB, info, mi.room({"memory": SPACE["memory"]})) == "cpu"  # no graphics card
    variants = [{"quant": "Q2_K", "size": 6 * GIB, "bits": 2.9}, {"quant": "Q4_K_M", "size": 9 * GIB, "bits": 4.8},
                {"quant": "Q6_K", "size": 12 * GIB, "bits": 6.6}, {"quant": "Q8_0", "size": 15 * GIB, "bits": 8.5},
                {"quant": "BF16", "size": 28 * GIB, "bits": 16.0}]  # fmt: skip
    judged = {v["quant"]: mi.verdict(v["size"], info, space) for v in variants}
    assert mi.recommend(variants, judged) == "Q6_K"  # the best that fits the video memory, not the 2-bit one
    small = mi.room({**SPACE, "gpu": {"vram_total_mib": 4096, "vram_used_mib": 0}})
    judged = {v["quant"]: mi.verdict(v["size"], info, small) for v in variants}
    assert mi.recommend(variants, judged) == "Q4_K_M"  # nothing fits the 4 GB: the smallest decent one, in part
    experts = [{"quant": "UD-Q3_K_XL", "size": 12 * GIB, "bits": 3.6}, {"quant": "Q4_K_S", "size": 15 * GIB,
               "bits": 4.6}, {"quant": "Q4_K_M", "size": 16 * GIB, "bits": 4.9}]  # fmt: skip
    dense = {v["quant"]: mi.verdict(v["size"], info, space) for v in experts}
    moe = {v["quant"]: mi.verdict(v["size"], info, space, moe=True) for v in experts}
    assert mi.recommend(experts, dense) == "UD-Q3_K_XL"  # a dense model: all of it in the video memory
    assert mi.recommend(experts, moe, moe=True) == "Q4_K_S"  # experts in RAM cost little: the better 4-bit one

    plan = mi.launch_plan(info, 9 * GIB, space)
    assert (plan["context"], plan["gpu_layers"], plan["cache_type"]) == (32768, "all", "q8_0")
    # 0.1.12: Kimi-Linear's V head is 72 values - q8_0 keeps blocks of 32, llama.cpp makes no context with it
    kimi = {**info, "key_length": 576, "value_length": 72}
    assert mi.launch_plan(kimi, 9 * GIB, space)["cache_type"] == "f16"
    assert mi.launch_plan(kimi, 20 * GIB, space)["cache_type"] == "f16"
    tight = mi.launch_plan(info, 13 * GIB, space, mmproj=2 * GIB)
    assert (tight["gpu_layers"], tight["mmproj_on_gpu"]) == ("all", False)  # the projector to RAM lets it fit
    big = mi.launch_plan(info, 20 * GIB, space)
    assert (big["gpu_layers"], big["context"], big["ttl"]) == ("auto", 8192, mi.SPLIT_TTL_S)
    steps, step = [], plan
    while step := mi.smaller(step):
        steps.append((step["context"], step["gpu_layers"]))
    assert steps == [(16384, "all"), (8192, "all"), (4096, "all"), (4096, "auto")]


MAC = {
    "gpu": {"name": "Apple M1 Pro", "vram_total_mib": 12124, "vram_used_mib": 500, "util_pct": 9, "unified": True},
    "memory": {"ram_total_gib": 16.0, "ram_used_gib": 9.7, "swap_used_gib": 0.0},
    "local": {"reachable": True, "running": []},
}  # the author's Mac: Metal lets the graphics have 11,84 GB of the 16


def test_a_macs_models_have_one_memory():
    """M2.2: a Mac's chip computes in the RAM - a model may have the less of Metal's limit and what the RAM leaves once
    macOS and the person's programs keep their reserve (MAC_RESERVE: 4,5 GB); its layers on the processor take the
    same RAM, so only what is left of it beside the graphics' share; no experts in RAM - they would not free memory."""
    assert mi.MAC_RESERVE == {"vram_gib": 0.0, "ram_gib": 4.5} == mi.default_reserve(MAC)
    assert mi.default_reserve(SPACE) == mi.DEFAULT_RESERVE == {"vram_gib": 1.0, "ram_gib": 3.0}
    assert mi.room(MAC) == mi.room(MAC, mi.MAC_RESERVE)  # the chip's own defaults
    space = mi.room(MAC, mi.MAC_RESERVE)
    assert space["unified"] and (space["vram_gib"], space["ram_gib"]) == (11.5, 0.0)  # 16 − 4,5 < Metal's 11,84
    assert space["vram_total_gib"] == 11.8 and space["ram_total_gib"] == 16.0
    # a 64 GB Mac: Metal lets 48 GB, the RAM leaves 59,5 - 11,5 for the processor
    big = {**MAC, "gpu": {**MAC["gpu"], "vram_total_mib": 48 * 1024}, "memory": {**MAC["memory"], "ram_total_gib": 64}}
    roomy = mi.room(big, mi.MAC_RESERVE)
    assert (roomy["vram_gib"], roomy["ram_gib"]) == (48.0, 11.5)
    assert mi.room(MAC, {"vram_gib": 1.0, "ram_gib": 2.0})["vram_gib"] == 10.8  # Metal's limit less its own reserve
    info = {"layers": 48, "kv_layers": 48, "kv_heads": 8, "key_length": 128, "value_length": 128,
            "context_trained": 131072}  # fmt: skip
    assert mi.verdict(8 * GIB, info, space) == "gpu"
    assert mi.verdict(11 * GIB, info, space) == "no"  # the RAM beside the graphics' share is the same RAM
    assert mi.verdict(52 * GIB, info, roomy) == "split"
    assert mi.verdict(52 * GIB, info, roomy, moe=True) == "split"  # the experts in RAM free nothing on a Mac
    assert 12e9 < mi.fits_params(space) < 18e9  # the search's «подходит этому Mac»
    assert mi.verdict_words("gpu", space) == "помещается — быстро, на графике чипа"
    assert mi.verdict_words("split", roomy) == "часть на процессоре — медленнее"
    assert mi.verdict_words("gpu", mi.room(SPACE)) == "помещается в видеопамять — быстро"  # a card of its own memory
    plan = mi.launch_plan(info, 6 * GIB, space)
    assert (plan["gpu_layers"], plan["where"]) == ("all", "gpu")

    # the window's estimate of a launch judges by the same: what of Metal's limit a model may not count on
    reserve = llama_memory.card_reserve(MAC, mi.MAC_RESERVE)
    assert reserve == pytest.approx(12124 / 1024 - 11.5)
    assert llama_memory.card_reserve(SPACE, mi.DEFAULT_RESERVE) == mi.DEFAULT_RESERVE["vram_gib"]
    found = llama_memory.estimate(info | {"size_bytes": 6 * GIB}, context=8192, vram_total_mib=12124,
                                  reserve_gib=reserve, unified=True)  # fmt: skip
    assert found["verdict"] == "fits" and found["text"].startswith("≈ 8.3 ГБ из 11.8, что Metal даёт графике")
    assert found["text"].endswith(" — помещается на графику чипа целиком")
    over = llama_memory.estimate(info | {"size_bytes": 12 * GIB}, context=8192, vram_total_mib=12124,
                                 reserve_gib=reserve, unified=True)  # fmt: skip
    assert over["verdict"] == "over" and "не поместится на графику чипа" in over["text"]
    # free right now: the RAM's - the programs hold it, not the graphics
    said = "сейчас свободно 6.3 ГБ памяти из 16 — закройте лишние программы, иначе модель будет работать медленно"
    assert llama_memory.short_now({"vram_gb": 8.0}, MAC) == said
    assert llama_memory.short_now({"vram_gb": 6.0}, MAC) == ""


def test_a_new_models_block_in_the_config_and_out_again():
    assert lc.server_command(CONFIG) == "${llama_server}"
    plain = 'models:\n  "a":\n    cmd: |\n      "D:/llama/llama-server.exe" -m "x.gguf"\n      --port ${PORT}\n'
    assert lc.server_command(plain) == '"D:/llama/llama-server.exe"'
    with pytest.raises(lc.ConfigError, match="нет llama-server"):
        lc.server_command('models:\n  "s":\n    cmd: |\n      strata serve\n')
    assert lc.free_id(CONFIG, "Big") == "big-2" and lc.free_id(CONFIG, "Tiny-GGUF Q8") == "tiny-gguf-q8"
    block = lc.model_block("tiny-q8_0", name='Tiny "Q8"', description="test", server="${llama_server}",
                           model="F:\\models\\tiny.gguf", mmproj="F:/models/mmproj.gguf", mmproj_on_gpu=False,
                           context=16384, gpu_layers="all",
                           metadata={"source": "huggingface.co/test/Tiny"})  # fmt: skip
    new = lc.add_model(CONFIG, "tiny-q8_0", block)
    assert new.startswith(CONFIG.rstrip("\n"))  # everything before as it was
    view = lc.model_view(new, "tiny-q8_0")
    assert (view["name"], view["file"], view["mmproj"], view["mmproj_on_gpu"], view["context"], view["gpu_layers"],
            view["cache_type"]) == ("Tiny 'Q8'", "F:/models/tiny.gguf", "F:/models/mmproj.gguf", False, 16384, "all",
                                    "q8_0")  # fmt: skip
    assert lc.edit(new, "tiny-q8_0", {"gpu_layers": "auto"})  # the window's launch settings (8.5) work on it
    assert lc.remove_model(new, "tiny-q8_0") == CONFIG
    with pytest.raises(lc.ConfigError, match="уже есть"):
        lc.add_model(new, "tiny-q8_0", block)
    grouped = new + 'groups:\n  "pair":\n    members: ["big", "tiny-q8_0"]\n'
    with pytest.raises(lc.ConfigError, match="группу"):
        lc.remove_model(grouped, "tiny-q8_0")
    # llama-swap v270 keeps its groups under routing: (29.1) - a member there is as much in a group
    routed = new + 'routing:\n  router:\n    use: group\n    settings:\n      groups:\n        "pair":\n' \
        '          members:\n            - big\n            - tiny-q8_0\n'  # fmt: skip
    with pytest.raises(lc.ConfigError, match="группу"):
        lc.remove_model(routed, "tiny-q8_0")
    assert "tiny-q8_0" not in lc.model_blocks(lc.remove_model(new + "routing:\n  router:\n    use: group\n",
                                                              "tiny-q8_0"))  # fmt: skip
    # a picture model (29.3, D55): sd-server with its set of files, ready when it lists its models
    pictures = lc.sd_block("flux2-klein-4b", name="FLUX.2 klein 4B", description="test", server="${sd_server}",
                           files={"diffusion-model": "F:\\pictures\\klein.gguf", "llm": "F:/pictures/qwen.gguf",
                                  "vae": "F:/pictures/vae.safetensors"},
                           flags=["--cfg-scale", "1", "--steps", "4"],
                           metadata={"source": "huggingface.co/leejet/FLUX.2-klein-4B-GGUF"})  # fmt: skip
    drawn = lc.add_model(CONFIG, "flux2-klein-4b", pictures)
    view = lc.model_view(drawn, "flux2-klein-4b")
    assert (view["engine"], view["editable"], view["name"]) == ("stable-diffusion.cpp", False, "FLUX.2 klein 4B")
    assert '--diffusion-model "F:/pictures/klein.gguf"' in view["command"] and "--listen-port ${PORT}" in pictures
    assert "checkEndpoint: /v1/models" in pictures and "engine: stable-diffusion.cpp" in pictures
    assert lc.remove_model(drawn, "flux2-klein-4b") == CONFIG
    followed = CONFIG + "\nhooks:\n  on_startup: {}\n"  # a section after models: the block goes before it
    assert lc.model_blocks(lc.add_model(followed, "tiny-q8_0", block))["tiny-q8_0"]
    assert lc.add_model(followed, "tiny-q8_0", block).endswith("hooks:\n  on_startup: {}\n")


def test_a_download_goes_on_after_a_break_and_counts_only_with_its_sha256(fake_hub, tmp_path):
    name = "Tiny-Q8_0.gguf"
    data = FILES[name]
    url = hf.file_url("test/Tiny-GGUF", name)
    dest = tmp_path / name
    FakeHub.break_after[name] = 100_000
    seen, cancel, progress = [], threading.Event(), hf.Progress()
    with pytest.raises(hf.HubError, match="продолжится"):
        hf.download(url, dest, size=len(data), sha256=hashlib.sha256(data).hexdigest(), token="hf_secret",
                    report=seen.append, cancel=cancel, progress=progress)  # fmt: skip
    part = tmp_path / (name + ".part")
    assert not dest.exists() and 0 < part.stat().st_size < len(data)
    hf.download(url, dest, size=len(data), sha256=hashlib.sha256(data).hexdigest(), token="hf_secret",
                report=seen.append, cancel=cancel, progress=progress)  # fmt: skip
    assert dest.read_bytes() == data and not part.exists() and [n for n, _ in FakeHub.ranges] == [name]
    assert FakeHub.ranges[0][1] >= 98_304 and seen[-1] == len(data)  # asked from where the part ended
    assert FakeHub.cdn_auth and set(FakeHub.cdn_auth) == {None}  # the token stays with huggingface.co

    again = tmp_path / "again" / name  # a part from an earlier hub: read again for its sha256, then the rest
    again.parent.mkdir()
    (again.parent / (name + ".part")).write_bytes(data[:50_000])
    hf.download(url, again, size=len(data), sha256=hashlib.sha256(data).hexdigest(), token=None,
                report=lambda n: None, cancel=cancel)  # fmt: skip
    assert again.read_bytes() == data and FakeHub.ranges[-1] == (name, 50_000)

    FakeHub.corrupt.add(name)
    broken = tmp_path / "broken" / name
    broken.parent.mkdir()
    with pytest.raises(hf.HubError, match="повреждённым") as caught:
        hf.download(url, broken, size=len(data), sha256=hashlib.sha256(data).hexdigest(), token=None,
                    report=lambda n: None, cancel=cancel)  # fmt: skip
    assert caught.value.status == 409 and not broken.exists() and not (broken.parent / (name + ".part")).exists()

    cancel.set()
    with pytest.raises(hf.Cancelled):
        hf.download(url, tmp_path / "x.gguf", size=len(data), sha256=None, token=None, report=lambda n: None,
                    cancel=cancel)  # fmt: skip
    head = hf.header("test/Tiny-GGUF", "Tiny-Q4_K_M.gguf")
    assert (head["layers"], head["kv_heads"], head["context_trained"]) == (8, 2, 16384)


@pytest.fixture
def pieces(monkeypatch):
    """A big file, as the hub sees it: pieces of 64 KB (64 MB in life), four connections at once (eight in life)."""
    monkeypatch.setattr(hf, "SEGMENT", 64 * 1024)
    monkeypatch.setattr(hf, "PARALLEL_MIN", 64 * 1024)
    monkeypatch.setattr(hf, "PARTS", 4)
    monkeypatch.setattr(hf, "RETRY_S", 0.01)


def test_a_big_file_comes_in_pieces_over_several_connections(fake_hub, pieces, tmp_path):
    """Live on 2026-11-05 one connection to Hugging Face's CDN gave 0.6-19 MB/s here and 4-16 gave 60-70 (the line's
    limit): a big file comes in pieces, several at once, each written at its place; the sha256 runs behind them."""
    name = "BF16/Tiny-BF16-00001-of-00002.gguf"  # 320 000 bytes: five pieces
    data = FILES[name]
    FakeHub.slow = 0.02  # long enough for the pieces to overlap, on a computer busy with the whole test run too
    seen = []
    dest = tmp_path / "Tiny-BF16-00001-of-00002.gguf"
    hf.download(hf.file_url("test/Tiny-GGUF", name), dest, size=len(data), sha256=hashlib.sha256(data).hexdigest(),
                token="hf_secret", report=seen.append, cancel=threading.Event())  # fmt: skip
    assert dest.read_bytes() == data and seen[-1] == len(data)
    assert sorted((s, e) for _, s, e in FakeHub.spans) == [(0, 65535), (65536, 131071), (131072, 196607),
                                                           (196608, 262143), (262144, 319999)]  # fmt: skip
    assert FakeHub.peak >= 2 and FakeHub.ranges == []  # at once, and none «to the end»
    assert set(FakeHub.cdn_auth) == {None}  # the token stays with huggingface.co
    assert sorted(p.name for p in tmp_path.iterdir()) == [dest.name]  # no part, no list of pieces left


def test_pieces_go_on_after_a_break_and_after_a_restart(fake_hub, pieces, tmp_path):
    name = "BF16/Tiny-BF16-00001-of-00002.gguf"
    data = FILES[name]
    url = hf.file_url("test/Tiny-GGUF", name)
    digest = hashlib.sha256(data).hexdigest()
    FakeHub.break_after[name] = 30_000  # one piece's connection breaks: that piece is asked again
    dest = tmp_path / "one.gguf"
    hf.download(url, dest, size=len(data), sha256=digest, token=None, report=lambda n: None,
                cancel=threading.Event())  # fmt: skip
    assert dest.read_bytes() == data and len(FakeHub.spans) == 6  # five pieces, one of them twice

    FakeHub.spans.clear()
    FakeHub.slow = 0.05  # a piece ~0.2 s: the fifth starts only when one of the first four is done
    cancel, later = threading.Event(), tmp_path / "two.gguf"
    marks = tmp_path / "two.gguf.parts"

    def stop_once_a_piece_is_done(_n):  # the user stops it (or the hub goes down) half way
        with contextlib.suppress(OSError, ValueError):  # the list is there from the start (32.1), a piece in it later
            if any(type(i) is int for i in json.loads(marks.read_text(encoding="utf-8"))):  # [piece, bytes] - begun
                cancel.set()

    with pytest.raises(hf.Cancelled):
        hf.download(url, later, size=len(data), sha256=digest, token=None, report=stop_once_a_piece_is_done,
                    cancel=cancel)  # fmt: skip
    done = [i for i in json.loads(marks.read_text(encoding="utf-8")) if type(i) is int]
    assert (tmp_path / "two.gguf.part").stat().st_size == len(data) and 0 < len(done) < 5
    FakeHub.spans.clear()
    FakeHub.slow = 0.0
    hf.download(url, later, size=len(data), sha256=digest, token=None, report=lambda n: None,
                cancel=threading.Event())  # a new hub: a new Progress, the pieces done read from the list  # fmt: skip
    assert later.read_bytes() == data and not marks.exists()
    asked = {s // (64 * 1024) for _, s, _ in FakeHub.spans}
    assert asked == set(range(5)) - set(done)  # only the pieces that were not there


def test_a_piece_begun_goes_on_after_a_restart_from_its_bytes(fake_hub, pieces, tmp_path, monkeypatch):
    """«Стабилизация», found making the 0.1.15 plan (2026-11-27): after a hub restart the pieces begun came again from
    their start - their bytes on disk were kept only in the old hub's memory (up to 64 MB a piece in life). Now the list
    of pieces names each begun piece with its bytes from its start, written while they come (for a hub killed
    meanwhile) and when stopped: a new hub asks only for the rest of each, and its number starts from them."""
    monkeypatch.setattr(hf, "CHUNK", 8_192)  # with 1 MiB httpx holds a 64 KB piece whole
    monkeypatch.setattr(hf, "MARK_S", 0.05)
    name = "BF16/Tiny-BF16-00001-of-00002.gguf"  # five pieces of 64 KB, four at once
    data = FILES[name]
    url, digest = hf.file_url("test/Tiny-GGUF", name), hashlib.sha256(data).hexdigest()
    FakeHub.slow = 0.1  # 16 KB each 0.1 s: a piece ~0.4 s
    cancel, dest = threading.Event(), tmp_path / "begun.gguf"
    marks = tmp_path / "begun.gguf.parts"
    seen_begun: list = []

    def stop_once_the_list_names_a_begun_piece(_n):  # the hub going down while pieces come
        with contextlib.suppress(OSError, ValueError):
            if any(isinstance(e, list) and e[1] >= 16_384 for e in json.loads(marks.read_text(encoding="utf-8"))):
                seen_begun.append(True)  # written while they came, before any stop
                cancel.set()

    with pytest.raises(hf.Cancelled):
        hf.download(url, dest, size=len(data), sha256=digest, token=None,
                    report=stop_once_the_list_names_a_begun_piece, cancel=cancel)  # fmt: skip
    assert seen_begun
    listed = json.loads(marks.read_text(encoding="utf-8"))
    done = {i for i in listed if type(i) is int}
    begun = {e[0]: e[1] for e in listed if isinstance(e, list)}
    assert begun and all(0 < n < 64 * 1024 and n % 8_192 == 0 for n in begun.values()), listed
    on_disk = (tmp_path / "begun.gguf.part").read_bytes()
    for index, n in begun.items():  # the list names only bytes that are there
        start = index * 64 * 1024
        assert on_disk[start : start + n] == data[start : start + n], index

    FakeHub.spans.clear()
    FakeHub.slow = 0.0
    seen = []
    hf.download(url, dest, size=len(data), sha256=digest, token=None, report=seen.append,
                cancel=threading.Event())  # a new hub: a new Progress, read from the list  # fmt: skip
    assert dest.read_bytes() == data and not marks.exists() and not (tmp_path / "begun.gguf.parts.new").exists()
    starts = {s for _, s, _ in FakeHub.spans}
    for index, n in begun.items():
        assert index * 64 * 1024 + n in starts and index * 64 * 1024 not in starts, (index, n, FakeHub.spans)
    assert {s // (64 * 1024) for s in starts} == set(range(5)) - done
    whole = sum(min(64 * 1024, len(data) - i * 64 * 1024) for i in done)
    assert seen[0] >= whole + sum(begun.values())  # the number starts from what is on disk


def test_a_broken_piece_goes_on_from_where_it_broke(fake_hub, pieces, tmp_path, monkeypatch):
    """0.1.15 step 5: a piece whose connection broke was asked again from its start - the bytes it had were
    downloaded twice (up to 64 MB a piece in life), and the number in the window went back by them. Now it goes on
    from where it broke, and the number never goes down."""
    monkeypatch.setattr(hf, "CHUNK", 8_192)  # with 1 MiB httpx holds a 64 KB piece whole: a break would leave nothing
    name = "BF16/Tiny-BF16-00001-of-00002.gguf"
    data = FILES[name]
    FakeHub.break_after[name] = 30_000  # one piece's connection breaks once it sent 32 768 bytes
    FakeHub.slow = 0.02
    seen, dest = [], tmp_path / "broken.gguf"
    hf.download(hf.file_url("test/Tiny-GGUF", name), dest, size=len(data), sha256=hashlib.sha256(data).hexdigest(),
                token=None, report=seen.append, cancel=threading.Event())  # fmt: skip
    assert any(start % (64 * 1024) for _, start, _ in FakeHub.spans), FakeHub.spans  # the old: each from its start
    assert seen == sorted(seen), "the number in the window went back"
    assert seen[-1] == len(data) and dest.read_bytes() == data and len(FakeHub.spans) == 6


def test_pieces_stopped_before_the_first_one_is_whole_go_on_from_the_start(fake_hub, pieces, tmp_path):
    """32.1: a stop before any piece was whole (a pause in the first seconds, the hub going down) left the part as
    long as the file and no list of pieces - and the next try took it for a part that came over one connection: its
    zeros as pieces done, the progress near the end, the sha256 wrong and the whole file again."""
    name = "BF16/Tiny-BF16-00001-of-00002.gguf"
    data = FILES[name]
    url = hf.file_url("test/Tiny-GGUF", name)
    digest = hashlib.sha256(data).hexdigest()
    FakeHub.slow = 0.05  # a piece ~0.2 s
    cancel, dest = threading.Event(), tmp_path / "early.gguf"
    with pytest.raises(hf.Cancelled):
        hf.download(url, dest, size=len(data), sha256=digest, token=None, report=lambda _n: cancel.set(),
                    cancel=cancel)  # fmt: skip
    FakeHub.spans.clear()
    FakeHub.slow = 0.0
    seen = []
    hf.download(url, dest, size=len(data), sha256=digest, token=None, report=seen.append,
                cancel=threading.Event())  # fmt: skip
    assert dest.read_bytes() == data and seen[0] < 64 * 1024  # it starts from nothing, as it is
    assert sorted(s // (64 * 1024) for _, s, _ in FakeHub.spans) == [0, 1, 2, 3, 4]


def test_a_piece_takes_only_its_own_bytes(fake_hub, pieces, tmp_path, monkeypatch):
    """32.1: a server that answers a piece with more than was asked - what comes past its end is not written over the
    next piece."""
    name = "BF16/Tiny-BF16-00001-of-00002.gguf"
    data = FILES[name]
    dest = tmp_path / "long.gguf"
    (tmp_path / "long.gguf.part").write_bytes(b"\0" * 65536 + data[65536:])  # all but the first piece on disk
    (tmp_path / "long.gguf.parts").write_text("[1, 2, 3, 4]", encoding="utf-8")
    monkeypatch.setattr(hf, "CHUNK", 20_000)  # chunks that do not end where the piece does
    FakeHub.overlong = 30_000
    hf.download(hf.file_url("test/Tiny-GGUF", name), dest, size=len(data), sha256=hashlib.sha256(data).hexdigest(),
                token=None, report=lambda _n: None, cancel=threading.Event())  # fmt: skip
    assert dest.read_bytes() == data


def test_a_slow_piece_is_shared_with_a_free_connection(fake_hub, pieces, tmp_path, monkeypatch):
    """The user's complaint (2026-11-18, AFO 0.1.16): sd.cpp's archive from GitHub - 363 MB, six pieces; five came,
    the sixth stood at 56 MB of 64 over one connection (GitHub gives this computer 0,6 MB/s a connection, 8,9 over
    eight) while the other connections had nothing to do: «1,0 МБ/с». Now a piece left to one slow connection is
    shared - a free connection takes over the rest of it (all of it but a chunk when the slow one stands still) - and
    the file on disk, its list of pieces and its sha256 are as before."""
    monkeypatch.setattr(hf, "CHUNK", 16_384)  # the server's own chunks: the slow connection keeps one
    monkeypatch.setattr(hf, "STEAL_AFTER_S", 0.3, raising=False)  # 2 s in life
    monkeypatch.setattr(hf, "STEAL_MIN", 4_096, raising=False)  # 4 MB in life
    name = "BF16/Tiny-BF16-00001-of-00002.gguf"  # five pieces of 64 KB
    data = FILES[name]
    FakeHub.slow_once[65_536] = 1.0  # the second piece's connection: a second a chunk of 16 KB - 4 s for the piece
    seen, dest = [], tmp_path / "shared.gguf"
    # the stand's «CDN» by its address: Windows gives each new connection to «localhost» ~2 s (::1 tried first)
    url = f"http://127.0.0.1:{FakeHub.port}/cdn/{name}"
    began = time.monotonic()
    hf.download(url, dest, size=len(data), sha256=hashlib.sha256(data).hexdigest(), token=None, report=seen.append,
                cancel=threading.Event())  # fmt: skip
    took = time.monotonic() - began
    assert dest.read_bytes() == data and sorted(p.name for p in tmp_path.iterdir()) == [dest.name]
    taken = [start for _, start, _ in FakeHub.spans if 65_536 < start < 131_072]
    assert taken, f"nobody took over the slow piece: {FakeHub.spans}"
    assert took < 2.5, f"the file waited for the slow connection: {took:.1f} s"
    assert seen == sorted(seen) and seen[-1] == len(data)  # the number in the window never goes back

    # the connection that took the rest over breaks: it goes on from where it broke, the file is whole
    FakeHub.spans.clear()
    FakeHub.slow_once[65_536] = 1.0
    FakeHub.break_once[65_536 + 16_384] = 16_384  # the part taken over: the slow one keeps a chunk of it
    seen, again = [], tmp_path / "broken.gguf"
    hf.download(url, again, size=len(data), sha256=hashlib.sha256(data).hexdigest(), token=None, report=seen.append,
                cancel=threading.Event())  # fmt: skip
    assert again.read_bytes() == data and seen == sorted(seen)
    taken = sorted(start for _, start, _ in FakeHub.spans if 65_536 < start < 131_072)
    assert taken == [81_920, 98_304], FakeHub.spans  # taken over, then asked again from where it broke


def test_a_part_taken_over_is_not_taken_again_before_its_first_byte(fake_hub, pieces, tmp_path, monkeypatch):
    """«Стабилизация» portion 7, step 6 (found at the audit of complaint 16): the test of a resumed download stood 120 s
    in «скачивается» in the whole run, 4 of 4 alone. Its stand gives each new connection to «localhost» ~2 s - as long
    as STEAL_AFTER_S: a part a free connection took over (the fix after 0.1.16) was taken over again before its own
    connection brought a byte, and again - on the stand 108 takings in 40 s (STEAL_AFTER_S 1 s), the file at a
    standstill. A slow first byte - a busy line, Hugging Face's redirect to its CDN - does it in life too. Now a part
    taken over is not taken again until its first byte has come (TAKEN_WAIT_S at most); the slow connection itself is
    judged as before (test_a_slow_piece_is_shared_with_a_free_connection)."""
    monkeypatch.setattr(hf, "CHUNK", 16_384)  # the server's own chunks
    monkeypatch.setattr(hf, "STEAL_AFTER_S", 0.3)  # 2 s in life
    monkeypatch.setattr(hf, "STEAL_MIN", 4_096)  # 4 MB in life
    FakeHub.first_byte_s = 0.6  # each answer's first byte: longer than STEAL_AFTER_S
    name = "BF16/Tiny-BF16-00001-of-00002.gguf"  # five pieces of 64 KB, four connections
    data, dest = FILES[name], tmp_path / "first.gguf"
    url = f"http://127.0.0.1:{FakeHub.port}/cdn/{name}"  # by its address: «localhost» costs ~2 s a connection here
    hf.download(url, dest, size=len(data), sha256=hashlib.sha256(data).hexdigest(), token=None, report=lambda _n: None,
                cancel=threading.Event())  # fmt: skip
    assert dest.read_bytes() == data
    asked = Counter(start // 65_536 for _, start, _ in FakeHub.spans)
    assert max(asked.values()) <= 2, f"a part taken over was taken again before its first byte: {FakeHub.spans}"


def test_pieces_fall_back_to_one_connection_and_a_wrong_file_is_thrown_away(fake_hub, pieces, tmp_path):
    name = "BF16/Tiny-BF16-00001-of-00002.gguf"
    data = FILES[name]
    url = hf.file_url("test/Tiny-GGUF", name)
    digest = hashlib.sha256(data).hexdigest()
    FakeHub.no_ranges = True  # a server that sends the whole file whatever is asked
    plain = tmp_path / "plain.gguf"
    hf.download(url, plain, size=len(data), sha256=digest, token=None, report=lambda n: None,
                cancel=threading.Event())  # fmt: skip
    assert plain.read_bytes() == data and sorted(p.name for p in tmp_path.iterdir()) == ["plain.gguf"]

    FakeHub.no_ranges = False
    FakeHub.corrupt.add(name)
    broken = tmp_path / "broken.gguf"
    with pytest.raises(hf.HubError, match="повреждённым") as caught:
        hf.download(url, broken, size=len(data), sha256=digest, token=None, report=lambda n: None,
                    cancel=threading.Event())  # fmt: skip
    assert caught.value.status == 409
    assert sorted(p.name for p in tmp_path.iterdir()) == ["plain.gguf"]  # the part and its list went too


@pytest.fixture
def hub(tmp_path, monkeypatch, fake_hub):
    config = tmp_path / "config.yaml"
    config.write_text(CONFIG, encoding="utf-8")
    monkeypatch.setenv(lc.CONFIG_ENV, str(config))
    FakeLlamaSwap.config, FakeLlamaSwap.frozen, FakeLlamaSwap.fail, FakeLlamaSwap.asked = config, None, False, []
    FakeLlamaSwap.blank, FakeLlamaSwap.logs, FakeLlamaSwap.held, FakeLlamaSwap.filming = False, {}, None, None
    FakeLlamaSwap.answering, FakeLlamaSwap.unloaded, FakeLlamaSwap.stopping = None, [], 0
    swap = ThreadingHTTPServer(("127.0.0.1", 0), FakeLlamaSwap)
    threading.Thread(target=swap.serve_forever, daemon=True).start()
    monkeypatch.setattr("hub.llama_config.RELOAD_S", 2.0)
    monkeypatch.setattr("hub.llama_config.WATCH_S", 0.0)  # the stand-in rereads at once (ВО18)
    monkeypatch.setattr(mi, "RETRIES_S", (0.1, 0.1, 0.1))
    catalog = tmp_path / "catalog.json"
    catalog.write_text(json.dumps({"models": [{"id": "tiny", "repo": "test/Tiny-GGUF", "name": "Tiny",
                                               "purposes": ["chat", "vision"], "about": {"ru": "Крошка"}}]}),
                       encoding="utf-8")  # fmt: skip
    monkeypatch.setattr(mi, "CATALOG", catalog)
    app = create_app(HubSettings(paths=data_paths(), llama_swap_url=f"http://127.0.0.1:{swap.server_port}",
                                 status_interval_s=0, process_interval_s=0))  # fmt: skip
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        client.headers["Authorization"] = "Bearer " + (data_paths().tokens / "app.token").read_text(encoding="utf-8")
        client.portal.call(app.state.gateway.sync_catalog)
        app.state.status.latest = SPACE
        app.state.installer.drives = lambda: [{"letter": "T", "root": str(tmp_path / "T"), "free_gib": 500.0,
                                               "total_gib": 900.0, "kind": "nvme", "system": False}]  # fmt: skip
        client.config, client.tmp = config, tmp_path
        yield client
    swap.shutdown()


def wait_for(hub, job_id, *statuses, timeout=30.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        found = next(j for j in hub.get("/v1/install/jobs").json()["jobs"] if j["id"] == job_id)
        if found["status"] in statuses:
            return found
        time.sleep(0.05)
    raise AssertionError(f"{job_id}: still {found['status']} ({found['error']})")


def test_a_model_installed_tried_and_removed(hub):
    system = hub.get("/v1/install/system").json()
    assert system["server"] == "${llama_server}" and system["space"]["vram_gib"] == 15.0
    home = hub.tmp / "localchat-model"  # LocalChat's own `model` folder (conftest points it at the test's folder)
    assert system["folder"] == str(home) and system["home"]["folder"] == str(home)
    assert system["drives"][0]["folder"] == str(Path(hub.tmp / "T" / "AFO" / "models"))
    shown = hub.get("/v1/install/repo/test/Tiny-GGUF").json()
    assert [(v["quant"], v["bits"], v["verdict"], v["quality"]) for v in shown["variants"]] == [
        ("Q4_K_M", 4.5, "gpu", "near"), ("Q8_0", 8.5, "gpu", "same"), ("BF16", 16.0, "gpu", "same")]  # fmt: skip
    assert shown["recommended"] == "Q8_0" and shown["projector"]["file"] == "mmproj-Tiny-Q8_0.gguf"
    assert shown["header"]["layers"] == 8 and shown["license"] == "mit"
    listed = hub.get("/v1/install/catalog").json()["models"]
    assert listed[0]["recommended"]["quant"] == "Q8_0"
    assert listed[0]["purpose_words"] == ["Разговоры", "Понимать картинки"]
    found = hub.get("/v1/install/search", params={"q": "tiny"}).json()["models"]
    assert [m["unrestricted"] for m in found] == [False, True]

    FakeHub.break_after["Tiny-Q8_0.gguf"] = 150_000  # once: the job tries again and goes on
    job = hub.post("/v1/install", json={"repo": "test/Tiny-GGUF", "quant": "Q8_0"}).json()["job"]
    assert job["status"] == "queued" and job["model_id"] == "Tiny-Q8_0".lower()
    assert [f["role"] for f in job["files"]] == ["model", "mmproj"]  # the catalog offers it for pictures
    done = wait_for(hub, job["id"], "done", "failed")
    assert done["status"] == "done", done["error"]
    assert done["trial"]["tries"][0]["ok"] and done["trial"]["where"] == "gpu" and done["percent"] == 100.0
    folder = home / "test" / "Tiny-GGUF"  # no drive, no folder chosen: LocalChat's own `model` folder
    assert (folder / "Tiny-Q8_0.gguf").read_bytes() == FILES["Tiny-Q8_0.gguf"] and FakeHub.ranges
    view = lc.model_view(hub.config.read_text(encoding="utf-8"), "tiny-q8_0")
    assert view["file"] == str(folder / "Tiny-Q8_0.gguf").replace("\\", "/") and view["mmproj"].endswith(
        "mmproj-Tiny-Q8_0.gguf") and view["context"] == 16384 and view["gpu_layers"] == "all"  # fmt: skip
    assert FakeLlamaSwap.asked[-1]["model"] == "tiny-q8_0"
    models = {m["id"]: m for m in hub.get("/v1/models").json()["models"]}
    assert models["llama-swap/tiny-q8_0"]["enabled"]
    again = hub.post("/v1/install", json={"repo": "test/Tiny-GGUF", "quant": "Q8_0"})
    assert again.status_code == 409 and "уже установлена" in again.json()["detail"]
    assert hub.get("/v1/install/catalog").json()["models"][0]["installed"] == ["tiny-q8_0"]

    # (the live check of 2026-12-07) llama-swap rereads its file a while after it changed, as the real one does
    FakeLlamaSwap.reread_s, FakeLlamaSwap.read = 1.5, None
    try:
        assert _listed(hub, "tiny-q8_0")  # the stand-in has read the file as it is before the removal
        gone = hub.delete("/v1/install/models/tiny-q8_0").json()["job"]
    finally:
        FakeLlamaSwap.reread_s, FakeLlamaSwap.read = 0.0, None
    assert gone["status"] == "removed" and not folder.exists() and not folder.parent.exists()
    assert hub.config.read_text(encoding="utf-8") == CONFIG
    assert not _shown(hub, "tiny-q8_0")  # off the list - not read before llama-swap has reread the file
    assert hub.delete("/v1/install/models/big").status_code == 404  # not one LocalChat put there

    other = hub.app.state.db.call(lambda c: create_client(c, "cline"))
    assert hub.get("/v1/install/jobs", headers={"Authorization": f"Bearer {other}"}).status_code == 403


def test_removing_a_model_takes_only_its_own_block_and_says_a_file_not_written(hub, monkeypatch):
    """(models step 12b) «Удалить» took the model's block out by its name: one the person wrote in place of AFO's,
    under the same name, went with it; and config.yaml not written (read-only: another program keeps it so) was a
    500, nothing said. Now the install's own blocks go - by its mark, as a cancel takes them out (ВО25) -, and a file
    not written is said in words, the model's files kept."""
    monkeypatch.setattr(lc, "REPLACE_WAITS_S", (0.05,))
    job = hub.post("/v1/install", json={"repo": "test/Tiny-GGUF", "quant": "Q4_K_M"}).json()["job"]
    assert wait_for(hub, job["id"], "done", "failed")["status"] == "done"
    model = hub.tmp / "localchat-model" / "test" / "Tiny-GGUF" / "Tiny-Q4_K_M.gguf"
    text = hub.config.read_text(encoding="utf-8")
    # Windows refuses to replace a read-only file; a Mac replaces it - its folder's right decides there
    held = hub.config if sys.platform == "win32" else hub.config.parent
    mode = held.stat().st_mode
    held.chmod(stat.S_IREAD | (0 if sys.platform == "win32" else stat.S_IEXEC))
    try:
        refused = hub.delete("/v1/install/models/tiny-q4_k_m")
    finally:
        held.chmod(mode)
    assert refused.status_code == 502 and "config.yaml не записан" in refused.json()["detail"], refused.text
    assert model.exists() and hub.config.read_text(encoding="utf-8") == text

    added = (  # the person's own block, under the model's name
        '  "tiny-q4_k_m":\n    cmd: |\n      ${llama_server} -m "F:/models/mine.gguf"\n'
        "      --host 127.0.0.1 --port ${PORT}"
    )
    mine = lc.add_model(lc.remove_model(text, "tiny-q4_k_m"), "tiny-q4_k_m", added)
    hub.config.write_bytes(mine.encode("utf-8"))
    gone = hub.delete("/v1/install/models/tiny-q4_k_m").json()["job"]
    assert gone["status"] == "removed" and not model.exists()
    assert hub.config.read_text(encoding="utf-8") == mine, "the person's block went with AFO's model"


DRAW = {"id": "draw", "name": "Draw", "purposes": ["image"], "tier": "main", "license": "apache-2.0",
        "original": "test/Draw", "bases": ["test/Draw"], "size": 1024, "flags": ["--cfg-scale", "1", "--steps", "4"],
        "about": {"ru": "Рисует"},
        "files": [{"role": "diffusion-model", "repo": "test/Draw-GGUF", "path": "draw-Q4_0.gguf"},
                  {"role": "llm", "repo": "test/Words-GGUF", "path": "words-Q4_K_M.gguf"},
                  {"role": "vae", "repo": "test/Vae", "path": "split_files/vae/vae.safetensors"}]}  # fmt: skip
CLIP = {"id": "clip", "name": "Clip", "kind": "video", "purposes": ["video"], "tier": "video", "license": "apache-2.0",
        "original": "test/Clip", "size": 832, "about": {"ru": "Снимает"},
        "flags": ["--cfg-scale", "1", "--sampling-method", "euler", "--steps", "4", "--flow-shift", "5"],
        "files": [{"role": "diffusion-model", "repo": "test/Clip-GGUF", "path": "clip-Q4_K_M.gguf"},
                  {"role": "t5xxl", "repo": "test/Umt5-GGUF", "path": "umt5-Q4_K_M.gguf"},
                  {"role": "vae", "repo": "test/Vae", "path": "split_files/vae/vae.safetensors"}]}  # fmt: skip
MACHINE = {"build": "cuda12", "card": "RTX", "memory_gib": 15.6, "pictures": "main", "quality": False,
           "video": "local", "tiles": False, "why": "RTX: картинки 1024 × 1024 за секунды"}  # fmt: skip


MAC_MACHINE = {"build": "metal", "card": "Apple M1 Pro", "memory_gib": 11.5, "pictures": "main", "quality": True,
               "video": "slow", "tiles": True, "unified": True,
               "why": "Apple M1 Pro: картинки на графике чипа, в общей памяти — моделям до 11,5 ГБ"}  # fmt: skip
MAC_SPACE = {"gpu": "Apple M1 Pro", "vram_total_gib": 11.8, "vram_gib": 11.5, "ram_total_gib": 16.0, "ram_gib": 0.0,
             "picture_gib": 10.0, "unified": True}  # fmt: skip


def test_a_macs_picture_model_is_judged_in_its_one_memory():
    """M3.1: a Mac's chip draws in the memory it shares - a picture model with its encoders and VAE, its room for
    computing and the encoder's staged tensor fit the one budget (room()'s `vram_gib`: the less of Metal's limit and
    the RAM macOS leaves) or not; no «on the card, the rest in RAM» (that RAM is the same), no processor's rung; what
    the desktop holds now does not move it - Metal's room is the process's own (`picture_gib` is a card's). A bigger
    Mac whose RAM outgrows Metal's limit: a model past the limit is split - part of it computed by the processor."""
    assert mi.picture_fit(int(2.4 * GIB), int(3.0 * GIB), MAC_SPACE) == "gpu"  # FLUX.2-klein-4B and its parts
    assert mi.picture_fit(int(2.4 * GIB), int(3.0 * GIB), {**MAC_SPACE, "picture_gib": 2.0}) == "gpu"
    assert mi.picture_fit(int(4.0 * GIB), int(4.2 * GIB), MAC_SPACE) == "tight"  # less than TIGHT_GIB to spare
    assert mi.picture_fit(int(4.2 * GIB), int(5.7 * GIB), MAC_SPACE) == "no"  # Qwen-Image 2.1
    big = {**MAC_SPACE, "vram_total_gib": 48.0, "vram_gib": 48.0, "ram_total_gib": 64.0, "ram_gib": 11.5}
    assert mi.picture_fit(int(40 * GIB), int(10 * GIB), big) == "split"
    assert mi.picture_fit(int(50 * GIB), int(10 * GIB), big) == "no"
    assert mi.room(MAC, mi.MAC_RESERVE, others=3.0)["picture_gib"] == 11.5  # the desktop's 3 GB are not Metal's
    place = mi.picture_place(int(2.4 * GIB), int(3.0 * GIB), MAC_SPACE)
    assert place == {"verdict": "gpu", "card": int(2.4 * GIB) + int(3.0 * GIB), "ram": 0}  # all of it in the one
    assert mi.picture_words("gpu", MAC_SPACE) == "помещается — на графике чипа"
    assert mi.picture_words("gpu", {"vram_gib": 15.0, "ram_gib": 61.0}) == "быстро"  # a card's: as it was
    assert mi.picture_room(MAC_SPACE) == int(11.5 * GIB) and mi.picture_room(big) == int(59.5 * GIB)
    assert mi.picture_room({"vram_gib": 15.0, "ram_gib": 61.0}) == int(61.0 * GIB)  # a card's: the RAM, as it was

    # the video a Mac's chip may try (M3.1): Wan2.2-TI2V-5B alone - the catalog's `mac`; every other one: no
    ti2v = {"id": "wan2.2-ti2v-5b-turbo", "kind": "video", "tier": "video", "mac": True}
    ltx = {"id": "ltx-2.3-distilled", "kind": "video", "tier": "video"}
    assert mi.picture_verdict(ti2v, MAC_MACHINE) == "slow" and mi.picture_verdict(ltx, MAC_MACHINE) == "no"
    assert mi.picture_verdict(ti2v, {**MAC_MACHINE, "video": "cloud"}) == "no"  # an 8 GB Mac
    assert mi.picture_verdict(ltx, MACHINE) == "fast"  # a card's: as it was
    shipped = json.loads(Path(mi.__file__).with_name("model_catalog.json").read_text(encoding="utf-8"))["pictures"]
    mac = [e for e in shipped if e.get("mac")]
    assert sorted(e["id"] for e in mac) == ["wan2.2-ti2v-5b", "wan2.2-ti2v-5b-turbo"]
    for entry in mac:  # (64.8) there the small decoder comes in place of the VAE; on a card - as it was
        here = {f["role"]: f["path"] for f in mi.set_here(entry, MAC_MACHINE)["files"]}
        assert here["tae"] == "taew2_2.safetensors" and "vae" not in here
        assert mi.set_here(entry, MACHINE) == entry and "vae" in {f["role"] for f in entry["files"]}


def test_a_macs_picture_model_comes_with_the_metal_engine_alone(hub, monkeypatch):
    """M3.1: on a Mac's chip a picture model brings sd.cpp's Mac zip - one universal program, Metal and the processor
    -, its sd-server a program to run in `<tag>-metal`; no processor's build beside it and no `-cpu` block (on one
    memory that rung frees nothing). A video family other than Wan2.2-TI2V-5B is refused in words before anything
    is asked or downloaded; on a Mac without the memory for a video - its own words, not «в облаке»."""
    monkeypatch.setenv(engines.GITHUB_ENV, f"http://127.0.0.1:{FakeHub.port}")
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    catalog["pictures"] = [DRAW, CLIP, {**CLIP, "id": "probe", "name": "Probe", "mac": True}]
    mi.CATALOG.write_text(json.dumps(catalog), encoding="utf-8")
    installer = hub.app.state.installer
    monkeypatch.setattr(installer, "machine", lambda: MAC_MACHINE)
    listed = {m["id"]: m for m in hub.get("/v1/install/pictures").json()["models"]}
    assert (listed["draw"]["verdict"], listed["clip"]["verdict"], listed["probe"]["verdict"]) == ("fast", "no", "slow")
    assert listed["clip"]["words"] == "на Mac — нет: из видео на графике чипа идёт только Wan2.2-TI2V-5B"
    assert listed["probe"]["words"] == "медленно — минуты на ролик в 2 секунды"

    job = hub.post("/v1/install/pictures", json={"id": "draw"}).json()["job"]
    assert [(f["role"], f.get("build")) for f in job["files"]] == [
        ("engine", "metal"), ("diffusion-model", None), ("llm", None), ("vae", None)]  # fmt: skip
    done = wait_for(hub, job["id"], "done", "failed")
    assert done["status"] == "done", done["error"]
    assert done["plan"]["build"] == "metal" and "cpu" not in done["plan"]
    text = hub.config.read_text(encoding="utf-8")
    server = engines_home() / "stable-diffusion.cpp" / f"{engines.SD_TAG}-metal" / "sd-server"
    assert lc.macros(text)["sd_server"] == f'"{server.as_posix()}"' and "sd_server_cpu" not in lc.macros(text)
    if os.name != "nt":
        assert os.access(server, os.X_OK)  # the zip's bit to run kept
    assert "draw-cpu" not in lc.model_blocks(text)

    FakeHub.github_auth.clear()
    refused = hub.post("/v1/install/pictures", json={"id": "clip"})
    assert refused.status_code == 409 and refused.json()["detail"] == (
        "Clip: на Mac — нет: из видео на графике чипа идёт только Wan2.2-TI2V-5B")  # fmt: skip
    found = hub.post("/v1/install/pictures", json={"id": "clip", "repo": "someone/Clip-Fine-GGUF", "quant": "Q4_K_M"})
    assert found.status_code == 409 and "только Wan2.2-TI2V-5B" in found.json()["detail"]  # one found by search alike
    small_mac = {**MAC_MACHINE, "video": "cloud", "why": "видео на этом Mac — нет: нужно от 16 ГБ памяти"}
    monkeypatch.setattr(installer, "machine", lambda: small_mac)
    small = hub.post("/v1/install/pictures", json={"id": "probe"})
    assert small.status_code == 409 and small.json()["detail"] == "видео на этом Mac — нет: нужно от 16 ГБ памяти"
    assert not FakeHub.github_auth and len(hub.get("/v1/install/jobs").json()["jobs"]) == 1  # nothing else asked


def test_a_macs_video_model_turns_its_frames_into_pictures_on_the_processor(hub, monkeypatch):
    """M3.4 live, Apple M1 Pro: Wan2.2-TI2V-5B Turbo's trial (480×288, 9 frames) - its 4 steps on the chip's graphics
    13 s, its VAE there (sd.cpp's Metal has no direct conv3d) 905 s: past the trial's 15 minutes, the model withdrawn;
    the VAE on the processor - 177 s. A video model's engine on a Mac's chip (the plan's build `metal`) is started
    with its VAE on the processor (`--backend vae=cpu`: the engine's auto-fit keeps the rest on the graphics), its
    tiles as before; a picture model's (a 2D VAE: seconds on the graphics) and a card's video model - as they were;
    a family that names its own `--backend` keeps it."""
    monkeypatch.setenv(engines.GITHUB_ENV, f"http://127.0.0.1:{FakeHub.port}")
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    probe = {**CLIP, "id": "probe", "name": "Probe", "mac": True}
    catalog["pictures"] = [DRAW, CLIP, probe]
    mi.CATALOG.write_text(json.dumps(catalog), encoding="utf-8")
    installer = hub.app.state.installer
    monkeypatch.setattr(installer, "machine", lambda: MAC_MACHINE)
    before = len(FakeLlamaSwap.video)
    for model_id in ("probe", "draw"):
        job = hub.post("/v1/install/pictures", json={"id": model_id}).json()["job"]
        done = wait_for(hub, job["id"], "done", "failed")
        assert done["status"] == "done", done["error"]
    text = hub.config.read_text(encoding="utf-8")
    assert len(FakeLlamaSwap.video) == before
    clip = lc.model_view(text, "probe")["command"].split()
    assert clip[clip.index("--backend") + 1] == "vae=cpu", "a Mac's video model turns its frames on the graphics"
    assert "--vae-tiling" in clip and "--max-vram" in clip  # its tiles and its reserve, as before
    assert "--backend" not in lc.model_view(text, "draw")["command"]  # a picture: on the graphics, as it was

    plan = {"kind": "video", "set": "probe", "build": "metal", "flags": [*probe["flags"], "--vae-tiling"]}
    assert mi.flags_now(plan, [probe]).count("--backend") == 1  # written again: once
    own = {**probe, "flags": [*probe["flags"], "--backend", "vae=MTL0"]}  # a family's own place for its VAE
    flags = mi.flags_now(plan, [own])
    assert flags.count("--backend") == 1 and flags[flags.index("--backend") + 1] == "vae=MTL0"
    for build in ("cuda12", "vulkan", "cpu"):  # a card's, a processor's: as they were
        assert "--backend" not in mi.flags_now({**plan, "build": build}, [probe])


SMALL = {"mac": True, "mac_files": {"vae": {"role": "tae", "repo": "test/Quick-Decoder", "path": "small.safetensors"}}}


def test_a_macs_video_model_comes_with_the_small_decoder(hub, monkeypatch):
    """64.8 live, Apple M1 Pro: Wan2.2-TI2V-5B's clip of 2 s - its VAE on the processor turns the frames in 1918 s, the
    small decoder (`--tae`) on the chip's graphics in 14 s. A family of the catalog that has one for a Mac
    (`mac_files`) is installed there with it in place of the VAE - not downloaded, not in the card's words of the size -
    and nothing of its engine goes to the processor; on a graphics card the same family comes with its VAE."""
    monkeypatch.setenv(engines.GITHUB_ENV, f"http://127.0.0.1:{FakeHub.port}")
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    catalog["pictures"] = [{**CLIP, **SMALL}]
    mi.CATALOG.write_text(json.dumps(catalog), encoding="utf-8")
    installer = hub.app.state.installer
    monkeypatch.setattr(installer, "machine", lambda: {**MACHINE, "tiles": False})
    assert hub.get("/v1/install/pictures").json()["models"][0]["size"] == 120_000  # a card's: with the VAE
    monkeypatch.setattr(installer, "machine", lambda: MAC_MACHINE)
    assert hub.get("/v1/install/pictures").json()["models"][0]["size"] == 93_000
    job = hub.post("/v1/install/pictures", json={"id": "clip"}).json()["job"]
    assert [f["role"] for f in job["files"]] == ["engine", "diffusion-model", "t5xxl", "tae"]
    done = wait_for(hub, job["id"], "done", "failed")
    assert done["status"] == "done", done["error"]
    command = lc.model_view(hub.config.read_text(encoding="utf-8"), "clip")["command"]
    small = Path(next(f for f in done["files"] if f["role"] == "tae")["at"])
    assert f'--tae "{small.as_posix()}"' in command and "--vae " not in command and "--backend" not in command
    assert "--vae-tiling" in command and "--max-vram" in command
    row = hub.get("/v1/install/jobs").json()["jobs"][0]
    assert row["decoder"] == "on" and hub.post(f"/v1/install/jobs/{job['id']}/decoder").status_code == 409
    assert not hub.get("/v1/visual/models").json()["videos"][0]["vae_cpu"]


def test_a_macs_video_model_installed_before_gets_the_small_decoder_added(hub, monkeypatch):
    """64.8: a video model put on a Mac by AFO 0.1.19 turns its frames on the processor. Its row says the decoder can be
    added, «Снимать быстрее» fetches that one file, its block names it in place of the VAE, the processor's flag goes
    and the model is tried again; what its videos took before is no measure of it any more (`since`). A card's model
    and one whose family has no small decoder are offered none."""
    monkeypatch.setenv(engines.GITHUB_ENV, f"http://127.0.0.1:{FakeHub.port}")
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    catalog["pictures"] = [DRAW, {**CLIP, "mac": True}]
    mi.CATALOG.write_text(json.dumps(catalog), encoding="utf-8")
    installer = hub.app.state.installer
    monkeypatch.setattr(installer, "machine", lambda: MAC_MACHINE)
    ids = [hub.post("/v1/install/pictures", json={"id": each}).json()["job"]["id"] for each in ("clip", "draw")]
    assert [wait_for(hub, each, "done", "failed")["status"] for each in ids] == ["done", "done"]
    clip, draw = ids

    def row(job_id):
        return next(j for j in hub.get("/v1/install/jobs").json()["jobs"] if j["id"] == job_id)

    assert "vae=cpu" in lc.model_view(hub.config.read_text(encoding="utf-8"), "clip")["command"]
    assert hub.get("/v1/visual/models").json()["videos"][0]["vae_cpu"] and row(clip)["decoder"] == ""
    refused = hub.post(f"/v1/install/jobs/{clip}/decoder")  # its family has none yet
    assert refused.status_code == 409 and "декодера нет" in refused.json()["detail"]

    catalog["pictures"] = [DRAW, {**CLIP, **SMALL}]
    mi.CATALOG.write_text(json.dumps(catalog), encoding="utf-8")
    assert row(clip)["decoder"] == "add" and row(draw)["decoder"] == ""
    card = {**row(clip), "plan": {**row(clip)["plan"], "build": "cuda12"}}
    assert mi.decoder_of(card, mi.picture_sets()) == ""
    FakeHub.picture_auth.clear()
    trials = len(FakeLlamaSwap.video)
    asked = hub.post(f"/v1/install/jobs/{clip}/decoder").json()["job"]
    assert asked["status"] == "queued" and asked["files"][-1]["role"] == "tae"
    done = wait_for(hub, clip, "done", "failed")
    assert done["status"] == "done", done["error"]
    assert len(FakeHub.picture_auth) == 1 and len(FakeLlamaSwap.video) == trials + 1  # one file; tried with it
    command = lc.model_view(hub.config.read_text(encoding="utf-8"), "clip")["command"]
    small = Path(next(f for f in done["files"] if f["role"] == "tae")["at"])
    assert small.read_bytes() == PICTURES["test/Quick-Decoder"]["small.safetensors"]
    assert f'--tae "{small.as_posix()}"' in command and "--vae " not in command and "--backend" not in command
    assert row(clip)["decoder"] == "on"
    shown = hub.get("/v1/visual/models").json()["videos"][0]
    assert not shown["vae_cpu"] and shown["since"] >= done["created_at"]


def test_a_picture_model_installed_with_its_engine_tried_and_removed(hub, monkeypatch):
    """29.3 (D55): a picture model - files from three repositories - and, with the first one, the picture engine's
    pinned build from GitHub; the trial is a picture through llama-swap, a blank one does not count. 29.4в: beside
    the card's build, the processor's - and each model a second block on it, the ladder's last rung before the
    cloud; a model whose trial does not come out on the card is tried on the processor."""
    monkeypatch.setenv(engines.GITHUB_ENV, f"http://127.0.0.1:{FakeHub.port}")
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    catalog["pictures"] = [DRAW, {**DRAW, "id": "best", "tier": "quality", "name": "Best"}]
    mi.CATALOG.write_text(json.dumps(catalog), encoding="utf-8")
    installer = hub.app.state.installer
    monkeypatch.setattr(installer, "machine", lambda: MACHINE)
    monkeypatch.setattr(installer, "token", lambda: "hf_good")  # Hugging Face's token: never sent to GitHub

    listed = hub.get("/v1/install/pictures").json()
    assert listed["machine"]["build"] == "cuda12"
    draw, best = listed["models"]
    assert (draw["size"], draw["verdict"], draw["recommended"], draw["purpose_words"]) == (160_000, "fast", True,
                                                                                           ["Рисовать"])  # fmt: skip
    assert best["verdict"] == "slow" and not best["recommended"]  # a quality model wants 6 GB: minutes here
    assert mi.picture_offer(draw) == {  # what the first-run wizard offers for «Рисовать»
        "id": "draw", "name": "Draw", "repo": "pictures:draw", "purposes": ["image"], "installed": [],
        "recommended": {"quant": "", "size": 160_000, "verdict": "gpu", "words": "быстро"}}  # fmt: skip

    job = hub.post("/v1/install/pictures", json={"id": "draw"}).json()["job"]
    assert [(f["role"], f.get("build")) for f in job["files"]] == [
        ("engine", "cuda12"), ("engine", "cuda12"), ("engine", "cpu"), ("diffusion-model", None), ("llm", None),
        ("vae", None)]  # fmt: skip
    assert job["total_bytes"] == 160_000 + sum(len(d) for d in ENGINE.values())
    done = wait_for(hub, job["id"], "done", "failed")
    assert done["status"] == "done", done["error"]
    assert done["trial"]["size"] == 512 and done["percent"] == 100.0
    text = hub.config.read_text(encoding="utf-8")
    server = engines_home() / "stable-diffusion.cpp" / f"{engines.SD_TAG}-cuda12" / "sd-server.exe"
    assert server.read_bytes() == b"MZ server" and lc.macros(text)["sd_server"] == f'"{server.as_posix()}"'
    assert (server.parent / "cudart64_12.dll").exists()  # the CUDA runtime beside it
    cpu = engines_home() / "stable-diffusion.cpp" / f"{engines.SD_TAG}-cpu" / "sd-server.exe"
    assert cpu.read_bytes() == b"MZ cpu server" and lc.macros(text)["sd_server_cpu"] == f'"{cpu.as_posix()}"'
    assert done["plan"]["cpu"] == "draw-cpu" and done["trial"].get("where") != "cpu"  # the card drew it
    on_cpu = lc.model_view(text, "draw-cpu")
    assert on_cpu["engine"] == lc.SD_ENGINE and on_cpu["command"].startswith(f'"{cpu.as_posix()}"')
    view = lc.model_view(text, "draw")
    assert on_cpu["command"].replace(cpu.as_posix(), server.as_posix()) == view["command"]  # the same files
    folder = hub.tmp / "localchat-model" / "pictures" / "draw"
    vae = folder.parent / "_shared" / "test" / "Vae" / "vae.safetensors"  # one copy for the family (47.3)
    assert view["engine"] == lc.SD_ENGINE and "--steps 4" in view["command"]
    assert f'--vae "{vae.as_posix()}"' in view["command"]
    assert vae.read_bytes() == PICTURES["test/Vae"]["split_files/vae/vae.safetensors"]
    assert FakeLlamaSwap.asked[-1] | {"prompt": ""} == {"model": "draw", "prompt": "", "size": "512x512", "n": 1,
                                                        "response_format": "b64_json"}  # fmt: skip
    assert FakeHub.picture_auth and set(FakeHub.picture_auth) == {"Bearer hf_good"}
    assert FakeHub.github_auth and not any(FakeHub.github_auth)
    chat = {m["id"] for m in hub.get("/v1/models").json()["models"]}
    assert "llama-swap/draw" not in chat and "llama-swap/draw-cpu" not in chat  # not chat models
    assert [(m["model_id"], m["cpu_id"]) for m in hub.get("/v1/visual/models").json()["models"]] == [
        ("draw", "draw-cpu")]  # fmt: skip
    assert hub.get("/v1/install/pictures").json()["models"][0]["installed"] == ["draw"]
    again = hub.post("/v1/install/pictures", json={"id": "draw"})
    assert again.status_code == 409 and "уже установлена" in again.json()["detail"]

    gone = hub.delete("/v1/install/models/draw").json()["job"]
    assert gone["status"] == "removed" and not folder.exists() and server.exists()  # the engine stays for others
    assert not vae.exists() and not vae.parents[2].exists()  # nobody else names it: away, its folders too
    text = hub.config.read_text(encoding="utf-8")
    assert not {"draw", "draw-cpu"} & set(lc.model_blocks(text)) and "sd_server" in lc.macros(text)

    FakeLlamaSwap.blank = {"draw"}  # the next one: no engine to fetch; on the card its trial comes out flat grey
    job = hub.post("/v1/install/pictures", json={"id": "draw"}).json()["job"]
    assert [f["role"] for f in job["files"]] == ["diffusion-model", "llm", "vae"]
    done = wait_for(hub, job["id"], "done", "failed")
    assert done["status"] == "done" and done["trial"]["where"] == "cpu", done["error"]  # the processor drew it
    assert [b["model"] for b in FakeLlamaSwap.asked[-2:]] == ["draw", "draw-cpu"]
    models = hub.get("/v1/visual/models").json()["models"]
    assert (models[0]["instead"], models[0]["cpu_id"]) == ("draw-cpu", "draw-cpu")  # pictures begin there
    hub.delete("/v1/install/models/draw")

    FakeLlamaSwap.blank = True  # grey on the processor too: it does not count
    job = hub.post("/v1/install/pictures", json={"id": "draw"}).json()["job"]
    failed = wait_for(hub, job["id"], "failed", "done")
    assert failed["status"] == "failed" and "пустой" in failed["error"] and "Повторить" in failed["error"]
    text = hub.config.read_text(encoding="utf-8")
    assert not {"draw", "draw-cpu"} & set(lc.model_blocks(text))  # withdrawn, both; its files stay
    assert (folder / "draw-Q4_0.gguf").exists()
    assert hub.post("/v1/install/pictures", json={"id": "nope"}).status_code == 404


def test_a_model_whose_licence_forbids_commercial_use_is_fetched_only_with_the_persons_consent(hub, monkeypatch):
    """62 (the user's word 2026-11-21): a model whose licence forbids commercial use - a chat model found on Hugging
    Face, a picture model of the list - is refused before anything starts unless the person said «Понимаю, скачать»
    (`licence_ok`): 409 with the code the window asks by, the model's name and its licence; nothing queued, nothing
    fetched. With it - as any other. A free one is not asked about."""
    FakeHub.licence = "cc-by-nc-4.0"
    refused = hub.post("/v1/install", json={"repo": "test/Tiny-GGUF", "quant": "Q4_K_M"})
    assert refused.status_code == 409
    detail = refused.json()["detail"]
    assert (detail["code"], detail["name"], detail["licence"]) == ("licence", "Tiny Q4_K_M", "cc-by-nc-4.0")
    assert "запрещает коммерческое использование" in detail["message"]
    assert hub.get("/v1/install/jobs").json()["jobs"] == [] and not FakeHub.ranges
    job = hub.post("/v1/install", json={"repo": "test/Tiny-GGUF", "quant": "Q4_K_M", "licence_ok": True}).json()["job"]
    done = wait_for(hub, job["id"], "done", "failed")
    assert done["status"] == "done", done["error"]

    monkeypatch.setenv(engines.GITHUB_ENV, f"http://127.0.0.1:{FakeHub.port}")
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    catalog["pictures"] = [{**DRAW, "license": "flux-1-dev-non-commercial-license"}, {**DRAW, "id": "free"}]
    mi.CATALOG.write_text(json.dumps(catalog), encoding="utf-8")
    installer = hub.app.state.installer
    monkeypatch.setattr(installer, "machine", lambda: MACHINE)
    monkeypatch.setattr(installer, "token", lambda: "hf_good")
    refused = hub.post("/v1/install/pictures", json={"id": "draw"})
    detail = refused.json()["detail"]
    assert refused.status_code == 409 and (detail["code"], detail["name"], detail["licence"]) == (
        "licence", "Draw", "flux-1-dev-non-commercial-license")  # fmt: skip
    assert len(hub.get("/v1/install/jobs").json()["jobs"]) == 1 and not FakeHub.github_auth  # the engine not fetched
    job = hub.post("/v1/install/pictures", json={"id": "draw", "licence_ok": True}).json()["job"]
    done = wait_for(hub, job["id"], "done", "failed")
    assert done["status"] == "done", done["error"]
    free = hub.post("/v1/install/pictures", json={"id": "free"})  # apache-2.0: not asked
    assert free.status_code == 200, free.text
    assert wait_for(hub, free.json()["job"]["id"], "done", "failed")["status"] == "done"


def test_the_lists_cards_say_what_a_licence_lets_one_do(hub, monkeypatch):
    """63.4б (DirectorIssues, problem 36; Ж2): the card of a picture or video model named its licence alone
    («flux-1-dev-non-commercial-license») - that it is not for work the person learnt from the window's question
    after «Установить», while a model found by the search says it beside its licence. The hub says what a licence
    lets one do (`license_kind`, as of a found model) with every card of both lists."""
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    catalog["pictures"] = [{**DRAW, "license": "flux-1-dev-non-commercial-license"}, {**DRAW, "id": "free"},
                           {**CLIP, "license": "ltx-2-community-license-agreement"}]  # fmt: skip
    mi.CATALOG.write_text(json.dumps(catalog), encoding="utf-8")
    monkeypatch.setattr(hub.app.state.installer, "machine", lambda: MACHINE)
    listed = {m["id"]: m.get("license_kind") for m in hub.get("/v1/install/pictures").json()["models"]}
    assert listed == {"draw": "closed", "free": "free", "clip": ""}  # the last: the hub cannot tell, the page says
    FakeHub.licence = "cc-by-nc-4.0"
    assert hub.get("/v1/install/catalog").json()["models"][0].get("license_kind") == "closed"


def test_a_video_model_installed_and_tried_with_a_short_video(hub, monkeypatch):
    """29.8а: Wan2.2-TI2V-5B (here «Clip»): its files from three repositories, the same engine; offered where this
    computer makes videos (hardware.pictures_for: local, or slow); its VAE in tiles where the tier says (Vulkan on
    NVIDIA falls without, 29.1); the trial - a short video through vid_gen."""
    monkeypatch.setenv(engines.GITHUB_ENV, f"http://127.0.0.1:{FakeHub.port}")
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    catalog["pictures"] = [DRAW, CLIP]
    mi.CATALOG.write_text(json.dumps(catalog), encoding="utf-8")
    installer = hub.app.state.installer
    monkeypatch.setattr(installer, "machine", lambda: {**MACHINE, "video": "slow", "tiles": True})
    listed = {m["id"]: m for m in hub.get("/v1/install/pictures").json()["models"]}
    assert (listed["clip"]["verdict"], listed["clip"]["kind"], listed["clip"]["purpose_words"]) == (
        "slow", "video", ["Видео"])  # fmt: skip

    job = hub.post("/v1/install/pictures", json={"id": "clip"}).json()["job"]
    assert [f["role"] for f in job["files"] if f["role"] != "engine"] == ["diffusion-model", "t5xxl", "vae"]
    done = wait_for(hub, job["id"], "done", "failed")
    assert done["status"] == "done", done["error"]
    assert done["plan"]["kind"] == "video" and done["trial"]["frames"] == 9 and "cpu" not in done["plan"]
    view = lc.model_view(hub.config.read_text(encoding="utf-8"), "clip")
    assert "--vae-tiling" in view["command"] and "--t5xxl" in view["command"] and "--flow-shift 5" in view["command"]
    trial = FakeLlamaSwap.video[-1]
    assert trial["path"] == "/upstream/clip/sdcpp/v1/vid_gen" and trial["video_frames"] == 9
    assert [m["model_id"] for m in hub.get("/v1/visual/models").json()["videos"]] == ["clip"]
    hub.delete("/v1/install/models/clip")

    monkeypatch.setattr(installer, "machine", lambda: {**MACHINE, "video": "cloud"})
    assert hub.get("/v1/install/pictures").json()["models"][1]["verdict"] == "no"
    refused = hub.post("/v1/install/pictures", json={"id": "clip"})
    assert refused.status_code == 409 and "облак" in refused.json()["detail"]


def test_a_page_in_place_of_an_answer_is_said_in_words(hub, monkeypatch):
    """ВО33: a network that wants a sign-in first answers every address with its own page, 200 - Hugging Face's
    «answer» was then no JSON, the hub's reader said ValueError, and the catalog, the search and a repository's page
    were a 500; GitHub's, for the picture engine, the same. And «Добавить звук» caught only an install's own refusal:
    Hugging Face not answering there was a 500 too. Each is said in words: 502."""
    monkeypatch.setenv(engines.GITHUB_ENV, f"http://127.0.0.1:{FakeHub.port}")
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    catalog["pictures"] = [CLIP]
    mi.CATALOG.write_text(json.dumps(catalog), encoding="utf-8")
    monkeypatch.setattr(hub.app.state.installer, "machine", lambda: {**MACHINE, "tiles": False})
    words = "похоже на страницу входа сети"

    FakeHub.page = True
    listed = hub.get("/v1/install/catalog")
    assert listed.status_code == 200 and words in listed.json()["models"][0]["error"]
    for path in ("/v1/install/search?q=tiny", "/v1/install/repo/test/Tiny-GGUF", "/v1/install/pictures/repo/test/Clip"):
        refused = hub.get(path)
        assert refused.status_code == 502 and "Hugging Face" in refused.json()["detail"], (path, refused.text)
        assert words in refused.json()["detail"], (path, refused.text)
    refused = hub.post("/v1/install", json={"repo": "test/Tiny-GGUF", "quant": "Q4_K_M"})
    assert refused.status_code == 502 and words in refused.json()["detail"]
    FakeHub.page = False

    FakeHub.github_page = True  # the picture engine's release
    refused = hub.post("/v1/install/pictures", json={"id": "clip"})
    assert refused.status_code == 502 and "GitHub" in refused.json()["detail"] and words in refused.json()["detail"]
    FakeHub.github_page = False
    assert hub.get("/v1/install/jobs").json()["jobs"] == []

    job = hub.post("/v1/install/pictures", json={"id": "clip"}).json()["job"]  # a video model, its family without sound
    assert wait_for(hub, job["id"], "done", "failed")["status"] == "done"
    sound = {"role": "audio-vae", "repo": "test/Sound-Vae", "path": "vae/clip_audio_vae.safetensors"}
    catalog["pictures"] = [{**CLIP, "files": [*CLIP["files"], sound]}]
    mi.CATALOG.write_text(json.dumps(catalog), encoding="utf-8")
    FakeHub.page = True  # «Добавить звук» asks Hugging Face for the file's size and sum
    refused = hub.post(f"/v1/install/jobs/{job['id']}/sound")
    assert refused.status_code == 502 and words in refused.json()["detail"], refused.text
    assert wait_for(hub, job["id"], "done", "queued", "failed")["status"] == "done"  # as it was
    FakeHub.page = False
    assert hub.post(f"/v1/install/jobs/{job['id']}/sound").status_code == 200


def test_an_answer_with_fields_of_another_kind_is_read_or_said_in_words(hub, monkeypatch):
    """ВО93 (models step 10): Hugging Face's and GitHub's answers are checked at the top only (ВО33) - one of the right
    shape with a field of another kind (a tag that is not a word, a date that is a number, a count in words, a list
    in place of a release, an asset with no address) was a TypeError, a ValueError or a KeyError: a 500. Now what can
    be read is shown - such a field as none -, and a release AFO cannot read is said in words: 502."""
    monkeypatch.setenv(engines.GITHUB_ENV, f"http://127.0.0.1:{FakeHub.port}")
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    catalog["pictures"] = [CLIP]
    mi.CATALOG.write_text(json.dumps(catalog), encoding="utf-8")
    monkeypatch.setattr(hub.app.state.installer, "machine", lambda: {**MACHINE, "tiles": False})

    FakeHub.odd = True
    shown = hub.get("/v1/install/repo/test/Tiny-GGUF")
    assert shown.status_code == 200, shown.text
    page = shown.json()
    assert (page["context_trained"], page["downloads"], page["updated"], page["pipeline"], page["license"]) == (
        0, 0, "", "", "mit")  # fmt: skip
    assert [v["quant"] for v in page["variants"]] == ["Q4_K_M", "Q8_0", "BF16"]
    for path in ("/v1/install/search?q=odd", "/v1/install/search?task=video&sort=trending"):
        found = hub.get(path)
        assert found.status_code == 200, (path, found.text)
        assert [(m["repo"], m["downloads"], m["updated"]) for m in found.json()["models"]] == [("test/Odd-GGUF", 0, "")]
    FakeHub.odd = False

    for odd, said in (("list", "GitHub ответил не тем"), ("assets", "нет сборки")):
        FakeHub.github_odd = odd
        refused = hub.post("/v1/install/pictures", json={"id": "clip"})
        assert refused.status_code == 502 and said in refused.json()["detail"], (odd, refused.status_code, refused.text)
    FakeHub.github_odd = ""
    assert hub.get("/v1/install/jobs").json()["jobs"] == []


def test_a_name_or_a_folder_llama_swap_would_misread_is_refused_in_words(hub, tmp_path):
    """ВО76 (models step 11): a repository's name was checked as «word/word» of letters, dots and dashes - `a/..` was
    the models' folder itself (and Hugging Face was asked for its list of all models), `con/nul` a folder Windows does
    not make; a file's name could hold `${…}`, and so could a folder chosen for the models or a model's file on the
    disk - their paths go into llama-swap's `cmd`, where `${…}` is llama-swap's own macro: one it does not know made
    it refuse the whole config, one it knows put its value in the path. Each is refused in words, before anything is
    asked for, queued or written."""
    for repo in ("a/..", "con/nul", "test/.hidden", "test/-x", "test/Tiny."):
        refused = hub.post("/v1/install", json={"repo": repo, "quant": "Q4_K_M"})
        assert refused.status_code == 422 and "автор/модель" in refused.json()["detail"], (repo, refused.text)
    assert hub.get("/v1/install/repo/con/nul").status_code == 422
    assert not hf.safe_path("Tiny-${PORT}-Q4_K_M.gguf") and hf.safe_path("Tiny-Q4_K_M.gguf")

    folder = tmp_path / "models ${PORT}"
    refused = hub.post("/v1/install", json={"repo": "test/Tiny-GGUF", "quant": "Q4_K_M", "folder": str(folder)})
    assert refused.status_code == 422 and "${" in refused.json()["detail"], refused.text
    assert not folder.exists()
    model = tmp_path / "mine ${llama_server}" / "Tiny-Q4_K_M.gguf"
    model.parent.mkdir()
    model.write_bytes(FILES["Tiny-Q4_K_M.gguf"])
    refused = hub.post("/v1/install/local", json={"path": str(model)})
    assert refused.status_code == 422 and "${" in refused.json()["detail"], refused.text
    assert hub.get("/v1/install/jobs").json()["jobs"] == []  # nothing queued, nothing written


def test_a_model_on_the_disk_is_looked_at_off_the_hubs_loop(hub, tmp_path, monkeypatch):
    """N1 г: «Добавить файл…» looked at the model's file, its parts and its projector - whether they are there, their
    sizes - in the hub's event loop: a file on a sleeping disk or a network held every request meanwhile. They are
    looked at in a worker thread now. Real files; the real look, its thread written down."""
    model = tmp_path / "own" / "Mine-Q8_0.gguf"
    model.parent.mkdir()
    model.write_bytes(tiny_gguf(400_000))
    lens = model.parent / "mmproj-Mine-F16.gguf"
    lens.write_bytes(tiny_gguf(100_000))
    looked_in: list[int] = []
    is_file, stat = Path.is_file, Path.stat

    def watched(real):
        def look(self, *args, **kwargs):
            if self in (model, lens):
                looked_in.append(threading.get_ident())
            return real(self, *args, **kwargs)

        return look

    loop = hub.portal.call(threading.get_ident)
    with monkeypatch.context() as patched:
        patched.setattr(Path, "is_file", watched(is_file))
        patched.setattr(Path, "stat", watched(stat))
        job = hub.post("/v1/install/local", json={"path": str(model), "projector": str(lens)})
    assert job.status_code == 200, job.text
    assert len(looked_in) >= 4 and loop not in looked_in, f"{looked_in.count(loop)} of {len(looked_in)} in the loop"
    assert wait_for(hub, job.json()["job"]["id"], "added", "failed")["status"] == "added"


def test_a_video_models_engine_keeps_room_on_the_card_for_its_own_work(hub, monkeypatch):
    """«Стабилизация», the user's words of 2026-11-20: «первый ролик падает, если другие программы заняли часть
    видеокарты». Stage 55's probe: sd.cpp `master-1053` keeps LTX-2.3's whole DiT (12.9 GB) on the card, and with
    ≈ 1.2 GB held by other programs the step's own memory and the 1 GB Windows keeps aside no longer fit
    («cannot make enough memory available on CUDA0» - «generate_video returned no results»), every video until one
    with a LoRA made the engine run by blocks. A video model's sd-server is started keeping room free on the card for
    its own work (`--max-vram` with a negative value - a reserve, not a budget); a picture model's - as it was."""
    monkeypatch.setenv(engines.GITHUB_ENV, f"http://127.0.0.1:{FakeHub.port}")
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    catalog["pictures"] = [DRAW, CLIP]
    mi.CATALOG.write_text(json.dumps(catalog), encoding="utf-8")
    installer = hub.app.state.installer
    monkeypatch.setattr(installer, "machine", lambda: {**MACHINE, "tiles": False})
    for model_id in ("clip", "draw"):
        job = hub.post("/v1/install/pictures", json={"id": model_id}).json()["job"]
        done = wait_for(hub, job["id"], "done", "failed")
        assert done["status"] == "done", done["error"]
    text = hub.config.read_text(encoding="utf-8")
    clip = lc.model_view(text, "clip")["command"].split()
    assert "--max-vram" in clip, "a video model's engine keeps no room on the card for its own work"
    assert float(clip[clip.index("--max-vram") + 1]) < 0  # a reserve of the card's free memory
    assert "--max-vram" not in lc.model_view(text, "draw")["command"]


def test_a_video_model_installed_before_gets_room_on_the_card_when_the_hub_starts(hub, monkeypatch):
    """«Стабилизация», 2026-11-20: the user's LTX-2.3 was installed before its engine kept room on the card. When the
    hub starts, an installed video model's block written without it gets `--max-vram -2` on its flags line - the
    block then is as an install writes it now, a copy of the file kept, every other line as it was; a block naming a
    reserve of its own keeps it; a picture model's is not touched; nothing to change - the file is not written."""
    monkeypatch.setenv(engines.GITHUB_ENV, f"http://127.0.0.1:{FakeHub.port}")
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    catalog["pictures"] = [DRAW, CLIP]
    mi.CATALOG.write_text(json.dumps(catalog), encoding="utf-8")
    installer = hub.app.state.installer
    monkeypatch.setattr(installer, "machine", lambda: {**MACHINE, "tiles": False})
    for model_id in ("clip", "draw"):
        job = hub.post("/v1/install/pictures", json={"id": model_id}).json()["job"]
        done = wait_for(hub, job["id"], "done", "failed")
        assert done["status"] == "done", done["error"]
    path = hub.config
    now = path.read_text(encoding="utf-8")
    before = now.replace(" --max-vram -2", "")  # the block as the code before the fix wrote it
    assert before != now and "--max-vram" not in before
    path.write_bytes(before.encode("utf-8"))

    hub.portal.call(installer.start)
    deadline = time.monotonic() + 15
    while "--max-vram" not in path.read_text(encoding="utf-8") and time.monotonic() < deadline:
        time.sleep(0.1)
    assert path.read_text(encoding="utf-8") == now, "the hub started, the video model's block has no room kept"
    assert lc.backups(path)[-1].read_text(encoding="utf-8") == before  # the file as it was, kept beside
    written = path.stat().st_mtime_ns
    assert hub.portal.call(installer.keep_room) == []  # nothing more to change: not written again
    assert path.stat().st_mtime_ns == written

    own = now.replace("--max-vram -2", "--max-vram -3")  # one the person set by hand
    path.write_bytes(own.encode("utf-8"))
    assert hub.portal.call(installer.keep_room) == [] and path.read_text(encoding="utf-8") == own


def test_a_video_model_installed_before_its_family_had_sound_gets_it_added(hub, monkeypatch):
    """52.4: the catalog gives a video family its audio VAE; a model installed before has none - its row says the
    sound can be added, «Добавить звук» fetches that one file (the others are not fetched again), writes it into the
    model's block as sd-server's flag, tries the model again - and the Studio films with it with sound. A model whose
    family films no sound, one that has it, one not installed - refused in words."""
    monkeypatch.setenv(engines.GITHUB_ENV, f"http://127.0.0.1:{FakeHub.port}")
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    catalog["pictures"] = [DRAW, CLIP]
    mi.CATALOG.write_text(json.dumps(catalog), encoding="utf-8")
    installer = hub.app.state.installer
    monkeypatch.setattr(installer, "machine", lambda: {**MACHINE, "tiles": False})
    job = hub.post("/v1/install/pictures", json={"id": "clip"}).json()["job"]
    assert wait_for(hub, job["id"], "done", "failed")["status"] == "done"
    draw = hub.post("/v1/install/pictures", json={"id": "draw"}).json()["job"]
    assert wait_for(hub, draw["id"], "done", "failed")["status"] == "done"

    def row(job_id):
        return next(j for j in hub.get("/v1/install/jobs").json()["jobs"] if j["id"] == job_id)

    assert row(job["id"])["sound"] == "" and row(draw["id"])["sound"] == ""  # the family films no sound yet
    refused = hub.post(f"/v1/install/jobs/{job['id']}/sound")
    assert refused.status_code == 409 and "без звука" in refused.json()["detail"]

    sound = {"role": "audio-vae", "repo": "test/Sound-Vae", "path": "vae/clip_audio_vae.safetensors"}
    # (52.7 live) and its flags of today: the stand's LTX, installed before the family got `--flash-attn auto,te=off`,
    # had its block written again with the flags of that day - and filmed one still picture
    today = {**CLIP, "files": [*CLIP["files"], sound], "flags": [*CLIP["flags"], "--flash-attn", "auto,te=off"]}
    catalog["pictures"] = [DRAW, today]
    mi.CATALOG.write_text(json.dumps(catalog), encoding="utf-8")
    assert "--flash-attn" not in lc.model_view(hub.config.read_text(encoding="utf-8"), "clip")["command"]
    assert row(job["id"])["sound"] == "add" and row(draw["id"])["sound"] == ""
    assert not hub.get("/v1/visual/models").json()["videos"][0]["sound"]
    FakeHub.picture_auth.clear()
    FakeLlamaSwap.listed.clear()
    trials = len(FakeLlamaSwap.video)
    asked = hub.post(f"/v1/install/jobs/{job['id']}/sound").json()["job"]
    assert asked["status"] == "queued" and [f["role"] for f in asked["files"]][-1] == "audio-vae"
    done = wait_for(hub, job["id"], "done", "failed")
    assert done["status"] == "done", done["error"]
    assert done["model_id"] == "clip" and row(job["id"])["sound"] == "on"
    kept = Path(next(f for f in done["files"] if f["role"] == "audio-vae")["at"])
    assert kept.read_bytes() == PICTURES["test/Sound-Vae"]["vae/clip_audio_vae.safetensors"]
    assert len(FakeHub.picture_auth) == 1  # the one file fetched, nothing else again
    view = lc.model_view(hub.config.read_text(encoding="utf-8"), "clip")
    assert f'--audio-vae "{kept.as_posix()}"' in view["command"] and "--t5xxl" in view["command"]
    assert "--flash-attn auto,te=off" in view["command"]  # the family's flags of today, kept in the row
    assert row(job["id"])["plan"]["flags"] == [*today["flags"], *mi.VIDEO_RESERVE]  # and room kept on the card
    assert list(lc.model_blocks(hub.config.read_text(encoding="utf-8"))).count("clip") == 1
    assert len(FakeLlamaSwap.video) == trials + 1  # tried again, with the file
    # (52.7 live) a block written again under its own name: llama-swap names the model before it has reread the
    # file and after alike - the trial came while it was rereading («group is shutting down»). The hub takes the
    # block out first and sees the model gone - llama-swap has reread - then writes it back and sees it named
    gone = next(i for i, ids in enumerate(FakeLlamaSwap.listed) if "clip" not in ids)
    assert any("clip" in ids for ids in FakeLlamaSwap.listed[gone:])
    assert hub.get("/v1/visual/models").json()["videos"][0]["sound"]

    again = hub.post(f"/v1/install/jobs/{job['id']}/sound")
    assert again.status_code == 409 and "уже" in again.json()["detail"]
    assert hub.post("/v1/install/jobs/nope/sound").status_code == 404
    assert hub.post(f"/v1/install/jobs/{draw['id']}/sound").status_code == 409


def test_a_picture_set_whose_repository_hugging_face_renamed_installs(hub, monkeypatch):
    """47.9: Hugging Face renames a repository (Comfy-Org/flux2-klein-4B became Comfy-Org/Flux-2-Klein-4B) and answers
    the old name with a 307 to the new one: the set's file list and its download follow it. The set keeps the name its
    catalog gives - the key its shared files are known by (47.3)."""
    monkeypatch.setenv(engines.GITHUB_ENV, f"http://127.0.0.1:{FakeHub.port}")
    old = {**DRAW, "files": [{**f, "repo": "test/Old-Words-GGUF"} if f["role"] == "llm" else f for f in DRAW["files"]]}
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    catalog["pictures"] = [old]
    mi.CATALOG.write_text(json.dumps(catalog), encoding="utf-8")
    monkeypatch.setattr(hub.app.state.installer, "machine", lambda: MACHINE)

    asked = hub.post("/v1/install/pictures", json={"id": "draw"})
    assert asked.status_code == 200, asked.text
    done = wait_for(hub, asked.json()["job"]["id"], "done", "failed")
    assert done["status"] == "done", done["error"]
    assert next(f["repo"] for f in done["files"] if f["role"] == "llm") == "test/Old-Words-GGUF"
    words = hub.tmp / "localchat-model" / "pictures" / "_shared" / "test" / "Old-Words-GGUF" / "words-Q4_K_M.gguf"
    assert words.read_bytes() == PICTURES["test/Words-GGUF"]["words-Q4_K_M.gguf"]


def test_a_picture_engine_the_config_names_is_not_unpacked_again(hub, monkeypatch):
    """47.9 (found live): picture installs queued before the first one names the engine in the config each carry its
    archives, and the next one configured unpacked them again over the folder another model's sd-server runs from -
    Windows refused (`ggml-base.dll`: Permission denied) and the model was not installed. The engine the config names
    already is not unpacked again; here «Повторить» of a model whose trial failed, its engine's files held."""
    monkeypatch.setenv(engines.GITHUB_ENV, f"http://127.0.0.1:{FakeHub.port}")
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    mi.CATALOG.write_text(json.dumps({**catalog, "pictures": [DRAW]}), encoding="utf-8")
    monkeypatch.setattr(hub.app.state.installer, "machine", lambda: MACHINE)
    FakeLlamaSwap.blank = True  # its trial comes out grey on the card and on the processor: failed, its files kept
    job = hub.post("/v1/install/pictures", json={"id": "draw"}).json()["job"]
    assert [f["role"] for f in job["files"]][:3] == ["engine"] * 3
    assert wait_for(hub, job["id"], "failed", "done")["status"] == "failed"
    held = [p for p in (engines_home() / "stable-diffusion.cpp").rglob("*") if p.is_file()]
    assert held and "sd_server" in lc.macros(hub.config.read_text(encoding="utf-8"))
    for path in held:  # as a running sd-server holds them: not to be written over
        path.chmod(stat.S_IREAD)
    try:
        FakeLlamaSwap.blank = False
        assert hub.post(f"/v1/install/jobs/{job['id']}/resume").json()["job"]["status"] != "failed"
        done = wait_for(hub, job["id"], "done", "failed")
    finally:
        for path in held:
            path.chmod(stat.S_IREAD | stat.S_IWRITE)
    assert done["status"] == "done", done["error"]


def test_a_picture_familys_encoder_and_vae_are_one_copy_for_its_models(hub, monkeypatch):
    """47.3: picture models of one family share their encoder and VAE - the same repository, path and sha256. A new
    install takes the file where an earlier install keeps it (the four sets' own folders too) and downloads only its
    own model; one with nobody to take from downloads them into `pictures/_shared`. Removing a model deletes a shared
    file only when no other install names it - counted from the installs, not kept in a counter.
    Д15.7 (the user, 2026-12-10: «при нажатие на установить оно магическим образом полняется на 50 процентов»): what
    of an install lay on the disk before its first byte came is written into its plan, `had_bytes` - the window says
    it beside the percent. The first of a family: nothing; the next one: the encoder and the VAE."""
    monkeypatch.setenv(engines.GITHUB_ENV, f"http://127.0.0.1:{FakeHub.port}")
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    catalog["pictures"] = [DRAW, {**DRAW, "id": "best", "tier": "quality", "name": "Best"}]
    mi.CATALOG.write_text(json.dumps(catalog), encoding="utf-8")
    monkeypatch.setattr(hub.app.state.installer, "machine", lambda: MACHINE)
    pictures = hub.tmp / "localchat-model" / "pictures"
    shared = pictures / "_shared"
    words, vae = shared / "test" / "Words-GGUF" / "words-Q4_K_M.gguf", shared / "test" / "Vae" / "vae.safetensors"

    def install(set_id: str) -> dict:
        job = hub.post("/v1/install/pictures", json={"id": set_id}).json()["job"]
        done = wait_for(hub, job["id"], "done", "failed")
        assert done["status"] == "done", done["error"]
        return done

    def parts(job: dict) -> list:
        return [(f["role"], f.get("at")) for f in job["files"] if f["role"] != "engine"]

    def own(job: dict) -> int:  # its files but the engine: that one is the first install's to fetch, the next has it
        return sum(f["size"] for f in job["files"] if f["role"] != "engine")

    draw = install("draw")  # nobody to take from: one copy for the family
    assert parts(draw) == [("diffusion-model", None), ("llm", str(words)), ("vae", str(vae))]
    assert vae.read_bytes() == PICTURES["test/Vae"]["split_files/vae/vae.safetensors"]
    assert draw["plan"]["had_bytes"] == 0  # nothing of it was there
    best = install("best")
    assert parts(best) == parts(draw) and best["percent"] == 100.0
    kept = words.stat().st_size + vae.stat().st_size
    assert 0 < kept < own(best) and best["plan"]["had_bytes"] - kept in (0, best["total_bytes"] - own(best))
    assert sorted(p.name for p in (pictures / "best").iterdir()) == ["draw-Q4_0.gguf"]  # only its own model came
    command = lc.model_view(hub.config.read_text(encoding="utf-8"), "best")["command"]
    assert f'--llm "{words.as_posix()}"' in command and f'--vae "{vae.as_posix()}"' in command
    hub.delete("/v1/install/models/draw")
    assert words.exists() and vae.exists() and not (pictures / "draw").exists()  # best's too
    hub.delete("/v1/install/models/best")
    assert not shared.exists() and not (pictures / "best").exists()  # nobody names them now: away, folders too

    # an install from before 47.3 keeps them in its own folder: a new one takes them there
    draw = install("draw")
    old = pictures / "draw"
    files = [{k: v for k, v in f.items() if k != "at"} for f in draw["files"]]
    for f in draw["files"]:
        if f.get("at"):
            Path(f["at"]).replace(old / Path(f["at"]).name)
    for empty in [*sorted(shared.rglob("*"), reverse=True), shared]:  # there was no `_shared` then
        empty.rmdir()
    hub.app.state.db.call(lambda c: c.execute("UPDATE model_installs SET files = ? WHERE id = ?",
                                              (json.dumps(files), draw["id"])))  # fmt: skip
    best = install("best")
    assert parts(best) == [("diffusion-model", None), ("llm", str(old / words.name)), ("vae", str(old / vae.name))]
    assert not shared.exists()  # nothing downloaded again
    hub.delete("/v1/install/models/draw")
    assert (old / words.name).exists() and not (old / "draw-Q4_0.gguf").exists()  # best names them
    hub.delete("/v1/install/models/best")
    assert not old.exists()


def test_a_found_picture_models_variants_judged_with_the_parts_it_runs_with(hub, monkeypatch):
    """47.4-47.5: a found model of a known family - its variants, each judged here with the family's encoder and VAE as
    stable-diffusion.cpp places them itself (auto-fit): the model with its room for computing on the card - fast; the
    model in RAM, on the card in pieces - slower, not «does not fit»; not even the RAM holds them all - no. The parts
    already on the disk (47.3) are not counted as coming; a repository of no known family is refused in words."""
    monkeypatch.setenv(engines.GITHUB_ENV, f"http://127.0.0.1:{FakeHub.port}")
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    mi.CATALOG.write_text(json.dumps({**catalog, "pictures": [DRAW]}), encoding="utf-8")
    installer = hub.app.state.installer
    monkeypatch.setattr(installer, "machine", lambda: MACHINE)
    with monkeypatch.context() as small:  # the stand's files are kilobytes: so are the memory and the room
        for name in ("PICTURE_COMPUTE_GIB", "PICTURE_STAGING_GIB", "SD_MARGIN_GIB", "TIGHT_GIB"):
            small.setattr(mi, name, 0.0, raising=False)
        small.setattr(installer, "space", lambda: {"vram_gib": 70_000 / mi.GIB, "ram_gib": 200_000 / mi.GIB})
        found = hub.get("/v1/install/pictures/repo/someone/Draw-More-GGUF")
        assert found.status_code == 200, found.text
        shown = found.json()
        assert (shown["family"], shown["name"], shown["kind"], shown["engine"]) == ("draw", "Draw", "image", True)
        assert (shown["license"], shown["license_kind"]) == ("apache-2.0", "free")  # none on its page: the family's
        assert [(v["quant"], v["verdict"]) for v in shown["variants"]] == [
            ("Q2_K", "gpu"), ("Q4_0", "gpu"), ("Q8_0", "split"), ("F16", "no")]  # fmt: skip
        assert shown["recommended"] == "Q4_0"  # the largest that is fast here
        assert [(p["role"], p["size"], p["have"]) for p in shown["parts"]] == [
            ("llm", 60_000, False), ("vae", 30_000, False)]  # fmt: skip
        q4 = shown["variants"][1]
        assert (q4["size"], q4["with_parts"], q4["coming"]) == (40_000, 130_000, 130_000)

        job = hub.post("/v1/install/pictures", json={"id": "draw"}).json()["job"]  # the family's parts come with it
        assert wait_for(hub, job["id"], "done", "failed")["status"] == "done"
        shown = hub.get("/v1/install/pictures/repo/someone/Draw-More-GGUF").json()
        assert [p["have"] for p in shown["parts"]] == [True, True] and not shown["engine"]
        assert (shown["variants"][1]["with_parts"], shown["variants"][1]["coming"]) == (130_000, 40_000)
        other = hub.get("/v1/install/pictures/repo/test/Words-GGUF")
        assert other.status_code == 404 and "семейств" in other.json()["detail"]

    # as sd.cpp's auto-fit places them, with its own room for computing (2 GiB for all the parts) and the encoder's
    # largest tensor - real sizes; the encoder and VAE wait in RAM when the card has no room for them: they run once a
    # picture. 47.9, on the RTX 5080 (14.9 GiB free): Qwen-Image-2512 Q4_K_M all in RAM, 37 s a 1024² picture;
    # Qwen-Image 2.1 Turbo Q4_K_M all on the card, 6 s
    space, laptop = {"vram_gib": 14.9, "ram_gib": 60.0}, {"vram_gib": 6.0, "ram_gib": 13.0}
    assert mi.picture_fit(13_299_089_408, 4_930_000_000, space) == "split"  # 2512 Q4_K_M: 12 683 MiB, measured
    assert mi.picture_fit(12_348_000_000, 4_930_000_000, space) == "tight"  # its Q4_K_S: 0,4 GiB to spare
    assert mi.picture_fit(11_500_000_000, 4_930_000_000, space) == "gpu"  # 1,2 GiB
    assert mi.picture_fit(4_199_546_880, 5_710_000_000, space) == "gpu"  # Qwen-Image 2.1 Turbo Q4_K_M, measured
    assert mi.picture_fit(4_199_546_880, 5_710_000_000, laptop) == "split"
    assert mi.picture_fit(2_470_000_000, 5_710_000_000, laptop) == "gpu"  # its Q2_K
    assert mi.picture_fit(40_870_000_000, 4_930_000_000, {"vram_gib": 15.0, "ram_gib": 29.0}) == "no"
    assert mi.picture_fit(2_470_000_000, 5_710_000_000, {"vram_gib": 0.0, "ram_gib": 13.0}) == "cpu"


def test_a_model_that_will_not_start_tries_smaller_settings_then_leaves_the_config(hub):
    FakeLlamaSwap.fail = True
    job = hub.post("/v1/install", json={"repo": "test/Tiny-GGUF", "quant": "Q4_K_M", "projector": False,
                                        "folder": str(hub.tmp / "models")}).json()["job"]  # fmt: skip
    failed = wait_for(hub, job["id"], "failed", "done")
    assert failed["status"] == "failed" and "не запустилась" in failed["error"]
    assert [(t["context"], t["gpu_layers"]) for t in failed["trial"]["tries"]] == [
        (16384, "all"), (8192, "all"), (4096, "all"), (4096, "auto")]  # fmt: skip
    assert hub.config.read_text(encoding="utf-8") == CONFIG  # its block went
    kept = hub.tmp / "models" / "test" / "Tiny-GGUF" / "Tiny-Q4_K_M.gguf"
    assert kept.exists() and [f["role"] for f in failed["files"]] == ["model"]  # files stay for «Повторить»
    FakeLlamaSwap.fail = False
    hub.post(f"/v1/install/jobs/{job['id']}/resume")
    done = wait_for(hub, job["id"], "done", "failed")
    assert done["status"] == "done" and "tiny-q4_k_m" in lc.model_blocks(hub.config.read_text(encoding="utf-8"))


def test_a_model_withdrawn_from_the_config_leaves_the_list_once_llama_swap_has_reread_it(hub):
    """(the live check of 2026-12-07) A model that would not start leaves the config - and the hub's list was read
    again at once, while llama-swap still served the file it read before (it looks every 2 s): the model stayed on the
    window's list. The list is read once llama-swap no longer names it."""
    FakeLlamaSwap.reread_s, FakeLlamaSwap.read = 1.5, None
    try:
        assert _listed(hub, "big")  # the stand-in has read the file as it is
        hub.portal.call(hub.app.state.installer._withdraw, "big")
    finally:
        FakeLlamaSwap.reread_s, FakeLlamaSwap.read = 0.0, None
    assert "big" not in lc.model_blocks(hub.config.read_text(encoding="utf-8"))
    assert not _shown(hub, "big")


def test_the_trials_layers_taken_off_are_tried_once_llama_swap_has_read_them(hub, monkeypatch):
    """The audit of internal errors, ВО88: the trial's smaller settings were waited for by their context - and the
    step that only takes the layers off the card (`smaller`: `-ngl 99` -> `--fit on`, the same context) has a context
    the old file told already: «read» came at once, the next try met the model as llama-swap still ran it, with its
    old `-ngl 99`, and the install ended «не запустилась» - `--fit on` never tried. Here the stand-in llama-swap runs
    the file it read before for 1.5 s after a change (as the real one does until it looks at it), and the model starts
    only without `-ngl 99`."""
    monkeypatch.setattr("hub.llama_config.WATCH_S", 2.0)  # llama-swap's look at the file: past the stand-in's reread
    FakeLlamaSwap.reread_s, FakeLlamaSwap.read, FakeLlamaSwap.unnoticed = 1.5, None, True
    FakeLlamaSwap.fails_on = "-ngl 99"
    try:
        assert not _listed(hub, "tiny-q4_k_m")  # the stand-in has read the file as it is before the install
        job = hub.post("/v1/install", json=TINY).json()["job"]
        done = wait_for(hub, job["id"], "done", "failed", timeout=60)
    finally:
        FakeLlamaSwap.reread_s, FakeLlamaSwap.read, FakeLlamaSwap.unnoticed = 0.0, None, False
        FakeLlamaSwap.fails_on = None
    assert done["status"] == "done", done["error"]
    assert [(t["context"], t["gpu_layers"], t["ok"]) for t in done["trial"]["tries"]] == [
        (16384, "all", False), (8192, "all", False), (4096, "all", False), (4096, "auto", True)]  # fmt: skip
    assert "--fit on" in lc.model_view(hub.config.read_text(encoding="utf-8"), done["model_id"])["command"]


def test_an_install_paused_resumed_and_cancelled(hub):
    FakeHub.slow = 0.05
    job = hub.post("/v1/install", json={"repo": "test/Tiny-GGUF", "quant": "BF16", "drive": "T"}).json()["job"]
    wait_for(hub, job["id"], "downloading")
    time.sleep(0.3)
    hub.post(f"/v1/install/jobs/{job['id']}/pause")
    paused = wait_for(hub, job["id"], "paused")
    folder = Path(paused["folder"])
    assert list(folder.glob("*.part")) and not paused["files"][0]["done"]
    FakeHub.slow = 0.0
    hub.post(f"/v1/install/jobs/{job['id']}/resume")
    assert wait_for(hub, job["id"], "done", "failed")["status"] == "done"
    assert (folder / "Tiny-BF16-00002-of-00002.gguf").read_bytes() == FILES["BF16/Tiny-BF16-00002-of-00002.gguf"]
    assert lc.model_view(hub.config.read_text(encoding="utf-8"), "tiny-bf16")["file"].endswith("00001-of-00002.gguf")

    FakeHub.slow = 0.05
    other = hub.post("/v1/install", json={"repo": "test/Tiny-GGUF", "quant": "Q4_K_M", "projector": False,
                                          "folder": str(hub.tmp / "cancel")}).json()["job"]  # fmt: skip
    wait_for(hub, other["id"], "downloading")
    hub.post(f"/v1/install/jobs/{other['id']}/cancel")
    assert wait_for(hub, other["id"], "cancelled")["status"] == "cancelled"
    assert not (hub.tmp / "cancel" / "test" / "Tiny-GGUF").exists()
    assert hub.delete(f"/v1/install/jobs/{other['id']}").json() == {"forgotten": other["id"]}
    assert hub.post("/v1/install", json={"repo": "test/Tiny-GGUF", "quant": "Q3"}).status_code == 404
    assert hub.post("/v1/install", json={"repo": "test/Tiny-GGUF", "quant": "Q4_K_M", "drive": "Q"}).status_code == 422


TINY = {"repo": "test/Tiny-GGUF", "quant": "Q4_K_M", "projector": False, "drive": "T"}


def test_the_hubs_stop_begins_no_next_download(hub):
    """ВО27: the hub stops with one install downloading and one waiting behind it. The stop told the one going to
    pause - and the worker, done with it, took the next from the queue with a new «stop» of its own nobody had set:
    its download began as the hub was leaving, the stop waited its 10 s out, and the thread went on writing the file
    under a row that said «загружается» (and held hub.lock: the next hub - «already running»). Now the stop is said
    first, and the worker takes nothing after it: the one going is paused, the next stays in the queue, and Hugging
    Face is asked nothing more."""
    FakeHub.slow = 0.05
    first = hub.post("/v1/install", json={"repo": "test/Tiny-GGUF", "quant": "BF16", "drive": "T"}).json()["job"]
    second = hub.post("/v1/install", json=TINY).json()["job"]
    wait_for(hub, first["id"], "downloading")
    time.sleep(0.3)
    began = time.monotonic()
    hub.portal.call(hub.app.state.installer.stop)
    took = time.monotonic() - began
    asked = len(FakeHub.seen)
    time.sleep(1.5)  # the next download would have begun by now: it is 0.6 s long
    states = {j["id"]: j["status"] for j in hub.get("/v1/install/jobs").json()["jobs"]}
    assert states == {first["id"]: "paused", second["id"]: "queued"}, "the stop began the next install"
    assert FakeHub.seen[asked:] == [], "Hugging Face asked after the stop"
    assert took < 3.0, f"the stop took {took:.1f} s"
    late = hub.post("/v1/install", json={"repo": "test/Tiny-GGUF", "quant": "Q8_0", "drive": "T"}).json()["job"]
    time.sleep(0.5)  # one that came in after the stop (its request read the file's header) waits for the next start
    assert wait_for(hub, late["id"], "queued", "downloading", "done")["status"] == "queued"


def test_a_late_progress_word_leaves_a_finished_installs_bytes_whole(hub):
    """The audit of internal errors, ВО78: the download's progress goes to the base from a task of its own (`_send` ->
    `_report`), and one that reached the base after the install's own last word wrote its smaller count over it - a
    whole run of the tests saw a Strata model «done» at 80 %. A progress word never takes the count back: here one
    comes after the install is done, as a late task does."""
    installer = hub.app.state.installer
    job = hub.post("/v1/install", json=TINY).json()["job"]
    done = wait_for(hub, job["id"], "done", "failed")
    assert done["status"] == "done" and done["percent"] == 100.0, done["error"]
    total = done["total_bytes"]
    hub.portal.call(installer._report, job["id"], int(total * 0.8), total)  # the late task's write
    after = wait_for(hub, job["id"], "done")
    assert (after["done_bytes"], after["percent"]) == (total, 100.0)


def _listed(hub, model_id):
    """Whether the hub's list of models has llama-swap's `model_id`, read from llama-swap anew."""
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    return f"llama-swap/{model_id}" in {m["id"] for m in hub.get("/v1/models").json()["models"]}


def _shown(hub, model_id):
    """Whether the hub's list of models has llama-swap's `model_id` as the window gets it - not read anew."""
    return f"llama-swap/{model_id}" in {m["id"] for m in hub.get("/v1/models").json()["models"]}


def test_an_install_cancelled_after_a_restart_in_its_trial_leaves_the_config_too(hub):
    """The audit of internal errors, ВО25 (step 1.10): «Отменить» deleted an install's files and took nothing out of
    llama-swap's config - right for a download, but a hub stopped during «записываю в llama-swap» or the trial leaves
    the block written and the row «на паузе». The model stayed in the chat's list, would not start, «Удалить» refused
    it («ещё не установлена») and installing it again wrote a second block, `…-2`. The cancel takes this install's own
    block out too; a block under its name that is not its own (another install's, the person's) stays."""
    installer = hub.app.state.installer
    job = hub.post("/v1/install", json=TINY).json()["job"]
    done = wait_for(hub, job["id"], "done", "failed")
    assert done["status"] == "done", done["error"]
    model_id, file = done["model_id"], Path(done["folder"]) / "Tiny-Q4_K_M.gguf"
    # as a hub killed during the trial leaves it: the block written (_configure), the row «trial»
    hub.app.state.db.call(lambda conn: mi._update(conn, job["id"], status="trial"))
    assert hub.portal.call(installer.start) == 1
    assert wait_for(hub, job["id"], "paused")["error"]
    assert model_id in lc.model_blocks(hub.config.read_text(encoding="utf-8")) and _listed(hub, model_id)

    cancelled = hub.post(f"/v1/install/jobs/{job['id']}/cancel")
    assert cancelled.status_code == 200 and cancelled.json()["job"]["status"] == "cancelled"
    assert not file.exists()
    assert hub.config.read_text(encoding="utf-8") == CONFIG  # its block is out, every other line as it was
    copies = [copy.read_text(encoding="utf-8") for copy in lc.backups(hub.config)]
    assert any(model_id in lc.model_blocks(text) for text in copies)  # the file as it was before, kept beside
    assert not _listed(hub, model_id)  # not in the chat's list
    again = hub.post("/v1/install", json=TINY).json()["job"]
    assert again["id"] != job["id"]
    done = wait_for(hub, again["id"], "done", "failed")
    assert done["status"] == "done" and done["model_id"] == model_id, done  # its own name, not `…-2`
    assert [m for m in lc.model_blocks(hub.config.read_text(encoding="utf-8")) if m.startswith("tiny")] == [model_id]

    # a block under its name that is not this install's: never taken out
    hub.app.state.db.call(lambda conn: mi._update(conn, again["id"], status="trial"))
    hub.portal.call(installer.start)
    theirs = hub.config.read_text(encoding="utf-8").replace(f'localchat_install: "{again["id"]}"',
                                                            'localchat_install: "another"')  # fmt: skip
    hub.config.write_text(theirs, encoding="utf-8")
    assert hub.post(f"/v1/install/jobs/{again['id']}/cancel").json()["job"]["status"] == "cancelled"
    assert hub.config.read_text(encoding="utf-8") == theirs


def test_an_install_cancelled_while_its_trial_waits_leaves_the_config_too(hub, monkeypatch):
    """ВО25, the worker's own way out: a trial a chat put off (48.9в) waits «ждёт пробного запуска» with its block in
    the config; stopped there by a cancel, the block stayed and the files went."""
    monkeypatch.setattr("hub.gpu_card.QUIET_S", 60.0)  # the trial put off waits on: the card is never still that long
    FakeLlamaSwap.answering = answering = threading.Event()
    try:
        job = hub.post("/v1/install", json=TINY).json()["job"]
        deadline = time.monotonic() + 20
        while not any(b.get("model") == "tiny-q4_k_m" for b in FakeLlamaSwap.asked):  # the trial's question is held
            assert time.monotonic() < deadline
            time.sleep(0.02)
        conv = hub.post("/v1/conversations", json={}).json()["id"]
        said = hub.post(f"/v1/conversations/{conv}/messages", json={"content": "привет", "model_id": "llama-swap/fast"})
        assert said.status_code == 202, said.text
        waiting = wait_for(hub, job["id"], "trialwait", "done", "failed", timeout=10)
        assert waiting["status"] == "trialwait", waiting
    finally:
        answering.set()
    model_id, file = waiting["model_id"], Path(waiting["folder"]) / "Tiny-Q4_K_M.gguf"
    assert model_id in lc.model_blocks(hub.config.read_text(encoding="utf-8")) and file.exists()

    assert hub.post(f"/v1/install/jobs/{job['id']}/cancel").status_code == 200
    gone = wait_for(hub, job["id"], "cancelled", "done", "failed", timeout=20)
    assert gone["status"] == "cancelled", gone
    assert not file.exists() and hub.config.read_text(encoding="utf-8") == CONFIG
    assert not _listed(hub, model_id)


def test_an_install_cancelled_while_it_is_written_into_the_config_or_tried_goes_whole(hub):
    """The audit of internal errors, ВО69: «Отменить» while the worker wrote the model into llama-swap's config or
    tried it only set an event nobody there looked at - the install ended «done», the cancel was lost, its block and
    files stayed. Now it is honoured at the next point where nothing is half-written - the block written, the trial's
    question (let go at once) -, and the install goes whole: its block out of the config, its files away."""
    # «записываю в llama-swap»: the stand-in rereads the file 1.5 s after it changed - the write waits for it
    FakeLlamaSwap.reread_s, FakeLlamaSwap.read = 1.5, None
    try:
        assert not _listed(hub, "tiny-q4_k_m")  # the stand-in has read the file as it is before the install
        job = hub.post("/v1/install", json=TINY).json()["job"]
        wait_for(hub, job["id"], "configuring")
        assert hub.post(f"/v1/install/jobs/{job['id']}/cancel").status_code == 200
        gone = wait_for(hub, job["id"], "cancelled", "done", "failed")
    finally:
        FakeLlamaSwap.reread_s, FakeLlamaSwap.read = 0.0, None
    assert gone["status"] == "cancelled", gone
    assert not (Path(gone["folder"]) / "Tiny-Q4_K_M.gguf").exists() and hub.config.read_text(encoding="utf-8") == CONFIG
    # (the live check of 2026-12-07) off the window's list too: the list was read again before llama-swap had reread
    # the file (it looks every 2 s), and the model gone from the config and the disk stayed in the list
    assert not _shown(hub, "tiny-q4_k_m")

    # the trial: its question is held by the stand-in until the cancel has been said
    FakeLlamaSwap.answering = answering = threading.Event()
    try:
        job = hub.post("/v1/install", json=TINY).json()["job"]
        deadline = time.monotonic() + 20
        while not any(b.get("model") == "tiny-q4_k_m" for b in FakeLlamaSwap.asked):
            assert time.monotonic() < deadline
            time.sleep(0.02)
        assert wait_for(hub, job["id"], "trial")
        assert hub.post(f"/v1/install/jobs/{job['id']}/cancel").status_code == 200
        answering.set()  # the answer comes: on the old code the trial went on with it to «done»
        gone = wait_for(hub, job["id"], "cancelled", "done", "failed")
    finally:
        answering.set()
        FakeLlamaSwap.answering = None
    assert gone["status"] == "cancelled", gone
    assert not (Path(gone["folder"]) / "Tiny-Q4_K_M.gguf").exists() and hub.config.read_text(encoding="utf-8") == CONFIG
    assert not _listed(hub, gone["model_id"])


def test_a_cancel_that_meets_the_install_done_takes_nothing_away(hub):
    """ВО69's neighbour (the audit's «Мельче»): «Отменить» read the install's row, then wrote «cancelled» whatever
    the row had become - an install the worker finished between the two was cancelled and its model's block and files
    taken away. The row is changed only while the install is not done; one done meanwhile is refused, in words. The
    base's own lock holds the cancel's write while the install becomes «done» by another connection to the file."""
    import sqlite3

    installer = hub.app.state.installer
    job = hub.post("/v1/install", json=TINY).json()["job"]
    done = wait_for(hub, job["id"], "done", "failed")
    assert done["status"] == "done", done["error"]
    file = Path(done["folder"]) / "Tiny-Q4_K_M.gguf"
    hub.app.state.db.call(lambda conn: mi._update(conn, job["id"], status="trial"))  # as the cancel reads it
    other = sqlite3.connect(hub.app.state.db.path, isolation_level=None)
    try:
        other.execute("BEGIN IMMEDIATE")  # the base's writes wait
        going = hub.portal.start_task_soon(installer.cancel, job["id"])
        deadline = time.monotonic() + 10
        while job["id"] not in installer._leaving:  # it has read the row: its write is on its way
            assert time.monotonic() < deadline and not going.done(), going
            time.sleep(0.01)
        time.sleep(0.3)
        other.execute("UPDATE model_installs SET status = 'done' WHERE id = ?", (job["id"],))  # the worker's «done»
        other.execute("COMMIT")
        with contextlib.suppress(mi.InstallError):
            going.result(timeout=20)
    finally:
        other.close()
    after = wait_for(hub, job["id"], "done", "cancelled")
    assert after["status"] == "done" and file.exists(), "a model finished meanwhile was cancelled"
    assert done["model_id"] in lc.model_blocks(hub.config.read_text(encoding="utf-8"))


def test_a_failed_install_taken_off_the_list_leaves_the_config_too(hub, monkeypatch):
    """ВО25, «Убрать»: an install that failed after its block was written (here - the trial itself falls, as on a disk
    gone) kept the block when it was taken off the list with its files. And a config llama-swap does not take without
    the block: nothing is deleted, the install stays, with why."""

    async def fallen(found, reachable):
        raise OSError("диск пропал")

    monkeypatch.setattr(hub.app.state.installer, "_try", fallen)

    def failed_install():
        job = hub.post("/v1/install", json=TINY).json()["job"]
        failed = wait_for(hub, job["id"], "failed", "done")
        assert failed["status"] == "failed" and "диск пропал" in failed["error"]
        assert failed["model_id"] in lc.model_blocks(hub.config.read_text(encoding="utf-8"))  # written before it fell
        return failed, Path(failed["folder"]) / "Tiny-Q4_K_M.gguf"

    failed, file = failed_install()
    assert file.exists() and _listed(hub, failed["model_id"])
    assert hub.delete(f"/v1/install/jobs/{failed['id']}").json() == {"forgotten": failed["id"]}
    assert not file.exists() and hub.config.read_text(encoding="utf-8") == CONFIG
    assert not _listed(hub, failed["model_id"])
    assert failed["id"] not in {j["id"] for j in hub.get("/v1/install/jobs").json()["jobs"]}

    # the model is a member of a group the person wrote: llama_config does not take such a block out - nothing goes
    failed, file = failed_install()
    with_block = hub.config.read_text(encoding="utf-8")
    grouped = with_block + f"\ngroups:\n  mine:\n    members:\n      - {failed['model_id']}\n"
    hub.config.write_text(grouped, encoding="utf-8")
    refused = hub.delete(f"/v1/install/jobs/{failed['id']}")
    assert refused.status_code == 422 and "groups" in refused.json()["detail"]
    assert file.exists() and hub.config.read_text(encoding="utf-8") == grouped
    assert wait_for(hub, failed["id"], "failed")["status"] == "failed"  # still on the list
    hub.config.write_text(with_block, encoding="utf-8")
    assert hub.delete(f"/v1/install/jobs/{failed['id']}").json() == {"forgotten": failed["id"]}
    assert not file.exists() and hub.config.read_text(encoding="utf-8") == CONFIG


def test_a_paused_download_goes_on_where_its_part_already_took_the_room(hub, monkeypatch):
    """Stage 48's review, finding 7: a big file's `.part` is as long as the file from its first piece (hf._pieces) -
    «Продолжить» asked for room for the whole file again and said «не хватает места» on a disk the part had filled. The
    room a resumed download needs is what its parts do not hold yet. A real disk: the room left after the part is
    less than the file by half of it, more than nothing."""
    big = 128 * 1024**2
    monkeypatch.setitem(FILES, "Tiny-Q6_K.gguf", tiny_gguf(big))
    monkeypatch.setattr(hf, "SEGMENT", 8 * 1024**2)
    monkeypatch.setattr(hf, "PARALLEL_MIN", 8 * 1024**2)
    FakeHub.slow = 0.05
    job = hub.post("/v1/install", json={"repo": "test/Tiny-GGUF", "quant": "Q6_K", "projector": False,
                                        "drive": "T"}).json()["job"]  # fmt: skip
    part = Path(job["folder"]) / "Tiny-Q6_K.gguf.part"
    deadline = time.monotonic() + 30.0
    while not (part.exists() and part.stat().st_size == big) and time.monotonic() < deadline:
        time.sleep(0.05)
    hub.post(f"/v1/install/jobs/{job['id']}/pause")
    assert wait_for(hub, job["id"], "paused")["files"][0]["done"] is False
    FakeHub.slow = 0.0
    free = shutil.disk_usage(part.anchor).free
    monkeypatch.setattr(mi, "DISK_MARGIN_GIB", (free - big // 2) / mi.GIB)  # the room left: less than the file
    hub.post(f"/v1/install/jobs/{job['id']}/resume")
    done = wait_for(hub, job["id"], "done", "failed", timeout=120.0)
    assert done["status"] == "done", done["error"]
    assert (Path(job["folder"]) / "Tiny-Q6_K.gguf").stat().st_size == big


def test_room_is_counted_on_the_disk_each_file_really_goes_to(hub, monkeypatch, tmp_path):
    """ВО32: the room was asked of the drive letter in the folder's name, and for all of an install's files at once.
    A models' folder that is a link to another disk was judged by the disk the link lies on; the picture engine's
    archives, which go to the engines' folder, were counted against the model's disk. Now each file is counted on the
    disk its place really lies on, each disk for its own files. One computer has one disk for the tests: what a disk
    has free is the stand-in's answer (`_usage`), where a folder really lies - the real disk's, through a real link."""
    other = tmp_path / "other-disk"  # another disk, by the stand-in
    (other / "models").mkdir(parents=True)
    link = tmp_path / "models-link"
    folder_link(other / "models", link)
    room = {"models": 10**12, "engines": 10**12, "other": 10**12}  # bytes free above the margin AFO keeps
    numbers = {"models": 1, "engines": 2, "other": 3}

    def usage(place: Path) -> tuple[int, int]:
        name = ("other" if place.is_relative_to(other.resolve())
                else "engines" if place.is_relative_to(engines_home().resolve()) else "models")  # fmt: skip
        return numbers[name], int(mi.DISK_MARGIN_GIB * mi.GIB) + room[name]

    monkeypatch.setattr(mi, "_usage", usage, raising=False)
    tiny = {"repo": "test/Tiny-GGUF", "quant": "Q4_K_M", "projector": False, "folder": str(link)}  # 180 000 bytes
    room["other"] = 100_000
    refused = hub.post("/v1/install", json=tiny)
    assert refused.status_code == 507, "a folder that is a link was judged by the disk the link lies on"
    assert "не хватает места" in refused.json()["detail"] and hub.get("/v1/install/jobs").json()["jobs"] == []
    room["other"] = 200_000
    job = hub.post("/v1/install", json=tiny).json()["job"]
    assert wait_for(hub, job["id"], "done", "failed")["status"] == "done"
    assert (other / "models" / "test" / "Tiny-GGUF" / "Tiny-Q4_K_M.gguf").is_file()

    # a picture model and, with it, the engine's archives: each on its own disk
    monkeypatch.setenv(engines.GITHUB_ENV, f"http://127.0.0.1:{FakeHub.port}")
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    catalog["pictures"] = [DRAW]
    mi.CATALOG.write_text(json.dumps(catalog), encoding="utf-8")
    monkeypatch.setattr(hub.app.state.installer, "machine", lambda: MACHINE)
    engines_home().mkdir(parents=True, exist_ok=True)  # as where llama-swap is: the engines' folder is there
    room["engines"] = 10  # no room where the archives go
    refused = hub.post("/v1/install/pictures", json={"id": "draw"})
    assert refused.status_code == 507, "the engine's archives were not counted on the engines' disk"
    assert str(Path(engines_home().anchor)) in refused.json()["detail"]
    room.update(engines=10**12, models=160_000 + 100)  # the model's disk: room for the model's files, not a byte more
    job = hub.post("/v1/install/pictures", json={"id": "draw"}).json()["job"]
    done = wait_for(hub, job["id"], "done", "failed")
    assert done["status"] == "done", done["error"]  # the archives are not the model's disk's to hold


def test_a_model_installed_while_the_engine_comes_waits_for_it(hub):
    """39.3 (2026-11-12): the scanner fetches the engine by itself (39.1) and the wizard offers a model at once -
    «Установить» said «нет конфига llama-swap» (409) while llama-swap was still on its way. Now the model downloads
    meanwhile and waits for the engine, «ждёт программу для локальных моделей»; once it is in, the model goes into
    its config and is tried. With no engine coming the refusal stays."""
    text = hub.config.read_text(encoding="utf-8")
    hub.config.unlink()  # no llama-swap here yet
    refused = hub.post("/v1/install", json={"repo": "test/Tiny-GGUF", "quant": "Q4_K_M"})
    assert refused.status_code == 409 and "нет конфига llama-swap" in refused.json()["detail"]

    setup_ = hub.app.state.setup
    setup_.job = {"status": "downloading", "auto": True, "build": "cuda-13", "done": 0, "total": 0}  # on its way
    sent = hub.post("/v1/install", json={"repo": "test/Tiny-GGUF", "quant": "Q4_K_M"})
    assert sent.status_code == 200, sent.text
    job = sent.json()["job"]
    deadline = time.monotonic() + 20
    while "ждёт программу для локальных моделей" not in (found := wait_for(hub, job["id"], "queued"))["error"]:
        assert time.monotonic() < deadline, found
        time.sleep(0.05)
    assert found["done_bytes"] == found["total_bytes"]  # downloaded meanwhile

    hub.config.write_text(text, encoding="utf-8")  # the engine is in
    setup_.job = {"status": "done", "auto": True}
    done = wait_for(hub, job["id"], "done", "failed")
    assert done["status"] == "done", done["error"]
    assert done["model_id"] in lc.model_blocks(hub.config.read_text(encoding="utf-8"))


def test_a_pause_holds_while_the_model_waits_for_the_engine(hub, monkeypatch):
    """ВО31: a model downloaded before the engine waits for it «в очереди», and «Пауза» there held for two seconds -
    `pause` wrote «paused» and the wait, which looks every ENGINE_WAIT_S, wrote «queued» over it; the engine in, the
    model the person had paused went into the config and was tried. Now the pause reaches the wait itself: the model
    stays paused, with the engine in too, until «Продолжить»."""
    monkeypatch.setattr(mi, "ENGINE_WAIT_S", 0.2)
    text = hub.config.read_text(encoding="utf-8")
    hub.config.unlink()  # no llama-swap here yet
    setup_ = hub.app.state.setup
    setup_.job = {"status": "downloading", "auto": True, "build": "cuda-13", "done": 0, "total": 0}  # on its way
    job = hub.post("/v1/install", json={"repo": "test/Tiny-GGUF", "quant": "Q4_K_M"}).json()["job"]
    deadline = time.monotonic() + 20
    while "ждёт программу для локальных моделей" not in (found := wait_for(hub, job["id"], "queued"))["error"]:
        assert time.monotonic() < deadline, found
        time.sleep(0.05)

    assert hub.post(f"/v1/install/jobs/{job['id']}/pause").status_code == 200
    wait_for(hub, job["id"], "paused")
    time.sleep(1.0)  # five looks of the wait
    assert wait_for(hub, job["id"], "paused", "queued")["status"] == "paused", "the wait wrote «в очереди» over it"
    hub.config.write_text(text, encoding="utf-8")  # the engine is in
    setup_.job = {"status": "done", "auto": True}
    time.sleep(1.0)
    still = wait_for(hub, job["id"], "paused", "queued", "configuring", "trialwait", "trial", "done", "failed")
    assert still["status"] == "paused", "a paused model was installed"
    assert job["model_id"] not in lc.model_blocks(hub.config.read_text(encoding="utf-8"))

    assert hub.post(f"/v1/install/jobs/{job['id']}/resume").status_code == 200
    done = wait_for(hub, job["id"], "done", "failed")
    assert done["status"] == "done", done["error"]
    assert done["model_id"] in lc.model_blocks(hub.config.read_text(encoding="utf-8"))


def test_a_pause_said_as_the_worker_takes_the_install_from_the_queue_holds(hub):
    """The audit of internal errors, ВО91: the worker reads the oldest queued install, then begins it; «Пауза» said
    between the two saw it «в очереди», not yet the worker's, and wrote «paused» past it - the worker went on with the
    row it had read, wrote «загружается» over the pause, and the model was installed. Now the worker passes over an
    install a pause is looking at (as over one a cancel takes away, ВО25): it stays paused until «Продолжить»."""
    installer = hub.app.state.installer
    FakeHub.slow = 0.05
    job = hub.post("/v1/install", json=TINY).json()["job"]
    wait_for(hub, job["id"], "downloading")
    hub.post(f"/v1/install/jobs/{job['id']}/pause")
    wait_for(hub, job["id"], "paused")
    FakeHub.slow = 0.0
    deadline = time.monotonic() + 10
    while installer.busy():  # the worker has looked at the queue once more and found nothing
        assert time.monotonic() < deadline
        time.sleep(0.02)

    async def taken_and_paused():
        await installer._set(job["id"], status="queued")  # back in the queue, the worker not told yet
        installer._kick()  # the worker reads the queue...
        await installer.pause(job["id"])  # ...while «Пауза» reads the install

    hub.portal.call(taken_and_paused)
    time.sleep(1.0)  # the download is 0.2 s long
    still = wait_for(hub, job["id"], "paused", "queued", "downloading", "configuring", "trial", "done", "failed")
    assert still["status"] == "paused", "the worker went on past the pause"
    assert hub.post(f"/v1/install/jobs/{job['id']}/resume").status_code == 200
    assert wait_for(hub, job["id"], "done", "failed")["status"] == "done"


def test_a_model_is_judged_by_this_computer_not_by_what_is_busy_now(hub):
    """38.1 (2026-11-12, a screenshot from the user's laptop): an RTX 3060 of 6 GB and 16 GB of RAM, Ollama holding a
    14B model. Ollama is not llama-swap, so the hub counted its memory as taken and judged every model «не поместится»,
    one of 3 GB too, and the wizard had nothing to offer. What fits is judged by the computer itself (computer.json):
    the video memory less 1 GB, the RAM less 3 GB; llama.cpp's buffers are one figure for the installer and tuning."""
    laptop = {
        "gpu": {"name": "RTX 3060 Laptop", "vram_total_mib": 6144, "vram_used_mib": 5734},
        "memory": {"ram_total_gib": 16.0, "ram_used_gib": 14.5},
        "local": {"reachable": True, "running": []},
    }
    hub.app.state.status.latest = laptop
    space = hub.get("/v1/install/system").json()["space"]
    assert (space["vram_gib"], space["ram_gib"]) == (5.0, 13.0)
    info = {"layers": 36, "kv_layers": 36, "kv_heads": 8, "key_length": 128, "value_length": 128,
            "context_trained": 40960}  # fmt: skip
    assert mi.verdict(3 * GIB, info, space) == "gpu"
    offered = hub.get("/v1/install/catalog").json()["models"][0]
    assert (offered.get("recommended") or {}).get("verdict") == "gpu"  # the wizard has a model to offer

    hub.app.state.status.latest = {**laptop, "local": {"reachable": True, "running": [{"model": "a"}]}}
    assert hub.get("/v1/install/system").json()["space"]["vram_gib"] == 5.0  # llama-swap's own model: the same room
    assert tuning.COMPUTE_GIB == llama_memory.COMPUTE_GIB  # one figure for llama.cpp's buffers


@pytest.mark.skipif(sys.platform != "darwin", reason="a Mac's disks have no letters: the folder's own disk")
def test_a_macs_models_folder_says_its_disks_free_room(hub):
    """M2.4 (the live check): a Mac has no drive letters - common/disks.py lists none - and «Папка AFO» showed no free
    room at all. Its free room is the disk's the folder really lies on."""
    hub.app.state.installer.drives = lambda: []  # a Mac's, as it is
    home = hub.get("/v1/install/system").json()["home"]
    real = mi._real_place(Path(home["folder"]))
    assert home["free_gib"] == pytest.approx(shutil.disk_usage(real).free / GIB, abs=1.0)
    assert home["free_gib"] > 0 and home["letter"] == ""  # no letter: nothing like «C:» in its row


SMALL_BLOCK = """
  "{name}":
    name: "{name}"
    cmd: |
      ${{llama_server}}
      -m "{path}"
      -ngl 99 -c 4096
      --host 127.0.0.1 --port ${{PORT}}
"""


def test_a_model_loading_while_other_programs_hold_the_memory_says_so(hub, monkeypatch):
    """38.2 (2026-11-12): what fits is judged by the computer (38.1), so a model loads even while another program
    holds the memory - Ollama's 14B on the laptop - and the driver lends it shared memory, several times slower. Not
    a refusal: words while it loads, «сейчас свободно … — закройте лишние программы». None when the memory is free,
    and none for what llama-swap's own models hold: they unload for it."""
    model = hub.tmp / "small.gguf"
    model.write_bytes(tiny_gguf(180_000))
    blocks = "".join(SMALL_BLOCK.format(name=name, path=model.as_posix()) for name in ("small", "other"))
    hub.config.write_text(hub.config.read_text(encoding="utf-8") + blocks, encoding="utf-8")
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    monkeypatch.setattr(FakeLlamaSwap, "banner", ["llama-swap loading model: small\n", "Done! (0.4s)\n"])

    def loading(status):
        hub.app.state.status.latest = status
        conv = hub.post("/v1/conversations", json={}).json()["id"]
        with hub.websocket_connect(
            "/v1/events", headers={"Authorization": hub.headers["Authorization"], **WS_HOST}
        ) as ws:
            ws.receive_json()
            sent = hub.post(
                f"/v1/conversations/{conv}/messages", json={"content": "привет", "model_id": "llama-swap/small"}
            )
            assert sent.status_code == 202
            seen = drain_until(ws, "chat.done")
        said = [m["payload"] for m in seen if m["type"] == "chat.loading"]
        assert said  # llama-swap's banner came as loading
        return {payload.get("memory", "") for payload in said}

    gpu, memory = {"name": "RTX 3060 Laptop", "vram_total_mib": 6144}, {"ram_total_gib": 16.0, "ram_used_gib": 8.0}
    ollama = {"gpu": {**gpu, "vram_used_mib": 5734}, "memory": memory, "local": {"reachable": True, "running": []}}
    (words,) = loading(ollama)
    assert words.startswith("сейчас свободно 0.4 ГБ видеопамяти из 6") and "закройте лишние программы" in words
    assert loading({**ollama, "gpu": {**gpu, "vram_used_mib": 600}}) == {""}  # the memory is free
    ours = {
        **ollama,
        "gpu": {**gpu, "vram_used_mib": 5632},
        "local": {"reachable": True, "running": [{"model": "other"}]},
    }
    assert loading(ours) == {""}  # 5.5 GB taken, 0.8 of it llama-swap's «other», which unloads: enough is free

    def busy(status):  # the install window's line: the same words, while llama-swap holds nothing
        hub.app.state.status.latest = status
        return hub.get("/v1/install/system").json()["space"]["busy"]

    assert busy(ollama).startswith("сейчас свободно 0.4 ГБ видеопамяти из 6")
    assert busy({**ollama, "gpu": {**gpu, "vram_used_mib": 1300}}) == ""  # the desktop's share, a little over
    assert busy(ours) == ""  # llama-swap's own model: the window says it unloads

    split = {"vram_gb": 3.0, "ram_gb": 6.0}  # a model partly in RAM, with 2 GB of RAM free now
    words = llama_memory.short_now(
        split, {**ollama, "gpu": {**gpu, "vram_used_mib": 0}, "memory": {**memory, "ram_used_gib": 14.0}}
    )
    assert words.startswith("сейчас свободно 2.0 ГБ ОЗУ") and "видеопамяти" not in words


def test_the_memory_reserves_are_the_users_to_change(hub):
    """38.3 (2026-11-12, the user's word: «запасы для опытных меняются в Настройки → Модели»): what a model may not
    count on of the computer's memory - 1 GB of the video memory, 3 GB of the RAM - is the user's to change. The
    installer, the wizard, the search, tuning and the window's estimate of a model's launch judge by it; it stays
    across a restart; what is out of bounds is refused in words."""
    system = hub.get("/v1/install/system").json()
    default = {"vram_gib": 1.0, "ram_gib": 3.0}
    assert system["reserve"] == {**default, "default": default}
    changed = hub.put("/v1/install/reserve", json={"vram_gib": 2.5, "ram_gib": 6}).json()
    assert changed["reserve"] == {"vram_gib": 2.5, "ram_gib": 6.0, "default": default}
    assert (changed["space"]["vram_gib"], changed["space"]["ram_gib"]) == (13.5, 58.0)  # 16 and 64 GB, less these
    assert changed["fits_params"] < system["fits_params"]  # the search's «поместится»
    assert hub.app.state.tuner._space()["vram_gib"] == 13.5  # tuning's room: the installer's
    assert hub.get("/v1/llama/models").json()["vram_reserve_gib"] == 2.5  # the window's estimate of a launch

    db, bus = hub.app.state.db, hub.app.state.bus
    started = mi.Installer(db, bus, None, None, llama_swap_url="", status=lambda: SPACE)  # the hub restarted
    assert started.space()["vram_gib"] == 15.0  # before it reads the database: the defaults
    hub.portal.call(started.load_reserve)
    assert (started.space()["vram_gib"], started.space()["ram_gib"]) == (13.5, 58.0)

    for wrong in ({"vram_gib": -1, "ram_gib": 3}, {"vram_gib": 1, "ram_gib": 100}, {"vram_gib": 9, "ram_gib": 3}):
        refused = hub.put("/v1/install/reserve", json=wrong)
        assert refused.status_code == 422 and "запас" in refused.json()["detail"]
    assert hub.get("/v1/install/system").json()["reserve"]["vram_gib"] == 2.5  # nothing changed by them
    back = hub.put("/v1/install/reserve", json=default).json()
    assert back["space"]["vram_gib"] == 15.0

    # a Mac's chip (M2.2): its own defaults - the memory's for macOS and the programs; the window's estimate takes
    # Metal's limit over what the RAM leaves; a reserve set by the person is theirs on it too
    hub.app.state.status.latest = MAC
    fresh = mi.Installer(db, bus, None, None, llama_swap_url="", status=lambda: MAC)
    assert fresh.reserve_view() == {**mi.MAC_RESERVE, "default": mi.MAC_RESERVE} and fresh.space()["vram_gib"] == 11.5
    listing = hub.get("/v1/llama/models").json()
    assert listing["vram_reserve_gib"] == 1.0  # the person's, set above: 16 GB less 3 leave more than Metal's limit
    hub.put("/v1/install/reserve", json=mi.MAC_RESERVE)
    assert hub.get("/v1/llama/models").json()["vram_reserve_gib"] == pytest.approx(12124 / 1024 - (16.0 - 4.5))
    assert listing["models"] and all(view["unified"] for view in listing["models"])
    assert hub.get("/v1/install/system").json()["reserve"]["default"] == mi.MAC_RESERVE


def test_what_this_computer_is_stays_in_a_file_across_restarts(hub):
    """35.2 (2026-11-08, the user's word: «сделать документ для приложение чтобы каждый раз не провести замеры»): the
    graphics card and the memory go into computer.json in the data folder, which an update leaves alone - only when
    they are different ones, not with what changes by the minute. A hub just started, before its first sample, judges
    by it: in its first seconds it said there was no card and no memory."""
    installer, file = hub.app.state.installer, data_paths().computer
    assert not file.exists()
    installer.note_machine(SPACE)
    saved = json.loads(file.read_text(encoding="utf-8"))
    assert (saved["gpu"], saved["vram_total_gib"], saved["ram_total_gib"]) == ("RTX", 16.0, 64.0) and saved["at"]
    written = file.read_bytes()
    busy = {"gpu": {**SPACE["gpu"], "vram_used_mib": 9000}, "memory": {**SPACE["memory"], "ram_used_gib": 50.0}}
    file.write_bytes(written + b" ")  # a write would take this space away
    installer.note_machine(busy)
    assert file.read_bytes() == written + b" "

    hub.app.state.status.latest = None  # no sample yet
    space = hub.get("/v1/install/system").json()["space"]
    assert (space["gpu"], space["vram_total_gib"], space["vram_gib"], space["ram_gib"]) == ("RTX", 16.0, 15.0, 61.0)
    started = mi.Installer(None, None, None, None, llama_swap_url="", status=lambda: None, computer=file)  # restarted
    assert started.space()["gpu"] == "RTX" and started.space()["ram_total_gib"] == 64.0

    other = {**SPACE, "gpu": {**SPACE["gpu"], "name": "RTX 6090", "vram_total_mib": 32768}}
    installer.note_machine(other)  # another card: the file says so
    assert json.loads(file.read_text(encoding="utf-8"))["gpu"] == "RTX 6090"
    installer.note_machine({"gpu": None, "memory": None})  # nothing sampled: nothing forgotten
    assert json.loads(file.read_text(encoding="utf-8"))["gpu"] == "RTX 6090"
    file.write_text("{not json", encoding="utf-8")  # only a memory: never a reason to fail
    broken = mi.Installer(None, None, None, None, llama_swap_url="", status=lambda: None, computer=file)
    assert broken.space()["gpu"] == "" and broken.space()["vram_total_gib"] == 0


def test_what_hugging_face_said_is_kept_for_the_next_start(hub, monkeypatch):
    """35.3 (D58): what Hugging Face said about the models offered lived in the hub's memory - after each update every
    model was asked again over the network (2-3 s, without a network «Каталог не загрузился»). Now it is in a file: the
    list comes at once and without a network, judged against the computer as it is now; an answer older than an hour is
    shown at once, and a newer one comes in the background for the next look."""
    installer, file = hub.app.state.installer, data_paths().hf_answers
    first = hub.get("/v1/install/catalog").json()["models"]
    assert first[0]["recommended"]["quant"] == "Q8_0" and file.exists()

    def restart():
        installer._repos.clear()
        installer._headers.clear()
        installer._load_answers()

    asked, real = [], hf.repository

    async def no_network(http, repo, token):
        asked.append(repo)
        raise hf.HubError("no network")

    def no_header(*_args):
        raise AssertionError("the header is kept: not read again")

    monkeypatch.setattr(hf, "repository", no_network)
    monkeypatch.setattr(hf, "header", no_header)
    restart()
    again = hub.get("/v1/install/catalog").json()["models"]
    assert again[0]["recommended"]["quant"] == "Q8_0" and "error" not in again[0] and asked == []

    hub.app.state.status.latest = {**SPACE, "gpu": {**SPACE["gpu"], "vram_total_mib": 512}}  # judged as it is now
    busy = hub.get("/v1/install/catalog").json()["models"][0]
    assert (busy.get("recommended") or {}).get("verdict") != "gpu" or busy["recommended"]["quant"] != "Q8_0"
    hub.app.state.status.latest = SPACE

    def aged():
        old = json.loads(file.read_text(encoding="utf-8"))
        for entry in old["repos"].values():
            entry["at"] -= 7200
        file.write_text(json.dumps(old), encoding="utf-8")
        restart()

    def until(condition):
        deadline = time.monotonic() + 10
        while not condition():
            assert time.monotonic() < deadline
            time.sleep(0.02)

    aged()
    shown = hub.get("/v1/install/catalog").json()["models"]  # no network, an old answer: still the list
    assert shown[0]["recommended"]["quant"] == "Q8_0" and "error" not in shown[0]
    until(lambda: asked == ["test/Tiny-GGUF"])

    async def counted(http, repo, token):
        asked.append(repo)
        return await real(http, repo, token)

    before = json.loads(file.read_text(encoding="utf-8"))["repos"]["test/Tiny-GGUF"]["at"]
    monkeypatch.setattr(hf, "repository", counted)
    asked.clear()
    assert hub.get("/v1/install/catalog").json()["models"][0]["recommended"]["quant"] == "Q8_0"
    until(lambda: json.loads(file.read_text(encoding="utf-8"))["repos"]["test/Tiny-GGUF"]["at"] > before + 3600)
    assert asked == ["test/Tiny-GGUF"]  # once: the next look has the new answer
    hub.get("/v1/install/catalog")
    assert asked == ["test/Tiny-GGUF"]

    file.write_text('{"repos": {"x": 1}, "headers": [2]}', encoding="utf-8")  # only a memory
    restart()
    assert installer._repos == {} and installer._headers == {}
    file.write_text("{not json", encoding="utf-8")
    restart()
    assert installer._repos == {}


def test_an_install_waits_for_tuning_and_a_chat_before_its_trial(hub):
    """34.4 (2026-11-08): «Подбор параметров» measured one model with llama-bench (past llama-swap) while an install's
    trial loaded the next into llama-swap - two models at once filled the memory. The install's trial stops tuning
    (48.9б1: a trial before tuning) and waits, its files down, until tuning lets the card go - «ждёт пробного запуска»
    - and, before its trial, while a chat answers (its model would be swapped out in the middle of an answer)."""
    installer, card = hub.app.state.installer, hub.app.state.card
    stopped = []
    assert hub.portal.call(lambda: card.try_take(TUNE, chats=True, stop=lambda: stopped.append(1)))  # tuning measures
    asked = len(FakeLlamaSwap.asked)
    job = hub.post("/v1/install", json={"repo": "test/Tiny-GGUF", "quant": "Q4_K_M", "projector": False}).json()["job"]
    waiting = wait_for(hub, job["id"], "trialwait")
    assert waiting["percent"] == 100.0 and waiting["files"][0]["done"]  # its files are down
    time.sleep(0.4)
    assert wait_for(hub, job["id"], "trialwait") and len(FakeLlamaSwap.asked) == asked  # nothing loaded meanwhile
    assert "tiny-q4_k_m" not in lc.model_blocks(hub.config.read_text(encoding="utf-8"))
    assert stopped  # the trial asked tuning to stop
    installer.card.asked["chat"] = 1  # a local chat answers
    hub.portal.call(card.give, TUNE)  # tuning has let go
    time.sleep(0.4)
    assert wait_for(hub, job["id"], "trialwait") and len(FakeLlamaSwap.asked) == asked
    installer.card.asked.pop("chat")
    assert wait_for(hub, job["id"], "done", "failed")["status"] == "done"
    assert FakeLlamaSwap.asked[-1]["model"] == "tiny-q4_k_m"


def test_the_installs_table_takes_the_new_states_and_keeps_its_rows(tmp_path, monkeypatch):
    """Migration 052 (34.4): SQLite keeps a CHECK as it was made - the table is made again with «trialwait» and
    «added», its rows kept."""
    import sqlite3
    import sys

    from hub.db import Database, available_migrations, migrate

    migrating = sys.modules["hub.db.migrate"]  # hub.db re-exports the function `migrate`, hiding the module
    every = available_migrations()
    monkeypatch.setattr(migrating, "available_migrations", lambda: [m for m in every if m[0] < 52])
    db = Database(tmp_path / "hub.db")
    db.call(migrate)
    row = ("INSERT INTO model_installs (id, repo, quant, files, folder, model_id, name, status, own_files) "
           "VALUES ('j1', '', 'Q4_K_M', '[]', 'D:/m', 'mine', 'Mine', 'done', 0)")  # fmt: skip
    db.call(lambda c: c.execute(row))
    added = "UPDATE model_installs SET status = 'added' WHERE id = 'j1'"
    with pytest.raises(sqlite3.IntegrityError):
        db.call(lambda c: c.execute(added))
    monkeypatch.setattr(migrating, "available_migrations", lambda: every)
    assert 52 in db.call(migrate)
    kept = db.call(lambda c: dict(c.execute("SELECT * FROM model_installs WHERE id = 'j1'").fetchone()))
    assert (kept["model_id"], kept["status"], kept["own_files"], kept["folder"]) == ("mine", "done", 0, "D:/m")
    for status in ("added", "trialwait"):
        db.call(lambda c, s=status: c.execute("UPDATE model_installs SET status = ? WHERE id = 'j1'", (s,)))
    db.close()


def test_a_cancelled_install_takes_its_list_of_pieces_too(hub, pieces):
    """32.2: a big file's list of pieces (`.parts`) stayed after «Отменить» - and with it the model's folder."""
    FakeHub.slow = 0.05  # a piece ~0.2 s
    folder = hub.tmp / "cancel" / "test" / "Tiny-GGUF"
    job = hub.post("/v1/install", json={"repo": "test/Tiny-GGUF", "quant": "Q4_K_M", "projector": False,
                                        "folder": str(hub.tmp / "cancel")}).json()["job"]  # fmt: skip
    deadline = time.monotonic() + 10.0
    while not (folder / "Tiny-Q4_K_M.gguf.parts").exists() and time.monotonic() < deadline:
        time.sleep(0.02)
    hub.post(f"/v1/install/jobs/{job['id']}/cancel")
    assert wait_for(hub, job["id"], "cancelled")["status"] == "cancelled"
    assert not folder.exists()


def test_a_gated_model_wants_the_token_and_the_hub_checks_it(hub):
    refused = hub.get("/v1/install/repo/test/Gated-GGUF")
    assert refused.status_code == 403 and "лицензию" in refused.json()["detail"]
    hub.app.state.secrets.set(hf.TOKEN, "hf_good")
    assert hub.get("/v1/install/repo/test/Gated-GGUF").status_code == 200
    assert hub.get("/v1/install/system").json()["token"]


def test_the_search_narrowed_by_what_for_size_and_order(hub):
    """32.5: the search on Hugging Face was by name only. Now: what for (Hugging Face's tags), how big (its parameter
    count - and «fits», as much as this computer holds), in what order, without the models whose refusals were taken
    out; with no words - the most popular."""

    def look(**params):
        return [m["repo"] for m in hub.get("/v1/install/search", params=params).json()["models"]]

    tiny, big, free = "test/Tiny-GGUF", "someone/Big-27B-MTP-GGUF", "someone/Tiny-abliterated-GGUF"
    assert look() == [tiny, big, free]  # no words: the most downloaded
    asked = FakeHub.searches[-1]
    assert asked["filter"] == ["gguf"] and "search" not in asked and "gguf" in asked["expand[]"]
    assert look(task="code") == [tiny] and FakeHub.searches[-1]["filter"] == ["gguf", "code"]
    assert look(task="vision") == [big] and FakeHub.searches[-1]["filter"] == ["gguf", "image-text-to-text"]
    assert look(task="chat", sort="likes") == [free, tiny, big]
    assert (FakeHub.searches[-1]["filter"], FakeHub.searches[-1]["sort"]) == (["gguf", "conversational"], ["likes"])
    assert look(sort="trending") == [big, free, tiny] and FakeHub.searches[-1]["sort"] == ["trendingScore"]
    assert look(sort="updated") == [free, big, tiny] and FakeHub.searches[-1]["sort"] == ["lastModified"]

    # Hugging Face read the 27B model's count from its projector: it comes under «up to 4 billion», the hub drops it
    assert look(size="small") == [tiny, free]
    assert FakeHub.searches[-1]["num_parameters"] == ["min:0,max:4000000000"]
    assert look(size="medium") == [] and FakeHub.searches[-1]["num_parameters"] == ["min:4000000000,max:15000000000"]
    assert look(size="huge") == [] and FakeHub.searches[-1]["num_parameters"] == ["min:40000000000"]
    fits = hub.get("/v1/install/system").json()["fits_params"]
    assert 22e9 < fits < 24e9  # 15 GB of video memory, a model of about Q4_K_M with a context of 8K
    assert look(size="fits") == [tiny, free] and FakeHub.searches[-1]["num_parameters"] == [f"min:0,max:{fits}"]
    assert mi.fits_params(mi.room({"memory": SPACE["memory"]})) > fits  # no graphics card: the 61 GB of RAM

    assert look(plain="true") == [tiny, big]  # no models with their refusals taken out
    assert look(q="tiny", plain="true", task="chat") == [tiny] and FakeHub.searches[-1]["search"] == ["tiny"]
    shown = hub.get("/v1/install/search", params={"q": "big"}).json()["models"][0]
    assert (shown["params"], shown["pipeline"]) == (27_000_000_000, "")  # by its name (32.4)
    assert hub.get("/v1/install/search", params={"task": "pictures"}).status_code == 422
    assert hub.get("/v1/install/search", params={"sort": "name"}).status_code == 422


def test_each_found_model_says_whether_it_fits_this_computer(hub):
    """41.1 (2026-11-12): beside each repository the search lists - «≈ 16,5 ГБ в Q4_K_M: часть в ОЗУ», by the
    count of weights Hugging Face read, with no more requests: a model taken as it usually is (FIT_BITS), judged as a
    variant is (verdict, the reserves of stage 38). A mixture of experts - by its architecture or by a name like
    «30B-A3B», which not every repository tags - loses little speed with its experts in RAM; a count nobody read - no
    estimate."""
    moe = {"id": "someone/Coder-30B-A3B-GGUF", "downloads": 1, "likes": 0, "trendingScore": 0,
           "lastModified": "2026-10-04T00:00:00.000Z", "tags": ["gguf"],
           "gguf": {"total": 30_532_122_624, "architecture": "qwen3moe"}}  # fmt: skip
    named = {**moe, "id": "someone/Mix-26B-A4B-GGUF", "gguf": {"total": 25_800_000_000, "architecture": "mix"}}
    unread = {**moe, "id": "someone/Unread-GGUF", "gguf": {}}
    SEARCH.extend([moe, named, unread])
    try:
        found = {m["repo"]: m for m in hub.get("/v1/install/search").json()["models"]}
    finally:
        del SEARCH[-3:]
    big, free = found["someone/Big-27B-MTP-GGUF"]["fit"], found["someone/Tiny-abliterated-GGUF"]["fit"]
    assert (big["gb"], big["quant"], big["verdict"]) == (16.5, "Q4_K_M", "split")  # 15 GB of video memory: no room
    assert big["words"] == "часть в ОЗУ — медленнее" and not found["someone/Big-27B-MTP-GGUF"]["moe"]
    assert (free["gb"], free["verdict"]) == (1.2, "gpu")
    assert found["someone/Coder-30B-A3B-GGUF"]["moe"] and found["someone/Coder-30B-A3B-GGUF"]["fit"]["verdict"] == (
        "split_moe")  # fmt: skip
    assert found["someone/Mix-26B-A4B-GGUF"]["moe"]  # by its name alone
    assert found["someone/Unread-GGUF"]["fit"] is None


def test_licences_in_words():
    """41.2 (2026-11-13, the user's word: the person decides how strict - in the filter itself): a free licence lets one
    work with the model with no conditions; a company's own (Llama, Gemma, Qwen) - for work too, on its terms; a
    research or non-commercial one - not for work; one the hub cannot tell - the model's page says."""
    kinds = {"apache-2.0": "free", "MIT": "free", "bsd-3-clause": "free", "cc-by-4.0": "free", "cc0-1.0": "free",
             "llama3.1": "terms", "gemma": "terms", "qwen": "terms", "creativeml-openrail-m": "terms",
             "cc-by-nc-4.0": "closed", "qwen-research": "closed", "flux-1-dev-non-commercial-license": "closed",
             "other": "", "": ""}  # fmt: skip
    assert {name: hf.license_kind(name) for name in kinds} == kinds


def test_the_search_by_build_language_licence_author_and_newest(hub):
    """41.2а: more filters - how the model is built (a mixture of experts or not: the hub tells, Hugging Face has no
    such filter), its language and its author (Hugging Face's), its licence - free, or for work on its own terms too
    (the hub's: Hugging Face takes one licence at a time), the newest first; and models that draw or film: «Установить»
    only for those AFO puts together itself (the main repository of a picture set), the others - their page."""

    def found(repo: str, downloads: int, day: int, tags: list[str], **gguf) -> dict:
        made = f"2026-11-1{day}T00:00:00.000Z"
        return {"id": repo, "downloads": downloads, "likes": 0, "trendingScore": 0, "createdAt": made,
                "lastModified": made, "tags": ["gguf", *tags], "gguf": gguf}  # fmt: skip

    extra = [
        found("unsloth/Coder-30B-A3B-GGUF", 4, 0, ["conversational", "ru", "license:apache-2.0"],
              total=30_532_122_624, architecture="qwen3moe"),
        found("bartowski/Llama-8B-GGUF", 3, 2, ["conversational", "en", "license:llama3.1"], total=8_000_000_000,
              architecture="llama"),
        found("someone/Research-7B-GGUF", 2, 1, ["conversational", "license:cc-by-nc-4.0"], total=7_000_000_000),
        found("leejet/FLUX.2-klein-4B-GGUF", 1, 3, ["text-to-image", "license:apache-2.0"]),
        found("someone/Other-Image-GGUF", 0, 4, ["text-to-image"], total=12_000_000_000),
        found("hum-ma/Wan2.2-TI2V-5B-Turbo-GGUF", 0, 5, ["text-to-video"]),
    ]  # fmt: skip
    coder, llama, research, flux, other, wan = (m["id"] for m in extra)
    tiny, big = "test/Tiny-GGUF", "someone/Big-27B-MTP-GGUF"

    def look(**params):
        return [m["repo"] for m in hub.get("/v1/install/search", params=params).json()["models"]]

    shipped = json.loads(Path(mi.__file__).with_name("model_catalog.json").read_text(encoding="utf-8"))["pictures"]
    kept = json.loads(mi.CATALOG.read_text(encoding="utf-8"))  # the test's catalog, with AFO's own picture sets
    mi.CATALOG.write_text(json.dumps({**kept, "pictures": shipped}), encoding="utf-8")
    SEARCH.extend(extra)
    try:
        assert look(build="moe") == [coder]
        assert coder not in look(build="dense") and tiny in look(build="dense")
        assert look(language="ru") == [coder] and FakeHub.searches[-1]["filter"] == ["gguf", "ru"]
        assert look(task="chat", language="en") == [llama]
        assert look(license="free") == [tiny, coder, flux]  # free: no conditions at all
        assert look(license="work") == [tiny, coder, llama, flux]  # and the companies' own, on their terms
        kinds = {m["repo"]: m["license_kind"] for m in hub.get("/v1/install/search").json()["models"]}
        assert (kinds[tiny], kinds[llama], kinds[research], kinds[big]) == ("free", "terms", "closed", "")
        assert look(author="unsloth") == [coder] and FakeHub.searches[-1]["author"] == ["unsloth"]
        assert look(sort="new")[:3] == [wan, other, flux] and FakeHub.searches[-1]["sort"] == ["createdAt"]
        drawn = {m["repo"]: m for m in hub.get("/v1/install/search", params={"task": "image"}).json()["models"]}
        assert FakeHub.searches[-1]["filter"] == ["gguf", "text-to-image"] and list(drawn) == [flux, other]
        assert (drawn[flux]["picture"], drawn[other]["picture"]) == ("flux2-klein-4b", "")  # AFO puts it together
        assert drawn[other]["fit"] is None and drawn[other]["drawn"]  # not llama.cpp's: no estimate of its memory
        assert not next(m for m in hub.get("/v1/install/search").json()["models"] if m["repo"] == coder)["drawn"]
        filmed = hub.get("/v1/install/search", params={"task": "video"}).json()["models"]
        assert [(m["repo"], m["picture"]) for m in filmed] == [(wan, "wan2.2-ti2v-5b-turbo")]
        for wrong in ({"build": "big"}, {"language": "zz"}, {"license": "any"}, {"author": "evil"}):
            assert hub.get("/v1/install/search", params=wrong).status_code == 422, wrong
    finally:
        del SEARCH[-len(extra) :]


def test_the_video_search_finds_models_by_text_and_by_picture(hub):
    """48.1: «Видео» finds the models that film from words and those that film from a picture - Hugging Face's
    `text-to-video` and `image-to-video` (its filters all have to match: two searches), each once, in the order asked:
    Wan2.2-I2V-A14B, the most downloaded of all, has only the second tag."""

    def found(repo: str, downloads: int, trending: int, day: int, tags: list[str]) -> dict:
        made = f"2026-11-1{day}T00:00:00.000Z"
        return {"id": repo, "downloads": downloads, "likes": 0, "trendingScore": trending, "createdAt": made,
                "lastModified": made, "tags": ["gguf", *tags], "gguf": {}}  # fmt: skip

    extra = [found("QuantStack/Wan2.2-I2V-A14B-GGUF", 9, 1, 2, ["image-to-video"]),
             found("unsloth/LTX-2.3-GGUF", 7, 3, 1, ["text-to-video", "image-to-video"]),
             found("someone/Wan-T2V-GGUF", 5, 7, 3, ["text-to-video"])]  # fmt: skip
    by_picture, both, by_text = (m["id"] for m in extra)

    def look(**params):
        return [m["repo"] for m in hub.get("/v1/install/search", params={"task": "video", **params}).json()["models"]]

    SEARCH.extend(extra)
    try:
        assert look() == [by_picture, both, by_text]
        assert sorted(s["filter"] for s in FakeHub.searches[-2:]) == [
            ["gguf", "image-to-video"],
            ["gguf", "text-to-video"],
        ]  # at once: any order
        assert look(sort="trending") == [by_text, both, by_picture]
        assert look(sort="new") == [by_text, by_picture, both]
        assert look(q="LTX") == [both]
        filmed = hub.get("/v1/install/search", params={"task": "video"}).json()["models"]
        assert all(m["drawn"] for m in filmed)  # sd-server's, not llama.cpp's
    finally:
        del SEARCH[-len(extra) :]


PAIR = {"id": "pair", "name": "Pair", "kind": "video", "purposes": ["video"], "tier": "video", "license": "apache-2.0",
        "original": "test/Pair", "bases": ["test/Pair"], "size": 832, "card": False, "about": {"ru": "Снимает"},
        "flags": ["--cfg-scale", "3.5", "--steps", "4", "--high-noise-steps", "2"],
        "clip": {"fps": 16, "grid": 32},  # its own clip (48.3): Wan2.1's 16 a second; a grid of 32 for the trial
        "modes": ["picture", "frames"],  # Wan2.2-I2V-A14B (48.5): only by a picture - its trial from AFO's own frame
        "files": [{"role": "diffusion-model", "repo": "test/Pair-GGUF", "path": "LowNoise/pair-LowNoise-Q4_0.gguf"},
                  {"role": "high-noise-diffusion-model", "repo": "test/Pair-GGUF",
                   "path": "HighNoise/pair-HighNoise-Q4_0.gguf"},
                  {"role": "t5xxl", "repo": "test/Umt5-GGUF", "path": "umt5-Q4_K_M.gguf"},
                  {"role": "vae", "repo": "test/Vae", "path": "split_files/vae/vae.safetensors"}]}  # fmt: skip
FILM = {"id": "film-dev", "name": "Film dev", "kind": "video", "purposes": ["video"], "tier": "video",
        "license": "apache-2.0", "original": "test/Film", "bases": ["test/Film"], "size": 768, "card": False,
        "about": {"ru": "Снимает"}, "names": {"has": ["dev"]}, "flags": ["--cfg-scale", "3", "--steps", "20"],
        "files": [{"role": "diffusion-model", "repo": "someone/Film-Two-GGUF", "path": "film-dev-Q4_0.gguf"},
                  {"role": "llm", "repo": "test/Words-GGUF", "path": "words-Q4_K_M.gguf"},
                  {"role": "vae", "repo": "test/Vae", "path": "split_files/vae/vae.safetensors"}]}  # fmt: skip
DISTILLED = {**FILM, "id": "film-distilled", "name": "Film distilled", "names": {"has": ["distilled"]},
             "flags": ["--cfg-scale", "1", "--steps", "8"],
             "files": [{"role": "diffusion-model", "repo": "someone/Film-Two-GGUF",
                        "path": "distilled/film-distilled-Q4_0.gguf"}, *FILM["files"][1:]]}  # fmt: skip


def test_a_found_video_model_among_the_others_of_its_repository(hub, monkeypatch):
    """48.2: a repository may hold several models - unsloth's LTX-2.3 the dev one and the distilled one (two families of
    one base model), MiniMax-H3 its encoder beside it - and Wan2.2 A14B comes in two halves, HighNoise and LowNoise, a
    pair of each quantization. A variant is of one model: its family's (`names` - words its path has), not one file
    a quantization kept and the others dropped; a pair is one variant - the low half the model, the high one
    `--high-noise-diffusion-model`, a half without its pair not offered; both come and go together."""
    monkeypatch.setenv(engines.GITHUB_ENV, f"http://127.0.0.1:{FakeHub.port}")
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    mi.CATALOG.write_text(json.dumps({**catalog, "pictures": [DRAW, PAIR, FILM, DISTILLED]}), encoding="utf-8")
    installer = hub.app.state.installer
    monkeypatch.setattr(installer, "machine", lambda: MACHINE)
    for name in ("PICTURE_COMPUTE_GIB", "PICTURE_STAGING_GIB", "SD_MARGIN_GIB", "TIGHT_GIB"):  # the stand: kilobytes
        monkeypatch.setattr(mi, name, 0.0)
    monkeypatch.setattr(installer, "space", lambda: {"vram_gib": 1.0, "ram_gib": 2.0})

    film = hub.get("/v1/install/pictures/repo/someone/Film-Two-GGUF")
    assert film.status_code == 200, film.text
    film = film.json()
    assert sorted(v["size"] for v in film["variants"]) == [40_000, 41_000, 44_000]  # both Q4_0, the encoder not
    assert [(f["id"], f["name"]) for f in film["families"]] == [("film-dev", "Film dev"),
                                                                 ("film-distilled", "Film distilled")]  # fmt: skip
    assert sorted((v["family"], v["quant"], v["size"]) for v in film["variants"]) == [
        ("film-dev", "Q4_0", 40_000), ("film-dev", "UD-Q4_0", 44_000),
        ("film-distilled", "Q4_0", 41_000)]  # no encoder among them  # fmt: skip

    pair = hub.get("/v1/install/pictures/repo/someone/Pair-More-GGUF").json()
    assert (pair["family"], [v["quant"] for v in pair["variants"]]) == ("pair", ["Q4_0", "Q8_0"])  # Q2_K: half
    assert pair["variants"][0]["size"] == 50_000 and [(f["role"], f["path"]) for f in pair["variants"][0]["files"]] == [
        ("diffusion-model", "pair_low_noise_Q4_0.gguf"),
        ("high-noise-diffusion-model", "pair_high_noise_Q4_0.gguf")]  # fmt: skip
    assert pair["modes"] == ["picture", "frames"] and pair["variants"][0]["modes"] == ["picture", "frames"]  # 48.7д
    assert film["modes"] == ["text"]  # a family that says none: by words (as an install before 48.5)

    job = hub.post("/v1/install/pictures", json={"id": "pair", "repo": "someone/Pair-More-GGUF", "quant": "Q4_0"})
    assert job.status_code == 200, job.text
    done = wait_for(hub, job.json()["job"]["id"], "done", "failed")
    assert done["status"] == "done", done["error"]
    folder = Path(done["folder"])
    view = lc.model_view(hub.config.read_text(encoding="utf-8"), done["model_id"])
    assert f'--diffusion-model "{(folder / "pair_low_noise_Q4_0.gguf").as_posix()}"' in view["command"]
    assert f'--high-noise-diffusion-model "{(folder / "pair_high_noise_Q4_0.gguf").as_posix()}"' in view["command"]
    assert "--high-noise-steps 2" in view["command"]
    trial = FakeLlamaSwap.video[-1]  # 48.3: the trial on the family's grid, at its frames a second
    assert (trial["width"], trial["height"], trial["fps"], trial["video_frames"]) == (480, 288, 16, 9)
    assert done["plan"]["clip"] == {"fps": 16, "grid": 32} and done["plan"]["modes"] == ["picture", "frames"]
    assert visual.png_size(base64.b64decode(trial["init_image"])) == (480, 288)  # 48.5: a first frame of its own
    job = hub.post("/v1/install/pictures", json={"id": "film-distilled", "repo": "someone/Film-Two-GGUF",
                                                 "quant": "Q4_0"}).json()["job"]  # fmt: skip
    assert [f["path"] for f in job["files"] if f["role"] == "diffusion-model"] == ["distilled/film-distilled-Q4_0.gguf"]
    assert wait_for(hub, job["id"], "done", "failed")["status"] == "done"
    wrong = hub.post("/v1/install/pictures", json={"id": "film-distilled", "repo": "someone/Film-Two-GGUF",
                                                   "quant": "UD-Q4_0"})  # fmt: skip
    assert wrong.status_code == 404  # the dev model's variant, not the distilled one's

    hub.delete(f"/v1/install/models/{done['model_id']}")
    assert not (folder / "pair_low_noise_Q4_0.gguf").exists() and not (folder / "pair_high_noise_Q4_0.gguf").exists()


def test_a_macs_found_picture_models_say_where_they_go_in_its_one_memory(hub, monkeypatch):
    """M3.1: on a Mac's chip a found model of a known family - its repository's variants and the search's estimate -
    goes in the one memory, in the chip's words, «есть ≈» its whole budget; a video family that does not film there
    (not the catalog's `mac`) - each variant refused in words, nothing to need or have."""
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    mi.CATALOG.write_text(json.dumps({**catalog, "pictures": [DRAW, FILM]}), encoding="utf-8")
    installer = hub.app.state.installer
    monkeypatch.setattr(installer, "machine", lambda: MAC_MACHINE)
    for name in ("PICTURE_COMPUTE_GIB", "PICTURE_STAGING_GIB", "SD_MARGIN_GIB", "TIGHT_GIB"):  # the stand: kilobytes
        monkeypatch.setattr(mi, name, 0.0)
    space = {**MAC_SPACE, "vram_gib": 1.0, "ram_gib": 0.0}
    monkeypatch.setattr(installer, "space", lambda: space)

    film = hub.get("/v1/install/pictures/repo/someone/Film-Two-GGUF").json()
    assert film["variants"] and all(
        (v["verdict"], v["words"], v["unified"]) == ("no", "на Mac — нет: из видео на графике чипа идёт только "
                                                     "Wan2.2-TI2V-5B", True) for v in film["variants"])  # fmt: skip
    draw = hub.get("/v1/install/pictures/repo/someone/Draw-More-GGUF").json()
    fitting = [v for v in draw["variants"] if v["verdict"] == "gpu"]
    assert fitting and all(v["words"] == "помещается — на графике чипа" and v["unified"] for v in fitting)
    assert all(v["room"] == int(1.0 * mi.GIB) and v["ram"] == 0 for v in fitting)  # all of it in the one memory

    made = "2026-11-15T00:00:00.000Z"
    extra = [{"id": "someone/Draw-More-GGUF", "downloads": 1, "likes": 0, "trendingScore": 0, "createdAt": made,
              "lastModified": made, "tags": ["gguf", "text-to-image", *BASES["someone/Draw-More-GGUF"]],
              "gguf": {"total": 100_000}}]  # fmt: skip
    SEARCH.extend(extra)
    try:
        fit = hub.get("/v1/install/search", params={"q": "draw-more"}).json()["models"][0]["fit"]
        assert (fit["verdict"], fit["words"], fit["unified"], fit["ram"]) == (
            "gpu", "помещается — на графике чипа", True, 0)  # fmt: skip
    finally:
        del SEARCH[-len(extra) :]


def test_a_variant_in_a_format_afos_engines_do_not_read_is_marked_and_not_installed(hub, monkeypatch):
    """Found at the audit of complaint 16 (2026-11-29, «Стабилизация» portion 7, step 3): 23.11 the user clicked
    «Установить» six times at a video model for AMD cards (Harsha001/LTX-2.5-22B-dev-uncensored-ROCmFPX, Q4_0_ROCMFP4:
    a patched sd.cpp's format, the patch in its repository) - refused only as closed to the token; with its terms
    accepted ~29 GB would have come that AFO's engine does not read: the format was taken from the file's name and
    nobody asked whether the engines know it. Now such a variant - a fork's for AMD cards, ik_llama.cpp's, one ggml
    dropped - says so, is not recommended and is refused before «closed»; the repository's other variants stay; the
    search says it of a repository made for AMD cards."""
    assert [hf.foreign(q) for q in ("Q4_0_ROCMFP4", "Q8_0_ROCMFPX", "IQ4_KS", "IQ2_KT", "UD-IQ3_K", "Q4_K_R4",
                                    "Q4_0_4_4", "Q4_0_8_8")] == ["amd", "amd", *["other"] * 6]  # fmt: skip
    readable = ("Q4_K_M", "UD-Q4_K_XL", "IQ4_XS", "IQ4_NL", "IQ2_XXS", "IQ3_M", "Q8_0", "Q6_K_L", "MXFP4_MOE",
                "NVFP4", "TQ1_0", "BF16")  # fmt: skip
    assert [hf.foreign(q) for q in readable] == [""] * len(readable)

    odd = hub.get("/v1/install/repo/someone/Odd-GGUF")  # a chat model's
    assert odd.status_code == 200, odd.text
    marked = {v["quant"]: (v["verdict"], v["recommended"]) for v in odd.json()["variants"]}
    assert marked == {"IQ4_KS": ("foreign", False), "Q4_0_4_4": ("foreign", False), "Q4_K_M": ("gpu", True)}
    assert all("движок AFO его не читает" in v["words"] for v in odd.json()["variants"] if v["verdict"] == "foreign")
    refused = hub.post("/v1/install", json={"repo": "someone/Odd-GGUF", "quant": "IQ4_KS", "projector": False})
    assert refused.status_code == 422 and "движок AFO его не читает" in refused.json()["detail"]

    monkeypatch.setenv(engines.GITHUB_ENV, f"http://127.0.0.1:{FakeHub.port}")  # a video model's, closed to the token
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    mi.CATALOG.write_text(json.dumps({**catalog, "pictures": [DRAW, FILM, DISTILLED]}), encoding="utf-8")
    installer = hub.app.state.installer
    monkeypatch.setattr(installer, "machine", lambda: MACHINE)
    for name in ("PICTURE_COMPUTE_GIB", "PICTURE_STAGING_GIB", "SD_MARGIN_GIB", "TIGHT_GIB"):  # the stand: kilobytes
        monkeypatch.setattr(mi, name, 0.0)
    monkeypatch.setattr(installer, "space", lambda: {"vram_gib": 1.0, "ram_gib": 2.0})
    film = hub.get("/v1/install/pictures/repo/someone/Film-ROCmFPX-GGUF")
    assert film.status_code == 200, film.text
    marked = {v["quant"]: v["verdict"] for v in film.json()["variants"]}
    assert marked == {"Q4_0_ROCMFP4": "foreign", "Q4_0": "gpu"} and film.json()["recommended"] == "Q4_0"
    words = next(v["words"] for v in film.json()["variants"] if v["quant"] == "Q4_0_ROCMFP4")
    assert words.startswith("не для этой видеокарты") and "AMD" in words
    refused = hub.post("/v1/install/pictures", json={"id": "film-dev", "repo": "someone/Film-ROCmFPX-GGUF",
                                                     "quant": "Q4_0_ROCMFP4"})  # fmt: skip
    assert refused.status_code == 422 and "не для этой видеокарты" in refused.json()["detail"]  # not «ключ не пускает»
    assert hub.get("/v1/install/jobs").json()["jobs"] == []  # nothing started

    tags = ["gguf", "text-to-video", "amd", "rocm", "rocmfp4", "base_model:quantized:test/Film"]
    rocm = {**SEARCH[0], "id": "someone/Film-ROCmFPX-GGUF", "tags": tags}
    monkeypatch.setitem(globals(), "SEARCH", [*SEARCH, rocm])  # what the stand-in Hugging Face finds
    found = hub.get("/v1/install/search", params={"q": "film"}).json()["models"]
    assert [(m["repo"], m["foreign"]) for m in found] == [("someone/Film-ROCmFPX-GGUF", "amd")]
    assert [m["foreign"] for m in hub.get("/v1/install/search", params={"q": "tiny"}).json()["models"]] == ["", ""]


def test_a_variant_whose_weights_the_engine_does_not_read_is_refused_before_its_download(hub, tmp_path):
    """«Стабилизация» portion 9, step 4 (DirectorIssues, problem 52; recommendation Ш2): a format was told from the
    file's name alone - one named as usual, its weights of a type AFO's llama.cpp does not read (a fork's, one ggml
    no longer reads from a file), was downloaded whole and failed only at the trial. Now the first file's table of
    tensors is read over the network before the download: such a variant is refused with words, nothing comes; a
    type past the checked build is let through when the engine is a newer build, which may read it."""

    def engine(tag):  # the llama-server the config runs, in a build's folder as AFO puts it
        server = tmp_path / "engines" / f"{tag}-cuda-13" / "llama-server.exe"
        server.parent.mkdir(parents=True, exist_ok=True)
        server.write_bytes(b"MZ")
        (server.parent / "ggml-cuda.dll").write_bytes(b"MZ")
        config = Path(os.environ[lc.CONFIG_ENV])
        text = config.read_text(encoding="utf-8")
        config.write_text(re.sub(r"llama_server: .*", f"llama_server: '\"{server.as_posix()}\"'", text, count=1),
                          encoding="utf-8")  # fmt: skip

    def install(quant):
        return hub.post("/v1/install", json={"repo": "someone/Strange-GGUF", "quant": quant, "projector": False,
                                             "folder": str(tmp_path / "models")})  # fmt: skip

    engine("b11899")
    for quant, words in (("Q4_K_M", "которого движок AFO не знает"), ("Q4_0", "движок больше не читает")):
        refused = install(quant)
        assert refused.status_code == 422 and words in refused.json()["detail"], refused.text
    assert hub.get("/v1/install/jobs").json()["jobs"] == []  # nothing started
    assert not (tmp_path / "models").exists()  # nothing came
    engine("b12445")  # a newer build may know a later type; none reads one ggml dropped
    assert "больше не читает" in install("Q4_0").json()["detail"]
    later = install("Q4_K_M")
    assert later.status_code == 200, later.text
    hub.post(f"/v1/install/jobs/{later.json()['job']['id']}/cancel")
    assert wait_for(hub, later.json()["job"]["id"], "cancelled")["status"] == "cancelled"
    engine("b11899")
    usual = install("Q8_0")  # its weights of types the checked build reads
    assert usual.status_code == 200, usual.text
    hub.post(f"/v1/install/jobs/{usual.json()['job']['id']}/cancel")
    assert wait_for(hub, usual.json()["job"]["id"], "cancelled")["status"] == "cancelled"


def test_a_closed_chat_model_is_said_before_its_install_and_asked_again_when_checked(hub, monkeypatch):
    """«Стабилизация» portion 7, step 4 (found at the audit of complaint 16): a chat model's repository closed to the
    key was said only by the install's refusal - six clicks, six refusals (23.11); and a «closed» is believed a
    minute (CLOSED_TTL_S), so a look right after the terms were accepted said the same. Now a chat model's repository
    says it is closed before «Установить», as a picture model's part does, and `fresh` («Проверить снова») asks Hugging
    Face again - for a picture model's part too."""
    repo = "someone/Gated-Chat-GGUF"
    monkeypatch.setattr(hub.app.state.installer, "token", lambda: "hf_someone")  # its account has not accepted them
    shown = hub.get(f"/v1/install/repo/{repo}")
    assert shown.status_code == 200, shown.text
    assert shown.json()["closed"] == [repo] and f"huggingface.co/{repo}" in shown.json()["closed_words"]
    assert hub.get("/v1/install/repo/test/Tiny-GGUF").json()["closed"] == []  # not gated: nothing asked

    monkeypatch.setitem(globals(), "ACCEPTED", {repo})  # the terms accepted on the site, the same key
    assert hub.get(f"/v1/install/repo/{repo}").json()["closed"] == [repo]  # believed a minute
    again = hub.get(f"/v1/install/repo/{repo}", params={"fresh": "true"}).json()
    assert again["closed"] == [] and again["closed_words"] == ""
    job = hub.post("/v1/install", json={"repo": repo, "quant": "Q4_K_M", "projector": False}).json()["job"]
    assert wait_for(hub, job["id"], "done", "failed")["status"] == "done"

    monkeypatch.setenv(engines.GITHUB_ENV, f"http://127.0.0.1:{FakeHub.port}")  # a picture model's part, the same way
    closed = "someone/Closed-Words-GGUF"
    encoder = {"role": "llm", "repo": closed, "path": "closed-words-Q4_K_M.gguf"}  # LTX-2.5's, as it lies
    family = {**DISTILLED, "files": [DISTILLED["files"][0], encoder, DISTILLED["files"][2]]}
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    mi.CATALOG.write_text(json.dumps({**catalog, "pictures": [family]}), encoding="utf-8")
    monkeypatch.setattr(hub.app.state.installer, "machine", lambda: MACHINE)
    found = "someone/Film-Two-GGUF"
    assert hub.get(f"/v1/install/pictures/repo/{found}").json()["closed"] == [closed]
    monkeypatch.setitem(globals(), "ACCEPTED", {repo, closed})
    assert hub.get(f"/v1/install/pictures/repo/{found}").json()["closed"] == [closed]  # believed a minute
    assert hub.get(f"/v1/install/pictures/repo/{found}", params={"fresh": "true"}).json()["closed"] == []


def test_two_halves_of_one_name_in_two_folders_are_two_files(hub, monkeypatch):
    """Stage 48's review, finding 1: a found pair whose halves have one name, each in its folder
    (`HighNoise/same-Q4_0.gguf`, `LowNoise/same-Q4_0.gguf`), lay in one file - by its name in the repository's one
    folder; the second of the same size counted as come without its sha256, both flags named one file. Each now lies by
    its path in the repository, inside the install's folder; removed - both go, and their folders."""
    monkeypatch.setenv(engines.GITHUB_ENV, f"http://127.0.0.1:{FakeHub.port}")
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    mi.CATALOG.write_text(json.dumps({**catalog, "pictures": [DRAW, PAIR]}), encoding="utf-8")
    installer = hub.app.state.installer
    monkeypatch.setattr(installer, "machine", lambda: MACHINE)
    for name in ("PICTURE_COMPUTE_GIB", "PICTURE_STAGING_GIB", "SD_MARGIN_GIB", "TIGHT_GIB"):  # the stand: kilobytes
        monkeypatch.setattr(mi, name, 0.0)
    monkeypatch.setattr(installer, "space", lambda: {"vram_gib": 1.0, "ram_gib": 2.0})

    job = hub.post("/v1/install/pictures", json={"id": "pair", "repo": "someone/Same-Name-GGUF", "quant": "Q4_0"})
    assert job.status_code == 200, job.text
    done = wait_for(hub, job.json()["job"]["id"], "done", "failed")
    assert done["status"] == "done", done["error"]
    command = lc.model_view(hub.config.read_text(encoding="utf-8"), done["model_id"])["command"]
    low = Path(re.search(r'--diffusion-model "([^"]+)"', command).group(1))
    high = Path(re.search(r'--high-noise-diffusion-model "([^"]+)"', command).group(1))
    assert low != high  # two halves, two files
    files = PICTURES["someone/Same-Name-GGUF"]
    assert low.read_bytes() == files["LowNoise/same-Q4_0.gguf"]
    assert high.read_bytes() == files["HighNoise/same-Q4_0.gguf"]
    folder = Path(done["folder"])
    assert (low.parent.name, high.parent.name) == ("LowNoise", "HighNoise") and folder in low.parents

    hub.delete(f"/v1/install/models/{done['model_id']}")
    assert not low.exists() and not high.exists() and not low.parent.exists() and not high.parent.exists()


def test_a_file_whose_name_would_leave_the_models_folder_is_not_offered_and_not_installed(hub, monkeypatch):
    """The audit of internal errors, part 2, step 2.6 (ВО28): a file's name from a repository's list was joined to the
    model's folder as it came - `..\\..\\x.gguf` was written two folders up, a full path with its drive (`C:\\x.gguf`)
    wherever it said, and the config named the file there. Now a name passes one check before anything is asked for or
    queued (hf.safe_path: no backslash, no colon, no `..`, no name Windows keeps for itself, no dot or space at a
    name's end, nothing a line cannot show): such a file is not among the variants, an install of it is refused in
    words (422) and nothing is written - not the model's folder either; an ordinary name, and one in a folder of the
    repository, install as before."""
    home, elsewhere = hub.tmp / "localchat-model", hub.tmp / "elsewhere"
    repo, folder = "someone/Odd-Names-GGUF", hub.tmp / "localchat-model" / "someone" / "Odd-Names-GGUF"
    crafted = {"Q5_K_M": "..\\..\\evil-Q5_K_M.gguf",  # two folders up
               # a full path with its drive, as `C:\x.gguf` - into the test's own folder: the code before wrote it
               "Q6_K": f"{elsewhere}\\evil-Q6_K.gguf",
               "Q3_K_M": "sub/../../evil-Q3_K_M.gguf", "NUL": "NUL.gguf", "Q4_0": "evil./evil-Q4_0.gguf"}  # fmt: skip
    files = {name: tiny_gguf(60_000 + 1_000 * n) for n, name in enumerate(crafted.values())}
    files |= {"C:\\evil-Q4_1.gguf": tiny_gguf(58_000),  # listed only: no install of it is asked for here
              "model.gguf.": tiny_gguf(59_000), "fine-Q4_K_M.gguf": tiny_gguf(70_000),
              "deep/fine-Q8_0.gguf": tiny_gguf(90_000)}  # fmt: skip
    monkeypatch.setitem(REPOS, repo, files)

    def written() -> list[Path]:
        return sorted(p for root in (home, elsewhere) for p in root.rglob("*") if p.is_file())

    problems = []
    for quant, name in crafted.items():
        answer = hub.post("/v1/install", json={"repo": repo, "quant": quant, "projector": False})
        if answer.status_code == 200:  # the code before went on: what it writes is waited for
            wait_for(hub, answer.json()["job"]["id"], "done", "failed")
        words = str(answer.json().get("detail", ""))
        if answer.status_code != 422 or "с таким именем AFO не скачивает" not in words or written():
            problems.append((name, answer.status_code, [str(p.relative_to(hub.tmp)) for p in written()]))
    assert not problems, problems
    assert hub.get("/v1/install/jobs").json()["jobs"] == [] and not home.exists()  # nothing queued, nothing made

    shown = hub.get(f"/v1/install/repo/{repo}").json()
    assert [v["quant"] for v in shown["variants"]] == ["Q4_K_M", "Q8_0"]  # the others are not offered
    assert sorted(u["file"] for u in shown["unsafe"]) == sorted([*crafted.values(), "C:\\evil-Q4_1.gguf"])
    # what Hugging Face said, kept from before the names were looked at, offers such a file: not believed, asked again
    kept, installer = data_paths().hf_answers, hub.app.state.installer
    before = json.loads(kept.read_text(encoding="utf-8"))
    answer = before["repos"][repo]["found"]
    del answer["unsafe"]
    answer["variants"].insert(0, {"quant": "Q5_K_M", "size": 60_000, "bits": None, "files": [
        {"path": crafted["Q5_K_M"], "size": 60_000, "sha256": None}]})  # fmt: skip
    kept.write_text(json.dumps(before), encoding="utf-8")
    installer._repos.clear()
    installer._load_answers()
    assert repo not in installer._repos
    assert [v["quant"] for v in hub.get(f"/v1/install/repo/{repo}").json()["variants"]] == ["Q4_K_M", "Q8_0"]

    installed = []
    for quant, name in (("Q4_K_M", "fine-Q4_K_M.gguf"), ("Q8_0", "deep/fine-Q8_0.gguf")):
        job = hub.post("/v1/install", json={"repo": repo, "quant": quant, "projector": False})
        assert job.status_code == 200, job.text
        done = wait_for(hub, job.json()["job"]["id"], "done", "failed")
        assert done["status"] == "done", done["error"]
        assert (folder / PurePosixPath(name).name).read_bytes() == files[name]
        installed.append(done["model_id"])
    assert written() == [folder / "fine-Q4_K_M.gguf", folder / "fine-Q8_0.gguf"]

    # an install kept from before the check, its row naming such a file: the list has it, «Продолжить» ends in words
    # with nothing written, the other installs are removed as ever, and it goes off the list
    old = {"path": crafted["Q5_K_M"], "size": 60_000, "sha256": None, "role": "model", "done": False}
    hub.app.state.db.call(lambda c: c.execute(
        "INSERT INTO model_installs (id, repo, revision, quant, files, folder, model_id, name, purposes, license, "
        "status, total_bytes) VALUES ('old', ?, 'def456', 'Q5_K_M', ?, ?, 'old-q5', 'Old', '[\"chat\"]', '', "
        "'paused', 60000)", (repo, json.dumps([old]), str(folder))))  # fmt: skip
    assert "old" in {j["id"] for j in hub.get("/v1/install/jobs").json()["jobs"]}
    assert hub.post("/v1/install/jobs/old/resume").status_code == 200
    failed = wait_for(hub, "old", "failed", "done")
    assert failed["status"] == "failed" and "с таким именем AFO не скачивает" in failed["error"], failed["error"]
    assert written() == [folder / "fine-Q4_K_M.gguf", folder / "fine-Q8_0.gguf"]
    for model_id in installed:
        assert hub.delete(f"/v1/install/models/{model_id}").json()["job"]["status"] == "removed"
    assert hub.delete("/v1/install/jobs/old").status_code == 200
    assert written() == [] and "old" not in {j["id"] for j in hub.get("/v1/install/jobs").json()["jobs"]}

    refused = ("..\\..\\x.gguf", "C:\\x.gguf", "C:x.gguf", "sub/../../x.gguf", "../x.gguf", "/x.gguf", "sub//x.gguf",
               "./x.gguf", "sub/", "NUL.gguf", "nul", "sub/Com1.tar.gz", "aux .gguf", "LPT9", "model.gguf.",
               "model.gguf ", "sub./x.gguf", "x\n.gguf", "x\x7f.gguf", "x.gguf:stream", 'x".gguf', "x?.gguf", "", None,
               5)  # fmt: skip
    taken = ("x.gguf", "sub/x.gguf", "HighNoise/Model Q4_K_M (v2).gguf", "..x.gguf", "x..gguf", "sub.d/x.gguf",
             "console.gguf", "com10.gguf", "nul-Q4_0.gguf", "модель.gguf")  # fmt: skip
    assert [name for name in refused if hf.safe_path(name)] == []
    assert [name for name in taken if not hf.safe_path(name)] == []
    listed = [{"path": path, "size": n + 1, "sha256": None} for n, path in enumerate((
        "x-Q4_K_M.gguf", "sub/x-Q8_0.gguf", "..\\..\\x-Q5_K_M.gguf", "C:\\x-Q6_K.gguf", "sub/../../x-Q3_K_M.gguf",
        "NUL.gguf", "model.gguf.", "mmproj-x-F16.gguf", "sub/../mmproj-x-Q8_0.gguf"))]  # fmt: skip
    found, projectors = hf.variants(listed)
    assert [v["files"][0]["path"] for v in found] == ["x-Q4_K_M.gguf", "sub/x-Q8_0.gguf"]
    assert [p["file"] for p in projectors] == ["mmproj-x-F16.gguf"]


def test_a_found_picture_models_file_stays_inside_its_installs_folder(hub, monkeypatch):
    """ВО28, a found model that draws: its files lie by their paths in the repository (`tree`), and a path that did not
    pass that look fell back to the bare name - `..\\..\\x.gguf` again two folders up. Now such a file is not among the
    variants and its install is refused in words (422); a file in a folder of the repository lies in that folder as
    before. The second line: a folder inside the install's that is a link to another place (a junction) - where the
    file would really lie is looked at on the disk before a byte comes: «не вышло» in words, nothing written through
    the link, and taking the install off the list deletes nothing there."""
    monkeypatch.setenv(engines.GITHUB_ENV, f"http://127.0.0.1:{FakeHub.port}")
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    mi.CATALOG.write_text(json.dumps({**catalog, "pictures": [DRAW]}), encoding="utf-8")
    monkeypatch.setattr(hub.app.state.installer, "machine", lambda: MACHINE)
    # two repositories: a variant's `quant` names its model too when a repository holds several (48.2), and a file's
    # folder makes it another model - the second's two variants are called alike before the fix and after
    odd, deep = "someone/Draw-Odd-GGUF", "someone/Draw-Deep-GGUF"
    crafted = "..\\..\\evil-draw-Q4_0.gguf"
    files = {crafted: b"d" * 40_000, "plain/draw-odd-Q5_0.gguf": b"d" * 50_000,
             "deep/draw-deep-Q2_K.gguf": b"d" * 20_000, "linked/draw-deep-Q8_0.gguf": b"d" * 80_000}  # fmt: skip
    monkeypatch.setitem(REPOS, odd, {name: files[name] for name in (crafted, "plain/draw-odd-Q5_0.gguf")})
    monkeypatch.setitem(REPOS, deep, {name: data for name, data in files.items() if "draw-deep" in name})
    for repo in (odd, deep):
        monkeypatch.setitem(BASES, repo, ["base_model:quantized:test/Draw"])
    pictures, elsewhere = hub.tmp / "localchat-model" / "pictures", hub.tmp / "elsewhere"
    folder = pictures / "someone" / "Draw-Deep-GGUF"

    def install(repo: str, quant: str):
        answer = hub.post("/v1/install/pictures", json={"id": "draw", "repo": repo, "quant": quant})
        ended = wait_for(hub, answer.json()["job"]["id"], "done", "failed") if answer.status_code == 200 else None
        return answer, ended

    problems = []
    answer, ended = install(odd, "\\..\\evil-draw Q4_0")  # as the code before offered it (hf.model_of)
    strays = [str(p.relative_to(hub.tmp)) for p in hub.tmp.rglob("evil-draw*")]
    if answer.status_code != 422 or "с таким именем AFO не скачивает" not in str(answer.json().get("detail")) or strays:
        problems.append((crafted, answer.status_code, ended and ended["status"], strays))
    assert problems or not pictures.exists()  # refused: nothing made

    answer, ended = install(deep, "draw-deep Q2_K")  # a folder of the repository: as before
    assert answer.status_code == 200 and ended["status"] == "done", (answer.text, ended and ended["error"])
    assert (folder / "deep" / "draw-deep-Q2_K.gguf").read_bytes() == files["deep/draw-deep-Q2_K.gguf"]

    elsewhere.mkdir()
    link = folder / "linked"
    folder_link(elsewhere, link)  # a folder of the install's that leads to another place
    try:
        answer, ended = install(deep, "draw-deep Q8_0")
        assert answer.status_code == 200, answer.text  # its name is an ordinary one: the disk says where it leads
        through = [p.name for p in elsewhere.iterdir()]
        if ended["status"] != "failed" or "за пределы папки" not in ended["error"] or through:
            problems.append(("linked/draw-deep-Q8_0.gguf", ended["status"], ended["error"], through))
        assert not problems, problems

        shown = hub.get(f"/v1/install/pictures/repo/{odd}").json()
        assert [v["quant"] for v in shown["variants"]] == ["Q5_0"]  # the crafted one is not offered
        mine = elsewhere / "draw-deep-Q8_0.gguf"
        mine.write_bytes(b"the person's own")
        assert hub.delete(f"/v1/install/jobs/{ended['id']}").status_code == 200
        assert mine.read_bytes() == b"the person's own"  # nothing is deleted through the link either
    finally:
        remove_folder_link(link)  # the link alone


def test_two_files_of_an_install_that_are_one_file_on_this_computer_are_refused(hub, monkeypatch):
    """ВО28, beside the names themselves: Windows tells no capital letter from a small one in a file's name. A set's
    two parts of one repository named alike but for that (`enc/Part.safetensors`, `vae/part.safetensors`) lay in one
    file of the family's shared folder - the second, of the same size, counted as come without its sha256, and two
    flags named one file; and a part named as another's file on its way (`words.bin.part` beside `words.bin`) was
    thrown away by that one's download. An install whose files would be one file here is refused in words before
    anything is queued."""
    monkeypatch.setenv(engines.GITHUB_ENV, f"http://127.0.0.1:{FakeHub.port}")
    monkeypatch.setattr(hub.app.state.installer, "machine", lambda: MACHINE)
    monkeypatch.setitem(REPOS, "test/Twins", {"enc/Part.safetensors": b"E" * 30_000,
                                              "vae/part.safetensors": b"V" * 30_000,
                                              "words.bin.part": b"E" * 30_000, "words.bin": b"V" * 20_000})  # fmt: skip
    sets = [{**DRAW, "id": name, "name": name, "files": [DRAW["files"][0], {"role": "llm", "repo": "test/Twins",
                                                                             "path": llm},
                                                         {"role": "vae", "repo": "test/Twins", "path": vae}]}
            for name, llm, vae in (("case", "enc/Part.safetensors", "vae/part.safetensors"),
                                   ("part", "words.bin.part", "words.bin"))]  # fmt: skip
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    mi.CATALOG.write_text(json.dumps({**catalog, "pictures": sets}), encoding="utf-8")
    problems = []
    for each in sets:
        answer = hub.post("/v1/install/pictures", json={"id": each["id"]})
        ended = wait_for(hub, answer.json()["job"]["id"], "done", "failed") if answer.status_code == 200 else None
        if answer.status_code != 422 or "один и тот же файл" not in str(answer.json().get("detail")):
            shared = hub.tmp / "localchat-model" / "pictures" / "_shared" / "test" / "Twins"
            problems.append((each["id"], answer.status_code, ended and ended["status"],
                             sorted(p.name for p in shared.glob("*"))))  # fmt: skip
    assert not problems, problems
    assert hub.get("/v1/install/jobs").json()["jobs"] == []  # nothing queued
    assert not (hub.tmp / "localchat-model").exists()  # nothing made


def test_a_video_whose_half_was_deleted_by_hand_fails_in_words(hub, monkeypatch):
    """Stage 48's review, finding 8: a pair's HighNoise file deleted by hand - sd.cpp only warns that it did not load
    (diffusion_engine.cpp 698-702), the low half films alone, and the video came out «готово». Before vid_gen the
    files the install names are looked at: one not there whole - «не вышло», in words, and nothing goes to the
    engine."""
    monkeypatch.setenv(engines.GITHUB_ENV, f"http://127.0.0.1:{FakeHub.port}")
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    mi.CATALOG.write_text(json.dumps({**catalog, "pictures": [DRAW, PAIR]}), encoding="utf-8")
    installer = hub.app.state.installer
    monkeypatch.setattr(installer, "machine", lambda: MACHINE)
    for name in ("PICTURE_COMPUTE_GIB", "PICTURE_STAGING_GIB", "SD_MARGIN_GIB", "TIGHT_GIB"):  # the stand: kilobytes
        monkeypatch.setattr(mi, name, 0.0)
    monkeypatch.setattr(installer, "space", lambda: {"vram_gib": 1.0, "ram_gib": 2.0})
    job = hub.post("/v1/install/pictures", json={"id": "pair", "repo": "someone/Pair-More-GGUF", "quant": "Q4_0"})
    done = wait_for(hub, job.json()["job"]["id"], "done", "failed")
    assert done["status"] == "done", done["error"]
    command = lc.model_view(hub.config.read_text(encoding="utf-8"), done["model_id"])["command"]
    high = Path(re.search(r'--high-noise-diffusion-model "([^"]+)"', command).group(1))
    high.unlink()
    asked = len(FakeLlamaSwap.video)

    frame = base64.b64encode(visual.trial_frame(480, 288)).decode()
    video = hub.post("/v1/visual/videos", json={"prompt": "a fox", "model": done["model_id"], "from_png": frame})
    assert video.status_code == 200, video.text
    deadline = time.monotonic() + 20.0
    while (found := hub.get(f"/v1/visual/jobs/{video.json()['job']['id']}").json()["job"])["status"] in (
            "queued", "running") and time.monotonic() < deadline:  # fmt: skip
        time.sleep(0.05)
    assert found["status"] == "failed", "a video without its high half came out"
    assert high.name in found["error"] and "удалите модель" in found["error"]
    assert len(FakeLlamaSwap.video) == asked  # nothing went to the engine


def test_a_found_video_model_judged_by_its_sizes(hub, monkeypatch):
    """48.4: a found video model is judged by its sizes as sd.cpp's auto-fit places it, not by the thresholds TI2V-5B's
    Turbo set was measured for (`pictures_for`: «only in the cloud» on a small card). A pair's halves: auto-fit plans
    the low half alone (`model.diffusion_model.`; the high one, `model.high_noise_diffusion_model.`, is the same
    module's - one on the card while it computes): the larger half on the card, the other waits in RAM with the
    parts."""
    monkeypatch.setenv(engines.GITHUB_ENV, f"http://127.0.0.1:{FakeHub.port}")
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    mi.CATALOG.write_text(json.dumps({**catalog, "pictures": [DRAW, PAIR]}), encoding="utf-8")
    installer = hub.app.state.installer
    monkeypatch.setattr(installer, "machine", lambda: {**MACHINE, "video": "cloud"})  # TI2V-5B's thresholds say no
    for name in ("PICTURE_COMPUTE_GIB", "PICTURE_STAGING_GIB", "SD_MARGIN_GIB", "TIGHT_GIB"):  # the stand: kilobytes
        monkeypatch.setattr(mi, name, 0.0)
    monkeypatch.setattr(installer, "space", lambda: {"vram_gib": 70_000 / mi.GIB, "ram_gib": 300_000 / mi.GIB})

    pair = hub.get("/v1/install/pictures/repo/someone/Pair-More-GGUF").json()
    assert [(v["quant"], v["verdict"]) for v in pair["variants"]] == [("Q4_0", "gpu"), ("Q8_0", "gpu")]  # a half: 50 K
    job = hub.post("/v1/install/pictures", json={"id": "pair", "repo": "someone/Pair-More-GGUF", "quant": "Q4_0"})
    assert job.status_code == 200, job.text  # its sizes fit, whatever TI2V-5B's thresholds say
    assert wait_for(hub, job.json()["job"]["id"], "done", "failed")["status"] == "done"

    monkeypatch.setattr(installer, "space", lambda: {"vram_gib": 0.0, "ram_gib": 130_000 / mi.GIB})
    assert [v["verdict"] for v in hub.get("/v1/install/pictures/repo/someone/Pair-More-GGUF").json()["variants"]] == [
        "cpu", "no"]  # with the encoder and VAE: Q4_0 120 K, Q8_0 170 K - more than the RAM  # fmt: skip
    refused = hub.post("/v1/install/pictures", json={"id": "pair", "repo": "someone/Pair-More-GGUF", "quant": "Q8_0"})
    assert refused.status_code == 409 and "не хватит памяти компьютера" in refused.json()["detail"]


def test_a_found_picture_model_is_known_by_its_family(hub):
    """47.2: a model that draws is one of AFO's picture sets by the base model its files are made of - Hugging Face's
    `base_model:quantized:` and `base_model:finetune:` tags - not only by the set's own repository: unsloth's
    Z-Image-Turbo is the set's model as leejet's is. A LoRA (`adapter:`) or a merge is not the model; the plain
    Wan2.2-TI2V-5B is not the Turbo set (the Turbo's steps are not its). `picture` stays the set's own repository (the
    window leads to its card), `family` is new."""

    def found(repo: str, tags: list[str]) -> dict:
        made = "2026-11-15T00:00:00.000Z"
        return {"id": repo, "downloads": 1, "likes": 0, "trendingScore": 0, "createdAt": made, "lastModified": made,
                "tags": ["gguf", *tags], "gguf": {}}  # fmt: skip

    z = "Tongyi-MAI/Z-Image-Turbo"
    extra = [
        found("leejet/Z-Image-Turbo-GGUF", ["text-to-image", f"base_model:{z}", f"base_model:quantized:{z}"]),
        found("unsloth/Z-Image-Turbo-GGUF", ["text-to-image", f"base_model:{z}", f"base_model:quantized:{z}"]),
        found("someone/Z-Image-Turbo-Realism-GGUF", ["text-to-image", f"base_model:finetune:{z.lower()}"]),
        found("someone/Z-Image-Turbo-Lora", ["text-to-image", f"base_model:{z}", f"base_model:adapter:{z}"]),
        found("someone/Z-Image-Turbo-Merge-GGUF", ["text-to-image", f"base_model:merge:{z}"]),
        found("QuantStack/Wan2.2-TI2V-5B-GGUF", ["text-to-video", "base_model:quantized:Wan-AI/Wan2.2-TI2V-5B"]),
        found("someone/Wan2.2-TI2V-5B-Turbo-Q8-GGUF",
              ["text-to-video", "base_model:quantized:quanhaol/Wan2.2-TI2V-5B-Turbo"]),
        found("unsloth/Qwen3-4B-GGUF", ["conversational", "base_model:quantized:Qwen/Qwen3-4B"]),
    ]  # fmt: skip
    leejet, unsloth, realism, lora, merge, plain, turbo, chat = (m["id"] for m in extra)
    shipped = json.loads(Path(mi.__file__).with_name("model_catalog.json").read_text(encoding="utf-8"))["pictures"]
    kept = json.loads(mi.CATALOG.read_text(encoding="utf-8"))  # the test's catalog, with AFO's own picture sets
    mi.CATALOG.write_text(json.dumps({**kept, "pictures": shipped}), encoding="utf-8")
    SEARCH.extend(extra)
    try:
        listed = {m["repo"]: m for m in hub.get("/v1/install/search", params={"q": "z-image"}).json()["models"]}
        assert {r: (m.get("picture"), m.get("family"), m["drawn"]) for r, m in listed.items()} == {
            leejet: ("z-image-turbo", "z-image-turbo", True),  # the set's own repository, as before
            unsloth: ("", "z-image-turbo", True),  # the same model quantized by another: AFO knows its other parts
            realism: ("", "z-image-turbo", True),  # trained further: the same parts; its tag in lower case
            lora: ("", "", False), merge: ("", "", False)}  # fmt: skip
        assert listed[unsloth]["bases"] == [z] and listed[lora]["bases"] == [] and listed[merge]["bases"] == []
        filmed = hub.get("/v1/install/search", params={"task": "video"}).json()["models"]
        assert {m["repo"]: m["family"] for m in filmed if m["repo"] in (plain, turbo)} == {
            plain: "wan2.2-ti2v-5b", turbo: "wan2.2-ti2v-5b-turbo"}  # fmt: skip  # not the Turbo's: its own (48.6)
        said = hub.get("/v1/install/search", params={"q": "qwen3"}).json()["models"]
        assert [(m["repo"], m["family"], m["drawn"], m["bases"]) for m in said] == [
            (chat, "", False, ["Qwen/Qwen3-4B"])]  # fmt: skip
    finally:
        del SEARCH[-len(extra) :]


def test_a_found_picture_model_says_what_it_needs_here(hub, monkeypatch):
    """47.7а: beside a found model of a known family the search says what it would take here - the model, as it is
    usually taken (FIT_QUANT, by its parameter count), with the family's encoder and VAE, judged as sd.cpp places them
    (47.4) - as it does for a chat model (41.1); a family whose parts Hugging Face did not list - no estimate."""
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    mi.CATALOG.write_text(json.dumps({**catalog, "pictures": [DRAW]}), encoding="utf-8")
    made = "2026-11-15T00:00:00.000Z"
    extra = [{"id": "someone/Draw-More-GGUF", "downloads": 1, "likes": 0, "trendingScore": 0, "createdAt": made,
              "lastModified": made, "tags": ["gguf", "text-to-image", *BASES["someone/Draw-More-GGUF"]],
              "gguf": {"total": 100_000}}]  # fmt: skip
    installer = hub.app.state.installer
    for name in ("PICTURE_COMPUTE_GIB", "PICTURE_STAGING_GIB", "SD_MARGIN_GIB", "TIGHT_GIB"):  # the stand: kilobytes
        monkeypatch.setattr(mi, name, 0.0, raising=False)
    SEARCH.extend(extra)
    try:
        # where it goes (the fix after 0.1.15): all on the card; the model in the computer's memory, the card computing
        for vram, verdict, card in ((200_000, "gpu", 151_250), (50_000, "split", 0)):
            monkeypatch.setattr(installer, "space", lambda v=vram: {"vram_gib": v / mi.GIB, "ram_gib": 1.0})
            row = hub.get("/v1/install/search", params={"q": "draw-more"}).json()["models"][0]
            assert (row["family"], row["drawn"]) == ("draw", True)
            fit = row["fit"] or {}
            assert (fit.get("quant"), fit.get("verdict"), fit.get("parts")) == ("Q4_K_M", verdict, 90_000), row
            assert fit["words"] == mi.tr(mi.PICTURE_VERDICTS[verdict])
            assert fit["gb"] == round((61_250 + 90_000) / 1e9, 1)
            assert (fit["card"], fit["ram"], fit["download"]) == (card, 151_250 - card, 151_250)
            assert not fit["checked"]  # the test's family was run nowhere
    finally:
        del SEARCH[-len(extra) :]


def test_a_variants_quality_in_words():
    """41.3: how much of the model a variant kept, in words instead of «bits per weight»: from about Q8_0 the same as
    the original, from about Q4_K_M (GOOD_BITS) nearly, down to MIN_BITS a little worse, below it - noticeably."""
    said = [mi.quality_of(bits) for bits in (16.0, 8.5, 7.5, 6.6, 4.5, 4.4, 3.5, 3.4, 2.9, None)]
    assert said == ["same", "same", "same", "near", "near", "less", "less", "worse", "worse", ""]


def vocabulary(tokens, kind="gpt2", eos=1):
    """A model's tokenizer as common.gguf.tokenizer_info reads it."""
    return {"model": kind, "pre": "", "tokens": tokens, "bos": None, "eos": eos, "add_bos": None, "add_eos": None}


def test_a_draft_model_is_paired_by_its_tokenizer(hub, tmp_path):
    """42.3: a draft model guesses the tokens the model then checks, so llama.cpp takes a pair only when their
    vocabularies are one (common_speculative_are_compatible: the same kind, bos and eos, at most 128 tokens more or
    less, each token from the fifth on the same). The hub reads the model's tokenizer from its file and a draft's from
    the first bytes of its file on Hugging Face - before anything is downloaded. The catalog names the drafts to try
    for a family; one is worth it only for a model at least DRAFT_RATIO times its size."""
    one = vocabulary(WORDS)
    assert gguf.same_vocabulary(one, vocabulary(list(WORDS)))
    assert gguf.same_vocabulary(one, vocabulary(["x"] * 5 + WORDS[5:]))  # the first five are not compared
    assert gguf.same_vocabulary(one, vocabulary([*WORDS, *["more"] * 128]))  # llama.cpp's slack at the end
    for other in (vocabulary([*WORDS, *["more"] * 129]), vocabulary([*WORDS[:200], "x", *WORDS[201:]]),
                  vocabulary(WORDS, kind="llama"), vocabulary(WORDS, eos=2), vocabulary([])):  # fmt: skip
        assert not gguf.same_vocabulary(one, other)

    model = tmp_path / "Main-Q4_K_M.gguf"
    model.write_bytes(tiny_gguf(400_000, tokens=WORDS))
    read = gguf.tokenizer_info(model)
    assert read["tokens"] == WORDS and read["model"] == "gpt2" and gguf.same_vocabulary(read, one)
    assert gguf.model_info(model)["architecture"] == "tiny"  # the estimate's header read stops before the tokenizer

    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    catalog["drafts"] = [
        {"id": "coder", "repo": "test/Small-GGUF", "file": "Small-Q8_0.gguf", "name": "Coder",
         "architectures": ["tiny"], "names": "(?i)coder"},  # only for a model whose file says so
        {"id": "other", "repo": "test/Other-GGUF", "file": "Other-Q8_0.gguf", "name": "Other",
         "architectures": ["tiny"]},
        {"id": "big", "repo": "test/Small-GGUF", "file": "Big-Q8_0.gguf", "name": "Big", "architectures": ["tiny"]},
        {"id": "small", "repo": "test/Small-GGUF", "file": "Small-Q8_0.gguf", "name": "Small",
         "architectures": ["tiny"]},
        {"id": "elsewhere", "repo": "test/Small-GGUF", "file": "Small-Q8_0.gguf", "name": "Elsewhere",
         "architectures": ["llama"]},
    ]  # fmt: skip
    mi.CATALOG.write_text(json.dumps(catalog), encoding="utf-8")
    installer = hub.app.state.installer
    FakeHub.spans.clear()
    (found,) = hub.portal.call(installer.drafts_for, model)
    assert (found["id"], found["repo"], found["file"], found["size"]) == ("small", "test/Small-GGUF",
                                                                          "Small-Q8_0.gguf", 40_000)  # fmt: skip
    assert found["sha256"] and found["revision"] == "def456"
    read = {name for name, _, _ in FakeHub.spans}
    assert read == {"Other-Q8_0.gguf", "Small-Q8_0.gguf"}  # the big one is not worth it: its header not even read
    model.write_bytes(tiny_gguf(150_000, tokens=WORDS))  # a small model: no draft is DRAFT_RATIO times smaller
    assert hub.portal.call(installer.drafts_for, model) == []
    # each its own size: model_info keeps what it read while a file's size and time stay
    model.write_bytes(tiny_gguf(410_000, tokens=WORDS, architecture="llama"))  # its family: only «elsewhere»
    assert [d["id"] for d in hub.portal.call(installer.drafts_for, model)] == ["elsewhere"]
    model.write_bytes(tiny_gguf(420_000, tokens=WORDS, architecture="qwen3"))  # no draft for this family
    assert hub.portal.call(installer.drafts_for, model) == []
    coder = tmp_path / "Tiny-Coder-Q4_K_M.gguf"
    coder.write_bytes(tiny_gguf(430_000, tokens=WORDS))
    assert [d["id"] for d in hub.portal.call(installer.drafts_for, coder)] == ["coder"]  # the first that fits


def test_a_draft_made_for_the_model_comes_before_its_familys(hub, tmp_path):
    """44.4: a DFlash or EAGLE-3 draft is made for one model (converted with its tokenizer and embeddings): the
    catalog names it with that model's files (`names`) and its kind, and it is taken before a draft of the family -
    when the build knows its kind (`kinds`: llama-server's --spec-type), else the family's. Its vocabulary is checked
    the same way. 44.8: each draft made for the model - ggml-org's DFlash and MTP head beside it - the tuning
    measures them all; the family's then is not even looked at."""
    model = tmp_path / "Main-Q4_K_M.gguf"
    model.write_bytes(tiny_gguf(400_000, tokens=WORDS))
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    catalog["drafts"] = [
        {"id": "small", "repo": "test/Small-GGUF", "file": "Small-Q8_0.gguf", "name": "Small",
         "architectures": ["tiny"]},
        {"id": "flash", "kind": "dflash", "repo": "test/Small-GGUF", "file": "Small-Q8_0.gguf", "name": "Main DFlash",
         "architectures": ["tiny"], "names": "(?i)^main-"},
        {"id": "head", "kind": "mtp", "repo": "test/Small-GGUF", "file": "Head-Q8_0.gguf", "name": "Main MTP",
         "architectures": ["tiny"], "names": "(?i)^main-"},
    ]  # fmt: skip
    mi.CATALOG.write_text(json.dumps(catalog), encoding="utf-8")
    installer = hub.app.state.installer
    FakeHub.spans.clear()
    found = hub.portal.call(installer.drafts_for, model)
    assert [(d["id"], d["kind"]) for d in found] == [("flash", "dflash"), ("head", "mtp")]
    assert all(d["sha256"] and d["size"] for d in found)
    assert {name for name, _, _ in FakeHub.spans} == {"Small-Q8_0.gguf", "Head-Q8_0.gguf"}  # two vocabularies
    kinds = ("none", "draft-simple", "draft-dflash")  # a build without draft-mtp
    assert [d["id"] for d in hub.portal.call(installer.drafts_for, model, kinds)] == ["flash"]
    older = hub.portal.call(installer.drafts_for, model, ("none", "draft-simple"))  # nor draft-dflash
    assert [(d["id"], d["kind"]) for d in older] == [("small", "simple")]
    other = tmp_path / "Other-Q4_K_M.gguf"  # of the family, not the model the DFlash draft was made for
    other.write_bytes(tiny_gguf(410_000, tokens=WORDS))
    assert [d["id"] for d in hub.portal.call(installer.drafts_for, other)] == ["small"]


def test_a_trial_that_meets_llama_swap_stopping_its_models_asks_again_with_the_same_settings(hub, monkeypatch):
    """Found at the audit of complaint 16 (2026-11-29, «Стабилизация» portion 7, step 2): the trial took llama-swap's
    «group is shutting down» - it stops its models while it rereads a file another writer changed, or swaps one out -
    for «does not start with these settings» and halved the context: 14.11 three of ten models added from the disk
    (Kimi-VL 32K → 16K, gemma4:12b 16K → 8K, qwen3.5:2b 32K → 16K). Now the same settings are asked again; llama-swap
    stopping all the while - the trial is skipped, said in words, the settings stay as written."""
    monkeypatch.setattr(mi, "TRIAL_RELOAD_RETRY_S", 0.1, raising=False)
    FakeLlamaSwap.stopping = 3
    spec = {"repo": "test/Tiny-GGUF", "quant": "Q4_K_M", "projector": False, "folder": str(hub.tmp / "models")}
    try:
        job = hub.post("/v1/install", json=spec).json()["job"]
        done = wait_for(hub, job["id"], "done", "failed")
        assert done["status"] == "done", done["error"]
        assert [(t["context"], t["gpu_layers"], t["ok"]) for t in done["trial"]["tries"]] == [(16384, "all", True)]
        assert lc.model_view(hub.config.read_text(encoding="utf-8"), "tiny-q4_k_m")["context"] == 16384
        assert FakeLlamaSwap.stopping == 0  # it was asked through them

        monkeypatch.setattr(mi, "TRIAL_RELOAD_S", 0.5, raising=False)
        FakeLlamaSwap.stopping = 10_000
        job = hub.post("/v1/install", json={**spec, "quant": "Q8_0"}).json()["job"]
        done = wait_for(hub, job["id"], "done", "failed")
        assert done["status"] == "done", done["error"]
        assert "llama-swap" in done["trial"]["skipped"] and "первом разговоре" in done["trial"]["skipped"]
        assert lc.model_view(hub.config.read_text(encoding="utf-8"), "tiny-q8_0")["context"] == 16384
    finally:
        FakeLlamaSwap.stopping = 0


def test_a_model_llama_cpp_cannot_read_is_not_tried_smaller(hub):
    """0.1.12: the trial ran each model that did not start four times, smaller each time (34.6: 32768 → … → --fit) -
    in vain when llama.cpp's own words say it is not the memory: a file it cannot read (Ollama's own format), a flag
    the build does not know, a cache the model's head does not fit. One try, and its words in the error."""
    from tests.test_llama_config import LOGS

    FakeLlamaSwap.fail = True
    FakeLlamaSwap.logs = {"tiny-q4_k_m": LOGS["file"]}
    job = hub.post("/v1/install", json={"repo": "test/Tiny-GGUF", "quant": "Q4_K_M", "projector": False,
                                        "folder": str(hub.tmp / "models")}).json()["job"]  # fmt: skip
    failed = wait_for(hub, job["id"], "failed", "done")
    assert failed["status"] == "failed" and len(failed["trial"]["tries"]) == 1
    assert "key not found in model: gemma3.attention.layer_norm_rms_epsilon" in failed["error"]
    FakeLlamaSwap.fail = False


def test_the_commands_are_fitted_to_the_build_when_the_hub_starts(hub):
    """0.1.12: the person's AFO 0.1.11 kept «--no-mmap» in a model's command though llama.cpp b11899 had taken it away
    - fitting the commands to the build (match_build) ran only after the wizard updated llama.cpp. Now also when the
    hub starts: under the writers' lock, a copy kept, llama-swap rereads it; nothing to change - nothing written."""
    from tests.test_llama_config import full_help, help_server

    server = help_server(hub.tmp / "b11899", full_help(CONFIG, SMALL_BLOCK))
    text = lc.set_macro(hub.config.read_text(encoding="utf-8"), "llama_server", "'\"" + server.as_posix() + "\"'")
    slow = SMALL_BLOCK.format(name="slow", path="F:/slow.gguf").replace("-c 4096", "-c 4096 --no-mmap")
    hub.config.write_text(text + slow, encoding="utf-8")
    before = set(lc.backups(hub.config))
    assert hub.portal.call(hub.app.state.installer.fit_to_build) == {"huge": ["--no-mmap"], "slow": ["--no-mmap"]}
    after = hub.config.read_text(encoding="utf-8")
    assert "-ngl 99 -c 4096 --load-mode none" in after and "--no-mmap" not in after
    assert set(lc.backups(hub.config)) - before  # the person's file as it was, kept
    assert hub.portal.call(hub.app.state.installer.fit_to_build) == {}
    assert hub.config.read_text(encoding="utf-8") == after


def test_the_catalogs_drafts():
    """42.3: each draft in the catalog names its repository, file and the families it is tried for; the file is a
    8-bit one (a draft guesses: its own quality decides how often it is right). 44.4: a DFlash or EAGLE-3 draft
    (`kind`) names the model it was made for (`names`)."""
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    drafts = catalog["drafts"]
    assert drafts and len({d["id"] for d in drafts}) == len(drafts)
    for draft in drafts:
        assert set(draft) >= {"id", "repo", "file", "name", "architectures"} and draft["architectures"]
        assert re.compile(draft.get("names") or "")  # a pattern of model file names, when it is given
        assert draft.get("kind", "simple") in ("simple", "dflash", "eagle3", "mtp")
        if draft.get("kind", "simple") == "simple":
            assert hf.quant_of(draft["file"]) == "Q8_0"
        else:  # 44.4: made for one model - the catalog names its files; not quantized past 8 bits
            assert draft.get("names") and hf.quant_of(draft["file"]) in ("Q8_0", "BF16", "F16")
    # 44.8: ggml-org's own beside the catalog's models (dflash-…, mtp-… in the model's repository, as llama.cpp's
    # --dflash / --mtp look for them), for those models' files only
    beside = {d["file"].split("-")[0]: d for d in drafts if d["repo"] == "ggml-org/Qwen3.6-35B-A3B-GGUF"}
    assert {k: d["kind"] for k, d in beside.items()} == {"dflash": "dflash", "mtp": "mtp"}
    for draft in (d for d in drafts if d.get("kind", "simple") != "simple"):
        model = next(m for m in catalog["models"] if m["repo"] == draft["repo"])
        file = draft["file"].split("-", 1)[1]  # dflash-Qwen3.6-35B-A3B-Q8_0.gguf: the model's own name
        assert draft["file"].startswith(f"{draft['kind']}-") and re.search(draft["names"], file)
        assert re.search(draft["names"], file.replace("Q8_0", "UD-Q4_K_XL").lower())  # another's quantization
        assert not re.search(draft["names"], draft["file"]), model["id"]  # not a model to pair with itself
    # the live check (42.7, 2026-11-13): Qwen3-VL's vocabulary is Qwen3's - Qwen3 0.6B guessed 89 % of a code edit
    # for Qwen3-VL-8B, and the catalog had not named its family
    qwen3 = next(d for d in drafts if d["id"] == "qwen3-0.6b")
    assert {"qwen3", "qwen3moe", "qwen3vl", "qwen3vlmoe"} <= set(qwen3["architectures"])


# sd-server's own parts (master-1053); (48.6) a video's second half, Wan2.1 I2V's image encoder, LTX-2.3's connectors
SD_PARTS = {"model", "diffusion-model", "llm", "vae", "t5xxl", "clip_l", "clip_g", "high-noise-diffusion-model",
            "clip_vision", "embeddings-connectors", "audio-vae"}  # fmt: skip


def test_the_catalogs_video_families():
    """48.6: the video families of sd.cpp's documentation and recipes - Wan2.1 and 2.2, LTX-2.3 and 2.5, HunyuanVideo
    1.5, MiniMax-H3 (without sound). The video search of 2026-11-15 with the base models Hugging Face tagged each:
    the families AFO installs, VACE and S2V not yet (stage 49); and their files as those repositories name them - the
    family's model among the others: LTX's dev apart from the distilled, MiniMax's encoder not a variant, a pair of
    halves one variant."""
    shipped = json.loads(Path(mi.__file__).with_name("model_catalog.json").read_text(encoding="utf-8"))["pictures"]
    seen = {"QuantStack/Wan2.2-T2V-A14B-GGUF": "Wan-AI/Wan2.2-T2V-A14B",
            "QuantStack/Wan2.2-I2V-A14B-GGUF": "Wan-AI/Wan2.2-I2V-A14B",
            "bullerwins/Wan2.2-I2V-A14B-GGUF": "Wan-AI/Wan2.2-I2V-A14B",
            "unsloth/LTX-2.3-GGUF": "Lightricks/LTX-2.3", "unsloth/LTX-2.5-GGUF": "Lightricks/LTX-2.5",
            "unsloth/Wan2.2-TI2V-5B-GGUF": "Wan-AI/Wan2.2-TI2V-5B",
            "hum-ma/Wan2.2-TI2V-5B-Turbo-GGUF": "quanhaol/Wan2.2-TI2V-5B-Turbo",
            "unsloth/MiniMax-H3-GGUF": "MiniMaxAI/MiniMax-H3", "Abiray/MiniMax-H3-Pruned-GGUF": "MiniMaxAI/MiniMax-H3",
            "city96/Wan2.1-I2V-14B-480P-gguf": "Wan-AI/Wan2.1-I2V-14B-480P",
            "samuelchristlie/Wan2.1-T2V-1.3B-GGUF": "Wan-AI/Wan2.1-T2V-1.3B",
            "jayn7/HunyuanVideo-1.5_T2V_480p-GGUF": "tencent/HunyuanVideo-1.5",
            "QuantStack/Wan2.1_14B_VACE-GGUF": "Wan-AI/Wan2.1-VACE-14B",
            "QuantStack/Wan2.2-S2V-14B-GGUF": "Wan-AI/Wan2.2-S2V-14B"}  # fmt: skip
    assert {r: [e["id"] for e in mi.picture_families(r, [b], shipped)] for r, b in seen.items()} == {
        "QuantStack/Wan2.2-T2V-A14B-GGUF": ["wan2.2-t2v-a14b"], "QuantStack/Wan2.2-I2V-A14B-GGUF": ["wan2.2-i2v-a14b"],
        "bullerwins/Wan2.2-I2V-A14B-GGUF": ["wan2.2-i2v-a14b"],
        "unsloth/LTX-2.3-GGUF": ["ltx-2.3-dev", "ltx-2.3-distilled"],
        "unsloth/LTX-2.5-GGUF": ["ltx-2.5-dev", "ltx-2.5-distilled"],
        "unsloth/Wan2.2-TI2V-5B-GGUF": ["wan2.2-ti2v-5b"], "hum-ma/Wan2.2-TI2V-5B-Turbo-GGUF": ["wan2.2-ti2v-5b-turbo"],
        "unsloth/MiniMax-H3-GGUF": ["minimax-h3"], "Abiray/MiniMax-H3-Pruned-GGUF": ["minimax-h3"],
        "city96/Wan2.1-I2V-14B-480P-gguf": ["wan2.1-i2v-14b-480p"],
        "samuelchristlie/Wan2.1-T2V-1.3B-GGUF": ["wan2.1-t2v-1.3b"],
        "jayn7/HunyuanVideo-1.5_T2V_480p-GGUF": ["hunyuanvideo-1.5-t2v", "hunyuanvideo-1.5-i2v"],  # by its files
        "QuantStack/Wan2.1_14B_VACE-GGUF": [], "QuantStack/Wan2.2-S2V-14B-GGUF": []}  # fmt: skip
    by_id = {e["id"]: e for e in shipped}

    def files(*paths: str) -> dict[str, dict]:
        return {p: {"size": 1000 + i, "sha256": "x"} for i, p in enumerate(paths)}

    def variants(family: str, tree: dict[str, dict]) -> list[tuple[str, list[str]]]:
        return [(v["quant"], [f["role"] for f in v["files"]]) for v in mi.family_variants(by_id[family], tree)]

    ltx = files(
        "ltx-2.3-22b-dev-Q4_K_M.gguf",
        "ltx-2.3-22b-dev-UD-Q4_K_M.gguf",
        "distilled/ltx-2.3-22b-distilled-Q4_K_M.gguf",
        "distilled-1.1/ltx-2.3-22b-distilled-1.1-Q4_K_M.gguf",
    )
    assert [q for q, _ in variants("ltx-2.3-dev", ltx)] == ["Q4_K_M", "UD-Q4_K_M"]
    assert {q for q, _ in variants("ltx-2.3-distilled", ltx)} == {"ltx-2.3-22b-distilled Q4_K_M",
                                                                  "ltx-2.3-22b-distilled-1.1 Q4_K_M"}  # fmt: skip
    minimax = files(
        "minimax_h3_fl2va_pruned-Q4_K.gguf", "minimax_h3_ref2va_pruned-Q4_K.gguf", "qwen3vl_32b_minimax_h3-Q4_K_M.gguf"
    )
    assert variants("minimax-h3", minimax) == [("Q4_K", ["diffusion-model"])]  # not ref2va (49), not the encoder
    pairs = files(
        "wan2.2_i2v_high_noise_14B_Q4_K_M.gguf",
        "wan2.2_i2v_low_noise_14B_Q4_K_M.gguf",
        "wan2.2_i2v_high_noise_14B_Q3_K_L.gguf",
    )  # bullerwins' names; a half without its pair
    assert variants("wan2.2-i2v-a14b", pairs) == [("Q4_K_M", ["diffusion-model", "high-noise-diffusion-model"])]
    hunyuan = files(
        "480p/hunyuanvideo1.5_480p_t2v-Q4_K_M.gguf", "480p_distilled/hunyuanvideo1.5_480p_t2v_cfg_distilled-Q4_K_M.gguf"
    )
    assert variants("hunyuanvideo-1.5-t2v", hunyuan) == [("Q4_K_M", ["diffusion-model"])]
    assert variants("hunyuanvideo-1.5-i2v", hunyuan) == []  # this repository holds no picture-to-video model
    assert by_id["wan2.2-ti2v-5b-turbo"]["modes"] == ["text", "picture"]  # TI2V: from a picture too
    # 52.3: the families that film with sound - their audio VAE among the files, as their repositories name it
    assert {e["id"]: [f["path"] for f in e["files"] if f["role"] == "audio-vae"] for e in shipped
            if any(f["role"] == "audio-vae" for f in e["files"])} == {
        "ltx-2.3-dev": ["vae/ltx-2.3-22b-dev_audio_vae.safetensors"],
        "ltx-2.3-distilled": ["vae/ltx-2.3-22b-distilled_audio_vae.safetensors"],
        "ltx-2.5-dev": ["vae/ltx-2.5-audio-vae-bf16.safetensors"],
        "ltx-2.5-distilled": ["vae/ltx-2.5-audio-vae-bf16.safetensors"]}  # fmt: skip


def test_a_family_with_a_gemma_text_encoder_runs_it_without_flash_attention():
    """48.8 live, found by the user: LTX-2.3 filmed white - every frame, its trial too - for its text encoder, gemma,
    under sd.cpp's flash attention on CUDA (`--flash-attn off` filmed right; so did `auto,te=off`, the DiT keeping it,
    at the same speed). A family whose encoder is a gemma (LTX-2.3's gemma-3, LTX-2.5's gemma-4) runs it without."""
    shipped = json.loads(Path(mi.__file__).with_name("model_catalog.json").read_text(encoding="utf-8"))["pictures"]
    gemma = [e for e in shipped if any(f["role"] == "llm" and "gemma" in (f["repo"] + f["path"]).lower()
                                       for f in e.get("files", []))]  # fmt: skip
    assert {e["id"] for e in gemma} >= {"ltx-2.3-dev", "ltx-2.3-distilled", "ltx-2.5-dev", "ltx-2.5-distilled"}
    for e in gemma:
        flags = e["flags"]
        assert "--flash-attn" in flags and flags[flags.index("--flash-attn") + 1] == "auto,te=off", e["id"]


def test_the_catalogs_picture_families(hub):
    """47.8: the picture families of sd.cpp's own documentation at the pinned build. The user's search of 2026-11-14,
    with the base models Hugging Face tagged each with: nine of the ten are a family AFO installs; AtomicChat's is a
    text encoder (Qwen3-VL-8B), not a model that draws. Each family: one model among sd-server's parts, its files named
    apart (they lie side by side), its steps and guidance in its flags (the window asks with them - none would be 4
    steps), base models of its own; only the four sets are cards among «Рисовать» (the user's word, 2026-11-15)."""
    shipped = json.loads(Path(mi.__file__).with_name("model_catalog.json").read_text(encoding="utf-8"))["pictures"]
    seen = {"unsloth/Qwen-Image-2.1-GGUF": "Qwen/Qwen-Image-2.1",
            "unsloth/Qwen-Image-2.1-Turbo-GGUF": "Qwen/Qwen-Image-2.1-Turbo",
            "unsloth/Z-Image-Turbo-GGUF": "Tongyi-MAI/Z-Image-Turbo",
            "AtomicChat/Qwen-Image-2.1-Turbo-Uncensored-GGUF": "Qwen/Qwen3-VL-8B-Instruct",
            "unsloth/FLUX.2-klein-4B-GGUF": "black-forest-labs/FLUX.2-klein-4B",
            "unsloth/Qwen-Image-2512-GGUF": "Qwen/Qwen-Image-2512",
            "unsloth/flux-3-image-klein-GGUF": "black-forest-labs/flux-3-image-klein",
            "DogukanUrker/Qwen-Image-2.1-Turbo-GGUF": "Qwen/Qwen-Image-2.1-Turbo",
            "leejet/Z-Image-Turbo-GGUF": "Tongyi-MAI/Z-Image-Turbo",
            "city96/FLUX.1-dev-gguf": "black-forest-labs/FLUX.1-dev"}  # fmt: skip
    assert {r: (mi.picture_family(r, [b], shipped) or {}).get("id") for r, b in seen.items()} == {
        "unsloth/Qwen-Image-2.1-GGUF": "qwen-image-2.1", "unsloth/Qwen-Image-2.1-Turbo-GGUF": "qwen-image-2.1-turbo",
        "unsloth/Z-Image-Turbo-GGUF": "z-image-turbo", "AtomicChat/Qwen-Image-2.1-Turbo-Uncensored-GGUF": None,
        "unsloth/FLUX.2-klein-4B-GGUF": "flux2-klein-4b", "unsloth/Qwen-Image-2512-GGUF": "qwen-image",
        "unsloth/flux-3-image-klein-GGUF": "flux3-image-klein", "DogukanUrker/Qwen-Image-2.1-Turbo-GGUF":
        "qwen-image-2.1-turbo", "leejet/Z-Image-Turbo-GGUF": "z-image-turbo",
        "city96/FLUX.1-dev-gguf": "flux1-dev"}  # fmt: skip
    by_base: dict[str, list[dict]] = {}
    for entry in shipped:
        for base in entry["bases"]:
            by_base.setdefault(base.lower(), []).append(entry)
    for base, sharing in by_base.items():  # one family a base model - or (48.2) told apart by the words of its files
        assert len(sharing) == 1 or all((e.get("names") or {}).get("has") for e in sharing), base
    for entry in shipped:
        roles = [f["role"] for f in entry["files"]]
        assert set(roles) <= SD_PARTS and roles.count("diffusion-model") + roles.count("model") == 1, entry["id"]
        assert roles.count("high-noise-diffusion-model") <= 1, entry["id"]  # a pair's other half (48.2)
        names = [PurePosixPath(f["path"]).name for f in entry["files"]]
        assert len(names) == len(set(names)), entry["id"]
        assert {"--steps", "--cfg-scale"} <= set(entry["flags"]), entry["id"]
        assert entry["license"] and entry["size"] and entry["tier"] in visual.RANK.keys() | {"video"}, entry["id"]
        assert entry["about"]["ru"] and entry["about"]["en"], entry["id"]
    assert [e["id"] for e in shipped if e.get("card", True)] == [
        "sdxs-512", "flux2-klein-4b", "z-image-turbo", "wan2.2-ti2v-5b-turbo"]  # fmt: skip
    for entry in (e for e in shipped if e.get("kind") == "video"):  # 48.3, 48.5: its clip and how it films
        clip = picture_sizes.clip_of(entry.get("clip"))
        grid = clip["grid"]
        assert all(w % grid == 0 and h % grid == 0 for k in ("sizes", "hd") for w, h in clip[k].values()), entry["id"]
        assert entry["modes"] and set(entry["modes"]) <= set(visual.VIDEO_MODES), entry["id"]

    kept = json.loads(mi.CATALOG.read_text(encoding="utf-8"))  # a family that is not a card: not among «Рисовать»
    hidden = {**DRAW, "id": "found-only", "card": False, "bases": ["test/Other"]}
    mi.CATALOG.write_text(json.dumps({**kept, "pictures": [DRAW, hidden]}), encoding="utf-8")
    hub.app.state.installer.machine = lambda: MACHINE
    assert [m["id"] for m in hub.get("/v1/install/pictures").json()["models"]] == ["draw"]


def test_a_draft_model_comes_by_itself_and_goes_when_it_gives_nothing(hub, tmp_path, monkeypatch):
    """42.5 (the user's word): AFO downloads the draft model itself - after an install, and at once on «Ускорить» -
    once for its whole family, its sha256 checked, and the model's tuning measures with it. A draft that gave nothing
    is deleted once no model's command uses it and none waits for it; a draft's file gone from the disk is taken off
    each command that has it - llama-swap would not start the model with it. No graphics card - no draft: it would
    only slow the processor down."""
    from tests.test_llama_config import HELP

    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    catalog["drafts"] = [{"id": "small", "repo": "test/Small-GGUF", "file": "Small-Q8_0.gguf", "name": "Small",
                          "architectures": ["tiny"]}]  # fmt: skip
    mi.CATALOG.write_text(json.dumps(catalog), encoding="utf-8")
    model = tmp_path / "own" / "Tiny-Q4_K_M.gguf"
    model.parent.mkdir()
    model.write_bytes(tiny_gguf(400_000, tokens=WORDS))
    text = hub.config.read_text(encoding="utf-8")
    block = lc.model_block("tinyone", name="Tinyone", description="", server=lc.server_command(text), model=str(model),
                           context=8192, gpu_layers="all")  # fmt: skip
    hub.config.write_text(lc.add_model(text, "tinyone", block), encoding="utf-8")
    installer = hub.app.state.installer
    asked = []
    monkeypatch.setattr(installer, "on_speed_up", lambda model_id, automatic: asked.append((model_id, automatic)))

    def sped_up(model_id):
        asked.clear()
        assert hub.post(f"/v1/install/speedup/{model_id}").status_code == 200
        deadline = time.monotonic() + 20
        while not asked:
            assert time.monotonic() < deadline, installer.drafting
            time.sleep(0.05)
        return asked[0]

    assert sped_up("tinyone") == ("tinyone", False)  # then its tuning, at once
    draft = mi.models_root(installer.drives()[0]) / "drafts" / "Small-Q8_0.gguf"
    assert draft.read_bytes() == DRAFTS["test/Small-GGUF"]["Small-Q8_0.gguf"]
    assert hub.portal.call(installer.draft_paths, "tinyone", model) == [draft]  # what the tuning measures
    assert hub.get("/v1/install/speedup").json()["drafting"] == {}  # nothing on its way

    hub.portal.call(installer.tuned, "tinyone", {"spec": {"kind": "ngram"}})  # the draft gave nothing
    assert not draft.exists() and hub.portal.call(installer.draft_paths, "tinyone", model) == []

    sped_up("tinyone")
    assert draft.exists()
    build = lc.parse_help(HELP)  # the draft won: the tuning wrote it into the model's command
    text = hub.config.read_text(encoding="utf-8")
    hub.config.write_text(lc.edit(text, "tinyone", {"spec_type": "draft-simple", "draft_model": str(draft)},
                                  build=build), encoding="utf-8")  # fmt: skip
    hub.portal.call(installer.tuned, "tinyone", {"spec": {"kind": "draft"}})
    assert draft.exists()  # a command uses it

    draft.unlink()  # an antivirus took it
    assert hub.portal.call(installer.unhook_lost_drafts) == ["tinyone"]
    assert lc.model_view(hub.config.read_text(encoding="utf-8"), "tinyone")["spec"]["type"] == ""
    assert hub.portal.call(installer.unhook_lost_drafts) == []

    monkeypatch.setattr(installer, "space", lambda: {"vram_gib": 0.0, "ram_gib": 61.0})  # no graphics card
    FakeHub.spans.clear()
    FakeHub.ranges.clear()
    assert sped_up("tinyone") == ("tinyone", False) and not draft.exists()
    assert not FakeHub.spans and not FakeHub.ranges  # nothing asked of Hugging Face
    assert hub.post("/v1/install/speedup/nope").status_code == 404


@pytest.mark.skipif(sys.platform != "darwin", reason="a Mac's disks have no letters: AFO's own folder")
def test_a_macs_draft_model_goes_to_the_models_folder(hub, tmp_path, monkeypatch):
    """M2.4 (the live check): a draft model went to the drive with room - and a Mac has no drive letters, so
    «Ускорить» said «нет места для черновой модели» on a disk with hundreds of gigabytes. A Mac's goes to AFO's own
    models folder, as a model does."""
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    catalog["drafts"] = [{"id": "small", "repo": "test/Small-GGUF", "file": "Small-Q8_0.gguf", "name": "Small",
                          "architectures": ["tiny"]}]  # fmt: skip
    mi.CATALOG.write_text(json.dumps(catalog), encoding="utf-8")
    model = tmp_path / "own" / "Tiny-Q4_K_M.gguf"
    model.parent.mkdir()
    model.write_bytes(tiny_gguf(400_000, tokens=WORDS))
    text = hub.config.read_text(encoding="utf-8")
    block = lc.model_block("tinyone", name="Tinyone", description="", server=lc.server_command(text), model=str(model),
                           context=8192, gpu_layers="all")  # fmt: skip
    hub.config.write_text(lc.add_model(text, "tinyone", block), encoding="utf-8")
    installer = hub.app.state.installer
    installer.drives = lambda: []  # a Mac's, as it is
    asked = []
    monkeypatch.setattr(installer, "on_speed_up", lambda model_id, automatic: asked.append((model_id, automatic)))
    assert hub.post("/v1/install/speedup/tinyone").status_code == 200
    deadline = time.monotonic() + 20
    while not asked:
        assert time.monotonic() < deadline, installer.drafting
        time.sleep(0.05)
    draft = mi.models_home() / "drafts" / "Small-Q8_0.gguf"
    assert draft.read_bytes() == DRAFTS["test/Small-GGUF"]["Small-Q8_0.gguf"], installer.drafting
    assert hub.portal.call(installer.draft_paths, "tinyone", model) == [draft]


def test_a_draft_goes_with_the_model_it_waited_for(hub, tmp_path, monkeypatch):
    """ВО30: a draft model downloaded for a model waits for that model's tuning to measure it - and the model removed
    before, it waited for ever: hundreds of megabytes to some gigabytes in `models\\drafts`, and no button. Removing a
    model takes it off each draft's list, and a draft nobody waits for and no command uses goes at once; so does one
    whose model left the config by hand, at the next look."""
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    catalog["drafts"] = [{"id": "small", "repo": "test/Small-GGUF", "file": "Small-Q8_0.gguf", "name": "Small",
                          "architectures": ["tiny"]}]  # fmt: skip
    mi.CATALOG.write_text(json.dumps(catalog), encoding="utf-8")
    model = tmp_path / "own" / "Mine-Q8_0.gguf"
    model.parent.mkdir()
    model.write_bytes(tiny_gguf(400_000, tokens=WORDS))
    installer = hub.app.state.installer
    asked = []
    monkeypatch.setattr(installer, "on_speed_up", lambda model_id, automatic: asked.append((model_id, automatic)))
    draft = mi.models_root(installer.drives()[0]) / "drafts" / "Small-Q8_0.gguf"

    def added() -> str:
        job = hub.post("/v1/install/local", json={"path": str(model)}).json()["job"]
        assert wait_for(hub, job["id"], "added", "failed")["status"] == "added"
        asked.clear()
        assert hub.post(f"/v1/install/speedup/{job['model_id']}").status_code == 200
        deadline = time.monotonic() + 20
        while not asked:  # its tuning asked: the draft is on the disk and waits to be measured
            assert time.monotonic() < deadline, installer.drafting
            time.sleep(0.05)
        assert draft.is_file() and hub.portal.call(installer.draft_paths, job["model_id"], model) == [draft]
        return job["model_id"]

    model_id = added()
    assert hub.delete(f"/v1/install/models/{model_id}").json()["job"]["status"] == "removed"
    assert not draft.exists(), "the draft of a model that is gone stays on the disk"
    assert installer._drafts == {} and hub.app.state.db.call(lambda conn: mi._setting(conn, mi.DRAFTS_SETTING)) == {}
    assert model.is_file()  # the person's own file stays, as before

    model_id = added()  # and a model taken out of config.yaml by hand
    text = hub.config.read_text(encoding="utf-8")
    hub.config.write_text(lc.remove_model(text, model_id), encoding="utf-8")
    hub.portal.call(installer.prune_drafts)
    assert not draft.exists() and installer._drafts == {}


def test_a_second_speed_up_starts_no_second_download(hub, tmp_path, monkeypatch):
    """0.1.15 step 6: each «Ускорить» started its own work - a second and a third click while the draft was on its
    way downloaded it again into the same file, and asked for the tuning three times; the hub said nothing until the
    download began. Now one «Ускорить» a model at a time, one draft's download at a time in the whole hub, and from the
    first second the hub says it is looking for the draft."""
    from app.ui import model_setup as ms

    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    catalog["drafts"] = [{"id": "small", "repo": "test/Small-GGUF", "file": "Small-Q8_0.gguf", "name": "Small",
                          "architectures": ["tiny"]}]  # fmt: skip
    mi.CATALOG.write_text(json.dumps(catalog), encoding="utf-8")
    model = tmp_path / "own" / "Tiny-Q4_K_M.gguf"
    model.parent.mkdir()
    model.write_bytes(tiny_gguf(400_000, tokens=WORDS))
    text = hub.config.read_text(encoding="utf-8")
    block = lc.model_block("tinyone", name="Tinyone", description="", server=lc.server_command(text), model=str(model),
                           context=8192, gpu_layers="all")  # fmt: skip
    hub.config.write_text(lc.add_model(text, "tinyone", block), encoding="utf-8")
    installer = hub.app.state.installer
    asked = []
    monkeypatch.setattr(installer, "on_speed_up", lambda model_id, automatic: asked.append((model_id, automatic)))
    FakeHub.slow = 0.2  # the first download still on its way when the second and the third click come
    answers = [hub.post("/v1/install/speedup/tinyone") for _ in range(3)]
    assert [a.status_code for a in answers] == [200, 200, 200]
    deadline = time.monotonic() + 20
    while installer._speeding:
        assert time.monotonic() < deadline, installer.drafting
        time.sleep(0.05)
    assert asked == [("tinyone", False)], asked  # the old: the tuning asked three times - three downloads
    draft = mi.models_root(installer.drives()[0]) / "drafts" / "Small-Q8_0.gguf"
    assert draft.read_bytes() == DRAFTS["test/Small-GGUF"]["Small-Q8_0.gguf"]
    assert sorted(p.name for p in draft.parent.iterdir()) == [draft.name]  # no .part, no .parts
    assert installer.drafting == {}
    assert answers[0].json()["drafting"] == {"model_id": "tinyone", "looking": True}
    assert ms.spec_text({}, "tinyone", {}, {"model_id": "tinyone", "looking": True})[0] == (
        "Ищу черновую модель для ускорения на Hugging Face…")  # fmt: skip


def test_a_model_not_whole_on_the_card_gets_no_draft_by_itself(hub, tmp_path, monkeypatch):
    """«Стабилизация», portion 2, step 7 (found when 0.1.15 was planned): once a model was installed, AFO downloaded
    its draft by itself (`on_done` -> `speed_up(automatic=True)`) for a model that does not lie on the graphics card
    whole too - hundreds of megabytes for a speed-up that most likely is none: the draft needs room on the card too,
    and there is nobody to ask (the window asks since 0.1.15 step 7). Now by itself only for a model whole on the card
    by the same estimate as the window's line; its tuning is asked all the same. The hub's own wiring and downloader,
    a stand-in Hugging Face."""
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    catalog["drafts"] = [{"id": "small", "repo": "test/Small-GGUF", "file": "Small-Q8_0.gguf", "name": "Small",
                          "architectures": ["tiny"]}]  # fmt: skip
    mi.CATALOG.write_text(json.dumps(catalog), encoding="utf-8")
    model = tmp_path / "own" / "Tiny-Q4_K_M.gguf"
    model.parent.mkdir()
    model.write_bytes(tiny_gguf(400_000, tokens=WORDS))
    text = hub.config.read_text(encoding="utf-8")
    for name, layers in (("tinyone", "all"), ("tinyfit", "auto")):  # llama.cpp's --fit: what an install writes then
        block = lc.model_block(name, name=name.title(), description="", server=lc.server_command(text),
                               model=str(model), context=8192, gpu_layers=layers)  # fmt: skip
        text = lc.add_model(text, name, block)
    hub.config.write_text(text, encoding="utf-8")
    installer = hub.app.state.installer
    asked = []
    monkeypatch.setattr(installer, "on_speed_up", lambda model_id, automatic: asked.append((model_id, automatic)))
    draft = mi.models_root(installer.drives()[0]) / "drafts" / "Small-Q8_0.gguf"

    def installed(model_id):  # an install's end, as the hub wires it (hub/server.py: on_done)
        async def done():
            installer._done(model_id)

        hub.portal.call(done)
        deadline = time.monotonic() + 20
        while installer._speeding:
            assert time.monotonic() < deadline, installer.draftings
            time.sleep(0.05)

    hub.app.state.status.latest = {**SPACE, "gpu": {**SPACE["gpu"], "vram_total_mib": 1536}}  # 0,5 GB for models
    for model_id in ("tinyone", "tinyfit"):
        installed(model_id)
        assert not draft.exists(), f"{model_id}: a draft downloaded by itself for a model not whole on the card"
        assert asked[-1] == (model_id, True), "its tuning not asked"
    hub.app.state.status.latest = SPACE  # 15 GB for models: whole on the card - by itself, as before
    installed("tinyone")
    assert draft.read_bytes() == DRAFTS["test/Small-GGUF"]["Small-Q8_0.gguf"] and asked[-1] == ("tinyone", True)


def test_two_models_speeding_up_at_once_each_have_their_own_word(hub, tmp_path, monkeypatch):
    """«Стабилизация», portion 2, step 6 (found when 0.1.15 was planned): «Ускорить» for a second model while the
    first one's draft was on its way waited without a word - the hub had one `drafting`, and the first one's download
    wrote over the second's «Ищу…»; the second's «Ускорить» came back to life in the window. Now the hub says each
    model's own (`draftings`, beside the latest `drafting` older windows read), in its answers and its events; the
    window reads its model's. The hub's own downloader, a stand-in Hugging Face."""
    from app.ui import model_setup as ms

    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    catalog["drafts"] = [{"id": "small", "repo": "test/Small-GGUF", "file": "Small-Q8_0.gguf", "name": "Small",
                          "architectures": ["tiny"]}]  # fmt: skip
    mi.CATALOG.write_text(json.dumps(catalog), encoding="utf-8")
    text = hub.config.read_text(encoding="utf-8")
    for name in ("tinyone", "tinytwo"):
        model = tmp_path / name / "Tiny-Q4_K_M.gguf"
        model.parent.mkdir()
        model.write_bytes(tiny_gguf(400_000, tokens=WORDS))
        block = lc.model_block(name, name=name.title(), description="", server=lc.server_command(text),
                               model=str(model), context=8192, gpu_layers="all")  # fmt: skip
        text = lc.add_model(text, name, block)
    hub.config.write_text(text, encoding="utf-8")
    installer = hub.app.state.installer
    asked, said = [], []
    monkeypatch.setattr(installer, "on_speed_up", lambda model_id, automatic: asked.append(model_id))
    publish = installer._bus.publish

    async def heard(kind, payload, **kw):  # the hub's events as the window gets them
        if kind == "install.draft":
            said.append(json.loads(json.dumps(payload)))
        return await publish(kind, payload, **kw)

    monkeypatch.setattr(installer._bus, "publish", heard)
    FakeHub.slow = 0.2  # one's draft still on its way while the other waits for it
    assert hub.post("/v1/install/speedup/tinyone").status_code == 200
    second = hub.post("/v1/install/speedup/tinytwo").json()
    assert second["draftings"]["tinytwo"] == {"model_id": "tinytwo", "looking": True}, second

    def on_its_way(draftings):  # whichever came first to the hub's one download at a time
        return next((m for m, d in draftings.items() if d.get("total")), None)

    deadline, state = time.monotonic() + 20, {}
    while on_its_way(state.get("draftings") or {}) is None:
        assert time.monotonic() < deadline, f"no draft ever on its way: {state}, {said[-3:]}"
        time.sleep(0.02)
        state = hub.get("/v1/install/speedup").json()
    first = on_its_way(state["draftings"])
    other = ({"tinyone", "tinytwo"} - {first}).pop()  # waits for that one: the same draft
    looking = {"model_id": other, "looking": True}
    assert state["draftings"][other] == looking, f"{other}'s word written over: {state}"
    assert ms.spec_text({}, other, {}, ms.draft_on_its_way(state, other))[0] == (
        "Ищу черновую модель для ускорения на Hugging Face…")  # fmt: skip
    words = ms.spec_text({}, first, {}, ms.draft_on_its_way(state, first))[0]
    assert words.startswith("Качаю черновую модель Small:"), words
    while installer._speeding:
        assert time.monotonic() < deadline, installer.draftings
        time.sleep(0.05)
    assert sorted(asked) == ["tinyone", "tinytwo"] and installer.draftings == {} and installer.drafting == {}
    downloading = [p for p in said if (p["draftings"].get(first) or {}).get("total")]
    assert downloading and all(p["draftings"].get(other) == looking for p in downloading), (
        "an event of the one's download wrote over the other's word")  # fmt: skip
    assert said[-1]["draftings"] == {} and ms.draft_on_its_way(said[-1], other) == {}


def test_a_picture_engine_under_a_folder_with_an_apostrophe_leaves_the_config_valid(hub, monkeypatch, tmp_path):
    """The audit of internal errors, ВО22, the writer step 4.6 left: the first picture model brings the picture engine
    and names it in the `sd_server` macro, inside YAML single quotes - with AFO's folder in the profile of a user
    named O'Brien the lone `'` made the whole config no YAML: llama-swap did not start again, no local model did."""
    from tests.test_engines import yaml_reads

    home = tmp_path / "O'Brien" / "AppData" / "Local" / "AFO"
    monkeypatch.setenv(HOME_ENV, str(home))
    monkeypatch.setenv(engines.GITHUB_ENV, f"http://127.0.0.1:{FakeHub.port}")
    catalog = json.loads(mi.CATALOG.read_text(encoding="utf-8"))
    catalog["pictures"] = [DRAW]
    mi.CATALOG.write_text(json.dumps(catalog), encoding="utf-8")
    installer = hub.app.state.installer
    monkeypatch.setattr(installer, "machine", lambda: MACHINE)
    monkeypatch.setattr(installer, "token", lambda: "hf_good")
    job = hub.post("/v1/install/pictures", json={"id": "draw"}).json()["job"]
    done = wait_for(hub, job["id"], "done", "failed")
    assert done["status"] == "done", done["error"]
    text = hub.config.read_text(encoding="utf-8")
    for macro, build in ((mi.SD_MACRO, "cuda12"), (mi.SD_CPU_MACRO, "cpu")):
        server = home / "engines" / "stable-diffusion.cpp" / f"{engines.SD_TAG}-{build}" / "sd-server.exe"
        assert yaml_reads(text, macro) == f'"{server.as_posix()}"'  # the old code: «not YAML»
        assert mi.sd_server(text, macro) == server and server.is_file()


def test_a_report_sent_before_the_end_does_not_put_the_bar_back(hub):
    """M2.2's CI (Windows): Strata's preparation reported 90 % - its write goes to the database by a task of its own -
    and the install wrote its own 100 % at the end; the report's write came after it: the job done at 90 %. A write
    of the install's bytes waits for what was reported before it (without it this test reads 90 %: checked)."""
    installer = hub.app.state.installer

    def add(conn, job_id):
        conn.execute("INSERT INTO model_installs (id, repo, revision, quant, files, folder, model_id, name, purposes, "
                     "license, status, total_bytes, done_bytes, own_files) VALUES (?, '', '', 'Q4', '[]', '', 'm', "
                     "'m', '[\"chat\"]', '', 'failed', 100, 0, 0)", (job_id,))  # fmt: skip

    async def report_then_end(job_id):
        installer._send(job_id, 90, 100)  # the preparation's last report, from its thread onto the loop
        await installer._set(job_id, done_bytes=100)
        await asyncio.sleep(0.3)  # a late report's write would have come by now
        return await installer._db.acall(lambda conn: mi.job(conn, job_id))

    hub.app.state.db.call(lambda conn: add(conn, "late-report"))
    assert hub.portal.call(report_then_end, "late-report")["percent"] == 100.0


def test_the_installers_stop_ends_its_tasks_deaf_to_their_first_cancel(hub, monkeypatch):
    """ВО89 in the installer: its stop cancelled the naming of Ollama's models and the drafts' speeding once and
    then waited for their end - a cancel taken by anyio for its own (one of 6000 against a real server) held the hub's
    stop for good. Now they are told again until they end, and one still going after a time is left behind."""
    monkeypatch.setattr("hub.cancelling.AGAIN_S", 0.05, raising=False)
    installer = hub.app.state.installer

    async def deaf() -> None:
        with contextlib.suppress(asyncio.CancelledError):  # taken for anyio's own: it goes on
            await asyncio.sleep(3600)
        await asyncio.sleep(3600)  # the next cancel ends it

    async def stopped() -> bool:
        naming, speeding = asyncio.create_task(deaf()), asyncio.create_task(deaf())
        installer._naming = naming
        installer._speeding.add(speeding)
        stopping = asyncio.create_task(installer.stop())
        done, _ = await asyncio.wait({stopping}, timeout=5)
        if not done:  # the test's end: told once more, they end - and the stop with them
            for task in (naming, speeding):
                task.cancel()
            await asyncio.wait({stopping}, timeout=5)
        return bool(done) and naming.done() and speeding.done()

    assert hub.portal.call(stopped), "the installer's stop waits for a task whose cancel was lost"
