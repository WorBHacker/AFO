"""How long the sound engine takes to hear a phrase on the processor, and what it hears (stage 68.1): each run a new
process that loads its model, as the hub runs the recogniser - GigaAM v3 for Russian, Qwen3-ASR 0.6B for Russian and
English (told the language), then Qwen3-ASR fed raw sound through its standard input (`--mode streaming --audio -`).
And, with --qt, whether the Python it runs under records: the microphones Qt Multimedia sees and whether 16 kHz mono
16-bit is taken - no recording is started, nobody's room is listened to.

    python tests/stress/asr_time.py <audiocpp_cli> <models folder> <result.json> [--wav ru=<f> --wav en=<f>] [--qt]

The phrases: two WAV files of about ten seconds - given, or made by Windows' own voices (Irina, Zira) when not. No
code of the program is imported: the script runs under the installed AFO's own Python too, to look at its trimmed
Qt (`--qt` alone, then no engine is run: `python asr_time.py - - <result.json> --qt`). Nothing of the user's is read
or written but the result."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

PHRASES = {"ru": ("Microsoft Irina Desktop", "Добрый день. Напомни мне завтра в девять утра позвонить в бухгалтерию и "
                                             "спросить про счёт номер сто двадцать семь за декабрь."),
           "en": ("Microsoft Zira Desktop", "Good afternoon. Please remind me tomorrow at nine in the morning to call "
                                            "the accounting office and ask about invoice number one hundred twenty "
                                            "seven for December.")}  # fmt: skip
RUNS = 3
THREADS = "8"  # as hub/audio_cpp.py `words_args` gives it on this machine


def made_by_windows(folder: Path) -> dict[str, Path]:
    """The two phrases, 16 kHz mono 16-bit, spoken by Windows' voices into `folder`."""
    out = {}
    for tongue, (voice, text) in PHRASES.items():
        target = folder / f"{tongue}.wav"
        script = (
            "Add-Type -AssemblyName System.Speech;"
            "$f = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000,"
            "[System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,[System.Speech.AudioFormat.AudioChannel]::Mono);"
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer;"
            f"$s.SelectVoice('{voice}'); $s.SetOutputToWaveFile('{target}', $f);"
            "$s.Speak([IO.File]::ReadAllText($env:PHRASE, [Text.Encoding]::UTF8)); $s.Dispose()"
        )
        said = folder / f"{tongue}.txt"
        said.write_text(text, encoding="utf-8")
        subprocess.run(["powershell", "-NoProfile", "-Command", script], check=True, timeout=120,
                       env={**__import__("os").environ, "PHRASE": str(said)})  # fmt: skip
        out[tongue] = target
    return out


def heard(output: str) -> str:
    return next((line.removeprefix("text_output=").strip() for line in output.splitlines()
                 if line.startswith("text_output=")), "")  # fmt: skip


def run(engine: str, args: list[str], stdin: bytes | None = None) -> dict:
    began = time.perf_counter()
    done = subprocess.run([engine, *args], input=stdin, capture_output=True, timeout=300)
    out = done.stdout.decode("utf-8", "replace")
    return {"seconds": round(time.perf_counter() - began, 2), "code": done.returncode, "text": heard(out)}


def engine_times(engine: str, models: Path, wavs: dict[str, Path]) -> list[dict]:
    giga, qwen = models / "gigaam-v3-e2e-ctc-f16.gguf", models / "qwen3-asr-0.6b-q8_0.gguf"
    for nested in (models / "GigaAM-ASR-GGUF" / giga.name, models / "Qwen3-ASR-0.6B-GGUF" / qwen.name):
        if nested.is_file():  # as the hub keeps them (hub/audio_cpp.py, MODELS[...]["path"])
            giga, qwen = (nested, qwen) if nested.name == giga.name else (giga, nested)
    cases = [("gigaam-v3", "ru", ["--family", "gigaam_asr", "--model", str(giga)]),
             ("qwen3-asr-0.6b", "ru", ["--family", "qwen3_asr", "--model", str(qwen), "--request-option",
                                       "language=Russian"]),
             ("qwen3-asr-0.6b", "en", ["--family", "qwen3_asr", "--model", str(qwen), "--request-option",
                                       "language=English"])]  # fmt: skip
    found = []
    for model, tongue, picked in cases:
        with wave.open(str(wavs[tongue]), "rb") as sound:
            seconds = sound.getnframes() / sound.getframerate()
            pcm = sound.readframes(sound.getnframes())
        common = ["--task", "asr", *picked, "--backend", "cpu", "--threads", THREADS]
        for n in range(RUNS):
            found.append({"model": model, "language": tongue, "speech_s": round(seconds, 1), "run": n + 1,
                          **run(engine, [*common, "--audio", str(wavs[tongue])])})  # fmt: skip
            print(json.dumps(found[-1], ensure_ascii=False), flush=True)
        if model.startswith("qwen3") and tongue == "ru":
            found.append({"model": model, "language": tongue, "speech_s": round(seconds, 1), "run": "stdin",
                          **run(engine, [*common, "--mode", "streaming", "--audio", "-"], stdin=pcm)})  # fmt: skip
            print(json.dumps(found[-1], ensure_ascii=False), flush=True)
    return found


def qt_input() -> dict:
    """The microphones this Python's Qt sees, and whether 16 kHz mono 16-bit is taken - no recording started."""
    from PySide6 import __file__ as where
    from PySide6 import __version__
    from PySide6.QtCore import QCoreApplication
    from PySide6.QtMultimedia import QAudioFormat, QAudioSource, QMediaDevices

    app = QCoreApplication.instance() or QCoreApplication(sys.argv)
    wanted = QAudioFormat()
    wanted.setSampleRate(16000)
    wanted.setChannelCount(1)
    wanted.setSampleFormat(QAudioFormat.SampleFormat.Int16)
    inputs = [{"name": d.description(), "default": d.isDefault(), "takes_16k_mono": d.isFormatSupported(wanted)}
              for d in QMediaDevices.audioInputs()]  # fmt: skip
    default = QMediaDevices.defaultAudioInput()
    made = ""
    if not default.isNull():
        source = QAudioSource(default, wanted)
        made = f"{source.state().name}, {source.error().name}"
    del app
    return {"pyside6": __version__, "from": where, "microphones": inputs, "source": made}


def main(argv: list[str]) -> None:
    engine, models, result = argv[0], Path(argv[1]), Path(argv[2])
    wavs = {kind: Path(path) for kind, path in (a.split("=", 1) for a in argv[3:] if "=" in a)}
    out: dict = {}
    if "--qt" in argv:
        out["qt"] = qt_input()
        print(json.dumps(out["qt"], ensure_ascii=False), flush=True)
    if engine != "-":
        with tempfile.TemporaryDirectory() as folder:
            if not {"ru", "en"} <= wavs.keys():
                wavs = {**made_by_windows(Path(folder)), **wavs}
            out["engine"] = engine_times(engine, models, wavs)
    result.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main([a for a in sys.argv[1:] if a != "--wav"])
