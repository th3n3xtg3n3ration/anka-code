# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Places on the user's own computers: what is sent, how ssh is asked, and what comes back."""

from __future__ import annotations

import hashlib
import io
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path
from typing import List

import pytest

from anka.cli import place_console
from anka.execution import places

needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")


@pytest.fixture()
def home(tmp_path, monkeypatch):
    """Anka's own folder is a temporary one; no real home folder is read."""
    folder = tmp_path / "anka-home"
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(folder))
    monkeypatch.setattr(places, "patterns_for", lambda root: ["private-notes/*"])
    monkeypatch.setattr(places.hidden, "known_values", lambda: [])  # No real key store is read.
    return folder


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


@pytest.fixture()
def project(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "test@invalid")
    _git(root, "config", "user.name", "test")
    (root / "a.py").write_text("print(1)\n", encoding="utf-8")
    (root / ".env").write_text("TOKEN=not-real\n", encoding="utf-8")
    (root / "id_rsa").write_text("not a key\n", encoding="utf-8")
    (root / "private-notes").mkdir()
    (root / "private-notes" / "mine.md").write_text("mine\n", encoding="utf-8")
    (root / "link.py").symlink_to("a.py")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "start")
    (root / "untracked.py").write_text("x = 1\n", encoding="utf-8")
    return root


class FakeSsh:
    """Stands in for the user's ssh program: records the call and answers as told."""

    def __init__(self, answer: bytes = b"", code: int = 0) -> None:
        self.calls: List[dict] = []
        self.answer = answer
        self.code = code

    def __call__(self, argv, input=None, capture_output=None, timeout=None, env=None, check=None):
        self.calls.append({"argv": list(argv), "input": input, "env": env})
        return subprocess.CompletedProcess(argv, self.code, self.answer, b"")


def _tree_digest(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        if ".git" in path.parts:
            continue
        digest.update(str(path.relative_to(root)).encode())
        if path.is_file() and not path.is_symlink():
            digest.update(path.read_bytes())
    return digest.hexdigest()


def test_names_and_hosts_are_checked(home):
    for host in ["-oProxyCommand=x", "a b", "x;rm -rf ~", "", "$(id)"]:
        with pytest.raises(places.PlaceError):
            places.add_place("gpu", host)
    for name in ["GPU", "gpu box", "-x", ""]:
        with pytest.raises(places.PlaceError):
            places.add_place(name, "gpu.local")
    assert places.add_place("gpu-box", "anka@gpu.local").host == "anka@gpu.local"
    with pytest.raises(places.PlaceError):
        places.add_place("gpu-box", "other")  # a place already has this name


def test_places_are_kept_in_anka_folder_not_the_project(home, project):
    places.add_place("gpu", "gpu.local")
    assert (home / "places.json").exists()
    assert not any("places" in p.name for p in project.iterdir())
    assert places.load_places()["gpu"].host == "gpu.local"


@needs_git
def test_only_tracked_and_allowed_files_are_shown(home, project):
    preview = places.preview(project, places.Place("gpu", "gpu.local"))
    assert preview.files == ["a.py"]
    assert preview.skipped == {"private": 1, "key-like names": 2, "links or missing": 1}
    assert "untracked.py" not in preview.files
    assert "not sent: key-like names: 2" in preview.question("task", 5.0)


@needs_git
def test_a_folder_without_git_is_refused(home, tmp_path):
    with pytest.raises(places.PlaceError):
        places.preview(tmp_path, places.Place("gpu", "gpu.local"))


@needs_git
def test_bundle_has_script_task_and_files_without_metadata(home, project):
    place = places.Place("gpu", "gpu.local")
    shown = places.preview(project, place)
    data = places.bundle(shown, "fix the test", 5.0)
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        names = sorted(archive.getnames())
        assert names == ["budget.txt", "job.sh", "repo/a.py", "task.txt"]
        for member in archive.getmembers():
            assert member.uid == 0 and member.gid == 0 and member.mtime == 0
            assert member.uname == "" and member.gname == ""
        assert archive.extractfile("task.txt").read() == b"fix the test"


@needs_git
def test_start_is_refused_without_a_yes(home, project):
    place = places.Place("gpu", "gpu.local")
    shown = places.preview(project, place)
    fake = FakeSsh()
    with pytest.raises(places.PlaceError):
        places.start(project, place, "task", shown, approved=False, runner=fake)
    assert fake.calls == []


@needs_git
def test_start_is_refused_when_files_changed_after_the_yes(home, project):
    place = places.Place("gpu", "gpu.local")
    shown = places.preview(project, place)
    (project / "b.py").write_text("new\n", encoding="utf-8")
    _git(project, "add", "b.py")
    fake = FakeSsh()
    with pytest.raises(places.PlaceError, match="changed"):
        places.start(project, place, "task", shown, approved=True, runner=fake)
    assert fake.calls == []


@needs_git
def test_start_uses_ssh_in_batch_mode_and_leaves_the_project_alone(home, project):
    place = places.Place("gpu", "anka@gpu.local")
    shown = places.preview(project, place)
    before = _tree_digest(project)
    fake = FakeSsh()
    job = places.start(project, place, "fix the test", shown, approved=True, runner=fake)
    argv = fake.calls[0]["argv"]
    assert argv[0] == "ssh"
    assert "BatchMode=yes" in argv
    assert "StrictHostKeyChecking=yes" in argv
    assert "PasswordAuthentication=no" in argv
    assert not any("accept-new" in a or "StrictHostKeyChecking=no" in a for a in argv)
    assert argv[argv.index("--") + 1] == "anka@gpu.local"
    assert fake.calls[0]["env"]["SSH_ASKPASS_REQUIRE"] == "never"
    assert job.status == "running" and job.files == 1
    assert b"repo/a.py" not in fake.calls[0]["argv"][-1].encode()  # files travel as the bundle
    assert _tree_digest(project) == before


@needs_git
def test_a_job_is_found_again_after_the_connection_is_cut(home, project):
    place = places.Place("gpu", "gpu.local")
    shown = places.preview(project, place)
    job = places.start(project, place, "task", shown, approved=True, runner=FakeSsh())
    # A new console, later: the record is read back and asked again.
    again = places.load_job(job.id)
    assert again.task == "task" and again.status == "running"
    assert places.list_jobs()[0].id == job.id
    assert places.refresh(job.id, runner=FakeSsh(b"RUNNING\n")).status == "running"


@needs_git
def test_a_failed_ssh_is_recorded_and_said(home, project):
    place = places.Place("gpu", "gpu.local")
    shown = places.preview(project, place)
    with pytest.raises(places.PlaceError):
        places.start(project, place, "task", shown, approved=True, runner=FakeSsh(code=255))
    assert places.list_jobs()[0].status == "failed"


@needs_git
def test_a_finished_job_brings_back_a_saved_patch_and_applies_nothing(home, project):
    place = places.Place("gpu", "gpu.local")
    shown = places.preview(project, place)
    job = places.start(project, place, "task", shown, approved=True, runner=FakeSsh())
    patch = "diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-print(1)\n+print(2)\n"
    before = _tree_digest(project)
    done = places.refresh(job.id, runner=FakeSsh(b"DONE 0\n" + patch.encode()))
    assert done.status == "done"
    assert Path(done.patch).read_text(encoding="utf-8") == patch
    assert _tree_digest(project) == before


@needs_git
def test_a_patch_that_leaves_the_project_is_not_kept(home, project):
    place = places.Place("gpu", "gpu.local")
    shown = places.preview(project, place)
    job = places.start(project, place, "task", shown, approved=True, runner=FakeSsh())
    evil = "--- a/x\n+++ b/../../outside.txt\n@@ -0,0 +1 @@\n+bad\n"
    done = places.refresh(job.id, runner=FakeSsh(b"DONE 0\n" + evil.encode()))
    assert done.patch == "" and "outside the project" in done.notes[-1]


@needs_git
def test_a_job_the_place_never_saw_is_marked_failed(home, project):
    place = places.Place("gpu", "gpu.local")
    shown = places.preview(project, place)
    job = places.start(project, place, "task", shown, approved=True, runner=FakeSsh())
    assert places.refresh(job.id, runner=FakeSsh(b"MISSING\n")).status == "failed"


@needs_git
def test_a_cut_save_keeps_the_old_record(home, project, monkeypatch):
    place = places.Place("gpu", "gpu.local")
    shown = places.preview(project, place)
    job = places.start(project, place, "task", shown, approved=True, runner=FakeSsh())

    def broken(target, data):
        raise OSError("disk full")

    monkeypatch.setattr(places, "atomic_write", broken)
    with pytest.raises(OSError):
        places.refresh(job.id, runner=FakeSsh(b"DONE 0\n"))
    assert places.load_job(job.id).status == "running"


def test_check_patch_refuses_links_git_and_absolute_paths():
    assert places.check_patch("--- a/x\n+++ b/x\n") == ""
    assert places.check_patch("+++ /etc/passwd\n") != ""
    assert places.check_patch("+++ b/.git/hooks/post-commit\n") != ""
    assert places.check_patch("+++ b/src/../../x\n") != ""
    assert places.check_patch("new file mode 120000\n+++ b/link\n") != ""
    assert places.check_patch("+++ C:/Windows/x\n") != ""


def test_a_hostile_job_id_is_refused(home):
    for bad in ["../../etc", "ABCDEF", "", "0123456789ab/../x"]:
        with pytest.raises(places.PlaceError):
            places.load_job(bad)


def test_plain_sentences_start_a_job_or_list_places():
    from anka.cli import plain_words

    assert plain_words.pick("run this in the cloud: fix the tests") == (
        "place_run",
        "fix the tests",
    )
    assert plain_words.pick("bunu bulutta çalıştır: testleri düzelt") == (
        "place_run",
        "testleri düzelt",
    )
    assert plain_words.pick("run this on gpu: train it") == ("place_run", "@gpu train it")
    assert plain_words.pick("show my places") == ("place_list", "")
    # Near misses stay ordinary requests.
    assert plain_words.pick("run the tests in the cloud") is None
    assert plain_words.pick("run this in the cloud") is None


def test_the_console_picks_the_place(home):
    places.add_place("gpu", "gpu.local")
    place, task = place_console._pick_place("fix it")
    assert place.name == "gpu" and task == "fix it"
    place, task = place_console._pick_place("@gpu train it")
    assert place.name == "gpu" and task == "train it"
    with pytest.raises(RuntimeError):
        place_console._pick_place("@nope train it")
    places.add_place("box", "box.local")
    with pytest.raises(RuntimeError):
        place_console._pick_place("fix it")


@needs_git
def test_stop_needs_a_yes_and_ends_only_a_running_job(home, project):
    place = places.Place("gpu", "gpu.local")
    shown = places.preview(project, place)
    job = places.start(project, place, "task", shown, approved=True, runner=FakeSsh())
    fake = FakeSsh(b"STOPPED\n")
    with pytest.raises(places.PlaceError):
        places.stop(job.id, approved=False, runner=fake)
    assert fake.calls == []
    stopped = places.stop(job.id, approved=True, runner=fake)
    assert stopped.status == "stopped"
    remote = fake.calls[0]["argv"][-1]
    # Only the group named by the job's own pid file, and only when that process is job.sh.
    assert 'kill -TERM -- -"$p"' in remote and "job.sh" in remote
    assert "stopped" not in remote.split("kill")[0]
    with pytest.raises(places.PlaceError):
        places.stop(job.id, approved=True, runner=FakeSsh(b"STOPPED\n"))


@needs_git
def test_stop_refuses_a_place_without_a_recorded_pid(home, project):
    place = places.Place("gpu", "gpu.local")
    shown = places.preview(project, place)
    job = places.start(project, place, "task", shown, approved=True, runner=FakeSsh())
    with pytest.raises(places.PlaceError):
        places.stop(job.id, approved=True, runner=FakeSsh(b"NOPID\n"))


def test_the_job_script_records_its_own_group():
    assert "echo $$ > pid" in places.JOB_SCRIPT


@needs_git
def test_log_tail_is_capped_and_bounded(home, project):
    place = places.Place("gpu", "gpu.local")
    shown = places.preview(project, place)
    job = places.start(project, place, "task", shown, approved=True, runner=FakeSsh())
    assert places.tail(job.id, 5, runner=FakeSsh(b"line\n")) == "line\n"
    with pytest.raises(places.PlaceError):
        places.tail(job.id, 0, runner=FakeSsh())
    with pytest.raises(places.PlaceError):
        places.tail(job.id, 201, runner=FakeSsh())


# Repairs asked for in review: content, modes, keys, budget, task as a command word, patch bytes,
# removal of the copy. Each was written first and seen to fail.


@needs_git
def test_a_file_changed_after_the_yes_is_not_sent(home, project):
    place = places.Place("gpu", "gpu.local")
    shown = places.preview(project, place)
    (project / "a.py").write_text("print(9)\n", encoding="utf-8")  # Same name, other content.
    fake = FakeSsh()
    with pytest.raises(places.PlaceError, match="changed"):
        places.start(project, place, "task", shown, approved=True, runner=fake)
    assert fake.calls == []


@needs_git
def test_the_executable_bit_is_kept_on_the_place(home, project):
    (project / "run.sh").write_text("echo hi\n", encoding="utf-8")
    _git(project, "add", "run.sh")
    # The bit is set in git's index, as on Windows, where the disk has no such bit.
    _git(project, "update-index", "--chmod=+x", "run.sh")
    place = places.Place("gpu", "gpu.local")
    shown = places.preview(project, place)
    data = places.bundle(shown, "task", 5.0)
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        assert archive.getmember("repo/run.sh").mode & 0o111
        assert not archive.getmember("repo/a.py").mode & 0o111


@needs_git
def test_a_file_with_a_known_key_is_not_sent(home, project, monkeypatch):
    monkeypatch.setattr(places.hidden, "known_values", lambda: ["SECRET-VALUE-4242"])
    (project / "notes.txt").write_text("token SECRET-VALUE-4242\n", encoding="utf-8")
    _git(project, "add", "notes.txt")
    preview = places.preview(project, places.Place("gpu", "gpu.local"))
    assert "notes.txt" not in preview.files
    assert preview.skipped.get("holds a key") == 1


def test_the_question_says_it_runs_without_asking_and_with_the_budget():
    shown = places.Preview(
        places.Place("gpu", "gpu.local"), (places.Entry("a.py", False, b"x"),), {}
    )
    question = shown.question("task", 2.5)
    assert "without asking" in question and "2.5" in question


@needs_git
def test_the_budget_goes_with_the_job(home, project):
    place = places.Place("gpu", "gpu.local")
    shown = places.preview(project, place)
    fake = FakeSsh()
    places.start(project, place, "task", shown, approved=True, budget=2.5, runner=fake)
    data = fake.calls[0]["input"]
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        assert archive.extractfile("budget.txt").read() == b"2.5"


def test_a_task_that_starts_with_a_dash_is_a_task_for_the_real_parser():
    import typer.main

    from anka.cli.main import app

    command = typer.main.get_command(app).get_command(None, "run")
    context = command.make_context(
        "run",
        ["--root", ".", "--approval-mode", "Autonomous", "--budget", "2.5", "--", "-x add tests"],
    )
    assert context.params["task"] == "-x add tests"
    assert context.params["budget"] == 2.5
    assert '-- "$(cat ../task.txt)"' in places.JOB_SCRIPT


@needs_git
def test_a_patch_is_kept_as_bytes_and_checked_on_its_bytes(home, project):
    place = places.Place("gpu", "gpu.local")
    shown = places.preview(project, place)
    job = places.start(project, place, "task", shown, approved=True, runner=FakeSsh())
    kept = b"--- a/x.bin\n+++ b/x.bin\n@@ -0,0 +1 @@\n+\xff\xfe\n"
    done = places.refresh(job.id, runner=FakeSsh(b"DONE 0\n" + kept))
    assert Path(done.patch).read_bytes() == kept  # Not decoded and written back broken.
    assert places.check_patch(b'+++ "b/\\056\\056/x"\n') != ""  # \056 is a dot.
    assert places.check_patch(b"+++ b/.GIT/config\n") != ""
    assert places.check_patch(b"+++ b/Foo/.Git/hooks/x\n") != ""
    assert places.check_patch(b'+++ "b/caf\\303\\251.txt"\n') == ""


@needs_git
def test_a_job_copy_can_be_removed_on_request(home, project):
    place = places.Place("gpu", "gpu.local")
    shown = places.preview(project, place)
    job = places.start(project, place, "task", shown, approved=True, runner=FakeSsh())
    fake = FakeSsh()
    with pytest.raises(places.PlaceError):
        places.remove_job(job.id, approved=False, runner=fake)
    with pytest.raises(places.PlaceError):
        places.remove_job(job.id, approved=True, runner=fake)  # still running
    places.refresh(job.id, runner=FakeSsh(b"DONE 0\n"))
    places.remove_job(job.id, approved=True, runner=fake)
    assert f'rm -rf "$HOME/anka-jobs/{job.id}"' in fake.calls[0]["argv"][-1]
    with pytest.raises(places.PlaceError):
        places.remove_job("../../x", approved=True, runner=fake)


@needs_git
@pytest.mark.skipif(sys.platform == "win32", reason="the job script is a POSIX shell script")
def test_the_job_script_runs_the_copy_with_the_options_before_the_task(home, project, tmp_path):
    """Runs the real job script in a copy, with a stand-in anka that checks its arguments."""
    place = places.Place("gpu", "gpu.local")
    shown = places.preview(project, place)
    data = places.bundle(shown, "-x add tests", 2.5)
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        archive.extractall(job_dir, filter="data") if hasattr(
            tarfile, "data_filter"
        ) else archive.extractall(job_dir)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stand_in = bin_dir / "anka"
    stand_in.write_text(
        "#!/bin/sh\n"
        '[ "$1" = run ] && [ "$2" = --root ] && [ "$6" = --budget ] && [ "$7" = 2.5 ] '
        '&& [ "$8" = -- ] && [ "$9" = "-x add tests" ] || exit 9\n'
        "echo changed > changed.txt\n",
        encoding="utf-8",
    )
    stand_in.chmod(0o755)
    env = dict(os.environ, PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    subprocess.run(["sh", "job.sh"], cwd=job_dir, env=env, check=True, capture_output=True)
    assert (job_dir / "done").read_text().strip() == "0"
    patch = (job_dir / "result.patch").read_text(encoding="utf-8")
    assert "changed.txt" in patch and "+changed" in patch


def test_plain_sentences_for_jobs_and_pages_in_both_languages():
    from anka.cli import plain_words

    job = "0123456789ab"
    cases = {
        f"stop job {job}": ("place_stop", job),
        f"{job} işini durdur": ("place_stop", job),
        f"show the last lines of job {job}": ("place_log", job),
        f"{job} numaralı işinin son satırlarını göster": ("place_log", job),
        f"remove the copy of job {job}": ("place_remove_job", job),
        f"{job} işinin kopyasını sil": ("place_remove_job", job),
        "publish site to owner/site": ("publish_run", "site owner/site"),
        "site klasörünü owner/site deposuna yayınla": ("publish_run", "site owner/site"),
        "show my pages": ("publish_list", ""),
        f"take down page {job}": ("publish_down", job),
        f"{job} sayfayı kaldır": ("publish_down", job),
    }
    for sentence, expected in cases.items():
        assert plain_words.pick(sentence) == expected, sentence
    assert plain_words.pick("stop the tests") is None
    assert plain_words.pick("publish it") is None
