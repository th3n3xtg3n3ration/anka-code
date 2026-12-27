# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The conversation list of Anka Desktop: pins, colours, names, places and unread marks.

The api is called as the page calls it; the conversations are plain files in a made folder, so
no engine is started and no real home folder is read.
"""

import pytest

from anka.conversation import chats
from anka.conversation.session import ConversationSession, ConversationTurn, SessionManager
from anka.desktop import chatlist
from anka.desktop.api import Api


@pytest.fixture(autouse=True)
def home(monkeypatch, tmp_path):
    """The conversations and the texts of the page live in the test's own folders."""
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "data"))


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "shop"
    root.mkdir()
    return root


@pytest.fixture
def manager(tmp_path):
    return SessionManager(tmp_path / "config" / "sessions")


def conversation(manager, session_id, workspace, prompt="a question", answer="an answer"):
    session = ConversationSession(session_id=session_id, workspace=workspace)
    session.add_turn(ConversationTurn("t", prompt, answer))
    manager.save_session(session)
    return session


def api_for(project):
    return Api(folder=project)


# The rules of the list ------------------------------------------------------


def test_a_pin_keeps_its_colour_and_its_place(manager, tmp_path):
    conversation(manager, "session-one", str(tmp_path))
    conversation(manager, "session-two", str(tmp_path))
    chatlist.set_pin(manager, "session-one", True, "")
    chatlist.set_pin(manager, "session-two", True, "blue")
    marks = chatlist.view(manager, ["session-one", "session-two"])
    assert marks["session-one"]["pinned"] and marks["session-one"]["place"] == 0
    assert marks["session-two"]["colour"] == "blue" and marks["session-two"]["place"] == 1
    chatlist.set_pin(manager, "session-two", True, "red")  # Changing the colour keeps the place.
    assert chatlist.view(manager, ["session-two"])["session-two"]["place"] == 1


def test_a_colour_outside_the_console_colours_is_refused(manager, tmp_path):
    conversation(manager, "session-one", str(tmp_path))
    with pytest.raises(ValueError):
        chatlist.set_pin(manager, "session-one", True, "purple")
    assert not chatlist.view(manager, ["session-one"])["session-one"]["pinned"]


def test_moving_swaps_two_pinned_conversations_and_stops_at_the_ends(manager, tmp_path):
    for name in ("session-a", "session-b"):
        conversation(manager, name, str(tmp_path))
        chatlist.set_pin(manager, name, True, "")
    assert chatlist.move(manager, "session-b", -1) is True
    assert manager.pinned_ids() == ["session-b", "session-a"]
    assert chatlist.move(manager, "session-b", -1) is False  # Already first.
    with pytest.raises(ValueError):
        chatlist.move(manager, "session-b", 2)


def test_a_conversation_that_is_not_pinned_does_not_move(manager, tmp_path):
    conversation(manager, "session-a", str(tmp_path))
    assert chatlist.move(manager, "session-a", 1) is False


def test_unread_means_an_answer_came_after_the_last_look(manager, tmp_path):
    conversation(manager, "session-a", str(tmp_path))
    assert (
        chatlist.view(manager, ["session-a"])["session-a"]["unread"] is False
    )  # Never marked: not new.
    chatlist.seen(manager, "session-a")
    assert chatlist.view(manager, ["session-a"])["session-a"]["unread"] is False
    session = manager.resume("session-a")
    session.add_turn(ConversationTurn("t", "more", "another answer"))
    manager.save_session(session)
    assert chatlist.view(manager, ["session-a"])["session-a"]["unread"] is True
    chatlist.seen(manager, "session-a")
    assert chatlist.view(manager, ["session-a"])["session-a"]["unread"] is False


def test_rename_cuts_the_title_to_a_short_line(manager, tmp_path):
    conversation(manager, "session-a", str(tmp_path))
    title = chatlist.rename(manager, "session-a", "  Sepet\n\n" + "x" * 200)
    assert "\n" not in title and len(title) <= chats.MAX_TITLE
    assert manager.info("session-a").title == title


# Ids that could make a path are refused --------------------------------------


@pytest.mark.parametrize("bad", ["", "../x", "a/b", "..", ".hidden", "a\\b", "x" * 200, None, 3])
def test_an_id_with_a_path_or_a_wrong_shape_is_refused(bad):
    with pytest.raises(ValueError):
        chatlist.checked_id(bad)


def test_a_normal_id_is_accepted():
    assert chatlist.checked_id("session-3f9a1c2b") == "session-3f9a1c2b"


# The api the page calls -------------------------------------------------------


def test_the_page_sees_pins_colours_and_unread_in_the_project_view(project):
    manager = SessionManager()
    conversation(manager, "session-kept", str(project))
    conversation(manager, "session-plain", str(project))
    api = api_for(project)
    assert api.call(
        "conversation_pin",
        {"root": str(project), "session": "session-kept", "on": True, "colour": "cyan"},
    )["ok"]
    view = api.call("project", {"root": str(project)})
    stored = {item["id"]: item for item in view["stored"]}
    assert stored["session-kept"]["pinned"] is True
    assert stored["session-kept"]["colour"] == "cyan"
    assert stored["session-plain"]["pinned"] is False


def test_the_page_can_rename_pin_move_and_mark_a_conversation(project):
    manager = SessionManager()
    conversation(manager, "session-a", str(project))
    conversation(manager, "session-b", str(project))
    api = api_for(project)
    root = str(project)
    assert api.call(
        "conversation_rename", {"root": root, "session": "session-a", "title": "Sepet"}
    )["ok"]
    assert manager.info("session-a").title == "Sepet"
    assert api.call(
        "conversation_pin", {"root": root, "session": "session-a", "on": True, "colour": ""}
    )["ok"]
    assert api.call(
        "conversation_pin", {"root": root, "session": "session-b", "on": True, "colour": ""}
    )["ok"]
    assert api.call("conversation_move", {"root": root, "session": "session-b", "step": -1})["ok"]
    assert manager.pinned_ids() == ["session-b", "session-a"]
    assert api.call("conversation_seen", {"root": root, "session": "session-a"})["ok"]


@pytest.mark.parametrize(
    "args",
    [
        {"session": "../../etc/passwd"},
        {"session": "a/b"},
        {"session": ""},
        {"session": None},
        {"session": "session-missing"},
    ],
)
def test_a_bad_or_unknown_conversation_id_is_refused(project, args):
    api = api_for(project)
    for name in (
        "conversation_pin",
        "conversation_move",
        "conversation_rename",
        "conversation_seen",
    ):
        answer = api.call(name, {"root": str(project), "on": True, "step": 1, "title": "x", **args})
        assert answer["ok"] is False, name


def test_a_conversation_of_another_folder_is_refused(tmp_path, project):
    other = tmp_path / "blog"
    other.mkdir()
    conversation(SessionManager(), "session-elsewhere", str(other))
    answer = api_for(project).call(
        "conversation_pin",
        {"root": str(project), "session": "session-elsewhere", "on": True, "colour": ""},
    )
    assert answer == {"ok": False, "error": answer["error"]}
    assert SessionManager().pin_colour("session-elsewhere") == ""
    assert not SessionManager().pinned_ids()


def test_a_step_that_is_not_up_or_down_is_refused(project):
    manager = SessionManager()
    conversation(manager, "session-a", str(project))
    answer = api_for(project).call(
        "conversation_move", {"root": str(project), "session": "session-a", "step": True}
    )
    assert answer["ok"] is False


def test_a_bad_colour_is_refused_by_the_api(project):
    manager = SessionManager()
    conversation(manager, "session-a", str(project))
    answer = api_for(project).call(
        "conversation_pin",
        {"root": str(project), "session": "session-a", "on": True, "colour": "purple"},
    )
    assert answer["ok"] is False and not SessionManager().pinned_ids()


def test_the_list_counts_the_kept_answers_of_the_last_request(manager, tmp_path):
    conversation(manager, "session-a", str(tmp_path))
    assert chatlist.view(manager, ["session-a"], ["session-a"])["session-a"]["answers"] == 1
    session = manager.resume("session-a")  # Saved again from what is on disk, as a window does.
    session.turns[-1].variants = ["another", "third"]
    manager.save_session(session)
    # Only an open conversation is read for its answers; the others are not read at all.
    opened = chatlist.view(manager, ["session-a"], ["session-a"])
    assert opened["session-a"]["answers"] == 3


@pytest.mark.parametrize("name", ["../x", "", None, "session-not-open"])
def test_a_summary_is_only_for_an_open_conversation_with_a_clean_id(project, name):
    api = api_for(project)
    for method in ("summarize_before", "undo_summary"):
        answer = api.call(method, {"root": str(project), "session": name, "request": "a question"})
        assert answer["ok"] is False, method


def test_moving_between_kept_answers_is_for_an_open_conversation_only(project):
    answer = api_for(project).call(
        "answer_step", {"root": str(project), "session": "session-x", "step": 1}
    )
    assert answer["ok"] is False
    bad = api_for(project).call(
        "answer_step", {"root": str(project), "session": "session-x", "step": 2}
    )
    assert bad["ok"] is False


# Notes from another conversation -----------------------------------------------


def test_a_note_keeps_its_title_and_text_beside_the_model_text():
    from anka.conversation import chats

    note = {"from": "session-b", "from_title": "Blog " * 40, "text": "x" * 900}
    kept = chats.note_metadata(note)
    assert kept["note"] == "session-b"
    assert len(kept["note_title"]) <= chats.MAX_TITLE
    assert len(kept["note_text"]) <= chats.MAX_NOTE


def test_a_stored_note_is_replayed_as_a_note_and_never_as_a_request():
    from anka.cli import acp

    class Writer:
        def __init__(self):
            self.lines = []

        def write(self, data):
            self.lines.append(data)

        def flush(self):
            pass

    import io
    import types

    server = acp.Server(io.BytesIO(), Writer())
    sent = []
    server._replayed = lambda session, name, **fields: sent.append((name, fields))
    session = types.SimpleNamespace(id="session-x")
    # The note text names the request on purpose: it must still be a note, and not use the request up.
    messages = [
        {
            "role": "user",
            "content": "[Data from another conversation] fix the total",
            "metadata": {"note": "session-b", "note_title": "Blog", "note_text": "fix the total"},
        },
        {"role": "user", "content": "fix the total", "metadata": {"typed": "fix the total"}},
    ]
    server._replay(session, messages, ["fix the total"])
    assert sent[0] == ("anka_note", {"title": "Blog", "text": "fix the total"})
    assert sent[1] == ("user_message_chunk", {"content": {"type": "text", "text": "fix the total"}})
    assert len(sent) == 2


# Saving, opening and pictures: the user names the file in the window's dialog --------


def test_a_saved_conversation_is_written_where_the_user_picked_and_never_over_a_file(
    project, monkeypatch
):
    manager = SessionManager()
    conversation(manager, "session-a", str(project))
    api = api_for(project)
    # The conversation must be open in the window: the page only asks for open ones.
    api._projects[str(project)].conversations["session-a"] = {
        "id": "session-a",
        "title": "t",
        "state": "idle",
    }
    target = project.parent / "kept.anka.json"
    monkeypatch.setattr(api, "_pick_file", lambda root, save, name="": str(target))
    answer = api.call("save_conversation", {"root": str(project), "session": "session-a"})
    assert answer == {"ok": True, "saved": True, "name": "kept.anka.json"}
    opened = api.call("open_saved", {"root": str(project)})
    assert opened["ok"] is True and opened["turns"][0]["request"] == "a question"
    again = api.call("save_conversation", {"root": str(project), "session": "session-a"})
    assert again["ok"] is False  # The name is taken: nothing is replaced.
    assert '"turns"' in target.read_text(encoding="utf-8")


def test_a_file_that_is_not_a_saved_conversation_is_refused_and_shows_nothing(
    project, monkeypatch, tmp_path
):
    bad = tmp_path / "bad.json"
    bad.write_text('{"hello": "world"}', encoding="utf-8")
    api = api_for(project)
    monkeypatch.setattr(api, "_pick_file", lambda root, save, name="": str(bad))
    answer = api.call("open_saved", {"root": str(project)})
    assert answer["ok"] is False and "turns" not in answer


def test_an_answer_saved_as_a_picture_is_a_new_svg_file(project, monkeypatch, tmp_path):
    api = api_for(project)
    target = tmp_path / "answer.svg"
    monkeypatch.setattr(api, "_pick_file", lambda root, save, name="": str(target))
    answer = api.call("save_picture", {"root": str(project), "text": "The total is 12."})
    assert answer["ok"] is True and answer["saved"] is True
    assert "<svg" in target.read_text(encoding="utf-8")
    assert (
        api.call("save_picture", {"root": str(project), "text": "x"})["ok"] is False
    )  # Never replaced.
    assert api.call("save_picture", {"root": str(project), "text": "   "})["ok"] is False


def test_no_dialog_means_nothing_is_written(project, monkeypatch):
    api = api_for(project)
    monkeypatch.setattr(api, "_pick_file", lambda root, save, name="": "")
    assert api.call("save_picture", {"root": str(project), "text": "x"}) == {
        "ok": True,
        "saved": False,
    }


def test_a_pinned_conversation_is_in_the_view_even_when_it_is_not_among_the_recent_ones(
    project, monkeypatch
):
    """The recent list is capped; a pin must still be shown, or it is lost from the window."""
    from anka.desktop import api as api_module

    manager = SessionManager()
    conversation(manager, "session-old", str(project))
    chatlist.set_pin(manager, "session-old", True, "green")
    monkeypatch.setattr(api_module.ScreenData, "sessions", lambda self: {"sessions": []})
    view = api_for(project).call("project", {"root": str(project)})
    stored = {item["id"]: item for item in view["stored"]}
    assert stored["session-old"]["pinned"] is True
    assert stored["session-old"]["colour"] == "green"
    assert stored["session-old"]["title"]


def test_a_note_for_another_conversation_is_left_from_the_window_by_the_console_function(project):
    from anka.conversation import chats

    manager = SessionManager()
    conversation(manager, "session-src", str(project))
    conversation(manager, "session-dst", str(project))
    api = api_for(project)
    api._projects[str(project)].conversations["session-src"] = {
        "id": "session-src",
        "title": "src",
        "state": "idle",
    }
    answer = api.call(
        "leave_note",
        {
            "root": str(project),
            "session": "session-dst",
            "from": "session-src",
            "text": "Kargoyu da hesaba kat.",
        },
    )
    assert answer["ok"] is True
    notes = chats.notes_for(SessionManager(), "session-dst")
    assert (
        notes
        and notes[-1]["text"] == "Kargoyu da hesaba kat."
        and notes[-1]["from"] == "session-src"
    )


def test_a_note_needs_an_open_source_a_real_target_and_some_text(project):
    manager = SessionManager()
    conversation(manager, "session-dst", str(project))
    api = api_for(project)
    base = {"root": str(project), "session": "session-dst", "from": "session-closed", "text": "not"}
    assert api.call("leave_note", base)["ok"] is False  # The source is not open here.
    api._projects[str(project)].conversations["session-src"] = {
        "id": "session-src",
        "title": "s",
        "state": "idle",
    }
    same = {**base, "from": "session-src", "session": "session-src"}
    assert api.call("leave_note", same)["ok"] is False  # Not to itself.
    empty = {**base, "from": "session-src", "text": "   "}
    assert api.call("leave_note", empty)["ok"] is False
    assert (
        api.call("leave_note", {**base, "from": "../x", "session": "session-dst", "text": "a"})[
            "ok"
        ]
        is False
    )


def test_the_company_start_line_is_given_once_at_start_when_the_rules_are_untrusted(
    project, monkeypatch
):
    from anka.company import rules

    api = api_for(project)
    monkeypatch.setattr(
        rules,
        "start_line",
        lambda: "The company rules folder is not trusted; its rules are not used.",
    )
    answer = api.call("company_line", {})
    assert answer == {
        "ok": True,
        "line": "The company rules folder is not trusted; its rules are not used.",
    }
    monkeypatch.setattr(rules, "start_line", lambda: None)
    assert api.call("company_line", {}) == {"ok": True, "line": ""}


class FakeEngine:
    def __init__(self):
        self.calls = []

    def call(self, method, params):
        self.calls.append((method, params))
        if method == "session/new":
            return {"sessionId": "session-new"}
        return {"connected": False, "jobs": []}


def test_the_lagari_methods_forward_to_the_engine_with_the_session_and_refuse_bad_values(project):
    api = api_for(project)
    engine = FakeEngine()
    api._engine = lambda _project: engine
    root = str(project)
    api._projects[root].conversations["session-a"] = {
        "id": "session-a",
        "title": "a",
        "state": "idle",
    }
    assert api.call("lagari_status", {"root": root, "session": "session-a"})["ok"] is True
    assert engine.calls[-1] == ("lagari/status", {"sessionId": "session-a"})
    assert (
        api.call("lagari_status", {"root": root})["ok"] is True
    )  # No conversation: the engine makes one.
    assert engine.calls[-2] == ("session/new", {"cwd": root, "mcpServers": []})
    assert engine.calls[-1] == ("lagari/status", {"sessionId": "session-new"})
    assert api.call("lagari_permission", {"root": root, "mode": "always"})["ok"] is False
    assert (
        api.call("lagari_stop", {"root": root, "session": "session-a", "run": "../1"})["ok"]
        is False
    )
    assert api.call("lagari_here", {"root": root, "session": "../x", "run": "1"})["ok"] is False
    assert (
        api.call("lagari_start", {"root": root, "session": "session-a", "text": ""})["ok"] is True
    )
    assert engine.calls[-1][0] == "lagari/start" and engine.calls[-1][1]["confirmed"] is False
