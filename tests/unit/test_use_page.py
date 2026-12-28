# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""use_page: steps a person takes on a page, names found the way a person names them."""

import functools
import http.server
import subprocess
import threading
import time

import pytest

from anka.agent import AgentEvents, pages, play
from anka.agent.events import Decision
from anka.agent.tools import Toolbox, TurnContext
from anka.conversation.tools import ToolError
from anka.execution.checkpoint import CheckpointStore

BROWSER = pages.find_browser()


def item(number, name, tag="button", role="button", **extra):
    base = {
        "id": number,
        "tag": tag,
        "type": "",
        "role": role,
        "name": name,
        "value": "",
        "password": False,
        "interactive": True,
        "disabled": False,
        "field": False,
        "box": {"x": 10 * number, "y": 20, "width": 50, "height": 20},
        "selector": f'[data-anka-play="{number}"]',
        "control": -1,
        "anc": -1,
    }
    base.update(extra)
    return base


def test_steps_are_checked_before_anything_runs():
    steps = play.parse(
        [{"action": "click", "target": "Save"}, {"action": "press", "text": "Enter"}]
    )
    assert [step.action for step in steps] == ["click", "press"]
    for bad, message in [
        ([], "non-empty"),
        ([{"action": "fly"}] * 1, "action must be"),
        ([{"action": "click"}], "needs a name"),
        ([{"action": "press", "text": "Copy"}], "press takes one of"),
        ([{"action": "choose", "target": "Country"}], "option text"),
        ([{"action": "expect", "target": "x", "expect": "maybe"}], "expect must be"),
        ([{"action": "expect", "expect": "value", "text": "a"}], "field name"),
        ([{"action": "expect", "expect": "count", "target": "x"}], "the number in count"),
        ([{"action": "click", "target": "x", "role": "wizard"}], "role must be"),
        ([{"action": "click", "target": "x", "nth": -1}], "cannot be negative"),
        ([{"action": "click", "target": "x", "nth": "two"}], "whole number"),
        ([{"action": "picture"}] * 16, "at most 15"),
    ]:
        with pytest.raises(play.PlayError, match=message):
            play.parse(bad)


def test_a_name_is_matched_exactly_before_partly_and_two_matches_are_refused():
    items = [item(0, "Save draft"), item(1, "Save"), item(2, "Cancel")]
    step = play.Step(action="click", target="save")
    assert play.pick(items, step)["id"] == 1
    partial = [item(0, "Save draft"), item(1, "Cancel")]
    assert play.pick(partial, play.Step(action="click", target="save"))["id"] == 0
    twins = [item(0, "Save"), item(1, "Save")]
    with pytest.raises(play.Refused) as refused:
        play.pick(twins, play.Step(action="click", target="Save"))
    text = str(refused.value)
    assert "2 elements are named Save" in text and '1. button "Save"' in text
    assert "2. button" in text and "nth" in text
    chosen = play.pick(twins, play.Step(action="click", target="Save", nth=2))
    assert chosen["id"] == 1
    with pytest.raises(play.Refused, match="there are 2 matches, not 3"):
        play.pick(twins, play.Step(action="click", target="Save", nth=3))


def test_a_missing_name_says_what_is_there_instead():
    items = [item(0, "Submit order"), item(1, "Cancel")]
    with pytest.raises(play.Refused) as refused:
        play.pick(items, play.Step(action="click", target="Sumbit order"))
    assert '"Submit order"' in str(refused.value)


def test_a_label_stands_for_its_field_and_a_text_inside_a_button_for_the_button():
    label = item(0, "Name", tag="label", role="", interactive=True, control=1)
    field = item(1, "Name", tag="input", role="textbox", interactive=True, field=True, value="")
    assert (
        play.pick([label, field], play.Step(action="type", target="Name"), fields=True)["id"] == 1
    )
    span = item(2, "Save", tag="span", role="", interactive=False, anc=3)
    button = item(3, "Save", tag="button")
    assert play.pick([span, button], play.Step(action="click", target="Save"))["id"] == 3


def test_a_non_field_is_refused_for_typing():
    with pytest.raises(play.Refused, match="not a field"):
        play.pick([item(0, "Go")], play.Step(action="type", target="Go"), fields=True)


@pytest.fixture
def form(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "form.html").write_text(
        "<!DOCTYPE html><html><head><title>Form</title></head><body>"
        '<label>Name <input id="who" placeholder="Your name"></label>'
        "<button id=\"save\" onclick=\"document.getElementById('msg').textContent='Saved ' + "
        "document.getElementById('who').value\">Save</button>"
        '<p id="msg"></p><button>Save</button><button>Save</button>'
        "</body></html>",
        encoding="utf-8",
    )
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    return root


def _turn(root):
    return TurnContext("auto", CheckpointStore(root, root.parent / "state").begin("test"))


@pytest.mark.skipif(BROWSER is None, reason="no Chrome, Chromium or Edge installed here")
async def test_a_real_page_is_played_and_twins_are_refused(form):
    box = Toolbox(form, AgentEvents())
    box.browser = BROWSER
    outcome = await box._use_page(
        {
            "path": "form.html",
            "steps": [
                {"action": "type", "target": "Name", "text": "Ada"},
                {"action": "click", "target": "Save", "nth": 1},
                {"action": "expect", "expect": "text", "target": "Saved Ada"},
                {"action": "click", "target": "Save"},
                {"action": "expect", "expect": "value", "target": "Name", "text": "Ada"},
            ],
        },
        _turn(form),
    )
    text = outcome.content
    assert '1. type "Ada" in Name: done' in text
    assert "2. click Save: done" in text
    assert "3. expect text Saved Ada: done" in text
    assert "4. click Save: failed" in text and "3 elements are named Save" in text
    assert "5. expect value Name: not tried" in text
    assert outcome.failed is True
    assert "Texts of the page" in text and "Form" in text
    assert "Texts of the page" in text and "Form" in text
    assert outcome.failed is True


@pytest.mark.skipif(BROWSER is None, reason="no Chrome, Chromium or Edge installed here")
async def test_a_step_that_fails_leaves_the_rest_not_tried(form):
    box = Toolbox(form, AgentEvents())
    box.browser = BROWSER
    outcome = await box._use_page(
        {
            "path": "form.html",
            "steps": [
                {"action": "click", "target": "Nothing here"},
                {"action": "expect", "expect": "text", "target": "Name"},
            ],
        },
        _turn(form),
    )
    assert "1. click Nothing here: failed" in outcome.content
    assert "What is there instead" in outcome.content
    assert "2. expect text Name: not tried" in outcome.content
    assert outcome.failed is True


async def test_the_tool_needs_a_browser_and_a_valid_plan(form):
    box = Toolbox(form, AgentEvents())
    with pytest.raises(ToolError, match="no browser"):
        await box._use_page({"path": "form.html", "steps": [{"action": "picture"}]}, _turn(form))
    box.browser = "/bin/sh"
    with pytest.raises(ToolError, match="action must be"):
        await box._use_page({"path": "form.html", "steps": [{"action": "fly"}]}, _turn(form))


def _steps(*items):
    return play.parse(list(items))


@pytest.mark.skipif(BROWSER is None, reason="no Chrome, Chromium or Edge installed here")
def test_a_covered_button_is_refused_and_the_cover_is_named(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "cover.html").write_text(
        "<!DOCTYPE html><html><body>"
        '<button id="go" style="width:200px;height:60px">Go</button>'
        '<div style="position:fixed;left:0;top:0;width:100vw;height:100vh;background:#0000"></div>'
        "</body></html>",
        encoding="utf-8",
    )
    url = (root / "cover.html").resolve().as_uri()
    inside = project_inside_for(root)
    report = play.perform(
        BROWSER,
        url,
        800,
        inside,
        _steps({"action": "click", "target": "Go"}),
        {},
        threading.Event(),
    )
    assert report.outcomes and not report.outcomes[0].done
    assert "covered by div" in report.outcomes[0].text


@pytest.mark.skipif(BROWSER is None, reason="no Chrome, Chromium or Edge installed here")
def test_late_text_and_a_slow_request_are_waited_for(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "late.html").write_text(
        "<!DOCTYPE html><html><head><title>Late</title></head><body>"
        '<button onclick="load()">Load</button><p id="out"></p>'
        "<script>setTimeout(() => { document.body.insertAdjacentHTML('beforeend', "
        "'<p>Arrived later</p>') }, 400);"
        "async function load() { const r = await fetch('/slow'); "
        "document.getElementById('out').textContent = await r.text(); }</script>"
        "</body></html>",
        encoding="utf-8",
    )
    served = threading.Event()

    page = (root / "late.html").read_bytes()

    class Slow(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/":
                body, kind = page, "text/html"
            else:
                time.sleep(0.6)
                body, kind = b"slow answer", "text/plain"
                served.set()
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Slow)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        steps = _steps(
            {"action": "wait_for", "text": "Arrived later"},
            {"action": "click", "target": "Load"},
            {"action": "expect", "expect": "text", "target": "slow answer"},
        )
        report = play.perform(
            BROWSER,
            f"http://127.0.0.1:{server.server_port}/",
            800,
            project_inside_for(root),
            steps,
            {},
            threading.Event(),
        )
    finally:
        server.shutdown()
        server.server_close()
    assert served.is_set()
    assert [item.done for item in report.outcomes] == [True, True, True], report.outcomes
    assert "Arrived later" in report.outcomes[0].text


@pytest.mark.skipif(BROWSER is None, reason="no Chrome, Chromium or Edge installed here")
def test_a_typed_value_replaces_the_old_one_and_enter_submits(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "search.html").write_text(
        "<!DOCTYPE html><html><head><title>Search</title></head><body>"
        "<form onsubmit=\"document.getElementById('r').textContent='Searched ' + "
        'this.q.value; return false">'
        '<input name="q" aria-label="Search" value="old words"></form>'
        '<p id="r"></p></body></html>',
        encoding="utf-8",
    )
    report = play.perform(
        BROWSER,
        (root / "search.html").resolve().as_uri(),
        800,
        project_inside_for(root),
        _steps(
            {"action": "type", "target": "Search", "text": "new"},
            {"action": "press", "text": "Enter"},
            {"action": "expect", "expect": "text", "target": "Searched new"},
            {"action": "expect", "expect": "value", "target": "Search", "text": "new"},
        ),
        {},
        threading.Event(),
    )
    assert [item.done for item in report.outcomes] == [True, True, True, True], report.outcomes


def project_inside_for(root):
    from anka.agent.tools import Toolbox

    return Toolbox(root, AgentEvents()).inside_project


class Asking(AgentEvents):
    """Answers the questions it is asked, and keeps them."""

    def __init__(self, allowed):
        self.allowed = allowed
        self.asked = []

    async def approve(self, request):
        self.asked.append(request)
        return Decision(allowed=self.allowed)


@pytest.fixture
def served(form):
    server = http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0),
        functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(form)),
    )
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


def _mode(root, mode):
    return TurnContext(mode, CheckpointStore(root, root.parent / "state").begin("test"))


@pytest.mark.skipif(BROWSER is None, reason="no Chrome, Chromium or Edge installed here")
async def test_plan_and_unattended_runs_only_look_at_a_page(form):
    box = Toolbox(form, AgentEvents())
    box.browser = BROWSER
    acting = {"path": "form.html", "steps": [{"action": "click", "target": "Save", "nth": 1}]}
    for mode in ("plan", "unattended"):
        with pytest.raises(ToolError, match="only looked at|nobody is there"):
            await box._use_page(acting, _mode(form, mode))
    looking = {
        "path": "form.html",
        "steps": [{"action": "expect", "expect": "text", "target": "Save"}],
    }
    outcome = await box._use_page(looking, _mode(form, "plan"))
    assert "expect text Save: done" in outcome.content


@pytest.mark.skipif(BROWSER is None, reason="no Chrome, Chromium or Edge installed here")
async def test_asking_mode_asks_once_for_a_dev_server_page_and_a_declined_one_is_not_clicked(
    form, served
):
    acting = {
        "path": f"{served}/form.html",
        "steps": [{"action": "click", "target": "Save", "nth": 1}],
    }
    box = Toolbox(form, Asking(allowed=False))
    box.browser = BROWSER
    outcome = await box._use_page(acting, _mode(form, "ask"))
    assert outcome.declined and len(box.events.asked) == 1

    box = Toolbox(form, Asking(allowed=True))
    box.browser = BROWSER
    await box._use_page(acting, _mode(form, "ask"))
    outcome = await box._use_page(acting, _mode(form, "ask"))
    asked = [item.title for item in box.events.asked if item.title.startswith("Click")]
    assert asked == ["Click and type on 127.0.0.1?"]
    assert "click Save: done" in outcome.content


@pytest.mark.skipif(BROWSER is None, reason="no Chrome, Chromium or Edge installed here")
async def test_auto_mode_acts_on_a_project_page_without_asking(form):
    box = Toolbox(form, Asking(allowed=False))
    box.browser = BROWSER
    outcome = await box._use_page(
        {"path": "form.html", "steps": [{"action": "click", "target": "Save", "nth": 1}]},
        _mode(form, "auto"),
    )
    assert box.events.asked == []
    assert "click Save: done" in outcome.content


@pytest.mark.skipif(BROWSER is None, reason="no Chrome, Chromium or Edge installed here")
async def test_a_password_is_typed_only_on_this_computer_and_its_value_is_never_read(form, served):
    (form / "login.html").write_text(
        "<!DOCTYPE html><html><head><title>Login</title></head><body>"
        '<label>Secret <input type="password" value="typed-earlier"></label>'
        '<input type="file" aria-label="Upload">'
        '<script>alert("Heads up");</script></body></html>',
        encoding="utf-8",
    )
    box = Toolbox(form, Asking(allowed=True))
    box.browser = BROWSER
    outcome = await box._use_page(
        {
            "path": "login.html",
            "steps": [{"action": "type", "target": "Secret", "text": "made-up-1"}],
        },
        _mode(form, "auto"),
    )
    text = outcome.content
    assert "a password is not typed on a page that is not on this computer" in text
    assert "made-up-1" not in text
    # A step that fails stops the rest: each check runs in a run of its own here.
    outcome = await box._use_page(
        {
            "path": "login.html",
            "steps": [{"action": "expect", "expect": "value", "target": "Secret", "text": "x"}],
        },
        _mode(form, "auto"),
    )
    assert "the value of a password field is not read" in outcome.content
    outcome = await box._use_page(
        {"path": "login.html", "steps": [{"action": "click", "target": "Upload"}]},
        _mode(form, "auto"),
    )
    text = outcome.content
    assert "uploads are not done" in text
    assert "alert dismissed: Heads up" in text
    assert "typed-earlier" not in text
    outcome = await box._use_page(
        {
            "path": f"{served}/login.html",
            "steps": [{"action": "type", "target": "Secret", "text": "made-up-1"}],
        },
        _mode(form, "auto"),
    )
    assert "typed a value in a password field of a page on this computer" in outcome.content
    assert "made-up-1" not in outcome.content


@pytest.fixture
def busy(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "busy.html").write_text(
        "<!DOCTYPE html><html><head><title>Busy</title></head><body>"
        "<button onclick=\"document.getElementById('list').insertAdjacentHTML('beforeend', "
        "'<li>Item ' + (document.querySelectorAll('li').length + 1) + '</li>')\">Add</button>"
        '<ul id="list"></ul>'
        '<button onclick="null.explode()">Boom</button>'
        "<button aria-expanded=\"false\" onclick=\"this.setAttribute('aria-expanded', 'true'); "
        "document.getElementById('menu').hidden = false\">Menu</button>"
        '<ul id="menu" hidden><li role="menuitem" onclick="document.body.insertAdjacentText('
        "'beforeend', ' Settings opened')\">Settings</li></ul>"
        "</body></html>",
        encoding="utf-8",
    )
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    return root


@pytest.mark.skipif(BROWSER is None, reason="no Chrome, Chromium or Edge installed here")
def test_a_list_that_grows_is_counted_and_a_menu_opens_under_its_button(busy):
    steps = play.parse(
        [
            {"action": "click", "target": "Add"},
            {"action": "click", "target": "Add"},
            {"action": "expect", "expect": "count", "target": "Item", "count": 2},
            {"action": "click", "target": "Menu"},
            {"action": "click", "target": "Settings"},
            {"action": "expect", "expect": "text", "target": "Settings opened"},
        ]
    )
    report = play.perform(
        BROWSER,
        (busy / "busy.html").resolve().as_uri(),
        800,
        project_inside_for(busy),
        steps,
        {},
        threading.Event(),
    )
    assert [item.done for item in report.outcomes] == [True] * 6, report.outcomes
    assert report.outcomes[2].text == "2 found"


@pytest.mark.skipif(BROWSER is None, reason="no Chrome, Chromium or Edge installed here")
def test_a_script_error_on_click_is_reported_with_the_step(busy):
    report = play.perform(
        BROWSER,
        (busy / "busy.html").resolve().as_uri(),
        800,
        project_inside_for(busy),
        play.parse([{"action": "click", "target": "Boom"}]),
        {},
        threading.Event(),
    )
    outcome = report.outcomes[0]
    assert outcome.done is True
    assert any("script error" in item for item in outcome.problems), outcome.problems


@pytest.mark.skipif(BROWSER is None, reason="no Chrome, Chromium or Edge installed here")
async def test_the_first_use_of_a_localhost_page_asks_once_for_clicks(form, served):
    acting = {
        "path": f"{served}/form.html",
        "steps": [{"action": "click", "target": "Save", "nth": 1}],
    }
    box = Toolbox(form, Asking(allowed=True))
    box.browser = BROWSER
    outcome = await box._use_page(acting, _mode(form, "ask"))
    assert "click Save: done" in outcome.content
    assert [item.title for item in box.events.asked] == ["Click and type on 127.0.0.1?"]


FRAMED = (
    '<!DOCTYPE html><html><head><meta charset="utf-8"><title>Framed</title></head><body><h1>Shop</h1>'
    '<iframe src="inner.html" title="Admin"></iframe>'
    '<iframe src="https://example.org/far.html" title="Far"></iframe>'
    "</body></html>"
)
INNER = (
    '<!DOCTYPE html><html><head><meta charset="utf-8"><title>Inner</title></head><body>'
    "<button onclick=\"if (confirm('Silinsin mi?')) this.textContent = 'Silindi'\">Sil</button>"
    "<button onclick=\"prompt('Adı?')\">Ad</button>"
    "</body></html>"
)


@pytest.mark.skipif(BROWSER is None, reason="no Chrome, Chromium or Edge installed here")
async def test_a_confirm_in_a_frame_is_worked_through_by_its_steps(form, served):
    (form / "framed.html").write_text(FRAMED, encoding="utf-8")
    (form / "inner.html").write_text(INNER, encoding="utf-8")
    box = Toolbox(form, Asking(allowed=True))
    box.browser = BROWSER
    outcome = await box._use_page(
        {
            # An address on this computer: a frame of the same site is the same origin there.
            "path": f"{served}/framed.html",
            "steps": [
                {"action": "click", "target": "Sil"},
                {"action": "answer", "accept": True},
                {"action": "expect", "expect": "text", "target": "Silindi"},
            ],
        },
        _mode(form, "auto"),
    )
    text = outcome.content
    assert "click Sil: done" in text, text
    assert "answered" in text and "with OK" in text, text
    assert "Silindi is on the page" in text, text


@pytest.mark.skipif(BROWSER is None, reason="no Chrome, Chromium or Edge installed here")
async def test_a_frame_of_another_site_first_does_not_shift_what_is_pressed(form, served):
    first = FRAMED.replace(
        '<iframe src="inner.html"',
        '<iframe src="https://example.org/ad.html" title="Ad"></iframe><iframe src="inner.html"',
    )
    (form / "framed.html").write_text(first, encoding="utf-8")
    (form / "inner.html").write_text(INNER, encoding="utf-8")
    box = Toolbox(form, Asking(allowed=True))
    box.browser = BROWSER
    outcome = await box._use_page(
        {
            "path": f"{served}/framed.html",
            "steps": [
                {"action": "click", "target": "Sil"},
                {"action": "answer", "accept": True, "target": "silinsin"},
                {"action": "click", "target": "Ad"},
                {"action": "answer", "accept": True, "target": "Silinsin"},
            ],
        },
        _mode(form, "auto"),
    )
    text = outcome.content
    assert 'answered "Silinsin mi?" with OK' in text, text
    assert 'the page asks something else: "Adı?". Not agreed to' in text, text


@pytest.mark.skipif(BROWSER is None, reason="no Chrome, Chromium or Edge installed here")
async def test_a_question_nobody_answers_waits_for_the_next_call_and_nothing_hangs(form, served):
    (form / "framed.html").write_text(FRAMED, encoding="utf-8")
    (form / "inner.html").write_text(INNER, encoding="utf-8")
    box = Toolbox(form, Asking(allowed=True))
    box.browser = BROWSER
    outcome = await box._use_page(
        {
            "path": f"{served}/framed.html",
            "steps": [
                {"action": "click", "target": "Ad"},
                {"action": "expect", "expect": "text", "target": "Shop"},
            ],
        },
        _mode(form, "auto"),
    )
    text = outcome.content
    assert 'The page asks: "Adı?"' in text, text
    # The page is kept open: the question waits for the next call's answer step, it is not dismissed.
    assert 'The page asks "Adı?". It waits' in text, text
    assert "dismissed" not in text, text
    box.close()


@pytest.mark.skipif(BROWSER is None, reason="no Chrome, Chromium or Edge installed here")
async def test_a_frame_of_another_site_is_named_and_not_pressed(form, served):
    (form / "framed.html").write_text(FRAMED, encoding="utf-8")
    (form / "inner.html").write_text(INNER, encoding="utf-8")
    box = Toolbox(form, Asking(allowed=True))
    box.browser = BROWSER
    outcome = await box._use_page(
        {
            "path": f"{served}/framed.html",
            "steps": [{"action": "click", "target": "another site"}],
        },
        _mode(form, "auto"),
    )
    # The frame's address is named as one that is not on this computer, and nothing in it is pressed.
    assert "a frame of another site, not used: https://example.org/far.html" in outcome.content
    assert "is disabled" in outcome.content, outcome.content
