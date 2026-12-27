# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Every applied version of a page is kept and can come back; refused or failed changes keep nothing."""

from pathlib import Path

import pytest

from anka.agent import AgentEvents, page_versions
from anka.agent.tools import Toolbox, TurnContext
from anka.execution.checkpoint import CheckpointStore
from anka.models.adapters.chat_format import tool_call
from tests.unit.test_agent import project  # noqa: F401 (fixture)


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    """The versions go to a folder of this test, never to the real Anka folder."""
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "anka-home"))
    return tmp_path / "anka-home"


def _turn(root: Path, mode: str = "auto") -> TurnContext:
    return TurnContext(mode, CheckpointStore(root, root.parent / "state").begin("test"))


async def _write(root: Path, path: str, text: str, mode: str = "auto"):
    """A write as the model makes it: read the file first when it exists, then write it whole."""
    box = Toolbox(root, AgentEvents())
    turn = _turn(root, mode)
    if (root / path).is_file():
        await box.call(tool_call("read_file", {"path": path}), turn)
    return await box.call(tool_call("write_file", {"path": path, "content": text}), turn)


def _texts(root: Path, path: str):
    return [
        page_versions.read(root, path, item["number"]).decode("utf-8").strip()
        for item in page_versions.history(root, path)
    ]


async def test_every_applied_version_of_a_page_is_kept(project):  # noqa: F811
    for text in ("<h1>one</h1>", "<h1>two</h1>", "<h1>three</h1>"):
        outcome = await _write(project, "index.html", text)
        assert not outcome.failed
    assert _texts(project, "index.html") == ["<h1>one</h1>", "<h1>two</h1>", "<h1>three</h1>"]
    assert [item["number"] for item in page_versions.history(project, "index.html")] == [1, 2, 3]


async def test_the_first_change_keeps_what_was_there_before(project):  # noqa: F811
    (project / "page.html").write_text("<p>original</p>", encoding="utf-8")
    await _write(project, "page.html", "<p>changed</p>")
    assert _texts(project, "page.html") == ["<p>original</p>", "<p>changed</p>"]


async def test_other_files_keep_no_versions(project):  # noqa: F811
    await _write(project, "notes.txt", "a")
    await _write(project, "notes.txt", "b")
    assert page_versions.history(project, "notes.txt") == []


async def test_a_refused_change_keeps_nothing(project):  # noqa: F811
    outcome = await _write(project, "index.html", "<p>no</p>", mode="plan")
    assert outcome.failed
    assert page_versions.history(project, "index.html") == []
    assert not (project / "index.html").exists()


async def test_putting_a_version_back_is_an_ordinary_edit(project):  # noqa: F811
    await _write(project, "index.html", "<p>first</p>")
    await _write(project, "index.html", "<p>second</p>")
    box = Toolbox(project, AgentEvents())
    text = page_versions.read(project, "index.html", 1).decode("utf-8")
    await box.restore_page("index.html", text, _turn(project))
    assert (project / "index.html").read_text(encoding="utf-8").strip() == "<p>first</p>"
    assert (
        _texts(project, "index.html")[-1] == "<p>first</p>"
    )  # The restored text is a version too.


async def test_a_damaged_version_is_not_given_back(project, home):  # noqa: F811
    await _write(project, "index.html", "<p>one</p>")
    await _write(project, "index.html", "<p>two</p>")
    folder = next((home / "page-versions").iterdir())
    (folder / "00001.bin").write_bytes(b"<p>tampered</p>")
    assert page_versions.read(project, "index.html", 1) is None
    assert page_versions.read(project, "index.html", 2).strip() == b"<p>two</p>"


def test_identical_text_is_not_kept_twice(project):  # noqa: F811
    page_versions.record(project, "a.html", None, b"x")
    assert page_versions.record(project, "a.html", b"x", b"x") is False
    assert len(page_versions.history(project, "a.html")) == 1


def test_deletions_and_huge_pages_are_not_kept(project):  # noqa: F811
    assert page_versions.record(project, "a.html", b"x", None) is False
    big = b"a" * (page_versions.MAX_BYTES + 1)
    assert page_versions.record(project, "a.html", None, big) is False
    assert page_versions.history(project, "a.html") == []


def test_projects_keep_their_own_versions(tmp_path):
    one, two = tmp_path / "one", tmp_path / "two"
    one.mkdir()
    two.mkdir()
    page_versions.record(one, "index.html", None, b"1")
    assert page_versions.history(two, "index.html") == []


async def test_a_failure_to_keep_does_not_stop_the_change(project, monkeypatch):  # noqa: F811
    """The change is applied; the lost history is said to the console, not hidden."""

    def broken(*_args):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(page_versions, "record", broken)
    outcome = await _write(project, "index.html", "<p>kept anyway</p>")
    assert not outcome.failed
    assert (project / "index.html").read_text(encoding="utf-8").strip() == "<p>kept anyway</p>"


async def test_an_interrupted_write_leaves_the_old_history_whole(project, monkeypatch):  # noqa: F811
    await _write(project, "index.html", "<p>one</p>")
    real = page_versions.atomic_write

    def stop_before_index(target, data):
        if target.name == "index.json":
            raise KeyboardInterrupt  # As a killed process would stop here.
        real(target, data)

    monkeypatch.setattr(page_versions, "atomic_write", stop_before_index)
    with pytest.raises(KeyboardInterrupt):
        page_versions.record(project, "index.html", b"<p>one</p>", b"<p>two</p>")
    # The index still names only what was whole; the new file is not named, so it is not offered.
    assert _texts(project, "index.html") == ["<p>one</p>"]
    assert page_versions.read(project, "index.html", 2) is None
