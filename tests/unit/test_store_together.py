# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Two programs of Anka may open the task list for the first time at once."""

import sqlite3

from anka.kernel.store import SCHEMA, TaskStore


class Late:
    """A connection whose look at the columns is old: another program adds them right after it."""

    def __init__(self, path):
        self.path = path
        self.real = sqlite3.connect(path, isolation_level=None)

    def execute(self, line):
        answer = self.real.execute(line).fetchall()
        if line.startswith("PRAGMA"):
            TaskStore(self.path)
        return answer


def test_a_column_that_another_program_added_meanwhile_is_no_error(tmp_path):
    path = tmp_path / "tasks.db"
    late = Late(path)
    late.real.executescript(SCHEMA)
    TaskStore._add_missing_columns(late)
    late.real.close()
    assert TaskStore(path).list(tmp_path) == []
