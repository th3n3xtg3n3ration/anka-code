# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""New packages are looked at before they are installed; osv.dev is asked only when chosen."""

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from anka.agent import packages
from anka.cli import packages_cmd
from anka.cli.config import ConfigManager
from tests.scripted import MODEL, call
from tests.unit.test_agent import NO, make, project  # noqa: F401


@pytest.fixture
def osv(monkeypatch):
    """A local stand-in for osv.dev: answers by package name, and records what it was sent."""
    seen, answers = [], {}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append(body)
            answer = answers.get(body["package"]["name"], {"vulns": []})
            self.send_response(answer.get("status", 200))
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(answer.get("body", json.dumps(answer)).encode("utf-8"))

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}/v1/query"
    monkeypatch.setattr(packages, "OSV_URL", url)
    yield url, seen, answers
    server.shutdown()
    server.server_close()


def similar(command):
    review = packages.review_command(command, Path("/nonexistent"))
    return [] if review is None else [known for _, known in review.similar]


def test_look_alikes_of_well_known_names_are_found():
    assert similar("pip install requets") == ["requests"]  # One letter missing.
    assert similar("pip install reqeusts") == ["requests"]  # Two letters swapped.
    assert similar("pip install requ3sts") == ["requests"]  # A digit for a letter.
    assert similar("pip install scikit_learn") == ["scikit-learn"]  # Only punctuation differs.
    assert similar("pip install pyrequests") == ["requests"]  # A prefix added.
    assert similar("npm i lodsh") == ["lodash"]
    assert similar("cargo add serdee") == ["serde"]


def test_well_known_and_unrelated_names_are_not_flagged():
    assert similar("pip install requests numpy") == []
    assert similar("npm install react") == []
    assert similar("pip install mycompany-internal-tool") == []


def test_install_commands_are_read_and_flags_are_not_names():
    found, unsure = packages.installs("python -m pip install -U -r r.txt requests==2.31 'numpy>=1'")
    assert [(item.name, item.version) for item in found] == [("requests", "2.31"), ("numpy", "")]
    assert not unsure
    found, _ = packages.installs("cargo add serde --features derive")
    assert [item.name for item in found] == ["serde"]
    found, _ = packages.installs("npm install --save-dev express@4 @types/node")
    assert [(item.name, item.version) for item in found] == [("express", "4"), ("@types/node", "")]
    found, _ = packages.installs("bash -c 'pip install requets'")
    assert [item.name for item in found] == ["requets"]  # Inside a shell's own text, too.


def test_nothing_is_claimed_about_what_installs_nothing_or_a_local_folder():
    assert packages.review_command("ls -la", Path("/nonexistent")) is None
    assert packages.review_command("git add $FILE", Path("/nonexistent")) is None
    assert packages.review_command("pip install ./local", Path("/nonexistent")) is None


def test_a_name_that_cannot_be_read_is_said_not_checked():
    review = packages.review_command("pip install $PACKAGE", Path("/nonexistent"))
    assert review is not None and review.unchecked and not review.similar


def test_names_the_project_already_has_are_not_new(tmp_path):
    (tmp_path / "requirements.txt").write_text("requets==1.0\n", encoding="utf-8")
    assert packages.review_command("pip install requets", tmp_path) is None


def test_a_manifest_edit_that_adds_a_look_alike_is_reviewed(tmp_path):
    review = packages.review_manifest("requirements.txt", "", "requets==2.0\n", tmp_path)
    assert [known for _, known in review.similar] == ["requests"]
    same = packages.review_manifest("requirements.txt", "requets\n", "requets\nnumpy\n", tmp_path)
    assert same is None  # A new name that is no look-alike is not asked about.
    package = '{"dependencies": {"reakt": "^1"}}'
    review = packages.review_manifest("package.json", "{}", package, tmp_path)
    assert [known for _, known in review.similar] == ["react"]
    assert packages.review_manifest("README.md", "", "requets", tmp_path) is None


def test_offline_review_sends_nothing(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("the network was used")

    monkeypatch.setattr(packages.urllib.request, "urlopen", refuse)
    assert similar("pip install requets") == ["requests"]


def test_online_check_sends_only_name_and_version(osv):
    url, seen, _ = osv
    found = [packages.Install("PyPI", "requests", "2.31"), packages.Install("npm", "react")]
    holes, unchecked = packages.check_online(found, url)
    assert seen == [
        {"package": {"name": "requests", "ecosystem": "PyPI"}, "version": "2.31"},
        {"package": {"name": "react", "ecosystem": "npm"}},
    ]
    assert holes == {} and unchecked == []


def test_known_holes_are_listed_with_their_fix(osv):
    url, _, answers = osv
    answers["requests"] = {
        "vulns": [
            {
                "id": "GHSA-1",
                "summary": "A  bad\nthing\x1b[2J",
                "database_specific": {"severity": "HIGH"},
                "affected": [{"ranges": [{"events": [{"introduced": "0"}, {"fixed": "2.32.0"}]}]}],
            }
        ]
    }
    holes, unchecked = packages.check_online([packages.Install("PyPI", "requests", "2.19")], url)
    (hole,) = holes["PyPI requests 2.19"]
    assert (hole.ident, hole.severity, hole.fixed, hole.short) == (
        "GHSA-1",
        "HIGH",
        "2.32.0",
        "A bad thing [2J",  # The escape character is not shown.
    )


def test_a_failed_check_is_not_checked_and_never_safe(osv):
    url, _, answers = osv
    answers["requests"] = {"status": 500, "body": ""}
    answers["numpy"] = {"body": "not json"}
    found = [packages.Install("PyPI", "requests"), packages.Install("PyPI", "numpy")]
    holes, unchecked = packages.check_online(found, url)
    assert holes == {} and sorted(unchecked) == ["PyPI numpy", "PyPI requests"]
    # Nothing listening at all is the same answer.
    _, unchecked = packages.check_online(found[:1], "http://127.0.0.1:9/v1/query")
    assert unchecked == ["PyPI requests"]


def test_a_check_that_runs_out_of_time_says_not_checked(osv, monkeypatch):
    url, seen, _ = osv
    monkeypatch.setattr(packages, "OSV_TOTAL_SECONDS", -1)
    _, unchecked = packages.check_online([packages.Install("PyPI", "requests")], url)
    assert unchecked == ["PyPI requests"] and seen == []


def test_the_default_is_offline_and_a_project_can_only_tighten_it(tmp_path):
    assert ConfigManager(tmp_path).load_config().packages.check == "names"
    (Path(os.environ["ANKA_CONFIG_DIR"]) / "anka.yaml").write_text(
        "packages:\n  check: online\n", encoding="utf-8"
    )
    assert ConfigManager(tmp_path).load_config().packages.check == "online"
    (tmp_path / ".anka.yaml").write_text("packages:\n  check: names\n", encoding="utf-8")
    assert ConfigManager(tmp_path).load_config().packages.check == "names"


def test_packages_check_asks_before_it_sends_anything(tmp_path, monkeypatch, osv, capsys):
    url, seen, _ = osv
    (tmp_path / "requirements.txt").write_text("requets==2.0\n", encoding="utf-8")
    monkeypatch.setattr(packages_cmd.typer, "confirm", lambda *a, **k: False)
    packages_cmd.check_command(False, tmp_path)
    out = capsys.readouterr().out
    assert "requets looks like requests" in out and "Nothing was sent." in out
    assert seen == []
    monkeypatch.setattr(packages_cmd.typer, "confirm", lambda *a, **k: True)
    packages_cmd.check_command(False, tmp_path)
    assert [body["package"]["name"] for body in seen] == ["requets"]


async def test_an_install_of_a_look_alike_is_asked_and_can_be_declined(project):  # noqa: F811
    agent, gateway, events = make(
        project, call("run_command", command="pip install requets"), "Stopped.", answers=[NO]
    )
    report = await agent.run("add it", model=MODEL)
    assert report.status == "declined"
    assert "requets looks like requests" in events.asked[0].detail


async def test_nobody_is_asked_unattended_so_a_look_alike_is_refused(project):  # noqa: F811
    agent, gateway, events = make(
        project, call("run_command", command="pip install requets"), "Stopped."
    )
    await agent.run("add it", model=MODEL, mode="unattended")
    assert "nobody is there to check this" in gateway.results()[0]
    assert events.asked == []


async def test_a_requirements_edit_with_a_look_alike_is_asked(project):  # noqa: F811
    agent, gateway, events = make(
        project,
        call("write_file", path="requirements.txt", content="requets==2.0\n"),
        "Stopped.",
        answers=[NO],
    )
    await agent.run("add it", model=MODEL)
    assert "requets looks like requests" in events.asked[0].detail
    assert not (project / "requirements.txt").exists()
