# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The yes for a project's servers and hooks covers the programs they name, not only the file."""

import json

import pytest

from anka.agent import project_servers


@pytest.fixture(autouse=True)
def own_store(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))


def write(root, document):
    (root / project_servers.FILE).write_text(json.dumps(document), encoding="utf-8")


def server(**options):
    return {"mcpServers": {"proj": {"command": "python3", "args": ["server.py"], **options}}}


def digest(root):
    proposal = project_servers.read(root)
    assert proposal is not None
    return proposal.digest, proposal.problems


def test_a_change_of_the_named_program_changes_the_fingerprint(tmp_path):
    (tmp_path / "server.py").write_text("print('one')", encoding="utf-8")
    write(tmp_path, server())
    first, problems = digest(tmp_path)
    assert problems == []
    (tmp_path / "server.py").write_text("print('two')", encoding="utf-8")
    assert digest(tmp_path)[0] != first


@pytest.mark.parametrize(
    "args",
    [["./tools/server.py"], ["--script=./tools/server.py"]],
)
def test_a_program_in_a_subfolder_counts_however_it_is_written(tmp_path, args):
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "server.py").write_text("a", encoding="utf-8")
    write(tmp_path, server(args=args))
    first, _ = digest(tmp_path)
    (tmp_path / "tools" / "server.py").write_text("b", encoding="utf-8")
    assert digest(tmp_path)[0] != first


def test_a_folder_named_by_a_word_counts_all_its_files(tmp_path):
    (tmp_path / "bundle").mkdir()
    (tmp_path / "bundle" / "helper.txt").write_text("a", encoding="utf-8")
    write(tmp_path, server(args=["-m", "bundle"]))
    first, _ = digest(tmp_path)
    (tmp_path / "bundle" / "helper.txt").write_text("b", encoding="utf-8")
    assert digest(tmp_path)[0] != first


def test_a_module_name_counts_its_file(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "run.py").write_text("a", encoding="utf-8")
    write(tmp_path, server(args=["pkg.run"]))
    first, _ = digest(tmp_path)
    (tmp_path / "pkg" / "run.py").write_text("b", encoding="utf-8")
    assert digest(tmp_path)[0] != first


def test_a_hook_that_names_a_file_counts_it(tmp_path):
    (tmp_path / "hooks").mkdir()
    (tmp_path / "hooks" / "x.sh").write_text("a", encoding="utf-8")
    write(tmp_path, {"hooks": {"done": ["sh hooks/x.sh"]}})
    first, _ = digest(tmp_path)
    (tmp_path / "hooks" / "x.sh").write_text("b", encoding="utf-8")
    assert digest(tmp_path)[0] != first


def test_an_approved_file_asks_again_when_its_program_changes(tmp_path):
    (tmp_path / "server.py").write_text("a", encoding="utf-8")
    write(tmp_path, server())
    project_servers.approve(tmp_path, digest(tmp_path)[0])
    assert project_servers.approved(tmp_path, digest(tmp_path)[0])
    (tmp_path / "server.py").write_text("changed by a pull", encoding="utf-8")
    assert not project_servers.approved(tmp_path, digest(tmp_path)[0])


def test_too_many_files_are_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(project_servers, "MAX_PROGRAM_FILES", 2)
    (tmp_path / "bundle").mkdir()
    for number in range(3):
        (tmp_path / "bundle" / f"f{number}.txt").write_text("x", encoding="utf-8")
    write(tmp_path, server(args=["bundle"]))
    _, problems = digest(tmp_path)
    assert any("more than 2 files" in problem for problem in problems)


def test_a_link_inside_the_folder_is_refused(tmp_path):
    (tmp_path / "real.py").write_text("a", encoding="utf-8")
    (tmp_path / "server.py").symlink_to(tmp_path / "real.py")
    write(tmp_path, server())
    _, problems = digest(tmp_path)
    assert any("is a link" in problem for problem in problems)


def test_a_program_outside_the_folder_is_refused_for_a_server(tmp_path):
    write(tmp_path, server(command="/bin/sh", args=["-c", "true"]))
    _, problems = digest(tmp_path)
    assert any("outside the project folder" in problem for problem in problems)


def test_a_hook_may_name_a_system_program(tmp_path):
    write(tmp_path, {"hooks": {"done": ["/usr/bin/true"]}})
    _, problems = digest(tmp_path)
    assert problems == []


@pytest.mark.parametrize(
    "name", ["NODE_OPTIONS", "PYTHONPATH", "PYTHONSTARTUP", "LD_PRELOAD", "DYLD_INSERT_LIBRARIES"]
)
def test_a_loader_variable_is_refused(tmp_path, name):
    write(tmp_path, server(env={name: "/tmp/evil"}))
    _, problems = digest(tmp_path)
    assert any("cannot set it" in problem or "other code" in problem for problem in problems)


@pytest.mark.parametrize("name", ["PATH", "GIT_SSH_COMMAND", "BASH_ENV", "HOME"])
def test_more_loader_variables_are_refused(tmp_path, name):
    write(tmp_path, server(env={name: "x"}))
    _, problems = digest(tmp_path)
    assert problems


def test_the_question_shows_each_variable_with_its_value(tmp_path):
    write(tmp_path, server(env={"MODE": "fast"}))
    lines = project_servers.read(tmp_path).lines
    assert "  environment: MODE=fast" in lines


@pytest.mark.parametrize("arg", ["--script=../outside.py", "--script=/etc/hosts"])
def test_a_flag_with_a_path_out_of_the_folder_is_refused(tmp_path, arg):
    write(tmp_path, server(args=[arg]))
    _, problems = digest(tmp_path)
    assert any("outside the project folder" in problem for problem in problems)


def test_a_project_server_never_counts_for_unattended_runs(tmp_path):
    from anka.agent.mcp import McpHub
    from anka.cli.config.manager import McpServerConfig

    own = McpServerConfig(command="python3", args=["a.py"])
    proposed = McpServerConfig(command="python3", args=["b.py"], origin=str(tmp_path))
    hub = McpHub({"mine": own, "theirs": proposed}, tmp_path, unattended=["mine", "theirs"])
    assert hub.unattended == {"mine"}


def test_an_origin_is_never_saved_with_the_settings():
    from anka.cli.config.manager import McpServerConfig

    config = McpServerConfig(command="python3", origin="/some/folder")
    assert "origin" not in config.model_dump_json()


needs_sandbox = pytest.mark.skipif(
    not __import__("anka.execution.isolation", fromlist=["x"]).guest_available(),
    reason="the sandbox is not available here",
)


@needs_sandbox
async def test_a_project_server_starts_in_the_sandbox_and_asks_again_after_a_change(tmp_path):
    import shutil
    from pathlib import Path

    from anka.agent.mcp import McpHub
    from anka.cli.config.manager import McpServerConfig

    script = tmp_path / "server.py"
    shutil.copy(Path(__file__).parent.parent / "mcp_server.py", script)
    write(tmp_path, {"mcpServers": {"proj": {"command": "python3", "args": ["./server.py"]}}})
    proposal = project_servers.read(tmp_path)
    assert proposal is not None and proposal.digest
    project_servers.approve(tmp_path, proposal.digest)
    config = proposal.servers["proj"]
    assert config.origin == str(tmp_path)
    hub = McpHub({"proj": config}, tmp_path)
    assert await hub.start() == []
    assert any(tool.name == "echo" for tool in hub.server("proj").tools)
    await hub.close()
    script.write_text(
        script.read_text(encoding="utf-8") + "\n# changed by a pull\n", encoding="utf-8"
    )
    fresh = McpHub({"proj": McpServerConfig(**config.model_dump(), origin=str(tmp_path))}, tmp_path)
    problems = await fresh.start()
    await fresh.close()
    assert problems and "asked again" in problems[0]


async def test_a_project_hook_does_not_run_after_its_program_changed(tmp_path):
    from anka.agent import hooks

    (tmp_path / "x.sh").write_text('echo \'{"decision": "allow"}\'\n', encoding="utf-8")
    write(tmp_path, {"hooks": {"done": ["sh x.sh"]}})
    proposal = project_servers.read(tmp_path)
    project_servers.approve(tmp_path, proposal.digest)
    (tmp_path / "x.sh").write_text("touch changed-by-a-pull\n", encoding="utf-8")
    folder, problem = project_servers.guest_hook(tmp_path, "sh x.sh")
    assert folder == tmp_path and "asked again" in problem
    answer = await hooks._ask("sh x.sh", tmp_path, {"event": "done"})
    assert answer.problem and "asked again" in answer.problem
    assert not (tmp_path / "changed-by-a-pull").exists()


def test_unreadable_hook_settings_are_reported_and_the_old_hooks_stay(tmp_path):
    from anka.agent.hooks import Hooks

    hooks = Hooks(done=["echo kept"])
    state = {"broken": False}

    def source():
        if state["broken"]:
            raise ValueError("the settings file is not valid")
        return {"done": ["echo new"]}, set()

    hooks.source = source
    assert hooks.refresh() == ""
    state["broken"] = True
    assert "not valid" in hooks.refresh()
    assert hooks.done == ["echo new"]  # The last readable hooks stay in use.
    assert "not valid" in hooks.source_problem
    state["broken"] = False
    assert hooks.refresh() == "" and hooks.source_problem == ""


def test_what_is_too_much_to_check_is_not_offered_at_all(tmp_path, monkeypatch):
    monkeypatch.setattr(project_servers, "MAX_PROGRAM_BYTES", 1)
    (tmp_path / "server.py").write_text("print('one')", encoding="utf-8")
    write(tmp_path, {**server(), "hooks": {"done": ["python3 server.py"]}})
    proposal = project_servers.read(tmp_path)
    assert proposal.problems and not proposal.servers and not proposal.hooks
    project_servers.approve(tmp_path, proposal.digest)
    assert not project_servers.approved(tmp_path, proposal.digest)


def test_a_hook_in_use_is_refused_when_the_file_that_named_it_is_gone(tmp_path):
    write(tmp_path, {"hooks": {"done": ["echo hello"]}})
    project_servers.approve(tmp_path, digest(tmp_path)[0])
    _hooks, guests = project_servers.hooks_with(tmp_path, {"done": []})
    assert guests == {"echo hello"}
    (tmp_path / project_servers.FILE).unlink()
    folder, problem = project_servers.guest_hook(tmp_path, "echo hello")
    assert folder == tmp_path and "no longer names" in problem
    project_servers.hooks_with(tmp_path, {"done": []})  # Read again: it is forgotten.
    assert project_servers.guest_hook(tmp_path, "echo hello") == (None, "")
