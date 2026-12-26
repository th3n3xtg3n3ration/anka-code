# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Notice when the model is stuck: one call keeps failing, or two calls take turns.

Results count. A model that waits for a server by checking its health again and again is
making progress as long as the answers change, so only results that look alike, once numbers
are ignored, count as the same.
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Set, Tuple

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


def describe(call: Dict[str, Any]) -> str:
    arguments = json.dumps(call.get("arguments"), ensure_ascii=False, default=str)
    return f"{call.get('name')} {arguments[:200]}"


# So many notes at most in one request, whatever works in between.
MAX_NOTES = 3


class StuckWatch:
    """Remembers recent calls. The revision counts changes to the project, so that a test
    run again after an edit is a new attempt and never counts as repetition.

    The first sign of being stuck gets a note that names another way; the next sign stops.
    A different call that works ends the stuck state."""

    def __init__(self) -> None:
        self._failures: Dict[Tuple[str, int], List[str]] = {}
        self._recent: List[Tuple[str, int, str]] = []
        self._keys: Set[str] = set()  # The calls that make up the stuck state.
        self._warned = False
        self._notes = 0
        self.kind = ""  # "failure", "turns" or "repeat"
        self.label = ""  # What the note names.
        self.times = 0

    def add(self, call: Dict[str, Any], result: str, failed: bool, revision: int) -> bool:
        """Record one call with its result; True when the model is stuck."""
        if call.get("name") in PROGRAM_TOOLS:
            return False
        key, shape = call_key(call), result_shape(result)
        if not failed and key not in self._keys:
            self._warned = False
        stuck = False
        if failed:
            seen = self._failures.setdefault((key, revision), [])
            seen.append(shape)
            if len(seen) >= ANY_FAILURE_LIMIT or (
                len(seen) >= FAILURE_LIMIT and len(set(seen)) == 1
            ):
                self._mark("failure", describe(call), {key}, len(seen))
                stuck = True
        self._recent = [*self._recent[-(TAKING_TURNS - 1) :], (key, revision, shape)]
        if not stuck and self._taking_turns():
            names = sorted({json.loads(key)[0] for key, _revision, _shape in self._recent})
            keys = {key for key, _r, _s in self._recent}
            self._mark("turns", " and ".join(names), keys, TAKING_TURNS)
            stuck = True
        return stuck

    def repeated(self, call: Dict[str, Any], times: int) -> None:
        """The same call gave the same result this often: stuck, as far as a note goes."""
        self._mark("repeat", describe(call), {call_key(call)}, times)

    def first_time(self) -> bool:
        """True the first time this stuck state is met; the next time, the model is stopped."""
        if self._warned or self._notes >= MAX_NOTES:
            return False
        self._warned = True
        self._notes += 1
        return True

    def note(self) -> str:
        """What to tell the model: the call, what happened, and another route to take."""
        if self.kind == "turns":
            return (
                f"[Note: {self.label} took turns {self.times} times, and the results did not "
                "change. Do not alternate them again. Use what you have, search for what you "
                "need, or write the whole file with write_file.]"
            )
        if self.kind == "repeat":
            return (
                f"[Note: {self.label} gave the same result {self.times} times. Do not send it "
                "again as it is. Read the file again with read_file, search, or write the "
                "whole file with write_file.]"
            )
        return (
            f"[Note: {self.label} failed the same way {self.times} times, with nothing changed "
            "in between. Do not send it again as it is. Read the file again with read_file, "
            "write the whole file with write_file, or search for what you need.]"
        )

    def _mark(self, kind: str, label: str, keys: Set[str], times: int) -> None:
        self.kind, self.label, self._keys, self.times = kind, label, keys, times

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
