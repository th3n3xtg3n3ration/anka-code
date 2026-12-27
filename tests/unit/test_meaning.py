# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Memories found by meaning: a local embedding model ranks them; word search never needs one."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from anka.agent.meaning import MIN_SCORE, cosine, ranked
from anka.models.adapters.http import ProviderError
from anka.models.adapters.local_ollama import embed_texts, local_embedding_model
from tests.unit.test_console import console_shell  # noqa: F401


def test_cosine_is_one_for_the_same_direction_and_zero_for_nothing():
    assert cosine([1.0, 2.0], [2.0, 4.0]) == pytest.approx(1.0)
    assert cosine([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)
    assert cosine([], []) == 0.0
    assert cosine([0.0, 0.0], [1.0, 1.0]) == 0.0
    assert cosine([1.0, 2.0], [1.0]) == 0.0  # Different sizes are never compared.


def test_ranked_puts_the_closest_first_and_drops_weak_matches():
    query = [1.0, 0.0]
    vectors = [[0.0, 1.0], [0.9, 0.1], [1.0, 0.0], [1.0, 0.0]]
    assert [index for index, _score in ranked(query, vectors)] == [2, 3, 1]
    assert ranked(query, [[0.0, 1.0]]) == []
    assert all(score >= MIN_SCORE for _index, score in ranked(query, vectors))


def test_ranked_takes_a_limit():
    vectors = [[1.0, 0.0]] * 9
    assert len(ranked([1.0, 0.0], vectors, limit=5)) == 5


class FakeOllama:
    """Answers the two calls Anka makes to a local Ollama, as its real server does."""

    def __init__(self, embed_reply, models):
        self.embed_reply = embed_reply
        self.models = models
        self.asked = []
        server = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                server.asked.append(("GET", self.path, None))
                self._send({"models": server.models})

            def do_POST(self):
                length = int(self.headers.get("Content-Length", 0))
                payload = json.loads(self.rfile.read(length) or b"{}")
                server.asked.append(("POST", self.path, payload))
                self._send(server.embed_reply(payload))

            def _send(self, body):
                raw = json.dumps(body).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *args):
                return

        self.httpd = HTTPServer(("127.0.0.1", 0), Handler)
        self.host = f"http://127.0.0.1:{self.httpd.server_port}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def stop(self):
        self.httpd.shutdown()


def test_the_real_client_asks_the_local_server_for_vectors():
    fake = FakeOllama(
        lambda payload: {"embeddings": [[1.0, 0.0] for _ in payload["input"]]},
        models=[],
    )
    try:
        vectors = embed_texts("nomic", ["a", "b"], host=fake.host)
    finally:
        fake.stop()
    assert vectors == [[1.0, 0.0], [1.0, 0.0]]
    assert fake.asked[-1][1] == "/api/embed"
    assert fake.asked[-1][2] == {"model": "nomic", "input": ["a", "b"]}


@pytest.mark.parametrize(
    "reply",
    [
        {"embeddings": [[1.0]]},  # One vector for two texts.
        {"embeddings": [[1.0], "text"]},  # Not a list of numbers.
        {"embeddings": [[]]},  # An empty vector.
        {"nothing": True},
    ],
)
def test_an_answer_that_does_not_fit_is_refused(reply):
    fake = FakeOllama(lambda payload: reply, models=[])
    try:
        with pytest.raises(ValueError):
            embed_texts("nomic", ["a", "b"], host=fake.host)
    finally:
        fake.stop()


def test_the_embedding_model_is_found_by_its_capability():
    fake = FakeOllama(
        lambda payload: {},
        models=[
            {"name": "chat:7b", "capabilities": ["completion", "tools"]},
            {"name": "nomic-embed", "capabilities": ["embedding"]},
        ],
    )
    try:
        assert local_embedding_model(host=fake.host) == "nomic-embed"
    finally:
        fake.stop()


def test_no_embedding_model_or_no_server_gives_none():
    fake = FakeOllama(lambda payload: {}, models=[{"name": "chat", "capabilities": ["completion"]}])
    try:
        assert local_embedding_model(host=fake.host) is None
    finally:
        fake.stop()
    assert local_embedding_model(host="http://127.0.0.1:9") is None


def test_a_server_that_is_down_gives_a_provider_error_for_embeddings():
    with pytest.raises((ProviderError, OSError)):
        embed_texts("nomic", ["a"], host="http://127.0.0.1:9", timeout=2)


def test_memory_find_by_words_works_without_a_model(console_shell, monkeypatch):  # noqa: F811
    # Never the real local server: the test says there is no model.
    from anka.cli import shell as shell_module

    monkeypatch.setattr(shell_module, "local_embedding_model", lambda: None)
    console_shell.run("/memory add I prefer tabs for indenting")
    text = console_shell.run("/memory find tabs")
    assert "I prefer tabs" in text
    assert "words only now" in text
    assert "No note has these words" in console_shell.run("/memory find zebra")


def test_memory_find_ranks_by_meaning_with_a_model(console_shell, monkeypatch):  # noqa: F811
    console_shell.run("/memory add I prefer tabs for indenting")
    console_shell.run("/memory add the deploy runs every Friday")
    from anka.cli import shell as shell_module

    monkeypatch.setattr(shell_module, "local_embedding_model", lambda: "stand-in")

    def vectors(model, texts):
        # Tabs and indentation point the same way; the deploy points elsewhere.
        same = ("tab", "indent", "whitespace style")
        return [[1.0, 0.0] if any(word in text for word in same) else [0.0, 1.0] for text in texts]

    monkeypatch.setattr(shell_module, "embed_texts", vectors)
    text = console_shell.run("/memory find whitespace style")
    assert "I prefer tabs" in text
    assert "100%" in text
    assert "deploy runs" not in text


def test_a_failed_meaning_search_says_so_and_keeps_the_word_results(console_shell, monkeypatch):  # noqa: F811
    console_shell.run("/memory add I prefer tabs")
    from anka.cli import shell as shell_module

    monkeypatch.setattr(shell_module, "local_embedding_model", lambda: "stand-in")

    def broken(model, texts):
        raise ValueError("The model gave a different number of vectors")

    monkeypatch.setattr(shell_module, "embed_texts", broken)
    text = console_shell.run("/memory find tabs")
    assert "I prefer tabs" in text and "Finding by meaning failed" in text
