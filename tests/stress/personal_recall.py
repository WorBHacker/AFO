"""How much of the marked personal data stays out of a request to the cloud (stage 83.7): the made-up letters of
tests/personal_letters, each masked as the hub masks a request - the rules alone, or the rules and the names and
addresses a local model finds (`--hub` a running hub's address and its token file: its role «Фильтр личного», else
its first local model, is asked through the judge's way, as the chat asks it). Prints, by kind, how many of the marked
values left the text.

    python tests/stress/personal_recall.py                     # the rules alone
    python tests/stress/personal_recall.py --hub http://127.0.0.1:8798 --token <app.token>   # with a local model

No network but the hub's own address; nothing of the user's is read."""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(HERE))

from hub import personal  # noqa: E402

LETTERS = HERE / "tests" / "personal_letters"


def model_finds(hub: str, token: str, text: str) -> dict[str, list[str]]:
    """The names and addresses a running hub's local model finds - through POST /v1/personal/find (not kept)."""
    import httpx

    answer = httpx.post(f"{hub}/v1/personal/find", json={"text": text}, headers={"Authorization": f"Bearer {token}"},
                        timeout=120)  # fmt: skip
    answer.raise_for_status()
    return answer.json()


def measure(hub: str = "", token: str = "") -> dict[str, dict[str, int]]:
    caught: Counter[str] = Counter()
    marked: Counter[str] = Counter()
    for path in sorted(LETTERS.glob("*.json")):
        letter = json.loads(path.read_text(encoding="utf-8"))
        table = personal.Table(None)
        found = [model_finds(hub, token, letter["text"])] if hub else []
        personal.found_in(table, [letter["text"]], {"words": [], "keep": []}, found)
        masked = table.mask(letter["text"])
        for kind, values in letter["marked"].items():
            for value in values:
                marked[kind] += 1
                caught[kind] += value not in masked
    return {kind: {"marked": marked[kind], "hidden": caught[kind]} for kind in sorted(marked)}


if __name__ == "__main__":
    args = sys.argv[1:]
    hub = args[args.index("--hub") + 1] if "--hub" in args else ""
    token = Path(args[args.index("--token") + 1]).read_text(encoding="utf-8").strip() if "--token" in args else ""
    result = measure(hub, token)
    total = sum(r["marked"] for r in result.values())
    hidden = sum(r["hidden"] for r in result.values())
    print(json.dumps({"by_kind": result, "hidden": hidden, "marked": total, "with_model": bool(hub)},
                     ensure_ascii=False, indent=1))  # fmt: skip
