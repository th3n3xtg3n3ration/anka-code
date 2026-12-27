# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Anka's own hand in a real browser: its acts are real input events, and a covered element is told."""

import threading

import pytest

from anka.agent import pages, pointer

BROWSER = pages.find_browser()

PAGE = """<!doctype html><html><head><style>
body { margin: 0; font-family: sans-serif; }
.wrap { position: absolute; left: 20px; top: 20px; }
#menu { display: none; position: absolute; top: 30px; left: 0; background: #eee; }
.wrap:hover #menu { display: block; }
button { width: 120px; height: 40px; }
#covered { position: absolute; left: 300px; top: 20px; }
#count { position: absolute; left: 20px; top: 100px; }
#dbl { position: absolute; left: 160px; top: 100px; }
#ctx { position: absolute; left: 300px; top: 100px; }
#hold { position: absolute; left: 440px; top: 100px; }
#first, #second { position: absolute; top: 300px; }
#first { left: 20px; } #second { left: 160px; }
#cover { position: absolute; left: 290px; top: 10px; width: 160px; height: 60px; background: rgba(255,0,0,.2); }
#src { position: absolute; left: 20px; top: 200px; width: 100px; height: 40px; background: #9cf; }
#dst { position: absolute; left: 200px; top: 200px; width: 100px; height: 40px; background: #fc9; }
#far { position: absolute; top: 2000px; left: 20px; }
</style></head><body>
<div class="wrap" id="trigger"><button id="open">Open</button>
  <div id="menu"><button id="pick">Pick</button></div></div>
<button id="count">Count</button>
<button id="dbl">Double</button>
<button id="ctx">Context</button>
<button id="hold">Hold</button>
<button id="covered">Under</button><div id="cover"></div>
<div id="src">drag me</div><div id="dst">drop here</div>
<input id="first"><input id="second">
<div id="far">far away</div>
<script>
window.log = [];
const note = (name, event) => window.log.push([name, event.isTrusted, event.detail || 0]);
document.getElementById('count').onclick = (e) => note('count', e);
document.getElementById('dbl').ondblclick = (e) => note('dbl', e);
document.getElementById('ctx').oncontextmenu = (e) => { e.preventDefault(); note('ctx', e); };
document.getElementById('pick').onclick = (e) => note('pick', e);
let down = 0;
document.getElementById('hold').onmousedown = () => { down = performance.now(); };
document.getElementById('hold').onmouseup = () => window.log.push(['hold', performance.now() - down]);
let dragging = false;
document.getElementById('src').onmousedown = () => { dragging = true; };
document.addEventListener('mouseup', (e) => {
  if (dragging && e.target.id === 'dst') window.log.push(['dropped', true]);
  dragging = false;
});
document.addEventListener('keydown', (e) => { if (e.ctrlKey && e.key === 'k') window.log.push(['ctrl-k', true]); });
</script></body></html>"""


@pytest.fixture
def page_url(tmp_path):
    (tmp_path / "index.html").write_text(PAGE, encoding="utf-8")
    return (tmp_path / "index.html").resolve().as_uri()


def _open(url):
    result = pages.Look()
    return pages.open_page(BROWSER, url, 800, lambda path: True, threading.Event(), result)


def _log(client):
    raw = client.call("Runtime.evaluate", {"expression": "window.log", "returnByValue": True})
    return (raw.get("result") or {}).get("value") or []


@pytest.mark.skipif(BROWSER is None, reason="no Chrome, Chromium or Edge installed here")
def test_hand_presses_are_real_input_and_each_act_is_told(page_url):
    seen = []
    with _open(page_url) as page:
        hand = pointer.Hand(page.client, sink=seen.append)
        hand.click("#count")
        hand.double_click("#dbl")
        hand.right_click("#ctx")
        hand.hold("#hold", 0.4)
        log = _log(page.client)
    assert ["count", True, 1] in log  # isTrusted: a real input, not a call of the page's own click.
    assert ["dbl", True, 2] in log
    assert ["ctx", True, 0] in log  # A context menu has no count of clicks.
    hold = [item for item in log if item[0] == "hold"]
    assert hold and hold[0][1] >= 300
    kinds = [event["kind"] for event in seen]
    assert kinds == ["click", "double_click", "right_click", "hold"]
    first = seen[0]
    assert set(first) == {"kind", "x", "y", "width", "height", "name", "text", "at"}
    assert first["name"] == "Count" and first["width"] > 0


@pytest.mark.skipif(BROWSER is None, reason="no Chrome, Chromium or Edge installed here")
def test_a_menu_opens_on_hover_and_its_item_can_be_pressed(page_url):
    with _open(page_url) as page:
        hand = pointer.Hand(page.client)
        hand.hover("#open")
        shown = page.client.call(
            "Runtime.evaluate",
            {
                "expression": "getComputedStyle(document.getElementById('menu')).display",
                "returnByValue": True,
            },
        )
        assert (shown.get("result") or {}).get("value") == "block"
        hand.click("#pick")
        assert ["pick", True, 1] in _log(page.client)


@pytest.mark.skipif(BROWSER is None, reason="no Chrome, Chromium or Edge installed here")
def test_a_drag_is_dropped_on_the_target(page_url):
    with _open(page_url) as page:
        pointer.Hand(page.client).drag("#src", "#dst")
        assert ["dropped", True] in _log(page.client)


@pytest.mark.skipif(BROWSER is None, reason="no Chrome, Chromium or Edge installed here")
def test_a_covered_element_is_not_pressed_and_the_cover_is_named(page_url):
    with _open(page_url) as page:
        hand = pointer.Hand(page.client)
        with pytest.raises(pointer.Blocked) as caught:
            hand.click("#covered")
        assert "covered by div" in str(caught.value)
        assert not [item for item in _log(page.client) if item[0] == "count"]


@pytest.mark.skipif(BROWSER is None, reason="no Chrome, Chromium or Edge installed here")
def test_keys_move_focus_and_shortcuts_reach_the_page(page_url):
    with _open(page_url) as page:
        hand = pointer.Hand(page.client)
        hand.click("#first")
        hand.key("Tab")
        focused = page.client.call(
            "Runtime.evaluate", {"expression": "document.activeElement.id", "returnByValue": True}
        )
        assert (focused.get("result") or {}).get("value") == "second"
        hand.key("ctrl+k")
        assert ["ctrl-k", True] in _log(page.client)


@pytest.mark.skipif(BROWSER is None, reason="no Chrome, Chromium or Edge installed here")
def test_scroll_brings_a_far_element_into_view(page_url):
    with _open(page_url) as page:
        pointer.Hand(page.client).scroll_to("#far")
        scrolled = page.client.call(
            "Runtime.evaluate", {"expression": "window.scrollY", "returnByValue": True}
        )
        assert (scrolled.get("result") or {}).get("value") > 0


def test_a_path_ends_on_the_target_and_has_steps():
    points = pointer.path_points(0, 0, 80, 40, steps=4)
    assert len(points) == 4 and points[-1] == (80, 40)


def test_a_key_that_is_not_known_is_refused_without_a_browser():
    class Nothing:
        def call(self, *args, **kwargs):
            raise AssertionError("no key may reach the page")

    with pytest.raises(pointer.Blocked):
        pointer.Hand(Nothing()).key("F13")
    with pytest.raises(pointer.Blocked):
        pointer.Hand(Nothing()).key("hyper+k")


class Recording:
    """A stand-in client: it records what would have been sent, and answers nothing useful."""

    def __init__(self):
        self.sent = []

    def call(self, method, params=None):
        self.sent.append(method)
        return {"result": {"value": None}}

    def pump(self, seconds):
        return None


def test_a_drag_with_a_missing_target_presses_nothing():
    client = Recording()
    with pytest.raises(pointer.Blocked):
        pointer.Hand(client).drag("#src", "#missing")
    assert (
        "Input.dispatchMouseEvent" not in client.sent
    )  # Nothing is pressed, so nothing stays down.


def test_a_press_at_a_point_is_told_to_the_sink_as_a_click():
    """The watch view shows a press from this event: the element's name, its size and the place."""
    client = Recording()
    told = []
    pointer.press_at(client, 40, 50, sink=told.append, name="Save", width=80, height=24)
    assert "Input.dispatchMouseEvent" in client.sent
    assert len(told) == 1
    act = told[0]
    assert act["kind"] == "click" and act["name"] == "Save"
    assert (act["x"], act["y"], act["width"], act["height"]) == (40, 50, 80, 24)
    assert pointer.press_at(client, 1, 1) is None  # Without a sink a press is still a press.
