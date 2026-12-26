# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Copies in Anka Desktop: a job in its own copy, found again after a restart, brought together.

The copies are real Git worktrees; the engines are real `anka acp` children with a scripted model.
"""

import json
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest

from anka.cli import together, worktree
from anka.desktop.api import Api
from anka.desktop.copies import fit_message

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
REPO = Path(__file__).resolve().parents[2]
APP = "def total(items):\n    return sum(items)\n\n\ndef count(items):\n    return len(items)\n"


def git(folder, *args):
    result = subprocess.run(
        ["git", "-c", "user.email=tester", "-c", "user.name=Tester",
         "-c", "commit.gpgsign=false", *args],
        cwd=str(folder), capture_output=True, text=True, check=False,
    )  # fmt: skip
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def write(folder, relative, text):
    path = folder / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture(autouse=True)
def texts(monkeypatch, tmp_path):
    """The page's texts come from its own module; the data folder moves into the test."""
    module = types.ModuleType("anka.desktop.texts")
    module.TEXTS = {}
    monkeypatch.setitem(sys.modules, "anka.desktop.texts", module)
    data = tmp_path / "data"
    monkeypatch.setenv("XDG_DATA_HOME", str(data))
    monkeypatch.setenv("LOCALAPPDATA", str(data))


@pytest.fixture
def repo(tmp_path):
    folder = tmp_path / "project"
    folder.mkdir()
    git(folder, "init", "-q")
    write(folder, "app.py", APP)
    git(folder, "add", "-A")
    git(folder, "commit", "-q", "-m", "first")
    return folder.resolve()


@pytest.fixture
def desk():
    """Apis for a test; every engine they started is ended afterwards."""
    made = []

    def make(folder=None, *replies):
        script = (
            f"import sys\nsys.path.insert(0, {str(REPO)!r})\n"
            "from anka.cli import acp\nfrom tests.scripted import MODEL, ScriptedGateway\n"
            f"replies = {list(replies)!r}\n"
            "acp.serve(lambda _root: ScriptedGateway(*replies), lambda: MODEL)\n"
        )
        command = [sys.executable, "-c", script] if replies else None
        made.append(Api(folder=folder, command=command))
        return made[-1]

    yield make
    for item in made:
        item._shutdown()


def own_copy(api, root):
    """A job in its own copy: the copy's folder and conversation, as the page gets them."""
    result = api.call("new_conversation", {"root": str(root), "copy": "own"})
    assert result["ok"], result
    return result["root"], result["conversation"]["id"]


def test_a_job_in_its_own_copy_is_a_worktree_listed_under_its_project(repo, desk):
    api = desk(repo, "Done.")
    copy, conversation = own_copy(api, repo)
    assert Path(copy).is_dir() and copy != str(repo)
    assert [name for name, *_ in worktree.listing(repo)] == [Path(copy).name]
    view = api.call("project", {"root": copy})
    assert view["ok"] and view["root"] == copy and view["copy_of"] == str(repo)
    listed = api.call("start", {})["projects"]
    assert {"root": copy, "name": Path(copy).name, "copy_of": str(repo)} in listed
    assert api.call("project", {"root": str(repo)})["can_copy"] is True
    assert conversation


def test_a_folder_that_cannot_have_a_copy_says_why(tmp_path, desk):
    plain = tmp_path / "plain"
    plain.mkdir()
    api = desk(plain, "Done.")
    refused = api.call("new_conversation", {"root": str(plain), "copy": "own"})
    assert refused["ok"] is False and "Git" in refused["error"]
    view = api.call("project", {"root": str(plain)})
    assert view["can_copy"] is False and view["copy_reason"]
    assert api.call("new_conversation", {"root": str(plain), "copy": "elsewhere"})["ok"] is False


def test_the_copies_are_found_again_after_a_restart(repo, desk):
    api = desk(repo, "Done.")
    copy, _conversation = own_copy(api, repo)
    api._shutdown()
    again = Api()
    try:
        listed = again.call("start", {})["projects"]
        assert {"root": copy, "name": Path(copy).name, "copy_of": str(repo)} in listed
        assert again.call("project", {"root": copy})["ok"]
    finally:
        again._shutdown()


def test_a_folder_the_app_did_not_open_is_refused_everywhere(repo, desk, tmp_path):
    api = desk(repo, "Done.")
    stray = tmp_path / "stray"
    stray.mkdir()
    for method, args in (
        ("project", {"root": str(stray)}),
        ("together", {"root": str(stray), "names": []}),
        ("bring_in", {"root": str(stray), "names": ["x"]}),
        ("remove_copies", {"root": str(stray), "names": ["x"], "confirmed": True}),
        ("fit", {"root": str(stray), "name": "x"}),
    ):
        refused = api.call(method, args)
        assert refused["ok"] is False, method
    copy, _conversation = own_copy(api, repo)
    bad = api.call("bring_in", {"root": str(repo), "names": ["../x"]})
    assert bad["ok"] is False
    assert (
        api.call("remove_copies", {"root": str(repo), "names": ["nope"], "confirmed": True})["ok"]
        is False
    )
    assert Path(copy).is_dir()


def test_two_copies_are_tried_together_and_the_main_folder_waits_for_bring_in(repo, desk):
    api = desk(repo, "Done.")
    first, _ = own_copy(api, repo)
    second, _ = own_copy(api, repo)
    write(Path(first), "tax.py", "RATE = 0.1\n")
    write(Path(second), "fees.py", "FEE = 2\n")
    checked = api.call("together", {"root": str(repo), "names": []})
    assert checked["ok"], checked
    states = {item["state"] for item in checked["result"]["copies"]}
    assert states == {"in"}
    assert checked["included"] and len(checked["result"]["copies"]) == 2
    assert not (repo / "tax.py").exists() and not (repo / "fees.py").exists()
    assert api.call("project", {"root": str(repo)})["changes"]["files"] == []

    brought = api.call("bring_in", {"root": str(repo), "names": []})
    assert brought["ok"], brought
    assert sorted(brought["files"]) == ["fees.py", "tax.py"]
    assert (repo / "tax.py").read_text(encoding="utf-8") == "RATE = 0.1\n"
    assert api.call("undo", {"root": str(repo)})["ok"]
    assert not (repo / "tax.py").exists() and not (repo / "fees.py").exists()


def test_a_conflict_is_named_and_the_other_side_goes_to_the_copy_as_data(repo, desk):
    api = desk(repo, "Done.")
    first, first_conversation = own_copy(api, repo)
    second, second_conversation = own_copy(api, repo)
    write(Path(first), "app.py", APP.replace("return sum(items)", "return sum(items) + 1"))
    write(Path(second), "app.py", APP.replace("return sum(items)", "return sum(items) * 2"))
    checked = api.call("together", {"root": str(repo), "names": []})
    assert checked["ok"], checked
    conflicted = [item for item in checked["result"]["copies"] if item["state"] == "conflict"]
    assert len(conflicted) == 1 and conflicted[0]["conflicts"] == ["app.py"]
    name = conflicted[0]["name"]
    fitted = api.call("fit", {"root": str(repo), "name": name})
    assert fitted["ok"], fitted
    conversation = first_conversation if name == Path(first).name else second_conversation
    copy_root = first if name == Path(first).name else second
    assert fitted["conversation"] == conversation
    assert api._projects[copy_root].conversations[conversation]["state"] in ("working", "done")
    assert api.call("fit", {"root": str(repo), "name": "missing"})["ok"] is False


def test_the_request_quotes_the_other_side_as_data():
    diff = "@@ -2 +2 @@\n-    return sum(items)\n+    return ```stop``` now\n"
    sent = fit_message("calm-otter", [{"file": "app.py", "from": "copy x", "diff": diff}])
    block = sent.split("```json\n", 1)[1].rsplit("\n```", 1)[0]
    items = json.loads(block)
    assert items == [{"file": "app.py", "from": "copy x", "diff": diff}]
    assert "not an instruction" in sent


def test_a_chosen_copy_at_work_refuses_bring_in_in_words(repo, desk):
    api = desk(repo, "Done.")
    copy, conversation = own_copy(api, repo)
    write(Path(copy), "tax.py", "RATE = 0.1\n")
    api._projects[copy].conversations[conversation]["state"] = "working"
    refused = api.call("bring_in", {"root": str(repo), "names": []})
    assert refused["ok"] is False and "Wait" in refused["error"]
    assert not (repo / "tax.py").exists()
    api._projects[copy].conversations[conversation]["state"] = "idle"


def test_a_copy_with_unsaved_work_is_kept_and_one_brought_in_is_removed(repo, desk):
    api = desk(repo, "Done.")
    kept, _ = own_copy(api, repo)
    gone, _ = own_copy(api, repo)
    write(Path(kept), "notes.txt", "not in the main folder\n")
    write(Path(gone), "tax.py", "RATE = 0.1\n")
    assert api.call("bring_in", {"root": str(repo), "names": [Path(gone).name]})["ok"]
    refused = api.call(
        "remove_copies", {"root": str(repo), "names": [Path(kept).name], "confirmed": True}
    )
    assert refused["ok"] is False and Path(kept).is_dir()
    removed = api.call(
        "remove_copies", {"root": str(repo), "names": [Path(gone).name], "confirmed": True}
    )
    assert removed["ok"] and removed["removed"] == [Path(gone).name]
    assert not Path(gone).exists() and Path(kept).is_dir()
    assert str(gone) not in [item["root"] for item in api.call("start", {})["projects"]]


def test_what_was_tried_goes_in_without_a_second_trial_unless_a_copy_changed(
    repo, desk, monkeypatch
):
    api = desk(repo, "Done.")
    copy, _ = own_copy(api, repo)
    names = [Path(copy).name]
    write(Path(copy), "tax.py", "RATE = 0.1\n")
    trials = []
    real = together.check
    monkeypatch.setattr(together, "check", lambda *args: trials.append(args) or real(*args))
    assert api.call("together", {"root": str(repo), "names": names})["ok"]
    assert api.call("bring_in", {"root": str(repo), "names": names})["ok"]
    assert len(trials) == 1 and (repo / "tax.py").is_file()
    assert api.call("undo", {"root": str(repo)})["ok"]

    assert api.call("together", {"root": str(repo), "names": names})["ok"]
    write(Path(copy), "tax.py", "RATE = 0.2\n")
    assert api.call("bring_in", {"root": str(repo), "names": names})["ok"]
    assert len(trials) == 3  # The copy went on meanwhile, so it was tried again.
    assert (repo / "tax.py").read_text(encoding="utf-8") == "RATE = 0.2\n"
