"""Notice when the model is stuck: one call keeps failing, or two calls take turns.

Results count. A model that waits for a server by checking its health again and again is
making progress as long as the answers change, so only results that look alike, once numbers
are ignored, count as the same.
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Tuple

# Same failure text, ignoring numbers, this often with nothing changed in between: stuck.
FAILURE_LIMIT = 3
# Whatever the failure text, this often with nothing changed in between: stuck.
ANY_FAILURE_LIMIT = 6
# Three turns of A, B, A, B, A, B: identical calls, with nothing changed in between.
TAKING_TURNS = 6
# Program tools wait for a process to start or to say something; they never count alone.
PROGRAM_TOOLS = frozenset({"start_program", "read_program", "stop_program", "watch_program"})
SHAPE_CHARS = 2_000
NUMBER = re.compile(r"\d+")


def call_key(call: Dict[str, Any]) -> str:
    """Name and arguments identify a call; its id and its result do not."""
    return json.dumps([call.get("name"), call.get("arguments")], sort_keys=True, default=str)


def result_shape(result: str) -> str:
    """The result without its numbers, so that times and process ids do not matter."""
    return NUMBER.sub("#", (result or "")[:SHAPE_CHARS])


class StuckWatch:
    """Remembers recent calls. The revision counts changes to the project, so that a test
    run again after an edit is a new attempt and never counts as repetition."""

    def __init__(self) -> None:
        self._failures: Dict[Tuple[str, int], List[str]] = {}
        self._recent: List[Tuple[str, int, str]] = []

    def add(self, call: Dict[str, Any], result: str, failed: bool, revision: int) -> bool:
        """Record one call with its result; True when the model is stuck."""
        if call.get("name") in PROGRAM_TOOLS:
            return False
        key, shape = call_key(call), result_shape(result)
        stuck = False
        if failed:
            seen = self._failures.setdefault((key, revision), [])
            seen.append(shape)
            stuck = len(seen) >= ANY_FAILURE_LIMIT or (
                len(seen) >= FAILURE_LIMIT and len(set(seen)) == 1
            )
        self._recent = [*self._recent[-(TAKING_TURNS - 1) :], (key, revision, shape)]
        return stuck or self._taking_turns()

    def _taking_turns(self) -> bool:
        if len(self._recent) < TAKING_TURNS:
            return False
        if len({revision for _key, revision, _shape in self._recent}) != 1:
            return False
        keys = [key for key, _revision, _shape in self._recent]
        first, second = keys[0], keys[1]
        if first == second or keys != [first, second] * (TAKING_TURNS // 2):
            return False
        for name in (first, second):
            shapes = {shape for key, _revision, shape in self._recent if key == name}
            if len(shapes) != 1:
                return False
        return True
