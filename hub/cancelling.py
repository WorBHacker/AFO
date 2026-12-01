"""Ending a background task for sure (the audit of internal errors, ВО89).

`task.cancel()` and then `await task` waits for ever when the cancel is lost - and it can be. A cancel that lands
while httpx (anyio) is connecting is now and then taken by anyio for its own: the request goes on, and a task that
is a loop - one question every round - never ends. Seen 2026-12-01: the whole test run stood for five hours at
`StatusMonitor.stop`; against a real local server one cancel of 6000 was lost (anyio 4.15.1, httpx 0.28.1, Python
3.14.7), and the second cancel ended the task.

`ended` says cancel() again until the tasks have ended, and after a time leaves them behind - with a line in the
log - so that what called it goes on: the hub's end above all.
"""

from __future__ import annotations

import asyncio
import logging

log = logging.getLogger("hub.cancelling")

AGAIN_S = 1.0  # a task that goes on this long after cancel() is told again
LIMIT_S = 30.0  # and one that goes on this long is left behind


async def ended(*tasks: asyncio.Future | None, again_s: float | None = None, limit_s: float | None = None) -> bool:
    """Cancels the tasks and waits for their end - True when every one has ended, False when some were left behind
    after `limit_s`. cancel() is said every `again_s` to those that still go on: a task that takes its time over its
    own end is told more than once, as it would be by the loop's own close. A task's own failure is not raised: the
    caller is stopping, and a part that fell before is not what stops the rest; it is written to the log."""
    again_s = AGAIN_S if again_s is None else again_s
    limit_s = LIMIT_S if limit_s is None else limit_s
    known = [task for task in tasks if task is not None]
    left = {task for task in known if not task.done()}
    loop = asyncio.get_running_loop()
    deadline = loop.time() + limit_s
    while left:
        for task in left:
            task.cancel()
        wait = min(again_s, deadline - loop.time())
        if wait <= 0:
            log.error("left behind, still going %g s after cancel(): %s", limit_s, "; ".join(sorted(map(repr, left))))
            break
        _, left = await asyncio.wait(left, timeout=wait)
    for task in known:
        if task.done() and not task.cancelled() and (failure := task.exception()) is not None:
            log.info("a task being stopped had failed: %r - %r", task, failure)
    return not left
