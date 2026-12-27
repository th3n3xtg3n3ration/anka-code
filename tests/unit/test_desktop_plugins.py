# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Plugin pages, panels and commands in the desktop window: drawn by Anka, opened or filled only."""

import json
import sys
import types
from pathlib import Path

import pytest

from anka.agent import mcp_views
from anka.cli import language
from anka.cli import plugins as install
from anka.desktop import api as api_module
from anka.desktop.api import Api
from tests.unit.test_plugins import make_repo

VIEWS = {
    "pages": [{"name": "counter", "title": "Counter", "file": "pages/counter.html"}],
    "panels": [
        {"name": "status", "title": "Status", "rows": [{"label": "Tests", "text": "make test"}]}
    ],
    "commands": [{"name": "todo", "title": "Add a todo", "prompt": "Add a todo: {text}"}],
}
PAGE = "<p>counter page</p>"


@pytest.fixture(autouse=True)
def config(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    language.load()


@pytest.fixture
def created(monkeypatch):
    made = []

    class Events(list):
        def __iadd__(self, handler):
            self.append(handler)
            return self

    class Window:
        def __init__(self):
            self.scripts = []
            self.events = types.SimpleNamespace(loaded=Events())

        def evaluate_js(self, code):
            self.scripts.append(code)

    fake = types.ModuleType("webview")

    def create_window(title, **kwargs):
        window = Window()
        made.append((title, kwargs, window))
        return window

    fake.create_window = create_window
    monkeypatch.setitem(sys.modules, "webview", fake)
    return made


@pytest.fixture
def api(tmp_path, monkeypatch):
    from anka.cli import update

    monkeypatch.setattr(update, "notice", lambda setting: "")
    monkeypatch.setattr(update, "personal_setting", lambda: True)
    monkeypatch.setattr(api_module.notify.Notifier, "window_kept", lambda self: None)
    repo = make_repo(
        tmp_path / "tools",
        {
            "plugin.yaml": "name: tools\n",
            "views.json": json.dumps(VIEWS),
            "pages/counter.html": PAGE,
        },
    )
    install.apply(install.prepare_add(str(repo)))
    return Api(folder=None)


def test_the_window_lists_the_plugin_views_as_data(api):
    items = api.call("plugin_views", {})["items"]
    kinds = {item["kind"]: item for item in items}
    assert kinds["page"]["ref"] == "tools:counter"
    assert kinds["panel"]["rows"] == [{"label": "Tests", "text": "make test"}]
    assert kinds["command"]["title"] == "Add a todo"


def test_a_page_opens_in_a_window_with_the_view_policy(api, created):
    assert api.call("open_plugin_page", {"ref": "tools:counter"})["ok"] is True
    title, _kwargs, window = created[0]
    assert title == "Counter"
    window.events.loaded[0]()
    assert window.scripts and mcp_views.document(PAGE) in json.loads(
        window.scripts[0][len("showPage(") : -1]
    )


def test_a_missing_page_or_a_bad_name_opens_nothing(api, created):
    assert api.call("open_plugin_page", {"ref": "tools:gone"})["ok"] is False
    assert api.call("open_plugin_page", {"ref": "../x"})["ok"] is False
    assert created == []


def test_a_command_gives_its_prompt_with_the_words_and_sends_nothing(api):
    answer = api.call("plugin_command", {"ref": "tools:todo", "text": "buy milk"})
    assert answer == {"ok": True, "prompt": "Add a todo: buy milk"}
    assert api.call("plugin_command", {"ref": "tools:nothere", "text": "x"})["ok"] is False


def test_the_window_has_one_menu_item_and_the_page_draws_by_text_only():
    root = Path(__file__).parent.parent.parent / "anka/desktop/page"
    html = (root / "index.html").read_text(encoding="utf-8")
    script = (root / "app.js").read_text(encoding="utf-8")
    assert html.count('id="plugins-item"') == 1
    assert "openSheet('plugins'" in script and script.count("srcdoc =") == 1
    assert "fillAsk(answer.prompt)" in script and "closeSheet()" in script


def test_a_refused_view_says_why_in_the_window(monkeypatch):
    from anka.agent import plugin_views
    from anka.cli import plugin_view_console as console

    why = "command summary: needs a title and a prompt with {text}"
    views = plugin_views.Views(problems=(why,))
    monkeypatch.setattr(console, "installed_views", lambda: [(None, views)])
    assert console.items() == [{"kind": "problem", "ref": "", "title": why}]
