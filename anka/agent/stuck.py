"""Notice when the model is stuck: one call keeps failing, or two calls take turns."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Tuple

# The same call failing this often with nothing changed in between. The error text does not
# matter: a model that words its failures differently is stuck all the same.
FAILURE_LIMIT = 3
# Three turns of A, B, A, B, A, B: identical calls, with nothing changed in between.
TAKING_TURNS = 6


def call_key(call: Dict[str, Any]) -> str:
    """Name and arguments identify a call; its id and its result do not."""
    return json.dumps([call.get("name"), call.get("arguments")], sort_keys=True, default=str)


class StuckWatch:
    """Remembers recent calls. The revision counts changes to the project, so that a test
    run again after an edit is a new attempt and never counts as repetition."""

    def __init__(self) -> None:
        self._failures: Dict[Tuple[str, int], int] = {}
        self._recent: List[Tuple[str, int]] = []

    def add(self, call: Dict[str, Any], failed: bool, revision: int) -> bool:
        """Record one call; True when the model is stuck."""
        key = call_key(call)
        stuck = False
        if failed:
            mark = (key, revision)
            self._failures[mark] = self._failures.get(mark, 0) + 1
            stuck = self._failures[mark] >= FAILURE_LIMIT
        self._recent = [*self._recent[-(TAKING_TURNS - 1) :], (key, revision)]
        return stuck or self._taking_turns()

    def _taking_turns(self) -> bool:
        if len(self._recent) < TAKING_TURNS:
            return False
        keys = [key for key, _revision in self._recent]
        if len({revision for _key, revision in self._recent}) != 1:
            return False
        first, second = keys[0], keys[1]
        return first != second and keys == [first, second] * (TAKING_TURNS // 2)
