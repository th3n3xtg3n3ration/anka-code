"""
Unit Tests for Anka Stratified Hybrid Memory & Delta-CRDT Subsystem
"""

import pytest
import time
from anka.memory import (
    MemoryController,
    MemoryItem,
    MemoryTier,
    VectorStore,
    KnowledgeGraph,
    LWWRegister,
    PNCounter,
    DeltaCRDTSynchronizer,
)


@pytest.mark.asyncio
async def test_memory_controller_and_tiers():
    mem_ctrl = MemoryController(agent_id="agent-1")
    
    # Store item in L1
    item1 = mem_ctrl.store_memory(content="def compute_hash(): return 42", tier=MemoryTier.L1_WORKING)
    assert item1.tier == MemoryTier.L1_WORKING
    assert mem_ctrl.stores[MemoryTier.L1_WORKING].size() == 1

    # Perform vector search
    query_vector = [0.1] * 128
    results = mem_ctrl.query_semantic(query_vector, top_k=1)
    assert len(results) == 1
    assert results[0][0].item_id == item1.item_id


@pytest.mark.asyncio
async def test_knowledge_graph():
    kg = KnowledgeGraph()
    n1 = kg.add_node("file_a.py", node_type="file")
    n2 = kg.add_node("parse_ast()", node_type="function")
    
    kg.add_edge("file_a.py", "parse_ast()", relation="defines")
    
    path = kg.find_path("file_a.py", "parse_ast()")
    assert path == ["file_a.py", "parse_ast()"]


@pytest.mark.asyncio
async def test_crdt_synchronization():
    sync1 = DeltaCRDTSynchronizer(agent_id="agent-1")
    sync2 = DeltaCRDTSynchronizer(agent_id="agent-2")

    # LWW Register test
    reg1 = sync1.update_register("state_key", "value_v1")
    time.sleep(0.01)
    reg2 = sync2.update_register("state_key", "value_v2")

    # Merge reg2 into sync1 -> reg2 wins due to later timestamp
    merged_reg = sync1.merge_delta_register("state_key", reg2)
    assert merged_reg.value == "value_v2"

    # PN Counter test
    sync1.increment_counter("hits", 5)
    sync2.increment_counter("hits", 3)

    counter1 = sync1._counters["hits"]
    counter2 = sync2._counters["hits"]

    merged_counter = counter1.merge(counter2)
    assert merged_counter.value() == 8
