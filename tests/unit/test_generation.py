"""
Unit Tests for anka/generation (V2 Project Generation Architecture)
"""

import pytest
from anka.gateway import GatewayResponse
from anka.generation import IntentAnalyzer, FileTreeGenerator, SingleFileCodeGenerator, CodeReviewer, V2ProjectPipeline


class StubGateway:
    def __init__(self, *responses, cost_usd=0.0):
        self.responses = list(responses)
        self.cost_usd = cost_usd

    async def execute_request(self, _request):
        return GatewayResponse(
            text=self.responses.pop(0),
            model_name="stub-model",
            cost_usd=self.cost_usd,
        )


@pytest.mark.asyncio
async def test_intent_analyzer():
    gateway = StubGateway(
        """
        {
          "project_name": "spotify_clone",
          "project_type": "Web App",
          "frontend_stack": "React",
          "backend_stack": "Python FastAPI",
          "database_stack": "PostgreSQL",
          "realtime_stack": "None",
          "change_mode": "create"
        }
        """
    )
    analyzer = IntentAnalyzer(gateway)
    spec = await analyzer.analyze("Create a Spotify clone in React and FastAPI")
    assert spec.project_name is not None
    assert spec.frontend_stack is not None


@pytest.mark.asyncio
async def test_file_tree_generator():
    analyzer_gateway = StubGateway(
        """
        {
          "project_name": "spotify_clone",
          "project_type": "Web App",
          "frontend_stack": "React",
          "backend_stack": "Python FastAPI",
          "database_stack": "None",
          "realtime_stack": "None",
          "change_mode": "create"
        }
        """
    )
    analyzer = IntentAnalyzer(analyzer_gateway)
    gateway = StubGateway(
        '[{"path": "spotify_clone/app.py", "description": "Application"}]'
    )
    tree_gen = FileTreeGenerator(gateway)
    
    spec = await analyzer.analyze("Create a Spotify clone")
    tree = await tree_gen.generate_file_tree("Create a Spotify clone", spec)
    assert len(tree) > 0
    assert "path" in tree[0]


def test_code_reviewer():
    reviewer = CodeReviewer()
    valid_python = "def main():\n    print('Hello World')\n"
    invalid_python = "def main():\n    print('Hello World"
    
    assert reviewer.review_file("app.py", valid_python) is True
    assert reviewer.review_file("app.py", invalid_python) is False


def test_code_reviewer_returns_actionable_feedback():
    reviewer = CodeReviewer()
    valid, feedback = reviewer.review_file_with_feedback("app.py", "def broken(:\n    pass")
    assert valid is False
    assert "line 1" in feedback


@pytest.mark.asyncio
async def test_intent_analyzer_rejects_invalid_json():
    analyzer = IntentAnalyzer(StubGateway("not-json"))
    with pytest.raises(RuntimeError, match="invalid JSON"):
        await analyzer.analyze("Fix the project")


@pytest.mark.asyncio
async def test_pipeline_stops_when_task_budget_is_exceeded(tmp_path):
    gateway = StubGateway(
        """
        {
          "project_name": "budget_test",
          "project_type": "CLI Tool",
          "frontend_stack": "None",
          "backend_stack": "Python",
          "database_stack": "None",
          "realtime_stack": "None",
          "change_mode": "create"
        }
        """,
        '[{"path": "budget_test/app.py", "description": "Application"}]',
        cost_usd=0.6,
    )
    pipeline = V2ProjectPipeline(gateway, root_path=tmp_path)

    with pytest.raises(RuntimeError, match="budget exceeded"):
        await pipeline.run_pipeline("Create an app", max_budget_usd=1.0)


@pytest.mark.asyncio
async def test_pipeline_reports_clear_progress_and_updates_existing_file(tmp_path):
    existing_file = tmp_path / "hello.py"
    existing_file.write_text("print('old')\n", encoding="utf-8")
    gateway = StubGateway(
        """
        {
          "project_name": ".",
          "project_type": "CLI Tool",
          "frontend_stack": "None",
          "backend_stack": "Python",
          "database_stack": "None",
          "realtime_stack": "None",
          "change_mode": "modify"
        }
        """,
        '[{"path": "hello.py", "description": "Application entry point"}]',
        "print('hello')",
    )
    progress_messages = []
    pipeline = V2ProjectPipeline(gateway, root_path=tmp_path)

    patches = await pipeline.run_pipeline(
        "Update hello",
        progress_callback=progress_messages.append,
    )

    assert progress_messages == [
        "Analyzing request",
        "Planning changes",
        "Generating hello.py (1/1)",
    ]
    assert patches[0].action_type == "PATCH_FILE"
