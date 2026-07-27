"""
Anka Memory Subsystem - Vector DB Wrapper (ChromaDB / Cosine ANN Engine)
"""

import math
import logging
from typing import List, Tuple
from anka.memory.tiers import MemoryItem

logger = logging.getLogger("anka.memory.vector")


def cosine_similarity(vec1: List[float], vec2: List[float]) -> float:
    """Compute cosine similarity between two float vectors."""
    if not vec1 or not vec2 or len(vec1) != len(vec2):
        return 0.0
    dot_product = sum(a * b for a, b in zip(vec1, vec2))
    norm_a = math.sqrt(sum(a * a for a in vec1))
    norm_b = math.sqrt(sum(b * b for b in vec2))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot_product / (norm_a * norm_b)


class VectorStore:
    """Vector embedding database for semantic ANN retrieval."""

    def __init__(self, embedding_dim: int = 128) -> None:
        self.embedding_dim = embedding_dim
        self._index: List[MemoryItem] = []

    def add(self, item: MemoryItem) -> None:
        if item.vector_embedding is None:
            # Generate deterministic mock embedding if none provided
            item.vector_embedding = [
                float((hash(item.content) + i) % 100) / 100.0 for i in range(self.embedding_dim)
            ]
        self._index.append(item)
        logger.debug("Indexed item %s in vector store", item.item_id)

    def search(self, query_embedding: List[float], top_k: int = 5) -> List[Tuple[MemoryItem, float]]:
        """Search top-k most similar items to query vector."""
        results: List[Tuple[MemoryItem, float]] = []
        for item in self._index:
            if item.vector_embedding:
                sim = cosine_similarity(query_embedding, item.vector_embedding)
                results.append((item, sim))
        
        results.sort(key=lambda x: x[1], reverse=True)
        return results[:top_k]
