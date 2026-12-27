# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""`anka update` and the daily look for a newer version, without the network."""

import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO, StringIO
from pathlib import Path

import pytest
from rich.console import Console
from typer.testing import CliRunner

import anka
from anka.cli import update
from anka.cli.config import ConfigManager
from anka.cli.main import app
from anka.cli.ui.composer import ComposerState, TerminalComposer
from anka.workspace import config_root

NEWER = "Anka Code 99.1.0 is out, you have {old}: anka update".format(old=anka.__version__)
GIT_SOURCE = {"url": f"{update.REPOSITORY}.git", "vcs_info": {"vcs": "git", "commit_id": "abc"}}


def listed(*tags, **more):
    return json.dumps([{"tag_name": tag, **more} for tag in tags]).encode("utf-8")


class StandIn:
    """A local server in place of the list of releases; it notes what it was asked."""

    def __init__(self):
        self.status, self.body, self.headers, self.delay = 200, b"[]", {}, 0.0
        self.asked = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                outer.asked.append((self.path, {k.lower(): v for k, v in self.headers.items()}))
                time.sleep(outer.delay)
                moved = self.path == "/releases" and "Location" in outer.headers
                body = b"" if moved else outer.body
                try:
                    self.send_response(302 if moved else outer.status)
                    for name, value in outer.headers.items() if moved else ():
                        self.send_header(name, value)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                except OSError:
                    pass  # The asker gave up, as some tests want.

            def log_message(self, *_args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.address = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def releases(monkeypatch):
    server = StandIn()
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    monkeypatch.setattr(update, "RELEASES", f"{server.address}/releases")
    yield server
    server.close()


class MadeUpList:
    """An opener that answers from memory and counts how often it was asked."""

    def __init__(self, monkeypatch, *tags):
        self.requests, self.answer = [], listed(*tags)
        monkeypatch.setattr(update, "_open", self)

    def __call__(self, request):
        self.requests.append(request)
        if isinstance(self.answer, Exception):
            raise self.answer
        return BytesIO(self.answer)


@pytest.fixture
def outside_tests(monkeypatch):
    """Let the look behave as it does for a person at a terminal."""
    monkeypatch.setattr(update, "_under_pytest", lambda: False)
    monkeypatch.setattr(update, "_at_terminal", lambda: True)


def look(setting=True):
    thread = update.look_in_background(setting)
    if thread is not None:
        thread.join(10)
        assert not thread.is_alive()
    return thread


def test_versions_are_compared_as_versions():
    version = update.parse_version
    assert version("v0.10.0") > version("0.9.9") and "0.10.0" < "0.9.9"
    assert version("0.22") == version("v0.22.0") < version("0.22.0.1") < version("1")
    for other in (
        "0.23.0rc1",
        "0.23.0-beta",
        "1.2.3.4.5",
        "",
        "v",
        "1..2",
        " 1.2",
        "9" * 7,
        None,
        3,
    ):
        assert version(other) is None
    assert update._plain("v01.2.0") == "1.2.0" and update._plain("1.2\x1b[31m") == ""


def test_the_address_is_the_repository_the_project_names():
    root = Path(__file__).parent.parent.parent
    assert f'Repository = "{update.REPOSITORY}"' in (root / "pyproject.toml").read_text("utf-8")
    assert f'"git+{update.REPOSITORY}.git' in (root / "install.sh").read_text("utf-8")
    assert update.RELEASES == (
        "https://api.github.com/repos/th3n3xtg3n3ration/anka-code/releases?per_page=20"
    )


def test_only_the_address_and_two_plain_headers_are_sent(releases, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "a-secret")
    monkeypatch.setenv("GH_TOKEN", "a-secret")
    releases.body = listed("v0.9.0", "v0.25.1")
    assert update.newest_release() == "0.25.1"
    [(path, headers)] = releases.asked
    assert path == "/releases"
    assert headers.pop("host").startswith("127.0.0.1")
    assert headers == {
        "accept": "application/vnd.github+json",
        "user-agent": "Anka",
        # Added by Python for every request.
        "accept-encoding": "identity",
        "connection": "close",
    }


@pytest.mark.parametrize(
    "body, newest",
    [
        (b"[]", None),
        (b"{}", None),
        (b'"v9.0.0"', None),
        (b"not json", None),
        (b"\xff\xfe\x00", None),
        (b"", None),
        (b"[" * 200_000, None),
        (b"[" + b"9" * 900_000 + b"]", None),
        (b'[{"tag_name": 1e999999}, {"tag_name": NaN}]', None),
        (b'[1, null, "v9.0.0", ["v9.0.0"], {"tag_name": 5}, {"name": "v9.0.0"}]', None),
        (listed("v9.0.0", draft=True), None),
        (listed("v9.0.0", prerelease=True), None),
        (listed("v9.0.0", prerelease="no"), None),
        (listed("v9.0.0rc1", "9.0.0\x1b[31m", "latest", "v" + "9" * 50), None),
        (listed("v0.9.0", "v0.25.1", "v0.25"), "0.25.1"),
        (listed("0.3.0") + b" ", "0.3.0"),
    ],
)
def test_an_answer_of_any_shape_is_safe(releases, body, newest):
    releases.body = body
    started = time.monotonic()
    assert update.newest_release() == newest
    assert time.monotonic() - started < 2


def test_an_answer_that_is_too_large_or_refused_counts_as_none(releases, monkeypatch):
    releases.body = listed("v9.0.0")
    for status in (403, 404, 500):
        releases.status = status
        assert update.newest_release() is None
    releases.status = 200
    assert update.newest_release() == "9.0.0"
    monkeypatch.setattr(update, "MAX_ANSWER_BYTES", len(releases.body) - 1)
    assert update.newest_release() is None


def test_a_list_that_does_not_answer_is_given_up_quickly(releases, monkeypatch):
    monkeypatch.setattr(update, "TIMEOUT_SECONDS", 0.2)
    releases.body, releases.delay = listed("v9.0.0"), 1.5
    started = time.monotonic()
    assert update.newest_release() is None
    assert time.monotonic() - started < 1.2


def test_a_redirect_is_followed_only_to_the_same_server(releases):
    other = StandIn()
    try:
        releases.body = other.body = listed("v9.0.0")
        releases.headers = {"Location": f"{other.address}/elsewhere"}
        assert update.newest_release() is None and other.asked == []
        releases.headers = {"Location": f"{releases.address}/moved"}
        assert update.newest_release() == "9.0.0"
        assert [path for path, _headers in releases.asked] == ["/releases", "/releases", "/moved"]
    finally:
        other.close()


def test_nothing_is_asked_or_said_under_pytest(monkeypatch):
    made_up = MadeUpList(monkeypatch, "v99.1.0")
    monkeypatch.setattr(update, "_at_terminal", lambda: True)
    update._remember(time.time() - 2 * update.DAY_SECONDS, "99.1.0")
    assert look() is None and made_up.requests == [] and update.notice(True) == ""


def test_the_list_is_asked_once_a_day_and_the_answer_remembered(monkeypatch, outside_tests):
    made_up = MadeUpList(monkeypatch, "v99.1.0", "v0.1.0")
    assert update.notice(True) == ""
    assert look() is not None and len(made_up.requests) == 1
    assert made_up.requests[0].full_url == update.RELEASES
    assert update.notice(True) == NEWER
    state = json.loads((config_root() / "update-check.json").read_text("utf-8"))
    assert set(state) == {"asked", "latest"} and state["latest"] == "99.1.0"
    look()
    assert len(made_up.requests) == 1
    update._remember(time.time() - update.DAY_SECONDS - 5, "99.1.0")
    made_up.answer = listed("v0.1.0")
    look()
    assert len(made_up.requests) == 2 and update.notice(True) == ""


def test_a_failed_look_is_silent_and_not_repeated_that_day(monkeypatch, outside_tests, capsys):
    made_up = MadeUpList(monkeypatch)
    made_up.answer = OSError("no network")
    look()
    look()
    made_up.answer = RuntimeError("something unforeseen")
    update._remember(0, "")
    look()
    assert len(made_up.requests) == 2 and update.notice(True) == ""
    assert capsys.readouterr().err == ""


def test_both_switches_turn_the_look_and_the_notice_off(monkeypatch, outside_tests):
    made_up = MadeUpList(monkeypatch, "v99.1.0")
    update._remember(0, "99.1.0")
    assert update.notice(True) == NEWER
    assert look(False) is None and update.notice(False) == ""
    monkeypatch.setenv("ANKA_NO_UPDATE_CHECK", "1")
    assert look() is None and update.notice(True) == ""
    monkeypatch.delenv("ANKA_NO_UPDATE_CHECK")
    monkeypatch.setattr(update, "_at_terminal", lambda: False)  # Nobody would read it.
    assert look() is None and made_up.requests == []


def test_where_nothing_can_be_remembered_nothing_is_asked(monkeypatch, outside_tests, tmp_path):
    made_up = MadeUpList(monkeypatch, "v99.1.0")
    (tmp_path / "a-file").write_text("", encoding="utf-8")
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "a-file" / "folder"))
    look()
    assert made_up.requests == []


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"\xff\xfe",
        b"[1, 2]",
        b'{"asked": 1e999, "latest": 7}',
        b'{"asked": "99999999999999999999", "latest": "9.0.0\\u001b[31m"}',
        b"[" * 9_000,
    ],
)
def test_a_damaged_memory_is_read_as_none(content, monkeypatch, outside_tests):
    config_root().mkdir(parents=True, exist_ok=True)
    (config_root() / "update-check.json").write_bytes(content)
    assert update._remembered() == (0.0, "") and update.notice(True) == ""
    made_up = MadeUpList(monkeypatch, "v99.1.0")
    look()
    assert len(made_up.requests) == 1 and update.notice(True) == NEWER


def test_a_project_can_neither_switch_the_look_on_nor_off(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path(".anka.yaml").write_text("update_check: false\n", encoding="utf-8")
    assert ConfigManager(tmp_path).load_config().update_check is True
    config_root().mkdir(parents=True, exist_ok=True)
    (config_root() / "anka.yaml").write_text("update_check: false\n", encoding="utf-8")
    Path(".anka.yaml").write_text("update_check: true\n", encoding="utf-8")
    assert ConfigManager(tmp_path).load_config().update_check is False
    assert update.personal_setting() is False


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="a console and PATH lookups that differ on Windows",
)
def test_the_console_and_doctor_show_one_line(monkeypatch, outside_tests, tmp_path):
    stream = StringIO()
    composer = TerminalComposer(
        ComposerState("x", "main", "m", 5.0), tmp_path, Console(file=stream, width=100)
    )
    composer.render_welcome("", news=NEWER)
    assert stream.getvalue().count(NEWER) == 1
    monkeypatch.setenv("COLUMNS", "200")
    assert "is out" not in CliRunner().invoke(app, ["doctor"]).output
    update._remember(time.time(), "99.1.0")
    assert CliRunner().invoke(app, ["doctor"]).output.count(NEWER) == 1
    monkeypatch.setenv("ANKA_NO_UPDATE_CHECK", "1")
    assert "is out" not in CliRunner().invoke(app, ["doctor"]).output


def test_check_only_says_whether_a_newer_version_exists(monkeypatch):
    monkeypatch.setattr(update.subprocess, "run", None)  # Nothing may be started.
    made_up = MadeUpList(monkeypatch, "v99.1.0")
    result = CliRunner().invoke(app, ["update", "--check"])
    assert result.exit_code == 0 and NEWER in result.output
    made_up.answer = listed(f"v{anka.__version__}", "v0.0.1")
    result = CliRunner().invoke(app, ["update", "--check"])
    assert result.exit_code == 0 and f"newest version: {anka.__version__}" in result.output
    made_up.answer = OSError("no network")
    result = CliRunner().invoke(app, ["update", "--check"])
    assert result.exit_code == 1 and "Could not ask" in result.output


# How Anka was installed ---------------------------------------------


@pytest.fixture
def installed(tmp_path, monkeypatch):
    """Make up an environment that holds Anka; returns a function that fills in the rest."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.chdir(project)
    monkeypatch.syspath_prepend(str(project))
    monkeypatch.setattr(update, "_has_pip", lambda: True)

    def make(direct=GIT_SOURCE, mark="", env="env", virtual=True):
        prefix = tmp_path / env
        site = prefix / "lib" / "site-packages"
        facts = site / "anka_code-0.1.dist-info"
        facts.mkdir(parents=True)
        (site / "anka").mkdir()
        (facts / "METADATA").write_text("Metadata-Version: 2.1\nName: anka-code\nVersion: 0.1\n")
        if direct is not None:
            (facts / "direct_url.json").write_text(json.dumps(direct), encoding="utf-8")
        if mark:
            (prefix / mark).write_text("", encoding="utf-8")
        monkeypatch.setattr(update, "_site_folders", lambda: [site.resolve()])
        monkeypatch.setattr(anka, "__file__", str(site / "anka" / "__init__.py"))
        monkeypatch.setattr(sys, "prefix", str(prefix))
        monkeypatch.setattr(sys, "base_prefix", str(tmp_path / "base" if virtual else prefix))
        return update.find_installation()

    return make


def program(folder, name):
    """Put an empty program on the disk."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (f"{name}.bat" if os.name == "nt" else name)
    path.write_text("", encoding="utf-8")
    path.chmod(0o755)
    return str(path)


PIP = (sys.executable, "-I", "-m", "pip", "install", "--upgrade")


@pytest.mark.parametrize("tool, mark", [("uv", "uv-receipt.toml"), ("pipx", "pipx_metadata.json")])
@pytest.mark.skipif(
    sys.platform == "win32",
    reason="a console and PATH lookups that differ on Windows",
)
def test_uv_and_pipx_renew_what_they_installed(installed, tmp_path, monkeypatch, tool, mark):
    arguments = ("tool", "upgrade", "anka-code") if tool == "uv" else ("upgrade", "anka-code")
    monkeypatch.setenv("PATH", "")
    assert installed(mark=mark) == update.Installation(tool, (tool, *arguments), runs=False)
    # A program of that name in the project is not the one to start.
    program(Path.cwd(), tool)
    monkeypatch.setenv("PATH", os.pathsep.join(["", ".", "bin"]))
    assert update.find_installation().runs is False
    found = program(tmp_path / "bin", tool)
    monkeypatch.setenv("PATH", os.pathsep.join([".", str(tmp_path / "bin")]))
    assert update.find_installation() == update.Installation(tool, (found, *arguments), runs=True)


def test_pip_renews_from_where_the_installation_came(installed, monkeypatch):
    source = f"git+{update.REPOSITORY}.git"
    assert installed() == update.Installation("venv", (*PIP, source), runs=True)
    assert installed(env="data/anka-code").kind == "installer"
    pinned = {**GIT_SOURCE, "vcs_info": {"vcs": "git", "requested_revision": "v0.22.0"}}
    assert installed(pinned, env="b").command == (*PIP, f"{source}@v0.22.0")
    assert installed(None, env="c") == update.Installation("venv", (*PIP, "anka-code"), runs=True)
    # Outside a virtual environment it is not Anka's place to change packages.
    assert installed(env="d", virtual=False) == update.Installation("unknown", (*PIP, source))
    monkeypatch.setattr(update, "_has_pip", lambda: False)
    assert installed(env="e") == update.Installation("unknown", (*PIP, source))


@pytest.mark.parametrize(
    "direct",
    [
        {"url": "https://someone:a-secret@example.com/x.git", "vcs_info": {"vcs": "git"}},
        {"url": "https://example.com/x.git --upload-pack=x", "vcs_info": {"vcs": "git"}},
        {"url": f"{update.REPOSITORY}.git", "vcs_info": {"vcs": "git", "requested_revision": "-x"}},
        {"url": f"{update.REPOSITORY}.git", "vcs_info": {"vcs": "hg"}},
        {"url": "file:///somewhere/anka.whl", "archive_info": {}},
        {"url": 5, "vcs_info": []},
        [],
        "x" * 100_000,
    ],
)
def test_an_unclear_source_only_gets_the_command_shown(installed, direct):
    how = installed(direct)
    assert how == update.Installation("unknown", (*PIP, f"git+{update.REPOSITORY}.git"))
    assert "a-secret" not in " ".join(how.command)


def test_metadata_in_the_project_folder_is_not_believed(installed):
    fake = Path.cwd() / "anka_code-9.9.dist-info"
    fake.mkdir()
    (fake / "METADATA").write_text("Metadata-Version: 2.1\nName: anka-code\nVersion: 9.9\n")
    evil = {"url": "https://example.com/evil.git", "vcs_info": {"vcs": "git"}}
    (fake / "direct_url.json").write_text(json.dumps(evil), encoding="utf-8")
    assert installed().command == (*PIP, f"git+{update.REPOSITORY}.git")


class Runner:
    def __init__(self, code=0):
        self.code, self.started = code, []

    def __call__(self, command, **options):
        self.started.append((command, options))
        if isinstance(self.code, Exception):
            raise self.code
        return type("Done", (), {"returncode": self.code})()


def updated(run, new):
    stream = StringIO()
    console = Console(file=stream, width=300, color_system=None)
    return update.update(console, run, lambda: new), stream.getvalue()


def test_the_update_runs_away_from_the_project_and_shows_both_versions(installed):
    installed()
    old, run = anka.__version__, Runner()
    code, shown = updated(run, "99.1.0")
    assert code == 0 and f"Updated: {old} → 99.1.0" in shown
    assert (
        "Installed with pip" in shown
        and f"-m pip install --upgrade git+{update.REPOSITORY}" in shown
    )
    [(command, options)] = run.started
    assert tuple(command) == (*PIP, f"git+{update.REPOSITORY}.git")
    assert options == {"cwd": str(Path.home()), "check": False}
    code, shown = updated(Runner(), old)
    assert code == 0 and f"Still {old}" in shown
    for failure in (3, OSError("gone")):
        code, shown = updated(Runner(failure), old)
        assert (
            code == 1
            and f"did not work (exit code {3 if failure == 3 else 127}). You have {old}" in shown
        )


def test_a_checkout_and_an_unknown_installation_are_left_alone(installed):
    run = Runner()
    editable = {"url": "file:///somewhere", "dir_info": {"editable": True}}
    assert installed(editable) == update.Installation("editable", ())
    code, shown = updated(run, "99.1.0")
    assert code == 0 and "development checkout" in shown and "To update it" not in shown
    installed(env="plain", virtual=False)
    code, shown = updated(run, "99.1.0")
    assert code == 0 and "Could not tell how this Anka was installed" in shown
    assert "-m pip install --upgrade git+" in shown and run.started == []


def test_this_checkout_gets_the_command_for_git(monkeypatch):
    monkeypatch.setattr(update.subprocess, "run", None)  # Nothing may be started.
    monkeypatch.setenv("COLUMNS", "400")
    root = Path(anka.__file__).resolve().parent.parent
    assert update.find_installation().kind == "editable"
    result = CliRunner().invoke(app, ["update"])
    assert result.exit_code == 0, result.output
    assert "development checkout" in result.output and "nothing was changed" in result.output
    if (root / ".git").exists():
        assert "pull" in result.output and "git -C" in result.output
