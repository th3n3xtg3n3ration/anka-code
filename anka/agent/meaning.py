# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Find memories by meaning, with the vectors of a local embedding model.

Only the vectors are compared here; the model is asked elsewhere. Without a model there is
no ranking, and word search is all the user gets.
"""

import math
from typing import List, Sequence, Tuple

# Below this a match is shown as no match. Chosen by hand; it is not measured yet.
MIN_SCORE = 0.35


def cosine(one: Sequence[float], other: Sequence[float]) -> float:
    """Return the cosine of the angle between two vectors; 0.0 when one of them is empty or zero."""
    if not one or len(one) != len(other):
        return 0.0
    dot = sum(a * b for a, b in zip(one, other))
    size = math.sqrt(sum(a * a for a in one)) * math.sqrt(sum(b * b for b in other))
    if size == 0 or math.isnan(size):
        return 0.0
    return dot / size


def ranked(
    query: Sequence[float], vectors: Sequence[Sequence[float]], limit: int = 5
) -> List[Tuple[int, float]]:
    """Return the positions of the closest vectors, best first, above MIN_SCORE."""
    scored = [(index, cosine(query, vector)) for index, vector in enumerate(vectors)]
    scored = [item for item in scored if item[1] >= MIN_SCORE]
    scored.sort(key=lambda item: (-item[1], item[0]))
    return scored[:limit]
