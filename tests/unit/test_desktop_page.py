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
    "earlier_conversations",
    "settings_view",
    "settings_set",
    "note_graph",
    "session_stop",
    "session_after",
    "session_commit",
    "session_commit_check",
    "session_uncommit",
    "conversation_rewind",
    "model_setup_key",
    "model_setup_openrouter",
    "place_list",
    "place_preview",
    "place_start",
    "session_work",
    "sessions_board",
    "set_theme",
    "office_preview",
    "office_view",
    "start",
    "browse_steps",
    "browse_picture",
    "browse_pause",
    "browse_takeover",
    "update_later",
    "pane_page",
    "voice",
    "open_view",
    "picture",
    "page_changed",
    "open_picture",
    "open_answer_page",
    "plugin_views",
    "open_plugin_page",
    "plugin_command",
    "close_answer",
    "set_appearance",
    "project_map",
    "open_settings",
    "update_state",
    "update_now",
    "restart",
    "find_conversations",
    "delete_conversation",
    "conversation_pin",
    "conversation_move",
    "conversation_rename",
    "conversation_seen",
    "summarize_before",
    "undo_summary",
    "answer_step",
    "save_conversation",
    "open_saved",
    "save_picture",
    "leave_note",
    "company_line",
    "lagari_status",
    "lagari_permission",
    "lagari_choose",
    "lagari_start",
    "lagari_stop",
    "lagari_here",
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
    "preview_table",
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


def _chart_code():
    script = (ROOT / "anka/desktop/page/app.js").read_text(encoding="utf-8")
    start = script.index("const CHART = ")
    return script[start : script.index("const parseMarkdown")]


def test_a_chart_is_drawn_from_checked_numbers_with_a_table_beside_it():
    script = (ROOT / "anka/desktop/page/app.js").read_text(encoding="utf-8")
    code = _chart_code()
    assert "info === 'chart'" in script and "block.type === 'chart'" in script
    assert "Number.isFinite(value) && value >= 0 && value <= CHART.number" in code
    assert "labels.length !== values.length" in code and "CHART.bars" in code
    assert "aria-hidden', 'true'" in code  # The table carries the numbers for screen readers.
    assert "svg, table)" in code  # The figure holds the drawing and the table together.


def test_a_chart_takes_its_words_as_text_and_its_style_from_the_page():
    code = _chart_code()
    assert "innerHTML" not in code and "insertAdjacentHTML" not in code and "outerHTML" not in code
    assert "textContent" in code  # Labels and title are text in the drawing.
    assert "var(--link)" in code and "var(--ink)" in code  # Light and dark follow the page.


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
@pytest.mark.parametrize(
    "source, drawn",
    [
        ('{"labels": ["a", "b"], "values": [1, 2.5], "title": "T"}', True),
        ('{"labels": ["a"], "values": [-1]}', False),
        ('{"labels": ["a"], "values": [1, 2]}', False),
        ('{"labels": ["a"], "values": ["3"]}', False),
        ('{"labels": ["a"], "values": [1e13]}', False),
        ('{"labels": [1], "values": [1]}', False),
        ('{"labels": ["a"], "values": [1], "title": "' + "x" * 81 + '"}', False),
        (
            '{"labels": ['
            + ", ".join(f'"{n}"' for n in range(21))
            + '], "values": ['
            + ", ".join(["1"] * 21)
            + "]}",
            False,
        ),
        ("not json", False),
    ],
)
def test_the_chart_numbers_are_checked_in_the_page(source, drawn):
    code = _chart_code()
    checker = (
        code[: code.index("const chartFigure")]
        + "\nprocess.stdout.write(JSON.stringify(checkedChart(process.argv[1])));\n"
    )
    script = "const state = {};\n" + checker
    done = subprocess.run(
        [shutil.which("node"), "-e", script, source], capture_output=True, text=True, check=True
    )
    assert (done.stdout not in ("", "null")) is drawn


def test_the_project_map_is_drawn_without_markup_from_the_project():
    script = (ROOT / "anka/desktop/page/app.js").read_text(encoding="utf-8")
    code = script[script.index("const MAP_LIMIT") : script.index("// Everything is drawn anew")]
    assert "innerHTML" not in code and "insertAdjacentHTML" not in code
    assert "call('project_map'" in script and "'map'" in script
    assert "scope: 'row'" in code and "textContent" in code  # The table is for screen readers.
    assert "svg), table]" in code  # The table is shown beside the drawing.


def test_a_pinned_earlier_conversation_is_in_the_list_with_its_menu():
    """Pins are kept across restarts: a pinned conversation that is not open is still a row."""
    script = _read("app.js")
    block = script[script.index("const listRows = ") : script.index("const listRow = ")]
    assert "project(entry.root).stored" in block
    assert "pinned" in block
    assert "stored: true" in block


def test_the_row_menu_moves_with_the_arrows_and_gives_the_focus_back_on_escape():
    """Keyboard only: the arrows move between the menu's items; Escape closes it and the row gets the focus."""
    script = _read("app.js")
    block = script[
        script.index("const openConvMenu = ") : script.index("const conversationChanged = ")
    ]
    assert "ArrowDown" in block and "ArrowUp" in block
    assert "closeConvMenu" in block and "row-pick" in block


def test_the_row_menu_is_in_the_flow_and_not_cut_by_the_list():
    """The menu opens under its row, in the list's own flow: an absolute menu was cut off by the list's edge."""
    css = _read("app.css")
    block = css[css.index(".row-menu {") : css.index("}", css.index(".row-menu {"))]
    assert "position: absolute" not in block
    more = css[css.index(".row-more {") : css.index("}", css.index(".row-more {"))]
    assert "position: absolute" not in more


def test_a_pinned_conversation_that_is_not_open_keeps_its_unread_mark():
    """The list row of a pinned, closed conversation shows the unread dot the view gives it."""
    script = _read("app.js")
    block = script[script.index("const listRows = ") : script.index("const listRow = ")]
    assert "unread: item.unread" in block
    assert "unread: false" not in block


def test_a_row_menu_closes_when_its_action_is_taken():
    """After pin, move, colour or rename the menu is gone: it does not stay open over the list."""
    script = _read("app.js")
    block = script[script.index("const conversationChanged = ") : script.index("const listRow = ")]
    assert "state.convMenu = ''" in block


def test_a_note_without_its_source_says_so_where_the_note_is_written():
    """The reason shows as a banner, not as the composer's error, which the user would not connect to the note."""
    script = _read("app.js")
    block = script[
        script.index("if (state.noting === id)") : script.index(
            "return node('li', { 'data-row': id }, node('div', { class: 'menu-item rename-row' }, field))"
        )
    ]
    assert "banner(t('note_no_source'))" in block
    assert "sendError = t('note_no_source')" not in block


def test_the_colours_are_one_row_of_dots_named_by_label_and_tooltip():
    script = _read("app.js")
    block = script[script.index("const convMenuItems = ") : script.index("const listRow = ")]
    assert "colour-row" in block
    assert "title: label" in block and "'aria-label': label" in block
    assert "label)]" not in block  # no per-colour text label in the list
    assert "menu-sep" in block and block.count("menu-sep") >= 2


def test_the_arrows_left_and_right_move_along_the_colour_dots():
    script = _read("app.js")
    block = script[
        script.index("const menuKeys = ") : script.index("// One change to a conversation")
    ]
    assert "ArrowLeft" in block and "ArrowRight" in block and "colour-item" in block


def test_the_row_menu_scrolls_instead_of_growing_past_the_window():
    css = _read("app.css")
    block = css[css.index(".row-menu {") : css.index("}", css.index(".row-menu {"))]
    assert "max-height" in block and "overflow" in block


def test_while_a_search_is_typed_the_results_are_the_only_list():
    """The same conversation is not shown twice: the results replace the rows, which would sit under the clipped results."""
    script = _read("app.js")
    block = script[script.index("const renderNav = ") : script.index("const openFolder = ")]
    assert "$('list').hidden" in block
    css = _read("app.css")
    assert ".list[hidden]" in css


def test_the_answer_count_is_one_size_with_a_big_enough_hit_area():
    css = _read("app.css")
    block = css[css.index(".answer-count {") : css.index("}", css.index(".answer-count {"))]
    assert "font-size" in block and "text-decoration" not in block
    button = css[
        css.index(".answer-count .btn {") : css.index("}", css.index(".answer-count .btn {"))
    ]
    assert (
        "min-width: 28px" in button
        and "min-height: 28px" in button
        and "text-decoration: none" in button
    )


def test_the_row_menu_button_is_always_there_on_a_touch_screen():
    css = _read("app.css")
    touch = css[css.index("@media (hover: none)") :]
    assert (
        ".row-more" in touch and "opacity: 1" in touch[: touch.index("}", touch.index(".row-more"))]
    )


def test_a_pane_never_reads_the_engine_and_gets_only_its_own_events():
    source = (PAGE_DIR / "app.js").read_text(encoding="utf-8")
    assert source.count("call('events')") == 1  # Only the page's own pump reads the event queue.
    assert "if (!inPane) pump()" in source
    assert "SHARED_EVENTS = ['changed', 'projects']" in source
    assert "event.conversation === now" in source


def test_the_pane_page_takes_the_holding_pages_nonce():
    from anka.desktop.api import Api

    nonce = "abcdefghijklmnop0123"
    answer = Api().call("pane_page", {"nonce": nonce})
    assert answer["ok"] and "'anka-pane'" in answer["html"]
    assert f'nonce="{nonce}"' in answer["html"]  # A srcdoc must pass the holding page's policy.
    assert Api().call("pane_page", {"nonce": "x y"})["ok"] is False
    assert Api().call("pane_page", {})["ok"] is False


def test_a_code_block_in_the_dark_has_a_panel_of_its_own():
    css = _read("app.css")
    assert "--code: #16120f" not in css  # the page colour: the code would not be seen


def test_a_table_box_is_as_wide_as_its_table_and_its_copy_buttons_are_quiet():
    css = _read("app.css")
    scroll = css[css.index(".table-scroll {") : css.index("}", css.index(".table-scroll {"))]
    assert "fit-content" in scroll
    bar = css[css.index(".table-bar {") : css.index("}", css.index(".table-bar {"))]
    assert "opacity: 0" in bar
    assert ".table-box:hover .table-bar" in css and ".table-box:focus-within .table-bar" in css
    touch = css[css.index("@media (hover: none)") :]
    assert ".table-bar" in touch[: touch.index("}", touch.index(".table-bar"))]


def test_the_hidden_copy_bar_takes_no_room_above_the_table():
    css = _read("app.css")
    bar = css[css.index(".table-bar {") : css.index("}", css.index(".table-bar {"))]
    assert "position: absolute" in bar


def test_the_cloud_item_shows_only_when_lagari_is_connected_and_the_sheet_asks_for_each_step():
    script = _read("app.js")
    block = script[script.index("const renderMore = ") : script.index("const togglePop = ")]
    assert "cloud-item" in block and ".status.connected" in block
    assert "'cloud'" in script and "lagari_start" in script
    # Nothing starts or stops without the user's yes: the stop and the start check the confirmed flag.
    assert "confirmed: true" in script
    assert 'id="cloud-item"' in _read("index.html")


def test_the_cloud_sheet_has_room_between_its_blocks_and_from_the_edge():
    css = _read("app.css")
    block = css[css.index(".cloud {") : css.index("}", css.index(".cloud {"))]
    assert "gap:" in block.replace(" ", "") and "padding:" in block.replace(" ", "")
    assert ".cloud-row {" in css and ".cloud-jobs" in css


def test_the_cloud_sheet_looks_again_every_ten_seconds_and_stops_when_it_closes():
    script = _read("app.js")
    assert "setInterval(() => refreshCloud(currentRoot()), 10000)" in script
    assert "clearInterval(cloudTimer)" in script
    assert "watchCloud()" in script.split("const render = () => {", 1)[1][:200]
