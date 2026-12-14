"""A conversation that grew past the model's context window (D14, D22): the request still fits.

Every step of a chat or an agent's run sends the whole conversation; a long task (an autonomous agent looking at a
window again and again - each look a long tree of elements) outgrows the window, and the model refuses ("prompt
leaves no room to answer"). Before each request the prompt is measured (roughly: characters / 3, safe for Russian,
English and code alike) against the window less room for the answer and the tool definitions; when it is over:

1. the oldest tool results give way first - each becomes a one-line note of what it was (the call and its answer
   stay paired, as providers require) -, and the long arguments of the oldest calls with them, the text a write_file
   wrote, an edit's strings (portion 6 of «Стабилизация»: the file is on the disk);
2. then long old texts keep only their beginning and end;
   - but not the person's last own message, wherever it stands: it is the task the model is at work on, and a long
   one (a spec sent as a file) lost its middle after four steps of work (the «Чаты» audit, Ч15);
3. the last messages stay whole while that is enough - the model works from them; a small window takes their tool
   results too, all but the very last;
4. then the very last result keeps its beginning and end, as much as the window has left (2026-10-28: an agent with
   an 8K model looked at a whole Telegram chat - 250 elements, ~6800 tokens - and the run ended). When even that is
   not enough,
5. the oldest messages of the chat are left out of the request, whole exchanges from its start, a note of the hub's
   in their place with a line of each of the last of them (the «Чаты» audit, Ч5: a long chat of plain questions and
   answers has nothing steps 1-4 shorten, and every message past the window ended «Разговор не помещается в
   модель»). Never past the task at hand; the last messages go too only once the provider has refused the request
   as too long (`hard`) - the guess errs on the long side, and a request a little over it is often taken; the place
   it cuts at moves FOLD_STEP exchanges at a time and leaves room to grow into, so the requests between two moves
   begin the same (the prompt cache);
6. then the task itself keeps its beginning and end; when even that is not enough, the request goes as it is and the
   provider says so (in plain words: «Разговор не помещается в модель»).
Before all of it, a chat with projects drops the context layers a later message replaced (hub/context.py,
`without_replaced`; the «Чаты» audit of 2026-12-14, Ч32). And always: a look at a window (screen_look - a long tree
of its elements) is stale once the agent has looked again; the older looks go as a note, LOOKS_BATCH at a time, so the
last LOOKS_KEPT to LOOKS_KEPT + LOOKS_BATCH - 1 go whole - the request stays small and fast, and most requests only
add to the one before: a note in place of a look changes the request from there on, and the prompt cache (the
provider's, llama.cpp's own) writes everything after it again (D46, step 13.9: one at a time, that was every step of an
agent looking at a window).

The measure is a guess; the model's own count of the last request (its usage) corrects it for the next one, and a
request the provider still refuses as too long ("exceeds the context window: prompt (N tokens)") is shortened by
that count and sent again (hub/chat.py).

The stored conversation stays whole: only the request is shortened.
"""

from __future__ import annotations

import json
import math
import re
from typing import Any

CHARS_PER_TOKEN = 3.0
IMAGE_TOKENS = 1200  # a picture sent with a message (models count 250 to 1600 for one)
KEEP_TAIL = 8  # the last messages stay whole
TOOL_MIN = 400  # a tool result shorter than this is not worth cutting
TEXT_MAX = 2000  # an old text longer than this keeps its beginning and end
STUB = ("[{name}: прежний результат ({chars} знаков) убран, чтобы разговор поместился в контекст модели; "
        "вызовите снова, если он нужен]")  # fmt: skip  # i18n: keep
CALL_STUB = ("[{chars} знаков этого вызова убрано, чтобы разговор поместился в контекст модели; вызов выполнен - что "
             "он записал, лежит на диске, прочитайте файл, если нужно]")  # fmt: skip  # i18n: keep
SIGNED = frozenset({"signature", "data", "thoughtSignature", "encrypted_content"})  # thinking, as services sign it
LOOKS = frozenset({"screen_look"})  # stale once the agent looked again
LOOKS_KEPT = 2
LOOKS_BATCH = 3
STALE = ("[{name}: прежний осмотр окна ({chars} знаков) убран — окно с тех пор менялось; "
         "смотрите последний осмотр]")  # fmt: skip  # i18n: keep
OVERFLOW = re.compile(r"(?i)exceed\w*\s+(?:the\s+)?(?:available\s+)?context|context\s+(?:window|length)|"
                      r"maximum\s+context|prompt\s+is\s+too\s+long|too\s+many\s+tokens|"
                      r"token\s+count\b[^.]*\bexceeds")  # fmt: skip  # the last: Gemini's and Vertex's (Ч67)
LAST_MIN = 1500  # the very last result keeps at least this many characters
FOLD_TO = 0.8  # the oldest messages left out: the request takes this share of its room after it
FOLD_STEP = 4  # ... and whole exchanges go this many at a time
FOLD_LINES, FOLD_LINE = 8, 120  # of what was left out: the last messages, the start of each
FOLDED = ("[The hub left the {count} earliest messages of this conversation out of this request: the conversation no "
          "longer fits your context window. The user still sees all of them. The last of them, shortened:\n{lines}\n"
          "If you need more of what was said before, ask the user.]")  # fmt: skip
CUT = ("\n[… урезано, чтобы поместиться в контекст модели: {kept} знаков из {chars}. Нужна середина - смотрите частью "
       "(screen_look с part= или find=) или читайте меньше за раз …]\n")  # fmt: skip  # i18n: keep


def tokens(value: Any) -> int:
    """About how many tokens a message (or the tool definitions) takes; a picture sent with it counts as
    IMAGE_TOKENS, not as the length of its base64."""
    if not value:
        return 0
    if isinstance(value, dict) and value.get("images"):
        rest = {k: v for k, v in value.items() if k != "images"}
        return tokens(rest) + IMAGE_TOKENS * len(value["images"])
    if isinstance(value, dict) and value.get("provider_raw"):
        value = _replayed(value)
    return int(len(json.dumps(value, ensure_ascii=False, default=str)) / CHARS_PER_TOKEN) + 4


def _replayed(entry: dict[str, Any]) -> dict[str, Any]:
    """An assistant turn that goes back to its service as that service's own blocks, as it is measured: the blocks
    in place of the text and the calls they hold - not both, and not the rest of the stored answer (Ч33: a chat of a
    cloud model's answers looked twice as long as it is, was shortened early and its cost's ceiling doubled). What
    a chat API keeps beside the text (DeepSeek's reasoning_content) is added to it. A signature is the thinking
    encrypted: nearly two characters for each of the text it stands for."""
    raw = entry["provider_raw"]
    rest = {k: v for k, v in entry.items() if k not in ("provider", "provider_raw")}
    blocks = (raw.get("content") or raw.get("output")) if isinstance(raw, dict) else None
    if not blocks:
        return {**rest, "kept": raw}
    blocks = blocks.get("parts") if isinstance(blocks, dict) else blocks
    halved = [{k: v[: len(v) // 2] if k in SIGNED and isinstance(v, str) else v for k, v in b.items()}
              if isinstance(b, dict) else b for b in blocks or []]  # fmt: skip
    return {"role": entry["role"], "content": halved}


def estimate(prompt: list[dict[str, Any]], tools: list[dict] | None = None) -> int:
    return sum(tokens(entry) for entry in prompt) + tokens(tools)


def calibrate(actual: int, prompt: list[dict[str, Any]], tools: list[dict] | None = None) -> float:
    """How much the guess fell short of the model's own count of a request (at least 1)."""
    guessed = estimate(prompt, tools)
    return max(1.0, actual / guessed) if actual > 0 and guessed > 0 else 1.0


def cut_usage(usage: dict[str, Any], model: dict[str, Any], messages: list[dict[str, Any]],
              tools: list[dict[str, Any]] | None, received: int) -> dict[str, Any]:  # fmt: skip
    """The count of an answer cut off before its end - by its client's leaving (/v1/openai, ВО53), by «Стоп» in a
    chat (the «Чаты» audit, Ч12) or by the provider, its connection closed midway (ВО79) -, an estimate: the
    provider's own figures where it had them, and where it had not - the chat API's count of the prompt comes with the
    answer's end, which never came - the size of what was sent and of the `received` characters, by this module's
    measure. The prompt counts once an answer began or the model is a
    cloud one: a local request may not have reached its model yet (the card's gate, a model loading)."""
    prompt = int(usage.get("input_tokens") or 0)
    answer = max(int(usage.get("output_tokens") or 0), math.ceil(received / CHARS_PER_TOKEN))
    if not prompt and (received or model["locality"] == "cloud"):
        prompt = estimate(messages, tools)
    out = {**usage, "input_tokens": prompt, "output_tokens": answer, "estimated": 1}
    if (prompt, answer) != (int(usage.get("input_tokens") or 0), int(usage.get("output_tokens") or 0)):
        out.pop("cost_microusd", None)  # the provider's own price was of its count: this one goes by the catalog's
    return out


def overflow(detail: str) -> int | None:
    """A provider's refusal of a request too long for the model: the tokens it counted (0 when it did not say);
    None - not that refusal."""
    if not OVERFLOW.search(detail or ""):
        return None
    counted = re.search(
        r"(?i)(?:prompt|request)\s*\((\d+)\s*tokens?\)|(\d+)\s*(?:input\s+)?tokens?\s*>"
        r"|token\s+count\s*(?:is\s*)?\(?(\d+)\)?"
        r'|"n_prompt_tokens"\s*:\s*(\d+)',
        detail,
    )  # llama.cpp: «request (15961 tokens) exceeds …»
    return int(next(g for g in counted.groups() if g)) if counted else 0


def stale_looks(out: list[dict[str, Any]]) -> int:
    """The stale looks at a window as a note (in place), whole batches of LOOKS_BATCH of them; how many."""
    looks = [i for i, entry in enumerate(out) if entry["role"] == "tool" and entry.get("name") in LOOKS
             and isinstance(entry.get("content"), str) and len(entry["content"]) > TOOL_MIN]  # fmt: skip
    gone = max(len(looks) - LOOKS_KEPT, 0) // LOOKS_BATCH * LOOKS_BATCH
    for i in looks[:gone]:
        out[i] = {**out[i], "content": STALE.format(name=out[i]["name"], chars=len(out[i]["content"]))}
    return gone


def call_stubs(calls: Any) -> list[dict[str, Any]] | None:
    """Calls with their long text arguments - the text a write_file wrote, an edit's strings - as a note
    («Стабилизация», portion 6: a chat whose model wrote many big files outgrew its window with them, the results
    short); None - none is long. The calls themselves - their ids and names - stay, paired with their results."""
    if not isinstance(calls, list):
        return None
    out, changed = [], False
    for call in calls:
        args = call.get("input") if isinstance(call, dict) else None
        if isinstance(args, dict) and any(isinstance(v, str) and len(v) > TOOL_MIN for v in args.values()):
            call = {**call, "input": {k: CALL_STUB.format(chars=len(v)) if isinstance(v, str) and len(v) > TOOL_MIN
                                      else v for k, v in args.items()}}  # fmt: skip
            changed = True
        out.append(call)
    return out if changed else None


def room(window: int) -> int:
    """What a request may take of a window: the rest is the answer's."""
    return window - max(2048, window // 8)


def filled(usage: dict[str, Any], window: int | None, shortened: int = 0) -> dict[str, Any] | None:
    """How full the model's window is after an answer (stage 40), for the window under its input: what the last
    request carried and the answer to it - the next request carries both (a model's reasoning may stay out of it:
    the figure is a little over, the next count corrects it). `shortened`: that request was already fitted here.
    None when the model said nothing of its count (a cancelled answer)."""
    used = int(usage.get("input_tokens") or 0) + int(usage.get("output_tokens") or 0)
    if not used:
        return None
    return {"used": used, "window": window or None, "shortened": bool(shortened),
            "estimated": bool(usage.get("estimated"))}  # fmt: skip


def over(prompt: list[dict[str, Any]], window: int | None, tools: list[dict] | None, scale: float) -> bool:
    """Whether the request, as it is, is past what it may take of the window - as `fit` guesses."""
    return bool(window) and estimate(prompt, tools) * scale > room(window)


def fit(prompt: list[dict[str, Any]], *, window: int | None, tools: list[dict] | None = None, scale: float = 1.0,
        whole: int | None = None, hard: bool = False) -> tuple[list[dict[str, Any]], int]:  # fmt: skip
    """The prompt with its stale looks as notes and shortened to fit `window` tokens (see the module's text), and how
    many messages were shortened; `scale` - how much the guess falls short for this model (calibrate); `whole` - where
    in the prompt the person's last own message is: the task at hand, cut only when nothing else is left; `hard` -
    the provider has refused this request as too long: the last messages may be left out too."""
    out = [dict(entry) for entry in prompt]
    shortened = stale_looks(out)
    if not window:
        return (out, shortened) if shortened else (prompt, 0)

    def cost(value: Any) -> float:  # the guess, as this model counts
        return tokens(value) * scale

    budget = room(window) - cost(tools)
    total = sum(cost(entry) for entry in out)
    if total <= budget:
        return (out, shortened) if shortened else (prompt, 0)
    end = max(len(out) - KEEP_TAIL, 0)
    prompt_whole = out[whole] if whole is not None and whole < len(out) else None
    for i in range(end):  # 1. the oldest tool results - and the long arguments of the oldest calls
        entry = out[i]
        if entry["role"] == "assistant" and (calls := call_stubs(entry.get("tool_calls"))) is not None:
            before = cost(entry)
            entry["tool_calls"] = calls
            entry.pop("provider_raw", None)  # the provider's own blocks would bring the arguments back
            entry.pop("provider", None)
            total -= before - cost(entry)
            shortened += 1
            if total <= budget:
                return out, shortened
            continue
        text = entry.get("content") or ""
        if entry["role"] != "tool" or not isinstance(text, str) or len(text) <= TOOL_MIN:
            continue
        before = cost(entry)
        entry["content"] = STUB.format(name=entry.get("name") or "инструмент", chars=len(text))  # i18n: keep
        total -= before - cost(entry)
        shortened += 1
        if total <= budget:
            return out, shortened
    for i in range(end):  # 2. long old texts: their beginning and end
        entry = out[i]
        text = entry.get("content") or ""
        if entry["role"] not in ("user", "assistant") or not isinstance(text, str) or len(text) <= TEXT_MAX:
            continue
        if i == whole:
            continue
        before = cost(entry)
        entry["content"] = text[:1200] + "\n[…]\n" + text[-400:]
        entry.pop("provider_raw", None)  # the provider's own blocks would bring the whole text back
        entry.pop("provider", None)
        total -= before - cost(entry)
        shortened += 1
        if total <= budget:
            return out, shortened
    for i in range(end, len(out) - 2):  # 3. a small window: the recent tool results too, all but the last
        entry = out[i]
        text = entry.get("content") or ""
        if entry["role"] != "tool" or not isinstance(text, str) or len(text) <= TOOL_MIN:
            continue
        before = cost(entry)
        entry["content"] = STUB.format(name=entry.get("name") or "инструмент", chars=len(text))  # i18n: keep
        total -= before - cost(entry)
        shortened += 1
        if total <= budget:
            return out, shortened
    last = next((i for i in range(len(out) - 1, -1, -1) if out[i]["role"] == "tool"), None)
    text = out[last].get("content") if last is not None else None
    if isinstance(text, str) and len(text) > LAST_MIN:  # 4. the very last result: its beginning and end
        entry = out[last]
        others = total - cost(entry)
        keep = max(LAST_MIN, int((budget - others) * CHARS_PER_TOKEN / scale) - len(CUT) - 300)  # its fields, escapes
        if keep < len(text):
            head = keep * 2 // 3
            entry["content"] = text[:head] + CUT.format(kept=keep, chars=len(text)) + text[-(keep - head) :]
            shortened += 1
    total = sum(cost(entry) for entry in out)
    if total > budget:  # 5. the oldest messages are left out, a note in their place
        out, left = _fold(out, budget, total, cost, whole, len(out) - 1 if hard else end)
        shortened += left
        whole = None if whole is None else next((i for i, entry in enumerate(out) if entry is prompt_whole), None)
    task = out[whole].get("content") if whole is not None and whole < len(out) - KEEP_TAIL else None
    if isinstance(task, str) and len(task) > TEXT_MAX and sum(cost(entry) for entry in out) > budget:
        out[whole]["content"] = task[:1200] + "\n[…]\n" + task[-400:]  # 6. the task itself: nothing else is left
        shortened += 1
    return out, shortened


def _fold(out: list[dict[str, Any]], budget: float, total: float, cost: Any, whole: int | None, stop: int
          ) -> tuple[list[dict[str, Any]], int]:  # fmt: skip
    """`out` with its oldest messages left out and a note in their place, and how many went: none from `stop` on, none
    past the task at hand (`whole`). Whole exchanges go: the cut is before a user turn, so a call and its results go
    or stay together and what is left begins with a user turn. The context layers among them stay (system
    messages)."""
    first = next((i for i, entry in enumerate(out) if entry["role"] != "system"), len(out))
    stop = min(stop, whole) if whole is not None else stop
    marks = [i for i in range(first + 1, min(stop, len(out) - 1) + 1) if out[i]["role"] == "user"]
    if not marks:
        return out, 0
    note = cost({"role": "user", "content": "x" * (len(FOLDED) + FOLD_LINES * (FOLD_LINE + 8))})

    def left(mark: int) -> float:  # what the request takes with everything before `mark` left out
        return total + note - sum(cost(entry) for entry in out[first:mark] if entry["role"] != "system")

    stepped = [mark for n, mark in enumerate(marks, 1) if n % FOLD_STEP == 0]
    cut = next((mark for mark in stepped if left(mark) <= budget * FOLD_TO), None)
    if cut is None:  # no room to grow into is to be had: just enough, the last messages too when it takes them
        cut = next((mark for mark in marks if left(mark) <= budget), marks[-1])
    gone = [entry for entry in out[first:cut] if entry["role"] != "system"]
    said = [entry for entry in gone if entry["role"] in ("user", "assistant") and isinstance(entry.get("content"), str)
            and entry["content"].strip()]  # fmt: skip
    lines = "\n".join(f"{'user' if entry['role'] == 'user' else 'you'}: {_start(entry['content'])}"
                      for entry in said[-FOLD_LINES:])  # fmt: skip
    note = {"role": "user", "content": FOLDED.format(count=len(gone), lines=lines)}
    layers = [entry for entry in out[first:cut] if entry["role"] == "system"]
    return [*out[:first], note, *layers, *out[cut:]], len(gone)


def _start(text: str) -> str:
    line = " ".join(text.split())
    return line if len(line) <= FOLD_LINE else line[:FOLD_LINE] + "…"
