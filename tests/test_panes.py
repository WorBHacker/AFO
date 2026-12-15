"""Stage 66.1: the open chat is a place's own (`app/ui/chat_pane.py`), not the window's - two places answer at once,
each into its own history, and two new chats beside each other have a draft each. The window shows one place for now;
the second is made here as 66.2 will make it beside the first.

Stage 66.2: the window shows the places side by side - an area for each, opened beside by Alt+click, the chat's menu,
Ctrl+\\ or a chat taken from the list; the line between them is dragged; each has its own approval card."""

import pytest
from PySide6.QtCore import Q_ARG, QMetaObject, QObject, QPoint, QPointF, QRectF, Qt
from PySide6.QtTest import QTest

from common.paths import data_paths
from tests.test_ui import (  # noqa: F401 - the app and qapp fixtures
    APPROVAL,
    HISTORY,
    FakeClient,
    app,
    click,
    event,
    item_named,
    item_saying,
    opened,
    qapp,
    wait_until,
)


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


def test_a_projects_sessions_open_side_by_side_and_chats_keeps_the_ordinary_one_active(app):  # noqa: F811
    """«Проекты»: two sessions of a project beside each other. «Чаты» never shows a session in the active place: with
    an ordinary chat in a place beside, that place is the active one - the sessions stay where they are."""
    plain = app.client.conversations

    def conversations():
        found = plain()
        sessions = [
            {
                "id": sid,
                "title": title,
                "updated_at": "2026-12-15T01:00:00Z",
                "home_project": "p1",
                "last_model_id": "llama-swap/coder",
            }
            for sid, title in (("s1", "Сеанс"), ("s2", "Ещё сеанс"))
        ]
        return {**found, "conversations": [*sessions, *found["conversations"]]}  # fmt: skip

    app.client.conversations = conversations
    app.load_conversations()
    wait_until(lambda: not app.bg.busy and len(app.conversations) == 4 and app.projects.items)
    app.openProjectChat("s1")
    app.openBeside("s2")
    wait_until(lambda: not app.bg.busy and len(app.panes) == 2)
    first, second = app.panes
    assert (first.current, second.current) == ("s1", "s2") and app.pane is second
    assert app.mode == "projects" and app.showProjectChat and first._project_chat and second._project_chat
    app.openBeside("c1")  # an ordinary chat beside them: «Чаты»
    wait_until(lambda: not app.bg.busy and len(app.panes) == 3)
    third = app.pane
    assert app.mode == "chats" and third.current == "c1" and app.panes[2] is third
    app.set_pane(first)
    app.setMode("projects")
    app.setMode("chats")
    assert app.pane is third and (first.current, second.current) == ("s1", "s2")


# ---------- 66.2: the window's areas side by side (real QML) ----------


@pytest.fixture
def quick(qapp):  # noqa: F811
    from app.ui.main import QuickApp

    window = QuickApp(qapp, data_paths().ensure(), connect=False)
    client = FakeClient()
    client.histories["c0"] = {**HISTORY, "id": "c0", "title": "Старый"}  # its own title in its head
    window.controller.attach(client, start_events=False)
    wait_until(lambda: not window.controller.bg.busy)
    window.controller.setMode("chats")
    window.window.resize(1280, 820)
    window.window.show()
    yield window
    window.close()


def settle(quick):
    wait_until(lambda: not quick.controller.bg.busy)
    QTest.qWait(150)
    quick.window.grabWindow()


def box(item):
    return item.mapRectToScene(QRectF(0, 0, item.width(), item.height()))


def shown_areas(quick):
    """The areas in the window, in the order of their places."""
    return [quick.areas.area_of(p) for p in quick.controller.panes]


def beside(quick, cid="c0"):
    """The first place with «Первый», a second beside it with the chat `cid`."""
    control = quick.controller
    opened(control)
    first = control.pane
    control.openBeside(cid)
    second = control.pane
    wait_until(lambda: second.current == cid and len(second.messages.rows) == 2)
    settle(quick)
    return first, second


def within(item, area):
    while item is not None:
        if item is area:
            return True
        item = item.parentItem()
    return False


def middle(item):
    return item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()


def test_two_chats_stand_side_by_side_each_in_an_area_of_its_own(quick):
    """«Открыть рядом»: the second chat opens beside the first - each area its own conversation, composer and title
    in its head, the title bar says none of them; a press in an area makes it the active one: framed, and the
    window's menus and sheets are its (`Chat` of the root context); Ctrl+W closes it, its chat stays in the list."""
    control, window = quick.controller, quick.window
    root = window.contentItem()
    first, second = beside(quick)
    assert control.panes == [first, second] and control.pane is second and first.current == "c1"
    left, right = shown_areas(quick)
    a, b = box(left), box(right)
    assert a.top() == b.top() and a.right() <= b.left() + 1 and min(a.width(), b.width()) >= 480
    work = box(item_named(root, "workArea"))
    assert work.left() <= a.left() and b.right() <= work.right() + 1 and a.bottom() <= work.bottom() + 1
    assert item_named(left, "composer") is not item_named(right, "composer")
    assert item_named(left, "chatView").property("count") == item_named(right, "chatView").property("count") == 2
    assert [item_named(x, "areaTitle").property("text") for x in (left, right)] == ["Первый", "Старый"]
    words = item_named(root, "titleWords")
    assert [t.property("text") for t in words.childItems()] == ["", ""]
    assert item_named(right, "areaFrame").isVisible() and not item_named(left, "areaFrame").isVisible()

    QTest.mouseClick(
        window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, middle(item_named(left, "chatView"))
    )
    wait_until(lambda: control.pane is first)
    assert quick.engine.rootContext().contextProperty("Chat") is first  # the menus, the sheets: the active place's
    assert quick.engine.rootContext().contextProperty("Goal") is first.goal_view
    settle(quick)
    assert item_named(left, "areaFrame").isVisible() and not item_named(right, "areaFrame").isVisible()

    window.requestActivate()
    QTest.keyClick(window, Qt.Key.Key_W, Qt.KeyboardModifier.ControlModifier)
    wait_until(lambda: control.panes == [second])
    settle(quick)
    assert control.pane is second and "c1" in [c["id"] for c in control.conversations]
    (alone,) = shown_areas(quick)
    assert alone is right and not item_named(alone, "areaHead").isVisible()
    assert box(alone).width() == work.width()  # one area again: the whole sheet
    assert quick.warnings == []


def test_a_chat_opens_beside_by_alt_click_by_its_menu_and_ctrl_backslash(quick):
    control, window = quick.controller, quick.window
    root = window.contentItem()
    opened(control)
    first = control.pane
    settle(quick)
    row = item_saying(item_named(root, "sidebar"), "Старый")
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.AltModifier, middle(row))
    wait_until(lambda: len(control.panes) == 2 and control.pane.current == "c0")
    assert control.panes[0] is first and first.current == "c1"  # the active one keeps its chat
    control.openBeside("c1")  # open in a place already: that place is the active one, no third
    assert len(control.panes) == 2 and control.pane is first
    control.closePane(control.panes[1])

    menu = window.findChild(QObject, "chatMenu")
    QMetaObject.invokeMethod(menu, "openFor", Q_ARG("QVariant", "c0"), Q_ARG("QVariant", QPointF(200, 200)))
    wait_until(lambda: menu.property("opened"))
    settle(quick)
    click(window, item_saying(menu.property("contentItem"), "Открыть рядом"))
    wait_until(lambda: len(control.panes) == 2 and control.pane.current == "c0")
    wait_until(lambda: not menu.property("visible"))  # a menu on its way out takes the window's keys
    # the keyboard went with it: the menu gave the keys back to the new area's input, not to the one it came from
    wait_until(lambda: within(window.activeFocusItem(), quick.areas.area_of(control.pane)))
    assert window.activeFocusItem().objectName() == "composerInput"

    window.requestActivate()
    QTest.keyClick(window, Qt.Key.Key_Backslash, Qt.KeyboardModifier.ControlModifier)  # a new chat beside
    wait_until(lambda: len(control.panes) == 3)
    assert control.pane is control.panes[2] and control.pane.current is None and control.pane._here() == "new~2"
    control.splitPane()
    assert len(control.panes) == 4
    control.splitPane()  # four at most
    assert len(control.panes) == 4 and "четырёх" in control.flashText
    assert quick.warnings == []


def test_the_line_between_two_areas_is_dragged_and_a_double_click_evens_them(quick):
    window = quick.window
    root = window.contentItem()
    beside(quick)
    left, right = shown_areas(quick)
    line = item_named(root, "paneLine")
    start = middle(line)
    QTest.mousePress(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
    for step in range(1, 11):
        QTest.mouseMove(window, QPoint(start.x() + step * 12, start.y()))
    QTest.mouseRelease(
        window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(start.x() + 120, start.y())
    )
    settle(quick)
    assert box(left).width() > box(right).width() + 200
    assert abs(box(left).right() - (start.x() + 120)) <= 2
    QTest.mousePress(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)  # far right: no further
    for step in range(1, 21):
        QTest.mouseMove(window, QPoint(start.x() + step * 40, start.y()))
    QTest.mouseRelease(
        window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(start.x() + 800, start.y())
    )
    settle(quick)
    assert box(right).width() >= min(480, (box(left).width() + box(right).width()) * 0.3) - 1
    QTest.mouseDClick(
        window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, middle(item_named(root, "paneLine"))
    )
    settle(quick)
    assert abs(box(left).width() - box(right).width()) <= 1


def test_a_chat_taken_from_the_list_opens_on_the_side_of_the_area_it_is_let_go_on(quick):
    """A chat dragged across from the list onto the left half of the area: a new area left of it; the name follows
    the mouse, the half lights up. A drag along the list scrolls it and opens nothing."""
    control, window = quick.controller, quick.window
    root = window.contentItem()
    opened(control)
    first = control.pane
    settle(quick)
    row = item_saying(item_named(root, "sidebar"), "Старый")
    area = box(shown_areas(quick)[0])
    start, target = middle(row), QPoint(int(area.left() + area.width() * 0.25), int(area.center().y()))
    QTest.mousePress(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
    steps = 20
    for step in range(1, steps + 1):
        QTest.mouseMove(window, QPoint(start.x() + (target.x() - start.x()) * step // steps,
                                       start.y() + (target.y() - start.y()) * step // steps))  # fmt: skip
    QTest.qWait(50)
    carried, lit = window.findChild(QObject, "carriedChat"), item_named(root, "paneDrop")
    assert carried.property("visible") and carried.property("title") == "Старый"
    assert lit.isVisible() and box(lit).left() == area.left() and box(lit).width() == area.width() / 2
    QTest.mouseRelease(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, target)
    wait_until(lambda: len(control.panes) == 2)
    assert control.panes[1] is first and control.panes[0].current == "c0" and control.pane is control.panes[0]
    settle(quick)
    assert not carried.property("visible") and not lit.isVisible()
    assert box(shown_areas(quick)[0]).left() < box(shown_areas(quick)[1]).left()


def test_each_area_has_its_own_approval_card(quick):
    """The card of a request stands over its own chat's conversation: «Первый» has one, the chat beside it none -
    until one of its own comes; it does not take the keyboard from the area that is read."""
    control = quick.controller
    first, second = beside(quick)
    wait_until(lambda: first.approval_card.cardCount == 1)
    settle(quick)
    left, right = shown_areas(quick)
    assert item_named(left, "approvalBanner").property("wanted")
    assert not item_named(right, "approvalBanner").property("wanted")
    later = {**APPROVAL, "id": "ap9", "conversation_id": "c0"}
    control.on_event({"type": "approval.requested", "payload": {"approval": later}})
    wait_until(lambda: second.approval_card.cardCount == 1)
    settle(quick)
    assert item_named(right, "approvalBanner").property("wanted")
    assert first.approval_card.card["id"] == "ap1" and second.approval_card.card["id"] == "ap9"
    assert control.flashText == ""  # it is in sight: no line about it at the top


@pytest.mark.parametrize("size", [(1280, 820), (900, 560)], ids=["roomy", "narrowest"])
def test_two_areas_hold_together_in_the_roomy_and_the_narrowest_window(quick, size):
    """Side by side while each is 480 wide; narrower - one under the other. No words leave the window, every
    button keeps its whole label."""
    from tests.test_ui_bounds import cut_labels, outside

    window = quick.window
    root = window.contentItem()
    window.resize(*size)
    wait_until(lambda: root.width() == size[0])
    beside(quick)
    left, right = shown_areas(quick)
    a, b = box(left), box(right)
    if size[0] >= 1280:
        assert a.top() == b.top() and a.right() <= b.left() + 1
    else:
        assert a.left() == b.left() and a.bottom() <= b.top() + 1 and a.width() == b.width()
    assert outside(root, size[0], []) == []
    assert cut_labels(root, []) == []
