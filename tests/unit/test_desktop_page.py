# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Tests for the page of Anka Desktop: the policy, the texts, and what must never be in it."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

from anka.cli.language import TURKISH
from anka.desktop import page as page_module
from anka.desktop.page import PAGE_DIR, content_security_policy, desktop_page, new_nonce
from anka.desktop.texts import TEXTS

ROOT = Path(__file__).resolve().parents[2]
APP_CALLS = {
    "start",
    "close_answer",
    "set_appearance",
    "open_settings",
    "update_state",
    "update_now",
    "restart",
    "find_conversations",
    "delete_conversation",
    "models",
    "set_model",
    "trust_state",
    "trust_shown",
    "trust_answer",
    "comment",
    "drop_comment",
    "send_comments",
    "take_back",
    "proof",
    "open_conversation",
    "events",
    "open_project",
    "project",
    "new_conversation",
    "send",
    "point_look",
    "point_mark",
    "point_again",
    "point_clear",
    "stop",
    "set_mode",
    "answer",
    "undo",
    "open_link",
    "run_task",
    "run_rest",
    "together",
    "bring_in",
    "remove_copies",
    "fit",
    "spec_plan",
    "spec_edit",
    "spec_add",
    "spec_add_criterion",
    "spec_edit_criterion",
    "spec_leave_gap",
    "spec_undo",
    "spec_send_comments",
    "spec_update",
}
TABS = ("tab_map", "tab_requirements", "tab_design", "tab_tasks")
MODES = ("mode_ask", "mode_auto", "mode_plan")


def _read(name: str) -> str:
    return (PAGE_DIR / name).read_text(encoding="utf-8")


def test_policy_allows_only_the_nonce_and_is_on_every_page():
    html = desktop_page("N0nce")
    policy = content_security_policy("N0nce")
    assert policy.startswith("default-src 'none'")
    assert "script-src 'nonce-N0nce' 'unsafe-eval';" in policy  # pywebview answers through eval.
    assert "style-src 'nonce-N0nce'" in policy
    assert "connect-src 'none'" in policy
    assert f'<meta http-equiv="Content-Security-Policy" content="{policy}">' in html
    assert '<style nonce="N0nce">' in html
    assert '<script nonce="N0nce">' in html
    assert "__NONCE__" not in html and "__STYLE__" not in html and "__SCRIPT__" not in html
    assert "unsafe-inline" not in html


def test_nonce_is_new_each_time():
    first, second = new_nonce(), new_nonce()
    assert first != second
    assert len(first) >= 16


def test_page_builds_no_markup_from_strings():
    script = _read("app.js")
    for banned in (
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        "document.write",
        "eval(",
        "new Function",
    ):
        assert banned not in script
    assert "style=" not in _read("index.html")
    assert "setAttribute('style'" not in script


def test_page_loads_nothing_from_outside():
    html = desktop_page("x")
    assert "http://" not in html and "https://" not in html
    assert "url(" not in _read("app.css")
    assert "@import" not in _read("app.css")
    assert re.findall(r'(?:src|href)="(?!#)', html) == []


def test_fake_api_stays_out_of_the_page():
    html = desktop_page("x")
    assert "window.pywebview = {" not in html
    assert "__ANKA_TEXTS__" not in html
    assert "fake" not in Path(page_module.__file__).read_text(encoding="utf-8")


def test_every_text_key_is_defined_and_translated():
    html = _read("index.html")
    script = _read("app.js")
    used = set(re.findall(r'data-t[lp]?="([a-z_]+)"', html))
    used |= set(re.findall(r"\bt\('([a-z_]+)'", script))
    used |= set(
        re.findall(r"'((?:state|step|comment_state|take_back|plan|req|wave|gap)_[a-z_]+)'", script)
    )
    for pair in re.findall(r"counted\([^,]+, '([a-z_]+)', '([a-z_]+)'\)", script):
        used |= set(pair)
    used |= set(TABS) | set(MODES)
    assert used == set(TEXTS)
    for key, english in TEXTS.items():
        assert english.strip(), key
        assert english in TURKISH, key
        assert sorted(re.findall(r"\{(\w+)\}", english)) == sorted(
            re.findall(r"\{(\w+)\}", TURKISH[english])
        ), key


def test_only_declared_api_calls_are_made():
    script = _read("app.js")
    names = set(re.findall(r"call\(\s*'([a-z_]+)'", script))
    names |= set(re.findall(r"'(run_task|run_rest)'", script))
    assert names <= APP_CALLS
    assert {"start", "events", "project", "send", "answer"} <= names


def test_enter_in_the_composer_never_answers_an_approval():
    script = _read("app.js")
    assert "requestSubmit()" in script
    assert "card.focus()" in script
    assert "'answer'" in script
    assert "option: option.id" in script


def test_only_the_text_the_page_needs_is_written_in_english():
    markup = re.sub(r"<(style|script|template|svg)\b[\s\S]*?</\1>", "", desktop_page("x"))
    visible = {part.strip() for part in re.findall(r">([^<]+)<", markup) if part.strip()}
    assert visible == {"Anka", "Loading..."}


def test_styles_follow_system_scheme_and_respect_motion_and_width():
    css = _read("app.css")
    assert "prefers-color-scheme: dark" in css
    assert "prefers-reduced-motion: reduce" in css
    assert "max-width: 640px" in css
    assert 'data-appearance="dark"' in css


def test_page_files_are_package_data_and_the_fake_is_not():
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert '"anka.desktop" = ["page/index.html", "page/app.css", "page/app.js"]' in pyproject
    assert "fake" not in pyproject


@pytest.mark.parametrize("name", ["app.js"])
def test_script_parses(name):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    subprocess.run([node, "--check", str(PAGE_DIR / name)], check=True, capture_output=True)


def test_the_mascot_is_small_wherever_it_stands():
    # It has no size of its own: without a rule for its place it fills the window.
    script = (ROOT / "anka/desktop/page/app.js").read_text(encoding="utf-8")
    style = (ROOT / "anka/desktop/page/app.css").read_text(encoding="utf-8")
    places = re.findall(r"class: '([\w-]+)' \},\s*mascot\(\)", script)
    assert len(places) == script.count("mascot(),") >= 2
    for place in places:
        assert re.search(rf"\.{place} svg[^{{]*{{[^}}]*width: \d+px", style), place


def test_every_requirement_state_has_a_word_and_a_mark():
    # A state is never only a colour: each one has its word, and the mark is hidden from readers.
    script = _read("app.js")
    for state in ("proved", "done", "working", "open", "changed", "fails"):
        assert re.search(rf"\b{state}: '[^']+'", script), state
        assert f"{state}: 'req_" in script or f"{state}: 'state_" in script, state
    assert "'aria-hidden': 'true', text: STATE_MARKS" in script
