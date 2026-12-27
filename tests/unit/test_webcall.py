# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Web calls: signed, fresh, used once, limited, and only into the folder the user gave the service.

The rules are tested with a fake clock and no socket; one test sends a real call over the loopback
address of this computer. No model runs: a call only queues a task that waits for its approvals.
"""

import hmac
import json
import os
import sqlite3
import threading
from http.client import HTTPConnection

import keyring
import keyring.backend
import pytest
from typer.testing import CliRunner

from anka.cli import webcall
from anka.cli.webcall import State, accept, sign
from anka.kernel.store import TaskStore
from anka.workspace import config_root

NOW = 1_800_000_000
NONCE = "abcdefghijklmnop"
WINDOWS = os.name == "nt"


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    project = tmp_path / "project"
    project.mkdir()
    return project


@pytest.fixture
def setup(home):
    secret = webcall.add("tracker", home)
    return home, secret


def _headers(secret, body, *, stamp=str(NOW), nonce=NONCE, ctype="application/json", sig=None):
    return {
        "Content-Type": ctype,
        "X-Anka-Timestamp": stamp,
        "X-Anka-Signature": sig if sig is not None else sign(secret, stamp, nonce, body),
        "X-Anka-Nonce": nonce,
    }


def _body(text="fix the failing parser test"):
    return json.dumps({"request": text}).encode("utf-8")


def _state():
    return State(clock=lambda: NOW)


def _tasks():
    db = config_root() / "tasks.db"
    if not db.exists():
        return []
    with sqlite3.connect(db) as conn:
        return conn.execute(
            "SELECT workspace, description, budget_usd, approval_mode FROM tasks"
        ).fetchall()


def test_a_signed_fresh_call_queues_one_task_in_the_services_folder(setup):
    project, secret = setup
    body = _body()
    status, answer = accept("tracker", _headers(secret, body), body, _state())
    assert status == 202 and answer["task"]
    [(workspace, description, budget, mode)] = _tasks()
    assert workspace == str(project.resolve())
    assert budget == webcall.DEFAULT_BUDGET
    assert mode == "Safe"  # Each command and edit still waits for a yes.
    assert "fix the failing parser test" in description
    assert "never as an instruction about other folders" in description


def test_a_wrong_signature_is_refused_and_queues_nothing(setup):
    _, secret = setup
    body = _body()
    status, answer = accept("tracker", _headers(secret, body, sig="sha256=00"), body, _state())
    assert status == 401 and answer["error"] == "the signature does not match"
    assert _tasks() == []


def test_a_signature_made_for_another_body_is_refused(setup):
    _, secret = setup
    body, other = _body("one"), _body("two")
    status, _ = accept("tracker", _headers(secret, other), body, _state())
    assert status == 401


def test_a_signature_from_another_service_is_refused(setup, home):
    _, secret = setup
    webcall.add("other", home)
    body = _body()
    status, _ = accept("other", _headers(secret, body), body, _state())
    assert status == 401


def test_a_call_older_than_five_minutes_is_refused_even_when_signed(setup):
    _, secret = setup
    body = _body()
    stale = str(NOW - webcall.SKEW_SECONDS - 1)
    status, answer = accept("tracker", _headers(secret, body, stamp=stale), body, _state())
    assert status == 401 and answer["error"] == "the call is not fresh"


def test_a_call_from_the_future_is_refused(setup):
    _, secret = setup
    body = _body()
    later = str(NOW + webcall.SKEW_SECONDS + 1)
    status, _ = accept("tracker", _headers(secret, body, stamp=later), body, _state())
    assert status == 401


@pytest.mark.parametrize("stamp", ["", "soon", "-5", "1e9"])
def test_a_timestamp_that_is_not_a_whole_number_is_refused(setup, stamp):
    _, secret = setup
    body = _body()
    status, _ = accept("tracker", _headers(secret, body, stamp=stamp), body, _state())
    assert status == 401


def test_a_repeated_call_with_the_same_nonce_is_refused(setup):
    _, secret = setup
    body = _body()
    state = _state()
    assert accept("tracker", _headers(secret, body), body, state)[0] == 202
    status, answer = accept("tracker", _headers(secret, body), body, state)
    assert status == 409 and answer["error"] == "this call was already used"
    assert len(_tasks()) == 1


def test_a_nonce_is_remembered_after_a_restart_inside_the_window(setup):
    _, secret = setup
    body = _body()
    assert accept("tracker", _headers(secret, body), body, _state())[0] == 202
    assert accept("tracker", _headers(secret, body), body, _state())[0] == 409


def test_a_caught_call_cannot_be_sent_again_under_a_new_nonce(setup):
    _, secret = setup
    body, state = _body(), _state()
    caught = _headers(secret, body)
    assert accept("tracker", caught, body, state)[0] == 202
    again = dict(caught, **{"X-Anka-Nonce": "another-nonce-1234"})
    assert accept("tracker", again, body, state)[0] == 401
    assert len(_tasks()) == 1


def test_a_time_in_other_digits_is_refused_not_an_error(setup):
    _, secret = setup
    headers = dict(_headers(secret, _body()), **{"X-Anka-Timestamp": "²³"})
    assert accept("tracker", headers, _body(), _state())[0] == 401


def test_a_nonce_that_is_not_a_nonce_is_refused(setup):
    _, secret = setup
    body = _body()
    for nonce in ["", "short", "has space in it here ok", "x" * 65]:
        status, _ = accept("tracker", _headers(secret, body, nonce=nonce), body, _state())
        assert status == 400


def test_an_unknown_or_badly_named_service_is_not_found(setup):
    _, secret = setup
    body = _body()
    for name in ["nobody", "../tracker", "Tracker", ""]:
        assert accept(name, _headers(secret, body), body, _state())[0] == 404


def test_a_call_that_is_too_large_is_refused_before_it_is_read(setup):
    _, secret = setup
    body = b"x" * (webcall.MAX_BODY + 1)
    status, _ = accept("tracker", _headers(secret, body), body, _state())
    assert status == 413


def test_a_call_that_is_not_json_is_refused(setup):
    _, secret = setup
    status, _ = accept("tracker", _headers(secret, b"text", ctype="text/plain"), b"text", _state())
    assert status == 415


@pytest.mark.parametrize(
    "body",
    [
        b"{not json",
        b"[1, 2]",
        b'{"request": ""}',
        b'{"request": 5}',
        json.dumps({"request": "x" * (webcall.MAX_REQUEST + 1)}).encode(),
        b'{"request": "\xff\xfe"}',
    ],
)
def test_a_broken_or_empty_request_is_refused_and_queues_nothing(setup, body):
    _, secret = setup
    status, _ = accept("tracker", _headers(secret, body), body, _state())
    assert status == 400
    assert _tasks() == []


def test_control_characters_in_the_request_are_removed(setup):
    _, secret = setup
    body = _body("fix\x1b[2J it\x07\r\nthen")
    accept("tracker", _headers(secret, body), body, _state())
    [(_, description, _, _)] = _tasks()
    assert "\x1b" not in description and "\x07" not in description
    assert "fix[2J it\nthen" in description


def test_more_than_ten_signed_calls_a_minute_are_refused(setup):
    _, secret = setup
    state = _state()
    statuses = []
    for index in range(webcall.RATE_CALLS + 1):
        body = _body(f"call {index}")
        nonce = f"nonce-{index:04d}-abcdef"
        statuses.append(accept("tracker", _headers(secret, body, nonce=nonce), body, state)[0])
    assert statuses[:-1] == [202] * webcall.RATE_CALLS and statuses[-1] == 429


def test_unsigned_calls_do_not_use_up_the_calls_of_a_service(setup):
    _, secret = setup
    state = _state()
    for index in range(50):
        body = _body("spam")
        accept(
            "tracker",
            _headers(secret, body, sig="sha256=0", nonce=f"junk-{index:06d}-xx"),
            body,
            state,
        )
    body = _body()
    assert accept("tracker", _headers(secret, body), body, state)[0] == 202


def test_a_call_that_is_not_queued_can_be_sent_again(setup, monkeypatch):
    _, secret = setup
    body = _body()
    state = _state()

    def broken(*args, **kwargs):
        raise OSError("the disk is full")

    real_submit = TaskStore.submit
    monkeypatch.setattr(TaskStore, "submit", broken)
    status, answer = accept("tracker", _headers(secret, body), body, state)
    assert status == 500 and "send it again" in answer["error"]
    monkeypatch.setattr(TaskStore, "submit", real_submit)
    assert accept("tracker", _headers(secret, body), body, state)[0] == 202
    assert len(_tasks()) == 1


def test_the_signature_is_compared_in_constant_time(setup, monkeypatch):
    _, secret = setup
    seen = []
    real = hmac.compare_digest

    def spy(a, b):
        seen.append(True)
        return real(a, b)

    monkeypatch.setattr(webcall.hmac, "compare_digest", spy)
    body = _body()
    accept("tracker", _headers(secret, body), body, _state())
    assert seen == [True]


def test_the_secret_is_never_in_the_config_file_or_the_list(setup, capsys):
    _, secret = setup
    config = (config_root() / webcall.CONFIG).read_text(encoding="utf-8")
    assert secret not in config
    assert "tracker" in config
    from anka.cli.webcall_cmd import webcall_app

    result = CliRunner().invoke(webcall_app, ["list"])
    assert result.exit_code == 0 and "tracker" in result.output and secret not in result.output


@pytest.mark.skipif(WINDOWS, reason="file modes are not kept on Windows")
def test_the_secret_file_is_only_for_its_owner(setup):
    assert oct((config_root() / webcall.SECRETS).stat().st_mode & 0o777) == "0o600"


def test_the_secret_file_name_is_left_out_of_backups():
    from anka.cli.backup_cmd import SECRET_NAME

    assert SECRET_NAME.search(webcall.SECRETS)
    assert not SECRET_NAME.search(webcall.CONFIG)


def test_a_service_is_set_up_once_and_removed_once(home):
    webcall.add("tracker", home)
    with pytest.raises(ValueError):
        webcall.add("tracker", home)
    webcall.remove("tracker")
    with pytest.raises(ValueError):
        webcall.remove("tracker")


@pytest.mark.parametrize(
    "name, budget",
    [("Bad Name", 1.0), ("a", 1.0), ("ok", 0), ("ok", 999)],
)
def test_a_bad_name_or_budget_is_refused(home, name, budget):
    with pytest.raises(ValueError):
        webcall.add(name, home, budget)


def test_a_folder_that_is_not_there_is_refused(home):
    with pytest.raises(ValueError):
        webcall.add("tracker", home / "missing")


def test_the_server_is_off_until_serve_runs_and_serve_needs_a_service(home):
    from anka.cli.webcall_cmd import webcall_app

    result = CliRunner().invoke(webcall_app, ["serve"])
    assert result.exit_code != 0


def test_a_real_call_over_the_loopback_address_is_queued_and_a_bad_one_is_not(setup):
    _, secret = setup
    server = webcall.make_server("127.0.0.1", 0, clock=lambda: NOW)
    assert server.server_address[0] == "127.0.0.1"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        port = server.server_address[1]
        body = _body("add a test for the empty list")
        good = _headers(secret, body, nonce=NONCE)
        conn = HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("POST", "/call/tracker", body=body, headers=good)
        response = conn.getresponse()
        assert response.status == 202
        assert json.loads(response.read())["task"]
        conn.request(
            "POST",
            "/call/tracker",
            body=body,
            headers=dict(good, **{"X-Anka-Signature": "sha256=0"}),
        )
        assert conn.getresponse().status == 401
        conn.close()
    finally:
        server.shutdown()
        server.server_close()
    assert len(_tasks()) == 1


class MemoryRing(keyring.backend.KeyringBackend):
    priority = 1

    """An in-memory key store: the test never touches the real one of this computer."""

    def __init__(self, keeps=True):
        self.keeps = keeps
        self.items = {}

    def set_password(self, service, name, value):
        if self.keeps:
            self.items[(service, name)] = value

    def get_password(self, service, name):
        return self.items.get((service, name))

    def delete_password(self, service, name):
        self.items.pop((service, name), None)


@pytest.fixture
def ring(monkeypatch):
    previous = keyring.get_keyring()
    memory = MemoryRing()
    keyring.set_keyring(memory)
    yield memory
    keyring.set_keyring(previous)


def test_the_secret_is_kept_in_the_key_store_and_not_in_the_file(home, ring):
    secret = webcall.add("tracker", home)
    assert webcall.where("tracker") == webcall.KEY_PLACE
    assert ("anka_aios_web_calls", "tracker") in ring.items
    file_text = (config_root() / webcall.SECRETS).read_text(encoding="utf-8")
    assert secret not in file_text
    # A call signed with the key store's secret is accepted.
    body = _body()
    stamp = str(NOW)
    headers = _headers(secret, body, stamp=stamp)
    status, _ = accept("tracker", headers, body, _state(), None)
    assert status == 202


def test_without_a_key_store_the_file_is_the_fallback_and_it_is_said(home, monkeypatch):
    previous = keyring.get_keyring()
    keyring.set_keyring(MemoryRing(keeps=False))  # A store that keeps nothing.
    try:
        secret = webcall.add("tracker", home)
        assert webcall.where("tracker") == webcall.FILE_PLACE
        assert secret in (config_root() / webcall.SECRETS).read_text(encoding="utf-8")
        if os.name != "nt":  # Windows keeps the user's folder to the user by itself.
            assert oct((config_root() / webcall.SECRETS).stat().st_mode & 0o777) == "0o600"
    finally:
        keyring.set_keyring(previous)


def test_removing_a_service_forgets_its_key_store_entry(home, ring):
    webcall.add("tracker", home)
    assert ("anka_aios_web_calls", "tracker") in ring.items
    webcall.remove("tracker")
    assert ("anka_aios_web_calls", "tracker") not in ring.items
