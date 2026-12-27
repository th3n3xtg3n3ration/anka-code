# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The pointer's acts on a made page: hover, double click, right click, drag, scroll, keys and a slider.

Each act is a real input event (see pointer.py). A page that needs the act shows it only after the act,
so each test fails when the act is not made, and the menu test fails without its hover.
"""

import threading

import pytest

from anka.agent import pages, play, point

BROWSER = pages.find_browser()
needs_browser = pytest.mark.skipif(
    BROWSER is None, reason="no Chrome, Chromium or Edge installed here"
)

PAGE = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Acts</title>
<style>.sub { display: none } .menu:hover .sub { display: block } #zone { width: 200px; height: 60px; border: 1px solid }
.spacer { height: 2000px }</style></head><body>
<div class="menu" style="position: absolute; top: 0; right: 0"><button>Products</button><div class="sub"><a href="#shoes">Shoes</a></div></div>
<button ondblclick="document.getElementById('out').textContent = 'Opened'">Open file</button>
<button oncontextmenu="event.preventDefault(); document.getElementById('out').textContent = 'Menu opened'">Actions</button>
<div id="card" onmousedown="window.dragging = 'Card'">Card</div>
<div id="zone" onmouseup="if (window.dragging === 'Card') this.textContent = 'Card dropped here'">Drop zone</div>
<input id="vol" type="range" aria-label="Volume slider" min="0" max="100" value="50"
  onmousedown="this.focus(); event.preventDefault()"
  oninput="document.getElementById('out').textContent = 'Volume ' + this.value">
<div id="out"></div>
<div class="spacer"></div>
<button id="far">Far button</button>
<script>
document.addEventListener('keydown', (e) => { if (e.ctrlKey && e.key === 'k') document.getElementById('out').textContent = 'Search opened'; });
new IntersectionObserver((items) => { for (const i of items) if (i.isIntersecting) document.getElementById('far').textContent = 'Far button seen'; }).observe(document.getElementById('far'));
</script></body></html>"""


@pytest.fixture
def page(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "acts.html").write_text(PAGE, encoding="utf-8")
    return root


def _run(root, steps):
    return play.perform(
        BROWSER,
        (root / "acts.html").as_uri(),
        800,
        point.project_inside(root),
        play.parse(steps),
        {},
        threading.Event(),
    )


@needs_browser
def test_a_hover_opens_the_menu_and_without_it_nothing_opens(page):
    opened = _run(
        page,
        [
            {"action": "hover", "target": "Products"},
            {"action": "expect", "expect": "text", "target": "Shoes"},
        ],
    )
    assert opened.passed
    shut = _run(page, [{"action": "expect", "expect": "text", "target": "Shoes"}])
    assert not shut.passed


@needs_browser
def test_a_menu_that_opens_on_the_way_and_covers_the_thing_is_said_and_not_pressed(page):
    # The walk to "Open file" starts at the top-left corner, so the menu is put where the walk is.
    shifted = PAGE.replace('right: 0"', 'left: 0; top: 0"')
    (page / "acts.html").write_text(shifted, encoding="utf-8")
    report = _run(page, [{"action": "double_click", "target": "Open file"}])
    assert not report.passed
    assert "covered by" in report.outcomes[0].text or "covered by" in str(
        report.outcomes[0].problems
    )


@needs_browser
def test_a_double_click_is_two_real_clicks_that_the_page_sees(page):
    report = _run(
        page,
        [
            {"action": "double_click", "target": "Open file"},
            {"action": "expect", "expect": "text", "target": "Opened"},
        ],
    )
    assert report.passed


@needs_browser
def test_a_right_click_reaches_the_page_as_a_context_menu(page):
    report = _run(
        page,
        [
            {"action": "right_click", "target": "Actions"},
            {"action": "expect", "expect": "text", "target": "Menu opened"},
        ],
    )
    assert report.passed


@needs_browser
def test_a_drag_drops_one_element_on_another(page):
    report = _run(
        page,
        [
            {"action": "drag", "target": "Card", "to": "Drop zone"},
            {"action": "expect", "expect": "text", "target": "Card dropped here"},
        ],
    )
    assert report.passed


@needs_browser
def test_a_scroll_brings_a_far_element_into_view(page):
    report = _run(
        page,
        [
            {"action": "scroll", "target": "Far button"},
            {"action": "expect", "expect": "text", "target": "Far button seen"},
        ],
    )
    assert report.passed


@needs_browser
def test_a_key_shortcut_reaches_the_page(page):
    report = _run(
        page,
        [
            {"action": "press", "text": "ctrl+k"},
            {"action": "expect", "expect": "text", "target": "Search opened"},
        ],
    )
    assert report.passed


@needs_browser
def test_an_arrow_key_moves_a_slider_after_it_is_focused(page):
    report = _run(
        page,
        [
            {"action": "click", "target": "Volume slider"},
            {"action": "press", "text": "ArrowRight"},
            {"action": "expect", "expect": "text", "target": "Volume 51"},
        ],
    )
    assert report.passed


def test_the_acts_are_parsed_and_a_wrong_one_is_refused():
    assert play.parse([{"action": "press", "text": "ctrl+k"}])[0].text == "ctrl+k"
    with pytest.raises(play.PlayError):
        play.parse([{"action": "press", "text": "ctrl+nonsense+k+z"}])
    with pytest.raises(play.PlayError):
        play.parse([{"action": "drag", "target": "Card"}])  # A drag needs its place to drop on.
    assert play.Step("hover").said()


def _number(session, name):
    return next(item["id"] for item in session.items if item.get("name") == name)


def _out(session):
    return play._evaluate(session.page.client, "document.getElementById('out').textContent")


@needs_browser
def test_browse_makes_the_same_acts_by_the_number_of_a_thing(page):
    from anka.agent import browse

    session = browse.Browsing(BROWSER, point.project_inside(page))
    try:
        session.open((page / "acts.html").as_uri(), ())
        session.perform("right_click", _number(session, "Actions"))
        assert _out(session) == "Menu opened"
        session.perform("double_click", _number(session, "Open file"))
        assert _out(session) == "Opened"
        session.perform("key", 0, "ctrl+k")
        assert _out(session) == "Search opened"
        session.perform("hover", _number(session, "Products"))
        assert "Shoes" in play._evaluate(session.page.client, "document.body.innerText")
    finally:
        session.close()
