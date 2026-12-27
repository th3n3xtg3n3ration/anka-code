# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Sharing a conversation: keys hidden, a preview first, a link taken down again, no lost record."""

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from anka.conversation import share
from anka.conversation.session import ConversationSession, ConversationTurn

FAKE_KEY = "sk-test-0123456789abcdef"


def _session(answer: str = "hello") -> ConversationSession:
    session = ConversationSession(session_id="session-share01")
    session.add_turn(
        ConversationTurn(turn_id="1", user_prompt="a request", assistant_response=answer)
    )
    return session


@pytest.fixture(autouse=True)
def _empty_store(monkeypatch):
    """No test reads the key store of the computer it runs on."""
    monkeypatch.setattr(share.vault, "names", lambda: [])


@pytest.fixture
def storage(tmp_path):
    folder = tmp_path / "sessions"
    folder.mkdir()
    return folder


class _Server:
    """A stand-in server on this computer: PUT stores, DELETE removes, GET reads."""

    def __init__(self, fail: bool = False):
        self.files = {}
        self.fail = fail
        files, fail_flag = self.files, fail

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):  # Keep the test output quiet.
                pass

            def do_PUT(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                if fail_flag:
                    self.send_response(500)
                    self.end_headers()
                    return
                files[self.path] = body
                self.send_response(201)
                self.end_headers()

            def do_DELETE(self):
                if self.path not in files:
                    self.send_response(404)
                else:
                    del files[self.path]
                    self.send_response(204)
                self.end_headers()

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture
def server():
    made = _Server()
    yield made
    made.close()


def test_keys_are_hidden_in_the_text_that_goes_out(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    item = share.draft(_session(f"the key is {FAKE_KEY}"), "proj", "gist", "")
    assert FAKE_KEY not in item.text
    assert item.masked >= 1
    assert any("hidden" in line for line in share.preview(item))


def test_preview_says_where_it_goes_and_that_the_link_is_open_to_readers(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    item = share.draft(_session(), "proj", "gist", "")
    head = share.preview(item)[0]
    assert "gist" in head and "anyone with the link" in head
    assert "No secret was found" in share.preview(item)[1]


def test_nothing_to_share_and_bad_target_are_refused():
    with pytest.raises(share.ShareError):
        share.draft(ConversationSession(session_id="session-x"), "proj", "gist", "")
    with pytest.raises(share.ShareError):
        share.draft(_session(), "proj", "ftp", "")


@pytest.mark.parametrize(
    "address",
    ["https://paste.example.com/x", "http://localhost:8080", "http://127.0.0.1:9"],
)
def test_server_addresses_that_are_allowed(address):
    assert share.server_address(address) == address


@pytest.mark.parametrize(
    "address", ["http://paste.example.com", "file:///etc", "javascript:alert(1)", "ftp://x", ""]
)
def test_other_server_addresses_are_refused(address):
    with pytest.raises(share.ShareError):
        share.server_address(address)


def test_server_round_trip_and_take_down(storage, server):
    item = share.draft(_session("visible answer"), "proj", "server", server.base)
    url = share.publish(item, storage, "session-share01", server.base)
    assert url.startswith(server.base + "/") and url.endswith(".md")
    assert server.files[url[len(server.base) :]].decode("utf-8") == item.text
    assert share.shared(storage, "session-share01")["url"] == url
    assert share.unshare(storage, "session-share01") == url
    assert server.files == {}
    assert share.shared(storage, "session-share01") is None


def test_failed_upload_keeps_no_record(storage):
    failing = _Server(fail=True)
    try:
        item = share.draft(_session(), "proj", "server", failing.base)
        with pytest.raises(share.ShareError):
            share.publish(item, storage, "session-share01", failing.base)
        assert share.shared(storage, "session-share01") is None
    finally:
        failing.close()


def test_failed_take_down_keeps_the_record(storage, server, monkeypatch):
    item = share.draft(_session(), "proj", "server", server.base)
    url = share.publish(item, storage, "session-share01", server.base)

    def down(*_args):
        raise share.ShareError("network is down")

    monkeypatch.setattr(share, "_http", down)
    with pytest.raises(share.ShareError):
        share.unshare(storage, "session-share01")
    # The link is still known, so that taking it down can be tried again.
    assert share.shared(storage, "session-share01")["url"] == url


def test_unshare_without_a_share_says_so(storage):
    with pytest.raises(share.ShareError):
        share.unshare(storage, "session-share01")


def test_server_refuses_a_link_to_another_host_at_publish(storage):
    item = share.draft(_session(), "proj", "server", "http://127.0.0.1:9")
    with pytest.raises(share.ShareError):
        share.publish(item, storage, "session-share01", "http://paste.example.com")
    assert share.shared(storage, "session-share01") is None


@pytest.mark.skipif(sys.platform == "win32", reason="the stand-in gh is a shell script")
def test_a_gist_is_never_public_and_is_deleted_by_id_without_a_question(
    storage, tmp_path, monkeypatch
):
    log = tmp_path / "gh.log"
    fake = tmp_path / "gh"
    fake.write_text(
        "#!/bin/sh\n"
        f'printf \'%s\\n\' "$*" >> "{log}"\n'
        'if [ "$2" = "create" ]; then cat > /dev/null; echo https://gist.github.com/anka/0123456789abcdef; fi\n',
        encoding="utf-8",
    )
    fake.chmod(0o755)
    monkeypatch.setattr(share.shutil, "which", lambda name: str(fake) if name == "gh" else None)
    item = share.draft(_session(), "proj", "gist", "")
    url = share.publish(item, storage, "session-share01", "")
    assert url == "https://gist.github.com/anka/0123456789abcdef"
    calls = log.read_text(encoding="utf-8").splitlines()
    # A gist is secret unless --public is given, and gh knows no --secret.
    assert calls[0].startswith("gist create --desc")
    assert "--public" not in calls[0] and "--secret" not in calls[0]
    assert share.shared(storage, "session-share01")["id"] == "0123456789abcdef"
    share.unshare(storage, "session-share01")
    calls = log.read_text(encoding="utf-8").splitlines()
    assert calls[-1] == "gist delete --yes 0123456789abcdef"
    assert share.shared(storage, "session-share01") is None


def test_missing_gh_is_a_clear_refusal(storage, monkeypatch):
    monkeypatch.setattr(share.shutil, "which", lambda name: None)
    item = share.draft(_session(), "proj", "gist", "")
    with pytest.raises(share.ShareError, match="gh"):
        share.publish(item, storage, "session-share01", "")
    assert share.shared(storage, "session-share01") is None


def test_record_is_written_atomically_as_json(storage, server):
    item = share.draft(_session(), "proj", "server", server.base)
    share.publish(item, storage, "session-share01", server.base)
    record = json.loads((storage / "session-share01.shared.json").read_text(encoding="utf-8"))
    assert set(record) == {"target", "id", "url", "server"}
    assert not list(Path(storage).glob(".*anka-*"))


def test_a_saved_secret_is_hidden_and_an_unreadable_store_shares_nothing(monkeypatch):
    monkeypatch.setattr(share.vault, "names", lambda: ["DB"])
    monkeypatch.setattr(share.vault, "values", lambda _names: {"DB": "correct horse battery"})
    item = share.draft(_session("the password is correct horse battery"), "proj", "gist", "")
    assert "correct horse" not in item.text and item.masked == 1

    def broken(_names):
        raise share.vault.VaultError("locked")

    monkeypatch.setattr(share.vault, "values", broken)
    with pytest.raises(share.ShareError, match="nothing is shared"):
        share.draft(_session(), "proj", "gist", "")


def test_without_a_key_store_the_preview_says_so(monkeypatch):
    def none():
        raise share.vault.NoStore("none here")

    monkeypatch.setattr(share.vault, "names", none)
    lines = share.preview(share.draft(_session(), "proj", "gist", ""))
    assert any("no key store" in line for line in lines)
