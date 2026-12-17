"""A stand-in of audio.cpp's server (audiocpp_server, 68.7) for the tests: a real process on 127.0.0.1 that reads its
settings as the engine's does (`--config`, `--idle-unload-ms`, `--min-free-memory-mb`) and answers `GET /health` and
`POST /v1/audio/speech` with a real WAV - a tone as long as the words would be read. What it did goes to the file
FAKE_AUDIO_SERVER_LOG, a JSON line each: its start (where), a model loaded, a line made, a model unloaded after idle.
FAKE_AUDIO_SERVER_FULL=1 - the card has no room: a load on it is refused as the engine's guard refuses it.
FAKE_AUDIO_SERVER_DELAY - seconds a line takes (default 0.05)."""

from __future__ import annotations

import argparse
import io
import json
import math
import os
import struct
import threading
import time
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

RATE = 24000
LOCK = threading.Lock()
STATE = {"loaded": "", "last": 0.0}


def note(event: dict) -> None:
    path = os.environ.get("FAKE_AUDIO_SERVER_LOG")
    if path:
        with LOCK, open(path, "a", encoding="utf-8") as out:
            out.write(json.dumps(event, ensure_ascii=False) + "\n")


def tone(seconds: float) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as sound:
        sound.setnchannels(1)
        sound.setsampwidth(2)
        sound.setframerate(RATE)
        sound.writeframes(b"".join(struct.pack("<h", int(6000 * math.sin(2 * math.pi * 180 * n / RATE)))
                                   for n in range(int(RATE * seconds))))  # fmt: skip
    return out.getvalue()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    parser.add_argument("--no-ui", action="store_true")
    parser.add_argument("--idle-unload-ms", type=int, default=0)
    parser.add_argument("--min-free-memory-mb", type=int, default=0)
    args = parser.parse_args()
    with open(args.config, encoding="utf-8") as found:
        config = json.load(found)
    backend, models = config.get("backend", "cuda"), {m["id"]: m for m in config.get("models", [])}
    full = os.environ.get("FAKE_AUDIO_SERVER_FULL") == "1" and backend != "cpu" and args.min_free_memory_mb > 0
    delay = float(os.environ.get("FAKE_AUDIO_SERVER_DELAY") or 0.05)
    note({"event": "start", "backend": backend, "models": sorted(models), "idle_ms": args.idle_unload_ms})

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args) -> None:
            pass

        def _send(self, status: int, body: bytes, kind: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            if self.path == "/health":
                return self._send(200, json.dumps({"status": "ok", "backend": backend}).encode(), "application/json")
            self._send(404, b"{}", "application/json")

        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            if self.path != "/v1/audio/speech" or body.get("model") not in models:
                return self._send(404, b'{"error": "no such model"}', "application/json")
            with LOCK:
                if STATE["loaded"] != body["model"]:
                    if full:
                        return self._send(507, b'{"error": "refusing load: not enough free memory (guard)"}',
                                          "application/json")  # fmt: skip
                    STATE["loaded"] = body["model"]
                    loaded = True
                else:
                    loaded = False
                STATE["last"] = time.monotonic()
            if loaded:
                note({"event": "load", "model": body["model"], "backend": backend})
            time.sleep(delay)
            text = str(body.get("input") or "")
            note({"event": "speech", "model": body["model"], "input": text, "backend": backend,
                  "voice_ref": body.get("voice_ref", ""), "options": body.get("options") or {}})  # fmt: skip
            self._send(200, tone(min(1.5, 0.2 + 0.01 * len(text))), "audio/wav")

    def idle() -> None:
        while args.idle_unload_ms > 0:
            time.sleep(0.05)
            with LOCK:
                gone = STATE["loaded"] and time.monotonic() - STATE["last"] > args.idle_unload_ms / 1000
                if gone:
                    STATE["loaded"] = ""
            if gone:
                note({"event": "unload", "backend": backend})

    threading.Thread(target=idle, daemon=True).start()
    ThreadingHTTPServer((config.get("host", "127.0.0.1"), int(config["port"])), Handler).serve_forever()


if __name__ == "__main__":
    main()
