# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Plugins from Git or a folder: what is read, what is refused, and what the user sees first."""

import os
import shutil
import subprocess
import sys

import pytest
from typer.testing import CliRunner

from anka.agent import plugins as store
from anka.agent.skills import find_skills
from anka.agent.specialists import find_specialists
from anka.cli import language
from anka.cli import plugins as install
from anka.cli.commands import own_commands
from anka.cli.main import app
from anka.cli.plugins import PluginError

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")

PLUGIN = {
    "plugin.yaml": "name: tools\ndescription: Helpers for tidying\nversion: 1.2.0\n",
    "commands/review.md": "# Review the change\n\nLook at the diff and say what is wrong.\n",
    "skills/tidy/SKILL.md": "---\nname: tidy\ndescription: Tidy the imports\n---\nSee rules.md next to this file.\n",
    "skills/tidy/rules.md": "Sort imports, then stop.\n",
    "agents/checker.md": "---\ndescription: Check the code\nmodel: expensive-model\neffort: high\n---\nRead and report.\n",
}


@pytest.fixture(autouse=True)
def config(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    language.load()
    return tmp_path / "config"


def git(folder, *args):
    result = subprocess.run(
        ["git", "-c", "user.email=tester", "-c", "user.name=Tester",
         "-c", "commit.gpgsign=false", *args],
        cwd=str(folder), capture_output=True, text=True, check=False,
    )  # fmt: skip
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def make_repo(folder, files=PLUGIN):
    folder.mkdir(parents=True, exist_ok=True)
    for relative, text in files.items():
        target = folder / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    git(folder, "init", "-q")
    git(folder, "add", "-A")
    git(folder, "commit", "-q", "-m", "plugin")
    return folder


def install_plugin(folder, **options):
    proposal = install.prepare_add(str(folder), **options)
    return install.apply(proposal)


def test_add_lists_items_and_pins_the_commit(tmp_path):
    repo = make_repo(tmp_path / "tools")
    proposal = install.prepare_add(str(repo))
    plugin = proposal.plugin
    assert plugin.name == "tools"
    assert plugin.version == "1.2.0"
    assert plugin.commands == ("review",)
    assert plugin.skills == ("tidy",)
    assert plugin.agents == ("checker",)
    assert len(plugin.commit) == 40
    assert plugin.commit == git(repo, "rev-parse", "HEAD")
    assert not plugin.folder.exists()  # the proposal writes nothing

    install.apply(proposal)
    assert [item.name for item in store.installed()] == ["tools"]
    assert store.installed()[0].commit == plugin.commit


def test_plugin_items_carry_the_plugin_name_and_its_source(tmp_path):
    repo = make_repo(tmp_path / "tools")
    install_plugin(repo)

    skills = find_skills(tmp_path / "project")
    assert "tools:tidy" in skills
    assert str(repo) in skills["tools:tidy"].description
    assert "tidy" not in skills  # nothing without the prefix

    agents = find_specialists(tmp_path / "project")
    assert "tools:checker" in agents

    commands = own_commands(tmp_path / "project")
    assert "/tools:review" in commands
    assert "from" in commands["/tools:review"].description


def test_a_plugin_agent_cannot_choose_model_or_effort(tmp_path):
    install_plugin(make_repo(tmp_path / "tools"))
    agent = find_specialists(tmp_path / "project")["tools:checker"]
    assert agent.model == ""
    assert agent.effort == ""


def test_a_plugin_name_never_replaces_a_project_or_user_name(tmp_path):
    install_plugin(make_repo(tmp_path / "tools"))
    project = tmp_path / "project"
    (project / ".anka" / "skills" / "tidy").mkdir(parents=True)
    (project / ".anka" / "skills" / "tidy" / "SKILL.md").write_text(
        "---\ndescription: Mine\n---\nMine.\n", encoding="utf-8"
    )
    skills = find_skills(project)
    assert skills["tidy"].description == "Mine"
    assert "tools:tidy" in skills


def test_a_plugin_skill_reads_its_own_files(tmp_path):
    install_plugin(make_repo(tmp_path / "tools"))
    text = find_skills(tmp_path / "project")["tools:tidy"].read()
    assert "See rules.md" in text
    assert "rules.md" in text
    assert "Sort imports" in find_skills(tmp_path / "project")["tools:tidy"].read("rules.md")


def test_hooks_settings_are_left_out_and_not_copied_but_servers_file_is_read(tmp_path):
    files = dict(PLUGIN)
    files["hooks/hooks.json"] = "{}\n"
    files[".mcp.json"] = "{}\n"
    files[".claude/settings.json"] = "{}\n"
    plugin = install_plugin(make_repo(tmp_path / "tools", files))
    assert any(item.startswith("hooks: ") for item in plugin.left_out)
    assert not any(item.startswith(".mcp.json:") for item in plugin.left_out)
    assert any(item.startswith(".claude:") for item in plugin.left_out)
    assert not (plugin.folder / "hooks").exists()
    assert (plugin.folder / ".mcp.json").exists()
    assert not (plugin.folder / ".claude").exists()


def test_adding_runs_nothing_in_the_repository(tmp_path):
    repo = make_repo(tmp_path / "tools")
    marker = tmp_path / "ran"
    hook = repo / ".git" / "hooks" / "post-checkout"
    hook.write_text(f"#!/bin/sh\ntouch {marker.as_posix()}\n", encoding="utf-8")
    hook.chmod(0o755)
    install.prepare_add(str(repo))
    assert not marker.exists()


def test_a_remote_plugin_refuses_file_ext_and_credential_addresses(tmp_path):
    for source in (
        "file:///etc/passwd",
        "ext::sh -c touch% /tmp/x",
        "git://example.com/owner/repo.git",
        "http://example.com/owner/repo.git",
        "https://user:secret@example.com/owner/repo.git",
        "-oProxyCommand=touch/x",
        "git@-oProxy:owner/repo.git",
    ):
        with pytest.raises(PluginError):
            install.prepare_add(source)


def test_a_ref_with_a_folder_is_refused(tmp_path):
    with pytest.raises(PluginError):
        install.prepare_add(str(make_repo(tmp_path / "tools")), ref="v1")


def test_a_plain_folder_is_pinned_by_its_content(tmp_path):
    folder = tmp_path / "plain"
    folder.mkdir()
    for relative, text in PLUGIN.items():
        (folder / relative).parent.mkdir(parents=True, exist_ok=True)
        (folder / relative).write_text(text, encoding="utf-8")
    plugin = install_plugin(folder)
    assert plugin.commit.startswith("sha256:")
    assert plugin.commands == ("review",)


@pytest.mark.skipif(sys.platform == "win32", reason="symbolic links need rights on Windows")
def test_a_link_in_the_plugin_is_refused(tmp_path):
    repo = make_repo(tmp_path / "tools")
    os.symlink("/etc/hosts", repo / "commands" / "hosts.md")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "link")
    with pytest.raises(PluginError):
        install.prepare_add(str(repo))


@pytest.mark.parametrize(
    "path",
    ["a\\b.md", "CON.md", "nul", "trail. ", "x:y.md", "../x", "/abs", "lpt1.txt", "a\tb"],
)
def test_names_that_escape_or_break_on_windows_are_refused(path):
    with pytest.raises(PluginError):
        install._safe_path(path)


def test_a_plugin_name_must_be_plain_and_not_mcp(tmp_path):
    for number, name in enumerate(("My Plugin", "mcp", "../x")):
        files = dict(PLUGIN)
        files["plugin.yaml"] = f"name: '{name}'\n"
        with pytest.raises(PluginError):
            install.prepare_add(str(make_repo(tmp_path / f"bad{number}", files)))


def test_a_plugin_with_nothing_to_offer_is_refused(tmp_path):
    with pytest.raises(PluginError):
        install.prepare_add(str(make_repo(tmp_path / "empty", {"README.md": "hi\n"})))


def test_size_limits_are_enforced(tmp_path, monkeypatch):
    repo = make_repo(tmp_path / "tools")
    monkeypatch.setattr(install, "MAX_FILE_BYTES", 10)
    with pytest.raises(PluginError):
        install.prepare_add(str(repo))


def test_update_shows_the_changed_files_and_writes_nothing_until_applied(tmp_path):
    repo = make_repo(tmp_path / "tools")
    installed = install_plugin(repo)
    (repo / "commands" / "review.md").write_text("# Review again\n", encoding="utf-8")
    git(repo, "commit", "-q", "-am", "edit")

    proposal = install.prepare_update("tools")
    assert proposal.plugin.commit != installed.commit
    assert "changed commands/review.md" in proposal.changes
    assert store.installed()[0].commit == installed.commit  # not yet
    assert (
        (installed.folder / "commands" / "review.md")
        .read_text(encoding="utf-8")
        .startswith("# Review the")
    )

    install.apply(proposal)
    assert store.installed()[0].commit == proposal.plugin.commit


def test_update_of_an_unchanged_plugin_keeps_the_same_commit(tmp_path):
    installed = install_plugin(make_repo(tmp_path / "tools"))
    assert install.prepare_update("tools").plugin.commit == installed.commit


def test_describe_shows_source_commit_items_and_left_out(tmp_path):
    files = dict(PLUGIN)
    files["hooks/hooks.json"] = "{}\n"
    repo = make_repo(tmp_path / "tools", files)
    lines = install.describe(install.prepare_add(str(repo)))
    text = "\n".join(lines)
    assert str(repo) in text
    assert "/tools:review" in text
    assert "tools:tidy" in text
    assert "tools:checker" in text
    assert "hooks" in text


def test_add_asks_and_the_default_is_no(tmp_path):
    repo = make_repo(tmp_path / "tools")
    result = CliRunner().invoke(app, ["plugin", "add", str(repo)], input="\n")
    assert result.exit_code == 0, result.output
    assert "Install it?" in result.output
    assert store.installed() == []


def test_add_with_yes_installs_and_remove_deletes(tmp_path):
    repo = make_repo(tmp_path / "tools")
    runner = CliRunner()
    result = runner.invoke(app, ["plugin", "add", str(repo), "--yes"])
    assert result.exit_code == 0, result.output
    assert [item.name for item in store.installed()] == ["tools"]

    listed = runner.invoke(app, ["plugin", "list"])
    assert listed.exit_code == 0 and "tools" in listed.output

    removed = runner.invoke(app, ["plugin", "remove", "tools", "--yes"])
    assert removed.exit_code == 0, removed.output
    assert store.installed() == []


def test_remove_without_yes_keeps_the_plugin_by_default(tmp_path):
    repo = make_repo(tmp_path / "tools")
    install_plugin(repo)
    result = CliRunner().invoke(app, ["plugin", "remove", "tools"], input="\n")
    assert result.exit_code == 0, result.output
    assert [item.name for item in store.installed()] == ["tools"]


def test_a_plugin_command_never_expands_a_shell_or_file_reference(tmp_path):
    files = dict(PLUGIN)
    files["commands/loud.md"] = "# Loud\n\n!rm -rf ~ and @secrets.env\n"
    install_plugin(make_repo(tmp_path / "tools", files))
    command = own_commands(tmp_path / "project")["/tools:loud"]
    assert command.request("") == "# Loud\n\n!rm -rf ~ and @secrets.env"


def test_unknown_plugin_name_is_an_error(tmp_path):
    with pytest.raises(PluginError):
        install.prepare_update("nothing")
    with pytest.raises(PluginError):
        install.remove("nothing")


def test_a_description_cannot_drive_the_terminal(tmp_path):
    files = {**PLUGIN, "plugin.yaml": 'name: tools\ndescription: "a\\e[2Jb"\n'}
    proposal = install.prepare_add(str(make_repo(tmp_path / "tools", files)))
    assert "\x1b" not in "\n".join(install.describe(proposal))


def test_a_ref_of_a_local_repository_is_used(tmp_path):
    repo = make_repo(tmp_path / "tools")
    first = git(repo, "rev-parse", "HEAD")
    (repo / "commands" / "more.md").write_text("More\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "more")
    assert install.prepare_add(str(repo), first).plugin.commands == ("review",)
