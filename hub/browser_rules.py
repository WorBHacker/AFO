"""(78.2) The rules of the agent's browser (the catalog's «Браузер», @playwright/mcp): a step is judged by what it
touches - the element's words in the page's last description (Playwright's snapshot: each element with its [ref=…]),
and the words the model gave of it.

A password field, a payment, a purchase, accepting terms - refused (hub/person_only.py, as the desktop's control);
a form sent - a click on «Отправить», «Войти», «Подтвердить», a text typed with Enter, the key Enter itself - asked
every time, in a trusted chat too; going to a site - by the site's rule, as web_fetch (the short list, else asked;
this computer and its network - never)."""

from __future__ import annotations

import re
from typing import Any

from .person_only import FORBIDDEN, REFUSED, SENDS

SUBMIT_TOOL = "browser_submit"  # what the approval card asks: a form sent on a site, every time (class «send»)
SUBMITS = re.compile(
    r"войти|sign\s*in|log\s*in|подтверд|confirm|сохранить|\bsave\b|зарегистр|register|sign\s*up"
    r"|продолжить|continue",  # i18n: keep
    re.IGNORECASE,
)  # i18n: keep
REF = re.compile(r"\[ref=([\w-]+)\]")
PAGE_URL = re.compile(r"Page URL:\s*(\S+)")
TARGETED = frozenset({"browser_click", "browser_type", "browser_hover", "browser_select_option", "browser_drag"})


def line_of(snapshot: str, ref: str) -> str:
    """The page's description line of the element with this ref; '' - not in it."""
    if not ref:
        return ""
    mark = f"[ref={ref}]"
    return next((line.strip() for line in snapshot.splitlines() if mark in line), "")


def judge(tool: str, args: dict[str, Any], snapshot: str) -> tuple[str, str]:
    """(verdict, what): «refuse» - never (the words are REFUSED); «submit» - asked every time, `what` the element;
    «site» - by the site's rule, `what` the address; «ok» - as the tool's class says."""
    if tool == "browser_navigate":
        return "site", str(args.get("url") or "")
    if tool == "browser_fill_form":
        fields = args.get("fields") if isinstance(args.get("fields"), list) else []
        for field in fields:
            words = " ".join(str(field.get(k) or "") for k in ("name", "type")) if isinstance(field, dict) else ""
            line = line_of(snapshot, str(field.get("ref") or "")) if isinstance(field, dict) else ""
            if FORBIDDEN.search(f"{words} {line}") or (isinstance(field, dict) and FORBIDDEN.search(
                    str(field.get("value") or ""))):  # fmt: skip
                return "refuse", REFUSED
        return "ok", ""
    if tool == "browser_press_key":
        return ("submit", "Enter") if str(args.get("key") or "").lower() in ("enter", "return") else ("ok", "")
    if tool not in TARGETED:
        return "ok", ""
    target = " ".join(filter(None, (str(args.get("element") or ""), line_of(snapshot, str(args.get("ref") or "")))))
    typed = str(args.get("text") or "") + " " + " ".join(map(str, args.get("values") or []))
    if FORBIDDEN.search(target) or FORBIDDEN.search(typed):
        return "refuse", REFUSED
    if tool == "browser_type" and args.get("submit"):
        return "submit", target
    if tool == "browser_click" and (SENDS.search(target) or SUBMITS.search(target)):
        return "submit", target
    return "ok", ""


def page_of(output: str) -> tuple[str, str]:
    """What an answer of the browser says of the page: (its address, its description) - '' where it says none."""
    found = PAGE_URL.search(output or "")
    return (found.group(1) if found else ""), (output if REF.search(output or "") else "")
