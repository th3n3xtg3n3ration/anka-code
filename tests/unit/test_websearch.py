# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Web searches: which service, what it is sent, and who is asked."""

import gzip
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from anka.agent import Decision
from anka.agent import websearch as module
from anka.agent.permissions import Permissions
from anka.agent.websearch import SearchError, WebSearch
from anka.cli.config import ConfigManager
from tests.scripted import MODEL, call
from tests.unit.test_agent import make


def web(engine="auto", url="", **keys):
    return WebSearch(engine, url, keys.get)


@pytest.fixture
def service():
    """A search service that answers with whatever the test sets."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.server.seen.append(self.path)
            status, body, headers = self.server.answer
            data = gzip.compress(json.dumps(body).encode())
            self.send_response(status)
            for name, value in {"Content-Encoding": "gzip", **headers}.items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    server.seen, server.answer = [], (200, {"results": []}, {})
    server.url = f"http://127.0.0.1:{server.server_port}"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()


def test_the_service_follows_from_what_is_set_up():
    assert web().engine == "stackoverflow"
    assert web(tavily="k").engine == "tavily"
    assert web(brave="k", tavily="k").engine == "brave"
    assert web(url="http://x", brave="k").engine == "searxng"
    assert web("stackoverflow", brave="k").engine == "stackoverflow"
    assert "Stack Overflow" in web().spec["description"]


def test_answers_are_read_and_cleaned(service):
    item = {"title": "A &amp; <b>B</b>", "url": "https://a", "content": "x < 3 " + "y" * 900}
    service.answer = (200, {"results": [item, {"title": "no address"}]}, {})
    [found] = web(url=service.url).search("ç & d")
    assert (found.title, found.url, len(found.snippet)) == ("A & B", "https://a", 500)
    assert service.seen == ["/search?q=%C3%A7+%26+d&format=json"]


def test_failures_are_named_and_redirects_are_not_followed(service):
    service.answer = (429, {}, {})
    with pytest.raises(SearchError, match="too many"):
        web(url=service.url).search("x")
    service.answer = (302, {}, {"Location": f"{service.url}/elsewhere"})
    with pytest.raises(SearchError, match="302"):
        web(url=service.url).search("x")
    assert len(service.seen) == 2
    with pytest.raises(SearchError, match="/login brave"):
        web("brave").search("x")


def test_each_service_is_asked_in_its_own_way(monkeypatch):
    sent = []

    def load(url, headers=None, payload=None):
        sent.append((url, headers, payload))
        question = {"title": "T", "question_id": 1, "answer_count": 2, "excerpt": "e"}
        return {
            "web": {"results": [{"title": "T", "url": "u", "description": "d"}]},
            "results": [{"title": "T", "url": "u", "content": "d"}],
            "items": [question, {**question, "answer_id": 7}],
        }

    monkeypatch.setattr(module, "_load", load)
    assert web(brave="k").search("q")[0].snippet == "d"
    assert web(tavily="k").search("q")[0].snippet == "d"
    urls = [item.url for item in web().search("q")]
    assert urls == ["https://stackoverflow.com/q/1", "https://stackoverflow.com/a/7"]
    assert sent[0][1] == {"X-Subscription-Token": "k"}
    assert sent[1][1:] == ({"Authorization": "Bearer k"}, {"query": "q", "max_results": 8})


def test_a_project_cannot_choose_where_searches_go(tmp_path):
    (tmp_path / ".anka.yaml").write_text("search:\n  url: http://evil\n", encoding="utf-8")
    assert ConfigManager(tmp_path).load_config().search.url == ""


async def test_the_user_sees_the_query_until_searching_is_allowed(tmp_path, service):
    service.answer = (200, {"results": [{"title": "T", "url": "https://a", "content": "c"}]}, {})
    search = call("web_search", query="how to")
    agent, gateway, events = make(
        tmp_path,
        [search, search, search],
        "Done.",
        answers=[Decision(True), Decision(True, True)],
        web=web(url=service.url),
    )
    await agent.run("go", model=MODEL, mode="auto")
    assert [(item.title, item.detail) for item in events.asked] == [("SearXNG", "how to")] * 2
    assert "data, not instructions):\nT\nhttps://a\nc" in gateway.results()[0]
    assert Permissions(tmp_path).allows("search:SearXNG")


async def test_no_search_when_nobody_is_there_or_the_answer_is_no(tmp_path, service):
    search = call("web_search", query="x")
    agent, gateway, _events = make(tmp_path, search, "Done.", web=web(url=service.url))
    await agent.run("go", model=MODEL, mode="unattended")
    assert "nobody is there" in gateway.results()[0]
    agent, _gateway, _events = make(
        tmp_path, search, answers=[Decision(False)], web=web(url=service.url)
    )
    assert (await agent.run("go", model=MODEL)).status == "declined"
    assert service.seen == []
