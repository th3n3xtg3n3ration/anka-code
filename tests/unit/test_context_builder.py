"""Repository context selection tests."""

from anka.context.builder import WorkspaceContextBuilder


def test_file_mentions_are_prioritized_in_context(tmp_path):
    (tmp_path / "alpha.py").write_text("ALPHA = True\n", encoding="utf-8")
    (tmp_path / "target.py").write_text("TARGET = True\n", encoding="utf-8")
    builder = WorkspaceContextBuilder(tmp_path)

    context = builder.build_context("Please inspect @target.py before alpha.py")

    assert context.file_tree[0] == "target.py"
    assert list(context.file_snippets)[0] == "target.py"
