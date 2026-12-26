"""Kept page tests in a turn: which run, what they say, and that they run once a turn ends."""

from types import SimpleNamespace

import pytest

from anka.agent import AgentEvents, play
from anka.agent.tools import Toolbox, TurnContext
from anka.execution.checkpoint import CheckpointStore
from tests.unit.test_play_check import BROWSER, FORM

CLICK_SAVE = [
    {"action": "click", "target": "Save"},
    {"action": "expect", "expect": "text", "target": "Saved"},
]


class Recording(AgentEvents):
    def __init__(self):
        self.shown = []

    def kept_tests(self, results):
        self.shown.append(list(results))


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "form.html").write_text(FORM, encoding="utf-8")
    return root


def _turn(root, mode="auto"):
    return TurnContext(mode, CheckpointStore(root, root.parent / "state").begin("test"))


def _from_another_copy(root, name):
    """A test as another copy of the project would have it: the file is there, not saved here."""
    play.save(root, name, "form.html", 800, play.parse(CLICK_SAVE))
    play._trust_change(lambda body: body.get("made", {}).pop(play._key(root), None))


def test_a_test_from_another_copy_waits_until_the_user_runs_it_by_hand(project):
    _from_another_copy(project, "from-elsewhere")
    saved = play.load(project, "from-elsewhere")
    why = play.not_run(project, saved, server=True)
    assert "another copy" in why and "anka play" in why
    play.agree(project)
    assert play.not_run(project, saved, server=True) == ""


def test_a_test_whose_file_was_changed_since_it_was_saved_is_not_trusted(project):
    play.save(project, "edited", "form.html", 800, play.parse(CLICK_SAVE))
    saved = play.load(project, "edited")
    assert play.not_run(project, saved, server=False) == ""
    path = project / ".anka" / "plays" / "edited.json"
    path.write_text(path.read_text(encoding="utf-8").replace("Save", "Delete"), encoding="utf-8")
    assert "another copy" in play.not_run(project, play.load(project, "edited"), server=False)


def test_a_page_on_this_computer_needs_the_project_server_to_run(project):
    play.save(project, "dev", "http://localhost:8123/form.html", 800, play.parse(CLICK_SAVE))
    saved = play.load(project, "dev")
    assert play.not_run(project, saved, server=False) == "no server"
    assert play.not_run(project, saved, server=True) == ""


def test_an_address_that_is_not_on_this_computer_never_runs(project):
    play.save(project, "outside", "https://example.com/form.html", 800, play.parse(CLICK_SAVE))
    assert (
        play.not_run(project, play.load(project, "outside"), server=True) == "not on this computer"
    )


async def test_the_kept_results_come_as_shown_text_and_with_their_reasons(project):
    play.save(project, "dev", "http://localhost:8123/form.html", 800, play.parse(CLICK_SAVE))
    box = Toolbox(project, Recording())
    box.browser = "/bin/sh"
    results = await box.run_kept_tests()
    assert [(item.name, item.status, item.shown()) for item in results] == [
        ("dev", "not run", "no server")
    ]
    box.programs = SimpleNamespace(running=lambda: [object()])
    results = await box.run_kept_tests()
    assert results[0].status == "failed"  # Run now: the page is not on localhost here.
    assert results[0].as_dict()["status"] == "failed"


def test_the_english_is_kept_for_the_model_and_the_person_sees_the_translation(monkeypatch):
    from anka.cli import language

    monkeypatch.setattr(language._Current, "code", "tr")
    said = play.Step(action="click", target="Save").said()
    assert said == "click Save" and isinstance(said, str)  # What the model reads: English.
    assert said.shown() == "Save öğesine tıkla"
    assert play.Say("no server").shown() == "sunucu yok"


@pytest.mark.skipif(BROWSER is None, reason="no Chrome, Chromium or Edge installed here")
async def test_a_turn_that_changed_a_page_shows_the_kept_results_once(project):
    from tests.scripted import MODEL, call
    from tests.unit.test_agent import make

    play.save(project, "saving", "form.html", 800, play.parse(CLICK_SAVE))
    agent, gateway, events = make(
        project,
        call("write_file", path="other.html", content="<p>x</p>"),
        "Written.",
    )
    agent.toolbox.browser = BROWSER
    runs = []
    original = agent.toolbox.run_kept_tests

    async def counted():
        runs.append(1)
        return await original()

    agent.toolbox.run_kept_tests = counted
    report = await agent.run("Add a page.", model=MODEL, mode="auto")
    assert len(runs) == 1
    assert report.text == "Written."
