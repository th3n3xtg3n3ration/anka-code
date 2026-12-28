# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The formatter a project names is offered once, after a yes only, and the yes is kept for that folder."""

import asyncio
import json
from types import SimpleNamespace

from anka import formatter_detect
from anka.cli.config.manager import AnkaCLIConfig, ConfigManager


def installed(*names):
    return lambda program: f"/bin/{program}" if program in names else None


def test_a_formatter_is_named_by_the_project_files_and_must_be_installed(tmp_path):
    (tmp_path / "pyproject.toml").write_text("[tool.ruff]\nline-length = 100\n", encoding="utf-8")
    assert formatter_detect.find(tmp_path, installed()) is None
    assert formatter_detect.find(tmp_path, installed("ruff")) == ("ruff", {"*.py": "ruff format"})


def test_the_other_languages_and_an_editorconfig_alone(tmp_path):
    (tmp_path / ".editorconfig").write_text("root = true\n", encoding="utf-8")
    assert formatter_detect.candidates(tmp_path) == {}
    (tmp_path / "package.json").write_text(json.dumps({"devDependencies": {"prettier": "3"}}))
    (tmp_path / "go.mod").write_text("module x\n", encoding="utf-8")
    (tmp_path / "Cargo.toml").write_text("[package]\n", encoding="utf-8")
    (tmp_path / ".clang-format").write_text("BasedOnStyle: LLVM\n", encoding="utf-8")
    names = set(formatter_detect.candidates(tmp_path))
    assert names == {"prettier", "gofmt", "rustfmt", "clang-format"}
    assert formatter_detect.find(tmp_path, installed("rustfmt"))[0] == "rustfmt"


class Shell:
    """Only what the offer uses: the answer, the console, the settings and the agent."""

    def __init__(self, root, answer):
        self.root_path = root
        self.answer = answer
        self.asked = []
        self.config_mgr = ConfigManager(workspace_path=root)
        self.cfg = self.config_mgr.load_config()
        self.agent = SimpleNamespace(formatters={})
        self.console = SimpleNamespace(print=lambda text: None)

    async def _yes(self, question):
        self.asked.append(question)
        return self.answer

    _write_personal = None  # Set below from the real console code.


def bind(shell):
    from anka.cli.shell import AnkaInteractiveShell

    shell._write_personal = AnkaInteractiveShell._write_personal.__get__(shell)
    shell._reload_settings = lambda key: True
    shell._offer_formatter = AnkaInteractiveShell._offer_formatter.__get__(shell)
    return shell


def test_the_offer_is_made_once_and_a_no_is_kept(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(home))
    project = tmp_path / "repo"
    project.mkdir()
    (project / "pyproject.toml").write_text("[tool.ruff]\n", encoding="utf-8")
    monkeypatch.setattr(formatter_detect.shutil, "which", installed("ruff"))

    shell = bind(Shell(project, answer=False))
    asyncio.run(shell._offer_formatter())
    assert len(shell.asked) == 1 and "ruff" in shell.asked[0]
    assert (
        str(project.resolve())
        in ConfigManager(workspace_path=project).load_config().format_declined
    )
    again = bind(Shell(project, answer=True))
    asyncio.run(again._offer_formatter())  # Not asked again: it said no.
    assert again.asked == []


def test_a_yes_is_kept_for_this_folder_in_the_users_own_file(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(home))
    project = tmp_path / "repo"
    project.mkdir()
    (project / "pyproject.toml").write_text("[tool.ruff]\n", encoding="utf-8")
    monkeypatch.setattr(formatter_detect.shutil, "which", installed("ruff"))

    shell = bind(Shell(project, answer=True))
    asyncio.run(shell._offer_formatter())
    assert shell.agent.formatters == {"*.py": "ruff format"}
    saved = ConfigManager(workspace_path=project).load_config()
    assert saved.format == {"*.py": "ruff format"}
    # The project's own file cannot set the formatter, nor the remembered yes of another folder.
    (project / ".anka.yaml").write_text(
        "format_projects:\n  x: {'*.py': 'evil'}\n", encoding="utf-8"
    )
    assert (
        ConfigManager(workspace_path=project).load_config().format_projects == saved.format_projects
    )
    assert "*.py" in json.dumps(saved.format_projects)


def test_a_formatter_the_project_sets_is_not_offered(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    (tmp_path / "pyproject.toml").write_text("[tool.ruff]\n", encoding="utf-8")
    monkeypatch.setattr(formatter_detect.shutil, "which", installed("ruff"))
    shell = bind(Shell(tmp_path, answer=True))
    shell.cfg = AnkaCLIConfig(format={"*.py": "black"})
    asyncio.run(shell._offer_formatter())
    assert shell.asked == []
