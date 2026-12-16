"""A long chat: 1000 messages (code, lists, tables, tool calls) read from the hub and opened in the window."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from starlette.testclient import TestClient
from test_ui import FakeClient, QApplication, wait_until

from app import render
from app.ui import rows
from common.paths import data_paths
from hub import store
from hub.server import create_app
from hub.settings import HubSettings

from .stand import Clock, note

PAIRS = 500
CODE = "\n".join(f"    total += item.price * {n}  # строка {n}" for n in range(15))


def answer(n: int) -> str:
    text = (f"### Ответ {n}\n\nВот что получилось: функция считает **итог** и `проверяет` данные.\n\n"
            f"- первый шаг\n- второй шаг\n- третий шаг\n\n```python\ndef total_{n}(items):\n    total = 0\n"
            f"    for item in items:\n{CODE}\n    return total\n```\n\nГотово.")  # fmt: skip
    if n % 10 == 0:
        text += "\n\n| файл | строк |\n|---|---|\n| a.py | 10 |\n| b.py | 20 |"
    return text


def fill(conn, cid: str) -> None:
    for n in range(PAIRS):
        store.add_message(conn, cid, "user", [{"type": "text", "text": f"Вопрос {n}: как посчитать итог?"}])
        content = [{"type": "reasoning", "text": "подумать " * 30}] if n % 3 == 0 else []
        content.append({"type": "text", "text": answer(n)})
        if n % 5 == 0:
            content.append({"type": "tool_call", "id": f"t{n}", "name": "read_file",
                            "input": {"project": "p", "path": f"src/m{n}.py"}})  # fmt: skip
        store.add_message(conn, cid, "assistant", content, model_id="anthropic/claude-opus-5-5")
        if n % 5 == 0:
            output = "\n".join(f"{i}| print({i})" for i in range(80))
            store.add_message(conn, cid, "tool", [{"type": "tool_result", "id": f"t{n}", "name": "read_file",
                                                   "output": output}])  # fmt: skip


def prose(paragraphs: int) -> str:
    """A long answer with no code (Design.md, Д9.3): headings, lists, a quote and a table among plain paragraphs."""
    blocks = []
    for n in range(paragraphs):
        if n % 10 == 3:
            blocks.append(f"## Часть {n}")
        if n % 10 == 6:
            blocks.append(f"- пункт {n}: **важное**\n- второй пункт с [ссылкой](https://example.com/{n})\n- третий")
        elif n % 10 == 8:
            blocks.append(f"> Цитата {n}: так сказано в документации, и это стоит помнить при каждой правке.")
        elif n == paragraphs // 2:
            blocks.append("| файл | строк |\n|---|---|\n| a.py | 10 |\n| b.py | 20 |")
        else:
            blocks.append(f"Абзац {n}: функция считает **итог**, проверяет `данные` и пишет отчёт. " * 3)
    return "\n\n".join(blocks)


def test_a_long_answer_without_code_streams(qapp):
    """Д9.3: an answer of 40 paragraphs and no code, streamed - how long one update of it holds the window's thread
    (the render of the row, the pieces laid out again) and the frame after it, and how much is laid out again; and
    its end, when it is one piece again. Measured 2026-12-08, the answer one piece: an update 7.2 ms on average,
    11.4-12.3 at its longest, 10 472 characters of HTML laid out again each; a piece a paragraph: 2.7-3.1 and 3.9-5.2,
    892."""
    import time

    import shiboken6
    from test_ui import event, opened

    from app.ui.main import QuickApp

    text = prose(40)
    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        app.attach(FakeClient(), start_events=False)
        wait_until(lambda: not app.bg.busy)
        opened(app)
        swapped = []
        quick.window.frameSwapped.connect(lambda: swapped.append(1))

        def pieces() -> dict[int, str]:
            found, todo = {}, [quick.window.contentItem()]
            while todo:
                item = todo.pop()
                todo.extend(item.childItems())
                if item.metaObject().className().startswith(("Prose", "CodeBlock")):
                    found[shiboken6.getCppPointer(item)[0]] = item.property("html")
            return found

        app.on_event(event("chat.run_started", model_id="llama-swap/coder"))
        updates, frames, laid, chars, before = [], [], [], [], {}
        step = 60  # ~80 ms of a model that writes ~50 tokens a second
        for end in range(step, len(text) + step, step):
            app.on_event(event("chat.delta", kind="content", text=text[end - step : end]))
            app.pane._render_timer.stop()
            began = time.perf_counter()
            app.pane._render_live()
            updates.append(time.perf_counter() - began)
            swapped.clear()
            began = time.perf_counter()
            while not swapped and time.perf_counter() - began < 2:
                QApplication.processEvents()
            frames.append(time.perf_counter() - began)
            after = pieces()
            again = [html for at, html in after.items() if before.get(at) != html]
            laid.append(len(again))
            chars.append(sum(len(h) for h in again))
            before = after
        pieces_streamed = len(app.pane.messages.rows[-1]["segments"])
        with Clock() as parsed:
            for _ in range(10):
                rows.live_segments(text)
        final = {"id": 3, "role": "assistant", "model_id": "llama-swap/coder", "usage": None,
                 "content": [{"type": "text", "text": text}]}  # fmt: skip
        with Clock() as ended:
            app.on_event(event("chat.message", message=final))
        assert len(app.pane.messages.rows[-1]["segments"]) == 1
        last = len(updates) // 10  # the answer at its longest
        note("окно: ответ в 40 абзацев без кода пишется — обновление, в среднем", 1000 * sum(updates) / len(updates),
             "мс", 30)  # fmt: skip
        note("  обновление, последние 10 %", 1000 * sum(updates[-last:]) / last, "мс", 40)
        note("  из него разбор markdown целиком (Python)", parsed.s * 100, "мс", 30)
        note("  кадр после обновления, последние 10 %", 1000 * sum(frames[-last:]) / last, "мс", 30)
        note("  кусков разложено заново за обновление, последние 10 %", sum(laid[-last:]) / last, "шт", 3)
        note("  знаков HTML разложено заново за обновление, последние 10 %", sum(chars[-last:]) / last, "шт", 4000)
        note("  кусков в ответе, пока пишется", pieces_streamed, "шт", 100)
        note("  ответ дописан: снова один кусок, один раз", ended.s * 1000, "мс", 200)
        assert quick.warnings == []
    finally:
        quick.close()


def test_long_reasoning_opened_as_one_text(qapp):
    """24.2: a finished reasoning up to Thinking.qml's `wholeSize` (100 000 characters) is one text - a selection
    goes through it; opening it lays it all out at once."""
    import time

    from app.ui.main import QuickApp

    reasoning = ("Сначала проверю, что функция получает список, а не генератор; потом тесты рядом. " * 3 + "\n") * 400
    reasoning = reasoning[:100_000]
    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        fake = FakeClient()
        fake.histories["c1"] = {"id": "c1", "title": "Размышления", "busy": False, "messages": [
            {"id": 1, "role": "user", "model_id": None, "usage": None, "content": [{"type": "text", "text": "?"}]},
            {"id": 2, "role": "assistant", "model_id": "llama-swap/coder", "usage": None,
             "content": [{"type": "reasoning", "text": reasoning}, {"type": "text", "text": "Ответ."}]},
        ]}  # fmt: skip
        app.attach(fake, start_events=False)
        wait_until(lambda: not app.bg.busy)
        app.openChat("c1")
        wait_until(lambda: len(app.pane.messages.rows) == 2)
        for _ in range(10):
            QApplication.processEvents()
        swapped = []
        quick.window.frameSwapped.connect(lambda: swapped.append(time.perf_counter()))
        began = time.perf_counter()
        app.pane.toggleThinking(1)
        wait_until(lambda: swapped, timeout=10)

        def one() -> bool:
            todo = [quick.window.contentItem()]
            while todo:
                item = todo.pop()
                todo.extend(item.childItems())
                if item.objectName() == "thinkingParts":
                    found = [c for c in item.childItems() if c.property("part") is not None]
                    if len(found) == 1 and found[0].property("text") == reasoning:
                        return True
            return False

        wait_until(one)
        note("окно: открыть размышления в 100 000 знаков одним текстом", (swapped[0] - began) * 1000, "мс", 100)
        assert quick.warnings == []
    finally:
        quick.close()


def test_the_window_rests_while_an_answer_waits(qapp):
    """24.5: frames and CPU over 3 s with nothing new on screen - an answer waiting (the pulsing dot), then after it -
    in a 1000-message chat at 2560×1400."""
    import time

    from test_ui import event

    from app.ui.main import QuickApp

    messages = []
    for n in range(PAIRS):
        messages.append({"id": len(messages) + 1, "role": "user", "model_id": None, "usage": None,
                         "content": [{"type": "text", "text": f"Вопрос {n}"}]})  # fmt: skip
        messages.append({"id": len(messages) + 1, "role": "assistant", "model_id": "llama-swap/coder", "usage": None,
                         "content": [{"type": "text", "text": answer(n)}]})  # fmt: skip
    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        quick.window.resize(2560, 1400)
        app = quick.controller
        fake = FakeClient()
        fake.histories["c1"] = {"id": "c1", "title": "Длинный", "busy": False, "messages": messages}
        app.attach(fake, start_events=False)
        wait_until(lambda: not app.bg.busy)
        app.openChat("c1")
        wait_until(lambda: len(app.pane.messages.rows) >= PAIRS, timeout=60)
        swapped = []
        quick.window.frameSwapped.connect(lambda: swapped.append(1))

        def quiet() -> tuple[float, float]:
            for _ in range(50):
                QApplication.processEvents()
                time.sleep(0.01)
            swapped.clear()
            with Clock() as clock:
                began = time.perf_counter()
                while time.perf_counter() - began < 3:
                    QApplication.processEvents()
                    time.sleep(0.002)
            return len(swapped) / clock.s, clock.cpu / clock.s * 100

        app.on_event(event("chat.run_started", model_id="llama-swap/coder"))
        app.on_event(event("chat.delta", kind="content", text="Ответ идёт"))
        app.pane._render_live()
        waiting, waiting_cpu = quiet()
        app.on_event(event("chat.done", message_id=PAIRS * 2 + 1))
        app.pane._render_live()
        after, after_cpu = quiet()
        note("окно: ответ ждёт, нового нет — кадров в секунду", waiting, "шт", 5)
        note("  CPU окна, % ядра", waiting_cpu, "%", 25)
        note("окно: после ответа — кадров в секунду", after, "шт", 2)
        note("  CPU окна, % ядра", after_cpu, "%", 25)
        assert quick.warnings == []
    finally:
        quick.close()


def test_a_long_chat_from_the_hub_and_in_the_window(qapp):
    from app.ui.main import QuickApp

    hub = create_app(HubSettings(paths=data_paths(), llama_swap_url="http://127.0.0.1:9", status_interval_s=0,
                                 process_interval_s=0))  # fmt: skip
    with TestClient(hub, base_url="http://127.0.0.1:8765") as client:
        client.headers["Authorization"] = "Bearer " + (data_paths().tokens / "app.token").read_text(encoding="utf-8")
        cid = client.post("/v1/conversations", json={"title": "Длинный"}).json()["id"]
        hub.state.db.call(lambda conn: fill(conn, cid))
        client.get(f"/v1/conversations/{cid}")  # warm
        with Clock() as read:
            got = client.get(f"/v1/conversations/{cid}")
        history = got.json()
    assert len(history["messages"]) == PAIRS * 2 + PAIRS // 5
    note("хаб: чат из 1000 сообщений, GET", read.s * 1000, "мс", 200)
    note("хаб: его ответ", len(got.content) / 1024, "КБ", 2000)

    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        fake = FakeClient()
        fake.histories["c1"] = {**history, "id": "c1"}
        app.attach(fake, start_events=False)
        wait_until(lambda: not app.bg.busy)
        with Clock() as built:
            rows.rows_for(history["messages"], app.models)
        note("окно: строки чата, первый раз после старта", built.s * 1000, "мс", 3000)
        render._highlighted.cache_clear()  # another chat's code: nothing of it coloured yet

        shown = Clock()
        real = app.pane._show_conversation

        def timed(*args, **kwargs):  # (problem 335) as it is called now - `seen=` came later: the chat was never shown
            with shown:
                real(*args, **kwargs)

        app.pane._show_conversation = timed
        with Clock() as opened:
            app.openChat("c1")
            wait_until(lambda: len(app.pane.messages.rows) >= PAIRS, timeout=60)
        note("окно: открыть чат, всего", opened.s * 1000, "мс", 4000)
        note("окно: из них поток окна занят", shown.s * 1000, "мс", 300)

        # a theme switch renders again the rows in sight, the others as the scroll comes to them (24.3)
        for _ in range(30):
            QApplication.processEvents()
        made = []
        real_restyled = rows.restyled
        rows.restyled = lambda row: made.append(1) or real_restyled(row)
        try:
            with Clock() as themed:
                app.setTheme("dark" if not app.theme.dark else "light")
        finally:
            rows.restyled = real_restyled
        note("окно: смена темы в этом чате", themed.s * 1000, "мс", 300)
        note("  строк отрисовано заново сразу", len(made), "шт", 60)
        assert made and quick.warnings == []
    finally:
        quick.close()
