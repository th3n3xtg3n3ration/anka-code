"""
Anka Memory Subsystem - Generational Garbage Collector Daemon
"""

import time
import logging
from typing import Dict, List, Tuple
from anka.memory.tiers import MemoryItem, MemoryTier, BaseMemoryStorage

logger = logging.getLogger("anka.memory.gc")


class GenerationalGC:
    """Heat-score based memory promotion and demotion daemon."""

    PROMOTION_THRESHOLDS: Dict[MemoryTier, float] = {
        MemoryTier.L2_SHORT_TERM: 3.0,
        MemoryTier.L3_SEMANTIC: 5.0,
        MemoryTier.L4_PROCEDURAL: 10.0,
    }

    DEMOTION_THRESHOLDS: Dict[MemoryTier, float] = {
        MemoryTier.L1_WORKING: 0.1,
        MemoryTier.L2_SHORT_TERM: 0.2,
        MemoryTier.L3_SEMANTIC: 0.5,
    }

    def __init__(self, tier_stores: Dict[MemoryTier, BaseMemoryStorage]) -> None:
        self.tier_stores = tier_stores

    def run_compaction_sweep(self) -> Tuple[int, int]:
        """Perform a compaction sweep: return (promoted_count, demoted_count)."""
        current_time = time.time()
        promoted = 0
        demoted = 0

        # Sweep L1 to L4 for potential promotions or demotions
        for tier, store in list(self.tier_stores.items()):
            for item in store.list_all():
                relevance = item.calculate_relevance(current_time)

                # Check for Promotion
                if tier < MemoryTier.L5_ARCHIVAL and tier in self.PROMOTION_THRESHOLDS:
                    threshold = self.PROMOTION_THRESHOLDS[tier]
                    if relevance >= threshold:
                        next_tier = MemoryTier(tier.value + 1)
                        if next_tier in self.tier_stores:
                            store.remove(item.item_id)
                            self.tier_stores[next_tier].put(item)
                            promoted += 1
                            logger.info("Promoted item %s: %s -> %s (relevance=%.2f)", item.item_id, tier.name, next_tier.name, relevance)
                            continue

                # Check for Demotion
                if tier > MemoryTier.L1_WORKING and tier in self.DEMOTION_THRESHOLDS:
                    threshold = self.DEMOTION_THRESHOLDS[tier]
                    if relevance < threshold:
                        prev_tier = MemoryTier(tier.value - 1)
                        if prev_tier in self.tier_stores:
                            store.remove(item.item_id)
                            self.tier_stores[prev_tier].put(item)
                            demoted += 1
                            logger.info("Demoted item %s: %s -> %s (relevance=%.2f)", item.item_id, tier.name, prev_tier.name, relevance)

        return promoted, demoted
