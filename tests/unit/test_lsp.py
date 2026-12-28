# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Language servers: framing, columns, URIs, give-up rules, and the diagnostics compared with before.

The servers here are tests/lsp_server.py, run without the sandbox so that the tests also pass on
machines with no sandbox; the sandbox itself is covered in test_network_access.py.
"""

import asyncio
import io
import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

from anka.agent import lsp
from anka.agent.lsp import (
    LanguageServers,
    LookupFailure,
    LspServer,
    column,
    locate,
    read_message,
    relative_of,
    server_specs,
)
from anka.cli.config.manager import PERSONAL_SETTINGS, LspServerConfig
from anka.execution.isolation import SandboxedProcess
from anka.execution.process import NEW_GROUP

FAKE = Path(__file__).resolve().parents[1] / "lsp_server.py"
REAL_PROGRAM = lsp._program  # The conftest hides installed servers; these tests look for them.


def unsandboxed(program, root, hidden, scratch):
    process = subprocess.Popen(
        program,
        cwd=str(root),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        **NEW_GROUP,
    )
    return SandboxedProcess(process)


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(lsp, "_program", REAL_PROGRAM)
    monkeypatch.setattr(lsp, "QUIET_SECONDS", 0.05)
    monkeypatch.setattr(lsp, "START_SECONDS", 5.0)
    monkeypatch.setattr(lsp, "ANSWER_SECONDS", 5.0)


def servers_for(root, mode, notices):
    command = shlex.join([sys.executable, str(FAKE), mode])
    settings = {"fake": LspServerConfig(command=command, extensions=[".fake"])}
    return LanguageServers(
        root,
        notices.append,
        settings=settings,
        sandboxed=lambda: True,
        launch=unsandboxed,
    )


class Stream(io.BytesIO):
    """Gives one byte per read, as a pipe may, so that messages arrive in pieces."""

    def read(self, size=-1):
        return super().read(1 if size is None or size < 0 or size > 1 else size)


def framed(message):
    body = f'{{"jsonrpc": "2.0", "id": {message}, "result": "é😀"}}'.encode("utf-8")
    return f"Content-Length: {len(body)}\r\n\r\n".encode("ascii") + body


def test_framing_skips_junk_and_reads_pieces():
    data = b"junk line\n" + framed(1) + framed(2)
    stream = Stream(data)
    assert read_message(stream) == {"jsonrpc": "2.0", "id": 1, "result": "é😀"}
    assert read_message(stream)["id"] == 2
    assert read_message(stream) is None


def test_framing_refuses_a_bad_length_and_keeps_going():
    stream = Stream(b"Content-Length: many\r\n\r\n" + framed(3))
    with pytest.raises(ValueError):
        read_message(stream)
    assert read_message(stream)["id"] == 3


def test_windows_and_posix_uris_map_to_project_paths():
    assert relative_of("file:///c%3A/Work/Proj/src/a.py", "C:\\Work\\Proj") == "src/a.py"
    assert relative_of("file:///C:/Work/Proj/a.py", "c:\\work\\proj") == "a.py"
    assert relative_of("file:///C:/Other/a.py", "C:\\Work\\Proj") is None
    assert relative_of("https://example.com/a.py", "/work/proj") is None
    assert relative_of("file:///work/proj/src/a.py", "/work/proj") == "src/a.py"
    assert relative_of("file:///work/projx/a.py", "/work/proj") is None


def test_columns_count_utf16_units_for_emoji():
    line = "s = '😀'; target()"
    number, index = locate(f"x\n{line}\n", "target", 2)
    assert number == 1
    assert column(line, index, "utf-16") == len("s = '😀'; ".encode("utf-16-le")) // 2 == 10
    assert column(line, index, "utf-8") == len("s = '😀'; ".encode("utf-8"))
    assert column(line, index, "utf-32") == index


def test_locate_finds_whole_names_and_reports_misses():
    assert locate("targets\ntarget\n", "target", None) == (1, 0)
    assert locate("a.target", "a.target", None) == (0, 2)
    # A form feed is not a line end for a server; splitlines() would count one.
    assert locate("a\x0cTarget\nx = target\n", "target", 2) == (1, 4)
    with pytest.raises(LookupFailure):
        locate("nothing here\n", "target", None)
    with pytest.raises(LookupFailure):
        locate("target\n", "target", 5)


def test_a_switched_off_server_is_gone_and_a_user_server_is_added():
    entry = LspServerConfig(command="my-ls --stdio", extensions=[".foo"])
    specs = server_specs({"python": False, "mine": entry})
    names = [spec.name for spec in specs]
    assert "python" not in names
    assert "mine" in names
    assert ("my-ls", "--stdio") in next(s for s in specs if s.name == "mine").commands[0:1]


def test_a_program_inside_the_project_is_not_a_server(tmp_path, monkeypatch):
    bin_folder = tmp_path / "bin"
    bin_folder.mkdir()
    program = bin_folder / ("pylsp.bat" if os.name == "nt" else "pylsp")
    program.write_text("#!/bin/sh\n")
    program.chmod(0o755)
    monkeypatch.setenv("PATH", str(bin_folder))
    assert lsp._program((("pylsp",),), tmp_path) is None
    assert lsp._program((("pylsp",),), tmp_path / "elsewhere") is not None


def test_project_settings_cannot_name_a_language_server():
    assert "lsp" in PERSONAL_SETTINGS


def test_offered_only_with_a_sandbox_and_a_file_of_its_language(tmp_path):
    notices = []
    (tmp_path / "lib.fake").write_text("x\n")
    assert servers_for(tmp_path, "normal", notices).offered()
    no_sandbox = LanguageServers(tmp_path, notices.append, settings={}, sandboxed=lambda: False)
    assert not no_sandbox.offered()


def test_definition_references_hover_and_symbols(tmp_path):
    (tmp_path / "lib.fake").write_text("class Thing:\n    pass\n")
    notices = []
    servers = servers_for(tmp_path, "normal", notices)

    async def ask():
        hover = await servers.lookup("hover", "lib.fake", "Thing", 1)
        definition = await servers.lookup("definition", "lib.fake", "Thing")
        references = await servers.lookup("references", "lib.fake", "Thing")
        symbols = await servers.lookup("symbols", "lib.fake")
        servers.close()
        return hover, definition, references, symbols

    hover, definition, references, symbols = asyncio.run(ask())
    assert hover == "line=0 character=6"
    assert definition == "lib.fake:1: class Thing:"
    assert references == "lib.fake:1: class Thing:"  # The outside place is left out.
    assert symbols == "1: class Thing\n1:   method method"
    assert notices == []


def test_hover_column_is_utf16_on_the_wire(tmp_path):
    (tmp_path / "lib.fake").write_text("s = '😀'; target\n")
    servers = servers_for(tmp_path, "normal", [])

    async def ask():
        text = await servers.lookup("hover", "lib.fake", "target")
        servers.close()
        return text

    assert asyncio.run(ask()) == "line=0 character=10"


def test_utf8_servers_get_utf8_columns(tmp_path):
    (tmp_path / "lib.fake").write_text("s = '😀'; target\n")
    servers = servers_for(tmp_path, "utf8", [])

    async def ask():
        text = await servers.lookup("hover", "lib.fake", "target")
        servers.close()
        return text

    expected = len("s = '😀'; ".encode("utf-8"))
    assert asyncio.run(ask()) == f"line=0 character={expected}"


def test_long_answers_are_cut_and_say_so(tmp_path):
    (tmp_path / "lib.fake").write_text("".join(f"row {n}\n" for n in range(2000)))
    servers = servers_for(tmp_path, "bigresult", [])

    async def ask():
        text = await servers.lookup("references", "lib.fake", "row")
        servers.close()
        return text

    lines = asyncio.run(ask()).splitlines()
    assert len(lines) == lsp.MAX_RESULTS + 1
    assert lines[-1] == "[1970 more; narrow the lookup]"


def test_results_the_files_hide_are_left_out(tmp_path):
    (tmp_path / "lib.fake").write_text("class Thing:\n")
    servers = LanguageServers(
        tmp_path,
        [].append,
        settings={
            "fake": LspServerConfig(
                command=shlex.join([sys.executable, str(FAKE), "normal"]), extensions=[".fake"]
            )
        },
        readable=lambda relative: False,
        sandboxed=lambda: True,
        launch=unsandboxed,
    )

    async def ask():
        text = await servers.lookup("definition", "lib.fake", "Thing")
        servers.close()
        return text

    assert asyncio.run(ask()) == "No definition found for Thing."


def test_a_hanging_server_is_given_up_once(tmp_path, monkeypatch):
    monkeypatch.setattr(lsp, "START_SECONDS", 0.5)
    (tmp_path / "lib.fake").write_text("x\n")
    notices = []
    servers = servers_for(tmp_path, "hang", notices)

    async def ask():
        with pytest.raises(LookupFailure):
            await servers.lookup("hover", "lib.fake", "x")
        with pytest.raises(LookupFailure, match="no language server"):
            await servers.lookup("hover", "lib.fake", "x")

    asyncio.run(ask())
    assert len(notices) == 1
    assert "gave up" in notices[0]
    assert not servers.offered()
    servers.close()


def test_a_server_anka_found_by_itself_is_left_out_without_a_word(tmp_path, monkeypatch):
    monkeypatch.setattr(lsp, "START_SECONDS", 0.5)
    (tmp_path / "lib.fake").write_text("x\n")
    notices = []
    servers = servers_for(tmp_path, "hang", notices)
    assert servers.offered()
    monkeypatch.setattr(lsp, "KNOWN_SERVERS", [spec for spec, _program in servers._candidates()])
    assert asyncio.run(servers.problems({"lib.fake": None})) == ("", "")
    assert notices == [] and not servers.offered()
    servers.close()


def test_the_server_starts_while_the_edit_is_still_asked_about(tmp_path):
    (tmp_path / "lib.fake").write_text("ERROR: broken\n")
    servers = servers_for(tmp_path, "normal", [])

    async def edit():
        servers.warm("lib.fake")
        servers.warm("lib.fake")  # A second edit starts nothing more.
        await servers._warming
        server = servers._servers["fake"]
        process = server.process
        assert server.ready
        _name, found = await servers.problems({"lib.fake": b"fine\n"})
        assert "broken" in found and server.process is process

    asyncio.run(edit())
    servers.close()


def test_a_start_that_its_run_leaves_behind_ends_and_the_next_run_starts_anew(tmp_path):
    (tmp_path / "lib.fake").write_text("ERROR: broken\n")
    servers = servers_for(tmp_path, "normal", [])
    started = []

    async def left():
        servers.warm("lib.fake")
        while servers._servers["fake"].process is None:
            await asyncio.sleep(0)
        started.append(servers._servers["fake"].process)

    asyncio.run(left())
    assert started[0].process.wait(5) is not None
    _name, found = asyncio.run(servers.problems({"lib.fake": b"fine\n"}))
    assert "broken" in found
    servers.close()


def test_a_crashing_server_gives_up_and_its_check_says_nothing(tmp_path):
    (tmp_path / "lib.fake").write_text("ERROR: broken\n")
    notices = []
    servers = servers_for(tmp_path, "crash", notices)
    before = {"lib.fake": None}

    template, problems = asyncio.run(servers.problems(before))
    assert (template, problems) == ("", "")
    assert len(notices) == 1
    assert not servers.offered()
    servers.close()


def test_garbage_before_answers_is_ignored(tmp_path):
    (tmp_path / "lib.fake").write_text("class Thing:\n")
    servers = servers_for(tmp_path, "garbage", [])

    async def ask():
        text = await servers.lookup("hover", "lib.fake", "Thing", 1)
        servers.close()
        return text

    assert asyncio.run(ask()) == "line=0 character=6"


def test_only_errors_the_change_brought_are_reported(tmp_path):
    old = b"ok\nERROR: old problem\n"
    (tmp_path / "lib.fake").write_text("ok\nERROR: old problem\nERROR: new problem\n")
    servers = servers_for(tmp_path, "normal", [])

    async def check():
        result = await servers.problems({"lib.fake": old})
        servers.close()
        return result

    template, problems = asyncio.run(check())
    assert template == "fake language server"
    assert problems == "lib.fake:3: new problem"


def test_errors_in_a_new_file_are_reported(tmp_path):
    (tmp_path / "new.fake").write_text("ERROR: first\n")
    servers = servers_for(tmp_path, "normal", [])

    async def check():
        result = await servers.problems({"new.fake": None})
        servers.close()
        return result

    assert asyncio.run(check())[1] == "new.fake:1: first"


def test_nothing_new_means_nothing_to_say(tmp_path):
    (tmp_path / "lib.fake").write_text("ERROR: same\n")
    servers = servers_for(tmp_path, "normal", [])

    async def check():
        result = await servers.problems({"lib.fake": b"ERROR: same\n"})
        servers.close()
        return result

    assert asyncio.run(check()) == ("", "")


def test_the_server_cannot_change_files(tmp_path):
    (tmp_path / "lib.fake").write_text("class Thing:\n")
    notices = []
    servers = servers_for(tmp_path, "applyedit", notices)

    async def ask():
        await servers.lookup("hover", "lib.fake", "Thing", 1)
        server = servers._servers["fake"]
        for _ in range(100):  # Wait for the server's own report of the refusal.
            if any(
                "applied=False" in item.get("message", "")
                for items in server.diagnostics.values()
                for item in items
            ):
                break
            await asyncio.sleep(0.05)
        servers.close()
        return server

    server_text = (tmp_path / "lib.fake").read_text()
    asyncio.run(ask())
    assert (tmp_path / "lib.fake").read_text() == server_text
    assert notices == []


def test_refusals_are_answered_not_obeyed():
    server = LspServer("x", ["x"], Path("/tmp/project"), lambda: [], unsandboxed, lambda n, r: None)
    result, error = server._on_request("workspace/applyEdit", {"edit": {}})
    assert result == {"applied": False, "failureReason": result["failureReason"]}
    assert error is None
    result, error = server._on_request("window/showDocument", {"uri": "file:///x"})
    assert result == {"success": False}
    _result, error = server._on_request("workspace/unknownThing", {})
    assert error["code"] == -32601


def test_closing_ends_the_server_and_what_it_started(tmp_path):
    (tmp_path / "lib.fake").write_text("class Thing:\n")
    servers = servers_for(tmp_path, "normal", [])

    async def ask():
        await servers.lookup("hover", "lib.fake", "Thing", 1)

    asyncio.run(ask())
    process = servers._servers["fake"].process.process
    servers.close()
    assert process.wait(timeout=10) is not None


def test_code_lookup_is_offered_only_with_a_server_and_hides_secrets(tmp_path):
    from types import SimpleNamespace

    from anka.agent.events import AgentEvents
    from anka.agent.tools import Toolbox
    from anka.conversation.tools import ToolError

    project = tmp_path / "project"
    project.mkdir()
    (project / "lib.fake").write_text("class Thing:\n")
    (project / ".env").write_text("TOKEN=secret\n")
    box = Toolbox(project, AgentEvents())
    box.language_servers = servers_for(project, "normal", [])
    assert "code_lookup" in [spec["name"] for spec in box.specs]
    with pytest.raises(ToolError):
        asyncio.run(box._code_lookup({"action": "hover", "path": ".env", "symbol": "TOKEN"}, None))
    found = asyncio.run(
        box._code_lookup({"action": "definition", "path": "lib.fake", "symbol": "Thing"}, None)
    )
    assert found.content == "lib.fake:1: class Thing:"
    # The new-errors check reads the start of the turn from the checkpoint.
    (project / "lib.fake").write_text("class Thing:\nERROR: new problem\n")
    turn = SimpleNamespace(
        checkpoint=SimpleNamespace(before={"lib.fake": b"class Thing:\n"}, changed=["lib.fake"])
    )
    problems = asyncio.run(box.language_problems(turn))
    assert problems == ("fake language server", "lib.fake:2: new problem")
    box.close()
    box.language_servers = LanguageServers(project, [].append, settings={}, sandboxed=lambda: False)
    assert "code_lookup" not in [spec["name"] for spec in box.specs]


def test_packages_the_server_does_not_know_are_not_errors_and_the_list_is_short(tmp_path):
    lines = ['ERROR: Import "flask" could not be resolved', *(f"ERROR: bad {n}" for n in range(30))]
    (tmp_path / "new.fake").write_text("\n".join(lines) + "\n")
    servers = servers_for(tmp_path, "normal", [])

    async def check():
        result = await servers.problems({"new.fake": None})
        servers.close()
        return result

    shown = asyncio.run(check())[1].splitlines()
    assert shown[0] == "new.fake:2: bad 0"
    assert len(shown) == 21 and shown[-1] == "[10 more]"


def test_typescript_is_started_the_way_its_version_needs(tmp_path, monkeypatch):
    root, tools = tmp_path / "project", tmp_path / "tools"
    root.mkdir()
    package = tools / "node_modules" / "typescript"
    server = tools / "node_modules" / "typescript-language-server" / "cli.mjs"
    for file in (package / "bin" / "tsc", package / "lib" / "tsserver.js", server):
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("", encoding="utf-8")
    installed = {"typescript-language-server": str(server), "tsc": str(package / "bin" / "tsc")}
    monkeypatch.setattr(lsp.shutil, "which", installed.get)
    (package / "package.json").write_text('{"version": "5.9.2"}', encoding="utf-8")
    known = [str(server), "--stdio"]
    assert lsp._typescript(known, root) == (known, str(package / "lib" / "tsserver.js"))
    # From 7 on there is no tsserver.js, and tsc is the server.
    (package / "lib" / "tsserver.js").unlink()
    (package / "package.json").write_text('{"version": "7.1.2"}', encoding="utf-8")
    assert lsp._typescript(known, root)[0] == [installed["tsc"], "--lsp", "--stdio"]
    assert lsp._typescript(None, root)[0] == [installed["tsc"], "--lsp", "--stdio"]
    # An older compiler alone is no server.
    (package / "package.json").write_text('{"version": "5.9.2"}', encoding="utf-8")
    assert lsp._typescript(None, root) == (None, "")


@pytest.mark.parametrize("more", ["", " --lsp"])
def test_a_file_that_the_change_broke_is_named(tmp_path, more):
    (tmp_path / "lib.fake").write_text("DEFINES sum\n")
    (tmp_path / "user.fake").write_text("USES total\n")
    command = shlex.join([sys.executable, str(FAKE), "whole"]) + more
    servers = LanguageServers(
        tmp_path,
        [].append,
        settings={"fake": LspServerConfig(command=command, extensions=[".fake"])},
        sandboxed=lambda: True,
        launch=unsandboxed,
        users=lambda relative: ["user.fake", "gone.fake"],
    )

    async def check():
        result = await servers.problems({"lib.fake": b"DEFINES total\n"})
        servers.close()
        return result

    assert asyncio.run(check())[1] == "user.fake:1: no total"


def test_a_windows_path_in_the_settings_keeps_its_backslashes(monkeypatch):
    entry = LspServerConfig(command=r"C:\tools\server.exe --stdio", extensions=[".fake"])
    with monkeypatch.context() as patch:
        patch.setattr(os, "name", "nt")
        specs = lsp.server_specs({"fake": entry})
    assert specs[-1].commands == ((r"C:\tools\server.exe", "--stdio"),)


def test_a_missing_server_is_said_once_per_project(tmp_path, monkeypatch):
    monkeypatch.setattr(LanguageServers, "says_missing", True)
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "settings"))
    monkeypatch.setattr("anka.agent.lsp.shutil.which", lambda _name: None)
    project = tmp_path / "project"
    project.mkdir()
    (project / "app.py").write_text("x = 1\n")
    notices = []
    LanguageServers(project, notices.append, settings={}, sandboxed=lambda: True).offered()
    assert len(notices) == 1
    assert "Python" in notices[0] and "pip install pyright" in notices[0]
    assert "Anka does not install it" in notices[0]
    again = []
    LanguageServers(project, again.append, settings={}, sandboxed=lambda: True).offered()
    assert again == []  # Told before for this project, so not again after a restart.


def test_no_notice_for_a_language_the_project_does_not_use(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "settings"))
    monkeypatch.setattr("anka.agent.lsp.shutil.which", lambda _name: None)
    (tmp_path / "notes.txt").write_text("plain text\n")
    notices = []
    LanguageServers(tmp_path, notices.append, settings={}, sandboxed=lambda: True).offered()
    assert notices == []
