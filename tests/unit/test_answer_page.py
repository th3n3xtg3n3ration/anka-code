# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A small page in an answer: asked for only by a request that names one, shown with /page."""

import json
import os
import re

import pytest

from anka.agent import answer_page
from anka.agent.answer_page import (
    MAX_PAGE_CHARS,
    file_document,
    last_page,
    last_page_of,
    page_note,
    save,
    too_large,
    without_pages,
)
from anka.cli import actions
from anka.cli.plain_words import pick

PAGE = "<!doctype html><html><body><button>Go</button><script>1 < 2</script></body></html>"
ANSWER = f"Here it is.\n\n```anka-page\n{PAGE}\n```\n\nClick the button."


@pytest.mark.parametrize(
    "request_text",
    [
        "show it as a small page I can try",
        "show me the sorting as an interactive page",
        "tıklayabileceğim küçük bir sayfa olarak göster",
        "sıralamayı etkileşimli bir sayfada anlat",
    ],
)
def test_a_request_for_a_clickable_page_gets_the_note(request_text):
    assert page_note(request_text) == answer_page.HOW


@pytest.mark.parametrize(
    "request_text",
    [
        "fix the cart total",
        "read page 3 of the manual",  # a page, but nothing to try
        "click the save button in the menu",  # something to click, but no page
        "sayfa numarasını düzelt",
        "add a button to the page and try it",  # work on the project's own files
        "make a page with a button to click",
        "sayfaya bir düğme ekle, tıklayınca menü açılsın",
        "make index.html an interactive page",
    ],
)
def test_other_requests_get_no_note_so_their_prompt_stays_the_same(request_text):
    assert page_note(request_text) == ""


def test_the_last_page_of_an_answer_is_taken_without_its_fence():
    assert last_page(ANSWER) == PAGE
    two = ANSWER + "\n```anka-page\n<p>second</p>\n```\n"
    assert last_page(two) == "<p>second</p>"
    assert last_page("```html\n<p>x</p>\n```") == ""  # Only the marked fence counts.
    assert last_page("") == ""


def test_the_newest_answer_with_a_page_is_the_one_shown():
    assert last_page_of(["no page", ANSWER, "later, no page"]) == PAGE
    assert last_page_of(["one", None, ANSWER]) == PAGE
    assert last_page_of(["no page here", ""]) == ""


def test_a_page_is_printed_as_one_line_and_the_rest_is_kept():
    shown = without_pages(ANSWER, "This answer has a page: /page opens it")
    assert "<button>" not in shown and "Here it is." in shown and "Click the button." in shown
    assert shown.count("This answer has a page: /page opens it") == 1


def test_a_page_over_the_cap_is_refused_and_one_at_the_cap_is_kept():
    assert too_large("x" * MAX_PAGE_CHARS) is None
    assert too_large("x" * (MAX_PAGE_CHARS + 1)) == MAX_PAGE_CHARS + 1


def test_a_hostile_page_cannot_end_the_data_block_early():
    hostile = "<p>a</p></script><script>alert(1)</script><!-- & </title>"
    document = file_document(hostile, "Anka")
    # Two script blocks are closed in the shell, and nothing else is.
    assert document.count("</script>") == 2
    data = re.search(r'<script type="application/json" id="data">(.*?)</script>', document, re.S)
    assert json.loads(data.group(1)) == hostile
    assert "<" not in data.group(1) and ">" not in data.group(
        1
    )  # Escaped, so nothing in it is markup.


def test_the_shell_has_the_policy_of_a_frame_with_scripts_only():
    document = file_document("<p>x</p>", "Anka")
    policy = re.search(r'content="([^"]+)"', document).group(1)
    assert "default-src 'none'" in policy and "form-action 'none'" in policy
    assert "unsafe-eval" not in policy  # The page is put in with the DOM, not with eval.
    assert "connect-src" not in policy and "base-uri 'none'" in policy
    assert 'sandbox="allow-scripts"' in document and "allow-same-origin" not in document
    assert "srcdoc=" not in document.split("<script")[0]  # Not pasted into the markup.


def test_the_title_is_escaped():
    document = file_document("<p>x</p>", '<img src=x onerror="alert(1)">')
    assert "<img" not in document.split("</title>")[0]
    assert "&lt;img" in document


def test_the_page_is_saved_in_the_config_folder_and_the_last_one_replaces_it(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "cfg"))
    first = save("session-abc", file_document("<p>first-page</p>", "Anka"))
    second = save("session-abc", file_document("<p>second-page</p>", "Anka"))
    assert first == second and first.parent == tmp_path / "cfg" / "pages"
    assert "second-page" in first.read_text(encoding="utf-8")
    assert "first-page" not in first.read_text(encoding="utf-8")
    assert sorted(os.listdir(first.parent)) == ["session-abc.html"]  # No temporary file is left.


def test_a_conversation_name_cannot_leave_the_pages_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "cfg"))
    target = save("../../x/y", "<p>x</p>")
    assert target.parent == tmp_path / "cfg" / "pages"
    assert target.name == "xy.html"


def test_the_plain_sentences_open_the_page_and_a_near_miss_does_not():
    assert pick("open the page") == ("page", "")
    assert pick("sayfayı aç") == ("page", "")
    assert pick("add this page") is None
    assert "page" in actions.ACTIONS and actions.ACTIONS["page"].command == "/page"


def _page_answer(html: str) -> str:
    return f"Here is a page.\n\n```anka-page\n{html}\n```\n"


def _typed(text: str):
    from anka.protocols.messages import AnkaMessage, MessageRole

    return AnkaMessage(MessageRole.USER, text, {"typed": text})


def _said(text: str):
    from anka.protocols.messages import AnkaMessage, MessageRole

    return AnkaMessage(MessageRole.ASSISTANT, text)


def _note(text: str):
    from anka.protocols.messages import AnkaMessage, MessageRole

    return AnkaMessage(MessageRole.USER, text)  # the platform's own note: not typed


def _result(text: str):
    from anka.protocols.messages import AnkaMessage, MessageRole

    return AnkaMessage(MessageRole.TOOL, text, {"name": "read_file"})


BIG = "<p>" + "x" * 5000 + "</p>"


def test_a_follow_up_without_the_word_page_keeps_the_page_whole():
    from anka.agent.engine import _pages_out

    messages = [
        _typed("make a small page"),
        _said(_page_answer(BIG)),
        _typed("make the button blue"),
    ]
    sent = _pages_out(messages)
    assert sent[1].content == _page_answer(BIG)


def test_the_same_turn_keeps_the_page_whole_after_tool_rounds_and_a_note():
    from anka.agent.engine import _pages_out

    messages = [
        _typed("make a small page"),
        _said(_page_answer(BIG)),
        _typed("make it bigger"),
        _said("Reading."),
        _result("file text"),
        _said("Changing."),
        _note("[Note: the platform checked the page]"),
        _result("more"),
        _said("Done."),
        _note("[Note: a last platform note]"),
    ]
    assert _pages_out(messages)[1].content == _page_answer(BIG)


def test_the_request_after_that_turn_shortens_the_page():
    from anka.agent.engine import _pages_out

    messages = [
        _typed("make a small page"),
        _said(_page_answer(BIG)),
        _typed("make the button blue"),
        _said("Done, the button is blue."),
        _typed("thanks, what is the weather"),
        _said("Sunny."),
        _typed("and tomorrow"),
    ]
    sent = _pages_out(messages)
    assert "anka-page" not in sent[1].content
    assert "/page opens the last one" in sent[1].content
    assert messages[1].content == _page_answer(BIG)  # the stored answer keeps its page


def test_old_pages_shrink_and_the_request_is_shorter():
    from anka.agent.engine import _pages_out

    messages = [
        _typed("make a page"),
        _said(_page_answer(BIG)),
        _typed("make a shorter one"),
        _said(_page_answer(BIG + "y")),
        _typed("what is the weather"),
        _said("Sunny."),
        _typed("and tomorrow"),
    ]
    before = sum(len(m.content) for m in messages)
    sent = _pages_out(messages)
    assert sum(len(m.content) for m in sent) < before - 9000
    assert all("anka-page" not in m.content for m in sent)


def test_a_request_that_speaks_of_the_page_keeps_the_newest_whole():
    from anka.agent.engine import _pages_out

    old, new = _page_answer("<p>old</p>"), _page_answer("<p>new</p>")
    messages = [
        _typed("make a page"),
        _said(old),
        _typed("make another page"),
        _said(new),
        _typed("change the colour of the page"),
    ]
    sent = _pages_out(messages)
    assert sent[3].content == new
    assert "anka-page" not in sent[1].content
