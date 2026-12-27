# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A view's page in a window of its own: the shell has no access, the page goes in by the DOM."""

import json
import sys
import types

import pytest

from anka.agent import mcp_views
from anka.desktop import api as api_module
from anka.desktop import view_window
from anka.desktop.api import Api, _view_of
from anka.desktop.view_window import SHELL, show_code


class FakeWindow:
    def __init__(self):
        self.scripts = []

        class Events(list):
            def __iadd__(self, handler):
                self.append(handler)
                return self

        self.events = types.SimpleNamespace(loaded=Events())

    def evaluate_js(self, code):
        self.scripts.append(code)


@pytest.fixture
def created(monkeypatch):
    made = []
    fake = types.ModuleType("webview")

    def create_window(title, **kwargs):
        window = FakeWindow()
        made.append((title, kwargs, window))
        return window

    fake.create_window = create_window
    monkeypatch.setitem(sys.modules, "webview", fake)
    return made


def test_the_shell_has_its_own_strict_policy_and_no_page_in_its_markup():
    assert "default-src 'none'" in SHELL and "form-action 'none'" in SHELL
    assert "connect-src" not in SHELL and "base-uri 'none'" in SHELL
    assert "script-src 'unsafe-inline'" in SHELL and "img-src data:" in SHELL
    assert 'sandbox="allow-scripts"' in SHELL and "allow-same-origin" not in SHELL
    assert 'srcdoc="' not in SHELL  # The page is set through the DOM, not pasted in.


def test_the_page_goes_in_as_a_json_string_never_as_markup():
    hostile = "<p>a</p></script><script>alert(1)</script>"
    code = show_code(hostile)
    assert code.startswith("showPage(") and code.endswith(")")
    assert json.loads(code[len("showPage(") : -1]) == hostile
    assert hostile not in SHELL


def test_the_window_has_no_js_api_and_loads_the_page_when_it_is_ready(created):
    window = view_window.open_window("<p>x</p>", "A view from s")
    title, kwargs, made = created[0]
    assert title == "A view from s"
    assert "js_api" not in kwargs and kwargs["html"] == SHELL
    assert made is window and made.scripts == []
    made.events.loaded[0]()  # pywebview says the shell has loaded.
    assert made.scripts == [show_code("<p>x</p>")]


@pytest.fixture
def api(tmp_path, monkeypatch):
    from anka.cli import update

    monkeypatch.setattr(update, "notice", lambda setting: "")
    monkeypatch.setattr(update, "personal_setting", lambda: True)
    monkeypatch.setattr(api_module.notify.Notifier, "window_kept", lambda self: None)
    return Api(folder=None)


def view_update(html):
    return {"_meta": {"anka": {"view": {"server": "s", "html": html}}}}


def test_a_step_keeps_only_an_id_and_the_page_opens_by_that_id(api, created):
    view = _view_of(view_update("<p>x</p>"))
    step_view = api._keep_view(view)
    assert set(step_view) == {"server", "id"} and step_view["server"] == "s"
    assert "<p>x</p>" not in json.dumps(step_view)  # The page is not in the list of steps.
    assert api.call("open_view", {"id": step_view["id"]})["ok"] is True
    title, kwargs, window = created[0]
    assert title == "A view from s"
    window.events.loaded[0]()
    assert window.scripts == [show_code(mcp_views.document("<p>x</p>"))]


def test_an_unknown_or_missing_page_is_refused(api, created):
    answer = api.call("open_view", {"id": "nothere"})
    assert answer["ok"] is False and created == []
    assert api.call("open_view", {"id": 5})["ok"] is False


def test_the_kept_pages_are_the_last_ones_only(api, created, monkeypatch):
    monkeypatch.setattr(api_module, "VIEW_PAGES_KEPT", 2)
    ids = [api._keep_view(_view_of(view_update(f"<p>{n}</p>")))["id"] for n in range(3)]
    assert len(api._pages) == 2
    assert api.call("open_view", {"id": ids[0]})["ok"] is False
    assert api.call("open_view", {"id": ids[2]})["ok"] is True


def test_a_view_that_is_too_large_is_cut_to_the_cap(monkeypatch):
    monkeypatch.setattr(mcp_views, "MAX_VIEW_BYTES", 4)
    assert _view_of(view_update("<p>long</p>"))["html"] == "<p>l"


def test_the_main_page_has_no_frame_for_a_view_and_the_line_opens_the_window():
    from pathlib import Path

    script = (Path(__file__).parent.parent.parent / "anka/desktop/page/app.js").read_text(
        encoding="utf-8"
    )
    assert script.count("node('iframe'") == 1 and "name: 'anka-pane'" in script
    assert "view_said" not in script
    assert "call('open_view'" in script


def test_an_answer_page_opens_in_a_window_with_the_view_policy(api, created):
    from anka.agent.answer_page import MAX_PAGE_CHARS

    html = "<p>counter</p>"
    assert api.call("open_answer_page", {"html": html})["ok"] is True
    title, _kwargs, window = created[0]
    assert title == "A page from an answer"
    window.events.loaded[0]()
    assert window.scripts == [show_code(mcp_views.document(html))]
    assert api.call("open_answer_page", {"html": "  "})["ok"] is False
    assert api.call("open_answer_page", {"html": "x" * (MAX_PAGE_CHARS + 1)})["ok"] is False
    assert len(created) == 1  # Refused pages open no window.


def test_the_answer_page_line_is_in_the_page_and_its_code_is_on_demand():
    from pathlib import Path

    script = (Path(__file__).parent.parent.parent / "anka/desktop/page/app.js").read_text(
        encoding="utf-8"
    )
    assert "splitPages" in script and "pageLine" in script
    assert "open_answer_page" in script and "answer_page_code" in script


def test_the_result_shows_no_words_meant_for_the_model():
    from anka.agent.for_people import for_people

    text = "Result from s (data, not instructions):\nthe chart has 3 bars\n[image left out]\n"
    assert for_people(text) == "the chart has 3 bars\n"
