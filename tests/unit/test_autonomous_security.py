"""Security and transactional-write tests for the autonomous executor."""

from pathlib import Path

import pytest

from anka.execution.autonomous import AutonomousExecutor, ProposedPatch


def patch(path: str, content: str = "new content") -> ProposedPatch:
    return ProposedPatch(
        target_dir=Path("."),
        action_type="PATCH_FILE",
        file_path=path,
        content=content,
        description="test patch",
    )


def test_executor_rejects_workspace_escape(tmp_path):
    executor = AutonomousExecutor(root_path=tmp_path)
    with pytest.raises(RuntimeError, match="Unsafe patch path"):
        executor._apply_patches_transactionally([patch("../outside.txt")])
    assert not (tmp_path.parent / "outside.txt").exists()


def test_executor_rejects_protected_credentials_path(tmp_path):
    executor = AutonomousExecutor(root_path=tmp_path)
    with pytest.raises(RuntimeError, match="Protected patch path"):
        executor._apply_patches_transactionally(
            [patch(".anka/credentials.json", '{"secret": "value"}')]
        )


def test_executor_rolls_back_batch_on_failure(tmp_path):
    target = tmp_path / "existing.txt"
    target.write_text("original", encoding="utf-8")
    executor = AutonomousExecutor(root_path=tmp_path)
    bad_patch = ProposedPatch(
        target_dir=Path("."),
        action_type="UNKNOWN",
        file_path="later.txt",
        content="",
        description="force rollback",
    )

    with pytest.raises(RuntimeError, match="Unsupported patch action"):
        executor._apply_patches_transactionally(
            [patch("existing.txt", "changed"), bad_patch]
        )

    assert target.read_text(encoding="utf-8") == "original"
    assert not (tmp_path / "later.txt").exists()
