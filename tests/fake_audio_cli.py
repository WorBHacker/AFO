"""A stand-in of audio.cpp's `audiocpp_cli` for the tests (stage 53): a real program started as the hub starts the
engine. It takes the engine's arguments and writes a real WAV of the kind the engine writes - a voice's line 24 kHz
mono, as long as its text read at 12 characters a second; music 48 kHz stereo and a sound effect 48 kHz mono, as
long as asked - a tone of its own pitch each, so a test can tell them in a mix. What it was asked goes, a line of
JSON each time, into the file $FAKE_AUDIO_LOG names. $FAKE_AUDIO_SLEEP - seconds it works before it writes;
$FAKE_AUDIO_FAIL - the family whose piece fails as the engine does, in words and with an exit code;
$FAKE_AUDIO_BAD - the family whose piece is written as no WAV can be read, and the program says it did well;
$FAKE_AUDIO_HIGH - so many of the voice's first readings (counted in the log) come a fifth up, as the engine's
voice that did not hold; $FAKE_AUDIO_LONG - so many go on to the end of their tokens (--max-tokens, 12.5 a second).
$FAKE_AUDIO_ENDS - the share of its length the music sounds for, the rest of the file silence: as the engine's
music ends by itself before the length asked (63.8, measured: 0.72 to 1.0).

The listener (`--task cls`, 53.11) writes no file: it says what is heard in the WAV `--audio` names - by its pitch,
as the engine does, in a line of JSON: the stand-in's own tones are speech, music and rain (`HEARD`), 440 Hz a dog,
another one silence.

A scene's sound (53.13) is its tone in a broad noise - a rain with its top. $FAKE_AUDIO_WRONG - so many of the
first makings of a scene's sound come as music, the music's tone; $FAKE_AUDIO_DULL - so many come without the
noise, the tone alone: a rain as from an old loudspeaker. (64.3) $FAKE_AUDIO_RUMBLE - every scene's sound has a rumble
of 40 Hz under it, most of its energy, as the real model's quiet sounds do. (64.10) $FAKE_AUDIO_CRACKLE - so many of the
first makings of a scene's sound crackle: bursts in a noise 25 times a second, as the real model makes poured water.

The recogniser (`--task asr`, 64.10) says what words a line was read with: they are kept in the line's WAV, after its
sound. (68.2) A plain recording - a microphone's, no words kept in it - is heard by its pitch: the stand-in's speech
tone (220 Hz) as `SPOKEN`, (68.6) 440 Hz as `NAMED` - a phrase with a name the recogniser writes its own way -,
anything else as nothing. $FAKE_AUDIO_SPOILT - so many of the voice's first readings have
their words spoilt, or «tone» - each reading in a tone (CosyVoice3's `instruct`). $FAKE_AUDIO_FLOAT - music comes in
floating numbers, as the engine writes it asked so, this loud (1 - the full scale)."""

import json
import math
import os
import random
import struct
import sys
import time
import wave

TONES = {"qwen3_tts": 220.0, "ace_step": 660.0, "moss_soundeffect": 1760.0,
         "voxcpm2": 220.0, "cosyvoice3": 220.0}  # fmt: skip  # (64.1) the other models'
VOICES = ("qwen3_tts", "voxcpm2", "cosyvoice3")
HEARD = {220.0: [("Speech", 0.9), ("Narration, monologue", 0.4)], 440.0: [("Dog", 0.82), ("Bark", 0.65)],
         660.0: [("Music", 0.8), ("Piano", 0.3)], 1760.0: [("Rain", 0.64), ("Rain on surface", 0.5)]}  # fmt: skip


def pitch(path: str) -> float | None:
    """Which of the stand-in's tones a WAV is - the one that holds most of its first half a second, a noise
    beside it or not; None - none of them does."""
    with wave.open(path, "rb") as sound:
        rate, channels = sound.getframerate(), sound.getnchannels()
        raw = sound.readframes(min(sound.getnframes(), rate // 2))
    samples = struct.unpack(f"<{len(raw) // 2}h", raw)[::channels]
    whole = sum(v * v for v in samples) or 1

    def held(tone: float) -> float:  # Goertzel: the share of the sound's energy at this pitch
        coeff = 2 * math.cos(2 * math.pi * tone / rate)
        one = two = 0.0
        for v in samples:
            one, two = v + coeff * one - two, one
        return 2 * (one * one + two * two - coeff * one * two) / (len(samples) * whole)

    found = max(HEARD, key=held)
    return found if held(found) > 0.3 else None


SPOILT = "Клети плише"  # what is heard of a reading whose words are spoilt
SPOKEN = "Привет, это проверка диктовки"  # (68.2) what is heard of a plain recording of the stand-in's speech tone
NAMED = "Эй эф о пишет лучше, чем эйфория"  # (68.6) ...of one at 440 Hz: «AFO» as the recogniser writes it


def read_back(args: list[str]) -> int:
    """The words a line was read with, as the stand-in kept them in its file."""
    audio = args[args.index("--audio") + 1]
    if log := os.environ.get("FAKE_AUDIO_LOG"):
        with open(log, "a", encoding="utf-8") as f:
            f.write(json.dumps({"family": args[args.index("--family") + 1], "task": "asr", "audio": audio,
                                "backend": args[args.index("--backend") + 1], "args": args}) + "\n")  # fmt: skip
    if os.environ.get("FAKE_AUDIO_FAIL") == "gigaam_asr":
        print("error: failed to read the audio file")
        return 1
    with open(audio, "rb") as f:
        _sound, mark, words = f.read().rpartition(b"WORD")
    sys.stdout.reconfigure(encoding="utf-8")
    if not mark:  # (68.2) a plain recording - a microphone's: its speech tone is a phrase, anything else nothing
        try:
            said = {220.0: SPOKEN, 440.0: NAMED}.get(pitch(audio), "")
        except wave.Error, EOFError, struct.error:
            print("error: failed to read the audio file")
            return 1
        print("task=asr")
        print("text_output=" + said)
        return 0
    print("task=asr")
    print("text_output=" + words[4:].decode("utf-8").rstrip("\0"))
    return 0


def listen(args: list[str]) -> int:
    def value(name: str, default: str = "") -> str:
        return args[args.index(name) + 1] if name in args else default

    family, audio = value("--family"), value("--audio")
    options = dict(args[i + 1].split("=", 1) for i, a in enumerate(args) if a == "--request-option")
    if log := os.environ.get("FAKE_AUDIO_LOG"):
        with open(log, "a", encoding="utf-8") as f:
            f.write(json.dumps({"family": family, "task": "cls", "audio": audio, "model": value("--model"),
                                "backend": value("--backend"), "top": options.get("top_k", ""),
                                "cwd": os.getcwd()}, ensure_ascii=False) + "\n")  # fmt: skip
    if not os.path.isfile(value("--model")):
        print("error: model file not found")
        return 2
    until = time.monotonic() + float(os.environ.get("FAKE_AUDIO_SLEEP") or 0)
    while time.monotonic() < until:
        time.sleep(0.05)
    if os.environ.get("FAKE_AUDIO_FAIL") == family:
        print("error: failed to read the audio file")
        return 1
    found = HEARD.get(pitch(audio), [("Silence", 0.3)])
    scores = [{"index": k, "label": label, "score": score, "logit": 0.0} for k, (label, score) in enumerate(found)]
    print("loading the model")
    print("custom_schema_output=" + json.dumps({"schema": "ced.classification.v1", "data": {"scores": scores}}))
    return 0


def main() -> int:
    """(64.5а) One piece - or, with --request-sequence, each of the list, as one start of the engine makes them: each is
    told of in the log as if it were asked alone, and how many starts there were - in $FAKE_AUDIO_LOG.starts.
    $FAKE_AUDIO_NO_LIST - an engine that takes no list."""
    args = sys.argv[1:]
    if "--task" in args and args[args.index("--task") + 1] == "cls":
        return listen(args)
    if "--task" in args and args[args.index("--task") + 1] == "asr":
        return read_back(args)
    if log := os.environ.get("FAKE_AUDIO_LOG"):
        with open(log + ".starts", "a", encoding="utf-8") as f:
            f.write(args[args.index("--family") + 1] + "\n")
    if "--request-sequence" not in args:
        return make(args)
    if os.environ.get("FAKE_AUDIO_NO_LIST"):
        print("error: unknown option --request-sequence")
        return 2
    at, to = args.index("--request-sequence"), args.index("--out-dir")
    head = [a for i, a in enumerate(args) if i not in (at, at + 1, to, to + 1)]
    with open(args[at + 1], encoding="utf-8") as f:
        asked = json.load(f)["requests"]
    names = {"text": "--text", "voice_ref": "--voice-ref", "language": "--language", "seed": "--seed",
             "max_tokens": "--max-tokens"}  # fmt: skip
    for one in asked:
        own = [part for key, name in names.items() if key in one for part in (name, str(one[key]))]
        own += [part for key, v in one.get("options", {}).items() for part in ("--request-option", f"{key}={v}")]
        if code := make([*head, *own, "--out", os.path.join(args[to + 1], one["id"] + ".wav")]):
            return code
    return 0


def make(args: list[str]) -> int:
    def value(name: str, default: str = "") -> str:
        return args[args.index(name) + 1] if name in args else default

    options = dict(args[i + 1].split("=", 1) for i, a in enumerate(args) if a == "--request-option")
    family, text, out = value("--family"), value("--text"), value("--out")
    # (64.1) Stable Audio's one family makes music by one of its files and sounds by another
    tune = family == "ace_step" or "medium" in os.path.basename(value("--model"))
    tone, noise = TONES.get(family, TONES["ace_step" if tune else "moss_soundeffect"]), 0
    heard, bursts = text, False
    if family in VOICES:
        seconds, rate, channels = max(0.3, len(text) / 12.0), 24000, 1
        before = 0
        if (log := os.environ.get("FAKE_AUDIO_LOG")) and os.path.isfile(log):
            with open(log, encoding="utf-8") as f:
                before = sum(json.loads(line)["family"] == family for line in f)
        spoilt = os.environ.get("FAKE_AUDIO_SPOILT") or "0"
        if options.get("template_name") == "instruct" if spoilt == "tone" else before < int(spoilt):
            heard = SPOILT
        if before < int(os.environ.get("FAKE_AUDIO_HIGH") or 0):
            tone *= 1.5
        if before < int(os.environ.get("FAKE_AUDIO_LONG") or 0):
            seconds = int(value("--max-tokens", "2048")) / 12.5
    elif tune:
        seconds, rate, channels = float(value("--duration-seconds", "10")), 48000, 2
    else:
        seconds, rate, channels = float(options.get("duration_sec", "10")), 48000, 1
        before = 0
        if (log := os.environ.get("FAKE_AUDIO_LOG")) and os.path.isfile(log):
            with open(log, encoding="utf-8") as f:
                before = sum(json.loads(line)["family"] == family for line in f)
        noise = 5000 if before >= int(os.environ.get("FAKE_AUDIO_DULL") or 0) else 0
        if before < int(os.environ.get("FAKE_AUDIO_WRONG") or 0):
            tone = TONES["ace_step"]
        bursts = before < int(os.environ.get("FAKE_AUDIO_CRACKLE") or 0)
    if log := os.environ.get("FAKE_AUDIO_LOG"):
        with open(log, "a", encoding="utf-8") as f:
            f.write(json.dumps({"family": family, "text": text, "model": value("--model"), "seconds": seconds,
                                "backend": value("--backend"), "seed": value("--seed") or options.get("seed", ""),
                                "voice": os.path.splitext(os.path.basename(value("--voice-ref")))[0],
                                "alone": options.get("x_vector_only_mode", ""),
                                "language": value("--language"), "lyrics": value("--lyrics"), "args": args,
                                "cwd": os.getcwd()}, ensure_ascii=False) + "\n")  # fmt: skip
    if not os.path.isfile(value("--model")):
        print("error: model file not found")
        return 2
    until = time.monotonic() + float(os.environ.get("FAKE_AUDIO_SLEEP") or 0)
    while time.monotonic() < until:
        time.sleep(0.05)
    if os.environ.get("FAKE_AUDIO_FAIL") == family:
        print("ggml_cuda: CUDA error: out of memory")
        return 1
    if os.environ.get("FAKE_AUDIO_BAD") == family:  # a RIFF that is not a WAVE: long enough to pass as written
        with open(out, "wb") as f:
            f.write(b"RIFF" + struct.pack("<I", 120) + b"JUNK" + bytes(120))
        print("metrics.wall_ms=12.5")
        return 0
    frames = int(seconds * rate)
    sounds = int(frames * float(os.environ.get("FAKE_AUDIO_ENDS") or 1)) if tune else frames
    step = 2 * math.pi * tone / rate
    hiss = random.Random(7)
    deep = 17000 if not tune and family not in VOICES and os.environ.get("FAKE_AUDIO_RUMBLE") else 0
    low = 2 * math.pi * 40 / rate
    if tune and (loud := float(os.environ.get("FAKE_AUDIO_FLOAT") or 0)):
        data = b"".join(struct.pack("<f", loud * math.sin(step * n)) * channels for n in range(sounds))
        data += bytes(4 * channels * (frames - sounds))
        head = struct.pack("<HHIIHHH", 3, channels, rate, rate * 4 * channels, 4 * channels, 32, 0)
        with open(out, "wb") as f:  # as the engine writes it: its fmt of 18 bytes, a fact, the data
            f.write(b"RIFF" + struct.pack("<I", 50 + len(data)) + b"WAVEfmt " + struct.pack("<I", 18) + head)
            f.write(b"fact" + struct.pack("<II", 4, frames) + b"data" + struct.pack("<I", len(data)) + data)
        print("metrics.wall_ms=12.5")
        return 0

    def burst(n: int) -> float:
        high = 30000 if n % (rate // 25) < rate // 1000 else 4000
        return hiss.uniform(-high, high)

    with wave.open(out, "wb") as sound:
        sound.setnchannels(channels)
        sound.setsampwidth(2)
        sound.setframerate(rate)
        sound.writeframes(b"".join(struct.pack("<h", int(9000 * math.sin(step * n) + hiss.uniform(-noise, noise)
                                                         + deep * math.sin(low * n)) if not bursts else
                                                int(burst(n) + 300 * math.sin(step * n)))
                                   * channels for n in range(sounds)))  # fmt: skip
        sound.writeframes(bytes(2 * channels * (frames - sounds)))  # music that ended by itself: silence
    if family in VOICES:
        words = heard.encode("utf-8")
        with open(out, "ab") as f:
            f.write(b"WORD" + struct.pack("<I", len(words)) + words + bytes(len(words) % 2))
    print("metrics.wall_ms=12.5")
    print(f"metrics.audio_duration_ms={seconds * 1000:.0f}")
    print(f"metrics.sample_rate={rate}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
