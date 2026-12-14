"""A tool call a local model wrote as text (61.6; the user's complaint of 2026-11-17, «Стабилизация»).

llama-server fills an answer's `tool_calls` only when it knows the call by the model's chat template; a model that
writes the same JSON without the template's marks - in a json block, bare, or in <tool_call> marks the server did not
take - had its call shown in the chat and nothing done. The hub reads it now: a JSON object that names a tool the
model was given, with its arguments as an object, is that call, and it goes through the usual rights. Anything else
stays text - an example in prose, a JSON of other fields, a tool the model was not given.

What is read this way is a guess (the «Чаты» audit, Ч6). A tool's description printed by the model - its `parameters`
are a schema, not arguments - is no call, and neither is an object whose arguments do not fit the tool: one it must
have is missing, or one it does not have is there. A call that fits may still be an example («you could write the
file like this»): its id says where it came from (`PREFIX`), and what acts is shown to the person first, whatever
the chat's mode (hub/chat.py)."""

from __future__ import annotations

import json
import re
import uuid
from typing import Any

MARKED = re.compile(r"<(tool_call|function_call)>\s*(.*?)\s*</\1>", re.S | re.I)
FENCED = re.compile(r"```[A-Za-z_]*[ \t]*\n(.*?)```", re.S)
LONGEST = 50_000  # characters of an answer looked through: a call is short, a long answer is prose
DECODER = json.JSONDecoder()
OPENERS = re.compile(r"[\[{\s]+")
PREFIX = "text_call_"  # the id of a call read from text


def from_text(call_id: object) -> bool:
    """Whether a call was read from a model's text, not given by its server as a call."""
    return str(call_id).startswith(PREFIX)


def _objects(text: str) -> list[Any]:
    """The JSON values standing alone in `text`, in order: each that a `{` or `[` begins and that parses whole."""
    found: list[Any] = []
    at = 0
    while (start := _next_open(text, at)) >= 0:
        try:
            value, end = DECODER.raw_decode(text, start)
        except RecursionError:  # brackets nested without end - a model that loops: none of them begins a call (Ч68)
            at = OPENERS.match(text, start).end()
            continue
        except ValueError:
            at = start + 1
            continue
        found.append(value)
        at = end
    return found


def _next_open(text: str, at: int) -> int:
    braces = [i for i in (text.find("{", at), text.find("[", at)) if i >= 0]
    return min(braces) if braces else -1


def _call(value: Any, names: set[str], schemas: dict[str, Any]) -> dict[str, Any] | None:
    """{name, input} of one call written as an object - its own shape, or OpenAI's {function: {...}} - else None."""
    if not isinstance(value, dict):
        return None
    if isinstance(value.get("function"), dict):
        value = value["function"]
    name = value.get("name")
    args = next((value[k] for k in ("arguments", "parameters", "input", "args") if k in value), None)
    if isinstance(args, str):
        try:
            args = json.loads(args or "{}")
        except ValueError, RecursionError:
            return None
    if not isinstance(name, str) or name not in names or not isinstance(args, dict):
        return None
    if "description" in value or _is_schema(args) or not _fits(args, schemas.get(name)):
        return None  # the tool as it was described to the model, or not a call of it
    return {"name": name, "input": args}


def _is_schema(args: dict[str, Any]) -> bool:
    return args.get("type") == "object" and isinstance(args.get("properties"), dict)


def _fits(args: dict[str, Any], schema: Any) -> bool:
    """Whether `args` may be a call's arguments by the tool's schema: what it requires is there, and nothing it does
    not have - when the schema names its arguments and does not allow others. No schema at hand: anything fits."""
    if not isinstance(schema, dict):
        return True
    known = schema.get("properties")
    if any(key not in args for key in schema.get("required") or []):
        return False
    if isinstance(known, dict) and known and schema.get("additionalProperties") in (None, False):
        return all(key in known for key in args)
    return True


def found(text: str, names: set[str], schemas: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """The calls of tools in `names` that `text` writes out - {id, name, input} each, in order, once each; [] - none.
    Marked and fenced ones are looked at first; JSON standing bare in the prose only when there are none. `schemas`:
    the tools' parameters by name - what does not fit its tool's is not a call."""
    if not names or not text or len(text) > LONGEST:
        return []
    parts = [m.group(2) for m in MARKED.finditer(text)] + [m.group(1) for m in FENCED.finditer(text)]
    values = [v for part in parts for v in _objects(part)] or _objects(text)
    calls: list[dict[str, Any]] = []
    for value in values:
        for item in value if isinstance(value, list) else [value]:
            call = _call(item, names, schemas or {})
            if call is not None and call not in calls:
                calls.append(call)
    return [{"id": f"{PREFIX}{uuid.uuid4().hex[:12]}", **call} for call in calls]
