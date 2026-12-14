"""A conversation longer than the model's window still gets an answer (D14, D22): the request is shortened - stale
looks at a window always, then the oldest tool results, then long old texts - and the last messages, the system
prompt and the stored conversation stay whole; the model's own count corrects the guess, and a request it still
refuses as too long goes again, shorter. An agent's runs looking at Telegram outgrew Flash-Next's 64K twice
(2026-10-28: 66 855 and 69 627 tokens)."""

import itertools

from hub import fit, store
from hub.gateway.base import Model, ProviderError, StreamEvent
from tests.test_chat import WS_HOST, auth, drain_until, hub, register_fake  # noqa: F401 - the hub fixture


def long_run(results: int, size: int, name: str = "read_file") -> list[dict]:
    prompt = [{"role": "system", "content": "Ты агент."}, {"role": "user", "content": "найди чат"}]
    for n in range(results):
        prompt.append({"role": "assistant", "content": "", "tool_calls": [{"id": f"c{n}", "name": name,
                                                                           "input": {}}]})  # fmt: skip
        prompt.append({"role": "tool", "tool_call_id": f"c{n}", "name": name, "content": "x" * size})
    return prompt


def test_stale_looks_at_a_window_always_give_way():
    prompt = long_run(6, 20000, "screen_look")  # six looks at Telegram, 20 000 characters each
    out, shortened = fit.fit(prompt, window=None)
    looks = [e["content"] for e in out if e["role"] == "tool"]
    assert shortened == 3  # a batch of LOOKS_BATCH at a time (test below)
    assert all(c.startswith("[screen_look: прежний осмотр окна (20000 знаков) убран") for c in looks[:3])
    assert looks[3:] == ["x" * 20000] * 3
    assert fit.estimate(out) < fit.estimate(prompt) * 0.6 and prompt[3]["content"] == "x" * 20000  # the caller's: as is


def test_stale_looks_give_way_in_batches_so_the_request_keeps_its_beginning():
    """Each new look made the one two looks back a note: every request of an agent looking at a window changed
    two looks back, and the prompt cache (Anthropic's, OpenAI's, llama.cpp's own) rewrote it all from there on each
    step (D46, step 13.9). Stale looks now give way LOOKS_BATCH at a time: most requests only add to the one
    before, and whole looks stay between LOOKS_KEPT and LOOKS_KEPT + LOOKS_BATCH - 1."""
    requests = [fit.fit(long_run(n, 5000, "screen_look"), window=None)[0] for n in range(1, 13)]
    changed = sum(1 for before, after in itertools.pairwise(requests) if after[: len(before)] != before)
    assert changed <= 4  # was 10 of 11: every step from the third look on
    for out in requests[2:]:
        whole = sum(1 for e in out if e["role"] == "tool" and e["content"] == "x" * 5000)
        assert fit.LOOKS_KEPT <= whole <= fit.LOOKS_KEPT + fit.LOOKS_BATCH - 1


def test_the_oldest_tool_results_give_way_first():
    prompt = long_run(38, 6000)  # some 76 000 "tokens" of results
    assert fit.fit(prompt, window=None) == (prompt, 0)  # no looks, a window not known: as it is
    assert fit.fit(prompt[:4], window=65536) == (prompt[:4], 0)  # it fits: as it is
    out, shortened = fit.fit(prompt, window=65536)
    assert sum(fit.tokens(e) for e in out) <= fit.room(65536) and shortened > 0
    assert len(out) == len(prompt) and [e["role"] for e in out] == [e["role"] for e in prompt]  # pairs kept
    assert out[3]["content"].startswith("[read_file: прежний результат (6000 знаков) убран")
    assert out[-fit.KEEP_TAIL :] == prompt[-fit.KEEP_TAIL :] and out[0] == prompt[0]  # the last ones, the system
    assert prompt[3]["content"] == "x" * 6000  # the caller's prompt is not changed
    tighter, more = fit.fit(prompt, window=65536, scale=1.5)  # the model counts 1.5 times what the guess says
    assert more > shortened and sum(fit.tokens(e) for e in tighter) * 1.5 <= fit.room(65536)

    talk = [{"role": "system", "content": "s"}] + [
        {"role": r, "content": "слово " * 3000, "provider": "anthropic", "provider_raw": {"x": 1}}
        for r in ("user", "assistant") * 6
    ]
    out, shortened = fit.fit(talk, window=65536)  # the four oldest shortened are enough
    first = out[1]
    assert "[…]" in first["content"] and "provider_raw" not in first and shortened >= 1
    assert out[-1] == talk[-1]


def test_the_models_own_count_and_its_refusal():
    prompt = long_run(3, 3000)
    guessed = fit.estimate(prompt)
    assert fit.calibrate(guessed * 2, prompt) == 2.0 and fit.calibrate(guessed // 2, prompt) == 1.0
    assert fit.calibrate(0, prompt) == 1.0
    said = ('llama-swap: HTTP 400: {"error": {"type": "invalid_request_error", "message": "request exceeds the '
            'context window: prompt (69627 tokens) leaves no room to answer in the context (65536)"}}')  # fmt: skip
    assert fit.overflow(said) == 69627
    assert fit.overflow("anthropic: prompt is too long: 210000 tokens > 200000 maximum") == 210000
    assert fit.overflow("openai: This model's maximum context length is 128000 tokens") == 0  # said, not counted
    assert fit.overflow("llama-swap: 502 upstream command exited prematurely") is None
    llama_cpp = ('llama-swap: HTTP 400: {"error":{"code":400,"message":"request (15961 tokens) exceeds the available '
                 'context size (8192 tokens), try increasing it","type":"exceed_context_size_error",'
                 '"n_prompt_tokens":15961,"n_ctx":8192}}')  # fmt: skip
    assert fit.overflow(llama_cpp) == 15961  # its own words (2026-10-28): the request goes again, shorter


def test_a_small_window_cuts_the_last_result_too():
    """2026-10-28: an agent on an 8K model looked at a whole Telegram chat (250 elements, ~6800 tokens) right after
    a few short steps; nothing older was long enough to give way, so the last look keeps its beginning and end."""
    prompt = [
        *long_run(6, 200),
        {"role": "assistant", "content": "", "tool_calls": [{"id": "look", "name": "screen_look", "input": {}}]},
        {"role": "tool", "tool_call_id": "look", "name": "screen_look",
         "content": "начало осмотра " + "элемент " * 2500 + " конец осмотра"},
    ]  # fmt: skip
    out, shortened = fit.fit(prompt, window=8192)
    last = out[-1]["content"]
    assert shortened >= 1 and fit.estimate(out) <= fit.room(8192)
    assert last.startswith("начало осмотра") and last.endswith("конец осмотра") and "урезано" in last
    assert "screen_look с part= или find=" in last and prompt[-1]["content"].count("элемент") == 2500
    starved, _ = fit.fit(prompt, window=8192, tools=[{"description": "x" * 21000}])  # tools take the whole room
    assert len(starved[-1]["content"]) >= fit.LAST_MIN  # the last result never goes below its minimum


def test_the_task_at_hand_is_not_cut_in_its_middle():
    """The «Чаты» audit, Ч15: the last eight entries of a request stay whole - but each tool result is an entry, so
    four steps of work push the person's message out of them, and a long task (a spec sent as a file) lost its
    middle while the model was still at work on it. The person's last own message (`whole`) is passed by; it is cut
    only when nothing else is left to give way."""
    task = "Сделай по описанию:\n" + "\n".join(f"{n}. пункт задачи номер {n}" for n in range(300))
    prompt = [{"role": "system", "content": "Ты агент."}, {"role": "user", "content": task}]
    for n in range(5):  # five steps: small old results, big recent ones
        prompt.append({"role": "assistant", "content": "", "tool_calls": [{"id": f"c{n}", "name": "read_file",
                                                                           "input": {}}]})  # fmt: skip
        prompt.append({"role": "tool", "tool_call_id": f"c{n}", "name": "read_file",
                       "content": "x" * (300 if n < 2 else 6000)})  # fmt: skip
    assert len(task) > fit.TEXT_MAX and fit.estimate(prompt) > fit.room(8192)
    out, shortened = fit.fit(prompt, window=8192, whole=1)
    assert shortened and fit.estimate(out) <= fit.room(8192)
    assert out[1]["content"] == task  # on the old code: its first 1200 and last 400 characters
    assert out[-1]["content"] == "x" * 6000  # the last result too: the older recent ones gave way
    cut, _ = fit.fit(prompt, window=8192)  # nobody's task: as before
    assert "[…]" in cut[1]["content"]
    huge = [prompt[0], {"role": "user", "content": task * 10}, *prompt[2:]]
    out, _ = fit.fit(huge, window=8192, whole=1)  # the task alone is past the window: cut at last, the request goes
    assert "[…]" in out[1]["content"] and fit.estimate(out) <= fit.room(8192)

    # which message that is, as the chat finds it: the person's last own - not the hub's word between two steps
    from hub.chat import _task_at, _to_prompt
    from hub.store import MessageRow

    rows = [MessageRow(1, 1, "user", None, [{"type": "text", "text": "первый вопрос"}], ""),
            MessageRow(2, 2, "assistant", "fake/echo", [{"type": "text", "text": "ответ"}], ""),
            MessageRow(3, 3, "user", None, [{"type": "text", "text": task}], ""),
            MessageRow(4, 4, "assistant", "fake/echo", [{"type": "text", "text": "начал"}], ""),
            MessageRow(5, 5, "user", None, [{"type": "text", "text": "вызов оборван", "hub": True}], "")]  # fmt: skip
    asked = [{"role": "system", "content": "Роль."}, *_to_prompt(rows)]
    assert _task_at(asked, rows) == 3 and asked[3]["content"] == task
    assert _task_at(asked, rows[:0]) is None


def test_a_chat_past_its_window_still_asks_the_model(hub):  # noqa: F811
    provider = register_fake(hub, models=[Model("fake/echo", "fake", "echo", "Echo", "local", {"context": 12000}, {})])
    conv = hub.post("/v1/conversations", headers=auth(hub), json={"title": "t"}).json()["id"]

    def grow(conn):
        for n in range(20):
            store.add_message(conn, conv, "assistant", [{"type": "tool_call", "id": f"c{n}", "name": "read_file",
                                                         "input": {"path": "a.py"}}], model_id="fake/echo")  # fmt: skip
            store.add_message(conn, conv, "tool", [{"type": "tool_result", "id": f"c{n}", "name": "read_file",
                                                    "output": "строка кода\n" * 300}])  # fmt: skip

    hub.app.state.db.call(grow)
    with hub.websocket_connect("/v1/events", headers={**auth(hub), **WS_HOST}) as ws:
        ws.receive_json()
        hub.post(
            f"/v1/conversations/{conv}/messages", headers=auth(hub), json={"content": "и?", "model_id": "fake/echo"}
        )
        done = drain_until(ws, "chat.done")[-1]["payload"]
    sent = provider.last_prompt
    assert sum(fit.tokens(m) for m in sent) <= fit.room(12000)  # with the tool definitions: within the window
    assert sent[-2]["content"].startswith("строка кода")  # the very last result stays whole
    assert any("убран, чтобы разговор поместился" in str(m.get("content")) for m in sent)
    opened = hub.get(f"/v1/conversations/{conv}", headers=auth(hub)).json()
    assert any(b.get("output", "").startswith("строка кода") for m in opened["messages"] for b in m["content"])
    assert done["fill"]["shortened"] is True  # the window says the old part is already shortened (stage 40)
    assert opened["fill"]["shortened"] is True  # and so does the chat opened again


def test_a_chat_whose_model_wrote_many_big_files_still_fits(hub):  # noqa: F811
    """«Стабилизация», portion 6 (found at step 1 of portion 5, the stand): the request lost old tool results and
    long texts, never the arguments of old calls - a chat whose model wrote many big files (the results short:
    «записано») went past its window with them. Now the old calls' long arguments are a note too, the provider's own
    blocks gone with them; the last messages and the stored conversation stay whole."""
    provider = register_fake(hub, models=[Model("fake/echo", "fake", "echo", "Echo", "local", {"context": 16000}, {})])
    conv = hub.post("/v1/conversations", headers=auth(hub), json={"title": "t"}).json()["id"]
    body = "def f():\n    return 'строка кода'\n" * 150  # ~5 KB each

    def grow(conn):
        for n in range(12):
            store.add_message(conn, conv, "assistant", [{"type": "tool_call", "id": f"w{n}", "name": "write_file",
                                                         "input": {"path": f"m{n}.py", "content": body}}],
                              model_id="fake/echo", provider_raw={"blocks": [body]})  # fmt: skip
            store.add_message(conn, conv, "tool", [{"type": "tool_result", "id": f"w{n}", "name": "write_file",
                                                    "output": f"Записано: m{n}.py"}])  # fmt: skip

    hub.app.state.db.call(grow)
    with hub.websocket_connect("/v1/events", headers={**auth(hub), **WS_HOST}) as ws:
        ws.receive_json()
        hub.post(f"/v1/conversations/{conv}/messages", headers=auth(hub),
                 json={"content": "дальше", "model_id": "fake/echo"})  # fmt: skip
        drain_until(ws, "chat.done")
    sent = provider.last_prompt
    assert sum(fit.tokens(m) for m in sent) <= fit.room(16000)  # the old code: 44 480 over 13 952
    calls = [m for m in sent if m.get("tool_calls")]
    first = calls[0]["tool_calls"][0]["input"]
    assert first["path"] == "m0.py" and first["content"].startswith("[") and "лежит на диске" in first["content"]
    assert "provider_raw" not in calls[0] and calls[-1]["tool_calls"][0]["input"]["content"] == body  # the last whole
    assert [m["role"] for m in sent].count("tool") == 12  # each call still with its result
    opened = hub.get(f"/v1/conversations/{conv}", headers=auth(hub)).json()
    assert all(b["input"]["content"] == body for m in opened["messages"] for b in m["content"]
               if b.get("type") == "tool_call")  # fmt: skip


class ToolThenAnswer:
    """A model that runs a tool and then answers: each request with its own count, as llama-swap reports it."""

    name = "steps"

    def __init__(self, window: int):
        self.window = window
        self.calls = 0

    async def list_models(self):
        return [Model("steps/m", "steps", "m", "Steps", "local", {"context": self.window}, {})]

    async def stream_chat(self, model_ref, messages, effort, cancel, tools=None):
        self.calls += 1
        if self.calls == 1:
            yield StreamEvent("end", usage={"input_tokens": 9000, "output_tokens": 40}, stop_reason="tool_use",
                              tool_calls=[{"id": "n1", "name": "nothing", "input": {}}])  # fmt: skip
            return
        yield StreamEvent("content", "готово")
        yield StreamEvent("end", usage={"input_tokens": 9100, "output_tokens": 300})


def test_the_window_hears_how_full_the_models_context_is(hub):  # noqa: F811
    provider = ToolThenAnswer(32768)
    hub.app.state.gateway.register(provider)
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    conv = hub.post("/v1/conversations", headers=auth(hub), json={"title": "t"}).json()["id"]
    with hub.websocket_connect("/v1/events", headers={**auth(hub), **WS_HOST}) as ws:
        ws.receive_json()
        hub.post(f"/v1/conversations/{conv}/messages", headers=auth(hub), json={"content": "и?", "model_id": "steps/m"})
        done = drain_until(ws, "chat.done")[-1]["payload"]
    # the last request and its answer - the next request carries both; not the run's sum of two requests
    filled = {"used": 9400, "window": 32768, "shortened": False, "estimated": False}
    assert provider.calls == 2 and done["fill"] == filled

    def judged(conn):  # a goal's judge counts under the chat too, with no message of it: not the chat's fill
        store.record_usage(conn, client_id=None, conversation_id=conv, message_id=None, model_id="steps/m",
                           usage={"input_tokens": 500, "output_tokens": 20}, cost_usd=0.0)  # fmt: skip

    hub.app.state.db.call(judged)
    assert hub.get(f"/v1/conversations/{conv}", headers=auth(hub)).json()["fill"] == filled  # opened again
    fresh = hub.post("/v1/conversations", headers=auth(hub), json={"title": "t"}).json()["id"]
    assert hub.get(f"/v1/conversations/{fresh}", headers=auth(hub)).json()["fill"] is None  # nothing answered yet


class Strict:
    """A model whose tokenizer counts more than the guess: it refuses a request it finds too long, as llama.cpp does."""

    name = "strict"

    def __init__(self, window: int):
        self.window = window
        self.sent: list[int] = []

    async def list_models(self):
        return [Model("strict/m", "strict", "m", "Strict", "local", {"context": self.window}, {})]

    async def stream_chat(self, model_ref, messages, effort, cancel, tools=None):
        counted = int(fit.estimate(messages, tools) * 1.6)  # its own count: 1.6 times the guess
        self.sent.append(counted)
        self.last = messages
        if counted > fit.room(self.window):
            raise ProviderError(f"strict: request exceeds the context window: prompt ({counted} tokens) leaves no "
                                f"room to answer in the context ({self.window})")  # fmt: skip
        yield StreamEvent("content", "готово")
        yield StreamEvent("end", usage={"input_tokens": counted, "output_tokens": 2})


def test_a_request_refused_as_too_long_goes_again_shorter(hub):  # noqa: F811
    provider = Strict(16000)
    hub.app.state.gateway.register(provider)
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    conv = hub.post("/v1/conversations", headers=auth(hub), json={"title": "t"}).json()["id"]

    def grow(conn):
        for n in range(14):
            store.add_message(conn, conv, "assistant", [{"type": "tool_call", "id": f"c{n}", "name": "read_file",
                                                         "input": {}}], model_id="strict/m")  # fmt: skip
            store.add_message(conn, conv, "tool", [{"type": "tool_result", "id": f"c{n}", "name": "read_file",
                                                    "output": "строка кода\n" * 300}])  # fmt: skip

    hub.app.state.db.call(grow)
    with hub.websocket_connect("/v1/events", headers={**auth(hub), **WS_HOST}) as ws:
        ws.receive_json()
        hub.post(
            f"/v1/conversations/{conv}/messages", headers=auth(hub), json={"content": "и?", "model_id": "strict/m"}
        )
        drain_until(ws, "chat.done")  # no chat.error: the second request fitted
    assert len(provider.sent) == 2 and provider.sent[1] < provider.sent[0]
    assert provider.sent[1] <= fit.room(16000)


def test_a_long_plain_chat_leaves_its_oldest_messages_out_and_goes_on(hub):  # noqa: F811
    """The «Чаты» audit, Ч5: a long chat of plain questions and answers has nothing `fit` shortens - no tool results,
    no text over 2000 characters - so past the model's window the same request went three times and every later
    message ended «Разговор не помещается в модель»: the only way out was a new chat. Now the oldest messages are
    left out of the request, a note of the hub's in their place with a line of each of the last of them; the stored
    conversation stays whole. And the correction of the guess lives on between turns: the next message is not
    refused once more first."""
    provider = Strict(32000)
    hub.app.state.gateway.register(provider)
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    conv = hub.post("/v1/conversations", headers=auth(hub), json={"title": "t"}).json()["id"]

    def grow(conn):
        for n in range(120):
            store.add_message(conn, conv, "user", [{"type": "text", "text": f"Вопрос {n}: " + "слово " * 60}])
            store.add_message(conn, conv, "assistant", [{"type": "text", "text": f"Ответ {n}: " + "слово " * 60}],
                              model_id="strict/m")  # fmt: skip

    hub.app.state.db.call(grow)
    with hub.websocket_connect("/v1/events", headers={**auth(hub), **WS_HOST}) as ws:
        ws.receive_json()
        asking = {"content": "и что в итоге?", "model_id": "strict/m"}
        hub.post(f"/v1/conversations/{conv}/messages", headers=auth(hub), json=asking)
        done = drain_until(ws, "chat.done")[-1]["payload"]  # on the old code: chat.error after three equal requests
        assert provider.sent[-1] <= fit.room(32000) and len(provider.sent) <= 3
        sent = provider.last
        assert sent[-1] == {"role": "user", "content": "и что в итоге?"}
        assert sent[-2]["content"].startswith("Ответ 119: ")  # the last messages are whole
        note = next(m["content"] for m in sent if "earliest messages" in str(m.get("content")))
        assert "Вопрос 119:" not in note and "Вопрос 0:" not in str(sent)
        assert done["fill"]["shortened"] is True
        asked = len(provider.sent)
        hub.post(f"/v1/conversations/{conv}/messages", headers=auth(hub), json=asking)
        drain_until(ws, "chat.done")
        assert len(provider.sent) == asked + 1, provider.sent  # the guess, corrected last turn, is right at once
    stored = hub.get(f"/v1/conversations/{conv}", headers=auth(hub)).json()["messages"]
    assert len(stored) == 244 and stored[0]["content"][0]["text"].startswith("Вопрос 0:")


def test_a_long_chat_with_a_project_drops_the_context_later_messages_replaced(hub, repo):  # noqa: F811
    """Ч32 (the «Чаты» audit of 2026-12-14): each message of a chat with projects brings a context message - the live
    state as it is then, the note on tools - and nothing ever took them out of a request: with a small window they
    alone filled it, whatever else was shortened, and the chat ended «Разговор не помещается в модель» for good. Of
    each layer only its latest version goes now, once the request is past the window."""
    provider = Strict(16000)
    hub.app.state.gateway.register(provider)
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    pid = hub.post("/v1/projects", headers=auth(hub), json={"path": str(repo)}).json()["id"]
    conv = hub.post("/v1/conversations", headers=auth(hub), json={"title": "t"}).json()["id"]
    assert hub.put(f"/v1/conversations/{conv}/projects", headers=auth(hub), json={"project_ids": [pid]}).is_success

    def layer(key, text, **more):
        return {"type": "context", "key": key, "text": text, "cloud_ok": True, **more}

    def grow(conn):
        for n in range(30):
            store.add_message(conn, conv, "user", [{"type": "text", "text": f"Вопрос {n}"}])
            card = [layer(f"project:{pid}", "КАРТОЧКА ПРОЕКТА", digest="d")] if n == 0 else []
            store.add_message(conn, conv, "system", [layer("header", "[AFO context]"), *card,
                                                     layer(f"live:{pid}", f"СОСТОЯНИЕ {n}: " + "слово " * 300),
                                                     layer("tools", "Attached projects")])  # fmt: skip
            store.add_message(conn, conv, "assistant", [{"type": "text", "text": f"Ответ {n}"}], model_id="strict/m")

    hub.app.state.db.call(grow)
    with hub.websocket_connect("/v1/events", headers={**auth(hub), **WS_HOST}) as ws:
        ws.receive_json()
        asking = {"content": "и что в итоге?", "model_id": "strict/m"}
        hub.post(f"/v1/conversations/{conv}/messages", headers=auth(hub), json=asking)
        while (event := ws.receive_json())["type"] not in ("chat.done", "chat.error"):
            pass
    assert event["type"] == "chat.done", event["payload"]  # on the old code: the window is full of old states
    sent = "\n".join(str(m["content"]) for m in provider.last)
    assert "СОСТОЯНИЕ" not in sent and '<live_state project="proj">' in sent  # the state now, not as it was
    assert "Вопрос 29" in sent and event["payload"]["fill"]["shortened"] is True
    stored = hub.get(f"/v1/conversations/{conv}", headers=auth(hub)).json()["messages"]
    assert len(stored) == 93  # the conversation itself is whole


def test_a_cloud_answer_is_measured_once(hub):  # noqa: F811
    """Ч33 of the same audit: a service's own blocks of an answer are stored beside its text, and the measure of a
    request took both - and those of other services, which never go: a chat of cloud answers looked twice as long as
    it was, was shortened early, and the most its request may cost was counted double."""
    from hub.chat import _request
    from hub.store import MessageRow

    text = "слово " * 500
    answers = {
        "anthropic": {"id": "msg_1", "usage": {"input_tokens": 1}, "content": [{"type": "text", "text": text}]},
        "gemini": {"content": {"role": "model", "parts": [{"text": text}]}, "finishReason": "STOP"},
        "openai": {"output": [{"type": "message", "content": [{"type": "output_text", "text": text}]}]},
    }
    plain = fit.tokens({"role": "assistant", "content": text})
    for provider, raw in answers.items():
        entry = {"role": "assistant", "content": text, "provider": provider, "provider_raw": raw}
        assert plain <= fit.tokens(entry) < plain * 1.1, provider  # on the old code: more than twice
    beside = {"role": "assistant", "content": text, "provider": "deepseek", "provider_raw": {"reasoning_content": text}}
    assert fit.tokens(beside) > plain * 1.9  # both go: DeepSeek wants its thinking back beside the text
    thinking = {"type": "thinking", "thinking": "", "signature": "x" * 6000}
    signed = {"role": "assistant", "content": "", "provider_raw": {"content": [thinking]}}
    assert 900 < fit.tokens(signed) < 1100

    rows = [MessageRow(1, 1, "user", None, [{"type": "text", "text": "?"}], ""),
            MessageRow(2, 2, "assistant", "anthropic/m", [{"type": "text", "text": text}], "",
                       answers["anthropic"])]  # fmt: skip
    local = _request({"provider": "llama-swap", "locality": "local"}, rows, False, None)
    assert local[1] == {"role": "assistant", "content": text}  # another service's blocks do not go, nor count
    own = _request({"provider": "anthropic", "locality": "cloud"}, rows, True, None)
    assert own[1]["provider_raw"] == answers["anthropic"]

    # through the hub: 20 answers that fit the window with room to spare
    cloud = [Model("fake/echo", "fake", "echo", "Echo", "cloud", {"context": 60_000}, {})]
    provider = register_fake(hub, models=cloud)
    conv = hub.post("/v1/conversations", headers=auth(hub), json={"title": "t"}).json()["id"]

    def grow(conn):
        for n in range(30):
            store.add_message(conn, conv, "user", [{"type": "text", "text": f"Вопрос {n}"}])
            store.add_message(conn, conv, "assistant", [{"type": "text", "text": text}], model_id="fake/echo",
                              provider_raw=answers["anthropic"])  # fmt: skip

    hub.app.state.db.call(grow)
    with hub.websocket_connect("/v1/events", headers={**auth(hub), **WS_HOST}) as ws:
        ws.receive_json()
        asking = {"content": "и?", "model_id": "fake/echo"}
        hub.post(f"/v1/conversations/{conv}/messages", headers=auth(hub), json=asking)
        done = drain_until(ws, "chat.done")[-1]["payload"]
    assert done["fill"]["shortened"] is False and "[…]" not in str(provider.last_prompt)


def test_what_is_left_out_of_a_long_chat():
    """The fold by itself: whole exchanges from the chat's start, never past the task at hand, tool calls with their
    results, the context layers kept; the place it cuts at moves a few exchanges at a time, so the requests between
    two moves begin the same (the prompt cache)."""

    def chat(turns):
        prompt = [{"role": "system", "content": "Роль."}]
        for n in range(turns):
            prompt.append({"role": "user", "content": f"Вопрос {n}: " + "слово " * 60})
            if n == 0:
                prompt.append({"role": "system", "content": "Projects: none"})
            prompt.append({"role": "assistant", "content": "", "tool_calls": [{"id": f"c{n}", "name": "get_time",
                                                                               "input": {}}]})  # fmt: skip
            prompt.append({"role": "tool", "tool_call_id": f"c{n}", "name": "get_time", "content": "12:00"})
            prompt.append({"role": "assistant", "content": f"Ответ {n}: " + "слово " * 60})
        return prompt

    out, shortened = fit.fit(chat(60), window=8192)
    assert shortened and fit.estimate(out) <= fit.room(8192)
    assert [m["role"] for m in out[:3]] == ["system", "user", "system"] and "earliest messages" in out[1]["content"]
    assert out[2]["content"] == "Projects: none" and out[3]["role"] == "user"
    asked = {c["id"] for m in out for c in m.get("tool_calls") or []}
    assert asked == {m["tool_call_id"] for m in out if m["role"] == "tool"}  # no call without its result, or back
    starts = {fit.fit(chat(n), window=8192)[0][3]["content"][:12] for n in range(60, 64)}
    assert len(starts) <= 2, starts  # four requests in a row: the cut moved at most once
    kept, _ = fit.fit(chat(60), window=8192, whole=1)  # the first message is the task: nothing before it to leave out
    assert kept[1]["content"].startswith("Вопрос 0:")
    short = chat(2)  # eight messages, and still past a tiny window: the last ones are not left out on a guess...
    out, _ = fit.fit(short, window=2348)
    assert fit.estimate(short) > fit.room(2348) and [m["role"] for m in out] == [m["role"] for m in short]
    out, left = fit.fit(short, window=2348, hard=True)  # ...but are once the provider has refused the request
    assert left == 4 and "earliest messages" in out[1]["content"] and out[3]["content"].startswith("Вопрос 1:")


def test_geminis_words_of_a_request_too_long_are_heard():
    """Ч67 (the «Чаты» audit of 2026-12-14): its refusal was no refusal «too long» to the hub, and the chat was not
    shortened to fit - the same error came to every message of it."""
    said = "gemini: HTTP 400: The input token count (1200345) exceeds the maximum number of tokens allowed (1048576)."
    assert fit.overflow(said) == 1_200_345
    assert fit.overflow("vertex: the input token count is 1048600 but model only supports up to 1048576") is None
    assert fit.overflow("gemini: rate limit or quota reached (429), try again later") is None
