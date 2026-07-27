"""
Anka Evolution Subsystem - Prioritized Experience Replay Buffer
"""

import math
import random
import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Tuple

logger = logging.getLogger("anka.evolution.replay")


@dataclass
class Experience:
    experience_id: str
    state: Dict[str, Any]
    action: Dict[str, Any]
    reward: float
    next_state: Dict[str, Any]
    td_error: float = 1.0


class PrioritizedExperienceReplay:
    """Prioritized Experience Replay Buffer for off-policy agent learning."""

    def __init__(self, capacity: int = 1000, alpha: float = 0.6, beta: float = 0.4) -> None:
        self.capacity = capacity
        self.alpha = alpha
        self.beta = beta
        self._buffer: List[Experience] = []
        self._priorities: List[float] = []

    def add(self, exp: Experience) -> None:
        priority = (abs(exp.td_error) + 1e-5) ** self.alpha
        if len(self._buffer) >= self.capacity:
            self._buffer.pop(0)
            self._priorities.pop(0)

        self._buffer.append(exp)
        self._priorities.append(priority)

    def sample(self, batch_size: int = 32) -> Tuple[List[Experience], List[float]]:
        if not self._buffer:
            return [], []

        actual_batch = min(batch_size, len(self._buffer))
        total_p = sum(self._priorities)
        probs = [p / total_p for p in self._priorities]

        indices = np_choice = random.choices(range(len(self._buffer)), weights=probs, k=actual_batch)
        samples = [self._buffer[idx] for idx in indices]
        
        # Calculate Importance Sampling weights: w_i = (N * P_i)^(-beta)
        weights = []
        n = len(self._buffer)
        for idx in indices:
            p_i = probs[idx]
            w_i = (n * p_i) ** (-self.beta)
            weights.append(w_i)

        max_w = max(weights) if weights else 1.0
        normalized_weights = [w / max_w for w in weights]

        return samples, normalized_weights

    def size(self) -> int:
        return len(self._buffer)
