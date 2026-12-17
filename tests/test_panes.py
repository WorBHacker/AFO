"""Stage 66.1: the open chat is a place's own (`app/ui/chat_pane.py`), not the window's - two places answer at once,
each into its own history, and two new chats beside each other have a draft each. The window shows one place for now;
the second is made here as 66.2 will make it beside the first.

Stage 66.2: the window shows the places side by side - an area for each, opened beside by Alt+click, the chat's menu,
Ctrl+\\ or a chat taken from the list; the line between them is dragged; each has its own approval card.

Stage 66.3: a chat in a window of its own - Ctrl+click, its menu, Ctrl+Shift+N; its questions in that window; the
windows and their chats back after a restart.

Stage 66.5: different modes side by side. Stage 66.6: two agent's tasks side by side - each area its own task, form
and card. Stage 66.8: two Studios side by side - each its own form and canvas; «Режиссёр», «Аудио» and a job on a
canvas shown in one area at a time."""

import base64
import contextlib

import pytest
from PySide6.QtCore import Q_ARG, QMetaObject, QObject, QPoint, QPointF, QRectF, QSettings, Qt
from PySide6.QtTest import QTest

from app.ui.controller import Controller
from app.ui.theme import Theme
from common.paths import data_paths
from tests.test_ui import (  # noqa: F401 - the app and qapp fixtures
    APPROVAL,
    AUTO_RUN,
    HISTORY,
    RUN,
    FakeClient,
    app,
    click,
    event,
    item_named,
    item_saying,
    opened,
    qapp,
    send,
    wait_until,
)
from tests.test_visual import PICTURE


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
    """The areas in the main window, in the order of its places."""
    return [quick.areas.area_of(p) for p in quick.controller.main.places]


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


def test_each_of_several_areas_is_a_rounded_sheet_of_its_own(quick):
    """Д16.7, the user 2026-12-17: «нужно все угловатые части нужно округлить» - the areas side by side lay on one
    sheet, rounded at its outer corners only: where they met, a line and square corners. Each is a sheet of its own
    now, rounded as the work area is, the window's ground in a lane between them: a red sheet put into each area is
    red inside each of its corners' rounding, not outside it, and not in the lane. On the old code the corners where
    the areas meet are red to their tips, and so is the place between them."""
    from PySide6.QtCore import QUrl
    from PySide6.QtQml import QQmlComponent

    from app.palette import RADII

    window = quick.window
    root = window.contentItem()
    beside(quick)
    question = window.findChild(QObject, "newProgramPopup")  # the question about a new program: over the left one

    def unasked():  # it stands up again as the places change: closed before each look
        if question.property("opened"):
            QMetaObject.invokeMethod(question, "close")
        wait_until(lambda: not question.property("visible"))

    slots = sorted(items_named(root, "paneSlot"), key=lambda s: s.x())
    assert len(slots) == 2
    component = QQmlComponent(quick.engine)
    component.setData(b'import QtQuick\nRectangle { color: "#ff0000"; z: 5; anchors.fill: parent }', QUrl())
    reds = []
    for slot in slots:
        red = component.create(quick.engine.rootContext())
        red.setParentItem(slot)
        reds.append(red)
    rects = [box(slot) for slot in slots]
    radius = RADII["xl"]
    wait_until(lambda: window.grabWindow().pixelColor(rects[0].center().toPoint()).red() == 255)

    def corners():
        unasked()
        shot = window.grabWindow()
        near, far = 2, radius * 0.55  # outside the rounding; inside it, on the corner's diagonal
        found = {}
        for number, rect in enumerate(rects):
            for name, (sx, sy) in {"tl": (1, 1), "tr": (-1, 1), "bl": (1, -1), "br": (-1, -1)}.items():
                cx = rect.left() if sx > 0 else rect.right() - 1
                cy = rect.top() if sy > 0 else rect.bottom() - 1
                outside = shot.pixelColor(round(cx + sx * near), round(cy + sy * near))
                inside = shot.pixelColor(round(cx + sx * far), round(cy + sy * far))
                found[f"{number}-{name}"] = (outside.red() - outside.green(), inside.red() - inside.green())
        return found

    with contextlib.suppress(AssertionError):  # the corners' pictures come a moment later; what is wrong is said below
        wait_until(lambda: all(outside < 40 for outside, _ in corners().values()))
    for name, (outside, inside) in corners().items():
        assert outside < 40 and inside > 200, (name, outside, inside)
    left, right = rects
    assert right.left() - left.right() >= 6  # a lane of the window's ground between the sheets
    lane = window.grabWindow().pixelColor(round((left.right() + right.left()) / 2), round(left.center().y()))
    assert lane.red() - lane.green() < 40, lane.name()
    for red in reds:
        red.setParentItem(None)
        red.deleteLater()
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
    # (Д16.7) the line stands in the middle of the lane of ground between the two sheets
    assert abs((box(left).right() + box(right).left()) / 2 - (start.x() + 120)) <= 2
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
    places = control.main.places  # (66.3) the window's order; `panes` - every window's, as they were made
    assert places[1] is first and places[0].current == "c0" and control.pane is places[0]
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
    button keeps its whole label. (66.3, problem 337) A request's card never covers its area's input: it rises over
    the area's head, and in an area too low even for that the input gives way to it till it is answered."""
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
    # the request of «Первый» waits: its card ends above its input; the narrowest window's low area has no room for
    # both - the input gives way to the card, and is back once it is answered
    card, composer = item_named(left, "approvalBanner"), item_named(left, "composer")
    wait_until(lambda: card.property("wanted") and card.property("opacity") == 1)
    settle(quick)
    assert box(card).top() >= a.top() and box(card).bottom() <= a.bottom()
    if size[0] >= 1280:
        assert composer.isVisible() and box(card).bottom() <= box(composer).top()
    else:
        assert not composer.isVisible()
        quick.controller.approvals.answer("ap1", True, "once", "")
        wait_until(lambda: composer.isVisible())


# ---------- 66.3: a chat's own window ----------


def test_a_chat_opened_apart_leaves_the_main_window_for_a_window_of_its_own(app):  # noqa: F811
    """«Открыть в новом окне»: the chat stands in a window of its own - one chat, one place: the main window shows a
    new chat instead. The list's click on it brings that window forward and leaves the main window as it is; the
    window's keys are its own; its last place closed closes it, and its chat stays in the list."""
    made, raised, closing = [], [], []
    app.windowOpened.connect(made.append)
    app.windowRaised.connect(raised.append)
    app.windowClosing.connect(closing.append)
    opened(app)  # «Первый» in the main window
    main = app.pane
    app.openApart("c1")
    (group,) = made
    (place,) = group.places
    wait_until(lambda: len(place.messages.rows) == 2)
    assert app.windows == [app.main, group] and not group.main and group.active is place and place.group is group
    assert place.current == "c1" and main.current is None and app.main.places == [main] and app.pane is main
    app.openChat("c1")  # the list's click: that window forward, the main window as it was
    assert raised == [group] and main.current is None and app.pane is main and app.mode == "chats"
    app.openApart("c1")  # again: the same window, no other
    assert raised == [group, group] and len(app.windows) == 2
    group.newChat()  # Ctrl+N there: its own place
    assert place.current is None and main.current is None
    app.openChat("c1")  # open nowhere now: the main window's active place
    wait_until(lambda: main.current == "c1")
    group.split()  # Ctrl+\ there: beside its own place, the main window's active one stays
    assert len(group.places) == 2 and group.active is group.places[1] and app.pane is main
    group.closeActive()  # Ctrl+W: the place beside
    assert group.places == [place] and closing == []
    app.close_pane(place)  # its last place: the window goes
    assert closing == [group] and app.windows == [app.main] and app.panes == [main]
    assert {c["id"] for c in app.conversations} == {"c0", "c1"} and main.current == "c1"


def test_a_question_shows_in_the_window_of_the_chat_that_asks(app):  # noqa: F811
    """A question a chat asks - «Включить «Доверенный»?» - stands in that chat's window, not over the main one; a
    second question asked in one window waits for the first's answer instead of taking its place (and its answer)."""
    group = app.open_window()
    place = group.places[0]
    place.setChatMode("trusted")
    assert group.question["confirm"] == "Включить" and app.question == {}
    said = []
    app._ask("Первый", "", "Да", lambda yes: said.append(("first", yes)))
    app._ask("Второй", "", "Да", lambda yes: said.append(("second", yes)))
    assert app.question["title"] == "Первый" and group.question["confirm"] == "Включить"
    app.answer(True)
    assert said == [("first", True)] and app.question["title"] == "Второй"
    app.answer(False)
    assert said == [("first", True), ("second", False)] and app.question == {}
    group.answer(True)  # the window's own: its chat «Доверенный»
    assert group.question == {} and place._context_settings.get("mode") == "trusted"
    place.setChatMode("read_only")
    place.setChatMode("trusted")
    app.close_window(group)  # closed with its question standing: «Отмена»
    assert group not in app.windows and place._context_settings.get("mode") == "read_only"


def test_the_windows_and_their_chats_come_back_after_a_restart(app, tmp_path):  # noqa: F811
    """The main window's chats side by side with their line, and a chat's own window with its place on the screen
    and «поверх всех»: back as they were once the chats are listed. A chat deleted since is left out - a window with
    none of its chats left does not come back."""
    opened(app)  # the main window: «Первый» and a new chat beside it, its line dragged
    app.splitPane()
    app.main.shares = [0.6, 0.4]
    app.openApart("c0")  # «Старый» in a window of its own
    (group,) = app.windows[1:]
    group.geometry = [100, 120, 700, 600]
    group.setPinned(True)
    app.save_places()
    app.settings.sync()

    def again(client):
        settings = QSettings(str(tmp_path / "app.ini"), QSettings.Format.IniFormat)
        control = Controller(data_paths().ensure(), settings, Theme("dark"))
        made = []
        control.windowOpened.connect(made.append)
        control.attach(client, start_events=False)
        wait_until(lambda: not control.bg.busy and control._restored)
        return control, made

    control, made = again(FakeClient())
    try:
        assert [p.current for p in control.main.places] == ["c1", None] and control.pane is control.main.places[1]
        assert control.main.shares == [0.6, 0.4]
        (back,) = made
        assert [p.current for p in back.places] == ["c0"] and back.geometry == [100, 120, 700, 600] and back.pinned
    finally:
        control.shutdown()
    gone = FakeClient()
    gone.chat_list = [c for c in gone.conversations()["conversations"] if c["id"] == "c1"]  # «Старый» deleted
    control, made = again(gone)
    try:
        assert made == [] and [p.current for p in control.main.places] == ["c1", None]
    finally:
        control.shutdown()


def own_windows(quick):
    return list(quick.chat_windows.windows.items())


def test_ctrl_click_opens_the_chat_in_a_window_of_its_own(quick):
    """Ctrl+click on «Старый» in the list: a window of its own with that chat - its title in the window's bar and on
    the taskbar, its conversation and input; the main window keeps «Первый». «Поверх всех» pins it; its cross closes
    it alone - the chat stays in the list."""
    from app.ui.windows import pinned

    control, window = quick.controller, quick.window
    opened(control)
    settle(quick)
    row = item_saying(item_named(window.contentItem(), "sidebar"), "Старый")
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier, middle(row))
    wait_until(lambda: len(own_windows(quick)) == 1)
    ((group, own),) = own_windows(quick)
    place = group.places[0]
    wait_until(lambda: place.current == "c0" and len(place.messages.rows) == 2)
    wait_until(lambda: own.isVisible())
    own.grabWindow()
    QTest.qWait(150)
    root = own.contentItem()
    area = quick.areas.area_of(place)
    assert area.window() is own and control.pane.current == "c1" and control.main.places == [control.pane]
    assert own.title() == "Старый — AFO"
    assert item_named(root, "windowWords").childItems()[0].property("text") == "Старый"
    assert item_named(area, "chatView").property("count") == 2 and item_named(area, "composerInput").isVisible()
    assert not item_named(area, "areaHead").isVisible()  # alone in its window: the bar says its title

    click(own, item_named(root, "windowPin"))
    wait_until(lambda: group.pinned and pinned(own))
    click(own, item_named(root, "windowPin"))
    wait_until(lambda: not group.pinned and not pinned(own))

    click(own, item_named(root, "windowClose"))
    wait_until(lambda: own_windows(quick) == [])
    assert control.windows == [control.main] and control.pane.current == "c1"
    assert "c0" in [c["id"] for c in control.conversations] and control.pane_of("c0") is None
    assert quick.warnings == []


def test_its_menu_and_ctrl_shift_n_open_windows_each_with_its_own_question(quick):
    """«Открыть в новом окне» in a chat's menu, Ctrl+Shift+N - a new chat in a window of its own; a question its chat
    asks opens in that window, and the main window's question dialog stays shut."""
    control, window = quick.controller, quick.window
    opened(control)
    settle(quick)
    menu = window.findChild(QObject, "chatMenu")
    QMetaObject.invokeMethod(menu, "openFor", Q_ARG("QVariant", "c0"), Q_ARG("QVariant", QPointF(200, 200)))
    wait_until(lambda: menu.property("opened"))
    settle(quick)
    click(window, item_saying(menu.property("contentItem"), "Открыть в новом окне"))
    wait_until(lambda: len(own_windows(quick)) == 1 and own_windows(quick)[0][0].places[0].current == "c0")
    wait_until(lambda: not menu.property("visible"))

    window.requestActivate()
    QTest.keyClick(window, Qt.Key.Key_N, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
    wait_until(lambda: len(own_windows(quick)) == 2)
    group, own = own_windows(quick)[1]
    assert group.places[0].current is None and control.pane.current == "c1"
    wait_until(lambda: own.isVisible())
    own.grabWindow()
    group.places[0].setChatMode("trusted")
    asked = own.findChild(QObject, "confirmDialog")
    wait_until(lambda: asked.property("opened"))
    assert not window.findChild(QObject, "confirmDialog").property("visible")
    assert item_saying(asked.property("contentItem"), "Включить") is not None
    QMetaObject.invokeMethod(asked, "close")  # Esc - «Отмена»
    wait_until(lambda: group.question == {} and not asked.property("visible"))
    assert quick.warnings == []


def test_a_chats_own_window_comes_back_where_it_stood(quick, qapp):  # noqa: F811
    """Moved, resized, «поверх всех»: AFO closed and opened again - the window is back with its chat, where it stood,
    still over the others."""
    from app.ui.main import QuickApp
    from app.ui.windows import pinned

    control = quick.controller
    opened(control)
    control.openApart("c0")
    ((group, own),) = own_windows(quick)
    wait_until(lambda: own.isVisible())
    own.setGeometry(140, 160, 640, 560)
    wait_until(lambda: group.geometry == [140, 160, 640, 560])
    group.setPinned(True)
    quick.close()  # AFO closes: its windows go, kept as they stood

    again = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        again.controller.attach(FakeClient(), start_events=False)
        wait_until(lambda: len(own_windows(again)) == 1)
        ((back, window),) = own_windows(again)
        wait_until(lambda: back.places[0].current == "c0" and window.isVisible())
        assert window.geometry().getRect() == (140, 160, 640, 560) and back.pinned and pinned(window)
        assert again.controller.pane.current == "c1"
        assert again.warnings == []
    finally:
        again.close()


# ---------- 66.5: different modes side by side ----------


def test_the_modes_stand_side_by_side_and_the_windows_mode_is_the_active_areas(app):  # noqa: F811
    """An area shows chats, the project, the agent or the Studio - one of each beside the chats. The window's mode is
    the active area's: the navigator serves it. A mode's tab goes to the area that shows it; with none, the active
    area shows it, its chat kept for later - as with one area."""
    opened(app)
    first = app.pane
    app.openModeBeside("studio")  # Alt+click on «Студия»
    (_, studio) = app.main.places
    assert app.pane is studio and app.mode == "studio" and first.kind == "chats" and first.current == "c1"
    assert (first.shows, studio.shows) == ("chat", "studio") and app.shown("studio") and not app.agentShown
    app.set_pane(first)  # a press in the chat's area: «Чаты»
    assert app.mode == "chats"
    app.setMode("studio")  # its tab: the area that shows it, no other
    assert app.pane is studio and len(app.main.places) == 2
    app.openModeBeside("studio")  # (66.8) another Studio beside - each its own form and canvas
    assert len(app.main.places) == 3 and app.pane.kind == "studio" and app.pane is not studio
    app.close_pane(app.pane)
    assert len(app.main.places) == 2 and app.pane is studio
    app.openModeBeside("projects")
    project = app.pane
    assert project.shows == "projects" and app.mode == "projects" and len(app.main.places) == 3
    app.openChat("c0")  # an ordinary chat from «Проекты» (the palette): in the area of chats, the project stays
    wait_until(lambda: not app.bg.busy)
    assert app.pane is first and first.current == "c0" and project.shows == "projects" and app.mode == "chats"
    app.set_pane(studio)
    app.setMode("agent")  # no area shows the agent: the active one does now - the Studio's
    assert studio.shows == "agent" and app.agentShown and not app.shown("studio") and app.mode == "agent"
    app.close_pane(studio)
    assert app.pane is first and not app.agentShown and app.mode == "chats"


def test_the_modes_of_the_areas_come_back_after_a_restart(app, tmp_path):  # noqa: F811
    """The chat, the Studio and the agent side by side: after a restart each area shows what it showed, the chat's
    area the active one again."""
    opened(app)
    app.openModeBeside("studio")
    app.openModeBeside("agent")
    app.set_pane(app.main.places[0])
    app.save_places()
    app.settings.sync()
    control = Controller(data_paths().ensure(), QSettings(str(tmp_path / "app.ini"), QSettings.Format.IniFormat),
                         Theme("dark"))  # fmt: skip
    control.attach(FakeClient(), start_events=False)
    try:
        wait_until(lambda: not control.bg.busy and control._restored)
        assert [(p.current, p.kind) for p in control.main.places] == [("c1", "chats"), (None, "studio"),
                                                                       (None, "agent")]  # fmt: skip
        assert control.mode == "chats" and control.shown("studio") and control.agentShown
    finally:
        control.shutdown()


def items_named(root, name):
    """Every item below `root` by objectName, through the visual tree - a Repeater's items too."""
    found = []
    for child in root.childItems():
        if child.objectName() == name:
            found.append(child)
        found += items_named(child, name)
    return found


def test_the_studio_and_the_agent_stand_beside_a_chat_in_the_window(quick):
    """Alt+click on «Студия», then on «Агент»: each in an area of its own beside the chat - under its own head,
    framed while active; the Studio's form in a column of its area (the navigator serves the active area). A plain
    click on «Чаты» goes back to the chat's area; «×» closes an area and its view goes with it (66.8: the Studio's is
    the place's own)."""
    control, window = quick.controller, quick.window
    root = window.contentItem()
    window.resize(1920, 1000)
    opened(control)
    settle(quick)
    sidebar = item_named(root, "sidebar")
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.AltModifier,
                     middle(item_named(sidebar, "tab-studio")))  # fmt: skip
    wait_until(lambda: len(control.main.places) == 2 and control.mode == "studio")
    settle(quick)
    studio = control.main.places[1]
    studio_place = quick.areas.view_of(studio, "studio")
    studio_view = item_named(studio_place, "studioView")
    slots = items_named(root, "paneSlot")
    hosts = [item_named(s, "paneHost") for s in sorted(slots, key=lambda s: s.x())]
    assert studio_place.parentItem() is hosts[1] and studio_view.isVisible()
    chat_box, studio_box = box(shown_areas(quick)[0]), box(hosts[1].parentItem())
    assert chat_box.right() <= studio_box.left() + 1 and shown_areas(quick)[0].isVisible()
    form = studio_view.property("side")
    assert form.x() < 0 and studio_box.left() <= studio_view.mapToScene(QPointF(form.x(), 0)).x()  # in its area
    heads = [item_named(s, "hostHead") for s in slots if item_named(s, "hostHead").isVisible()]
    assert [item_named(h, "hostTitle").property("text") for h in heads] == ["Студия"]

    QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     middle(item_named(sidebar, "tab-chats")))  # fmt: skip
    wait_until(lambda: control.mode == "chats")
    assert len(control.main.places) == 2 and control.pane.shows == "chat"
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.AltModifier,
                     middle(item_named(sidebar, "tab-agent")))  # fmt: skip
    wait_until(lambda: len(control.main.places) == 3 and control.mode == "agent")
    settle(quick)
    agent = item_named(root, "agentPlace")
    assert agent.isVisible() and agent.parentItem().objectName() == "paneHost"
    slots = items_named(root, "paneSlot")
    assert sum(item_named(s, "hostFrame").isVisible() for s in slots) == 1  # the agent's area, the active one

    studio_slot = next(s for s in slots if s.property("shows") == "studio")
    click(window, item_named(studio_slot, "hostClose"))
    wait_until(lambda: len(control.main.places) == 2)
    settle(quick)
    assert quick.areas.view_of(studio, "studio") is None and not control.shown("studio")
    assert quick.warnings == []


# ---------- 66.6: two agent's tasks side by side ----------


class TasksClient(FakeClient):
    """Three tasks of the agent, each with its own goal, and a chat's run."""

    def __init__(self):
        super().__init__()
        self.goals = {"auto1": "Посчитать строки", "auto2": "Собрать отчёт", "auto3": "Найти дубликаты"}
        self.run_list = [{**AUTO_RUN, "id": rid, "conversation_id": rid, "goal": goal}
                         for rid, goal in self.goals.items()]  # fmt: skip
        self.run_list.append(dict(RUN))

    def run_plan(self, run_id):
        plan = super().run_plan(run_id)
        return {**plan, "goal": self.goals.get(run_id, plan["goal"])}


def test_two_agent_tasks_stand_side_by_side_each_with_its_own_task_and_form(app):  # noqa: F811
    """The open task, the new task's form and its «Когда» are an area's own: Alt+click on «Агент» opens another area
    of the agent beside - a new task's form -, Alt+click on a task opens it beside, Ctrl+\\ in «Агент» a form beside.
    A task is open in one area at a time: chosen again elsewhere, its area becomes the active one. The list and the
    folders are everyone's; each area's card is its own task's."""
    app.attach(TasksClient(), start_events=False)
    wait_until(lambda: not app.bg.busy and len(app.agent_runs.tasks) == 3)
    app.setMode("agent")
    first = app.pane
    first.autonomy_view.select("auto1")
    app.openModeBeside("agent")  # Alt+click on «Агент»: another area of it, a new task's form
    second = app.pane
    assert [p.kind for p in app.main.places] == ["agent", "agent"] and second is not first
    assert (first.autonomy_view.selectedId, second.autonomy_view.selectedId) == ("auto1", "")
    assert app.mode == "agent" and app.autonomy_view is second.autonomy_view
    assert second.autonomy_view.draft["model_id"]  # its own new task: the models the form starts with

    second.autonomy_view.setField("goal", "Второе")  # the form and its «Когда» are the area's
    second.schedule_form.setField("when", "time")
    assert first.autonomy_view.draft["goal"] == "" and first.schedule_form.draft["when"] == "now"
    rows = {r["id"]: r["selected"] for r in first.autonomy_view.tasks}
    assert rows == {"auto1": True, "auto2": False, "auto3": False}  # its list marks its own task
    assert not any(r["selected"] for r in second.autonomy_view.tasks)

    second.autonomy_view.select("auto1")  # open in the first: the first is the active one, the second keeps its form
    assert app.pane is first and second.autonomy_view.selectedId == ""
    assert second.autonomy_view.draft["goal"] == "Второе"
    app.openTaskBeside("auto1")  # the same: no new area
    assert app.pane is first and len(app.main.places) == 2
    app.openTaskBeside("auto3")  # Alt+click on a task in the list: beside the active one
    third = app.pane
    assert app.main.places == [first, third, second] and third.autonomy_view.selectedId == "auto3"
    wait_until(lambda: not app.bg.busy and third.autonomy_view.task["goal"] == "Найти дубликаты")
    assert first.autonomy_view.task["goal"] == "Посчитать строки"

    send(app, "approval.requested", {"approval": {**APPROVAL, "id": "ap7", "conversation_id": "auto1",
                                                  "tool": "set_plan", "input": {"version": 2}}})  # fmt: skip
    assert first.approval_card.card.get("id") == "ap7" and first.approval_card.cardCount == 1
    assert third.approval_card.card == {} and second.approval_card.card == {}
    assert "ждёт подтверждения" not in app.flashText  # its area shows it: no line at the top
    app.approvals.openChat("auto3")  # the shield's list, the capsule: to its area
    assert app.pane is third

    app.splitPane()  # Ctrl+\\ in «Агент»: a new task's form beside
    fourth = app.pane
    assert fourth.kind == "agent" and fourth.autonomy_view.selectedId == "" and len(app.main.places) == 4
    app.splitPane()  # four at most
    assert len(app.main.places) == 4 and app.flashText

    app.set_pane(first)
    app.setMode("chats")  # the first area shows chats now, its task kept for later
    assert first.kind == "chats" and first.autonomy_view.selectedId == "auto1"
    fourth.autonomy_view.select("auto1")  # no area of the agent shows it now: the fourth may
    assert fourth.autonomy_view.selectedId == "auto1"
    app.setMode("agent")  # areas of the agent are there: one of them is the active one, the first stays a chat's
    assert app.pane in (second, third, fourth) and first.kind == "chats"


def test_an_area_switched_to_the_agent_with_its_task_open_elsewhere_shows_a_new_task(app):  # noqa: F811
    """An area that showed a task, then chats, shows the agent again: its task opened in another area meanwhile - a
    new task's form, not the same task twice."""
    app.attach(TasksClient(), start_events=False)
    wait_until(lambda: not app.bg.busy and len(app.agent_runs.tasks) == 3)
    app.setMode("agent")
    first = app.pane
    first.autonomy_view.select("auto1")
    app.setMode("chats")
    app.openModeBeside("agent")
    second = app.pane
    second.autonomy_view.select("auto1")  # the first shows chats: its task is no area's now
    assert second.autonomy_view.selectedId == "auto1" and app.pane is second
    app.close_pane(second)
    assert app.pane is first and first.kind == "chats"
    app.openModeBeside("agent")
    third = app.pane
    third.autonomy_view.select("auto1")
    app.set_pane(first)
    app._set_kind(first, "agent")  # as «Агент» would with no area of it - the first's task is the third's
    assert first.autonomy_view.selectedId == "" and third.autonomy_view.selectedId == "auto1"


def test_the_agents_areas_come_back_with_their_tasks_after_a_restart(app, tmp_path):  # noqa: F811
    """A chat and two areas of the agent - a task and a new task's form: after a restart each area comes back with
    what it showed, once the hub's list of tasks is read."""
    app.attach(TasksClient(), start_events=False)
    wait_until(lambda: not app.bg.busy and len(app.agent_runs.tasks) == 3)
    opened(app)
    app.openModeBeside("agent")
    app.pane.autonomy_view.select("auto2")
    app.openModeBeside("agent")
    app.set_pane(app.main.places[0])
    app.save_places()
    app.settings.sync()
    control = Controller(data_paths().ensure(), QSettings(str(tmp_path / "app.ini"), QSettings.Format.IniFormat),
                         Theme("dark"))  # fmt: skip
    control.attach(TasksClient(), start_events=False)
    try:
        wait_until(lambda: not control.bg.busy and control._restored and control.agent_runs.tasks)
        wait_until(lambda: control.main.places[1].autonomy_view.selectedId == "auto2")
        places = control.main.places
        assert [p.kind for p in places] == ["chats", "agent", "agent"] and places[0].current == "c1"
        assert [p.autonomy_view.selectedId for p in places[1:]] == ["auto2", ""]
        assert control.mode == "chats" and control.pane is places[0]
    finally:
        control.shutdown()


def test_two_agent_tasks_stand_side_by_side_in_the_window(quick):
    """In the window: Alt+click on «Агент» and on a task in the list - each area of the agent its own view, its task's
    goal in its head; a request of a task stands over that task's area alone; «×» takes an area and its view away."""
    control, window = quick.controller, quick.window
    root = window.contentItem()
    window.resize(1920, 1000)
    client = TasksClient()
    control.attach(client, start_events=False)
    wait_until(lambda: not control.bg.busy and len(control.agent_runs.tasks) == 3)
    control.setMode("agent")
    control.autonomy_view.select("auto1")
    settle(quick)
    sidebar = item_named(root, "sidebar")
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.AltModifier,
                     middle(item_named(sidebar, "tab-agent")))  # fmt: skip
    wait_until(lambda: len(control.main.places) == 2)
    wait_until(lambda: len(items_named(item_named(sidebar, "agentTasks"), "agentTaskRow")) == 3)
    rows = sorted(items_named(item_named(sidebar, "agentTasks"), "agentTaskRow"), key=lambda r: r.y())
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.AltModifier, middle(rows[1]))  # auto2
    wait_until(lambda: len(control.main.places) == 3)
    settle(quick)
    places = list(control.main.places)
    assert [p.autonomy_view.selectedId for p in places] == ["auto1", "", "auto2"]  # auto2 right of the active one
    views = [quick.areas.agent_of(p) for p in places]
    assert all(v is not None and v.isVisible() for v in views) and len(set(map(id, views))) == 3
    boxes = [box(v) for v in views]
    assert boxes[0].right() <= boxes[1].left() + 1 and boxes[1].right() <= boxes[2].left() + 1  # side by side
    goals = [item_named(v, "agentTaskGoal") for v in views]
    wait_until(lambda: [goals[0].property("text"), goals[2].property("text")] == ["Посчитать строки", "Собрать отчёт"])
    assert item_named(views[1], "agentForm").isVisible() and not item_named(views[0], "agentForm").isVisible()
    heads = [item_named(s, "hostTitle").property("text")
             for s in sorted(items_named(root, "paneSlot"), key=lambda s: s.x())]  # fmt: skip
    assert heads == ["Посчитать строки", "Автономный агент", "Собрать отчёт"]

    send(control, "approval.requested", {"approval": {**APPROVAL, "id": "ap8", "conversation_id": "auto2",
                                                      "tool": "set_plan", "input": {"version": 2}}})  # fmt: skip
    cards = [item_named(v, "agentApprovalBanner") for v in views]
    wait_until(lambda: cards[2].property("opacity") == 1)
    settle(quick)
    assert [c.isVisible() for c in cards] == [False, False, True]

    slot = next(s for s in items_named(root, "paneSlot") if s.property("pane") is places[2])
    click(window, item_named(slot, "hostClose"))
    wait_until(lambda: len(control.main.places) == 2)
    settle(quick)
    assert quick.areas.agent_of(places[2]) is None and views[0].isVisible() and views[1].isVisible()
    assert [p.autonomy_view.selectedId for p in control.main.places] == ["auto1", ""]
    assert quick.warnings == []


# ---------- 66.7: projects side by side ----------


def two_projects(app):  # noqa: F811
    """The fake hub's «LocalChat» (p1) and a second project, «Site» (p2)."""
    app.client.project_list.append({"id": "p2", "name": "Site", "path": "D:/Code/Site", "exists": True})
    app.project_list.load()
    wait_until(lambda: not app.bg.busy and len(app.project_list.items) == 2)


def test_each_area_of_projects_has_its_own_open_project(app):  # noqa: F811
    """66.7а: each place has its own open project - its tree, its file, its search; the list is everyone's. The window
    serves the active area's project (the navigator, the terminals); a project's own events go to every place it is
    open in; a project removed leaves every place it was open in. One project may be open in two places, each with
    its own file."""
    two_projects(app)
    app.setMode("projects")
    first = app.pane
    app.projects.openProject("p1")
    wait_until(lambda: not app.bg.busy and len(first.project.tree.rows) == 3)
    second = app.add_pane()
    app.set_pane(second)
    app._set_kind(second, "projects")  # an area of «Проекты» beside: the project chosen last
    assert second.project.currentId == "p1" and second.project is not first.project
    second.project.openProject("p2")
    wait_until(lambda: not app.bg.busy and len(second.project.tree.rows) == 3)
    assert (first.project.currentId, second.project.currentId) == ("p1", "p2")
    assert first.project.tree is not second.project.tree and first.project.items is second.project.items
    assert app.projects is second.project and app.terminals._project == "p2"  # the active area's
    app.set_pane(first)
    assert app.projects is first.project and app.terminals._project == "p1"
    assert [p["selected"] for p in first.project.projectList] == [True, False]

    first.project.openFile("README.md")
    second.project.openFile("src/app.py")
    wait_until(lambda: not app.bg.busy and first.project.file.get("path") and second.project.file.get("path"))
    assert (first.project.file["path"], second.project.file["path"]) == ("README.md", "src/app.py")
    first.project.search("print", False, False)
    assert first.project.searchActive and not second.project.searchActive

    send(app, "project.git", {"project_id": "p2", "branch": "dev", "changes": [], "log": []})  # p2's own: the second's
    assert second.project.git.get("branch") == "dev" and first.project.git.get("branch") != "dev"

    second.project.openProject("p1")  # the same project in both, each its own file
    wait_until(lambda: not app.bg.busy and len(second.project.tree.rows) == 3)
    second.project.openFile("src/app.py")
    wait_until(lambda: not app.bg.busy and second.project.file.get("path") == "src/app.py")
    assert first.project.file["path"] == "README.md"
    second.project.openProject("p2")
    send(app, "project.removed", {"id": "p2"})  # gone: every place it was open in shows none
    assert second.project.currentId == "" and first.project.currentId == "p1"
    assert [p["id"] for p in app.project_list.items] == ["p1"]


def test_a_session_opens_in_the_area_that_shows_its_project(app):  # noqa: F811
    """66.7а: a project's session opens in the area of «Проекты» that shows its project, not in the active one of
    another project; a session opened beside stands in an area of its own project."""
    two_projects(app)
    plain = app.client.conversations

    def conversations():
        found = plain()
        session = {"id": "s2", "title": "Сеанс сайта", "updated_at": "2026-12-15T01:00:00Z", "home_project": "p2",
                   "last_model_id": "llama-swap/coder"}  # fmt: skip
        return {**found, "conversations": [session, *found["conversations"]]}

    app.client.conversations = conversations
    app.load_conversations()
    wait_until(lambda: not app.bg.busy and any(c["id"] == "s2" for c in app.conversations))
    app.setMode("projects")
    first = app.pane
    first.project.openProject("p1")
    second = app.add_pane()
    app.set_pane(second)
    app._set_kind(second, "projects")
    second.project.openProject("p2")
    app.set_pane(first)
    app.openChat("s2")  # from the palette: the area of «Site»
    wait_until(lambda: not app.bg.busy and second.current == "s2")
    assert app.pane is second and second.shows == "chat" and first.project.currentId == "p1"
    app.closePane(second)
    app.openBeside("s2")  # beside the first («LocalChat»): an area of its own project
    third = app.pane
    wait_until(lambda: not app.bg.busy and third.current == "s2")
    assert third.project.currentId == "p2" and third.shows == "chat" and first.project.currentId == "p1"


def test_the_editors_tabs_of_two_projects_each_shown_in_one_place(app):  # noqa: F811
    """66.7б: the editor holds the tabs of every project shown, each tab shown in one place; the tab shown is the
    active area's. Another project in a place closes the tabs of the one it showed - asked about unsaved edits -,
    unless another place still shows that one. A file whose tab another place shows: that place is the active one."""
    from tests.test_code_editor import Tabs, typed

    two_projects(app)
    view = app.editor
    tabs = Tabs(view)
    app.setMode("projects")
    first = app.pane
    first.project.openProject("p1")
    second = app.add_pane()
    app.set_pane(second)
    app._set_kind(second, "projects")
    second.project.openProject("p2")
    second.project.openFile("README.md")
    wait_until(lambda: not app.bg.busy and second.project.openPath == "README.md")
    view.open("p2", "README.md")  # «Править» in the second, the active area
    wait_until(lambda: view.has("p2", "README.md") and not view.busy)
    app.set_pane(first)
    first.project.openFile("src/app.py")
    wait_until(lambda: not app.bg.busy and first.project.openPath == "src/app.py")
    view.open("p1", "src/app.py")
    wait_until(lambda: view.has("p1", "src/app.py") and not view.busy)
    assert (view.countOf("p1"), view.countOf("p2")) == (1, 1) and view.active == "p1:src/app.py"
    assert (view.shown_in(first.project), view.shown_in(second.project)) == ("p1:src/app.py", "p2:README.md")
    app.set_pane(second)
    assert view.active == "p2:README.md" and view.path == "README.md"  # the active area's tab
    typed(tabs["p2:README.md"], "x\n", 0)
    view.check("p2:README.md")

    second.project.openProject("p1")  # «Site» leaves the second and is shown nowhere: its unsaved tab is asked about
    assert app.question["confirm"] == "Сохранить" and second.project.currentId == "p2"
    app.answerOther()  # «Не сохранять»
    wait_until(lambda: second.project.currentId == "p1")
    assert view.countOf("p2") == 0 and view.has("p1", "src/app.py")  # the first's tab stays
    second.project.openFile("src/app.py")  # the first edits it: the first is the active area, the second stays
    assert app.pane is first and second.project.openPath == "" and view.shown_in(first.project) == "p1:src/app.py"
    app.set_pane(second)
    assert view.active == ""  # the second shows no tab
    app.set_pane(first)
    first.project.openProject("p2")  # the first leaves «LocalChat» - the second shows it still: no question
    assert app.question == {} and view.has("p1", "src/app.py") and view.shown_in(first.project) == ""
    app.set_pane(second)
    second.project.openFile("src/app.py")  # shown nowhere now: the second takes it
    wait_until(lambda: not app.bg.busy and second.project.openPath == "src/app.py")
    assert view.shown_in(second.project) == "p1:src/app.py" and view.active == "p1:src/app.py"


def test_two_projects_stand_side_by_side_in_the_window(quick):
    """66.7в: Alt+click on «Проекты» - another area of it, the same project; the navigator serves the active one: it
    chooses another project there. Each area its own view - its project, its file; a tab's editor stands in the area
    that shows it, and a file edited in one area, gone to from the other, takes the window back there. The terminals'
    panel stands in the active one. «×» takes an area and its view away."""
    control, window = quick.controller, quick.window
    root = window.contentItem()
    window.resize(1920, 1000)
    two_projects(control)
    control.setMode("projects")
    first = control.pane
    control.projects.openProject("p1")
    settle(quick)
    sidebar = item_named(root, "sidebar")
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.AltModifier,
                     middle(item_named(sidebar, "tab-projects")))  # fmt: skip
    wait_until(lambda: len(control.main.places) == 2)
    second = control.pane
    assert second.kind == "projects" and second.project.currentId == "p1"  # the project the window served
    control.projects.openProject("p2")  # the navigator's menu, for the active area
    settle(quick)
    views = [quick.areas.view_of(p, "projects") for p in (first, second)]
    assert all(v is not None and v.isVisible() for v in views) and box(views[0]).right() <= box(views[1]).left() + 1
    heads = [item_named(s, "hostTitle").property("text")
             for s in sorted(items_named(root, "paneSlot"), key=lambda s: s.x())]  # fmt: skip
    assert heads == ["LocalChat", "Site"]

    first.project.openFile("README.md")
    second.project.openFile("src/app.py")
    wait_until(lambda: first.project.openPath == "README.md" and second.project.openPath == "src/app.py")
    settle(quick)
    assert all(item_named(v, "projectFile").isVisible() for v in views)
    control.set_pane(first)
    control.editor.open("p1", "README.md")  # «Править» in the first
    wait_until(lambda: control.editor.has("p1", "README.md") and not control.editor.busy)
    settle(quick)
    hosts = [item_named(v, "editorHost") for v in views]
    text = next(e for e in items_named(hosts[0], "editorText") if e.isVisible())
    assert text.property("text") == "# Проект\n" and not any(e.isVisible() for e in items_named(hosts[1], "editorText"))
    assert not item_named(views[0], "codeView").isVisible() and item_named(views[1], "codeView").isVisible()

    control.set_pane(second)
    second.project.openProject("p1")  # the same project in the second; its README is edited in the first
    settle(quick)
    second.project.openFile("README.md")
    assert control.pane is first and second.project.openPath == ""  # the window goes to the first, the second stays
    control.terminals.setPanelOpen(True)
    settle(quick)
    panels = [item_named(v, "terminalPanel") for v in views]
    assert [p.isVisible() for p in panels] == [True, False]  # the active area's
    control.set_pane(second)
    settle(quick)
    assert [p.isVisible() for p in panels] == [False, True]
    control.terminals.setPanelOpen(False)

    slot = next(s for s in items_named(root, "paneSlot") if s.property("pane") is second)
    click(window, item_named(slot, "hostClose"))
    wait_until(lambda: len(control.main.places) == 1)
    settle(quick)
    assert quick.areas.view_of(second, "projects") is None and views[0].isVisible()
    assert text.isVisible()  # the README's editor stands where it stood
    assert quick.warnings == []


def test_the_projects_areas_come_back_with_their_projects_after_a_restart(app, tmp_path):  # noqa: F811
    """66.7в: two areas of «Проекты» - «LocalChat» and «Site»: after a restart each comes back with its project."""
    two_projects(app)
    app.setMode("projects")
    app.projects.openProject("p1")
    app.openModeBeside("projects")
    app.projects.openProject("p2")
    assert [p.project.currentId for p in app.main.places] == ["p1", "p2"]
    app.save_places()
    app.settings.sync()
    control = Controller(data_paths().ensure(), QSettings(str(tmp_path / "app.ini"), QSettings.Format.IniFormat),
                         Theme("dark"))  # fmt: skip
    client = FakeClient()
    client.project_list.append({"id": "p2", "name": "Site", "path": "D:/Code/Site", "exists": True})
    control.attach(client, start_events=False)
    try:
        wait_until(lambda: not control.bg.busy and control._restored and len(control.main.places) == 2)
        wait_until(lambda: [p.project.currentId for p in control.main.places] == ["p1", "p2"])
        assert [p.kind for p in control.main.places] == ["projects", "projects"]
    finally:
        control.shutdown()


# ---------- 66.8: two Studios side by side ----------

WAN = {"model_id": "wan", "name": "Wan2.2 TI2V 5B Turbo", "tier": "video", "size": 832, "steps": 4, "cfg": 1.0}


def two_studios(app):  # noqa: F811
    """The Studio in the main window's area, and another Studio beside it - its models known, a video model too."""
    app.client.visual_videos = [WAN]
    app.setMode("studio")
    wait_until(lambda: not app.bg.busy and app.visual_jobs._loaded and app.visual_view.hasVideo)
    app.openModeBeside("studio")  # Alt+click on «Студия»
    wait_until(lambda: not app.bg.busy)
    return list(app.main.places)


def job_changed(app, job, **fields):  # noqa: F811
    send(app, "visual.changed", {"job": {**job, **fields}})


def test_two_studios_each_their_own_form_and_canvas_the_queue_and_the_latest_everyones(app):  # noqa: F811
    """Alt+click on «Студия»: another Studio beside - its own description, its own kind (a picture here, a video
    there), its own job on its canvas, its preview its job's alone; the queue and «Последние» are both Studios' - each
    strip shows the jobs besides its own canvas's, each marks its own as chosen. A job on one canvas is not shown on
    the other: chosen there, the area that shows it is the active one."""
    client = app.client
    first, second = two_studios(app)
    assert app.pane is second and (first.kind, second.kind) == ("studio", "studio")
    one, two = first.visual_view, second.visual_view
    assert one is not two and app.visual_view is two  # the window serves the active area's Studio
    one.setPrompt("рыжая лиса в снегу")
    two.setPrompt("кот на крыше")
    two.setMode("video")
    assert (one.prompt, one.mode, two.prompt, two.mode) == ("рыжая лиса в снегу", "picture", "кот на крыше", "video")
    one.draw()
    wait_until(lambda: not app.bg.busy and one.shown_job().get("id") == "v1")
    two.draw()
    wait_until(lambda: not app.bg.busy and two.shown_job().get("id") == "v2")
    assert [c[0] for c in client.visual_calls] == ["draw", "video"] and one.busy and two.busy
    assert one.shown_job()["prompt"] == "рыжая лиса в снегу" and two.shown_job()["prompt"] == "кот на крыше"
    assert [q["id"] for q in app.visual_jobs.queue] == ["v2", "v1"]  # the hub's one queue
    assert [r["key"] for r in one.queue_rows.rows] == ["v2"] and [r["key"] for r in two.queue_rows.rows] == ["v1"]

    drawn = {**client.visual_jobs_list[1], "status": "running"}
    job_changed(app, drawn)
    send(app, "visual.progress", {"id": "v1", "step": 2, "steps": 4, "preview": base64.b64encode(PICTURE).decode()})
    assert one.statusText == "рисую: шаг 2 из 4" and one.pictureSource.startswith("image://pictures/preview/v1/")
    assert two.pictureSource == "" and two.percent == 0.0  # the other canvas's job: no step, no preview of v1's
    job_changed(app, drawn, status="done", seconds=4.5, file="2026-12/v1.png")
    wait_until(lambda: not app.bg.busy and one.done)
    assert [r["id"] for r in one.recent] == [r["id"] for r in two.recent] == ["v1"]
    assert one.recent[0]["chosen"] and not two.recent[0]["chosen"]
    assert "v1" not in app.visual_jobs.provider.previews  # its preview goes with its drawing

    job_changed(app, client.visual_jobs_list[0], status="cancelled")  # the video stopped: the second canvas is free
    assert not two.busy
    two.pick("v1")  # on the first canvas: that area is the active one, this canvas keeps its own
    assert app.pane is first and two.shown_job()["id"] == "v2" and one.shown_job()["id"] == "v1"


def test_the_director_the_sound_and_a_job_are_shown_in_one_area_at_a_time(app):  # noqa: F811
    """«Режиссёр» is one: chosen in the second Studio while the first shows it, the first is the active one; shown in
    a place whose area shows something else now, it goes to the one that asks. So does «Аудио», and a job on a
    canvas."""
    first, second = two_studios(app)
    one, two = first.visual_view, second.visual_view
    one.setKind("director")
    assert (one.kind, two.kind) == ("director", "manual")
    app.set_pane(second)
    app.film_view.setKind("director")  # «Вручную | Режиссёр» of the window's Studio - the second's
    assert app.pane is first and (one.kind, two.kind) == ("director", "manual")
    assert app.film_view.kind == "director"  # the window serves the first's now

    one.setKind("manual")
    one.setMode("audio")
    two.setMode("audio")
    assert app.pane is first and (one.mode, two.mode) == ("audio", "picture")
    app.setMode("chats")  # the first area shows a chat: its sound waits there unseen
    assert first.shows == "chat" and app.pane is first
    two.setMode("audio")
    assert (one.mode, two.mode) == ("picture", "audio")  # let go there, taken here
    two.setKind("director")
    one.setKind("director")  # the second area shows it: that one is the active one
    assert app.pane is second and (one.kind, two.kind) == ("manual", "director")
    two.setKind("manual")

    two.setMode("picture")
    two.setPrompt("лиса")
    two.draw()
    wait_until(lambda: not app.bg.busy and two.shown_job().get("id"))
    job = two.shown_job()
    job_changed(app, job, status="done", seconds=3.0, file="2026-12/x.png")
    wait_until(lambda: not app.bg.busy and two.done)
    one.setKind("manual")
    one.pick(job["id"])  # the second area shows it: that one is the active one
    assert app.pane is second and one.shown_job() == {}
    app.setMode("agent")  # the second area shows the agent now: the job waits on its canvas unseen
    assert second.shows == "agent"
    one.pick(job["id"])
    assert one.shown_job()["id"] == job["id"] and two.shown_job() == {}  # let go there, shown here


def test_a_chats_draw_goes_to_the_studio_the_window_serves(app):  # noqa: F811
    """A chat beside two Studios: «Нарисовать» with what was typed - the first Studio of the window is the active
    area then, and its description is what was typed; the other keeps its own."""
    opened(app)
    chat = app.pane
    app.openModeBeside("studio")
    app.openModeBeside("studio")
    first, second = app.main.places[1:]
    second.visual_view.setPrompt("своё")
    app.set_pane(chat)
    app.visual_view.open("рыжая лиса в снегу")  # the composer's chip: what was typed, to the window's Studio
    app.openUi("draw")
    app.setMode("studio")  # what the window does with «draw» (Main.qml)
    assert app.pane is first and first.visual_view.prompt == "рыжая лиса в снегу"
    assert second.visual_view.prompt == "своё" and chat.shows == "chat"


def test_two_studios_come_back_after_a_restart(app, tmp_path):  # noqa: F811
    """The chat and two Studios side by side: after a restart there are two Studios again, beside the chat."""
    opened(app)
    app.openModeBeside("studio")
    app.openModeBeside("studio")
    app.set_pane(app.main.places[0])
    app.save_places()
    app.settings.sync()
    control = Controller(data_paths().ensure(), QSettings(str(tmp_path / "app.ini"), QSettings.Format.IniFormat),
                         Theme("dark"))  # fmt: skip
    control.attach(FakeClient(), start_events=False)
    try:
        wait_until(lambda: not control.bg.busy and control._restored)
        assert [p.kind for p in control.main.places] == ["chats", "studio", "studio"]  # the old code: one Studio
        assert control.pane is control.main.places[0] and control.mode == "chats"
    finally:
        control.shutdown()


def test_two_studios_stand_side_by_side_in_the_window(quick):
    """In the window: «Студия», then Alt+click on it - two Studios side by side, each its own view, its form in a
    column of its own, its own description; «Режиссёр» clicked in the second while the first shows it - the first is
    the active one, the second stays by hand; the window's own `Visual` is the active Studio's; «×» takes an area and
    its view away."""
    control, window = quick.controller, quick.window
    root = window.contentItem()
    window.resize(1920, 1000)
    control.client.visual_videos = [WAN]
    settle(quick)
    sidebar = item_named(root, "sidebar")
    click(window, item_named(sidebar, "tab-studio"))
    wait_until(lambda: control.mode == "studio" and control.visual_view.hasVideo)
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.AltModifier,
                     middle(item_named(sidebar, "tab-studio")))  # fmt: skip
    wait_until(lambda: len(control.main.places) == 2)
    settle(quick)
    first, second = control.main.places
    views = [quick.areas.view_of(p, "studio") for p in (first, second)]
    assert all(v is not None and v.isVisible() for v in views) and views[0] is not views[1]
    studios = [item_named(v, "studioView") for v in views]
    assert box(views[0]).right() <= box(views[1]).left() + 1  # side by side
    for view, studio in zip(views, studios, strict=True):  # the form in a column of its own area
        form = item_named(studio, "studioForm")
        assert form.isVisible() and box(view).left() <= box(form).left() and box(form).right() <= box(view).right()
    heads = [item_named(s, "hostTitle").property("text") for s in items_named(root, "paneSlot")]
    assert heads == ["Студия", "Студия"]
    first.visual_view.setPrompt("рыжая лиса в снегу")
    settle(quick)
    prompts = [item_named(s, "visualPrompt") for s in studios]
    assert [p.property("text") for p in prompts] == ["рыжая лиса в снегу", ""]
    assert quick.engine.rootContext().contextProperty("Visual") is second.visual_view

    click(window, item_saying(item_named(studios[0], "studioKind"), "Режиссёр"))
    wait_until(lambda: control.pane is first and first.visual_view.kind == "director")
    settle(quick)
    directors = [item_named(s, "directorView") for s in studios]
    assert directors[0].isVisible() and not directors[1].isVisible()
    assert quick.engine.rootContext().contextProperty("Visual") is first.visual_view
    click(window, item_saying(item_named(studios[1], "studioKind"), "Режиссёр"))
    wait_until(lambda: control.pane is first)
    settle(quick)
    assert second.visual_view.kind == "manual" and not directors[1].isVisible() and directors[0].isVisible()

    slot = next(s for s in items_named(root, "paneSlot") if s.property("pane") is second)
    click(window, item_named(slot, "hostClose"))
    wait_until(lambda: len(control.main.places) == 1)
    settle(quick)
    assert quick.areas.view_of(second, "studio") is None and views[0].isVisible()
    assert quick.warnings == []


def test_two_studios_one_under_the_other_keep_their_work_whole_and_scroll_to_the_queue(quick):
    """«Стабилизация» from 66.8 (the picture of 900×560): two Studios one under the other have some 210 points each,
    and the canvas got 72 of them - the work's card, 160 at the least and its words under it, went up over the area's
    head and under the queue's strip, which hid its words. The canvas keeps its card's room now and the centre
    scrolls, as the form beside it does; at its full height nothing scrolls."""
    control, window = quick.controller, quick.window
    root = window.contentItem()
    control.client.visual_videos = [WAN]
    window.resize(900, 560)
    settle(quick)
    sidebar = item_named(root, "sidebar")
    tab = item_named(sidebar, "tab-studio")
    click(window, tab)
    wait_until(lambda: control.mode == "studio" and control.visual_view.hasVideo)
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.AltModifier, middle(tab))
    wait_until(lambda: len(control.main.places) == 2)
    settle(quick)
    first, second = control.main.places
    views = [quick.areas.view_of(p, "studio") for p in (first, second)]
    assert box(views[1]).top() >= box(views[0]).bottom() - 1  # one under the other
    first.visual_view.setPrompt("рыжая лиса в снегу на опушке зимнего леса")
    second.visual_view.setPrompt("кот на крыше под луной")
    for place in (first, second):  # each its job on its canvas, the other's in its queue's strip
        place.visual_view.draw()
        wait_until(lambda place=place: not control.bg.busy and place.visual_view.shown_job().get("id"))
    studios = [item_named(v, "studioView") for v in views]
    cards = [item_named(s, "visualCard") for s in studios]
    wait_until(lambda: all(c.property("active") for c in cards))
    settle(quick)
    for studio, card in zip(studios, cards, strict=True):
        canvas, queue = item_named(studio, "visualCanvas"), item_named(studio, "visualQueue")
        assert queue.isVisible() and queue.property("count") == 1
        assert box(card).top() >= box(canvas).top() - 0.5 and box(card).bottom() <= box(canvas).bottom() + 0.5
        assert box(card).top() >= box(studio).top()  # not over the area's head
        assert box(queue).top() >= box(card).bottom()  # the strip under the card's words, not over them
        flick = item_named(studio, "stageFlick")
        assert flick.property("interactive")  # the centre scrolls - to the strip, below
        flick.setProperty("contentY", flick.property("contentHeight") - flick.property("height"))
        settle(quick)
        assert box(queue).bottom() <= box(studio).bottom() + 0.5
    window.resize(1280, 820)  # side by side, the full height: nothing scrolls, the centre at its top
    settle(quick)
    assert box(views[1]).left() >= box(views[0]).right() - 1
    for studio in studios:
        flick = item_named(studio, "stageFlick")
        assert not flick.property("interactive") and flick.property("contentY") == 0
    assert quick.warnings == []
