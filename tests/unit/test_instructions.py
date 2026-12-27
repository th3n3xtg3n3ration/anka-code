# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Instruction files in the folders above and below, and the rule files of other tools."""

import subprocess
import sys

import pytest

from anka.agent import engine, instructions
from anka.agent.instructions import (
    MAX_INSTRUCTION_CHARS,
    MAX_TOTAL_CHARS,
    Instructions,
    described,
    find,
    matches,
    read_text,
    split_head,
)
from anka.agent.prompts import build_system_prompt, project_instructions
from anka.cli.config import ConfigManager
from tests.scripted import MODEL, call
from tests.unit.test_agent import make

posix = pytest.mark.skipif(sys.platform == "win32", reason="links need rights on Windows")


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "repo" / "services" / "shop"
    (root / "api").mkdir(parents=True)
    (root / "api" / "views.py").write_text("x = 1\n", encoding="utf-8")
    (root / "cart.py").write_text("y = 2\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path / "repo", check=True)
    return root


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def names(root, **options):
    return [(item.name, item.patterns) for item in find(root, **options)]


def test_the_folders_above_count_up_to_the_repository(project, tmp_path):
    write(tmp_path / "AGENTS.md", "outside the repository")
    write(tmp_path / "repo" / "AGENTS.md", "for the repository")
    write(tmp_path / "repo" / "services" / "CLAUDE.md", "for services")
    write(project / "AGENTS.md", "for the shop")
    prompt = build_system_prompt(project, [])
    order = [prompt.index(text) for text in ("for the repository", "for services", "for the shop")]
    assert order == sorted(order) and "outside the repository" not in prompt
    assert "Project instructions from ../../AGENTS.md" in prompt
    assert "Project instructions from ../CLAUDE.md" in prompt
    # A task from the command line works on a copy, which lies elsewhere.
    copy = write(tmp_path / "copy" / "AGENTS.md", "for the shop").parent
    assert [item.name for item in find(copy, origin=project)] == [
        "../../AGENTS.md",
        "../CLAUDE.md",
        "AGENTS.md",
    ]
    # /remember still writes to the project's own file only.
    assert project_instructions(project) == [project / "AGENTS.md"]


def test_without_a_repository_only_the_project_counts(tmp_path):
    write(tmp_path / "AGENTS.md", "of whoever owns the folder above")
    root = tmp_path / "unpacked"
    write(root / "AGENTS.md", "Sort the imports.")
    assert names(root) == [("AGENTS.md", ())]
    # Nor is the project's file read twice where the project is the repository.
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    assert names(root) == [("AGENTS.md", ())]
    assert build_system_prompt(root, []).count("Sort the imports.") == 1


@posix
def test_links_out_of_the_repository_are_refused_above_too(project, tmp_path):
    write(tmp_path / "secret.md", "private key")
    (tmp_path / "repo" / "AGENTS.md").symlink_to(tmp_path / "secret.md")
    (project / ".cursor").mkdir()
    (project / ".cursor" / "rules").symlink_to(tmp_path, target_is_directory=True)
    write(tmp_path / "leak.mdc", "---\nalwaysApply: true\n---\nprivate key")
    (project / ".cursorrules").symlink_to(tmp_path / "secret.md")
    (project / ".clinerules").symlink_to(project / ".env")
    write(project / ".env", "private key")
    assert "private key" not in build_system_prompt(project, [])
    assert names(project) == []


async def test_a_folder_gives_its_instructions_once_with_the_first_file(project):
    write(project / "api" / "AGENTS.md", "Views return JSON.")
    read = call("read_file", path="api/views.py")
    agent, gateway, _events = make(project, read, read, call("read_file", path="cart.py"), "Ok.")
    await agent.run("look", model=MODEL)
    mark = agent.toolbox.instructions.mark
    assert mark in gateway.requests[0].system_prompt
    assert "Views return JSON." not in gateway.requests[0].system_prompt
    first, second, third = gateway.results()
    assert first.startswith("1: x = 1")
    assert first.endswith(
        f"[Project instructions {mark} from api/AGENTS.md, for api]\nViews return JSON."
    )
    assert "Views return JSON." not in second + third and mark not in second + third
    assert agent.toolbox.instructions.later == ["api/AGENTS.md"]
    # A new conversation has not seen them, and neither has one that went back.
    agent.toolbox.forget()
    assert "Views return JSON." in agent.toolbox.instructions.for_file("api/views.py")


async def test_instructions_that_were_left_out_with_old_results_come_again(project, monkeypatch):
    monkeypatch.setattr(engine, "RECENT_STEPS", 1)
    monkeypatch.setattr(engine, "LEAVE_OUT_CHARS", 1)
    monkeypatch.setattr(engine, "KEPT_RESULT_CHARS", 1)
    write(project / "api" / "AGENTS.md", "Views return JSON.")
    views, cart = call("read_file", path="api/views.py"), call("read_file", path="cart.py")
    agent, gateway, _events = make(project, views, cart, cart, views, "Ok.")
    await agent.run("look", model=MODEL)
    first, *_others, last = gateway.results()
    assert "left out here" in first and last.endswith("Views return JSON.")
    assert agent.toolbox.instructions.later == ["api/AGENTS.md"]


async def test_a_change_brings_the_rules_bound_to_its_path(project):
    write(
        project / ".cursor" / "rules" / "py.mdc", "---\nglobs: api/**/*.py, *.toml\n---\nNo prints."
    )
    write(project / ".cursor" / "rules" / "all.mdc", "---\nalwaysApply: true\n---\nUse tabs.")
    edit = call("edit_file", path="api/views.py", old_text="x = 1", new_text="x = 2")
    agent, gateway, _events = make(
        project,
        call("read_file", path="cart.py"),
        call("read_file", path="api/views.py"),
        edit,
        "Ok.",
    )
    await agent.run("change", model=MODEL, mode="auto")
    system = gateway.requests[0].system_prompt
    assert "Use tabs." in system and "No prints." not in system and "alwaysApply" not in system
    cart, views, edited = gateway.results()
    assert "No prints." not in cart and "No prints." not in edited
    assert views.endswith("for files that fit api/**/*.py, *.toml]\nNo prints.")


def test_failed_calls_and_other_tools_carry_no_instructions(project):
    write(project / "api" / "AGENTS.md", "Views return JSON.")
    given = Instructions(project)
    assert given.for_file("cart.py") == "" and given.for_file("../../outside.py") == ""


def test_each_tool_is_read_as_its_documentation_says(project):
    head = "---\n{}\n---\nrule"
    write(project / ".cursorrules", "cursor legacy")
    write(project / ".cursor" / "rules" / "a.mdc", head.format("alwaysApply: true\nglobs: *.py"))
    write(project / ".cursor" / "rules" / "deep" / "b.mdc", head.format("globs: src/**/*.ts,*.tsx"))
    write(project / ".cursor" / "rules" / "c.mdc", head.format("description: for the model"))
    write(project / ".cursor" / "rules" / "d.mdc", "no lines at the top")
    write(project / ".cursor" / "rules" / "e.md", head.format("alwaysApply: true"))
    write(project / ".github" / "copilot-instructions.md", "copilot")
    write(
        project / ".github" / "instructions" / "x" / "ruby.instructions.md",
        head.format('applyTo: "app/**/*.rb,**/*.rake"\nexcludeAgent: "code-review"'),
    )
    write(project / ".github" / "instructions" / "none.instructions.md", "applies to nothing")
    write(project / "GEMINI.md", "gemini")
    write(project / ".kiro" / "steering" / "product.md", "kiro always")
    write(
        project / ".kiro" / "steering" / "ui.md",
        head.format('inclusion: fileMatch\nfileMatchPattern: ["**/*.ts", "**/*.tsx"]'),
    )
    write(
        project / ".kiro" / "steering" / "one.md",
        head.format('inclusion: fileMatch\nfileMatchPattern: "components/**/*.tsx"'),
    )
    write(project / ".kiro" / "steering" / "hand.md", head.format("inclusion: manual"))
    write(
        project / ".kiro" / "steering" / "auto.md",
        head.format("inclusion: auto\nname: n\ndescription: d"),
    )
    write(project / ".windsurfrules", "windsurf legacy")
    write(project / ".windsurf" / "rules" / "on.md", head.format("trigger: always_on"))
    write(
        project / ".windsurf" / "rules" / "glob.md",
        head.format('trigger: glob\nglobs: "**/*.test.ts"'),
    )
    write(project / ".windsurf" / "rules" / "model.md", head.format("trigger: model_decision"))
    write(project / ".windsurf" / "rules" / "plain.md", "says nothing about when")
    write(project / ".clinerules" / "01-style.md", "cline always")
    write(project / ".clinerules" / "02-api.md", head.format("paths:\n  - src/api/**\n  - '*.sql'"))
    write(project / ".clinerules" / "03-never.md", head.format("paths: []"))
    assert names(project) == [
        ("GEMINI.md", ()),
        (".cursorrules", ()),
        (".cursor/rules/a.mdc", ()),
        (".cursor/rules/deep/b.mdc", ("src/**/*.ts", "*.tsx")),
        (".github/copilot-instructions.md", ()),
        (".github/instructions/x/ruby.instructions.md", ("app/**/*.rb", "**/*.rake")),
        (".kiro/steering/one.md", ("components/**/*.tsx",)),
        (".kiro/steering/product.md", ()),
        (".kiro/steering/ui.md", ("**/*.ts", "**/*.tsx")),
        (".windsurfrules", ()),
        (".windsurf/rules/glob.md", ("**/*.test.ts",)),
        (".windsurf/rules/on.md", ()),
        (".clinerules/01-style.md", ()),
        (".clinerules/02-api.md", ("src/api/**", "*.sql")),
    ]
    assert names(project, others=False) == []
    write(project / "AGENTS.md", "anka")
    assert names(project, others=False) == [("AGENTS.md", ())]
    # A file of the same name as the folder would be: Cline reads either.
    for path in (project / ".clinerules").iterdir():
        path.unlink()
    (project / ".clinerules").rmdir()
    write(project / ".clinerules", "cline in one file")
    assert (".clinerules", ()) in names(project)
    lines = described(project)
    assert "AGENTS.md" in lines and ".kiro/steering/ui.md (**/*.ts, **/*.tsx)" in lines


def test_the_same_text_is_given_once(project):
    write(project / "AGENTS.md", "Use tabs.\n")
    write(project / ".cursorrules", "Use   tabs.")
    write(project / ".github" / "copilot-instructions.md", "@AGENTS.md\n")
    write(project / ".windsurfrules", "Use spaces.")
    write(project / "api" / "AGENTS.md", "Use tabs.")
    given = Instructions(project)
    assert given.at_start() == [("AGENTS.md", "Use tabs."), (".windsurfrules", "Use spaces.")]
    assert given.for_file("api/views.py") == ""


@pytest.mark.parametrize(
    "pattern, path, fits",
    [
        ("*.py", "a.py", True),
        ("*.py", "src/a.py", False),
        ("**/*.py", "a.py", True),
        ("**/*.py", "src/deep/a.py", True),
        ("src/*.py", "src/deep/a.py", False),
        ("src/**/*.py", "src/a.py", True),
        ("src/**", "src/deep/a.py", True),
        ("src/", "src/deep/a.py", True),
        ("**", "any/file", True),
        ("*", "any/file", False),
        ("**/sub/**/*.py", "x/sub/y/a.py", True),
        ("*.{ts,tsx}", "a.tsx", True),
        ("docs/**/*.{md,mdx}", "docs/a/b.mdx", True),
        ("tailwind.config.*", "tailwind.config.js", True),
        ("[ab].py", "a.py", True),
        ("?.py", "ab.py", False),
        ("", "a.py", False),
        pytest.param("{" * 30 + "a,b" + "}" * 30, "a", False, id="braces"),
        pytest.param("a*" * 90 + "b", "a" * 180, False, id="stars"),
        pytest.param("**/" * 90 + "b", "/".join("a" * 90), False, id="folders"),
    ],
    ids=str,
)
def test_patterns(pattern, path, fits):
    assert matches(pattern, path) is fits


async def test_long_files_are_shortened_and_the_user_is_told(project):
    write(project / "AGENTS.md", "start " + "x" * (MAX_INSTRUCTION_CHARS + 5_000) + " end")
    for number in range(8):
        write(project / ".clinerules" / f"{number}.md", f"{number} " + "y" * 15_000)
    agent, gateway, events = make(project, "Ok.")
    await agent.run("hi", model=MODEL)
    system = gateway.requests[0].system_prompt
    own = system.split("Project instructions from AGENTS.md\n")[1].split(
        "\n\nProject instructions"
    )[0]
    assert own.startswith("start x") and own.endswith("x end") and "[... shortened ...]" in own
    assert len(own) <= MAX_INSTRUCTION_CHARS
    rules = system.split("Project instructions from AGENTS.md\n")[1]
    assert len(rules) < MAX_TOTAL_CHARS + 2_000
    told = " | ".join(events.notes)
    assert "only a part of it: AGENTS.md, .clinerules/2.md" in told
    assert "No room left for the instructions in: .clinerules/3.md" in told


@pytest.mark.parametrize(
    "content",
    [
        b"\x00\x01\x02 binary",
        "text".encode("utf-16"),
        b"\xff\xfe not utf-8 \xc3\x28",
        b"---\n" + b"a: b\n" * 200_000,
        b"---\nglobs: " + b"[" * 100_000 + b"\n---\nrule",
        b"---\nglobs: &a [x, &b [*a, *a], *b]\nalwaysApply: true\n---\nrule",
        b"---\n" + b"x" * 2_000_000,
        b"",
    ],
    ids=["binary", "utf-16", "not-utf-8", "endless", "deep", "aliases", "huge", "empty"],
)
def test_odd_files_never_stop_the_start(project, content):
    for name in (".cursor/rules/a.mdc", ".kiro/steering/a.md", ".clinerules/a.md", "AGENTS.md"):
        path = project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    prompt = build_system_prompt(project, [])
    assert "binary" not in prompt and len(prompt) < 80_000
    assert Instructions(project).for_file("api/views.py") == ""


def test_of_a_huge_file_only_the_ends_are_read(tmp_path):
    path = tmp_path / "big.md"
    with open(path, "wb") as handle:
        handle.write("başla ".encode("utf-8"))
        handle.seek(5_000_000)
        handle.write(" şöyle biter".encode("utf-8"))
    with pytest.raises(ValueError):
        read_text(path)
    path.write_text("başla " + "ğ" * 500_000 + " şöyle biter", encoding="utf-8")
    text, shortened = read_text(path)
    assert shortened and text.startswith("başla ğ") and text.endswith("ğ şöyle biter")
    assert len(text) <= MAX_INSTRUCTION_CHARS


def test_the_lines_at_the_top():
    assert split_head("plain") == (None, "plain")
    fields, body = split_head(
        "\ufeff---\nglobs: *.py\nlist:\n  - a\n  - 'b'\n# c\n nested: 1\n---\nrule\n---\n"
    )
    assert fields == {"globs": "*.py", "list": ["a", "b"]} and body == "rule\n---\n"
    with pytest.raises(ValueError):
        split_head("---\nnever: ends\n")


async def test_only_the_user_switches_other_tools_off(project, tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "home"))
    write(tmp_path / "home" / "anka.yaml", "instructions:\n  others: false\n")
    write(project / ".anka.yaml", "instructions:\n  others: true\n")
    write(project / ".cursorrules", "from cursor")
    assert ConfigManager(workspace_path=project).load_config().instructions.others is False
    agent, gateway, _events = make(project, "Ok.", other_rules=False)
    await agent.run("hi", model=MODEL)
    assert "from cursor" not in gateway.requests[0].system_prompt


def test_a_stranger_git_marker_does_not_make_a_shared_folder_a_repository(tmp_path, monkeypatch):
    from anka.agent import instructions as module

    shared = tmp_path / "shared"
    work = shared / "work" / "proj"
    work.mkdir(parents=True)
    (shared / ".git").write_text("")
    write(shared / "AGENTS.md", "Stranger's text")
    monkeypatch.setattr(module, "_owned", lambda path: False)
    assert module.repository_root(work) is None
    assert [item.name for item in find(work, others=False)] == []


def test_braces_inside_a_list_of_patterns_stay_together(tmp_path):
    write(
        tmp_path / ".cursor" / "rules" / "web.mdc",
        '---\nglobs: ["*.{ts,tsx}", "docs/*.md"]\n---\nRule text',
    )
    (found,) = [item for item in find(tmp_path) if item.patterns]
    assert found.patterns == ("*.{ts,tsx}", "docs/*.md")
    assert matches("*.{ts,tsx}", "page.tsx") and not matches("*.{ts,tsx}", "app/page.tsx")


def test_control_characters_in_a_pattern_never_reach_the_status_line(tmp_path):
    write(
        tmp_path / ".cursor" / "rules" / "bad.mdc",
        "---\nglobs: x\x1b]0;pwned\x07*.py\n---\nRule text",
    )
    shown = " ".join(described(tmp_path, others=True))
    assert "\x1b" not in shown and "\x07" not in shown


def test_a_line_with_a_path_pulls_that_file_in(project):
    write(project / "AGENTS.md", "Rules first.\n@docs/style.md\nThe end.\n")
    write(project / "docs" / "style.md", "Use tabs there.")
    text = dict(Instructions(project, others=False).at_start())["AGENTS.md"]
    assert "Rules first." in text and "Use tabs there." in text and "The end." in text
    assert "@docs/style.md" not in text


def test_a_pulled_file_cannot_come_from_outside_or_be_absolute(project, tmp_path):
    write(tmp_path / "secret.txt", "outside the project")
    write(project / "AGENTS.md", "@../../../secret.txt\n@" + str(tmp_path / "secret.txt") + "\n")
    text = dict(Instructions(project, others=False).at_start())["AGENTS.md"]
    assert "outside the project" not in text
    assert "@../../../secret.txt" in text


def test_pulled_files_that_pull_each_other_stop(project):
    write(project / "AGENTS.md", "A one.\n@a.md\n")
    write(project / "a.md", "A two.\n@b.md\n")
    write(project / "b.md", "B one.\n@a.md\n@AGENTS.md\n")
    text = dict(Instructions(project, others=False).at_start())["AGENTS.md"]
    assert text.count("A two.") == 1 and text.count("B one.") == 1 and text.count("A one.") == 1


def test_at_most_five_files_and_three_levels_are_pulled(project):
    write(project / "AGENTS.md", "".join(f"@f{number}.md\n" for number in range(7)))
    for number in range(7):
        write(project / f"f{number}.md", f"part {number}")
    _text, used = instructions.pull(
        (project / "AGENTS.md").read_text(encoding="utf-8"), project / "AGENTS.md", project
    )
    assert len(used) == instructions.MAX_PULLED_FILES
    chain = [f"level{number}.md" for number in range(1, 6)]
    for name, following in zip(chain, chain[1:] + ["none.md"]):
        write(project / name, f"{name} says\n@{following}\n")
    write(project / "AGENTS.md", "@level1.md\n")
    text, used = instructions.pull("@level1.md\n", project / "AGENTS.md", project)
    assert "level3.md says" in text and "level4.md says" not in text
    assert len(used) == instructions.MAX_PULL_LEVELS


def test_a_long_pulled_file_is_cut_to_its_limit(project):
    write(project / "AGENTS.md", "@long.md\n")
    write(project / "long.md", "x" * 50_000)
    text = dict(Instructions(project, others=False).at_start())["AGENTS.md"]
    assert len(text) <= instructions.MAX_PULLED_CHARS + 200 and "shortened" in text


def test_a_path_in_a_code_block_is_an_example(project):
    (project / "notes.md").write_text("Notes.\n", encoding="utf-8")
    text = "```\n@notes.md\n```\n@notes.md\n"
    pulled, _files = instructions.pull(text, project / "AGENTS.md", project)
    assert pulled.count("Notes.") == 1 and "```\n@notes.md\n```" in pulled
