"""use_page: steps a person takes on a page, names found the way a person names them."""

import subprocess

import pytest

from anka.agent import AgentEvents, pages, play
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
    assert "5. expect value Name: done" in text
    assert "Texts of the page" in text and "Form" in text
    assert outcome.failed is True


@pytest.mark.skipif(BROWSER is None, reason="no Chrome, Chromium or Edge installed here")
async def test_a_step_that_fails_does_not_stop_the_rest(form):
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
    assert "2. expect text Name: done" in outcome.content


async def test_the_tool_needs_a_browser_and_a_valid_plan(form):
    box = Toolbox(form, AgentEvents())
    with pytest.raises(ToolError, match="no browser"):
        await box._use_page({"path": "form.html", "steps": [{"action": "picture"}]}, _turn(form))
    box.browser = "/bin/sh"
    with pytest.raises(ToolError, match="action must be"):
        await box._use_page({"path": "form.html", "steps": [{"action": "fly"}]}, _turn(form))
