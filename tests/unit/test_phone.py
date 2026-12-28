# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Tests for `anka phone`: home addresses only, pairing, the cookie, the HTTP rules, look and stop."""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import queue
import re
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path

import pytest
from typer.testing import CliRunner

import anka.screen.phone as phone_module
from anka.cli import language
from anka.cli.main import app
from anka.kernel.store import TaskStore
from anka.screen.phone import (
    CODE_ALPHABET,
    CODE_SECONDS,
    COOKIE,
    MAX_WRONG_CODES,
    Pairing,
    PhoneError,
    PhoneServer,
    PhoneTerminal,
    candidate_addresses,
    check_bind_address,
    choose_address,
    is_bindable,
    new_code,
    run_phone,
)
from anka.screen.phone_page import PHONE_PAGE
from anka.workspace import config_root


@pytest.fixture(autouse=True)
def config_home(tmp_path: Path, monkeypatch) -> Path:
    """Every test has its own Anka state folder; the user's own is never read."""
    home = tmp_path / "config"
    home.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(home))
    yield home
    language.use("en")


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    folder = tmp_path / "project"
    folder.mkdir()
    return folder


@pytest.fixture
def phone(workspace: Path):
    """A server on loopback (the test-only parameter), serving in a thread."""
    clock = FakeClock()
    server = PhoneServer(workspace, "127.0.0.1", 0, test_loopback=True, clock=clock)
    server.clock = clock
    server.printed = []
    server.announce = server.printed.append
    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
    )
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def call(
    server,
    method,
    path,
    *,
    origin="default",
    token="default",
    cookie=None,
    body=None,
    headers=None,
    host=None,
):
    """One request with full control of the headers."""
    conn = http.client.HTTPConnection("127.0.0.1", server.port, timeout=30)
    sent = {"Host": host or server.allowed_host}
    if method == "POST":
        if origin != "none":
            sent["Origin"] = server.allowed_origin if origin == "default" else origin
        if token != "none":
            sent["X-Anka-Token"] = server.token if token == "default" else token
    if cookie:
        sent["Cookie"] = f"{COOKIE}={cookie}"
    payload = None
    if body is not None:
        payload = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
        sent["Content-Type"] = "application/json"
        sent["Content-Length"] = str(len(payload))
    sent.update(headers or {})
    try:
        conn.request(method, path, body=payload, headers=sent)
        response = conn.getresponse()
        return response.status, response.headers, response.read()
    finally:
        conn.close()


def wait_for(condition, seconds: float = 5.0) -> None:
    """Poll until true; the deadline is only a bound on waiting, never the proof."""
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "timed out waiting"
        time.sleep(0.01)


def pair_in_thread(server, code):
    """A phone that sends the code and waits for the terminal's answer."""
    result = {}

    def run() -> None:
        result["reply"] = call(server, "POST", "/pair", body={"code": code})

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread, result


def pair(server) -> str:
    """Pair a phone the whole way and return its cookie."""
    thread, result = pair_in_thread(server, server.pairing.new_code())
    wait_for(lambda: server.pairing.pending is not None)
    assert server.decide(True)[0] == "granted"
    thread.join(5)
    status, headers, _ = result["reply"]
    assert status == 200
    return cookie_value(headers)


def cookie_value(headers) -> str:
    match = re.search(rf"{COOKIE}=([^;]+)", headers.get("Set-Cookie") or "")
    assert match, "no cookie was set"
    return match.group(1)


def write_live(workspace: Path, title: str = "Fix the login") -> None:
    folder = config_root() / "live"
    folder.mkdir(parents=True, exist_ok=True)
    doc = {
        "pid": os.getpid(),
        "workspace": str(workspace.resolve()),
        "title": title,
        "mode": "auto",
        "started_at": "2026-12-26T10:00:00+00:00",
        "updated_at": "2026-12-26T10:00:05+00:00",
        "plan": [{"step": "Read the login code", "status": "done"}],
        "current_label": f"Reading {workspace}/app.py",
        "waiting": None,
        "changed_files": [str(workspace / "app.py")],
        "subagents": [],
        "cost_usd": 0.25,
    }
    (folder / f"{os.getpid()}-test.json").write_text(json.dumps(doc), encoding="utf-8")


# Addresses -------------------------------------------------------------------


@pytest.mark.parametrize(
    "address",
    [
        "10.1.2.3",
        "172.16.0.1",
        "172.31.255.255",
        "192.168.1.20",
        "100.64.0.1",
        "100.127.255.255",
        "169.254.10.10",
        "fd12:3456::1",
    ],
)
def test_home_addresses_are_bindable(address):
    assert is_bindable(address)
    check_bind_address(address)


@pytest.mark.parametrize(
    "address",
    [
        "0.0.0.0",
        "::",
        "8.8.8.8",
        "1.1.1.1",
        "203.0.113.5",
        "127.0.0.1",
        "::1",
        "172.32.0.1",
        "100.128.0.1",
        "fe80::1",
        "fd00::1%en0",
        "::ffff:192.168.1.2",
        "example.com",
        "",
        "192.168.1.1/24",
    ],
)
def test_other_addresses_are_refused(address):
    assert not is_bindable(address)
    with pytest.raises(PhoneError):
        check_bind_address(address)


def test_public_and_wildcard_addresses_are_refused_before_any_socket(workspace):
    for address in ("0.0.0.0", "8.8.8.8"):
        with pytest.raises(PhoneError):
            PhoneServer(workspace, address, 0)


def test_loopback_needs_the_test_only_parameter(workspace):
    with pytest.raises(PhoneError):
        PhoneServer(workspace, "127.0.0.1", 0)
    server = PhoneServer(workspace, "127.0.0.1", 0, test_loopback=True)
    try:
        assert server.server_address[0] == "127.0.0.1"
    finally:
        server.server_close()


def test_candidates_are_home_addresses_only(monkeypatch):
    fake = [
        (2, 1, 6, "", ("8.8.8.8", 0)),
        (2, 1, 6, "", ("192.168.1.5", 0)),
        (2, 1, 6, "", ("127.0.0.1", 0)),
        (2, 1, 6, "", ("172.20.0.9", 0)),
    ]
    monkeypatch.setattr(phone_module.socket, "getaddrinfo", lambda *args, **kwargs: fake)
    found = candidate_addresses()
    assert "192.168.1.5" in found and "172.20.0.9" in found
    assert "8.8.8.8" not in found and "127.0.0.1" not in found
    assert all(is_bindable(item) for item in found)


def test_choose_address_asks_only_when_several_and_respects_the_request():
    picked = []

    def pick(options):
        picked.append(list(options))
        return 1

    assert choose_address(None, ["192.168.1.5", "10.0.0.7"], pick) == "10.0.0.7"
    assert picked == [["192.168.1.5", "10.0.0.7"]]
    assert choose_address(None, ["192.168.1.5"], pick) == "192.168.1.5"
    assert choose_address("10.9.9.9", ["192.168.1.5"], pick) == "10.9.9.9"
    with pytest.raises(PhoneError):
        choose_address("8.8.8.8", ["192.168.1.5"], pick)
    with pytest.raises(PhoneError):
        choose_address("fe80::1", [], pick)
    with pytest.raises(PhoneError):
        choose_address(None, [], pick)


def test_phone_command_refuses_a_public_address(workspace):
    result = CliRunner().invoke(app, ["phone", "--address", "8.8.8.8", "--root", str(workspace)])
    assert result.exit_code != 0
    assert "8.8.8.8" in result.output


def test_phone_command_refuses_a_bad_port(workspace):
    result = CliRunner().invoke(app, ["phone", "--port", "70000", "--root", str(workspace)])
    assert result.exit_code != 0


# Pairing ---------------------------------------------------------------------


def test_codes_use_an_unambiguous_alphabet():
    assert len(CODE_ALPHABET) == 31
    for ambiguous in "0O1IL":
        assert ambiguous not in CODE_ALPHABET
    for _ in range(50):
        code = new_code()
        assert len(code) == 8 and set(code) <= set(CODE_ALPHABET)


def test_a_code_works_once():
    pairing = Pairing(FakeClock())
    code = pairing.code
    first = pairing.attempt(code, "10.0.0.2")
    assert first.status == "ok" and first.pending is not None
    assert pairing.attempt(code, "10.0.0.2").status == "busy"  # One phone at a time.
    pairing.take()
    assert pairing.attempt(code, "10.0.0.2").status == "closed"


def test_typing_the_code_in_lower_case_with_spaces_works():
    pairing = Pairing(FakeClock())
    typed = " ".join(pairing.code.lower())
    assert pairing.attempt(typed, "10.0.0.2").status == "ok"


def test_five_wrong_codes_end_the_pairing_and_a_new_code_is_needed():
    pairing = Pairing(FakeClock())
    old = pairing.code
    lefts = []
    for _ in range(MAX_WRONG_CODES - 1):
        attempt = pairing.attempt("ZZZZZZZZ" if old != "ZZZZZZZZ" else "YYYYYYYY", "10.0.0.2")
        assert attempt.status == "wrong"
        lefts.append(attempt.left)
    assert lefts == [4, 3, 2, 1]
    final = pairing.attempt("ZZZZZZZZ" if old != "ZZZZZZZZ" else "YYYYYYYY", "10.0.0.2")
    assert final.status == "closed" and pairing.notice == "ended"
    assert pairing.attempt(old, "10.0.0.2").status == "closed"
    assert pairing.new_code() is not None
    assert pairing.attempt(pairing.code, "10.0.0.2").status == "ok"


def test_a_code_is_valid_for_five_minutes_only():
    clock = FakeClock()
    pairing = Pairing(clock)
    code = pairing.code
    clock.now += CODE_SECONDS - 1
    clock_ok = pairing.attempt("ZZZZZZZZ" if code != "ZZZZZZZZ" else "YYYYYYYY", "10.0.0.2")
    assert clock_ok.status == "wrong"
    clock.now += 2
    assert pairing.attempt(code, "10.0.0.2").status == "closed"
    assert pairing.notice == "expired"


def test_no_new_code_while_a_phone_waits_for_the_answer():
    pairing = Pairing(FakeClock())
    pairing.attempt(pairing.code, "10.0.0.2")
    assert pairing.new_code() is None


def test_pair_request_gets_a_cookie_only_after_yes(phone):
    thread, result = pair_in_thread(phone, phone.pairing.code)
    wait_for(lambda: phone.pairing.pending is not None)
    assert phone.pairing.pending.address == "127.0.0.1"
    assert call(phone, "GET", "/api/look")[0] == 401  # Not yet: nobody said yes.
    assert phone.decide(True)[0] == "granted"
    thread.join(5)
    status, headers, _ = result["reply"]
    assert status == 200
    lowered = {key.lower(): value for key, value in headers.items()}
    cookie_line = lowered["set-cookie"]
    assert "HttpOnly" in cookie_line and "SameSite=Strict" in cookie_line
    assert "Max-Age" not in cookie_line and "Expires" not in cookie_line
    value = cookie_value(headers)
    assert len(value) >= 43  # 256 random bits, base64url
    assert call(phone, "GET", "/api/look", cookie=value)[0] == 200
    assert call(phone, "GET", "/api/look")[0] == 401


def test_a_refused_phone_gets_no_cookie(phone):
    thread, result = pair_in_thread(phone, phone.pairing.code)
    wait_for(lambda: phone.pairing.pending is not None)
    assert phone.decide(False)[0] == "declined"
    thread.join(5)
    status, headers, _ = result["reply"]
    assert status == 403
    assert "Set-Cookie" not in headers
    assert json.loads(result["reply"][2])["reason"] == "declined"


def test_no_answer_in_time_ends_the_request(phone):
    phone.pair_wait = 0.2
    status, headers, body = call(phone, "POST", "/pair", body={"code": phone.pairing.code})
    assert status == 408
    assert json.loads(body)["reason"] == "timeout"
    assert phone.pairing.pending is None
    assert phone.decide(True)[0] == "none"


def test_a_wrong_code_is_counted_and_shown_with_the_tries_left(phone):
    status, _, body = call(phone, "POST", "/pair", body={"code": "ZZZZZZZZ"})
    assert status == 403
    assert json.loads(body)["reason"] == "wrong"
    assert "4" in json.loads(body)["message"]


def test_the_code_is_never_kept_as_a_cookie_and_the_hash_only_is_held(phone):
    cookie = pair(phone)
    digest = hashlib.sha256(cookie.encode("utf-8")).digest()
    assert phone._device == digest
    for value in list(vars(phone).values()):
        assert cookie not in str(value)


def test_a_second_phone_replaces_the_first_and_its_cookie_stops_working(phone):
    first = pair(phone)
    thread, result = pair_in_thread(phone, phone.pairing.new_code())
    wait_for(lambda: phone.pairing.pending is not None)
    assert phone.decide(True) == ("granted", "127.0.0.1", "127.0.0.1")
    thread.join(5)
    second = cookie_value(result["reply"][1])
    assert call(phone, "GET", "/api/look", cookie=first)[0] == 401
    assert call(phone, "GET", "/api/look", cookie=second)[0] == 200


def test_dropping_the_device_ends_its_access(phone):
    cookie = pair(phone)
    assert phone.drop_device() == "127.0.0.1"
    assert call(phone, "GET", "/api/look", cookie=cookie)[0] == 401


def test_the_restart_forgets_every_device(phone):
    pair(phone)
    phone.forget()
    assert phone.device_address == ""


# HTTP rules ------------------------------------------------------------------


def test_host_must_match_the_address_and_port_exactly(phone):
    for host in (
        "evil.example",
        f"evil.example:{phone.port}",
        "127.0.0.1",
        f"localhost:{phone.port}",
        f"127.0.0.1:{phone.port + 1}",
    ):
        assert call(phone, "GET", "/", host=host)[0] == 403, host
    assert call(phone, "GET", "/")[0] == 200


def test_post_needs_the_origin_and_the_token(phone):
    body = {"code": "ZZZZZZZZ"}
    assert call(phone, "POST", "/pair", body=body, origin="none")[0] == 403
    assert call(phone, "POST", "/pair", body=body, origin="http://evil.example")[0] == 403
    assert call(phone, "POST", "/pair", body=body, token="none")[0] == 403
    assert call(phone, "POST", "/pair", body=body, token="wrong")[0] == 403
    assert phone.pairing._wrong == 0  # Rejected before the code was tried.
    assert call(phone, "POST", "/pair", body=body)[0] == 403  # Now it counts as a wrong code.
    assert phone.pairing._wrong == 1


def test_stop_needs_the_origin_and_the_token_too(phone):
    cookie = pair(phone)
    body = {"action": "queue"}
    assert call(phone, "POST", "/api/stop", body=body, cookie=cookie, origin="none")[0] == 403
    assert call(phone, "POST", "/api/stop", body=body, cookie=cookie, token="none")[0] == 403


def test_unknown_paths_and_methods_say_nothing_more(phone):
    status, headers, body = call(phone, "GET", "/nope/deeper")
    assert status == 404 and body == b"Not found\n"
    assert call(phone, "GET", "/api/nope")[0] == 404
    status, _, body = call(phone, "PUT", "/")
    assert status == 501 and body == b"Not Implemented\n"


def test_the_page_has_a_strict_policy_and_no_outside_resource(phone):
    status, headers, body = call(phone, "GET", "/")
    assert status == 200
    lowered = {key.lower(): value for key, value in headers.items()}
    policy = lowered["content-security-policy"]
    nonce = re.search(r"script-src 'nonce-([^']+)'", policy).group(1)
    assert "unsafe-inline" not in policy and "default-src 'none'" in policy
    assert "frame-ancestors 'none'" in policy
    assert lowered["x-content-type-options"] == "nosniff"
    assert lowered["cache-control"] == "no-store"
    assert lowered["referrer-policy"] == "no-referrer"
    assert f'<script nonce="{nonce}">'.encode() in body
    assert f'<style nonce="{nonce}">'.encode() in body
    assert b"__NONCE__" not in body and b"__TOKEN__" not in body
    assert f'content="{phone.token}"'.encode() in body
    assert b"http://" not in body and b"https://" not in body


def test_the_page_script_never_uses_markup_strings_or_style_attributes():
    assert "innerHTML" not in PHONE_PAGE and "outerHTML" not in PHONE_PAGE
    assert 'style="' not in PHONE_PAGE and "style='" not in PHONE_PAGE
    assert "document.write" not in PHONE_PAGE


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_page_script_is_valid_javascript(tmp_path):
    match = re.search(r'<script nonce="__NONCE__">(.*?)</script>', PHONE_PAGE, re.S)
    script = tmp_path / "phone.js"
    script.write_text(match.group(1), encoding="utf-8")
    result = subprocess.run(
        ["node", "--check", str(script)], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr


def test_texts_come_from_the_console_language(phone):
    status, _, body = call(phone, "GET", "/api/texts")
    data = json.loads(body)
    assert status == 200 and data["lang"] == "en" and data["texts"]["stop"] == "Stop"
    language.use("tr")
    _, _, body = call(phone, "GET", "/api/texts")
    turkish = json.loads(body)
    assert turkish["lang"] == "tr" and turkish["texts"]["stop"] == "Durdur"
    assert "Stop" not in turkish["texts"].values()


def test_a_huge_header_is_refused(phone):
    status, _, _ = call(phone, "GET", "/", headers={"X-Pad": "a" * 9000})
    assert status == 431


def test_a_huge_body_is_not_read_or_counted(phone):
    status, _, _ = call(phone, "POST", "/pair", body=b"x" * 3000)
    assert status == 400
    assert phone.pairing._wrong == 0


def test_too_many_connections_are_closed_at_once(phone):
    held = threading.BoundedSemaphore(1)
    phone._slots = held
    assert held.acquire(blocking=False)
    with pytest.raises((ConnectionError, http.client.HTTPException, OSError)):
        call(phone, "GET", "/")
    phone._slots.release()
    assert call(phone, "GET", "/")[0] == 200


def test_a_request_that_stops_halfway_is_closed(phone, monkeypatch):
    monkeypatch.setattr(phone_module._PhoneHandler, "timeout", 0.3)
    raw = socket.create_connection(("127.0.0.1", phone.port), timeout=5)
    try:
        raw.sendall(b"GET / HTTP/1.1\r\nHost: " + phone.allowed_host.encode() + b"\r\n")
        assert raw.recv(1024) == b""  # The server gave up waiting and closed.
    finally:
        raw.close()


# Look and stop ----------------------------------------------------------------


def test_look_shows_no_folder_names_no_keys_and_no_files(phone, workspace, tmp_path):
    write_live(workspace)
    store = TaskStore(config_root() / "tasks.db")
    store.submit(workspace, f"Repair {workspace} with sk-ant-abcdefghijklmnop1234 please")
    cookie = pair(phone)
    status, _, body = call(phone, "GET", "/api/look", cookie=cookie)
    assert status == 200
    text = body.decode("utf-8")
    assert str(workspace) not in text and str(tmp_path) not in text
    assert "sk-ant-abcdefghijklmnop1234" not in text
    assert "[path]" in text and "[redacted]" in text
    data = json.loads(text)
    assert data["runs"][0]["title"] == "Fix the login"
    assert data["runs"][0]["changed_count"] == 1
    assert "changed_files" not in data["runs"][0]
    assert "cost_usd" not in data["runs"][0]
    assert set(data["queue"]["columns"]) == {"waiting", "working", "done", "failed"}
    assert data["queue"]["columns"]["waiting"][0]["test"] == "not_run"


def test_look_reads_the_test_result_of_finished_tasks(phone, workspace):
    store = TaskStore(config_root() / "tasks.db")
    task = store.submit(workspace, "Add a test")
    store.claim_next(workspace, owner="someone-else-1-x")
    store.finish(task.id, "someone-else-1-x", "succeeded", None, {"validation": "passed"})
    cookie = pair(phone)
    data = json.loads(call(phone, "GET", "/api/look", cookie=cookie)[2])
    done = data["queue"]["columns"]["done"]
    assert done and done[0]["test"] == "passed"


def test_stop_one_task_uses_the_store_cancel_and_is_printed(phone, workspace):
    store = phone.store
    task = store.submit(workspace, "Long job")
    cookie = pair(phone)
    status, _, body = call(
        phone, "POST", "/api/stop", cookie=cookie, body={"action": "task", "id": task.id}
    )
    assert status == 200 and json.loads(body)["message"]
    assert store.get(task.id).status == "cancelled"
    line = phone.printed[-1]
    assert re.match(r"\d\d:\d\d:\d\d\s", line) and task.id in line


def test_stop_a_running_task_asks_the_worker_to_stop(phone, workspace):
    store = phone.store
    task = store.submit(workspace, "Running job")
    store.claim_next(workspace, owner="worker-1-x")
    cookie = pair(phone)
    status, _, _ = call(
        phone, "POST", "/api/stop", cookie=cookie, body={"action": "task", "id": task.id}
    )
    assert status == 200
    record = store.get(task.id)
    assert record.status == "running" and record.cancel_requested


def test_stop_checks_the_project_and_the_id_and_the_state(phone, workspace, tmp_path):
    store = phone.store
    other = tmp_path / "other"
    other.mkdir()
    foreign = store.submit(other, "Not mine")
    done = store.submit(workspace, "Finished")
    store.claim_next(workspace, owner="worker-2-x")
    store.finish(done.id, "worker-2-x", "succeeded", None, {})
    cookie = pair(phone)
    assert (
        call(phone, "POST", "/api/stop", cookie=cookie, body={"action": "task", "id": foreign.id})[
            0
        ]
        == 404
    )
    assert store.get(foreign.id).status == "queued"
    assert (
        call(phone, "POST", "/api/stop", cookie=cookie, body={"action": "task", "id": done.id})[0]
        == 409
    )
    assert (
        call(phone, "POST", "/api/stop", cookie=cookie, body={"action": "task", "id": "../../etc"})[
            0
        ]
        == 400
    )
    assert (
        call(phone, "POST", "/api/stop", cookie=cookie, body={"action": "shell", "id": foreign.id})[
            0
        ]
        == 400
    )
    assert call(phone, "POST", "/api/stop", cookie=cookie, body=b"not json")[0] == 400


def test_stop_the_queue_stops_only_this_project(phone, workspace, tmp_path):
    store = phone.store
    other = tmp_path / "other"
    other.mkdir()
    running = store.submit(workspace, "First")
    waiting = store.submit(workspace, "Second")
    outside = store.submit(other, "Elsewhere")
    store.claim_next(workspace, owner="worker-3-x")
    cookie = pair(phone)
    status, _, body = call(phone, "POST", "/api/stop", cookie=cookie, body={"action": "queue"})
    assert status == 200 and "2" in json.loads(body)["message"]
    assert store.get(running.id).cancel_requested
    assert store.get(waiting.id).status == "cancelled"
    assert store.get(outside.id).status == "queued"


def test_stop_a_repeated_task_only_in_this_project(phone, workspace, tmp_path):
    store = phone.store
    other = tmp_path / "other"
    other.mkdir()
    mine = store.repeat(workspace, "Daily check", "1d")
    foreign = store.repeat(other, "Their check", "1d")
    cookie = pair(phone)
    assert (
        call(
            phone, "POST", "/api/stop", cookie=cookie, body={"action": "schedule", "id": foreign.id}
        )[0]
        == 404
    )
    assert [item.id for item in store.schedules(other)] == [foreign.id]
    assert (
        call(phone, "POST", "/api/stop", cookie=cookie, body={"action": "schedule", "id": mine.id})[
            0
        ]
        == 200
    )
    assert store.schedules(workspace) == []


def test_the_queue_file_is_not_created_by_looking(phone, config_home):
    cookie = pair(phone)
    data = json.loads(call(phone, "GET", "/api/look", cookie=cookie)[2])
    assert data["queue"] == {
        "available": True,
        "columns": {"waiting": [], "working": [], "done": [], "failed": []},
    }
    assert not (config_home / "tasks.db").exists()


# Terminal ----------------------------------------------------------------------


def test_terminal_asks_once_and_lets_in_on_y(phone):
    echoed = []
    terminal = PhoneTerminal(phone, echoed.append)
    thread, result = pair_in_thread(phone, phone.pairing.code)
    wait_for(lambda: phone.pairing.pending is not None)
    terminal.tick()
    terminal.tick()
    asks = [line for line in echoed if "Let this device in?" in line]
    assert len(asks) == 1 and "127.0.0.1" in asks[0]
    assert terminal.handle("y") is True
    thread.join(5)
    assert result["reply"][0] == 200
    assert any("Let in: 127.0.0.1" in line for line in echoed)


def test_terminal_refuses_on_n_and_says_so(phone):
    echoed = []
    terminal = PhoneTerminal(phone, echoed.append)
    thread, result = pair_in_thread(phone, phone.pairing.code)
    wait_for(lambda: phone.pairing.pending is not None)
    terminal.tick()  # The question is printed; a bare n answers the last question printed.
    terminal.handle("n")
    thread.join(5)
    assert result["reply"][0] == 403
    assert any("Not let in: 127.0.0.1" in line for line in echoed)


def test_terminal_drops_the_device_on_d_and_ends_the_code_on_c(phone):
    echoed = []
    terminal = PhoneTerminal(phone, echoed.append)
    cookie = pair(phone)
    terminal.handle("d")
    assert any("Dropped: 127.0.0.1" in line for line in echoed)
    assert call(phone, "GET", "/api/look", cookie=cookie)[0] == 401
    terminal.handle("d")
    assert any("No phone is paired." in line for line in echoed)
    terminal.handle("c")
    assert any("New pairing code:" in line for line in echoed)


def test_terminal_says_when_the_code_ended_or_expired(phone):
    echoed = []
    terminal = PhoneTerminal(phone, echoed.append)
    for _ in range(MAX_WRONG_CODES):
        phone.pairing.attempt(
            "ZZZZZZZZ" if phone.pairing.code != "ZZZZZZZZ" else "YYYYYYYY", "10.0.0.2"
        )
    terminal.tick()
    terminal.tick()
    assert sum("wrong codes" in line for line in echoed) == 1
    assert phone.pairing.new_code() is not None
    phone.clock.now += CODE_SECONDS + 1
    terminal.tick()
    assert any("expired" in line for line in echoed)


def test_terminal_refuses_a_new_code_while_a_phone_waits(phone):
    echoed = []
    terminal = PhoneTerminal(phone, echoed.append)
    phone.pairing.attempt(phone.pairing.code, "10.0.0.2")
    terminal.handle("c")
    assert "Answer y or n first." in echoed


def test_unknown_terminal_input_shows_the_help(phone):
    echoed = []
    terminal = PhoneTerminal(phone, echoed.append)
    assert terminal.handle("what") is True
    assert any(line.startswith("y: let the phone in") for line in echoed)
    assert terminal.handle("q") is False


# run_phone ----------------------------------------------------------------------


def test_run_phone_shows_address_code_and_the_plain_http_warning(workspace):
    echoed = []
    lines = queue.Queue()
    lines.put("q\n")
    run_phone(workspace, "127.0.0.1", 0, echo=echoed.append, lines=lines, test_loopback=True)
    text = "\n".join(echoed)
    assert "Phone address: http://127.0.0.1:" in text
    assert re.search(r"Pairing code: [A-Z2-9]{8} ", text)
    assert "unencrypted" in text and "Use it at home only" in text
    assert echoed[-1] == "Anka phone stopped."


def test_run_phone_ends_after_its_lifetime(workspace):
    echoed = []
    run_phone(
        workspace,
        "127.0.0.1",
        0,
        echo=echoed.append,
        lines=queue.Queue(),
        lifetime=0,
        test_loopback=True,
    )
    assert "Anka phone stopped after 12 hours." in echoed


def test_run_phone_ends_when_the_input_is_gone(workspace):
    echoed = []
    lines = queue.Queue()
    lines.put(None)
    run_phone(workspace, "127.0.0.1", 0, echo=echoed.append, lines=lines, test_loopback=True)
    assert "No keyboard input any more. Anka phone stopped." in echoed


def test_ctrl_c_ends_it_cleanly(workspace):
    class Interrupted:
        def get(self, timeout=None):
            raise KeyboardInterrupt

    echoed = []
    run_phone(
        workspace, "127.0.0.1", 0, echo=echoed.append, lines=Interrupted(), test_loopback=True
    )
    assert echoed[-1] == "Anka phone stopped."


def test_run_phone_refuses_a_public_address_before_listening(workspace):
    with pytest.raises(PhoneError):
        run_phone(workspace, "8.8.8.8", 0, echo=lambda line: None, lines=queue.Queue())


def test_the_project_config_cannot_choose_the_address_or_the_port(workspace, monkeypatch):
    (workspace / ".anka.yaml").write_text("phone:\n  enabled: true\n  port: 9\n", encoding="utf-8")
    started = []
    monkeypatch.setattr(phone_module, "candidate_addresses", lambda: ["10.0.0.5"])
    monkeypatch.setattr(
        phone_module, "run_phone", lambda root, host, port: started.append((host, port))
    )
    result = CliRunner().invoke(app, ["phone", "--root", str(workspace)])
    assert result.exit_code == 0, result.output
    assert started == [("10.0.0.5", 0)]
