# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Notebooks: cells as text, one cell edited at a time, the other parts left as they were."""

import json

import pytest

from anka.agent.events import FileChange
from anka.agent.notebooks import NotebookError, edit_cells, read_notebook
from anka.execution.changes import as_patch
from tests.scripted import MODEL, call
from tests.unit.test_agent import YES, make, project  # noqa: F401


def notebook(indent=1, crlf=False):
    cells = [
        {"cell_type": "markdown", "metadata": {}, "id": "a1", "source": ["# Title\n", "Notes"]},
        {
            "cell_type": "code",
            "execution_count": 3,
            "id": "b2",
            "metadata": {"tags": ["keep"]},
            "outputs": [
                {"output_type": "stream", "name": "stdout", "text": ["3\n"]},
                {
                    "output_type": "display_data",
                    "data": {"image/png": "AAAA", "text/plain": ["<Figure>"]},
                },
            ],
            "source": ["x = 1\n", "print(x)"],
        },
        {
            "cell_type": "code",
            "execution_count": None,
            "id": "c3",
            "metadata": {},
            "outputs": [],
            "source": "y = 2",
        },
    ]
    data = {
        "cells": cells,
        "metadata": {"kernelspec": {"name": "python3"}},
        "nbformat": 4,
        "nbformat_minor": 5,
    }
    text = json.dumps(data, indent=indent, ensure_ascii=False) + "\n"
    return text.replace("\n", "\r\n") if crlf else text


def test_cells_come_numbered_with_short_outputs_and_no_json():
    shown = read_notebook(notebook())
    assert shown.startswith("## Cell 1 (markdown)\n# Title\nNotes\n")
    assert "## Cell 2 (code)\nx = 1\nprint(x)\n[output]\n3\n[output]\n[picture]\n<Figure>" in shown
    assert "cell_type" not in shown and '"id"' not in shown
    assert "## Cell 3 (code)\ny = 2" in shown


def test_an_edited_cell_loses_its_outputs_and_the_rest_stays(tmp_path):
    raw = notebook()
    after, before_text, after_text = edit_cells(raw, "print(x)", "print(x + 1)")
    data = json.loads(after)
    cell = data["cells"][1]
    assert cell["source"] == ["x = 1\n", "print(x + 1)"]
    assert cell["outputs"] == [] and cell["execution_count"] is None
    assert cell["id"] == "b2" and cell["metadata"] == {"tags": ["keep"]}
    assert data["metadata"] == {"kernelspec": {"name": "python3"}} and data["nbformat"] == 4
    assert data["cells"][0] == json.loads(raw)["cells"][0]
    assert after.endswith("\n") and "\r" not in after
    assert "print(x + 1)" in after_text and "print(x)" in before_text
    assert "[output]\n3" in before_text and "[output]" not in after_text  # What goes is shown.


def test_indent_and_line_ends_of_the_file_are_kept():
    raw = notebook(indent=2, crlf=True)
    after, _, _ = edit_cells(raw, "y = 2", "y = 3")
    assert after.count("\n") == after.count("\r\n")
    assert '\n  "cells": [' in after.replace("\r\n", "\n")


def test_text_in_several_cells_needs_the_line_that_read_file_shows():
    raw = notebook()
    with pytest.raises(NotebookError, match="cells 2, 3 hold this text; give the line"):
        edit_cells(raw, "= ", "== ")
    shown = read_notebook(raw).splitlines()
    for line, cell, source in (
        (shown.index("x = 1") + 1, 1, ["x == 1\n", "print(x)"]),
        (shown.index("y = 2") + 1, 2, ["y == 2"]),
    ):
        after, _, _ = edit_cells(raw, "= ", "== ", line)
        assert json.loads(after)["cells"][cell]["source"] == source
    after, _, _ = edit_cells(raw, "= ", "== ", every=True)
    assert [c["source"] for c in json.loads(after)["cells"][1:]] == [
        ["x == 1\n", "print(x)"],
        ["y == 2"],
    ]


def test_a_head_line_in_the_new_text_begins_a_new_cell():
    new = "y = 2\n\n## Cell (markdown)\nWhy\n## Cell 5 (code)\nz = 3\n"
    after, before_text, after_text = edit_cells(notebook(), "y = 2", new)
    cells = json.loads(after)["cells"]
    assert [c["cell_type"] for c in cells] == ["markdown", "code", "code", "markdown", "code"]
    assert [c["source"] for c in cells[2:]] == [["y = 2"], ["Why"], ["z = 3"]]
    assert cells[2]["id"] == "c3" and len({c["id"] for c in cells}) == 5
    assert "outputs" not in cells[3] and cells[4]["outputs"] == []
    assert "## Cell 5 (code)\nz = 3" in after_text and "Why" not in before_text


def test_a_file_on_one_line_and_escaped_letters_stay_so():
    raw = json.dumps(json.loads(notebook().replace("Notes", "Größe")))
    assert "\\u00f6" in raw
    after, _, _ = edit_cells(raw, "y = 2", "y = 3")
    assert "\n" not in after and "\\u00f6" in after


def test_a_missing_text_is_explained():
    with pytest.raises(NotebookError, match="no cell holds this text"):
        edit_cells(notebook(), "nothing", "z")
    with pytest.raises(NotebookError, match="not valid JSON"):
        read_notebook("{ nope")
    with pytest.raises(NotebookError, match="has no cells"):
        read_notebook('{"a": 1}')


def test_the_diff_shows_the_source_not_the_json():
    raw = notebook()
    after, before_text, after_text = edit_cells(raw, "x = 1", "x = 5")
    change = FileChange("n.ipynb", raw.encode(), after.encode(), readable=(before_text, after_text))
    patch = as_patch([change])
    assert "-x = 1" in patch and "+x = 5" in patch
    assert "cell_type" not in patch


async def test_the_model_reads_and_edits_one_cell(project):  # noqa: F811
    (project / "lab.ipynb").write_text(notebook(), encoding="utf-8")
    agent, gateway, events = make(
        project,
        call("read_file", path="lab.ipynb"),
        call("edit_file", path="lab.ipynb", line=5, old_text="x = 1", new_text="x = 7"),
        "Done.",
        answers=[YES],
    )
    await agent.run("go", model=MODEL)
    first, _second = gateway.results()
    assert "## Cell 2 (code)" in first and "cell_type" not in first
    saved = json.loads((project / "lab.ipynb").read_text(encoding="utf-8"))
    assert saved["cells"][1]["source"] == ["x = 7\n", "print(x)"]
    assert saved["cells"][1]["outputs"] == []
    asked = events.asked[0]
    assert "+x = 7" in as_patch([asked.change])


async def test_a_broken_notebook_is_repaired_as_text_and_none_is_written_as_text(project):  # noqa: F811
    (project / "lab.ipynb").write_text('{"cells": [,]}\n', encoding="utf-8")
    agent, gateway, _events = make(
        project,
        call("read_file", path="lab.ipynb"),
        call("edit_file", path="lab.ipynb", line=1, old_text="[,]", new_text="[]"),
        call("write_file", path="new.ipynb", content="## Cell 1 (code)\nx = 1\n"),
        "Done.",
        answers=[YES],
    )
    await agent.run("go", model=MODEL)
    assert '1: {"cells": [,]}' in gateway.results()[0]
    assert (project / "lab.ipynb").read_text(encoding="utf-8") == '{"cells": []}\n'
    assert "holds JSON with cells" in gateway.results()[2]
    assert not (project / "new.ipynb").exists()
