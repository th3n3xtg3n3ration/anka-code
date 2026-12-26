# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Streaming transports against a real local HTTP server, and what the user sees."""

import asyncio
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import StringIO
from types import SimpleNamespace

import pytest
from rich.console import Console

from anka.cli.credentials import Credentials
from anka.cli.ui.agent_view import AgentView
from anka.cli.ui.style import split_complete_blocks
from anka.gateway import AIGateway, GatewayRequest, router
from anka.models.adapters import anthropic as anthropic_module
from anka.models.adapters.anthropic import AnthropicAdapter
from anka.models.adapters.http import ProviderError, stream_chat_completion
from anka.models.adapters.local_ollama import OllamaAdapter
from anka.protocols.messages import AnkaMessage, MessageRole


@pytest.fixture
def server():
    """Serve scripted lines; a float pauses the stream."""

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            httpd.requests.append(json.loads(body))
            self.send_response(200)
            self.end_headers()
            try:
                for line in httpd.lines:
                    if isinstance(line, float):
                        time.sleep(line)
                        continue
                    self.wfile.write(line.encode() + b"\n")
                    self.wfile.flush()
            except OSError:
                httpd.disconnected.set()

        def log_message(self, *_args):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    httpd.daemon_threads = True
    httpd.lines, httpd.requests = [], []
    httpd.disconnected = threading.Event()
    httpd.url = f"http://127.0.0.1:{httpd.server_port}"
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd
    httpd.shutdown()
    httpd.server_close()


def sse(document):
    return f"data: {json.dumps(document)}\n"


def collect(events):
    return lambda kind, fragment: events.append((kind, fragment))


async def test_openai_compatible_stream(server):
    server.lines = [
        ": OPENROUTER PROCESSING",
        sse({"model": "real/model", "choices": [{"delta": {"reasoning": "hmm"}}]}),
        sse({"choices": [{"delta": {"content": "Mer"}}]}),
        sse({"choices": [{"delta": {"content": "haba"}, "finish_reason": "stop"}]}),
        sse({"choices": [], "usage": {"prompt_tokens": 3, "completion_tokens": 2}}),
        "data: [DONE]\n",
    ]
    events = []
    result = await stream_chat_completion(server.url, {}, {"model": "x"}, collect(events))
    assert events == [("reasoning", "hmm"), ("text", "Mer"), ("text", "haba")]
    assert result["choices"][0]["message"]["content"] == "Merhaba"
    assert result["usage"]["completion_tokens"] == 2
    assert result["model"] == "real/model"
    assert server.requests[0]["stream"] is True


@pytest.mark.parametrize(
    ("lines", "message"),
    [
        ([sse({"error": {"message": "overloaded"}})], "overloaded"),
        ([sse({"choices": [{"delta": {"content": "half"}}]})], "before the reply was complete"),
        (["data: {broken"], "malformed"),
    ],
)
async def test_broken_streams_are_errors_not_short_answers(server, lines, message):
    server.lines = lines
    with pytest.raises(ProviderError, match=message):
        await stream_chat_completion(server.url, {}, {}, collect([]))


async def test_ollama_and_anthropic_streams(server, monkeypatch):
    message = [AnkaMessage(role=MessageRole.USER, content="hi")]
    events = []
    server.lines = [
        json.dumps({"message": {"content": "a"}, "done": False}),
        json.dumps(
            {"message": {"content": "b"}, "done": True, "eval_count": 2, "done_reason": "stop"}
        ),
    ]
    ollama = OllamaAdapter("gemma3:4b", host=server.url)
    ollama.on_stream = collect(events)
    reply = await ollama.complete(message)
    assert (reply.content, reply.tokens_output) == ("ab", 2)

    server.lines = [
        "event: message_start",
        sse({"type": "message_start", "message": {"usage": {"input_tokens": 7}}}),
        sse({"type": "content_block_delta", "delta": {"type": "text_delta", "text": "yes"}}),
        sse(
            {
                "type": "message_delta",
                "delta": {"stop_reason": "end_turn"},
                "usage": {"output_tokens": 4},
            }
        ),
    ]
    monkeypatch.setattr(anthropic_module, "API_URL", server.url)
    claude = AnthropicAdapter(api_key="test-key")
    claude.on_stream = collect(events)
    reply = await claude.complete(message)
    assert (reply.content, reply.tokens_input, reply.tokens_output) == ("yes", 7, 4)
    assert reply.finish_reason == "end_turn"
    assert events == [("text", "a"), ("text", "b"), ("text", "yes")]


class LocalCredentials:
    def __init__(self, host):
        self.credentials = Credentials(ollama_host=host)

    def load_credentials(self):
        return self.credentials


async def test_quiet_model_is_given_up_and_cancelling_closes_the_connection(server, monkeypatch):
    monkeypatch.setattr(router, "list_local_models", lambda _host: ["gemma3:4b"])
    monkeypatch.setattr(router, "STALL_SECONDS", 0.6)
    gateway = AIGateway(credential_manager=LocalCredentials(server.url))
    chunk = json.dumps({"message": {"content": "x"}, "done": False})
    events = []

    def request():
        return GatewayRequest(
            prompt="p", model_name="gemma3:4b", max_attempts=1, on_stream=collect(events)
        )

    server.lines = [chunk, 5.0]
    started = time.monotonic()
    with pytest.raises(RuntimeError, match="no output"):
        await gateway.execute_request(request())
    assert time.monotonic() - started < 3
    assert events == [("start", "gemma3:4b"), ("text", "x")]

    monkeypatch.setattr(router, "STALL_SECONDS", 30.0)
    server.lines = [chunk, 0.02] * 500
    task = asyncio.ensure_future(gateway.execute_request(request()))
    await asyncio.sleep(0.4)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert await asyncio.to_thread(server.disconnected.wait, 3)


def test_blocks_are_final_only_after_a_blank_line_outside_code():
    assert split_complete_blocks("one\n\ntwo") == 5
    assert split_complete_blocks("```\na\n\nb\n") == 0
    assert split_complete_blocks("```\na\n\nb\n```\n\nend") == 14


def final_screen(output):
    """Replay the few cursor controls the live region uses."""
    lines, row = [""], 0
    for token in re.findall(r"\x1b\[[0-9;?]*[A-Za-z]|\r|\n|[^\x1b\r\n]+", output):
        if token == "\n":
            row += 1
            if row == len(lines):
                lines.append("")
        elif token.endswith("A") and token.startswith("\x1b"):
            row -= int(token[2:-1] or 1)
        elif token.endswith("K") and token.startswith("\x1b"):
            lines[row] = ""
        elif token[0] not in "\x1b\r":
            lines[row] += token
    return [line.strip() for line in lines if line.strip()]


async def test_answer_is_printed_once_and_tool_calls_stay_hidden():
    console = Console(file=StringIO(), color_system=None, width=80)
    view = AgentView(console, SimpleNamespace(waiting=[]))
    view.stream("start", "m")
    for fragment in ("TO", 'OL {"name": "read_file"}\n\nmore'):
        view.stream("text", fragment)
        assert view.text == ""
    view.stream("start", "m")
    view.stream("text", "<think>secret plan\n\n")
    assert view.text == ""
    for fragment in (
        "</think>First para",
        "graph.\n\nSecond",
        " one.\n\n```py\nx = 1\n\n",
        "y = 2\n```\n",
    ):
        view.stream("text", fragment)
    assert "Second" in console.file.getvalue()  # Finished paragraphs do not wait.
    view.message("First paragraph.\n\nSecond one.\n\n```py\nx = 1\n\ny = 2\n```")
    lines = [line.strip() for line in console.file.getvalue().splitlines() if line.strip()]
    assert lines == ["● First paragraph.", "Second one.", "x = 1", "y = 2"]
