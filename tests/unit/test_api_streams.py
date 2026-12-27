# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""REST: the event stream of a task, and the conversations of a project, with the same token."""

import json

import pytest

pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from anka.api import server as api  # noqa: E402
from anka.api.server import MAX_STREAMS, AnkaAPIServer  # noqa: E402
from anka.conversation.session import (  # noqa: E402
    ConversationSession,
    ConversationTurn,
    SessionManager,
)

HEADERS = {"Authorization": "Bearer correct-token"}


class NoRunExecutor:
    def __init__(self, root_path):
        self.root_path = root_path


@pytest.fixture
def server(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("ANKA_API_TOKEN", "correct-token")
    monkeypatch.setattr(api, "STREAM_POLL_SECONDS", 0.001)
    project = tmp_path / "project"
    project.mkdir()
    found = AnkaAPIServer(root_path=project, executor_class=NoRunExecutor)
    monkeypatch.setattr(found, "start_worker", lambda: None)
    monkeypatch.setattr(api, "server_instance", found)
    return found


@pytest.fixture
def client(server):
    return TestClient(api.app)


def events_of(response):
    found = []
    for block in response.text.split("\n\n"):
        for line in block.splitlines():
            if line.startswith("data: "):
                found.append(json.loads(line[len("data: ") :]))
    return found


def test_events_need_the_token(client, server):
    assert client.get("/v1/tasks/any/events").status_code == 401


def test_events_of_an_unknown_task_are_not_found(client):
    assert client.get("/v1/tasks/nope/events", headers=HEADERS).status_code == 404


def test_a_cancelled_task_streams_its_final_state_and_ends(client, server):
    accepted = client.post(
        "/v1/tasks/submit", json={"task_description": "fix it"}, headers=HEADERS
    ).json()
    client.post(f"/v1/tasks/{accepted['task_id']}/cancel", headers=HEADERS)
    response = client.get(f"/v1/tasks/{accepted['task_id']}/events", headers=HEADERS)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    states = [item["state"] for item in events_of(response)]
    assert states == ["cancelled"]


def test_a_queued_task_streams_each_change_only_once(client, server, monkeypatch):
    accepted = client.post(
        "/v1/tasks/submit", json={"task_description": "fix it"}, headers=HEADERS
    ).json()
    store = server.store
    original = server.get_task_status
    seen = []

    def changing(task_id):
        # The first look finds it queued, the next finds it done; a repeat is not sent again.
        status = original(task_id)
        seen.append(status["state"])
        if len(seen) == 2:
            store.cancel(task_id)
        return status

    monkeypatch.setattr(server, "get_task_status", changing)
    response = client.get(f"/v1/tasks/{accepted['task_id']}/events", headers=HEADERS)
    states = [item["state"] for item in events_of(response)]
    assert states == ["queued", "cancelled"]


def test_too_many_streams_are_refused(client, server):
    accepted = client.post(
        "/v1/tasks/submit", json={"task_description": "fix it"}, headers=HEADERS
    ).json()
    server._streams = MAX_STREAMS
    response = client.get(f"/v1/tasks/{accepted['task_id']}/events", headers=HEADERS)
    assert response.status_code == 429
    server._streams = 0


def _save(project, session_id, prompt, workspace):
    session = ConversationSession(session_id=session_id)
    session.turns.append(
        ConversationTurn(turn_id="t1", user_prompt=prompt, assistant_response="answer " + prompt)
    )
    session.workspace = workspace
    SessionManager().save_session(session)


def test_conversations_list_only_this_project(client, server):
    _save(server.root_path, "session-mine01", "add tests", str(server.root_path))
    _save(server.root_path, "session-other1", "not mine", "/somewhere/else")
    listed = client.get("/v1/conversations", headers=HEADERS).json()
    assert [item["session_id"] for item in listed] == ["session-mine01"]


def test_one_conversation_gives_its_turns_and_refuses_others(client, server):
    _save(server.root_path, "session-mine01", "add tests", str(server.root_path))
    _save(server.root_path, "session-other1", "not mine", "/somewhere/else")
    found = client.get("/v1/conversations/session-mine01", headers=HEADERS).json()
    assert found["turns"] == [{"request": "add tests", "answer": "answer add tests", "model": ""}]
    assert client.get("/v1/conversations/session-other1", headers=HEADERS).status_code == 404
    assert client.get("/v1/conversations/..%2Fsecret", headers=HEADERS).status_code == 404
    assert client.get("/v1/conversations/session-mine01").status_code == 401
