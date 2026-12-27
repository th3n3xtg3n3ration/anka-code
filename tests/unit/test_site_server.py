# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Finding the server of a web project without a model, and Anka's own file server for a folder."""

import json
import socket
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from anka.agent import site_server


def _package(root: Path, scripts: dict, deps: dict = None, lock: str = "") -> None:
    body = {"name": "demo", "scripts": scripts, "devDependencies": deps or {}}
    (root / "package.json").write_text(json.dumps(body), encoding="utf-8")
    if lock:
        (root / lock).write_text("lock", encoding="utf-8")


def test_a_vite_project_runs_its_dev_script_on_a_port_of_its_own(tmp_path):
    _package(tmp_path, {"dev": "vite", "build": "vite build"}, {"vite": "^5"}, "pnpm-lock.yaml")
    plan = site_server.find(tmp_path)
    assert plan.kind == "vite"
    assert plan.command.startswith("pnpm run dev -- --port ")
    assert plan.port is not None and plan.command.endswith(str(plan.port))
    assert plan.script == "package.json"


def test_npm_is_the_package_manager_without_a_lock_file(tmp_path):
    _package(tmp_path, {"start": "node server.js"})
    plan = site_server.find(tmp_path)
    assert plan.kind == "npm"
    assert plan.command == "npm run start"
    assert plan.port is None  # Nothing says it takes a port: the printed address decides.


def test_a_project_with_only_a_build_script_is_not_started(tmp_path):
    _package(tmp_path, {"build": "tsc"})
    assert site_server.find(tmp_path) is None


def test_django_and_flask_and_fastapi_are_recognised(tmp_path):
    (tmp_path / "manage.py").write_text("# django", encoding="utf-8")
    plan = site_server.find(tmp_path)
    assert plan.kind == "django"
    assert plan.command.endswith(f"manage.py runserver 127.0.0.1:{plan.port}")

    flask = tmp_path / "flask"
    flask.mkdir()
    (flask / "app.py").write_text("from flask import Flask\n", encoding="utf-8")
    assert site_server.find(flask).kind == "flask"

    api = tmp_path / "api"
    api.mkdir()
    (api / "main.py").write_text("from fastapi import FastAPI\n", encoding="utf-8")
    assert site_server.find(api).kind == "fastapi"


def test_a_folder_of_pages_is_served_by_anka_itself(tmp_path):
    (tmp_path / "index.html").write_text("<h1>hi</h1>", encoding="utf-8")
    plan = site_server.find(tmp_path)
    assert plan.kind == "static" and plan.command == "" and plan.port is None


def test_an_empty_folder_has_no_server(tmp_path):
    assert site_server.find(tmp_path) is None


def test_a_broken_package_file_is_not_a_server(tmp_path):
    (tmp_path / "package.json").write_text("{not json", encoding="utf-8")
    assert site_server.find(tmp_path) is None


def test_the_digest_changes_when_the_script_changes(tmp_path):
    _package(tmp_path, {"dev": "vite"}, {"vite": "^5"})
    first = site_server.find(tmp_path).digest(tmp_path)
    _package(tmp_path, {"dev": "vite --host 0.0.0.0"}, {"vite": "^5"})
    assert site_server.find(tmp_path).digest(tmp_path) != first


@pytest.mark.parametrize(
    "printed, expected",
    [
        ("  ➜  Local:   http://localhost:5173/", "http://localhost:5173"),
        ("ready on http://127.0.0.1:3000", "http://127.0.0.1:3000"),
        ("serving at http://0.0.0.0:8000", "http://127.0.0.1:8000"),
        ("docs at https://example.com/page", None),
        ("nothing printed", None),
    ],
)
def test_the_address_a_server_prints_is_found_and_only_on_this_computer(printed, expected):
    assert site_server.address_in(printed) == expected


def test_a_free_port_is_the_preferred_one_when_nothing_has_it():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        taken = probe.getsockname()[1]
        assert site_server.free_port(taken) != taken  # Taken by another program: another port.
    free = site_server.free_port(0)
    assert 0 < free < 65536


def test_nothing_answers_on_a_port_that_is_closed():
    port = site_server.free_port(0)
    assert site_server.answers(f"http://127.0.0.1:{port}", seconds=0.5) is False


def test_an_address_of_another_computer_is_never_asked():
    assert site_server.answers("http://example.com/", seconds=0.5) is False


def _get(url: str, method: str = "GET") -> int:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    request = urllib.request.Request(url, method=method)
    try:
        with opener.open(request, timeout=5) as reply:
            return reply.status
    except urllib.error.HTTPError as exc:
        return exc.code


def test_anka_file_server_shows_the_folder_and_nothing_hidden(tmp_path):
    (tmp_path / "index.html").write_text("<h1>home</h1>", encoding="utf-8")
    (tmp_path / ".env").write_text("SECRET=1", encoding="utf-8")
    server = site_server.StaticServer(1, tmp_path, site_server.free_port(0))
    try:
        assert server.running
        assert _get(server.url + "/") == 200
        assert _get(server.url + "/.env") == 404
        assert _get(server.url + "/index.html") == 200
        assert _get(server.url + "/", method="POST") == 501  # Only reading.
    finally:
        server.kill()
    assert server.running is False
    assert site_server.answers(server.url, seconds=0.5) is False


def test_a_link_out_of_the_folder_and_an_encoded_dot_are_refused(tmp_path):
    folder = tmp_path / "site"
    folder.mkdir()
    (folder / "index.html").write_text("home", encoding="utf-8")
    (folder / ".env").write_text("SECRET=1", encoding="utf-8")
    (tmp_path / "outside.txt").write_text("outside", encoding="utf-8")
    server = site_server.StaticServer(1, folder, site_server.free_port(0))
    try:
        assert _get(server.url + "/%2eenv") == 404  # Decoded first, then looked at.
        assert _get(server.url + "/%2E%2E/outside.txt") == 404
        assert server.file_for("/..\\outside.txt") is None
        assert server.file_for("/index.html:stream") is None
        if hasattr(Path, "symlink_to"):
            try:
                (folder / "link.txt").symlink_to(tmp_path / "outside.txt")
            except OSError:
                pass  # Creating links may need a right some systems do not give.
            else:
                assert _get(server.url + "/link.txt") == 404
        assert _get(server.url + "/index.html") == 200
    finally:
        server.kill()


def test_a_host_of_another_name_is_refused(tmp_path):
    (tmp_path / "index.html").write_text("home", encoding="utf-8")
    server = site_server.StaticServer(1, tmp_path, site_server.free_port(0))
    try:
        request = urllib.request.Request(
            server.url + "/", headers={"Host": "evil.example:%d" % server.port}
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with pytest.raises(urllib.error.HTTPError) as caught:
            opener.open(request, timeout=5)
        assert caught.value.code == 403
    finally:
        server.kill()
