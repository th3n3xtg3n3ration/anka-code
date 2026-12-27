# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""anka phone can be installed as an app: manifest, icon, offline notice; nothing else is cached."""

from __future__ import annotations

import http.client
import json
import re
import threading
from pathlib import Path

import pytest

from anka.screen import app_files
from anka.screen.phone import PhoneServer


@pytest.fixture
def server(tmp_path: Path):
    folder = tmp_path / "project"
    folder.mkdir()
    srv = PhoneServer(folder, "127.0.0.1", 0, test_loopback=True)
    thread = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    try:
        yield srv
    finally:
        srv.shutdown()
        srv.server_close()


def get(srv, path, host=None):
    conn = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=5)
    try:
        conn.request("GET", path, headers={"Host": host or srv.allowed_host})
        response = conn.getresponse()
        return response.status, dict(response.headers), response.read()
    finally:
        conn.close()


def test_the_manifest_makes_it_an_app(server):
    status, headers, body = get(server, "/manifest.webmanifest")
    assert status == 200 and "manifest" in headers["Content-Type"]
    data = json.loads(body)
    assert data["display"] == "standalone" and data["start_url"] == "/"
    assert data["icons"][0]["src"] == "/icon.svg"


def test_the_icon_is_a_plain_picture(server):
    status, headers, body = get(server, "/icon.svg")
    assert status == 200 and headers["Content-Type"] == "image/svg+xml"
    assert b"<script" not in body and b"href=" not in body


def test_the_page_links_the_manifest_and_registers_the_worker(server):
    status, headers, body = get(server, "/")
    page = body.decode("utf-8")
    assert status == 200
    assert '<link rel="manifest" href="/manifest.webmanifest">' in page
    assert 'navigator.serviceWorker.register("/sw.js"' in page
    policy = headers["Content-Security-Policy"]
    assert "manifest-src 'self'" in policy and "worker-src 'self'" in policy
    assert "default-src 'none'" in policy and "unsafe-inline" not in policy


def test_the_worker_caches_only_the_shell(server):
    status, headers, body = get(server, "/sw.js")
    assert status == 200 and "javascript" in headers["Content-Type"]
    listed = re.search(r"const SHELL = (\[.*?\]);", body.decode("utf-8")).group(1)
    assert json.loads(listed) == list(app_files.SHELL)
    assert all(not item.startswith("/api") and item != "/" for item in app_files.SHELL)


def test_the_offline_notice_says_nothing_was_kept(server):
    status, _headers, body = get(server, "/offline")
    assert status == 200 and b"Nothing from your conversations is kept" in body
    assert b"<script" not in body


def test_a_wrong_host_gets_no_app_file(server):
    status, _headers, _body = get(server, "/manifest.webmanifest", host="evil.example")
    assert status == 403


def test_the_api_still_needs_a_pairing(server):
    status, _headers, _body = get(server, "/api/look")
    assert status == 401
