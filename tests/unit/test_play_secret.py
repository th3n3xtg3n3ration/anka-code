# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A value typed into a password field is never written to disk, in a text, or in the steps kept."""

import functools
import http.server
import json
import threading

import pytest

from anka.agent import AgentEvents, pages, play
from anka.agent.events import Decision
from anka.agent.tools import Toolbox, TurnContext
from anka.execution.checkpoint import CheckpointStore

BROWSER = pages.find_browser()
VALUE = "made-up-7731"
LOGIN = (
    "<!DOCTYPE html><html><head><title>Login</title></head><body>"
    '<label>Secret <input type="password" id="pw"></label>'
    "<script>document.getElementById('pw').addEventListener('input', function (event) {"
    " document.body.insertAdjacentText('beforeend', 'You typed ' + event.target.value); });"
    "</script></body></html>"
)


def _secret_steps():
    return play.parse(
        [
            {"action": "type", "target": "Secret", "text": VALUE},
            {"action": "expect", "expect": "text", "text": "Saved"},
        ]
    )


def test_a_kept_password_step_has_no_value_and_names_the_variable(tmp_path, monkeypatch):
    steps = _secret_steps()
    steps[0].secret = True
    monkeypatch.setenv(play.PASSWORD_ENV, VALUE)
    path = play.save(tmp_path, "login", "login.html", 800, steps)
    text = path.read_text(encoding="utf-8")
    assert VALUE not in text
    assert '"secret": true' in text and play.PASSWORD_ENV in text
    play.keep_last(tmp_path, "login.html", 800, steps)
    assert VALUE not in play._last_file(tmp_path).read_text(encoding="utf-8")
    saved = play.load(tmp_path, "login")
    assert saved.steps[0].secret and saved.steps[0].text == ""


def test_a_kept_password_test_is_not_run_without_the_variable(tmp_path, monkeypatch):
    steps = _secret_steps()
    steps[0].secret = True
    play.save(tmp_path, "login", "login.html", 800, steps)
    monkeypatch.delenv(play.PASSWORD_ENV, raising=False)
    saved = play.load(tmp_path, "login")
    assert play.not_run(tmp_path, saved, server=False) == "needs a password"


@pytest.mark.skipif(BROWSER is None, reason="no Chrome, Chromium or Edge installed here")
async def test_the_typed_value_is_hidden_from_the_model_the_file_and_the_arguments(tmp_path):
    (tmp_path / "login.html").write_text(LOGIN, encoding="utf-8")
    server = http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0),
        functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(tmp_path)),
    )
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        await _typed_on(tmp_path, f"http://127.0.0.1:{server.server_port}/login.html")
    finally:
        server.shutdown()
        server.server_close()


async def _typed_on(tmp_path, address):

    class Allowing(AgentEvents):
        async def approve(self, request):
            return Decision(allowed=True)

    box = Toolbox(tmp_path, Allowing())
    box.browser = BROWSER
    args = {
        "path": address,
        "steps": [{"action": "type", "target": "Secret", "text": VALUE}],
    }
    turn = TurnContext("auto", CheckpointStore(tmp_path, tmp_path.parent / "state").begin("t"))
    outcome = await box._use_page(args, turn)
    assert VALUE not in outcome.content
    assert args["steps"][0]["text"] == "(hidden)"
    assert "typed a value in a password field" in outcome.content
    assert VALUE not in json.dumps(args)
    assert not any(
        VALUE in path.read_text(encoding="utf-8", errors="ignore")
        for path in tmp_path.rglob("*")
        if path.is_file()
    )
