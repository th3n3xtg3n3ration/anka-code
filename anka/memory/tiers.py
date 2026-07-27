"""
Anka Memory Subsystem - 5-Tier Memory Hierarchy
"""

import time
import math
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional


class MemoryTier(int, Enum):
    L1_WORKING = 1     # In-context token buffer (<1ms access)
    L2_SHORT_TERM = 2  # Recent session turns & tool outputs (<10ms)
    L3_SEMANTIC = 3    # Knowledge Graph + Vector DB hybrid (<100ms)
    L4_PROCEDURAL = 4  # Compressed workflow patterns & anti-patterns (<500ms)
    L5_ARCHIVAL = 5    # Cold disk storage (<2000ms)


@dataclass
class MemoryItem:
    """Represents a discrete item stored within the memory hierarchy."""

    item_id: str = field(default_factory=lambda: f"mem-{uuid.uuid4().hex[:8]}")
    content: str = ""
    tier: MemoryTier = MemoryTier.L1_WORKING
    metadata: Dict[str, Any] = field(default_factory=dict)
    access_count: int = 0
    citation_count: int = 0
    created_at: float = field(default_factory=time.time)
    last_accessed: float = field(default_factory=time.time)
    vector_embedding: Optional[List[float]] = None

    def calculate_relevance(self, current_time: float, lambda_decay: float = 0.001) -> float:
        """Relevance scoring R(item, t) = recency * frequency * importance."""
        recency = math.exp(-lambda_decay * (current_time - self.last_accessed))
        frequency = math.log(1.0 + self.access_count)
        importance = 1.0 + (0.1 * self.citation_count)
        return float(recency * frequency * importance)


class BaseMemoryStorage:
    """Base class for tier memory stores."""

    def __init__(self, tier: MemoryTier, max_capacity: int = 1000) -> None:
        self.tier = tier
        self.max_capacity = max_capacity
        self._items: Dict[str, MemoryItem] = {}

    def put(self, item: MemoryItem) -> str:
        item.tier = self.tier
        self._items[item.item_id] = item
        return item.item_id

    def get(self, item_id: str) -> Optional[MemoryItem]:
        item = self._items.get(item_id)
        if item:
            item.access_count += 1
            item.last_accessed = time.time()
        return item

    def remove(self, item_id: str) -> Optional[MemoryItem]:
        return self._items.pop(item_id, None)

    def list_all(self) -> List[MemoryItem]:
        return list(self._items.values())

    def size(self) -> int:
        return len(self._items)
