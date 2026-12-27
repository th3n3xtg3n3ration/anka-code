# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Live pages on GitHub Pages: what is shown, the yes, the branch, and taking the page down."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from anka.execution import publish


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "anka-home"))
    monkeypatch.setattr(publish.hidden, "known_values", lambda: [])
    return tmp_path


class Gh:
    """Stands in for git and gh: records each call with its folder; some calls can be made to fail.

    ``answers`` maps a text found in a command to (exit code, error text).
    """

    def __init__(self, fail: str = "", answers: dict | None = None) -> None:
        self.calls = []
        self.cwds = []
        self.answers = dict(answers or {})
        if fail:
            self.answers[fail] = (1, "")

    def __call__(self, argv, capture_output=None, env=None, cwd=None, timeout=None, check=None):
        self.calls.append(list(argv))
        self.cwds.append(cwd)
        text = " ".join(argv)
        code, err = 0, ""
        for key, (bad_code, bad_err) in self.answers.items():
            if key in text:
                code, err = bad_code, bad_err
        out = b""
        if "ls-files" in text and cwd:  # What git would list: the files written in the folder.
            names = [p.relative_to(cwd).as_posix() for p in Path(cwd).rglob("*") if p.is_file()]
            out = "\n".join(n for n in names if not n.startswith(".git/")).encode()
        return subprocess.CompletedProcess(argv, code, out, err.encode())


def _folder(tmp_path: Path) -> Path:
    folder = tmp_path / "site"
    (folder / "css").mkdir(parents=True)
    (folder / "index.html").write_text("<h1>hi</h1>", encoding="utf-8")
    (folder / "css" / "site.css").write_text("h1{}", encoding="utf-8")
    (folder / ".env").write_text("TOKEN=x", encoding="utf-8")
    (folder / "id_rsa").write_text("x", encoding="utf-8")
    (folder / "link.html").symlink_to(folder / "index.html")
    return folder


def test_the_folder_is_read_once_and_keys_are_kept_back(home, monkeypatch):
    folder = _folder(home)
    monkeypatch.setattr(publish.hidden, "known_values", lambda: ["SECRET-KEY-99"])
    (folder / "data.txt").write_text("SECRET-KEY-99", encoding="utf-8")
    site = publish.survey(folder)
    assert [name for name, _ in site.files] == ["css/site.css", "index.html"]
    assert site.skipped == {"key-like names": 2, "links or missing": 1, "holds a key": 1}


def test_a_folder_without_index_is_refused(home):
    folder = home / "empty"
    folder.mkdir()
    (folder / "a.txt").write_text("a", encoding="utf-8")
    with pytest.raises(publish.PublishError, match="index.html"):
        publish.survey(folder)


def test_nothing_is_published_without_a_yes(home):
    site = publish.survey(_folder(home))
    gh = Gh()
    with pytest.raises(publish.PublishError):
        publish.publish(site, "owner/site", False, site.digest, runner=gh)
    assert gh.calls == []


def test_changed_files_after_the_yes_are_refused(home):
    folder = _folder(home)
    site = publish.survey(folder)
    (folder / "index.html").write_text("changed", encoding="utf-8")
    gh = Gh()
    with pytest.raises(publish.PublishError, match="changed"):
        publish.publish(publish.survey(folder), "owner/site", True, site.digest, runner=gh)
    assert gh.calls == []


def test_publish_pushes_without_force_and_records_only_when_live(home):
    site = publish.survey(_folder(home))
    gh = Gh()
    record = publish.publish(site, "owner/site", True, site.digest, runner=gh)
    pushes = [c for c in gh.calls if c[:2] == ["git", "push"]]
    assert pushes and all("--force" not in c and "-f" not in c for c in pushes)
    assert record["url"] == "https://owner.github.io/site/" and record["state"] == "live"
    assert publish.load_pages()[record["id"]]["state"] == "live"


def test_a_site_that_cannot_be_switched_on_takes_its_branch_back(home):
    site = publish.survey(_folder(home))
    gh = Gh(fail="repos/owner/site/pages")
    with pytest.raises(publish.PublishError):
        publish.publish(site, "owner/site", True, site.digest, runner=gh)
    assert any("--delete" in c for c in gh.calls)
    assert publish.load_pages() == {}


def test_a_bad_repository_name_is_refused(home):
    site = publish.survey(_folder(home))
    for bad in ["owner", "owner/site;rm", "../x/y", "a b/c"]:
        with pytest.raises(publish.PublishError):
            publish.publish(site, bad, True, site.digest, runner=Gh())


def test_take_down_needs_a_yes_and_marks_the_page_down(home):
    site = publish.survey(_folder(home))
    record = publish.publish(site, "owner/site", True, site.digest, runner=Gh())
    gh = Gh()
    with pytest.raises(publish.PublishError):
        publish.take_down(record["id"], False, runner=gh)
    assert gh.calls == []
    publish.take_down(record["id"], True, runner=gh)
    assert any("DELETE" in " ".join(c) for c in gh.calls)
    assert publish.load_pages()[record["id"]]["state"] == "down"
    with pytest.raises(publish.PublishError):
        publish.take_down("../../etc", True, runner=gh)


def _live(home):
    site = publish.survey(_folder(home))
    return publish.publish(site, "owner/site", True, site.digest, runner=Gh())["id"]


def test_take_down_runs_the_branch_removal_in_a_folder_of_its_own(home):
    page = _live(home)
    gh = Gh()
    publish.take_down(page, True, runner=gh)
    push = [i for i, c in enumerate(gh.calls) if c[:2] == ["git", "push"]][0]
    assert gh.cwds[push] is not None  # Not the folder the user is in.


def test_take_down_is_finished_when_the_site_is_already_off(home):
    page = _live(home)
    record = publish.take_down(
        page, True, runner=Gh(answers={"DELETE": (1, "HTTP 404: Not Found")})
    )
    assert record["state"] == "down"


def test_take_down_is_finished_when_the_branch_is_already_gone(home):
    page = _live(home)
    gone = {"--delete": (1, "error: unable to delete 'gh-pages': remote ref does not exist")}
    assert publish.take_down(page, True, runner=Gh(answers=gone))["state"] == "down"


def test_a_take_down_that_fails_says_what_is_left(home):
    page = _live(home)
    with pytest.raises(publish.PublishError, match="still there"):
        publish.take_down(page, True, runner=Gh(answers={"--delete": (1, "network down")}))
    record = publish.load_pages()[page]
    assert record["state"] == "site off" and "branch" in record["notes"][0]
    with pytest.raises(publish.PublishError, match="still on"):
        publish.take_down(page, True, runner=Gh(answers={"DELETE": (1, "HTTP 500")}))
    assert publish.load_pages()[page]["state"] == "live"


def test_the_user_git_settings_do_not_decide_the_commit(home):
    site = publish.survey(_folder(home))
    gh = Gh()
    publish.publish(site, "owner/site", True, site.digest, runner=gh)
    commit = next(c for c in gh.calls if "commit" in c)
    assert "commit.gpgsign=false" in commit
    assert any(c.startswith("core.hooksPath=") for c in commit)
    assert ["git", "add", "-A", "-f"] == next(c for c in gh.calls if c[:2] == ["git", "add"])


def test_a_branch_left_behind_by_a_failed_switch_on_is_said(home):
    site = publish.survey(_folder(home))
    gh = Gh(answers={"repos/owner/site/pages": (1, "HTTP 422"), "--delete": (1, "network")})
    with pytest.raises(publish.PublishError, match="still on owner/site"):
        publish.publish(site, "owner/site", True, site.digest, runner=gh)
