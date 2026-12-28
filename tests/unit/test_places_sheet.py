# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The places sheet: the console's own question first, and nothing sent without a yes."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from anka.desktop import api as api_module
from anka.desktop.api import Refused

PAGE = Path(__file__).resolve().parents[2] / "anka/desktop/page"


@pytest.fixture
def api(tmp_path, monkeypatch):
    box = api_module.Api.__new__(api_module.Api)
    monkeypatch.setattr(box, "_project", lambda args: SimpleNamespace(root=tmp_path), raising=False)
    return box


def test_a_place_needs_a_task_before_the_question(api):
    with pytest.raises(Refused):
        api._place_preview({"place": "box", "task": "   "})


def test_an_unknown_place_is_refused(api, tmp_path, monkeypatch):
    monkeypatch.setattr(
        api_module.places,
        "get_place",
        lambda name: (_ for _ in ()).throw(api_module.places.PlaceError("no such place")),
    )
    with pytest.raises(Refused):
        api._place_preview({"place": "nowhere", "task": "run the tests"})


def test_nothing_is_sent_without_a_yes(api):
    with pytest.raises(Refused):
        api._place_start({"place": "box", "task": "run the tests"})


def test_nothing_is_sent_without_the_preview_the_user_saw(api):
    with pytest.raises(Refused):
        api._place_start({"place": "box", "task": "run the tests", "confirmed": True})


def test_the_page_has_the_places_item_and_its_sheet_asks_before_sending():
    script = (PAGE / "app.js").read_text(encoding="utf-8")
    html = (PAGE / "index.html").read_text(encoding="utf-8")
    assert 'id="places-item"' in html
    assert "openSheet('places'" in script
    assert "call('place_preview'" in script and "call('place_start'" in script
    assert "confirmed: true" in script


def test_the_page_sends_the_project_folder_with_the_question_and_the_send():
    # The API reads the folder from "root"; without it the sheet could not ask at all.
    script = (PAGE / "app.js").read_text(encoding="utf-8")
    assert "call('place_preview', { root: currentRoot()" in script
    assert "call('place_start', { root: currentRoot()" in script
