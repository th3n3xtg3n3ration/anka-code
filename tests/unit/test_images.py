# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Pictures: found in what the user wrote, sent to each provider, never kept."""

import base64
import json
import os
import subprocess
import sys

import pytest

from anka.agent import images as images_module
from anka.agent.images import MAX_IMAGE_BYTES, find_images, load_image
from anka.models.adapters.anthropic import AnthropicAdapter
from anka.models.adapters.chat_format import chat_messages
from anka.models.adapters.google import GoogleAdapter
from anka.models.adapters.http import ProviderError
from anka.protocols.messages import AnkaMessage, MessageRole
from tests.scripted import MODEL, call
from tests.unit.test_agent import make

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "a.png").write_bytes(PNG)
    return root


def names(text, root):
    return [image["name"] for image in find_images(text, root)[0]]


def test_pictures_are_found_however_they_are_written(project):
    (project / "Ekran Resmi 1.png").write_bytes(PNG)
    (project / "10.05.12\u202fPM.png").write_bytes(PNG)  # As macOS names screenshots.
    spaced = str(project / "Ekran Resmi 1.png")
    assert names("why does @a.png look like this?", project) == ["a.png"]
    assert names(f"see {project}/a.png, and @a.png.", project) == ["a.png"]
    if os.name != "nt":
        assert names(spaced.replace(" ", "\\ ") + " fix", project) == ["Ekran Resmi 1.png"]
    assert names(f"'{spaced}' fix", project) == ["Ekran Resmi 1.png"]
    assert names(f'@"{spaced}"', project) == ["Ekran Resmi 1.png"]
    assert names(f"{project}/10.05.12\u202fPM.png", project) == ["10.05.12\u202fPM.png"]


def test_other_text_attaches_nothing(project):
    for text in ("write a.png with matplotlib", "@missing.png", "me@a.png", "@a.pngx", "@a.py"):
        assert find_images(text, project) == ([], [])


def test_the_content_decides_about_the_format(project):
    (project / "b.png").write_bytes(b"\xff\xd8\xff" + b"0" * 20)
    assert load_image(project / "b.png")["media_type"] == "image/jpeg"
    (project / "c.png").write_text("secret", encoding="utf-8")
    found, problems = find_images("@c.png", project)
    assert not found and "is not a PNG" in problems[0]


def test_a_picture_that_stays_too_large_is_refused(project, monkeypatch):
    monkeypatch.setattr(images_module.shutil, "which", lambda _name: None)
    (project / "big.png").write_bytes(PNG + b"0" * MAX_IMAGE_BYTES)
    assert "larger" in find_images("@big.png", project)[1][0]


def test_every_provider_gets_its_own_form(project):
    image = load_image(project / "a.png")
    data = base64.b64encode(PNG).decode()
    message = AnkaMessage(MessageRole.USER, "look", {"images": [image]})
    result = AnkaMessage(MessageRole.TOOL, "r", {"tool_call_id": "1", "name": "x"})

    [sent] = chat_messages([message], None)
    assert sent["content"][1]["image_url"]["url"] == f"data:image/png;base64,{data}"
    [sent] = AnthropicAdapter._messages([message])
    assert [block["type"] for block in sent["content"]] == ["image", "text"]
    [sent] = AnthropicAdapter._messages([result, message])
    assert [block["type"] for block in sent["content"]] == ["tool_result", "image", "text"]
    [sent] = GoogleAdapter._contents([message])
    assert sent["parts"][1] == {"inlineData": {"mimeType": "image/png", "data": data}}


async def test_ollama_takes_pictures_beside_the_text(project, monkeypatch):
    from anka.models.adapters import local_ollama

    seen = {}

    async def post(_url, _headers, payload, **_options):
        seen.update(payload)
        return {"message": {"content": "ok"}}

    monkeypatch.setattr(local_ollama, "post_json", post)
    image = load_image(project / "a.png")
    adapter = local_ollama.OllamaAdapter("m")
    await adapter.complete([AnkaMessage(MessageRole.USER, "look", {"images": [image]})])
    assert seen["messages"][0]["content"] == "look"
    assert seen["messages"][0]["images"] == [image["data"]]


async def test_the_model_sees_it_and_the_stored_conversation_does_not(project):
    agent, gateway, events = make(project, call("list_files"), "Nice.", "Bye.")
    events.typed = ["and @a.png"]
    image = load_image(project / "a.png")
    await agent.run("look", model=MODEL, images=[image])
    with_images = [item for item in gateway.requests[-1].messages if item.metadata.get("images")]
    assert len(with_images) == 2
    session_id = agent.sessions.get_or_create_session().session_id
    agent.resume(session_id)
    assert not agent._has_images() and "no longer available" in agent.messages[0].content
    assert image["data"] not in json.dumps([item.metadata for item in agent.messages])


async def test_a_model_without_eyes_does_not_block_the_conversation(project):
    refusal = ProviderError("No endpoints found that support image input", status=404)
    agent, _gateway, _events = make(project, refusal, "Hello.")
    with pytest.raises(RuntimeError, match="could not use the image"):
        await agent.run("look", model=MODEL, images=[load_image(project / "a.png")])
    assert (await agent.run("hi", model=MODEL)).status == "done"


@pytest.mark.skipif(sys.platform != "darwin", reason="needs AppleScript")
def test_the_clipboard_script_is_valid(tmp_path):
    """Only compiled: running it would read the user's clipboard."""
    command = ["osacompile", "-o", str(tmp_path / "x.scpt"), "-e", images_module.READ_CLIPBOARD]
    result = subprocess.run(command, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
