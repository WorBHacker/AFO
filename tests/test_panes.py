"""Stage 66.1: the open chat is a place's own (`app/ui/chat_pane.py`), not the window's - two places answer at once,
each into its own history, and two new chats beside each other have a draft each. The window shows one place for now;
the second is made here as 66.2 will make it beside the first."""

from tests.test_ui import FakeClient, app, event, qapp, wait_until  # noqa: F401 - the app and qapp fixtures


def answer(cid: str, message_id: int, text: str) -> dict:
    message = {"id": message_id, "role": "assistant", "model_id": "llama-swap/coder",
               "content": [{"type": "text", "text": text}]}  # fmt: skip
    return event("chat.message", conversation_id=cid, message=message)


def test_two_chats_answer_at_once_each_into_its_own_history(app):  # noqa: F811
    first, second = app.pane, app.add_pane()
    assert app.panes == [first, second] and second.current is None and app.pane is first
    app.openChat("c1")
    wait_until(lambda: len(first.messages.rows) == 2)
    app.set_pane(second)  # the place clicked last: the list's chat opens there
    app.openChat("c2")
    wait_until(lambda: len(second.messages.rows) == 2)
    assert (first.current, second.current) == ("c1", "c2")
    for cid in ("c1", "c2"):
        app.on_event(event("chat.run_started", conversation_id=cid, model_id="llama-swap/coder"))
    app.on_event(event("chat.delta", conversation_id="c1", kind="content", text="Первому"))
    app.on_event(event("chat.delta", conversation_id="c2", kind="content", text="Второму"))
    wait_until(lambda: first.messages.rows[-1]["markdown"] == "Первому")
    wait_until(lambda: second.messages.rows[-1]["markdown"] == "Второму")
    assert first.busyNow and second.busyNow

    app.on_event(answer("c1", 3, "Первому всё"))  # the first ends; the second writes on
    app.on_event(event("chat.done", conversation_id="c1", message_id=3, usage={"output_tokens": 2}, cost_usd=0.0))
    assert not first.busyNow and second.busyNow
    assert first.messages.find("live") == -1 and first.messages.find("m3") == 2
    assert second.messages.find("live") == 2 and second.messages.find("m3") == -1
    app.on_event(event("chat.delta", conversation_id="c2", kind="content", text=" дальше"))
    wait_until(lambda: second.messages.rows[-1]["markdown"] == "Второму дальше")
    assert [r["key"] for r in first.messages.rows][-1] == "m3"  # nothing of the second's came to the first

    app.on_event(event("chat.error", conversation_id="c2", error="упал"))  # an error is said where its chat is
    assert second.messages.rows[-1]["role"] == "error" and first.messages.rows[-1]["key"] == "m3"
    assert not second.busyNow and app.flashText == ""  # an open chat's error is no flash: its card says it


def test_a_chat_open_in_one_place_is_not_opened_in_another(app):  # noqa: F811
    """Two inputs of one chat would fight over its draft and its files: the list's click goes to where it is open."""
    first, second = app.pane, app.add_pane()
    app.openChat("c1")
    wait_until(lambda: len(first.messages.rows) == 2)
    app.set_pane(second)
    app.openChat("c1")
    assert app.pane is first and second.current is None and app.pane_of("c1") is first


def test_each_place_has_its_own_goal_and_mentions(app):  # noqa: F811
    """The goal's bar, the sandbox, the coordinator's board, the chat's folder and the input's mentions are a place's
    own: what is typed in the second place attaches a project to the second's chat, not to the first's."""
    first, second = app.pane, app.add_pane()
    assert first.goal_view is not second.goal_view and first.mentions is not second.mentions
    assert app.goal_view is first.goal_view
    app.set_pane(second)
    assert (app.goal_view, app.sandbox_view, app.tasks_view, app.chat_folder, app.mentions) == (
        second.goal_view, second.sandbox_view, second.tasks_view, second.chat_folder, second.mentions)  # fmt: skip
    wait_until(lambda: app.projects.items)
    text = "посмотри LocalChat"  # the project named in passing: suggested in its place
    second.mentions.typed(text, len(text))
    assert [p["id"] for p in second.mentions.suggestions] == ["p1"] and first.mentions.suggestions == []
    second.mentions.attachSuggested()
    assert [p["id"] for p in second.chatProjects] == ["p1"] and first.chatProjects == []


def test_two_new_chats_have_a_draft_each(app):  # noqa: F811
    first, second = app.pane, app.add_pane()
    first.keepDraft("в первом")
    second.keepDraft("во втором")
    assert (first.draftFor(""), second.draftFor("")) == ("в первом", "во втором")
    assert first._here() == "new" and second._here() == "new~1"  # the first's key as before stage 66

    second.send("во втором")  # its chat is made for it - and is the second's, not the first's
    wait_until(lambda: second.current == "c2" and not app.bg.busy)
    assert first.current is None and first.draftFor("") == "в первом"
    assert app.client.sent[-1][0] == "c2"

    app.close_pane(second)  # its chat stays in the list; the window's last place stays
    assert app.panes == [first] and app.pane is first
    app.close_pane(first)
    assert app.panes == [first]
    again = app.add_pane()  # the number comes back, with the draft of the new chat that place had
    again.keepDraft("снова")
    assert again.index == 1 and app._drafts["new~1"] == "снова" and app._drafts["new"] == "в первом"
