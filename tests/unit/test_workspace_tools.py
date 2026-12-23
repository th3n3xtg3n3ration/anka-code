"""Read-only chat tools and the loop that drives them."""

import subprocess

import pytest

from anka.conversation import ConversationEngine, SessionManager
from anka.conversation.tools import WorkspaceTools
from anka.gateway import GatewayResponse
from anka.tools import GitTool


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    (root / "src").mkdir(parents=True)
    (root / "src/app.py").write_text("def main():\n    return 'needle'\n", encoding="utf-8")
    (root / ".gitignore").write_text("ignored.txt\n", encoding="utf-8")
    (root / "ignored.txt").write_text("needle secret-a", encoding="utf-8")
    (root / "server.pem").write_text("needle secret-b", encoding="utf-8")
    (tmp_path / "outside.txt").write_text("needle secret-c", encoding="utf-8")
    (root / "link.txt").symlink_to(tmp_path / "outside.txt")
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run([*git, "add", "."], cwd=root, check=True)
    subprocess.run([*git, "commit", "-qm", "first"], cwd=root, check=True)
    (root / "server.pem").write_text("changed secret-d", encoding="utf-8")
    (root / "src/app.py").write_text("def main():\n    return 'needle2'\n", encoding="utf-8")
    return root


async def test_tools_read_and_search_the_project(project):
    tools = WorkspaceTools(project)
    assert "2:     return 'needle2'" in await tools.run("read_file", {"path": "src/app.py"})
    assert "src/app.py:2" in await tools.run("search", {"text": "NEEDLE", "pattern": "*.py"})
    assert "+    return 'needle2'" in await tools.run("git_diff", {})
    assert "first" in await tools.run("git_log", {})


async def test_no_tool_reveals_secrets(project):
    tools = WorkspaceTools(project)
    calls = [
        ("read_file", {"path": path})
        for path in ("ignored.txt", "server.pem", "link.txt", "../outside.txt", ".git/config")
    ]
    calls += [
        ("search", {"text": "secret"}),
        ("git_diff", {}),
        ("git_diff", {"path": "server.pem"}),
        ("git_diff", {"path": "--output=stolen"}),
        ("delete_everything", {}),
    ]
    for name, args in calls:
        assert "secret-" not in await tools.run(name, args), (name, args)
    assert not (project / "stolen").exists()


async def test_git_tool_rejects_options_that_write_or_execute(project):
    for args in ("--output=x", "--ext-diff", "--no-index /etc/hosts /dev/null", "--textconv"):
        result = await GitTool(root_path=project).execute(subcommand="diff", args=args)
        assert not result.success
    assert not (project / "x").exists()


def test_named_files_are_recognized(project):
    tools = WorkspaceTools(project)
    for prompt in ("app.py ne yapıyor?", "@src/app.py açıkla", "app.py'yi oku", "(src/app.py)"):
        assert tools.mentioned_files(prompt) == ["src/app.py"]
    assert tools.mentioned_files("server.pem ve ignored.txt içinde ne var, main nedir?") == []


class ToolCallingGateway:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.prompts = []

    async def execute_request(self, request):
        self.prompts.append(request.prompt)
        text = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        return GatewayResponse(text=text, model_name="m", prompt_tokens=5, completion_tokens=1)


def make_engine(project, tmp_path, gateway, seen):
    return ConversationEngine(
        session_manager=SessionManager(tmp_path / "sessions"),
        gateway=gateway,
        tools=WorkspaceTools(project),
        on_tool=lambda name, args: seen.append(name),
    )


async def test_model_uses_a_tool_then_answers(project, tmp_path):
    seen = []
    gateway = ToolCallingGateway(
        '<think>hmm</think>\n```\nTOOL {"name": "read_file", "args": {"path": "src/app.py"}}\n```',
        "It returns needle2.",
    )
    engine = make_engine(project, tmp_path, gateway, seen)
    turn = await engine.execute_turn("What does main return?", override_model="m")
    assert turn.assistant_response == "It returns needle2."
    assert seen == ["read_file"]
    assert "needle2" in gateway.prompts[1]
    assert turn.tokens_used == 12

    stored = SessionManager(tmp_path / "sessions").list_sessions()
    assert [session.turns[0].user_prompt for session in stored] == ["What does main return?"]


async def test_endless_tool_calls_are_stopped(project, tmp_path):
    seen = []
    gateway = ToolCallingGateway('TOOL {"name": "git_log", "args": {}}')
    engine = make_engine(project, tmp_path, gateway, seen)
    with pytest.raises(RuntimeError, match="kept calling tools"):
        await engine.execute_turn("loop", override_model="m")
    assert len(seen) == 6
