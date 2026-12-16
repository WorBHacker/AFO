"""System status (GPU, memory, llama-swap) and freeing the GPU."""

import asyncio
import contextlib
import ctypes
import logging
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest
from starlette.testclient import TestClient

from common.paths import data_paths
from hub import autostart, gpu_card
from hub.server import create_app
from hub.settings import HubSettings
from hub.system_status import GIB, MIB, GpuProbe, StatusMonitor, llama_swap_sample, memory_sample, power_sample

BASE = "http://127.0.0.1:8765"


def test_probes_never_raise():
    gpu = GpuProbe().sample()  # None without an NVIDIA driver (or, on a Mac, without the chip's graphics)
    assert gpu is None or gpu["vram_total_mib"] > 0
    memory = memory_sample()
    if sys.platform == "win32":
        assert memory["commit_limit_gib"] >= memory["ram_total_gib"] > 0
    elif sys.platform == "darwin":  # M2.1: the RAM and the swap - a Mac has no commit limit: its swap grows itself
        assert memory["ram_total_gib"] >= memory["ram_used_gib"] > 0 and memory["swap_used_gib"] >= 0
        assert "commit_limit_gib" not in memory
    else:
        assert memory is None
    power = power_sample()  # (63.4е) this computer's own answer: None without a battery
    assert power is None or (isinstance(power["on_battery"], bool) and 0 <= power["percent"] <= 100)


@pytest.mark.skipif(sys.platform != "darwin", reason="a Mac's own graphics (M2.1)")
def test_a_macs_graphics_is_its_memory_as_metal_lets_it():
    """M2.1: the chip's graphics in the status - its name, the memory it holds now (IOKit), all it may hold (Metal's
    limit, not the RAM), how busy it is; `unified` - its memory is the RAM's. GitHub's virtual Mac: none, or one."""
    from common import mac_hardware

    device = mac_hardware.metal_device()
    gpu = GpuProbe().sample()
    if gpu is None:
        assert not (device and device["unified"] and mac_hardware.gpu_statistics())
        return
    assert gpu["name"] == device["name"] and gpu["unified"] is True and gpu["temp_c"] is None
    assert gpu["vram_total_mib"] == device["limit"] // MIB and gpu["vram_used_mib"] >= 0
    assert 0 <= gpu["util_pct"] <= 100


def test_llama_swap_running_and_unreachable():
    def handler(request):
        assert request.url.path == "/running"
        return httpx.Response(200, json={"running": [{"model": "coder", "state": "ready", "cmd": "x"}]})

    sample = asyncio.run(llama_swap_sample("http://x", transport=httpx.MockTransport(handler)))
    assert sample == {"reachable": True, "running": [{"model": "coder", "state": "ready"}]}
    down = asyncio.run(llama_swap_sample("http://x", transport=httpx.MockTransport(lambda r: httpx.Response(503))))
    assert down == {"reachable": False, "running": []}


class FakeBus:
    def __init__(self):
        self.published = []

    async def publish(self, event_type, payload=None, *, persist=True):
        self.published.append((event_type, payload, persist))


class FixedGpu:
    def __init__(self):
        self.used = 1000

    def sample(self):
        return {"name": "GPU", "vram_used_mib": self.used, "vram_total_mib": 16000, "util_pct": 0, "temp_c": 30}


def test_background_wait_needs_a_fresh_gpu_reading(monkeypatch):
    monitor = StatusMonitor(FakeBus(), "http://127.0.0.1:9", gpu=FixedGpu())
    card = gpu_card.GpuCard()
    card.fresh_load = monitor.fresh_load
    monkeypatch.setattr(gpu_card, "QUIET_S", 0)
    quiet = gpu_card.Quiet(card)
    assert not quiet.look()
    asyncio.run(monitor.sample())
    assert quiet.look()
    monitor._load_at -= 30
    assert not quiet.look()
    monkeypatch.setattr(monitor._gpu, "sample", lambda: None)
    asyncio.run(monitor.sample())
    assert not quiet.look()


def test_monitor_publishes_only_changes_and_does_not_store_them(monkeypatch):
    # real RAM use moves between two samples; only the GPU change below should count
    monkeypatch.setattr("hub.system_status.memory_sample", lambda: {"ram_used_gib": 1.0})
    bus, gpu = FakeBus(), FixedGpu()
    monitor = StatusMonitor(bus, "http://127.0.0.1:9", interval_s=0, gpu=gpu)

    async def three_samples():
        await monitor.sample()
        await monitor.sample()  # nothing changed
        gpu.used = 9000
        return await monitor.sample()

    latest = asyncio.run(three_samples())
    assert [(t, persist) for t, _, persist in bus.published] == [("system.status", False)] * 2
    assert latest["gpu"]["vram_used_mib"] == 9000
    assert latest["local"]["reachable"] is False


def test_the_machine_is_known_before_llama_swap_answers(monkeypatch):
    """35.2 (a cold start, 2026-11-08): the first sample waited for llama-swap - for 2-3 s the hub said there was no
    card and no memory. The card and the memory are known at once, and told to whoever keeps them."""
    monkeypatch.setattr("hub.system_status.memory_sample", lambda: {"ram_used_gib": 1.0, "ram_total_gib": 64.0})
    told = []
    monitor = StatusMonitor(FakeBus(), "http://127.0.0.1:9", interval_s=0, gpu=FixedGpu())
    monitor.on_machine = told.append
    seen = {}

    async def slow_llama_swap(_url):
        seen["machine"], seen["latest"] = monitor.machine, monitor.latest
        return {"reachable": False, "running": []}

    monkeypatch.setattr("hub.system_status.llama_swap_sample", slow_llama_swap)
    assert monitor.machine is None
    asyncio.run(monitor.sample())
    assert seen["latest"] is None and seen["machine"]["gpu"]["name"] == "GPU"
    assert seen["machine"]["memory"]["ram_total_gib"] == 64.0 and told == [seen["machine"]]


def test_a_laptop_on_its_battery_is_said_with_the_status_and_no_battery_says_nothing(monkeypatch):
    """63.4е (TechDoc, «Потом»: the hint «подключите зарядку»): the hub's status said nothing of the battery - a laptop
    unplugged runs a local model slower and empties fast, and the window had nothing to say it by. The status has
    `power` - {on_battery, percent} - by the system's own answer (psutil's; a desktop has no battery to try it on:
    the answer alone is the test's). A computer with no battery, or a system that does not say whether it is plugged
    in, has no such word: its status is what it was."""
    from collections import namedtuple

    import psutil

    battery = namedtuple("sbattery", "percent secsleft power_plugged")
    answers = [battery(71.6, 5400, False), battery(71.6, -2, True), None, battery(50.0, -1, None)]
    monkeypatch.setattr(psutil, "sensors_battery", lambda: answers[0], raising=False)
    monkeypatch.setattr("hub.system_status.memory_sample", lambda: {"ram_used_gib": 1.0})
    bus = FakeBus()
    monitor = StatusMonitor(bus, "http://127.0.0.1:9", interval_s=0, gpu=FixedGpu())

    async def looks():
        seen = []
        while answers:
            seen.append(await monitor.sample())
            answers.pop(0)
        return seen

    unplugged, plugged, desktop, unsaid = asyncio.run(looks())
    assert unplugged.get("power") == {"on_battery": True, "percent": 72}
    assert plugged.get("power") == {"on_battery": False, "percent": 72}
    assert "power" not in desktop and "power" not in unsaid
    assert len(bus.published) == 3  # told when it changes: unplugged, plugged in, no battery - and not again


def test_who_holds_llama_swaps_port_and_llama_swap_once_it_is_free(monkeypatch):
    """23.4: the status line says who holds the port; when that program lets it go, llama-swap starts."""
    holder = {"port": 8080, "pid": 4242, "name": "strata.exe", "exe": ""}
    taken = [holder]
    monkeypatch.setattr(autostart, "port_taken", lambda url: taken[0])
    model = httpx.MockTransport(lambda request: httpx.Response(404))  # not llama-swap: no /running
    sample = asyncio.run(llama_swap_sample("http://127.0.0.1:8080", transport=model))
    assert sample == {"reachable": False, "running": [], "taken_by": holder}
    monkeypatch.setattr("hub.system_status.memory_sample", lambda: None)
    again = []

    async def start_again():
        again.append(True)

    monitor = StatusMonitor(FakeBus(), "http://127.0.0.1:9", interval_s=0, gpu=FixedGpu(), freed=start_again)

    async def samples():
        await monitor.sample()
        await monitor.sample()  # still held
        taken[0] = None
        freed = await monitor.sample()
        await monitor.sample()  # nothing new
        await asyncio.sleep(0.05)
        return freed

    assert "taken_by" not in asyncio.run(samples())["local"]
    assert again == [True]


FAILED = "status sample failed"


async def _watch(monitor, bus, rounds_s=0.6):
    """The monitor's own loop, for a little longer than its first `system.status` takes (or 5 s without one)."""
    monitor.start()
    try:
        deadline = asyncio.get_running_loop().time() + 5
        while not bus.published and asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(0.02)
        await asyncio.sleep(rounds_s)
    finally:
        await monitor.stop()


@pytest.mark.parametrize(
    ("kind", "body"),
    [
        ("text/html", b"<html><body>a page of another program</body></html>"),
        ("application/json", b'["a", "list"]'),
        ("application/json", b'{"status": "ok"}'),
        ("application/json", b'{"running": "yes"}'),
        ("application/json", b'{"running": ["coder"]}'),
        ("application/json", b"\xff\xfe not UTF-8"),
    ],
    ids=["a page", "a list", "another object", "running is no list", "running of names", "not UTF-8"],
)
def test_another_programs_answer_on_llama_swaps_port_is_llama_swap_not_answering(kind, body, caplog):
    """ВО3: a program on llama-swap's port that answers 200 with anything but llama-swap's /running - a page, a JSON
    of another shape - failed every sample: the line of the log every 2 s, and no `system.status` at all - no card,
    no memory and no «порт занят программой …» in the window. It is llama-swap not answering, and the port's holder
    is named. A real small server here, on a port the system gives."""

    class Other(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Other)
    serving = threading.Thread(target=server.serve_forever, daemon=True)
    serving.start()
    try:
        port = server.server_address[1]
        bus = FakeBus()
        monitor = StatusMonitor(bus, f"http://127.0.0.1:{port}", interval_s=0.05, gpu=FixedGpu())
        with caplog.at_level(logging.INFO, logger="hub.status"):
            asyncio.run(_watch(monitor, bus))
    finally:
        server.shutdown()
        server.server_close()
        serving.join(5)
    failures = [record for record in caplog.records if FAILED in record.getMessage()]
    assert bus.published, f"no system.status went out; «{FAILED}» in the log: {len(failures)} times"
    assert {(event, persist) for event, _, persist in bus.published} == {("system.status", False)}
    local = bus.published[-1][1]["local"]
    assert local["reachable"] is False and local["running"] == []
    assert local["taken_by"]["port"] == port and local["taken_by"]["pid"] == os.getpid()
    assert local["taken_by"]["name"].lower().startswith("python")
    assert bus.published[-1][1]["gpu"]["name"] == "GPU" and failures == []


def test_the_monitors_stop_ends_a_loop_whose_cancel_was_lost(monkeypatch):
    """ВО89: a cancel that lands while httpx is connecting is now and then lost - anyio takes it for its own, the
    question goes on (one of 6000 cancels against a real local server, anyio 4.15.1, httpx 0.28.1; the whole test
    run stood on it for five hours, the test above at `await monitor.stop()`). The loop then goes on for ever, and
    `stop`, which said cancel() once and waited, never came back. It says it again until the loop has ended. The
    question here is the test's own, deaf to its first cancel as that one was."""
    lost, asking = [], []

    async def deaf_once(_url):
        asking[0].set()
        try:
            await asyncio.sleep(0.05)
        except asyncio.CancelledError:
            if lost:
                raise
            lost.append(True)
        return {"reachable": False, "running": []}

    monkeypatch.setattr("hub.system_status.llama_swap_sample", deaf_once)
    monkeypatch.setattr("hub.cancelling.AGAIN_S", 0.05, raising=False)
    monitor = StatusMonitor(FakeBus(), "http://127.0.0.1:9", interval_s=0.01, gpu=FixedGpu())

    async def stopped() -> bool:
        asking.append(asyncio.Event())
        monitor.start()
        await asyncio.wait_for(asking[0].wait(), 5)  # the loop is inside its question: the cancel lands there
        stopping = asyncio.ensure_future(monitor.stop())
        done, _ = await asyncio.wait({stopping}, timeout=5)
        if not done:  # the stop still waits: the loop is told once more, so that nothing is left for the next test
            monitor._task.cancel()
            await asyncio.wait({stopping}, timeout=5)
        return bool(done)

    assert asyncio.run(stopped()), "the monitor's stop waits for a loop that goes on: its cancel was lost"
    assert lost == [True] and monitor._task.done()


def test_the_hubs_end_goes_on_past_a_part_that_does_not_stop(monkeypatch, caplog):
    """ВО89: the hub's end waited for each of its parts without a limit - one part whose stop never came back (a
    lost cancel, as above) left the hub's process running for ever, its hub.lock held: «Хаб не остановился за 20 с»,
    and the next hub leaving at once. A part's stop has a time now: after it the part is told again, named in the log
    and left behind, and the rest of the hub ends - the database is closed, «hub stopped» is written. The real hub's
    own start and end, in one task as the server runs them."""
    monkeypatch.setattr("hub.server.STOP_S", 0.3, raising=False)
    monkeypatch.setattr("hub.server.LEFT_S", 0.3, raising=False)
    app = create_app(HubSettings(paths=data_paths(), llama_swap_url="http://127.0.0.1:9", status_interval_s=0))

    async def ended() -> bool:
        let_go = asyncio.Event()

        async def deaf() -> None:
            while not let_go.is_set():
                with contextlib.suppress(asyncio.CancelledError):
                    await let_go.wait()

        async def life() -> None:
            async with app.router.lifespan_context(app):
                app.state.status.stop = deaf

        whole = asyncio.ensure_future(life())
        done, _ = await asyncio.wait({whole}, timeout=20)
        let_go.set()  # the part ends at last: the end that still waits for it goes on, nothing is left behind
        await asyncio.wait({whole}, timeout=30)
        whole.result()
        return bool(done)

    with caplog.at_level(logging.INFO, logger="hub"):
        assert asyncio.run(ended()), "the hub's end waits for a part whose stop does not come back"
    said = [record.getMessage() for record in caplog.records]
    assert any("status" in line and "did not stop" in line for line in said), said[-8:]
    assert said[-1] == "hub stopped"


class BrokenGpu:
    """A card whose driver stopped answering: every look at it fails, the same way - until `mended`."""

    def __init__(self):
        self.looks, self.why, self.mended = 0, "the driver is gone", False

    def sample(self):
        self.looks += 1
        if self.mended:
            return None
        raise OSError(self.why)


def test_the_same_failure_of_the_status_loop_is_written_once(caplog):
    """ВО3: a sample that fails the same way every 2 seconds wrote its line and its traceback every 2 seconds - in
    hours hub.log's own limit pushed everything else out. The same failure is written once; another one, and the
    same one after a sample that came out, are written again."""
    bus, gpu = FakeBus(), BrokenGpu()
    monitor = StatusMonitor(bus, "http://127.0.0.1:9", interval_s=0.02, gpu=gpu)

    def written():
        return [record.exc_info[1].args[0] for record in caplog.records if FAILED in record.getMessage()]

    async def rounds():
        monitor.start()
        try:
            while gpu.looks < 6:
                await asyncio.sleep(0.01)
            first = written()
            gpu.why, seen = "the card fell off the bus", gpu.looks
            while gpu.looks < seen + 4:
                await asyncio.sleep(0.01)
            second = written()
            gpu.mended = True
            while not bus.published:
                await asyncio.sleep(0.01)
            gpu.mended, seen = False, gpu.looks
            while gpu.looks < seen + 4:
                await asyncio.sleep(0.01)
            return first, second, written()
        finally:
            await monitor.stop()

    with caplog.at_level(logging.INFO, logger="hub.status"):
        first, second, third = asyncio.run(asyncio.wait_for(rounds(), 30))
    assert first == ["the driver is gone"]
    assert second == ["the driver is gone", "the card fell off the bus"]
    assert third == ["the driver is gone", "the card fell off the bus", "the card fell off the bus"]


def test_status_and_unload_endpoints():
    app = create_app(HubSettings(paths=data_paths(), llama_swap_url="http://127.0.0.1:9", status_interval_s=0))
    with TestClient(app, base_url=BASE) as hub:
        headers = {"Authorization": f"Bearer {(data_paths().tokens / 'app.token').read_text(encoding='utf-8')}"}
        status = hub.get("/v1/status", headers=headers).json()
        # a laptop says its battery too (63.4е, `power`): this computer's own answer, a desktop has none
        assert set(status) - {"power"} == {"gpu", "memory", "local", "card", "busy"}
        assert status["card"] == {"given": False, "studio_held": False}  # 48.9д: the card's owner, for the window
        assert status["local"]["reachable"] is False
        assert hub.get("/v1/status").status_code == 401
        unload = hub.post("/v1/models/unload", headers=headers)
        assert unload.status_code == 502  # llama-swap is not there
        assert "llama-swap" in unload.json()["detail"]


class FakeNvml:
    """Fills NVML's structures like the driver: 16 GiB, 0.3 GiB reserved, 14.5 GiB used besides."""

    def __init__(self, v2=True):
        self.v2 = v2

    def nvmlDeviceGetMemoryInfo_v2(self, handle, ref):
        if not self.v2:
            raise AttributeError("an old driver")
        memory = ref._obj
        assert memory.version == (ctypes.sizeof(memory) | (2 << 24))
        memory.total, memory.reserved, memory.used = 16 * GIB, 300 * MIB, 14_848 * MIB
        memory.free = memory.total - memory.reserved - memory.used
        return 0

    def nvmlDeviceGetMemoryInfo(self, handle, ref):
        memory = ref._obj
        memory.total, memory.used = 16 * GIB, 15_148 * MIB  # v1: the reserve counts as used
        memory.free = memory.total - memory.used
        return 0

    def nvmlDeviceGetUtilizationRates(self, handle, ref):
        ref._obj.gpu = 9
        return 0

    def nvmlDeviceGetTemperature(self, handle, sensor, ref):
        ref._obj.value = 33
        return 0


def test_vram_is_counted_as_nvidia_smi_counts_it():
    probe = GpuProbe.__new__(GpuProbe)
    probe.name, probe._handle = "RTX", ctypes.c_void_p()
    probe._nvml = FakeNvml()
    assert probe.sample() == {"name": "RTX", "vram_used_mib": 14_848, "vram_total_mib": 16_384, "util_pct": 9,
                              "temp_c": 33}  # fmt: skip
    probe._nvml = FakeNvml(v2=False)  # an older driver: the old count
    assert probe.sample()["vram_used_mib"] == 15_148
