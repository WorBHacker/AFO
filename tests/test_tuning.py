"""Launch settings by measurement (step 15.2, D49): llama-bench of the same llama.cpp build measures what a few
settings give on this computer - flash attention, the KV cache's type, ubatch, at a filled context - and the fastest
answer goes into llama-swap's config, checked by loading the model with its whole context (else the old config comes
back). Automatic tuning waits until no chat uses a model. No model is loaded here: llama-bench and llama-swap are
stand-ins."""

import asyncio
import contextlib
import json
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx
import psutil
import pytest

from common.llama_memory import estimate
from hub import gpu_card, model_settings, tuning
from hub import llama_config as lc
from hub.gpu_card import TRIAL, GpuCard
from tests.stand_in import REMARK, program_file, runs_python
from tests.test_llama_config import CONFIG, gguf
from tests.test_tools import hub  # noqa: F401 - the hub fixture


def test_a_model_a_quantized_cache_does_not_fit_is_measured_with_f16():
    """0.1.12: a quantized KV cache keeps blocks of 32 values - Kimi-Linear's V head of 72 they do not divide, and
    llama.cpp makes no context with q8_0 («V cache type q8_0 with block size 32 does not divide n_embd_head_v=72»):
    llama-bench is not asked for it, the config's own included."""
    view = {"cache_type": "q8_0", "gpu_layers": "auto", "context": 8192}
    plain = {"layers": 27, "kv_layers": 7, "kv_heads": 1, "key_length": 128, "value_length": 128}
    assert tuning.caches(view, plain, 10 * 1024**3, {"vram_gib": 15.0}) == ["q8_0"]
    kimi = {**plain, "key_length": 576, "value_length": 72}
    assert tuning.caches(view, kimi, 10 * 1024**3, {"vram_gib": 15.0}) == ["f16"]


def test_batch_ubatch_threads_and_moe_experts_are_settings():
    big = lc.model_view(CONFIG, "big")
    assert (big["batch"], big["ubatch"], big["threads"], big["n_cpu_moe"]) == (0, 0, 0, 0)  # llama.cpp's defaults
    new = lc.edit(CONFIG, "big", {"batch": 2048, "ubatch": 1024, "threads": 16, "n_cpu_moe": 10})
    view = lc.model_view(new, "big")
    assert (view["batch"], view["ubatch"], view["threads"], view["n_cpu_moe"]) == (2048, 1024, 16, 10)
    assert "-b 2048" in new and "-ub 1024" in new and "-t 16" in new and "-ncmoe 10" in new
    back = lc.edit(new, "big", {"batch": 0, "ubatch": 0, "threads": 0, "n_cpu_moe": 0})  # 0: llama.cpp's own again
    assert back == CONFIG
    with pytest.raises(lc.ConfigError):
        lc.edit(CONFIG, "big", {"ubatch": 3})


def line(fa, cache, ub, threads, pp=0.0, tg=0.0):
    return json.dumps({"flash_attn": fa, "type_k": cache, "type_v": cache, "n_ubatch": ub, "n_threads": threads,
                       "n_prompt": 512 if pp else 0, "n_gen": 128 if tg else 0, "n_depth": 4096,
                       "avg_ts": pp or tg})  # fmt: skip


def test_the_measurements_and_the_fastest():
    lines = [line(True, "q8_0", 512, 16, pp=900), line(True, "q8_0", 512, 16, tg=40),
             line(True, "q8_0", 2048, 16, pp=1400), line(True, "q8_0", 2048, 16, tg=40.5),
             line(False, "q8_0", 512, 16, pp=700), line(False, "q8_0", 512, 16, tg=35),
             "llama-bench: a line that is not a measurement"]  # fmt: skip
    measured = tuning.results(lines)
    assert len(measured) == 3 and measured[0] == {"flash_attn": "on", "cache_type": "q8_0", "ubatch": 512,
                                                  "threads": 16, "pp": 900.0, "tg": 40.0}  # fmt: skip
    # answers within 3 % are as fast: the faster prompt decides
    assert tuning.best(measured)["ubatch"] == 2048
    assert tuning.best([*measured, {"flash_attn": "on", "cache_type": "f16", "ubatch": 512, "threads": 16,
                                    "pp": 100.0, "tg": 50.0}])["cache_type"] == "f16"  # fmt: skip


def test_what_llama_bench_is_asked(tmp_path):
    bench = tmp_path / "llama-bench.exe"
    whole = tuning.command(bench, lc.model_view(CONFIG, "big"), "q8_0", threads=16, depth=4096)
    assert whole[:3] == [str(bench), "-m", "F:/models/big.gguf"] and "-ngl" in whole and "99" in whole
    asked = dict(zip(whole[3::2], whole[4::2], strict=False))
    # a quantized V cache: flash attention on only - without it llama.cpp makes no context, and llama-bench stops at
    # the first setting it cannot make (live on 2026-11-04: one setting of six measured)
    assert (asked["-fa"], asked["-ctk"], asked["-ctv"], asked["-ub"], asked["-d"], asked["-o"]) == (
        "on", "q8_0", "q8_0", "512,1024,2048", "4096", "jsonl")  # fmt: skip
    f16 = tuning.command(bench, lc.model_view(CONFIG, "big"), "f16", threads=16, depth=4096)
    assert f16[f16.index("-fa") + 1] == "on,off"
    fit = tuning.command(bench, lc.model_view(CONFIG, "huge"), "q8_0", threads=16, depth=0)
    assert "-fitt" in fit and fit[fit.index("-fitc") + 1] == "16384" and "-ngl" not in fit  # llama.cpp places it


def test_llama_bench_stopping_halfway_is_logged(tmp_path, caplog):
    """llama-bench quits at the first setting it cannot make: what it measured before counts, and why it stopped is
    in the hub's log; with nothing measured, the reason goes to the window."""
    bench = tmp_path / "bench.py"
    measured = [line(True, "q8_0", 512, 16, pp=900), line(True, "q8_0", 512, 16, tg=40)]
    bench.write_text(f"import sys\nfor text in {measured!r}:\n    print(text)\nsys.stdout.flush()\n"
                     "print('main: error: failed to create context with model', file=sys.stderr)\nsys.exit(1)\n",
                     encoding="utf-8")  # fmt: skip
    found = tuning.Tuner(None, Bus(), GpuCard(), url="http://127.0.0.1:9", space=dict)
    ticks = []
    with caplog.at_level("WARNING", logger="hub.tuning"):
        lines = found._bench([sys.executable, str(bench)], lambda: ticks.append(1))
    assert len(lines) == 2 and len(ticks) == 2
    assert "failed to create context" in caplog.text and "2" in caplog.text
    bench.write_text(
        "import sys\nprint('main: error: unknown model', file=sys.stderr)\nsys.exit(1)\n", encoding="utf-8"
    )
    with pytest.raises(tuning.TuneError, match="unknown model"):
        found._bench([sys.executable, str(bench)], lambda: None)


def test_bench_drains_diagnostics_while_reading_progress(monkeypatch):
    monkeypatch.setattr(tuning, "BENCH_TIMEOUT_S", 5)
    found = tuning.Tuner(None, Bus(), GpuCard(), url="http://127.0.0.1:9", space=dict)
    script = "import sys; sys.stderr.write('x' * 2000000); sys.stderr.flush(); print('{}')"
    ticks = []
    assert found._bench([sys.executable, "-c", script], lambda: ticks.append(1)) == ["{}\n"]
    assert ticks == [1]


def test_bench_timeout_does_not_keep_partial_results(monkeypatch):
    monkeypatch.setattr(tuning, "BENCH_TIMEOUT_S", 1)
    found = tuning.Tuner(None, Bus(), GpuCard(), url="http://127.0.0.1:9", space=dict)
    script = "import time; print('{}', flush=True); time.sleep(20)"
    with pytest.raises(tuning.TuneError, match="лимит времени"):
        found._bench([sys.executable, "-c", script], lambda: None)
    assert found._process.poll() is not None


def test_disabling_auto_during_wait_preserves_manual_work(hub, setup, monkeypatch):  # noqa: F811
    monkeypatch.setattr(gpu_card, "QUIET_S", 0)
    monkeypatch.setattr(tuning, "WAIT_S", 0.02)
    asked = []
    found = tuner(hub, measured={"q8_0": [(2048, 1500, 52)]}, asked=asked)

    async def scenario():
        found._card.load = lambda: 90
        found.request("big", auto=True)
        await until(lambda: found.job["status"] == "waiting", "the automatic job waits")
        found.request("huge")
        await found._db.acall(lambda conn: tuning.set_auto(conn, False))
        found._card.load = lambda: 0
        await asyncio.wait_for(found._task, timeout=10)
        assert "big" not in found.results and not asked
        assert "huge" in found.results  # the manual job reached its (missing) file
        assert not found._card.holder

    asyncio.run(scenario())


def test_the_check_asks_again_while_llama_swap_rereads_its_file(monkeypatch):
    """llama-swap answers «group is shutting down» while it rereads the file (live on 2026-11-04: the check came in
    the middle of it, and good settings were taken back); any other error is the answer."""
    answers = [(500, "unspecific error: group is shutting down")] * 2 + [(200, "")]
    asked = []

    def answer(request):
        if request.method == "GET":  # 0.1.12: the model's log llama-swap keeps - llama.cpp's own words
            return httpx.Response(200, text="error: invalid argument: --no-mmap\n")
        asked.append(json.loads(request.content)["model"])
        code, error = answers[min(len(asked), len(answers)) - 1]
        body = {"choices": [{"message": {"content": "Hi"}}]} if code == 200 else {"error": {"message": error}}
        return httpx.Response(code, json=body)

    real = httpx.AsyncClient
    monkeypatch.setattr(tuning.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(answer), **kw))
    monkeypatch.setattr(tuning, "RETRY_S", 0.01)
    found = tuning.Tuner(None, Bus(), GpuCard(), url="http://127.0.0.1:9", space=dict)
    assert asyncio.run(found._load("big"))["ok"] and asked == ["big"] * 3
    answers[:] = [(500, "upstream command exited prematurely")]
    asked.clear()
    checked = asyncio.run(found._load("big"))
    assert not checked["ok"] and "exited prematurely" in checked["error"] and len(asked) == 1
    assert checked["error"].endswith(" - llama.cpp: error: invalid argument: --no-mmap")


@pytest.fixture
def setup(tmp_path, monkeypatch, hub):  # noqa: F811
    """A config whose llama-server has llama-bench beside it, and a model file with a real header."""
    hub.app.state.db.call(lambda conn: tuning.set_auto(conn, True))
    server = tmp_path / "llama.cpp" / "llama-server.exe"
    server.parent.mkdir()
    server.write_bytes(b"MZ")
    (server.parent / tuning.BENCH).write_bytes(b"MZ")
    keys = {
        "general.architecture": "tiny",
        "tiny.block_count": 8,
        "tiny.context_length": 65536,
        "tiny.embedding_length": 256,
        "tiny.attention.head_count": 4,
        "tiny.attention.head_count_kv": 2,
    }
    model = gguf(tmp_path / "big.gguf", keys)
    text = CONFIG.replace('"D:/llama.cpp/llama-server.exe"', f'"{server.as_posix()}"').replace(
        "F:/models/big.gguf", model.as_posix())  # fmt: skip
    config = tmp_path / "config.yaml"
    config.write_text(text, encoding="utf-8")
    monkeypatch.setenv(lc.CONFIG_ENV, str(config))
    monkeypatch.setattr(lc, "reloaded", _reloaded)
    monkeypatch.setattr(tuning, "WATCH_S", 0.0)
    return config


async def _reloaded(url, ids, context=None, **_):
    return True, ""


class Bus:
    def __init__(self):
        self.said = []

    async def publish(self, kind, payload, persist=True):
        self.said.append((kind, payload))


def tuner(db_hub, *, measured, check_ok=True, asked=None, draft=None, refuse_draft=False, space=None):
    """A Tuner with llama-bench and the check as stand-ins: `measured` - llama-bench's numbers by KV cache type;
    `draft` - the draft model's file found for any model (42.4); `refuse_draft` - the check fails only for a model
    whose command has a draft model (llama-swap: «speculative decoding not supported by this context»); `space` - the
    memory a model may take (a 24 GB card)."""

    def run(command, progress):
        asked is not None and asked.append(command)
        cache = command[command.index("-ctk") + 1]
        out = []
        for ub, p, t in measured.get(cache, []):  # llama-bench: a line for the prompt, one for the answer
            out += [line(True, cache, ub, 16, pp=p), line(True, cache, ub, 16, tg=t)]
        for _ in out:
            progress()
        return out

    async def check(model_id):
        ok = check_ok
        if refuse_draft:
            ok = not lc.model_view(lc.config_path().read_text(encoding="utf-8"), model_id)["spec"]["draft"]
        return {"ok": ok, "error": "" if ok else "out of memory", "seconds": 3.0}

    async def find(model_id, file):
        return [draft] if isinstance(draft, Path) else list(draft or [])

    return tuning.Tuner(db_hub.app.state.db, Bus(), GpuCard(), url="http://127.0.0.1:9",
                        space=lambda: space or {"vram_gib": 24.0, "ram_gib": 64.0}, run=run, check=check,
                        drafts=find)  # fmt: skip


def test_the_fastest_goes_into_the_config_and_is_checked(hub, setup):  # noqa: F811
    asked = []
    found = tuner(hub, measured={"q8_0": [(512, 900, 40), (2048, 1500, 52)], "f16": [(512, 800, 45)]}, asked=asked)
    result = asyncio.run(found.tune("big"))
    assert result["status"] == "better", result
    assert [c[c.index("-ctk") + 1] for c in asked] == ["q8_0", "f16"]  # f16 too: the model keeps its context with it
    totals = {p["job"].get("total") for _, p in found._bus.said if p["job"].get("total")}
    assert totals == {(1 + 2) * 3 * 2}  # q8_0: flash attention on; f16: on and off - each ubatch, prompt and answer
    view = lc.model_view(setup.read_text(encoding="utf-8"), "big")
    assert (view["flash_attn"], view["cache_type"], view["ubatch"], view["batch"], view["threads"]) == (
        "on", "q8_0", 2048, 2048, 16)  # fmt: skip
    assert result["before"]["tg"] == 40.0 and result["after"]["tg"] == 52.0  # the config's settings, then the new
    assert lc.backups(setup) and result["settings"]["ubatch"] == 2048
    assert hub.app.state.db.call(tuning.load_results)["big"]["status"] == "better"  # kept


def test_settings_that_do_not_load_give_the_old_config_back(hub, setup):  # noqa: F811
    before = setup.read_text(encoding="utf-8")
    found = tuner(hub, measured={"q8_0": [(512, 900, 40), (2048, 1500, 52)]}, check_ok=False)
    result = asyncio.run(found.tune("big"))
    assert result["status"] == "failed" and "out of memory" in result["error"]
    assert setup.read_text(encoding="utf-8") == before


def test_the_config_already_fastest_is_left_as_it_is(hub, setup):  # noqa: F811
    before = setup.read_text(encoding="utf-8")
    found = tuner(hub, measured={"q8_0": [(512, 900, 50), (2048, 1000, 40)]})
    result = asyncio.run(found.tune("big"))
    assert result["status"] == "same" and setup.read_text(encoding="utf-8") == before
    # within the measurement's noise is not faster (live on 2026-11-04: ubatch 1024 «won» by 0.5 % of the prompt)
    noise = asyncio.run(tuner(hub, measured={"q8_0": [(512, 2290, 59.3), (1024, 2301, 59.2)]}).tune("big"))
    assert noise["status"] == "same" and noise["after"]["ubatch"] == 512, noise
    assert setup.read_text(encoding="utf-8") == before
    prompt = asyncio.run(tuner(hub, measured={"q8_0": [(512, 900, 50), (2048, 1500, 49.5)]}).tune("big"))
    assert prompt["status"] == "better" and prompt["settings"]["ubatch"] == 2048  # as fast an answer, a faster prompt
    refused = asyncio.run(tuner(hub, measured={}).tune("fast"))  # Strata's: nothing of llama.cpp to tune
    assert refused["status"] == "failed" and "llama.cpp" in refused["error"]


def test_automatic_tuning_waits_until_no_chat_uses_a_model(hub, setup, monkeypatch):  # noqa: F811
    monkeypatch.setattr(gpu_card, "QUIET_S", 0.3)
    monkeypatch.setattr(tuning, "WAIT_S", 0.05)
    found = tuner(hub, measured={"q8_0": [(2048, 1500, 52)]})
    found._card.asked = {"chat": 1}

    async def scenario():
        found.request("big", auto=True)
        await asyncio.sleep(0.3)
        assert found.job["status"] == "waiting" and "big" not in found.results
        found._card.asked = {}
        started = time.monotonic()
        while "big" not in found.results:
            assert time.monotonic() - started < 10
            await asyncio.sleep(0.05)
        assert time.monotonic() - started >= 0.25  # still for QUIET_S first

    asyncio.run(scenario())
    assert found.results["big"]["status"] == "better"


def test_automatic_tuning_waits_while_the_graphics_card_works(hub, setup, monkeypatch):  # noqa: F811
    """Live (stage 28): after llama.cpp's update, tuning measured while the hub's «Проверить» and other programs
    used the card - they answered at 11 tok/s instead of 89, and the numbers it wrote the config by were theirs too.
    Not only chats keep it waiting: the card itself must have been still for QUIET_S."""
    monkeypatch.setattr(gpu_card, "QUIET_S", 0.3)
    monkeypatch.setattr(tuning, "WAIT_S", 0.05)
    asked = []
    found = tuner(hub, measured={"q8_0": [(2048, 1500, 52)]}, asked=asked)
    card = {"util_pct": 90}
    found._card.load = lambda: card["util_pct"]

    async def scenario():
        found.request("big", auto=True)
        await asyncio.sleep(0.6)
        assert found.job["status"] == "waiting" and "big" not in found.results  # no chat, but the card works
        card["util_pct"] = 3
        started = time.monotonic()
        while "big" not in found.results:
            assert time.monotonic() - started < 10
            await asyncio.sleep(0.05)
        assert time.monotonic() - started >= 0.25
        if sys.platform == "darwin":
            assert asked and all(1 <= int(cmd[cmd.index("-t") + 1]) <= 4 for cmd in asked)

    asyncio.run(scenario())
    assert found.results["big"]["status"] == "better"


def test_a_chat_stops_automatic_measuring_and_it_is_measured_again(hub, setup, monkeypatch):  # noqa: F811
    """A chat that starts while automatic tuning measures: the measuring stops (llama-bench let go), nothing is
    written by its numbers, and the model waits its turn again - measured once all is quiet."""
    monkeypatch.setattr(gpu_card, "QUIET_S", 0.2)
    monkeypatch.setattr(tuning, "WAIT_S", 0.05)
    before = setup.read_text(encoding="utf-8")
    runs = []

    def run(command, progress):
        runs.append(command)
        if len(runs) == 1:  # the first: a long one, until it is stopped
            deadline = time.monotonic() + 10
            while not found._halt.is_set():
                assert time.monotonic() < deadline, "the measuring was not stopped"
                time.sleep(0.02)
            return [line(True, "q8_0", 2048, 16, pp=1500)]  # what it measured before: half a pair
        return [line(True, "q8_0", 2048, 16, pp=1500), line(True, "q8_0", 2048, 16, tg=52)]

    found = tuner(hub, measured={})
    found._run = run

    async def scenario():
        found.request("big", auto=True)
        started = time.monotonic()
        while not runs:
            assert time.monotonic() - started < 10
            await asyncio.sleep(0.02)
        found._card.asked = {"chat": 1}  # a chat starts while it measures
        while found.job.get("status") != "waiting":
            assert time.monotonic() - started < 10, found.job
            await asyncio.sleep(0.02)
        assert setup.read_text(encoding="utf-8") == before and "big" not in found.results  # nothing by its numbers
        found._card.asked = {}
        while "big" not in found.results:
            assert time.monotonic() - started < 10
            await asyncio.sleep(0.05)

    asyncio.run(scenario())
    assert found.results["big"]["status"] == "better" and len(runs) >= 2


def test_what_tuning_measured_beside_a_game_is_not_kept(hub, setup, monkeypatch):  # noqa: F811
    """48.9б4: a game started while tuning measured (the quiet is looked at before it starts, 48.9б2) - tuning does
    not give way to it, and it wrote the config by numbers that were the game's too, and kept them as the model's
    result. Not now: a game on the card when it is to write, or one seen while it measured even if gone by then - it
    is stopped work: nothing written, no result, the model in the queue again as background work (the card still for
    QUIET_S). The measuring itself goes on to its end beside the game."""
    monkeypatch.setattr(gpu_card, "QUIET_S", 0.2)
    monkeypatch.setattr(tuning, "WAIT_S", 0.05)
    before = setup.read_text(encoding="utf-8")
    game, what = {"on": False}, {"game": "stays"}
    runs, stopped = [], []

    def run(command, progress):  # llama-bench: faster than the config's own settings - by its numbers it writes
        runs.append(command)
        if what["game"] == "stays":  # a game begins while it measures, and stays
            game["on"] = True
            time.sleep(0.3)
        elif what["game"] == "comes and goes":  # a game while it measures, gone before it is to write
            what["game"] = "none"
            game["on"] = True
            time.sleep(0.3)
            game["on"] = False
        stopped.append(found._halt.is_set())
        return [line(True, "q8_0", 2048, 16, pp=1500), line(True, "q8_0", 2048, 16, tg=52)]

    found = tuner(hub, measured={})
    found._run = run
    found._card.other = lambda: {"kind": "game", "name": "quest"} if game["on"] else None

    async def until(condition, what_for):
        started = time.monotonic()
        while not condition():
            assert time.monotonic() - started < 10, what_for
            await asyncio.sleep(0.02)

    async def scenario():
        found.request("big")  # by hand: no game when it begins
        await until(lambda: len(runs) == 2 and found.job.get("status") != "measuring", "the first measuring ends")
        await asyncio.sleep(0.3)
        assert setup.read_text(encoding="utf-8") == before, "the config written by numbers measured beside a game"
        assert "big" not in found.results, "a result measured beside a game kept"
        await until(lambda: found.job.get("status") == "waiting", "back in the queue")
        assert found.job.get("why") == "quiet" and not runs[2:], "measured again beside the game"
        what["game"] = "comes and goes"
        game["on"] = False  # the game closed: still for QUIET_S, it measures again
        await until(lambda: "big" in found.results, "measured in the quiet")

    asyncio.run(scenario())
    assert len(runs) == 6, "the one with a game coming and going while it measured was kept"  # two kinds of cache each
    assert len(lc.backups(setup)) == 1 and found.results["big"]["status"] == "better"  # written once: in the quiet
    assert not any(stopped), "the measuring was stopped beside the game"


async def until(condition, what_for, seconds=10.0):
    started = time.monotonic()
    while not condition():
        assert time.monotonic() - started < seconds, what_for
        await asyncio.sleep(0.02)


def test_stop_is_not_a_failure(hub, setup, tmp_path, monkeypatch):  # noqa: F811
    """0.1.15, step 3а: «Остановить» let go only the llama-bench running then - the tuning went on (the next run, the
    experts, guessing ahead), and the half of a measurement it had was kept as a failure: «Не подобрано: llama-bench не
    дал замеров» in red. Now it ends the tuning: nothing written, nothing kept - what was kept before stays -, the model
    is not measured again by itself. A real program in llama-bench's place: one line, then it measures on.
    And while the tuning only waits for the card (a chat on it): it waited on, took the card once it was still and
    fell on the queue «Остановить» emptied - the card stayed the tuning's, local chats waited for it."""
    monkeypatch.setattr(tuning, "WAIT_S", 0.05)
    bench = tmp_path / "bench.py"
    bench.write_text(f"import time\nprint({line(True, 'q8_0', 512, 16, pp=900)!r}, flush=True)\ntime.sleep(60)\n",
                     encoding="utf-8")  # fmt: skip
    before = setup.read_text(encoding="utf-8")
    runs = []
    found = tuner(hub, measured={}, space={"vram_gib": 0.1, "ram_gib": 64.0})  # q8_0 only: one run of llama-bench

    def run(command, progress):
        runs.append(command)
        return found._bench([sys.executable, str(bench), *command[1:]], progress)

    found._run = run
    earlier = {"status": "same", "at": "2026-11-15T20:00:00Z", "after": {"tg": 51.0}}
    found.results["big"] = earlier

    async def measuring():
        found.request("big")
        await until(lambda: found.job.get("done"), "the first line")
        found.cancel()
        await until(lambda: found._task.done(), "the tuning ends")
        await asyncio.sleep(0.3)

    asyncio.run(measuring())
    assert found.results["big"] == earlier, found.results["big"]
    assert "big" not in hub.app.state.db.call(tuning.load_results), "the stop kept as a result"
    assert setup.read_text(encoding="utf-8") == before and len(runs) == 1 and not found._queue
    assert found._process.poll() is not None and found._card.holder == "" and found.job["status"] == "idle"

    found = tuner(hub, measured={"q8_0": [(2048, 1500, 52)]})
    found._card.asked = {"chat": 1}  # a chat on a local model: the card is not still

    async def waiting():
        found.request("big")
        await until(lambda: found.job.get("status") == "waiting", "it waits for the card")
        said = found.cancel()
        found._card.asked = {}  # the chat ends: the card is still
        await asyncio.sleep(0.4)
        return said

    said = asyncio.run(waiting())
    assert found._card.holder == "" and found._card.free.is_set(), "the card stays the tuning's: local chats wait"
    assert said["status"] == "idle" and found.job["status"] == "idle" and "big" not in found.results

    found = tuner(hub, measured={"q8_0": [(2048, 1500, 52)]})
    found._card.asked = {"chat": 1}

    async def again():  # «Подобрать» at once after «Остановить»: not lost in the wait that was stopped
        found.request("big")
        await until(lambda: found.job.get("status") == "waiting", "it waits for the card")
        found.cancel()
        found.request("big")
        found._card.asked = {}
        await until(lambda: "big" in found.results, "measured once the card is still")

    asyncio.run(again())
    assert found.results["big"]["status"] == "better" and found._card.holder == ""


def test_a_stop_while_the_switch_is_read_ends_the_tuning_cleanly(hub, setup, monkeypatch):  # noqa: F811
    """«Стабилизация», portion 2, step 1 (found at 0.1.15 3а): automatic tuning reads the switch «Подбирать сам»
    from the database before it waits for the card - «Остановить» in that moment emptied the queue, and the tuning fell
    on it (`IndexError`): with the switch off at once; with it on once it had taken the card - and the card stayed the
    tuning's, local chats waiting for it until the hub restarted. Now the stop is seen there: nothing measured, the
    card free, the next «Подобрать» goes. The database is the hub's own; only its read is held for the moment."""
    monkeypatch.setattr(gpu_card, "QUIET_S", 0.1)
    monkeypatch.setattr(tuning, "WAIT_S", 0.05)
    reading, read = threading.Event(), threading.Event()
    switch = {"on": False}
    real = tuning.auto

    def held(conn):  # the switch read from the database - «Остановить» comes meanwhile
        reading.set()
        read.wait(5)
        return real(conn) and switch["on"]

    monkeypatch.setattr(tuning, "auto", held)
    before = setup.read_text(encoding="utf-8")
    for on in (False, True):
        setup.write_text(before, encoding="utf-8")
        switch["on"] = on
        reading.clear()
        read.clear()
        found = tuner(hub, measured={"q8_0": [(512, 900, 40), (2048, 1500, 52)]})

        async def stopped(found):
            found.request("big", auto=True)
            await until(reading.is_set, "the switch is read")
            found.cancel()
            read.set()
            await until(found._task.done, "the tuning ends")
            await asyncio.sleep(0.3)  # the switch on: it would have waited for the quiet (QUIET_S) and taken the card
            return found._task.exception()

        error = asyncio.run(stopped(found))
        assert error is None, f"the switch {'on' if on else 'off'}: the tuning fell - {error!r}"
        assert found._card.holder == "" and found._card.free.is_set(), "the card stays the tuning's: local chats wait"
        assert "big" not in found.results and found.job["status"] == "idle" and not found._queue

        async def again(found):  # «Подобрать» after it: measured
            found.request("big")
            await until(lambda: "big" in found.results, "measured by hand after the stop")

        asyncio.run(again(found))
        assert found.results["big"]["status"] == "better" and found._card.holder == ""


def test_stopped_after_its_settings_were_written_keeps_what_they_gave(hub, setup):  # noqa: F811
    """0.1.15, step 3а (the user's choice): «Остановить» once the measuring has written its settings into the config -
    while they are checked, or while the experts or guessing ahead are measured after it - keeps what they gave: the
    line says what the config has. Nothing is measured after it, and a draft model waiting to be measured is not
    deleted (`on_tuned`)."""
    found = tuner(hub, measured={"q8_0": [(512, 900, 40), (2048, 1500, 52)]})
    check = found._check

    async def stopped_meanwhile(model_id):  # «Остановить» while the new settings are checked
        found.cancel()
        return await check(model_id)

    told = []

    async def tuned(model_id, result):
        told.append(model_id)

    found._check, found.on_tuned = stopped_meanwhile, tuned
    result = asyncio.run(found.tune("big"))
    assert result["status"] == "better" and "moe" not in result and "spec" not in result, result
    assert lc.model_view(setup.read_text(encoding="utf-8"), "big")["ubatch"] == 2048
    assert hub.app.state.db.call(tuning.load_results)["big"]["status"] == "better"
    assert not told, "a draft waiting to be measured would be deleted"


def test_auto_tuning_requires_opt_in_on_mac(hub):  # noqa: F811
    assert hub.get("/v1/tune").json()["auto"] is (sys.platform != "darwin")
    assert hub.put("/v1/tune", json={"auto": True}).json()["auto"] is True


def test_the_window_asks_and_reads(hub, setup, monkeypatch):  # noqa: F811
    state = hub.get("/v1/tune").json()
    assert state["auto"] is True and state["job"]["status"] == "idle" and state["results"] == {}
    assert hub.put("/v1/tune", json={"auto": False}).json()["auto"] is False
    calls = []
    monkeypatch.setattr(hub.app.state.tuner, "request", lambda model_id, auto=False: calls.append((model_id, auto)))
    hub.post("/v1/tune/big")
    hub.post("/v1/tune/all")
    assert calls[0] == ("big", False) and {c[0] for c in calls[1:]} == {"big", "huge"}  # llama.cpp's only
    assert hub.post("/v1/tune/nope").status_code == 404


def test_a_tuning_is_asked_for_with_a_config_not_in_utf8(hub, setup, monkeypatch):  # noqa: F811
    """The audit of internal errors, part 3, step 3.6 (ВО16), the route's half: with config.yaml saved in the
    computer's own encoding «Подобрать» and «Подобрать для всех» answered 500 - the route read the file as UTF-8
    before the tuner, which says in words what is wrong with it, was asked at all. The route only looks whether the
    model is in the file: it reads it as the list does, and the tuning's own answer says the rest."""
    ansi = setup.read_text(encoding="utf-8").replace("one address for every local model",
                                                     "один адрес для всех моделей").encode("cp1251")  # fmt: skip
    setup.write_bytes(ansi)
    calls = []
    monkeypatch.setattr(hub.app.state.tuner, "request", lambda model_id, auto=False: calls.append(model_id))
    one = hub.post("/v1/tune/big")
    assert one.status_code == 200, one.text
    every = hub.post("/v1/tune/all")
    assert every.status_code == 200, every.text
    assert calls[0] == "big" and set(calls[1:]) == {"big", "huge"}
    assert hub.post("/v1/tune/nope").status_code == 404
    assert setup.read_bytes() == ansi


def test_what_an_install_added_while_it_measured_stays(hub, setup):  # noqa: F811
    """34.4 (2026-11-08, the user's config): tuning read the config before measuring and wrote its change over that
    text minutes later - three models an install had added meanwhile were gone from it (gemma4:12b, deepseek-r1:8b,
    qwen3.5:2b-bf16). It writes the file as it is when the measuring ends; a check that fails takes back only its own
    model's lines."""
    from tests.test_llama_config import ADDED

    def add(model_id):
        text = setup.read_text(encoding="utf-8")
        setup.write_text(lc.add_model(text, model_id, ADDED.replace("added", model_id)), encoding="utf-8")

    found = tuner(hub, measured={"q8_0": [(512, 900, 40), (2048, 1500, 52)]})
    measure = found._run
    found._run = lambda command, progress: (add("during") if "-ctk" in command and not found.job.get("done")
                                            else None, measure(command, progress))[1]  # fmt: skip
    assert asyncio.run(found.tune("big"))["status"] == "better"
    text = setup.read_text(encoding="utf-8")
    assert "during" in lc.model_blocks(text) and lc.model_view(text, "big")["ubatch"] == 2048

    before = setup.read_text(encoding="utf-8")  # ubatch 2048 now: 512 measures faster this time
    found = tuner(hub, measured={"q8_0": [(512, 1500, 60), (2048, 900, 40)]}, check_ok=False)
    check = found._check

    async def late(model_id):  # an install writes while the new settings are being checked
        add("late")
        return await check(model_id)

    found._check = late
    assert asyncio.run(found.tune("big"))["status"] == "failed"
    assert setup.read_text(encoding="utf-8") == lc.add_model(before, "late", ADDED.replace("added", "late"))


def test_tuning_waits_for_an_installs_trial_and_gives_way_to_one(hub, setup, monkeypatch):  # noqa: F811
    """34.4 (2026-11-08): llama-bench runs past llama-swap - it measured one model while an install's trial loaded the
    next one into llama-swap, and the memory filled up. Tuning, by hand too, waits while a trial holds the card; a
    trial that begins stops measuring (48.9б1: a trial before tuning), and it is measured again once the card is
    still. A download is not on the card (48.9б2): tuning does not wait for it."""
    monkeypatch.setattr(gpu_card, "QUIET_S", 0.2)
    monkeypatch.setattr(tuning, "WAIT_S", 0.05)
    found = tuner(hub, measured={"q8_0": [(2048, 1500, 52)]})
    card = found._card

    async def by_hand():
        assert card.try_take(TRIAL)  # an install's trial holds the card
        found.request("big")
        await asyncio.sleep(0.4)
        assert found.job["status"] == "waiting" and "big" not in found.results
        card.give(TRIAL)
        started = time.monotonic()
        while "big" not in found.results:
            assert time.monotonic() - started < 10
            await asyncio.sleep(0.05)

    asyncio.run(by_hand())
    assert found.results["big"]["status"] == "better"

    runs = []

    def run(command, progress):
        runs.append(command)
        if len(runs) == 1:  # the first: until a trial stops it
            deadline = time.monotonic() + 10
            while not found._halt.is_set():
                assert time.monotonic() < deadline, "the measuring did not give way"
                time.sleep(0.02)
            return []
        return [line(True, "q8_0", 512, 16, pp=1500), line(True, "q8_0", 512, 16, tg=60),  # 2048 is set by now
                line(True, "q8_0", 2048, 16, pp=900), line(True, "q8_0", 2048, 16, tg=40)]  # fmt: skip

    found = tuner(hub, measured={})
    found._run, card = run, found._card

    async def automatic():
        found.request("big", auto=True)
        started = time.monotonic()
        while not runs:
            assert time.monotonic() - started < 10, found.job
            await asyncio.sleep(0.02)
        while not card.try_take(TRIAL):  # the trial stops it, and takes the card once it is let go
            assert time.monotonic() - started < 10, found.job
            await asyncio.sleep(0.02)
        await asyncio.sleep(0.4)
        assert found.job["status"] == "waiting" and "big" not in found.results  # nothing by its numbers
        card.give(TRIAL)
        while "big" not in found.results:
            assert time.monotonic() - started < 10
            await asyncio.sleep(0.05)

    asyncio.run(automatic())
    assert found.results["big"]["status"] == "better" and len(runs) >= 2


def test_a_renamed_model_keeps_what_was_measured(hub, setup):  # noqa: F811
    """36.1: tuning's results are by a model's id, in memory and in the database."""
    found = tuner(hub, measured={"q8_0": [(512, 900, 40), (2048, 1500, 52)]})
    assert asyncio.run(found.tune("big"))["status"] == "better"

    async def renamed():
        await found.rename("big", "bigger")
        await found.rename("nothing", "else")  # nothing measured: nothing to move

    asyncio.run(renamed())
    assert list(found.results) == ["bigger"] and list(hub.app.state.db.call(tuning.load_results)) == ["bigger"]


# --- the write and its check are one whole (the audit of internal errors, ВО21) ---

FASTER = {"q8_0": [(512, 900, 40), (2048, 1500, 52)]}  # ubatch 2048 wins: the tuning writes it


def started_again(db_hub):
    """The next hub's tuner on the same database and file, after its start(): what it queued - asked before any of
    it began - and whether the record of an unchecked write is still kept."""
    found = tuner(db_hub, measured={})

    async def start():
        await found.start()
        queue = list(found._queue)
        await found.stop()
        return queue

    return asyncio.run(start()), db_hub.app.state.db.call(tuning.checking)


def test_the_hubs_stop_during_the_check_takes_the_settings_back_and_they_are_measured_again(hub, setup,  # noqa: F811
                                                                                             monkeypatch):  # fmt: skip
    """The audit of internal errors, part 4, step 4.5 (ВО21): the tuning wrote its settings into config.yaml and
    loaded the model to check them - minutes for a large one; «Выход» from AFO meanwhile (Tuner.stop) cancelled the
    check, and the settings stayed in the file: not checked, no result kept, the next start knew nothing of them - a
    model that did not start with them, and nobody could say why. Now the stop takes them back - the whole copy while
    the file is as the tuning left it, only the model's lines when another wrote it meanwhile -, without a word to
    llama-swap, and the next hub measures the model again: as background work, automatic or not as it was asked."""
    monkeypatch.setattr(gpu_card, "QUIET_S", 0.1)
    monkeypatch.setattr(tuning, "WAIT_S", 0.05)
    from tests.test_llama_config import ADDED

    reread = []

    async def reloaded(url, ids, context=None, **_):  # llama-swap asked whether it read the file again
        reread.append(ids)
        return True, ""

    monkeypatch.setattr(lc, "reloaded", reloaded)
    before = setup.read_text(encoding="utf-8")
    db = hub.app.state.db

    def stopped_while_checked(automatic, meanwhile=None):
        found = tuner(hub, measured=FASTER)

        async def stop():
            checking = asyncio.Event()

            async def check(model_id):  # the model loads for minutes: «Выход» comes meanwhile
                checking.set()
                await asyncio.sleep(60)
                return {"ok": True, "error": ""}

            found._check = check
            found.request("big", auto=automatic)
            await asyncio.wait_for(checking.wait(), 10)
            written = setup.read_text(encoding="utf-8")
            meanwhile and meanwhile()
            asked, began = len(reread), time.monotonic()
            await found.stop()
            return written, time.monotonic() - began, len(reread) - asked

        return asyncio.run(stop())

    written, took, asked = stopped_while_checked(False)
    assert lc.model_view(written, "big")["ubatch"] == 2048, "the check began before the settings were written"
    assert setup.read_text(encoding="utf-8") == before, "the settings written and not checked stayed in the config"
    assert took < 3 and not asked, f"the hub's stop waited for llama-swap: {took:.1f} s, asked {asked} times"
    assert "big" not in db.call(tuning.load_results)
    # the person changes the model in the file while AFO is closed: the next start measures again, puts nothing back
    edited = lc.edit(before, "big", {"context": 8192})
    setup.write_bytes(edited.encode("utf-8"))
    queue, record = started_again(hub)
    assert queue == [("big", False, True)] and record is None, (queue, record)
    assert setup.read_text(encoding="utf-8") == edited
    assert started_again(hub) == ([], None), "measured again at each start"

    def install():  # an install adds its model while the settings are checked
        text = setup.read_text(encoding="utf-8")
        setup.write_bytes(lc.add_model(text, "late", ADDED.replace("added", "late")).encode("utf-8"))

    setup.write_bytes(before.encode("utf-8"))
    stopped_while_checked(True, install)
    assert setup.read_text(encoding="utf-8") == lc.add_model(before, "late", ADDED.replace("added", "late"))
    queue, record = started_again(hub)
    assert queue == [("big", True, True)] and record is None, (queue, record)


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows makes a write wait for a reader of the file")
def test_the_hubs_stop_does_not_cut_the_tunings_write_in_half(hub, setup):  # noqa: F811
    """ВО21, the stop that comes while the write itself is going on: another program reads config.yaml (llama-swap
    rereads it; Windows then refuses to replace the file and the write waits the reader out, in its thread), and the
    tuning's task is cancelled meanwhile. A cancelled wait does not stop a thread: the stop would look at the file,
    find the old settings still there and be done - and the write would land after it, unchecked and with no record.
    The stop waits for the write to end, then takes it back. The reader is real: the file held open."""
    before = setup.read_text(encoding="utf-8")
    db = hub.app.state.db
    found = tuner(hub, measured=FASTER, space={"vram_gib": 0.1, "ram_gib": 64.0})  # q8_0 only: one run of llama-bench
    measure, check = found._run, found._check
    readers, checked = [], []

    def held(seconds):
        opened = threading.Event()

        def reader():
            with setup.open(encoding="utf-8") as file:
                file.read()
                opened.set()
                time.sleep(seconds)

        thread = threading.Thread(target=reader)
        thread.start()
        assert opened.wait(5)
        return thread

    def run(command, progress):  # the measuring ends: the write is next - a reader has the file by then
        lines = measure(command, progress)
        readers.append(held(0.6))
        return lines

    async def loaded(model_id):
        checked.append(model_id)
        return await check(model_id)

    found._run, found._check = run, loaded

    async def stop():
        found.request("big")
        await until(lambda: db.call(tuning.checking), "the write's record")
        await found.stop()

    asyncio.run(stop())
    readers[0].join()
    assert not checked, "the write was over before the stop: nothing was cut"
    assert setup.read_text(encoding="utf-8") == before, "the write landed after the hub's stop had looked at the file"
    assert not setup.with_name("config.yaml.part").exists()
    assert started_again(hub) == ([("big", False, True)], None)
    assert setup.read_text(encoding="utf-8") == before


def test_settings_a_killed_hub_left_unchecked_are_taken_back_at_the_next_start(hub, setup, caplog):  # noqa: F811
    """ВО21, the other half: a hub that was killed (or fell) while the model loaded to check the tuning's settings
    put nothing back - its record of the write, made before the write, is all that is left. The next hub takes the
    settings back by it at its start, forgets the record and measures the model again. The copy gone (ten later writes
    pushed it out), the model gone from the file: said in the log, nothing put back, nothing broken; a file that is not
    to be read: the hub starts all the same and the record waits for the next start; a model renamed meanwhile: its
    lines go back under its new name. The record is made by the tuning's own function, as it makes it before the
    check; the files and the database are real."""
    from tests.test_llama_config import ADDED

    before = setup.read_text(encoding="utf-8")
    new = lc.edit(before, "big", {"ubatch": 2048, "batch": 2048, "threads": 16})
    db = hub.app.state.db

    def killed(automatic=False):
        """The tuning's write, and no verdict after it."""
        setup.write_bytes(before.encode("utf-8"))
        return tuner(hub, measured={})._marked(setup, "big", new, automatic)

    copy = killed()
    assert setup.read_text(encoding="utf-8") == new and copy.read_text(encoding="utf-8") == before
    record = db.call(tuning.checking)
    assert (record["model_id"], record["backup"], record["automatic"]) == ("big", copy.name, False), record
    assert started_again(hub) == ([("big", False, True)], None)
    assert setup.read_text(encoding="utf-8") == before

    killed(automatic=True)  # another wrote the file since: only the model's lines go back
    setup.write_bytes(lc.add_model(new, "late", ADDED.replace("added", "late")).encode("utf-8"))
    assert started_again(hub) == ([("big", True, True)], None)
    assert setup.read_text(encoding="utf-8") == lc.add_model(before, "late", ADDED.replace("added", "late"))

    killed().unlink()  # the copy is gone: nothing to put back - said, and the model is measured again all the same
    with caplog.at_level("WARNING", logger="hub.tuning"):
        assert started_again(hub) == ([("big", False, True)], None)
    assert setup.read_text(encoding="utf-8") == new and "is gone" in caplog.text, caplog.text

    killed()  # the model taken out of the file since: nothing to put back, nothing to measure
    gone = lc.remove_model(new, "big")
    setup.write_bytes(gone.encode("utf-8"))
    assert started_again(hub) == ([], None)
    assert setup.read_text(encoding="utf-8") == gone

    killed()  # the file saved in the computer's own encoding since: the hub starts, the record waits
    ansi = new.replace("one address for every local model", "один адрес для всех моделей").encode("cp1251")
    setup.write_bytes(ansi)
    queue, record = started_again(hub)
    assert queue == [] and record and record["model_id"] == "big", (queue, record)
    assert setup.read_bytes() == ansi
    setup.write_bytes(new.encode("utf-8"))  # saved in UTF-8 again: the next start takes the settings back
    assert started_again(hub) == ([("big", False, True)], None)
    assert setup.read_text(encoding="utf-8") == before

    killed()  # the model under a new id since (36.1): the record goes with it, its lines back under the new id
    setup.write_bytes(lc.rename_model(new, "big", "bigger", "Bigger").encode("utf-8"))
    asyncio.run(tuner(hub, measured={}).rename("big", "bigger"))
    assert started_again(hub) == ([("bigger", False, True)], None)
    assert setup.read_text(encoding="utf-8") == lc.rename_model(before, "big", "bigger", "Bigger")


def held_at_guessing_ahead(found):
    """The tuning held where guessing ahead looks for the model's drafts: (it is there, let it go on)."""
    there, go = asyncio.Event(), asyncio.Event()

    async def drafts(model_id, file):
        there.set()
        await go.wait()
        return []

    found._drafts = drafts
    return there, go


def test_settings_checked_before_the_hubs_stop_are_kept_and_measured_again(hub, setup, spec_server,  # noqa: F811
                                                                           monkeypatch):  # fmt: skip
    """ВО86 (models step 8): the result was kept only at the tuning's end; «Выход» from AFO after llama-bench's
    settings were written and checked - while the experts or guessing ahead were measured - cancelled the tuning, and
    the settings stayed in config.yaml with nothing kept: the window showed the model as never tuned, and nothing
    measured it again - an install's automatic tuning was lost for good. Now the checked settings are kept at once,
    marked unfinished, and the next start measures the model again, as background work, automatic as it was asked."""
    monkeypatch.setattr(gpu_card, "QUIET_S", 0.1)
    monkeypatch.setattr(tuning, "WAIT_S", 0.05)
    found = tuner(hub, measured=FASTER)
    there, _go = held_at_guessing_ahead(found)

    async def stopped():
        found.request("big", auto=True)
        await asyncio.wait_for(there.wait(), 20)
        await found.stop()

    asyncio.run(stopped())
    assert lc.model_view(setup.read_text(encoding="utf-8"), "big")["ubatch"] == 2048  # checked: it stays
    kept = hub.app.state.db.call(tuning.load_results)
    assert "big" in kept, "the checked settings stayed in the config with nothing kept"
    assert kept["big"]["status"] == "better" and kept["big"]["settings"]["ubatch"] == 2048
    queue, record = started_again(hub)
    assert queue == [("big", True, True)] and record is None, (queue, record)


def test_a_model_renamed_while_it_is_tuned_keeps_its_result_under_the_new_id(hub, setup, spec_server):  # noqa: F811
    """ВО86 (models step 8): Ollama's own name given to a model while it was tuned (36.1, at the hub's start) moved
    what was kept to the new id, and the tuning's end kept its result under the old one - an id the config no longer
    has. Now the tuning follows the rename: its result, and its steps after it, are under the new id."""
    found = tuner(hub, measured=FASTER)
    there, go = held_at_guessing_ahead(found)
    renamed_job = []

    async def renamed():
        found.request("big")
        await asyncio.wait_for(there.wait(), 20)
        setup.write_bytes(lc.rename_model(setup.read_text(encoding="utf-8"), "big", "bigger", "Bigger").encode())
        await found.rename("big", "bigger")
        renamed_job.append(found.job.get("model_id"))  # what the window shows as being measured
        go.set()
        await asyncio.wait_for(found._task, 60)

    asyncio.run(renamed())
    assert list(found.results) == ["bigger"], list(found.results)
    assert list(hub.app.state.db.call(tuning.load_results)) == ["bigger"]
    assert found.results["bigger"]["status"] == "better" and "unfinished" not in found.results["bigger"]
    assert renamed_job == ["bigger"]


def test_a_model_that_did_not_start_is_said_returned_only_when_it_was(hub, setup):  # noqa: F811
    """ВО86 (models step 8): settings the model did not start with were said «конфиг возвращён» each time - also when
    nothing was put back: the model taken out of config.yaml meanwhile, the copy gone. Now the words say what was
    done; the file is not touched when there is nothing to put back."""
    before = setup.read_text(encoding="utf-8")
    found = tuner(hub, measured=FASTER, check_ok=False)
    assert "конфиг возвращён" in asyncio.run(found.tune("big"))["error"]
    assert setup.read_text(encoding="utf-8") == before

    async def taken_out(model_id):  # the model is taken out of the file while it loads
        setup.write_bytes(lc.remove_model(setup.read_text(encoding="utf-8"), model_id).encode())
        return {"ok": False, "error": "out of memory"}

    found = tuner(hub, measured=FASTER)
    found._check = taken_out
    error = asyncio.run(found.tune("big"))["error"]
    assert "возвращать нечего" in error and "конфиг возвращён" not in error, error
    assert "big" not in lc.model_blocks(setup.read_text(encoding="utf-8"))

    setup.write_bytes(before.encode())

    async def copy_gone(model_id):  # the copy of the file as it was is gone while the model loads
        lc.backups(setup)[-1].unlink()
        return {"ok": False, "error": "out of memory"}

    found = tuner(hub, measured=FASTER)
    found._check = copy_gone
    error = asyncio.run(found.tune("big"))["error"]
    assert "не возвращены" in error and "конфиг возвращён" not in error, error
    assert lc.model_view(setup.read_text(encoding="utf-8"), "big")["ubatch"] == 2048  # what was written stays

    setup.write_bytes(before.encode())

    async def put_back(model_id):  # ВО86 б: the copy's lines put back by another (by hand) while the model loads
        setup.write_bytes(lc.backups(setup)[-1].read_bytes())
        return {"ok": False, "error": "out of memory"}

    found = tuner(hub, measured=FASTER)
    found._check = put_back
    error = asyncio.run(found.tune("big"))["error"]
    assert "прежние настройки уже на месте" in error and "не возвращены" not in error, error  # the old code: «не …»
    assert setup.read_text(encoding="utf-8") == before


# --- guessing ahead, measured by llama-server itself (42.4) ---

SERVER = r'''"""A stand-in llama-server (42.4): says its --help; else serves /health (503 while «loading») and
answers with llama.cpp's timings - its speed by --spec-type, and by -ngl when it is not all the layers; by where the
experts are (44.2: «now», «layersN», «all», «cache») when speeds.json says. Each launch and each request are written
down beside it; served.txt - what it did, when (a test that fails shows it: GitHub's Mac, M1.7)."""
import json, os, pathlib, socketserver, sys, time
from http.server import BaseHTTPRequestHandler, HTTPServer

here = pathlib.Path(__file__).parent
args = sys.argv[1:]
if "--help" in args:
    sys.stdout.write((here / "help.txt").read_text(encoding="utf-8"))
    sys.exit(0)


def said(what):
    with open(here / "served.txt", "a", encoding="utf-8") as f:
        f.write(f"{time.time():.2f} {os.getpid()} {what}\n")


said("started")
with open(here / "launches.txt", "a", encoding="utf-8") as f:
    f.write(json.dumps(args) + "\n")
how = json.loads((here / "speeds.json").read_text(encoding="utf-8"))


def flag(name, default=None):
    return args[args.index(name) + 1] if name in args else default


kind = flag("--spec-type", "none")
if kind in how.get("crash", []):
    print("common_speculative_init: speculative decoding not supported by this context", flush=True)
    sys.exit(1)
speed = how["fewer"] if flag("-ngl", "99") != "99" else how["speeds"][kind]
reads = 1000.0
experts = ("cache" if flag("--moe-cache-mib") else "all") if "--cpu-moe" in args else \
    "layers" + flag("-ncmoe") if "-ncmoe" in args else "now"
if experts in how.get("moe", {}):
    speed, reads = how["moe"][experts]
rejected = kind in how.get("rejects", [])  # as llama.cpp with a draft of another vocabulary: on without guessing
if rejected:
    print("0.05.726.435 E spec common_specu: the target and draft vocabs are not compatible", flush=True)
started = time.monotonic()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        ready = time.monotonic() - started > how.get("load_s", 0.3)
        said(f"GET {self.path} {200 if ready else 503}")
        self._send(200 if ready else 503, {"status": "ok"} if ready else {"error": {"message": "Loading model"}})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        with open(here / "asked.txt", "a", encoding="utf-8") as f:
            f.write(json.dumps(body) + "\n")
        drafted = 0 if kind == "none" or rejected else 100
        self._send(200, {"choices": [{"message": {"content": "ok"}}],
                         "timings": {"predicted_per_second": speed, "prompt_per_second": reads, "draft_n": drafted,
                                     "draft_n_accepted": int(drafted * how.get("accepted", 0.7))}})


class Server(HTTPServer):
    def server_bind(self):  # not HTTPServer's: it asks socket.getfqdn, a lookup in the network - on GitHub's Mac
        socketserver.TCPServer.server_bind(self)  # it held the start past the tests' waiting (M1.7)
        self.server_name, self.server_port = self.server_address[:2]


server = Server(("127.0.0.1", int(flag("--port"))), Handler)
said(f"listening at {server.server_address}")
server.serve_forever()
'''


@pytest.fixture
def spec_server(setup, tmp_path, monkeypatch):
    """The config's llama-server is a stand-in that runs (a .cmd: Windows starts it as a program) with b11899's
    --help; a draft model's file beside the model's. One that does not answer fails its test in 20 s - not the
    whole run after the hub's ten minutes; what it did is shown with the test (GitHub's Mac, M1.7)."""
    from tests.test_llama_config import HELP

    monkeypatch.setattr(tuning, "SERVE_TIMEOUT_S", 20.0)
    folder = tmp_path / "llama.cpp"
    (folder / "server.py").write_text(SERVER, encoding="utf-8")
    (folder / "help.txt").write_text(HELP, encoding="utf-8")
    speeds(folder, {"none": 40.0, "ngram-mod": 44.0, "draft-simple": 60.0}, fewer=50.0)
    server = runs_python(folder, "llama-server", "server.py")
    text = setup.read_text(encoding="utf-8").replace(
        f'"{(folder / "llama-server.exe").as_posix()}"', f'"{server.as_posix()}"')  # fmt: skip
    setup.write_text(text, encoding="utf-8")
    keys = {"general.architecture": "tiny", "tiny.block_count": 4, "tiny.context_length": 65536,
            "tiny.embedding_length": 128, "tiny.attention.head_count": 2,
            "tiny.attention.head_count_kv": 1}  # fmt: skip
    gguf(tmp_path / "draft.gguf", keys)
    yield folder
    served = folder / "served.txt"
    if served.exists():  # pytest shows it with a test that failed
        print("the stand-in llama-server:", *served.read_text(encoding="utf-8").splitlines()[-60:], sep="\n")


def speeds(folder, by_kind, *, fewer=0.0, crash=(), rejects=(), load_s=0.3, moe=None):
    """How fast the stand-in llama-server answers: by --spec-type; with fewer layers on the card; which kinds of
    guessing it cannot start with; which it starts with but guesses nothing (llama.cpp with a draft of another
    vocabulary); how long it «loads the model»; `moe` - by where the experts are, [answer, reading] (44.2)."""
    (folder / "speeds.json").write_text(json.dumps({"speeds": by_kind, "fewer": fewer, "crash": list(crash),
                                                    "rejects": list(rejects), "load_s": load_s, "moe": moe or {}}),
                                        encoding="utf-8")  # fmt: skip


def listening(port):
    with socket.socket() as probe:
        probe.settimeout(0.5)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def test_guessing_ahead_is_measured_by_llama_server_itself(hub, setup, spec_server):  # noqa: F811
    """42.4: llama-bench has no draft model, so guessing ahead is measured by llama-server of the config's build:
    the model's own command as the config would have it (its macros in, a port of the measuring's own, past
    llama-swap), each answer's tokens a second from llama.cpp's own timings, at the model's own sampling; then the
    server is let go - its port free, no program left (a .cmd's child too)."""
    text = setup.read_text(encoding="utf-8")
    build = lc.server_flags(program_file(spec_server, "llama-server"))
    port = tuning.free_port()
    argv = tuning.spec_command(text, "big", {"spec_type": "ngram-mod"}, build, port)
    assert argv[0] == program_file(spec_server, "llama-server").as_posix()
    assert argv[argv.index("-m") + 1].endswith("big.gguf")
    assert argv[argv.index("--port") + 1] == str(port) and argv[argv.index("--spec-type") + 1] == "ngram-mod"
    assert "-c" in argv and "--mmproj" in argv  # the model as it runs: its context, its vision projector

    found = tuner(hub, measured={})
    measured = found._serve(argv, port, {"temperature": 0.3, "top_k": 20})
    assert measured == {"tg": 44.0, "accepted": 0.7}
    asked = [json.loads(line) for line in (spec_server / "asked.txt").read_text(encoding="utf-8").splitlines()]
    assert len(asked) == 1 + len(tuning.SPEC_PROMPTS)  # a short warm-up first: not counted
    assert all(a["temperature"] == 0.3 and a["top_k"] == 20 and a["seed"] == tuning.SEED for a in asked)
    assert {a["max_tokens"] for a in asked[1:]} == {tuning.SPEC_TOKENS} and not any(a.get("stream") for a in asked)
    assert not listening(port)  # let go

    speeds(spec_server, {}, crash=["draft-simple"])
    port = tuning.free_port()
    crashed = tuning.spec_command(text, "big", {"spec_type": "draft-simple", "draft_model": "D:/d.gguf"}, build, port)
    with pytest.raises(tuning.TuneError, match="not supported by this context"):  # its own words, from its log
        found._serve(crashed, port, {})


def test_what_guessing_ahead_is_measured(tmp_path):
    """42.4 (the user's word, 2026-11-13): without guessing, ngram (it takes no memory), and the draft model -
    beside the model as it is, or, when it does not fit so, wholly on the graphics card and as few of the model's
    layers fewer as it needs; the context is not made smaller by itself - what the draft lacks and the context it
    would fit with go to the window."""
    from tests.test_llama_config import HELP

    build = lc.parse_help(HELP)
    info = {"architecture": "qwen3", "layers": 36, "kv_layers": 36, "kv_heads": 8, "key_length": 128,
            "value_length": 128, "context_trained": 40960, "size_bytes": int(4.7 * 1024**3)}  # fmt: skip
    draft = {"path": tmp_path / "draft.gguf", "info": {**info, "layers": 28, "kv_layers": 28,
                                                        "size_bytes": int(0.6 * 1024**3)}}  # fmt: skip
    view = {"context": 32768, "gpu_layers": "all", "cache_type": "q8_0"}
    roomy, short = tuning.spec_variants(view, info, {"vram_gib": 15.0}, build, [draft])
    assert [v["name"] for v in roomy] == ["none", "ngram", "draft"] and short == {}
    assert roomy[1]["changes"] == {"spec_type": "ngram-mod"} and roomy[0]["changes"] == {"spec_type": "none"}
    assert roomy[2]["changes"] == {"spec_type": "draft-simple", "draft_model": str(tmp_path / "draft.gguf"),
                                   "draft_gpu_layers": "all", "draft_cache_type": "q8_0"}  # fmt: skip
    tight, short = tuning.spec_variants(view, info, {"vram_gib": 10.2}, build, [draft])  # 7,9 + 2,8 > 10,2
    assert [v["name"] for v in tight] == ["none", "ngram", "draft_fewer"]
    fewer = tight[2]["changes"]["gpu_layers"]
    assert 30 <= fewer < 36 and tight[2]["changes"]["draft_gpu_layers"] == "all"
    assert short == {"short_gb": 0.4, "context": 16384}  # 16 thousand tokens and the draft fits
    alone, short = tuning.spec_variants(view, info, {"vram_gib": 15.0}, build, [])  # no draft for it
    assert [v["name"] for v in alone] == ["none", "ngram"] and short == {}
    placed, _ = tuning.spec_variants({**view, "gpu_layers": "auto"}, info, {"vram_gib": 10.0}, build, [draft])
    assert [v["name"] for v in placed] == ["none", "ngram", "draft"]  # llama.cpp's --fit places them itself
    old = lc.parse_help(HELP.replace(",ngram-mod", ""))  # a build without ngram-mod
    assert tuning.spec_variants(view, info, {"vram_gib": 15.0}, old, [])[0][1]["changes"] == {
        "spec_type": "ngram-simple"}  # fmt: skip


def launched(folder):
    """The kinds of guessing each launch of the stand-in llama-server was started with."""
    launches = [json.loads(line) for line in (folder / "launches.txt").read_text(encoding="utf-8").splitlines()]
    return [a[a.index("--spec-type") + 1] if "--spec-type" in a else "none" for a in launches]


def test_the_fastest_guessing_ahead_goes_into_the_config_and_is_checked(hub, setup, spec_server):  # noqa: F811
    """42.4: after llama-bench's settings - guessing ahead: none, ngram and the draft model measured by llama-server
    at the model's own sampling; the fastest by more than 3 % is written in the build's names and checked by loading
    the model; measured again, it stays; within the noise - guessing goes off."""
    hub.app.state.db.call(lambda conn: model_settings.save(conn, "llama-swap/big", {"params": {"temperature": 0.2}},
                                                           by="test"))  # fmt: skip
    draft = setup.parent / "draft.gguf"
    result = asyncio.run(tuner(hub, measured={"q8_0": [(512, 900, 40)]}, draft=draft).tune("big"))
    assert result["status"] == "same"  # llama-bench: the config's own settings are the fastest
    spec = result["spec"]
    assert (spec["status"], spec["kind"], spec["spec_type"], spec["before"], spec["after"], spec["accepted"]) == (
        "better", "draft", "draft-simple", 40.0, 60.0, 0.7)  # fmt: skip
    assert [m["name"] for m in spec["measured"]] == ["none", "ngram", "draft"] and spec["draft"] == "draft.gguf"
    assert launched(spec_server) == ["none", "ngram-mod", "draft-simple"] and spec["short"] == {}
    asked = [json.loads(line) for line in (spec_server / "asked.txt").read_text(encoding="utf-8").splitlines()]
    assert {a["temperature"] for a in asked} == {0.2}  # the model's own sampling
    assert lc.model_view(setup.read_text(encoding="utf-8"), "big")["spec"] == {
        "type": "draft-simple", "draft": draft.as_posix(), "draft_gpu_layers": "all", "draft_max": 0,
        "draft_cache_type": "q8_0"}  # fmt: skip
    assert hub.app.state.db.call(tuning.load_results)["big"]["spec"]["kind"] == "draft"  # kept

    written = setup.read_text(encoding="utf-8")
    again = asyncio.run(tuner(hub, measured={"q8_0": [(512, 900, 40)]}, draft=draft).tune("big"))
    assert again["spec"]["status"] == "same" and setup.read_text(encoding="utf-8") == written

    speeds(spec_server, {"none": 40.0, "ngram-mod": 41.0, "draft-simple": 41.1})  # within the measurement's noise
    off = asyncio.run(tuner(hub, measured={"q8_0": [(512, 900, 40)]}, draft=draft).tune("big"))
    assert (off["spec"]["status"], off["spec"]["kind"]) == ("better", "none")
    assert lc.model_view(setup.read_text(encoding="utf-8"), "big")["spec"]["type"] == ""
    assert "draft" not in setup.read_text(encoding="utf-8").split('"big"')[1].split('"huge"')[0]


def test_guessing_ahead_that_does_not_start_is_passed_over_or_taken_back(hub, setup, spec_server):  # noqa: F811
    """42.4: a kind of guessing llama-server cannot start with in the measuring («speculative decoding not supported
    by this context») is passed over; one that starts there but not in llama-swap - the check finds it, the model's
    lines come back, and what llama-bench wrote stays. A build that knows no guessing - nothing measured."""
    draft = setup.parent / "draft.gguf"
    speeds(spec_server, {"none": 40.0, "ngram-mod": 44.0}, crash=["draft-simple"])
    passed = asyncio.run(tuner(hub, measured={"q8_0": [(512, 900, 40)]}, draft=draft).tune("big"))
    spec = passed["spec"]
    assert spec["kind"] == "ngram" and "not supported" in spec["measured"][2]["error"]
    assert lc.model_view(setup.read_text(encoding="utf-8"), "big")["spec"]["type"] == "ngram-mod"

    speeds(spec_server, {"none": 40.0, "ngram-mod": 40.0, "draft-simple": 60.0})
    before = setup.read_text(encoding="utf-8")
    refused = asyncio.run(tuner(hub, measured={"q8_0": [(512, 900, 40), (2048, 1500, 52)]}, draft=draft,
                                refuse_draft=True).tune("big"))  # fmt: skip
    assert refused["status"] == "better" and refused["spec"]["status"] == "failed"  # llama-bench's change stays
    assert "конфиг возвращён" in refused["spec"]["error"]
    now = lc.model_view(setup.read_text(encoding="utf-8"), "big")
    assert now["ubatch"] == 2048 and now["spec"] == lc.model_view(before, "big")["spec"]  # its own lines back

    knows = "-m,    --model FNAME                    model path to load\n"  # and no guessing ahead
    (spec_server / "help.txt").write_text(knows, encoding="utf-8")
    server = program_file(spec_server, "llama-server")  # another build: its --help is read anew
    changed = f"{server.read_text(encoding='utf-8')}{REMARK} a build that knows no guessing\n"
    server.write_text(changed, encoding="utf-8")
    old = asyncio.run(tuner(hub, measured={"q8_0": [(512, 900, 40)]}, draft=draft).tune("big"))
    assert old["spec"] == {"status": "unsupported",  # 12д: where the build that can is got - its folder has no number
                           "advice": "обновите движок в «Первом запуске»"}  # fmt: skip


def test_a_draft_llama_cpp_does_not_take_is_not_measured(hub, setup, spec_server):  # noqa: F811
    """42.7 (the live check, 2026-11-13): llama-server with a draft of another vocabulary says so in its log («the
    target and draft vocabs are not compatible») and goes on without guessing - the draft held in the video memory all
    the same (0.9 GB for Qwen3.5 0.8B). Its speed is the model's own and the noise (+2.5 % that day, against 3 %):
    nothing guessed is not a measurement - passed over with llama.cpp's words, never written."""
    draft = setup.parent / "draft.gguf"
    before = lc.model_view(setup.read_text(encoding="utf-8"), "big")["spec"]
    speeds(spec_server, {"none": 40.0, "ngram-mod": 40.5, "draft-simple": 43.0}, rejects=["draft-simple"])
    result = asyncio.run(tuner(hub, measured={"q8_0": [(512, 900, 40)]}, draft=draft).tune("big"))
    spec = result["spec"]
    assert spec["kind"] == "none" and [m["name"] for m in spec["measured"]] == ["none", "ngram", "draft"]
    assert "tg" not in spec["measured"][2] and "vocabs are not compatible" in spec["measured"][2]["error"]
    assert lc.model_view(setup.read_text(encoding="utf-8"), "big")["spec"] == before  # nothing written


def test_tuning_by_hand_waits_for_the_card_and_gives_way_to_a_chat(hub, setup, spec_server, monkeypatch):  # noqa: F811
    """42.4: «Подобрать» by hand measured beside a game or another program's work (their numbers in it), and a chat
    that began while llama-server measured put a second model on the card. By hand too, it waits for the card to be
    quiet, and a chat stops it - llama-server let go - and it is measured again after, once the card is still."""
    monkeypatch.setattr(tuning, "WAIT_S", 0.05)
    monkeypatch.setattr(gpu_card, "QUIET_S", 0.2)
    speeds(spec_server, {"none": 40.0, "ngram-mod": 44.0}, load_s=1.5)
    found = tuner(hub, measured={"q8_0": [(512, 900, 40)]})
    card = {"util_pct": 90}
    found._card.load = lambda: card["util_pct"]

    async def scenario():
        found.request("big")
        await asyncio.sleep(0.4)
        assert found.job["status"] == "waiting" and not (spec_server / "launches.txt").exists()
        card["util_pct"] = 2
        started = time.monotonic()
        while not (spec_server / "launches.txt").exists():
            assert time.monotonic() - started < 20, found.job
            await asyncio.sleep(0.05)
        found._card.asked = {"chat": 1}  # a chat begins while llama-server loads
        while found.job.get("status") != "waiting":
            assert time.monotonic() - started < 20, found.job
            await asyncio.sleep(0.05)
        assert "big" not in found.results and not stand_ins(spec_server)  # nothing by its numbers, it let go
        found._card.asked = {}
        while "big" not in found.results:
            assert time.monotonic() - started < 30, found.job
            await asyncio.sleep(0.05)

    asyncio.run(scenario())
    assert found.results["big"]["spec"]["kind"] == "ngram"


def stand_ins(folder: Path):
    """The stand-in llama-servers of this test still running: `spec_server`'s llama.cpp/server.py in `folder` (the
    fixture's) - not any program whose script is a server.py (the person's E:\\…\\app\\server.py was taken for one,
    0.1.18.1), nor another run's stand-in (two runs at once, the small leftovers Т3)."""
    alive = []
    for process in psutil.process_iter(["cmdline"]):
        with contextlib.suppress(psutil.Error, TypeError):
            if any(_stand_in(part, folder) for part in process.info["cmdline"] or []):
                alive.append(process.pid)
    return alive


def _stand_in(part: str, folder: Path) -> bool:
    path = Path(part.strip('"'))
    return path.name == "server.py" and path.parent.name == "llama.cpp" and path.parent == folder


def test_a_stand_in_of_another_run_is_not_this_tests(tmp_path):
    """The small leftovers, Т3 (V9): `stand_ins` took every llama.cpp/server.py under any pytest folder, and the
    tuning's test flickered while another run of the tests went at the same time - its stand-ins counted. Only the
    test's own folder counts now. A real program as the other run's stand-in."""
    other = tmp_path / "other-run" / "llama.cpp"
    other.mkdir(parents=True)
    (other / "server.py").write_bytes(b"import time\nprint('up', flush=True)\ntime.sleep(60)\n")
    python = getattr(sys, "_base_executable", None) or sys.executable
    program = subprocess.Popen([python, str(other / "server.py")], stdout=subprocess.PIPE)
    try:
        assert program.stdout.readline().strip() == b"up"
        assert program.pid in stand_ins(other)  # it is seen where it is
        assert not stand_ins(tmp_path / "mine" / "llama.cpp")  # the old code: another run's stand-in counted
    finally:
        program.kill()
        program.wait()
        program.stdout.close()


# --- where a Mixture-of-Experts model's experts go, measured by llama-server itself (44.2) ---

ROOM = {"vram_gib": 15.0, "ram_gib": 60.0}  # a 16 GB card less the desktop's share
WHOLE = {"gpu_layers": "all", "cpu_moe": False, "n_cpu_moe": 0, "moe_cache_mib": 0}


def test_where_the_experts_are_measured(tmp_path):
    """44.2: a Mixture-of-Experts model that does not fit on the card whole - Qwen3-30B-A3B's 17,3 GB on a 16 GB
    card: its command's own placement first (llama.cpp's --fit after an install); the experts of the fewest first
    layers in RAM with which the rest fits, and of three layers more; every expert in RAM and a cache of them as large
    as the room leaves. Nothing for a model that fits whole or has no experts; no cache without a build that has it,
    nor experts past the RAM there is; a placement the command has already is not measured twice."""
    from tests.test_llama_config import HELP, MOE, MOE_CACHE_HELP, moe_tensors

    build = lc.parse_help(HELP)
    info = tuning.model_info(gguf(tmp_path / "moe.gguf", MOE, moe_tensors()))
    view = {"context": 32768, "gpu_layers": "auto", "cache_type": "q8_0", "cpu_moe": False, "n_cpu_moe": 0,
            "moe_cache_mib": 0}  # fmt: skip
    found = tuning.moe_variants(view, info, ROOM, build)
    assert [v["name"] for v in found] == ["now", "layers", "layers_more", "cache"] and found[0]["changes"] == {}
    assert [v["changes"] for v in found[1:]] == [{**WHOLE, "n_cpu_moe": 14}, {**WHOLE, "n_cpu_moe": 17},
                                                 {**WHOLE, "cpu_moe": True, "moe_cache_mib": 11776}]  # fmt: skip
    assert tuning.moe_variants(view, info, {"vram_gib": 24.0, "ram_gib": 60.0}, build) == []  # it fits whole
    held = {**view, "gpu_layers": "all", "cpu_moe": True}  # fits whole, its experts kept in RAM by hand
    assert [v["name"] for v in tuning.moe_variants(held, info, {"vram_gib": 24.0}, build)] == ["now", "card"]
    older = lc.parse_help(HELP.replace(MOE_CACHE_HELP, ""))
    assert [v["name"] for v in tuning.moe_variants(view, info, ROOM, older)] == ["now", "layers", "layers_more"]
    little = tuning.moe_variants(view, info, {**ROOM, "ram_gib": 8.0}, build)  # every expert: 16,3 GB of RAM
    assert [v["name"] for v in little] == ["now", "layers", "layers_more"]
    placed = {**view, "gpu_layers": "all", "n_cpu_moe": 14}  # tuned before
    assert [v["name"] for v in tuning.moe_variants(placed, info, ROOM, build)] == ["now", "layers_more", "cache"]
    assert tuning.moe_variants(view, {**info, "expert_bytes": []}, ROOM, build) == []
    # a Mac's chip (M2.2): the experts on the processor take the same RAM - nothing to gain, nothing measured
    assert tuning.moe_variants(view, info, {**ROOM, "ram_gib": 0.0, "unified": True}, build) == []

    # the pick: an answer faster by more than 3 %, its reading of a long question at most 10 % slower
    now = {"name": "now", "tg": 40.0, "pp": 1400.0}
    assert tuning.moe_choice([now, {"name": "layers", "tg": 41.0, "pp": 1500.0}])["name"] == "now"  # noise
    assert tuning.moe_choice([now, {"name": "layers", "tg": 44.0, "pp": 1300.0},
                              {"name": "cache", "tg": 46.0, "pp": 900.0}])["name"] == "layers"  # fmt: skip
    assert tuning.moe_choice([{"name": "now", "error": "out of memory"}, {"name": "layers", "tg": 30.0}])["name"] == (
        "layers")  # fmt: skip


def placements(folder):
    """Where each launch of the stand-in llama-server kept the experts (44.2)."""
    out = []
    for line in (folder / "launches.txt").read_text(encoding="utf-8").splitlines():
        args = json.loads(line)
        if "--cpu-moe" in args:
            out.append("cache" if "--moe-cache-mib" in args else "all")
        else:
            out.append("layers" + args[args.index("-ncmoe") + 1] if "-ncmoe" in args else "now")
    return out


def test_the_experts_go_where_the_model_answers_fastest(hub, setup, spec_server):  # noqa: F811
    """44.2: after llama-bench's settings, each placement of the experts is measured by llama-server itself - its
    answers and its reading of a long question; the fastest answer by more than 3 % is written and checked, unless it
    reads more than 10 % slower than the command's own; guessing ahead is measured after, with it. Within the noise
    nothing is written; a model without experts has no such step."""
    from tests.test_llama_config import MOE, moe_tensors

    text = setup.read_text(encoding="utf-8")
    dense = asyncio.run(tuner(hub, measured={"q8_0": [(512, 900, 40)]}).tune("big"))
    assert "moe" not in dense and dense["spec"]["kind"] == "ngram"
    gguf(setup.parent / "big.gguf", MOE, moe_tensors())  # Qwen3-30B-A3B's header: 17,3 GB by its table
    fit = lc.edit(text, "big", {"gpu_layers": "auto"})  # as an install leaves it: llama.cpp's --fit

    def tune(by_place):
        setup.write_text(fit, encoding="utf-8")
        (spec_server / "launches.txt").unlink(missing_ok=True)
        (spec_server / "asked.txt").unlink(missing_ok=True)
        speeds(spec_server, {"none": 40.0, "ngram-mod": 40.0}, moe=by_place)
        return asyncio.run(tuner(hub, measured={"q8_0": [(512, 900, 40)]}, space=ROOM).tune("big"))

    result = tune({"now": [40.0, 1400.0], "layers14": [44.0, 1380.0], "layers17": [42.0, 1300.0],
                   "cache": [36.0, 900.0]})  # fmt: skip
    moe = result["moe"]
    assert (moe["status"], moe["kind"], moe["before"], moe["after"]) == (
        "better", "layers", {"tg": 40.0, "pp": 1400.0}, {"tg": 44.0, "pp": 1380.0})  # fmt: skip
    assert [m["name"] for m in moe["measured"]] == ["now", "layers", "layers_more", "cache"]
    assert moe["placed"] == {**WHOLE, "n_cpu_moe": 14}  # 44.5: the window tells it while the command keeps it
    view = lc.model_view(setup.read_text(encoding="utf-8"), "big")
    assert (view["gpu_layers"], view["n_cpu_moe"], view["cpu_moe"], view["moe_cache_mib"]) == ("all", 14, False, 0)
    assert "--fit" not in setup.read_text(encoding="utf-8").split('"big"')[1].split('"huge"')[0]
    # guessing ahead after, with the experts where they were written
    assert placements(spec_server) == ["now", "layers14", "layers17", "cache", "layers14", "layers14"]
    asked = [json.loads(line) for line in (spec_server / "asked.txt").read_text(encoding="utf-8").splitlines()]
    long = [a for a in asked if a["messages"][0]["content"] == tuning.LONG_PROMPT]
    assert len(long) == 4 and {a["max_tokens"] for a in long} == {1}  # a long question read by each placement
    assert hub.app.state.db.call(tuning.load_results)["big"]["moe"]["kind"] == "layers"  # kept

    slower = tune({"now": [40.0, 1400.0], "layers14": [44.0, 1000.0], "layers17": [43.5, 1350.0],
                   "cache": [36.0, 900.0]})  # fmt: skip
    assert slower["moe"]["kind"] == "layers_more"  # 14 layers answer faster but read 29 % slower
    assert lc.model_view(setup.read_text(encoding="utf-8"), "big")["n_cpu_moe"] == 17

    same = tune({"now": [40.0, 1400.0], "layers14": [41.0, 1400.0], "layers17": [40.5, 1400.0],
                 "cache": [30.0, 800.0]})  # fmt: skip
    assert (same["moe"]["status"], same["moe"]["kind"]) == ("same", "now")
    assert same["moe"]["placed"] == {**WHOLE, "gpu_layers": "auto"}
    assert lc.model_view(setup.read_text(encoding="utf-8"), "big")["gpu_layers"] == "auto"


def test_a_model_with_a_layer_of_its_own_guesses_ahead_with_it(hub, setup, spec_server):  # noqa: F811
    """44.3: a model trained with layers that guess the next words (MTP: the header's nextn_predict_layers - GLM,
    DeepSeek, Qwen3.5) guesses ahead with them - llama.cpp's draft-mtp, no file of its own: measured after ngram and
    before a draft model, written without -md. A build without draft-mtp, or a model without the layer - not
    measured; a layer llama.cpp starts with but guesses nothing with is not a measurement (42.7)."""
    from tests.test_llama_config import HELP

    build = lc.parse_help(HELP)
    info = {"architecture": "glm4moe", "layers": 47, "kv_layers": 47, "kv_heads": 8, "key_length": 128,
            "value_length": 128, "context_trained": 131072, "size_bytes": int(4.7 * 1024**3),
            "mtp_layers": 1}  # fmt: skip
    draft = {"path": setup.parent / "draft.gguf", "info": {**info, "layers": 28, "kv_layers": 28, "mtp_layers": 0,
                                                            "size_bytes": int(0.6 * 1024**3)}}  # fmt: skip
    view = {"context": 32768, "gpu_layers": "all", "cache_type": "q8_0"}
    found, _ = tuning.spec_variants(view, info, {"vram_gib": 15.0}, build, [draft])
    assert [v["name"] for v in found] == ["none", "ngram", "mtp", "draft"]
    assert found[2]["changes"] == {"spec_type": "draft-mtp"}
    old = lc.parse_help(HELP.replace(",draft-mtp", ""))
    assert [v["name"] for v in tuning.spec_variants(view, info, {"vram_gib": 15.0}, old, [])[0]] == ["none", "ngram"]
    plain = tuning.spec_variants(view, {**info, "mtp_layers": 0}, {"vram_gib": 15.0}, build, [])[0]
    assert [v["name"] for v in plain] == ["none", "ngram"]

    keys = {"general.architecture": "tiny", "tiny.block_count": 8, "tiny.context_length": 65536,
            "tiny.embedding_length": 256, "tiny.attention.head_count": 4, "tiny.attention.head_count_kv": 2,
            "tiny.nextn_predict_layers": 1}  # fmt: skip
    gguf(setup.parent / "big.gguf", keys)
    speeds(spec_server, {"none": 40.0, "ngram-mod": 41.0, "draft-mtp": 52.0})
    result = asyncio.run(tuner(hub, measured={"q8_0": [(512, 900, 40)]}).tune("big"))
    spec = result["spec"]
    assert (spec["status"], spec["kind"], spec["spec_type"], spec["after"]) == ("better", "mtp", "draft-mtp", 52.0)
    assert launched(spec_server) == ["none", "ngram-mod", "draft-mtp"]
    written = lc.model_view(setup.read_text(encoding="utf-8"), "big")["spec"]
    assert (written["type"], written["draft"]) == ("draft-mtp", "")  # the model's own layer: no file

    speeds(spec_server, {"none": 40.0, "ngram-mod": 40.5, "draft-mtp": 43.0}, rejects=["draft-mtp"])
    nothing = asyncio.run(tuner(hub, measured={"q8_0": [(512, 900, 40)]}).tune("big"))["spec"]
    assert nothing["kind"] == "none" and "tg" not in nothing["measured"][2]
    assert "MTP" in nothing["measured"][2]["error"]


def test_a_draft_made_for_its_model_guesses_its_own_way(hub, setup, spec_server):  # noqa: F811
    """44.4: a DFlash or EAGLE-3 draft is made for one model - converted with its tokenizer and embeddings - and
    guesses its own way: llama.cpp's draft-dflash and draft-eagle3, the kind by the draft's header (its
    general.architecture, as b11899 names them); a build that does not know the kind - not measured. Written with
    its kind and its file."""
    from tests.test_llama_config import HELP

    build = lc.parse_help(HELP)
    info = {"architecture": "qwen35moe", "layers": 40, "kv_layers": 10, "kv_heads": 2, "key_length": 256,
            "value_length": 256, "context_trained": 262144, "size_bytes": 9 * 1024**3}  # fmt: skip
    small = {**info, "layers": 5, "kv_layers": 5, "size_bytes": int(0.9 * 1024**3)}
    view = {"context": 32768, "gpu_layers": "all", "cache_type": "q8_0"}
    for arch, kind in (("dflash", "draft-dflash"), ("eagle3", "draft-eagle3"), ("qwen3", "draft-simple")):
        draft = {"path": setup.parent / "draft.gguf", "info": {**small, "architecture": arch}}
        found, _ = tuning.spec_variants(view, info, {"vram_gib": 15.0}, build, [draft])
        assert [v["name"] for v in found] == ["none", "ngram", "draft"] and found[2]["changes"]["spec_type"] == kind
    old = lc.parse_help(HELP.replace(",draft-dflash", ""))
    dflash = {"path": setup.parent / "draft.gguf", "info": {**small, "architecture": "dflash"}}
    assert [v["name"] for v in tuning.spec_variants(view, info, {"vram_gib": 15.0}, old, [dflash])[0]] == [
        "none", "ngram"]  # fmt: skip

    keys = {"general.architecture": "dflash", "dflash.block_count": 5, "dflash.context_length": 65536,
            "dflash.embedding_length": 128, "dflash.attention.head_count": 2,
            "dflash.attention.head_count_kv": 1}  # fmt: skip
    gguf(setup.parent / "draft.gguf", keys)
    speeds(spec_server, {"none": 40.0, "ngram-mod": 41.0, "draft-dflash": 70.0})
    result = asyncio.run(tuner(hub, measured={"q8_0": [(512, 900, 40)]}, draft=setup.parent / "draft.gguf").tune("big"))
    spec = result["spec"]
    assert (spec["status"], spec["kind"], spec["spec_type"], spec["after"]) == ("better", "draft", "draft-dflash", 70.0)
    assert launched(spec_server) == ["none", "ngram-mod", "draft-dflash"]
    written = lc.model_view(setup.read_text(encoding="utf-8"), "big")["spec"]
    assert written["type"] == "draft-dflash" and written["draft"].endswith("draft.gguf")


def test_an_mtp_head_of_its_own_file_guesses_ahead(hub, setup, spec_server):  # noqa: F811
    """44.7: a model without layers that guess ahead may have them in a file of their own (ggml-org's
    `mtp-<model>.gguf`, its header with one block more and only that block's tensors) - its draft for draft-mtp:
    measured with `-md`, the head's memory its one block and its one layer's KV cache; written with its file. A whole
    small model with such a layer of its own (a Qwen3.5 family's draft) stays draft-simple."""
    from tests.test_llama_config import F32, HELP, gguf

    build = lc.parse_help(HELP)
    info = {"architecture": "qwen35moe", "layers": 40, "kv_layers": 10, "kv_heads": 2, "key_length": 256,
            "value_length": 256, "context_trained": 262144, "size_bytes": 9 * 1024**3, "mtp_layers": 0}  # fmt: skip
    head = {**info, "layers": 41, "kv_layers": 1, "mtp_layers": 1, "mtp_head": True, "size_bytes": 2 * 1024**3}
    view = {"context": 32768, "gpu_layers": "all", "cache_type": "q8_0"}
    found, _ = tuning.spec_variants(view, info, {"vram_gib": 15.0}, build, [{"path": setup.parent / "h.gguf",
                                                                             "info": head}])  # fmt: skip
    assert [v["name"] for v in found] == ["none", "ngram", "draft"]
    assert found[2]["changes"]["spec_type"] == "draft-mtp" and found[2]["changes"]["draft_model"].endswith("h.gguf")
    small = {**info, "layers": 24, "kv_layers": 6, "mtp_layers": 1, "size_bytes": 1024**3}  # a whole model
    plain = tuning.spec_variants(view, info, {"vram_gib": 15.0}, build, [{"path": setup.parent / "s.gguf",
                                                                          "info": small}])[0]  # fmt: skip
    assert plain[2]["changes"]["spec_type"] == "draft-simple"
    old = lc.parse_help(HELP.replace(",draft-mtp", ""))
    assert [v["name"] for v in tuning.spec_variants(view, info, {"vram_gib": 15.0}, old, [{
        "path": setup.parent / "h.gguf", "info": head}])[0]] == ["none", "ngram"]  # fmt: skip

    keys = {"general.architecture": "tiny", "tiny.block_count": 9, "tiny.context_length": 65536,
            "tiny.embedding_length": 256, "tiny.attention.head_count": 4, "tiny.attention.head_count_kv": 2,
            "tiny.nextn_predict_layers": 1}  # fmt: skip
    file = gguf(setup.parent / "mtp-big.gguf", keys, [("token_embd.weight", (256, 3), F32),
                                                      ("blk.8.nextn.eh_proj.weight", (512, 256), F32)])  # fmt: skip
    speeds(spec_server, {"none": 40.0, "ngram-mod": 41.0, "draft-mtp": 58.0})
    result = asyncio.run(tuner(hub, measured={"q8_0": [(512, 900, 40)]}, draft=file).tune("big"))
    spec = result["spec"]
    assert (spec["status"], spec["kind"], spec["spec_type"], spec["after"]) == ("better", "draft", "draft-mtp", 58.0)
    assert launched(spec_server) == ["none", "ngram-mod", "draft-mtp"] and spec["draft"] == "mtp-big.gguf"
    written = lc.model_view(setup.read_text(encoding="utf-8"), "big")["spec"]
    assert written["type"] == "draft-mtp" and written["draft"].endswith("mtp-big.gguf")


def test_a_draft_beside_a_moe_model_takes_the_room_of_its_experts():
    """44.9 (the live check 44.6, Qwen3.6-35B-A3B on 16 GB): a draft that does not fit beside a Mixture-of-Experts
    model as it is placed gets its room from the experts of a few more layers in RAM, not from whole layers of the
    model - the MTP head 120 tok/s so against 70 with five layers off the card, DFlash 128 against 118. The fewest
    more that let it fit; all the experts in RAM already, or a model without experts - fewer layers, as before."""
    from tests.test_llama_config import HELP

    build = lc.parse_help(HELP)
    gib = 1024**3
    info = {"architecture": "qwen35moe", "layers": 40, "kv_layers": 10, "kv_heads": 2, "key_length": 256,
            "value_length": 256, "context_trained": 262144, "size_bytes": int(19.1 * gib), "mtp_layers": 0,
            "experts": 256, "experts_used": 8, "expert_bytes": [int(0.45 * gib)] * 40}  # fmt: skip
    small = {**info, "architecture": "dflash", "layers": 6, "kv_layers": 6, "size_bytes": int(0.4 * gib)}
    small.pop("expert_bytes")
    flash = {"path": Path("dflash-big.gguf"), "info": small}
    view = {"context": 32768, "gpu_layers": "all", "cache_type": "q8_0", "n_cpu_moe": 13, "cpu_moe": False}

    def need(n, draft=None):
        load = {"info": small, "gpu_layers": "all", "cache_type": "q8_0"} if draft else None
        return estimate(info, context=32768, cache_type="q8_0", gpu_layers="all", draft=load,
                        moe={"all": False, "layers": n, "cache_mib": 0})["vram_gb"]  # fmt: skip

    room = need(13) + 0.3  # the model fits as it is; with the draft it does not
    found, short = tuning.spec_variants(view, info, {"vram_gib": room}, build, [flash])
    fewest = next(n for n in range(14, 40) if need(n, flash) <= room)
    assert [v["name"] for v in found] == ["none", "ngram", "draft_experts"] and fewest > 14
    assert found[2]["changes"]["n_cpu_moe"] == fewest and "gpu_layers" not in found[2]["changes"]
    assert found[2]["draft"] == "dflash-big.gguf" and short["short_gb"] > 0  # as the model is now, it lacks room
    held = {**view, "cpu_moe": True, "n_cpu_moe": 0}  # all the experts in RAM already: fewer layers
    assert tuning.spec_variants(held, info, {"vram_gib": need(40) + 0.3}, build, [flash])[0][2]["name"] == (
        "draft_fewer")  # fmt: skip
    mac = {"vram_gib": room, "ram_gib": 0.0, "unified": True}  # a Mac's chip (M2.2): no experts kept apart
    assert tuning.spec_variants(view, info, mac, build, [flash])[0][2]["name"] == "draft_fewer"
    dense = {key: value for key, value in info.items() if key not in ("experts", "expert_bytes")}
    assert tuning.spec_variants({**view, "n_cpu_moe": 0}, dense, {"vram_gib": 17.0}, build, [flash])[0][2]["name"] == (
        "draft_fewer")  # fmt: skip


def test_each_draft_made_for_the_model_is_measured(hub, setup, spec_server):  # noqa: F811
    """44.8: ggml-org puts a DFlash draft and an MTP head beside the model - which guesses better on this computer
    only measuring says: each one is measured, the smaller first (a costlier one wins only by more than CLOSE), and
    the fastest is written. A draft that does not fit as the model is placed - the least it lacks goes to the window,
    while none fits."""
    from tests.test_llama_config import F32, HELP

    build = lc.parse_help(HELP)
    info = {"architecture": "qwen35moe", "layers": 40, "kv_layers": 10, "kv_heads": 2, "key_length": 256,
            "value_length": 256, "context_trained": 262144, "size_bytes": 9 * 1024**3, "mtp_layers": 0}  # fmt: skip
    head = {"path": setup.parent / "mtp-big.gguf", "info": {**info, "layers": 41, "kv_layers": 1, "mtp_layers": 1,
                                                             "mtp_head": True, "size_bytes": 2 * 1024**3}}  # fmt: skip
    small = {**info, "architecture": "dflash", "layers": 6, "kv_layers": 6, "size_bytes": 1024**3 // 2}
    flash = {"path": setup.parent / "dflash-big.gguf", "info": small}
    view = {"context": 32768, "gpu_layers": "all", "cache_type": "q8_0"}
    found, short = tuning.spec_variants(view, info, {"vram_gib": 15.0}, build, [head, flash])
    assert [(v["name"], v["changes"]["spec_type"], v.get("draft")) for v in found] == [
        ("none", "none", None), ("ngram", "ngram-mod", None), ("draft", "draft-dflash", "dflash-big.gguf"),
        ("draft", "draft-mtp", "mtp-big.gguf")] and short == {}  # fmt: skip
    tight, short = tuning.spec_variants(view, info, {"vram_gib": 11.5}, build, [head, flash])
    placed = [(v["name"], v.get("draft")) for v in tight][2:]
    assert placed == [("draft", "dflash-big.gguf"), ("draft_fewer", "mtp-big.gguf")] and short == {}
    none_fit, short = tuning.spec_variants(view, info, {"vram_gib": 10.2}, build, [head, flash])
    assert [v["name"] for v in none_fit] == ["none", "ngram", "draft_fewer", "draft_fewer"]
    alone = tuning.spec_variants(view, info, {"vram_gib": 10.2}, build, [flash])[1]
    assert short == alone and alone["short_gb"] > 0  # DFlash's: it lacks the least

    keys = {"general.architecture": "tiny", "tiny.block_count": 9, "tiny.context_length": 65536,
            "tiny.embedding_length": 256, "tiny.attention.head_count": 4,
            "tiny.attention.head_count_kv": 2}  # fmt: skip
    gguf(setup.parent / "dflash-big.gguf", {**keys, "general.architecture": "dflash", "dflash.block_count": 5})
    gguf(setup.parent / "mtp-big.gguf", {**keys, "tiny.nextn_predict_layers": 1}, [
        ("token_embd.weight", (256, 3), F32), ("blk.8.nextn.eh_proj.weight", (512, 256), F32)])  # fmt: skip
    speeds(spec_server, {"none": 40.0, "ngram-mod": 41.0, "draft-dflash": 66.0, "draft-mtp": 58.0})
    files = [setup.parent / "mtp-big.gguf", setup.parent / "dflash-big.gguf"]
    result = asyncio.run(tuner(hub, measured={"q8_0": [(512, 900, 40)]}, draft=files).tune("big"))
    spec = result["spec"]
    assert launched(spec_server) == ["none", "ngram-mod", "draft-dflash", "draft-mtp"]
    assert (spec["kind"], spec["spec_type"], spec["draft"], spec["after"]) == ("draft", "draft-dflash",
                                                                               "dflash-big.gguf", 66.0)  # fmt: skip
    assert [m.get("draft") for m in spec["measured"]] == [None, None, "dflash-big.gguf", "mtp-big.gguf"]
    written = lc.model_view(setup.read_text(encoding="utf-8"), "big")["spec"]
    assert written["type"] == "draft-dflash" and written["draft"].endswith("dflash-big.gguf")

    # measured again with nothing found: the command's own draft, as before 44.8; with the head found - both
    speeds(spec_server, {"none": 40.0, "ngram-mod": 41.0, "draft-dflash": 66.0, "draft-mtp": 75.0})
    again = asyncio.run(tuner(hub, measured={"q8_0": [(512, 900, 40)]}, draft=files[:1]).tune("big"))["spec"]
    assert [m.get("draft") for m in again["measured"]][2:] == ["dflash-big.gguf", "mtp-big.gguf"]
    assert (again["spec_type"], again["draft"]) == ("draft-mtp", "mtp-big.gguf")


def real_bench(found, program):
    """A real program in llama-bench's place, asked as llama-bench is."""
    found._run = lambda command, progress: found._bench([sys.executable, str(program), *command[1:]], progress)
    return found


def test_what_the_build_lacks_points_to_the_build_that_has_it(tmp_path, monkeypatch):
    """0.1.16, step 12д (the user's word, 2026-11-17): a llama.cpp build without what the tuning or a setting needs
    (llama-bench beside it, guessing ahead, the experts' cache) is said with the button that helps: older than the
    checked build - «Обновить движок» to the checked one; the checked one or newer - «Поставить самую новую»; a build
    whose number is not known - the wizard, as before. Real files: the build's folder says which it is."""
    from hub import engines

    monkeypatch.setattr(engines, "LLAMA_TAG", "b100")
    knows = lc.parse_help("-m,    --model FNAME                    model path to load\n")  # no guessing, no MoE cache

    def config(folder):
        server = tmp_path / "llama.cpp" / folder / "llama-server.exe"
        server.parent.mkdir(parents=True, exist_ok=True)
        for file in (server, server.parent / "ggml-cuda.dll"):
            file.write_bytes(b"MZ")
        return f"""macros:
  llama_server: '"{server.as_posix()}"'
models:
  "a":
    cmd: |
      ${{llama_server}} -m a.gguf
      --port ${{PORT}}
"""  # fmt: skip

    newest = "нужна версия движка новее: «Поставить самую новую» в «Первом запуске»"
    for folder, words in (("b90-cuda-13", "поставьте проверенную версию движка: «Обновить движок» в «Первом "
                                          "запуске»"), ("b100-cuda-13", newest), ("b120-cuda-13", newest),
                          ("my-own", "обновите движок в «Первом запуске»")):  # fmt: skip
        text = config(folder)
        with pytest.raises(tuning.TuneError) as bench:
            tuning.bench_path(text)
        assert str(bench.value).endswith(" — " + words), (folder, str(bench.value))  # the old code: «обновите…»
        for change in ({"spec_type": "ngram-mod"}, {"moe_cache_mib": 512}):
            with pytest.raises(lc.ConfigError) as setting:
                lc.edit(text, "a", change, build=knows)
            assert str(setting.value).endswith(" — " + words), (folder, change, str(setting.value))
        assert engines.advice(lc.server_of(text)) == words


def test_llama_bench_failing_on_one_cache_measures_the_other(hub, setup, tmp_path):  # noqa: F811
    """«Стабилизация», portion 2, step 2 (found at 0.1.15 3б): llama-bench is run once for each kind of the
    conversation's memory (q8_0, then f16) - it fell on the first without a line, and the second was not run: the
    whole of llama-bench's measuring was a failure. Now one kind falling is its own: the other is measured, and its
    fastest settings are written. Both falling - the first one's words, as before. A real program in llama-bench's
    place, falling on q8_0 only."""
    bench = tmp_path / "bench.py"
    measured = [line(True, "f16", 512, 16, pp=900), line(True, "f16", 512, 16, tg=40),
                line(True, "f16", 2048, 16, pp=1500), line(True, "f16", 2048, 16, tg=52)]  # fmt: skip
    bench.write_text("import sys\nargs = sys.argv[1:]\n"
                     "if args[args.index('-ctk') + 1] == 'q8_0':\n"
                     "    print('main: error: failed to create context with model', file=sys.stderr)\n"
                     "    sys.exit(1)\n"
                     f"for text in {measured!r}:\n    print(text, flush=True)\n", encoding="utf-8")  # fmt: skip
    asked = []
    found = real_bench(tuner(hub, measured={}), bench)
    run = found._run
    found._run = lambda command, progress: (asked.append(command[command.index("-ctk") + 1]), run(command, progress))[1]
    result = asyncio.run(found.tune("big"))
    assert asked == ["q8_0", "f16"], "llama-bench was not run for f16 after q8_0 fell"
    assert result["status"] == "better", result
    view = lc.model_view(setup.read_text(encoding="utf-8"), "big")
    assert (view["cache_type"], view["ubatch"]) == ("f16", 2048)

    bench.write_text("import sys\nprint('main: error: failed to load model', file=sys.stderr)\nsys.exit(1)\n",
                     encoding="utf-8")  # fmt: skip
    asked.clear()
    fell = asyncio.run(found.tune("big"))  # the config's own type first now: f16
    assert sorted(asked) == ["f16", "q8_0"] and fell["status"] == "failed" and "failed to load model" in fell["error"]


def test_llama_bench_failing_does_not_cancel_the_drafts_measuring(hub, setup, spec_server, tmp_path):  # noqa: F811
    """0.1.15, step 3б: llama-bench gave no measurements or fell - the tuning ended there, and guessing ahead with the
    draft model «Ускорить» had downloaded was not measured (the draft was deleted after it). Now llama-bench's failure
    is its own - the window says it -, and the draft is measured all the same, with the config's settings; llama-bench
    missing beside llama-server too. A real program in llama-bench's place."""
    draft, bench = setup.parent / "draft.gguf", tmp_path / "bench.py"
    before = setup.read_text(encoding="utf-8")
    fell = "import sys\nprint('main: error: failed to load model', file=sys.stderr)\nsys.exit(1)\n"
    for program, error in (("print('llama-bench: no test was run')\n", "не дал замеров"),
                           (fell, "failed to load model"), (None, "нет llama-bench")):  # fmt: skip
        setup.write_text(before, encoding="utf-8")
        (spec_server / "launches.txt").unlink(missing_ok=True)
        if program is None:
            (spec_server / tuning.BENCH).unlink()
        else:
            bench.write_text(program, encoding="utf-8")
        result = asyncio.run(real_bench(tuner(hub, measured={}, draft=draft), bench).tune("big"))
        assert result["status"] == "failed" and error in result["error"], result
        assert "spec" in result, f"{error}: the tuning ended at llama-bench - the draft was not measured"
        assert launched(spec_server) == ["none", "ngram-mod", "draft-simple"]
        assert (result["spec"]["status"], result["spec"]["kind"]) == ("better", "draft")
        now, then = lc.model_view(setup.read_text(encoding="utf-8"), "big"), lc.model_view(before, "big")
        assert now["spec"]["draft"] == draft.as_posix()  # the draft written
        assert [now[k] for k in ("flash_attn", "cache_type", "ubatch")] == [
            then[k] for k in ("flash_attn", "cache_type", "ubatch")]  # fmt: skip
        assert hub.app.state.db.call(tuning.load_results)["big"]["spec"]["kind"] == "draft"


def test_settings_that_do_not_start_leave_the_rest_measured(hub, setup, spec_server):  # noqa: F811
    """«Стабилизация», portion 2, step 3 (found at 0.1.15 3б): the settings llama-bench found did not start the model -
    the config came back, and the tuning ended there: guessing ahead with the draft «Ускорить» brought was not
    measured. Now it is llama-bench's own failure, as llama-bench falling is (0.1.15 3б): the window says it, and the
    rest is measured with the config's settings. The model taken out of the config while llama-bench measured still
    ends the tuning: there is nothing to measure. The config's llama-server - a stand-in program that runs."""
    draft = setup.parent / "draft.gguf"
    before = setup.read_text(encoding="utf-8")
    faster = {"q8_0": [(512, 900, 40), (2048, 1500, 52)]}  # llama-bench: ubatch 2048, faster than the config's own
    found = tuner(hub, measured=faster, draft=draft)

    async def check(model_id):  # the model does not start with llama-bench's ubatch 2048, starts with the rest
        ok = lc.model_view(lc.config_path().read_text(encoding="utf-8"), model_id)["ubatch"] != 2048
        return {"ok": ok, "error": "" if ok else "out of memory", "seconds": 3.0}

    found._check = check
    result = asyncio.run(found.tune("big"))
    assert result["status"] == "failed" and "out of memory" in result["error"], result
    assert "spec" in result, "the settings did not start - the tuning ended, the draft was not measured"
    assert launched(spec_server) == ["none", "ngram-mod", "draft-simple"]
    assert (result["spec"]["status"], result["spec"]["kind"]) == ("better", "draft")
    now, then = lc.model_view(setup.read_text(encoding="utf-8"), "big"), lc.model_view(before, "big")
    assert now["spec"]["draft"] == draft.as_posix() and now["ubatch"] == then["ubatch"]  # its own back, the draft in
    assert hub.app.state.db.call(tuning.load_results)["big"]["spec"]["kind"] == "draft"

    setup.write_text(before, encoding="utf-8")
    (spec_server / "launches.txt").unlink()
    found = tuner(hub, measured=faster, draft=draft)
    measure = found._run

    def taken_out(command, progress):  # the person removes the model while llama-bench measures
        text = setup.read_text(encoding="utf-8")
        if "big" in lc.model_blocks(text):
            setup.write_text(lc.remove_model(text, "big"), encoding="utf-8")
        return measure(command, progress)

    found._run = taken_out
    gone = asyncio.run(found.tune("big"))
    assert gone["status"] == "failed" and "убрали из config.yaml" in gone["error"] and "spec" not in gone, gone
    assert not (spec_server / "launches.txt").exists(), "guessing ahead measured for a model taken out"


def test_a_draft_goes_only_once_measured_to_its_end_without_a_gain(hub, setup, spec_server, monkeypatch):  # noqa: F811
    """0.1.15, step 3б (the user's word): the draft model «Ускорить» downloaded is deleted in one case only - its
    measuring went to its end and it gave no gain. Its file stays, waiting, when llama-bench failed or was stopped
    (its settings did not load too), when the draft's own measuring failed or was stopped, when a chat or a game
    stopped the tuning; «Ускорить» again takes it from the disk, downloading nothing. On the old code a failure
    anywhere deleted it unmeasured. The hub's own installer keeps the drafts (42.5)."""
    monkeypatch.setattr(tuning, "WAIT_S", 0.05)
    installer = hub.app.state.installer
    draft = setup.parent / "draft.gguf"
    entry = {"repo": "test/Draft-GGUF", "file": "draft.gguf", "sha256": "", "size": draft.stat().st_size,
             "name": "Draft", "revision": "main"}  # fmt: skip
    installer._drafts[str(draft)] = {**{k: entry[k] for k in ("repo", "file", "sha256", "size")}, "waiting": ["big"]}

    async def download(*_):
        raise AssertionError("«Ускорить» downloaded the draft anew")

    monkeypatch.setattr(installer, "_download_draft", download)
    before = setup.read_text(encoding="utf-8")

    def tuned(**kw):  # the drafts as the hub has them: found by its installer, told to it after the tuning
        found = tuner(hub, **kw)
        found._drafts = lambda model_id, file: asyncio.to_thread(hub.portal.call, installer.draft_paths, model_id, file)
        found.on_tuned = lambda model_id, result: asyncio.to_thread(hub.portal.call, installer.tuned, model_id, result)
        return found

    def stays(why):
        assert draft.exists(), f"{why}: the draft deleted"
        assert hub.portal.call(installer.draft_paths, "big", draft) == [draft], f"{why}: it waits no more"
        hub.portal.call(installer._fetch_one_draft, "big", entry)  # «Ускорить» again: the one on the disk
        assert hub.portal.call(installer.draft_paths, "big", draft) == [draft]
        setup.write_text(before, encoding="utf-8")

    async def during_the_draft(found, act):  # while llama-server measures the draft - the third of three
        tuning_ = asyncio.create_task(found.tune("big"))
        await until(lambda: found.job.get("step") == "spec" and found.job.get("done") == 2, "the draft measured", 30)
        act()
        return await tuning_

    faster = {"q8_0": [(512, 900, 40), (2048, 1500, 52)]}  # llama-bench: faster than the config's own - written
    failed = asyncio.run(tuned(measured=faster, check_ok=False).tune("big"))
    # its settings did not load: the draft measured all the same (portion 2, step 3) - and did not load either
    assert failed["status"] == "failed" and failed["spec"]["status"] == "failed", failed
    stays("llama-bench's settings did not load")

    found = tuned(measured=faster)

    def stopped(command, progress):  # «Остановить» while llama-bench measures
        found.cancel()
        return []

    found._run = stopped
    assert asyncio.run(found.tune("big"))["status"] == "stopped"
    stays("llama-bench stopped")

    speeds(spec_server, {"none": 40.0, "ngram-mod": 44.0}, crash=["draft-simple"])
    crashed = asyncio.run(tuned(measured={}).tune("big"))  # llama-bench gave nothing, the draft's llama-server fell
    assert crashed["status"] == "failed" and crashed["spec"]["kind"] == "ngram"
    assert "not supported" in crashed["spec"]["measured"][2]["error"]
    stays("the draft's measuring failed")

    speeds(spec_server, {"none": 40.0, "ngram-mod": 44.0, "draft-simple": 41.0}, load_s=1.0)  # no gain, if measured
    found = tuned(measured={"q8_0": [(512, 900, 40)]})
    assert asyncio.run(during_the_draft(found, found.cancel))["status"] == "same"  # llama-bench's, kept (3а)
    stays("the draft's measuring stopped")
    found = tuned(measured={"q8_0": [(512, 900, 40)]})
    assert asyncio.run(during_the_draft(found, lambda: setattr(found._card, "asked", {"chat": 1})))["status"] == (
        "halted")  # fmt: skip
    stays("a chat stopped the tuning")
    found = tuned(measured={"q8_0": [(512, 900, 40)]})
    game = {"kind": "game", "name": "x"}
    assert asyncio.run(during_the_draft(found, lambda: setattr(found._card, "other", lambda: game)))["status"] == (
        "halted")  # fmt: skip
    stays("a game came while the draft was measured")

    speeds(spec_server, {"none": 40.0, "ngram-mod": 44.0, "draft-simple": 41.0})
    gone = asyncio.run(tuned(measured={}).tune("big"))  # llama-bench gave nothing; the draft measured, no gain
    assert gone["spec"]["kind"] == "ngram" and gone["spec"]["measured"][2]["tg"] == 41.0
    assert not draft.exists() and hub.portal.call(installer.draft_paths, "big", draft) == []


def test_a_draft_that_helped_stays_after_guessing_ahead_is_taken_off(hub, setup, spec_server):  # noqa: F811
    """«Стабилизация», portion 2, step 4 (found at 0.1.15 3в): a draft that helped - measured to its end, written into
    the model's command by its tuning - was deleted at the end of the next tuning once the person took guessing ahead
    off («Снять ускорение»): no command named it, nobody waited for it; «Ускорить» downloaded it again. Against the
    user's word at 3б: a draft goes only once measured to its end without a gain. Now it stays while the model it
    helped is in the config; that model removed - the next tuning's end takes it away. The hub's own installer keeps
    the drafts, «Снять ускорение» is the window's request, the config's llama-server a stand-in program that runs."""
    installer = hub.app.state.installer
    draft = setup.parent / "draft.gguf"
    record = {"repo": "test/Draft-GGUF", "file": "draft.gguf", "sha256": "", "size": draft.stat().st_size}
    installer._drafts[str(draft)] = {**record, "waiting": ["big"]}

    def tuned():  # the drafts as the hub has them: found by its installer, told to it after the tuning
        found = tuner(hub, measured={"q8_0": [(512, 900, 40)]})
        found._drafts = lambda model_id, file: asyncio.to_thread(hub.portal.call, installer.draft_paths, model_id, file)
        found.on_tuned = lambda model_id, result: asyncio.to_thread(hub.portal.call, installer.tuned, model_id, result)
        return found

    helped = asyncio.run(tuned().tune("big"))
    assert (helped["spec"]["status"], helped["spec"]["kind"]) == ("better", "draft"), helped
    assert draft.exists() and lc.model_view(setup.read_text(encoding="utf-8"), "big")["spec"]["draft"]
    off = hub.put("/v1/llama/models/big", json={"changes": {"spec_type": "none"}})  # «Снять ускорение»
    assert off.status_code == 200, off.text
    assert not lc.model_view(setup.read_text(encoding="utf-8"), "big")["spec"]["draft"]
    again = asyncio.run(tuned().tune("big"))  # the next tuning: measured to its end, nobody waits for the draft
    assert "spec" in again and again["spec"]["kind"] != "draft", again
    assert draft.exists(), "the draft that helped deleted after «Снять ускорение»"
    assert str(draft) in installer._drafts

    removed = lc.remove_model(setup.read_text(encoding="utf-8"), "big")
    setup.write_text(removed, encoding="utf-8")  # the model it helped is gone
    hub.portal.call(installer.prune_drafts)  # as at the end of the next tuning
    assert not draft.exists() and str(draft) not in installer._drafts


def test_the_measuring_says_how_much_there_is_before_its_first_line(hub, setup, spec_server, tmp_path,  # noqa: F811
                                                                     monkeypatch):  # fmt: skip
    """0.1.15, step 4: the window said «Меряю: 0 из ?» for minutes - llama-bench loads the model before its first
    line, and the hub told the window how many measurements there are only with that line. Now it says it before
    llama-bench starts, with the step and when this measuring began - each measuring its own (the user's choice: the
    time of the measuring going on, not of the whole tuning); while llama-bench is silent the window hears it again
    every TICK_S, so its «идёт N мин» goes on. A real program in llama-bench's place: silent a while, then its lines."""
    from app.ui import model_setup as ms

    monkeypatch.setattr(tuning, "TICK_S", 0.1, raising=False)  # the old hub has no such tick
    monkeypatch.setattr(tuning, "WAIT_S", 0.05)
    lines = [line(True, "q8_0", ub, 16, **kw) for ub in tuning.UBATCHES for kw in ({"pp": 900 + ub}, {"tg": 40.0})]
    bench = tmp_path / "bench.py"
    bench.write_text(f"import time\ntime.sleep(0.8)\nfor text in {lines!r}:\n    print(text, flush=True)\n",
                     encoding="utf-8")  # fmt: skip
    found = tuner(hub, measured={}, space={"vram_gib": 0.1, "ram_gib": 64.0})  # q8_0 only: one run, 6 lines
    said, marks = found._bus.said, {}

    def run(command, progress):
        marks["started"] = len(said)  # llama-bench starts: not a line of it yet

        def counted():
            marks.setdefault("first", len(said))
            progress()

        return found._bench([sys.executable, str(bench), *command[1:]], counted)

    found._run = run
    began = time.time()
    result = asyncio.run(found.tune("big"))
    jobs = [payload["job"] for kind, payload in said if kind == "tune.changed"]
    told = jobs[: marks["started"]]
    assert any(job.get("total") == 6 and job.get("done") == 0 for job in told), told  # the old hub: 0 till a line
    bench_job = next(job for job in told if job.get("total") == 6)
    assert bench_job["step"] == "bench" and began <= bench_job["since"] <= time.time()
    silent = jobs[marks["started"] : marks["first"]]
    assert len(silent) >= 2, "the window not told again while llama-bench was silent"
    assert all(job["done"] == 0 and job["since"] == bench_job["since"] for job in silent), silent
    guessing = [job for job in jobs if job.get("step") == "spec" and job.get("status") == "measuring"]
    assert guessing and guessing[0]["since"] > bench_job["since"], "guessing ahead counted from llama-bench's start"
    assert {job["since"] for job in guessing} == {guessing[0]["since"]}
    for job in jobs:
        assert "?" not in ms.tune_text({"job": job, "results": {}}, "big"), job
    assert result["status"] in ("better", "same") and "spec" in result


def test_a_command_afo_does_not_read_ends_its_tuning_in_words(hub, setup, monkeypatch):  # noqa: F811
    """The audit of internal errors, part 3, step 3.6 (ВО16): `-ngl all` in the model's command - b11899 takes the
    word - was an `int("all")` in the tuning's worker task, which catches only its own kinds of failure: the task
    died, the job stayed «measuring» for good, the card stayed the tuning's, and «Подобрать» for that model was never
    taken again. The same with `-c 32k` and a config saved not in UTF-8. Now `all` is read and measured as 99 layers;
    a number the hub does not read, or a file it cannot read whole, ends that model's tuning «не вышло» in words, not a
    byte of the file changed - and any other failure of one model does too: the queue goes on, the next «Подобрать» is
    taken. The config is a file on the disk; llama-bench and the check are the stand-ins of this file's tests."""
    monkeypatch.setattr(tuning, "WAIT_S", 0.05)
    good = setup.read_text(encoding="utf-8")
    numbers = {"q8_0": [(512, 900, 40), (2048, 1500, 52)]}

    async def asked(found, *models):
        """«Подобрать» for each, to the queue's end: the worker's task does not fall, the card is free again."""
        for model in models:
            found.request(model)
        await until(lambda: found._task.done(), "the tuning ends", 30.0)
        await asyncio.sleep(0.1)
        error = found._task.exception()
        assert error is None, f"the tuning's task fell: {error!r}"
        assert found.job["status"] == "idle" and not found._queue and found._card.holder == "", found.job

    commands = []
    found = tuner(hub, measured=numbers, asked=commands)
    setup.write_bytes(good.replace("-ngl 99", "-ngl all").encode())
    asyncio.run(asked(found, "big"))
    assert found.results["big"]["status"] == "better", found.results["big"]
    assert commands and all(c[c.index("-ngl") + 1] == "99" for c in commands)  # all the layers, as llama-bench takes
    written = setup.read_text(encoding="utf-8")
    assert "-ngl all -fa on -c 32768" in written and "-ngl 99" not in written  # the word stays as the person wrote it
    assert lc.model_view(written, "big")["ubatch"] == 2048 and "as_written" not in lc.model_view(written, "big")

    async def then_again(found, bad):
        setup.write_bytes(bad)
        copies = lc.backups(setup)
        await asked(found, "big")
        first = dict(found.results.get("big") or {})
        assert setup.read_bytes() == bad and lc.backups(setup) == copies, "the tuning wrote a file it did not read"
        setup.write_bytes(good.encode())  # the person corrects the file
        await asked(found, "big")  # and «Подобрать» is taken
        return first, found.results["big"]

    first, second = asyncio.run(then_again(tuner(hub, measured=numbers), good.replace("-c 32768", "-c 32k").encode()))
    assert first["status"] == "failed" and "-c 32k" in first["error"], first
    assert second["status"] == "better", second
    ansi = good.replace("one address for every local model", "один адрес для всех моделей").encode("cp1251")
    first, second = asyncio.run(then_again(tuner(hub, measured=numbers), ansi))
    assert first["status"] == "failed" and "UTF-8" in first["error"], first
    assert second["status"] == "better", second

    def broken(command, progress):  # a failure nobody foresaw, in llama-bench's place
        raise RuntimeError("the reader of llama-bench broke")

    found = tuner(hub, measured=numbers)
    found._run = broken
    setup.write_bytes(good.encode())
    asyncio.run(asked(found, "big", "huge"))
    assert found.results["big"]["status"] == "failed" and "the reader of llama-bench broke" in found.results["big"][
        "error"], found.results["big"]  # fmt: skip
    assert found.results["huge"]["status"] == "failed" and "huge.gguf" in found.results["huge"]["error"]  # the next one
    assert hub.app.state.db.call(tuning.load_results)["big"]["status"] == "failed"  # kept: the window says why


def test_a_step_that_falls_as_nobody_foresaw_keeps_what_the_steps_before_gave(hub, setup, spec_server):  # noqa: F811
    """The audit of internal errors, part 3, step 3.6 (ВО16), the other half: a failure of a kind the tuning does not
    know, in a step after llama-bench's settings were written, ended the worker's task as well - and nothing said that
    the config had been changed. Each step's failure is its own, this one too: what llama-bench gave is kept and said,
    the step says in words what broke."""
    found = tuner(hub, measured={"q8_0": [(512, 900, 40), (2048, 1500, 52)]})

    async def lost(model_id, file):
        raise RuntimeError("the search for a draft broke")

    found._drafts = lost
    result = asyncio.run(found.tune("big"))
    assert result["status"] == "better" and result["settings"]["ubatch"] == 2048, result
    assert lc.model_view(setup.read_text(encoding="utf-8"), "big")["ubatch"] == 2048
    assert result["spec"]["status"] == "failed" and "the search for a draft broke" in result["spec"]["error"], result
    assert found.job["status"] == "idle" and hub.app.state.db.call(tuning.load_results)["big"]["status"] == "better"


REAL_RELOADED = lc.reloaded  # `setup` puts a stand-in in its place; the test below asks the stand-in llama-swap itself


def test_the_tuning_of_a_persons_own_block_is_applied(hub, setup, monkeypatch):  # noqa: F811
    """The audit of internal errors, part 4, step 4.1 (ВО17): llama-swap tells a model's context only when its block's
    `metadata:` has `context:` - a block a person wrote has none. The tuning, after its write, waited for llama-swap
    to tell the context of the model - one it had not even changed - for 15 s, took the settings back and said «с
    новыми настройками модель не запустилась (llama-swap ещё не перечитал файл)»: every tuning of such a model, with
    the model never asked. It verifies only what it wrote - that llama-swap lists the models. The stand-in llama-swap
    reads the file and tells of a model what its `metadata:` says, as the real one."""
    from http.server import ThreadingHTTPServer

    from tests.test_llama_config import BIG_METADATA, FakeLlamaSwap, block_of, told

    own = setup.read_text(encoding="utf-8").replace(BIG_METADATA, "")
    setup.write_bytes(own.encode("utf-8"))
    assert told(block_of(own, "big")) == {"type": "model"}  # as a person's own block: no context told
    for name, value in (("config", setup), ("frozen", None), ("fail", False), ("reread_s", 0.0), ("stopping", 0)):
        monkeypatch.setattr(FakeLlamaSwap, name, value)
    monkeypatch.setattr(lc, "reloaded", REAL_RELOADED)
    monkeypatch.setattr(lc, "RELOAD_S", 1.5)
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeLlamaSwap)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    checked = []
    found = tuner(hub, measured=FASTER)
    found._url = f"http://127.0.0.1:{server.server_port}"
    check = found._check

    async def loaded(model_id):
        checked.append(lc.model_view(setup.read_text(encoding="utf-8"), model_id)["ubatch"])
        return await check(model_id)

    found._check = loaded
    try:
        result = asyncio.run(found.tune("big"))
    finally:
        server.shutdown()
        server.server_close()
    assert result["status"] == "better" and result["settings"]["ubatch"] == 2048, result
    assert checked == [2048], "the model was not asked with the new settings"
    text = setup.read_text(encoding="utf-8")
    assert text == lc.edit(own, "big", tuning.changes_for({"flash_attn": "on", "cache_type": "q8_0", "ubatch": 2048,
                                                           "threads": 16}))  # fmt: skip
    assert told(block_of(text, "big")) == {"type": "model"}  # the context is not the tuning's to write
