"""A stand-in for OpenAI's `codex` CLI in tests: `codex debug models` and `codex app-server` (JSON-RPC, a message a
line), as the real 0.167 spoke them live on 2026-12-14. No account, no network.

What its model does depends on the last message of the person's (the hub's own words to the model come as a
developer's, and say nothing to it): "read" - calls read_file on notes.txt, then says what it got; "think" - thinks
aloud first, with an encrypted item to go back; "hang" - begins an answer and waits until stopped; "limit" - the
subscription's limit is reached; "too long" - the request does not fit the model; "die" - the process ends in the
middle of the answer; "own tool" - Codex runs a tool of its own in it; "permission" - Codex asks to run a command and
says what it was told; anything else - one answer that names how many messages it was given.

$FAKE_CODEX_SIGNED_OUT: nobody is signed in to ChatGPT ("key": signed in with an API key). $FAKE_CODEX_NO_RAW: an older
one that does not tell the model's items. $FAKE_CODEX_OWN_SHELL: one that keeps its shell on whatever it is asked. It
writes what it was started with and every message it got to $FAKE_CODEX_LOG, a line each.
"""

import json
import os
import sys
import time
from functools import partial

MODELS = [
    {"slug": "gpt-6-luna", "visibility": "list", "tool_mode": "code_mode_only", "multi_agent_version": "v2",
     "apply_patch_tool_type": "freeform", "experimental_supported_tools": ["clock"], "supports_search_tool": True,
     "truncation_policy": {"mode": "tokens", "limit": 10000}, "context_window": 272000,
     "effective_context_window_percent": 95},
    {"slug": "gpt-7-sol", "visibility": "list", "context_window": 1000000},
    {"slug": "codex-auto-review", "visibility": "hide", "context_window": 272000},
]  # fmt: skip
LISTED = [
    {"id": "gpt-6-luna", "model": "gpt-6-luna", "displayName": "GPT-6-Luna", "hidden": False,
     "supportedReasoningEfforts": [{"reasoningEffort": e} for e in ("low", "medium", "high")],
     "inputModalities": ["text", "image"]},
    {"id": "codex-auto-review", "model": "codex-auto-review", "displayName": "Auto review", "hidden": True},
    {"id": "gpt-7-sol", "model": "gpt-7-sol", "displayName": "GPT-7-Sol", "hidden": False,
     "supportedReasoningEfforts": [{"reasoningEffort": "low"}, {"reasoningEffort": "ultra"}],
     "inputModalities": ["text"]},
]  # fmt: skip
RESETS = int(time.time()) + 5 * 3600


def note(what: dict) -> None:
    if path := os.environ.get("FAKE_CODEX_LOG"):
        with open(path, "a", encoding="utf-8") as out:
            out.write(json.dumps(what, ensure_ascii=False) + "\n")


def put(message: dict) -> None:
    sys.stdout.write(json.dumps(message, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def said(item: dict) -> str:
    content = item.get("content")
    return content if isinstance(content, str) else "".join(part.get("text", "") for part in content or [])


class Thread:
    def __init__(self, number: int, params: dict):
        self.id = f"thread-{number}"
        self.tools = [t["name"] for t in params.get("dynamicTools") or []]
        self.raw = bool(params.get("experimentalRawEvents")) and not os.environ.get("FAKE_CODEX_NO_RAW")
        self.items: list[dict] = []
        self.turn = ""
        self.asked = {}  # the number of a question of Codex's: what it was about
        self.turns = 0

    def tell(self, method: str, **params) -> None:
        put({"method": method, "params": {"threadId": self.id, "turnId": self.turn, **params}})

    def item(self, item: dict) -> None:
        self.items.append(item)
        if self.raw:
            passed = {"internal_chat_message_metadata_passthrough": {"turn_id": self.turn}}
            self.tell("rawResponseItem/completed", item={**item, **passed})

    def answered(self, tokens: int = 7, thought: int = 0) -> None:
        """The model has said all of this step."""
        usage = {"inputTokens": 100 + len(self.items), "cachedInputTokens": 90, "cacheWriteInputTokens": 0,
                 "outputTokens": tokens, "reasoningOutputTokens": thought, "totalTokens": 100 + tokens}  # fmt: skip
        if self.raw:
            self.tell("rawResponse/completed", responseId="resp_1", usage=usage)
        self.tell("thread/tokenUsage/updated", tokenUsage={"last": usage, "total": usage})

    def end(self, status: str = "completed", error: dict | None = None) -> None:
        turn, self.turn = self.turn, ""
        put({"method": "turn/completed", "params": {"threadId": self.id, "turn": {
            "id": turn, "status": status, "error": error}}})  # fmt: skip

    def text(self, words: str, *, part: str = "msg_1") -> None:
        for piece in (words[: len(words) // 2], words[len(words) // 2 :]):
            self.tell("item/agentMessage/delta", itemId=part, delta=piece)
        self.item({"type": "message", "id": part, "role": "assistant", "phase": "final_answer",
                   "content": [{"type": "output_text", "text": words}]})  # fmt: skip

    def ask(self, method: str, about: str, **params) -> None:
        number = 1000 + len(self.asked)
        self.asked[number] = about
        put({"method": method, "id": number, "params": {"threadId": self.id, "turnId": self.turn, **params}})

    def start(self) -> None:
        self.turns += 1
        self.turn = f"{self.id}-turn-{self.turns}"
        put({"method": "turn/started", "params": {"threadId": self.id, "turn": {"id": self.turn}}})

    def model(self) -> None:
        last = next(i for i in reversed(self.items) if i["type"] == "function_call_output" or i.get("role") == "user")
        if last["type"] == "function_call_output":
            self.text(f"В файле: {last['output']}")
            self.answered()
            self.end()
            return
        words = said(last)
        if "read" in words and "read_file" in self.tools:
            call = {"type": "function_call", "id": "fc_1", "call_id": f"call_{len(self.items)}", "name": "read_file",
                    "arguments": json.dumps({"path": "notes.txt"}), "status": "completed"}  # fmt: skip
            self.item(call)
            self.ask("item/tool/call", call["call_id"], callId=call["call_id"], tool="read_file",
                     arguments={"path": "notes.txt"}, namespace=None)  # fmt: skip
            if self.raw:  # an older one tells its tokens when the call is done, as the real one does the rest
                self.answered(5)
        elif "think" in words:
            self.tell("item/reasoning/summaryTextDelta", itemId="rs_1", summaryIndex=0, delta="Подумаю.")
            self.tell("item/reasoning/summaryTextDelta", itemId="rs_1", summaryIndex=1, delta="Ещё подумаю.")
            self.item({"type": "reasoning", "id": "rs_1", "summary": [], "encrypted_content": "gAAAA-opaque"})
            self.text("Придумал.")
            self.answered(40, 30)
            self.end()
        elif "hang" in words:
            self.tell("item/agentMessage/delta", itemId="msg_1", delta="Начинаю")
        elif "die" in words:
            self.tell("item/agentMessage/delta", itemId="msg_1", delta="Нача")
            sys.stderr.write("thread panicked: for someone@example.com\n")
            sys.stderr.flush()
            os._exit(3)
        elif "limit" in words:
            put({"method": "account/rateLimits/updated", "params": {"rateLimits": limits(100)}})
            self.end("failed", {"message": "You've hit your usage limit.", "codexErrorInfo": "usageLimitExceeded"})
        elif "too long" in words:
            self.end("failed", {"message": "Codex ran out of room.", "codexErrorInfo": "contextWindowExceeded"})
        elif "own tool" in words:
            self.item({"type": "custom_tool_call", "id": "ct_1", "call_id": "own_1", "name": "exec", "input": "1"})
            self.item({"type": "custom_tool_call_output", "call_id": "own_1", "output": "1"})
            self.text("Сделал сам.")
            self.answered()
            self.end()
        elif "permission" in words:
            self.ask("item/commandExecution/requestApproval", "permission", command="format c:", itemId="exec_1")
        else:
            given = sum(1 for i in self.items if i["type"] == "message" and i["role"] in ("user", "assistant"))
            self.text(f"Сообщений: {given}.")
            self.answered()
            self.end()

    def told(self, number: int, message: dict) -> None:
        about = self.asked.pop(number)
        if about == "permission":
            self.text("Отказано." if "error" in message else f"Разрешено: {json.dumps(message['result'])}")
            self.answered()
            self.end()
            return
        output = "".join(part["text"] for part in message["result"]["contentItems"])
        self.item({"type": "function_call_output", "call_id": about, "output": output})
        if not self.raw:
            self.answered(5)
        self.model()


def limits(used: int) -> dict:
    return {"limitId": "codex", "primary": {"usedPercent": used, "windowDurationMins": 300, "resetsAt": RESETS},
            "secondary": {"usedPercent": 30, "windowDurationMins": 10080, "resetsAt": RESETS + 86400}}  # fmt: skip


def account() -> dict | None:
    out = os.environ.get("FAKE_CODEX_SIGNED_OUT")
    if not out:
        return {"type": "chatgpt", "email": "someone@example.com", "planType": "plus"}
    return {"type": "apiKey"} if out == "key" else None


def serve() -> int:
    threads: dict[str, Thread] = {}
    for line in sys.stdin:
        message = json.loads(line)
        note(message)
        method, params, number = message.get("method"), message.get("params") or {}, message.get("id")
        if method is None:  # what the hub says to a question
            for thread in list(threads.values()):
                if number in thread.asked:
                    thread.told(number, message)
            continue
        result: dict = {}
        then = None
        thread = threads.get(params.get("threadId", ""))
        if method == "account/read":
            result = {"account": account(), "requiresOpenaiAuth": True}
        elif method == "model/list":  # two pages
            at = int(params.get("cursor") or 0)
            result = {"data": LISTED[at : at + 2], "nextCursor": str(at + 2) if at + 2 < len(LISTED) else None}
        elif method == "config/read":
            result = {"config": {"mcp_servers": {"blender": {"command": "uvx"}, "my server.v2": {"url": "http://x"}}}}
        elif method == "account/rateLimits/read":
            result = {"rateLimits": limits(12)}
        elif method == "thread/start":
            thread = Thread(len(threads) + 1, params)
            threads[thread.id] = thread
            own = [{"environmentId": "local"}] if os.environ.get("FAKE_CODEX_OWN_SHELL") else []
            result = {"thread": {"id": thread.id, "environments": own}, "model": params["model"]}
        elif method == "thread/inject_items":
            thread.items += params["items"]
        elif method == "turn/start":
            thread.start()
            result, then = {"turn": {"id": thread.turn, "status": "inProgress"}}, thread.model
        elif method == "turn/interrupt" and thread.turn:
            then = partial(thread.end, "interrupted")
        elif method == "thread/unsubscribe":
            threads.pop(params["threadId"], None)
        if number is not None:
            put({"id": number, "result": result})
        if then is not None:
            then()
    return 0


def main() -> int:
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    argv = sys.argv[1:]
    note({"argv": argv, "cwd": os.getcwd(), "pid": os.getpid(),
          "env": {k: os.environ.get(k) for k in ("OPENAI_API_KEY", "CODEX_HOME")}})  # fmt: skip
    if argv[:2] == ["debug", "models"]:
        print(json.dumps({"models": MODELS}))
        return 0
    return serve() if argv[:1] == ["app-server"] else 1


if __name__ == "__main__":
    sys.exit(main())
