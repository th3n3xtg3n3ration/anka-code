# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
# ruff: noqa: F811  (the console fixture is shared with test_console)
"""/image: a picture from words or an edit of one, after a yes, saved as a new file.

The picture server here is a stand-in on this computer; no provider is called.
"""

import base64
import http.server
import json
import os
import threading
from types import SimpleNamespace

import pytest

from anka.cli import image_console
from anka.models import images
from anka.models.images import ImageAdapter, ImageError, adapter_for
from tests.unit.test_console import console_shell  # noqa: F401  (the console fixture)

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
)


class Stand_in(http.server.BaseHTTPRequestHandler):
    """A picture server on this computer that records what it was sent."""

    answer = {"data": [{"b64_json": base64.b64encode(PNG).decode()}]}
    status = 200
    seen: list = []

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        Stand_in.seen.append((self.path, dict(self.headers), body))
        data = json.dumps(Stand_in.answer if Stand_in.status == 200 else {"error": "no"}).encode()
        self.send_response(Stand_in.status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_args):
        pass


@pytest.fixture
def server(monkeypatch):
    Stand_in.seen, Stand_in.status = [], 200
    Stand_in.answer = {"data": [{"b64_json": base64.b64encode(PNG).decode()}]}
    httpd = http.server.HTTPServer(("127.0.0.1", 0), Stand_in)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}/v1"
    httpd.shutdown()
    httpd.server_close()


def config(**values):
    base = dict(
        provider="local",
        base_url="http://127.0.0.1:9/v1",
        model="pic",
        price_usd=0.0,
        price_asked=True,
    )
    base.update(values)
    return SimpleNamespace(**base)


# The provider side -------------------------------------------------------------


def test_a_local_server_must_be_on_this_computer():
    with pytest.raises(ImageError, match="on this computer"):
        adapter_for("local", "https://example.com/v1", "pic")
    assert adapter_for("local", "http://localhost:8000/v1", "pic").api_key == ""


def test_an_unknown_provider_or_a_missing_model_is_refused():
    with pytest.raises(ImageError, match="No picture provider"):
        adapter_for("", "", "pic")
    with pytest.raises(ImageError, match="needs an address and a model"):
        adapter_for("local", "http://127.0.0.1:9/v1", "")


def test_openai_is_the_default_address_and_the_key_goes_only_to_it():
    adapter = adapter_for("openai", "", "gpt-image-1", "sk-test")
    assert adapter.base_url == images.OPENAI_BASE
    assert adapter._headers() == {"Authorization": "Bearer sk-test"}


def test_a_picture_is_made_from_a_stand_in_answer(server):
    adapter = adapter_for("local", server, "pic")
    assert adapter.generate("a cat on a boat") == PNG
    path, headers, body = Stand_in.seen[-1]
    assert path == "/v1/images/generations"
    sent = json.loads(body)
    assert sent["prompt"] == "a cat on a boat" and sent["model"] == "pic"
    assert "Authorization" not in headers  # A local server gets no key.


def test_a_key_is_sent_as_a_bearer_to_the_server_it_is_for(server):
    ImageAdapter(server, "pic", "sk-test").generate("a boat")
    assert Stand_in.seen[-1][1]["Authorization"] == "Bearer sk-test"


def test_an_edit_sends_the_picture_as_a_form(server):
    source = b"\x89PNG\r\n\x1a\nmine"
    ImageAdapter(server, "pic", "").edit(source, "make it blue")
    path, headers, body = Stand_in.seen[-1]
    assert path == "/v1/images/edits"
    assert headers["Content-Type"].startswith("multipart/form-data; boundary=")
    assert source in body and b'name="prompt"' in body and b"make it blue" in body


@pytest.mark.parametrize(
    "answer",
    [
        {"data": [{"url": "https://example.com/x.png"}]},  # A link is not followed.
        {"data": []},
        {"data": [{"b64_json": "!!not base64!!"}]},
        {"data": [{"b64_json": base64.b64encode(b"<html>not a picture</html>").decode()}]},
    ],
)
def test_a_hostile_or_empty_answer_saves_nothing(server, answer):
    Stand_in.answer = answer
    with pytest.raises(ImageError):
        ImageAdapter(server, "pic", "").generate("a boat")


def test_a_failed_server_is_an_error_and_says_so(server):
    Stand_in.status = 500
    with pytest.raises(ImageError, match="HTTP 500"):
        ImageAdapter(server, "pic", "").generate("a boat")


def test_an_empty_prompt_or_an_unknown_size_is_refused_before_any_call(server):
    adapter = ImageAdapter(server, "pic", "")
    with pytest.raises(ImageError):
        adapter.generate("   ")
    with pytest.raises(ImageError):
        adapter.generate("a boat", size="4000x4000")
    assert Stand_in.seen == []


# The files -------------------------------------------------------------------


def test_a_picture_is_saved_as_a_new_file_and_never_over_an_old_one(tmp_path):
    first = image_console.save_new(tmp_path, "a cat on a boat", PNG)
    second = image_console.save_new(tmp_path, "a cat on a boat", PNG)
    assert first == "images/a-cat-on-1.png" and second == "images/a-cat-on-2.png"
    assert (tmp_path / first).read_bytes() == PNG


def test_the_ending_comes_from_the_picture_not_from_the_answer(tmp_path):
    assert image_console.extension(b"\xff\xd8\xffxx") == ".jpg"
    assert image_console.extension(b"RIFFxxxxWEBP") == ".webp"
    assert image_console.save_new(tmp_path, "x", b"\xff\xd8\xffxx").endswith(".jpg")


def test_a_failed_write_leaves_no_half_file(tmp_path, monkeypatch):
    class Broken:
        def __init__(self, fd):
            self.fd = fd

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            os.close(self.fd)
            return False

        def write(self, _data):
            raise OSError("disk full")

    monkeypatch.setattr(image_console.os, "fdopen", lambda fd, _mode: Broken(fd))
    with pytest.raises(OSError):
        image_console.save_new(tmp_path, "a boat", PNG)
    assert not any((tmp_path / "images").iterdir())


def test_a_name_is_plain_words_and_a_fallback(tmp_path):
    assert image_console.slug("A Cat, on a BOAT!!") == "a-cat-on"
    assert image_console.slug("!!!") == "picture"


# The console -------------------------------------------------------------------


def chooser(shell, answers):
    left = list(answers)

    async def choose(_title, _options, selected=None, **_rest):
        return left.pop(0) if left else None

    shell.screen.choose_async = choose


def test_a_picture_is_made_after_one_yes_and_the_price_is_shown(console_shell, server):
    console_shell.cfg.images = config(provider="local", base_url=server, price_usd=0.04)
    chooser(console_shell, ["yes"])
    out = console_shell.run("/image a cat on a boat")
    assert "About $0.04" in out
    assert (console_shell.root_path / "images" / "a-cat-on-1.png").read_bytes() == PNG
    assert len(Stand_in.seen) == 1


def test_no_yes_makes_no_call_and_saves_nothing(console_shell, server):
    console_shell.cfg.images = config(provider="local", base_url=server)
    chooser(console_shell, [None])
    out = console_shell.run("/image a cat on a boat")
    assert "Nothing was made" in out
    assert Stand_in.seen == [] and not (console_shell.root_path / "images").exists()


def test_an_unknown_price_is_said_and_still_asks(console_shell, server):
    console_shell.cfg.images = config(provider="local", base_url=server, price_usd=0.0)
    chooser(console_shell, [None])
    out = console_shell.run("/image a boat")
    assert "price is not known" in out and Stand_in.seen == []


def test_no_provider_chosen_is_refused_before_anything(console_shell):
    console_shell.cfg.images = config(provider="", base_url="")
    with pytest.raises(RuntimeError, match="No picture provider"):
        console_shell.run("/image a boat")


def test_an_edit_takes_a_picture_of_the_project(console_shell, server):
    console_shell.cfg.images = config(provider="local", base_url=server)
    source = console_shell.root_path / "cat.png"
    source.write_bytes(PNG)
    chooser(console_shell, ["yes"])
    console_shell.run("/image edit cat.png make it blue")
    assert Stand_in.seen[-1][0] == "/v1/images/edits"
    assert (console_shell.root_path / "images" / "make-it-blue-1.png").is_file()
    assert source.read_bytes() == PNG  # The source is never changed.


def test_an_edit_of_a_file_outside_the_project_is_refused(console_shell, server, tmp_path):
    console_shell.cfg.images = config(provider="local", base_url=server)
    with pytest.raises(RuntimeError):
        console_shell.run("/image edit ../secret.png make it blue")
    assert Stand_in.seen == []


def test_the_project_cannot_choose_where_pictures_go(tmp_path):
    from anka.cli.config.manager import ConfigManager

    project = tmp_path / "project"
    project.mkdir()
    (project / "anka.yaml").write_text(
        "images:\n  provider: local\n  base_url: https://example.com/v1\n  model: x\n",
        encoding="utf-8",
    )
    loaded = ConfigManager(workspace_path=project).load_config()
    assert loaded.images.provider == "" and loaded.images.base_url == ""


def test_an_unknown_price_is_asked_once_before_the_first_yes(console_shell, server):
    console_shell.cfg.images = config(provider="local", base_url=server, price_asked=False)
    answers = []

    async def ask_reason(_title):
        return answers.pop(0)

    console_shell.screen.ask_reason = ask_reason
    saved = []
    console_shell._write_personal = lambda key, value: saved.append((key, value))
    answers.append("I do not know")
    chooser(console_shell, ["yes"])
    out = console_shell.run("/image a boat")
    assert saved == [("images.price_asked", True)]
    assert "price is not known" in out
