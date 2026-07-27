"""
Anka Memory Subsystem - Unified Memory Controller & Auto-Tiering Engine
"""

import logging
from typing import Dict, List, Optional, Tuple
from anka.memory.tiers import MemoryItem, MemoryTier, BaseMemoryStorage
from anka.memory.vector import VectorStore
from anka.memory.graph import KnowledgeGraph
from anka.memory.crdt import DeltaCRDTSynchronizer
from anka.memory.gc import GenerationalGC

logger = logging.getLogger("anka.memory.controller")


class MemoryController:
    """Unified Memory OS Controller managing 5 memory tiers, vector DB, Knowledge Graph, and CRDT sync."""

    def __init__(self, agent_id: str = "agent-0") -> None:
        self.agent_id = agent_id
        
        # Instantiate 5 tier memory stores
        self.stores: Dict[MemoryTier, BaseMemoryStorage] = {
            MemoryTier.L1_WORKING: BaseMemoryStorage(MemoryTier.L1_WORKING, max_capacity=100),
            MemoryTier.L2_SHORT_TERM: BaseMemoryStorage(MemoryTier.L2_SHORT_TERM, max_capacity=500),
            MemoryTier.L3_SEMANTIC: BaseMemoryStorage(MemoryTier.L3_SEMANTIC, max_capacity=2000),
            MemoryTier.L4_PROCEDURAL: BaseMemoryStorage(MemoryTier.L4_PROCEDURAL, max_capacity=5000),
            MemoryTier.L5_ARCHIVAL: BaseMemoryStorage(MemoryTier.L5_ARCHIVAL, max_capacity=100000),
        }

        self.vector_store = VectorStore()
        self.knowledge_graph = KnowledgeGraph()
        self.crdt_sync = DeltaCRDTSynchronizer(agent_id=agent_id)
        self.gc = GenerationalGC(self.stores)

    def store_memory(
        self,
        content: str,
        tier: MemoryTier = MemoryTier.L1_WORKING,
        metadata: Optional[dict] = None,
        embedding: Optional[List[float]] = None,
    ) -> MemoryItem:
        """Store new memory item into specified tier and index in vector store."""
        item = MemoryItem(content=content, tier=tier, metadata=metadata or {}, vector_embedding=embedding)
        self.stores[tier].put(item)
        self.vector_store.add(item)
        self.crdt_sync.update_register(item.item_id, content)
        logger.info("Stored memory item %s in tier %s", item.item_id, tier.name)
        return item

    def query_semantic(self, query_vector: List[float], top_k: int = 5) -> List[Tuple[MemoryItem, float]]:
        """Perform hybrid vector ANN search and update access metrics."""
        results = self.vector_store.search(query_vector, top_k=top_k)
        for item, _ in results:
            item.access_count += 1
            self.crdt_sync.increment_counter(f"access:{item.item_id}")
        return results

    def sweep_gc(self) -> Tuple[int, int]:
        """Trigger generational compaction sweep across memory tiers."""
        return self.gc.run_compaction_sweep()
