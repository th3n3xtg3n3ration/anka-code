"""
Anka Memory Subsystem - Delta-CRDT Multi-Agent State Synchronizer
"""

import time
import logging
from dataclasses import dataclass, field
from typing import Dict, Generic, Optional, TypeVar

T = TypeVar("T")
logger = logging.getLogger("anka.memory.crdt")


@dataclass
class LWWRegister(Generic[T]):
    """Last-Write-Wins Register CRDT using wall timestamp and agent_id tie-breaking."""

    value: T
    timestamp: float = field(default_factory=time.time)
    agent_id: str = "agent-0"

    def merge(self, other: "LWWRegister[T]") -> "LWWRegister[T]":
        """Commutative, associative, idempotent join semi-lattice operation."""
        if other.timestamp > self.timestamp:
            return LWWRegister(value=other.value, timestamp=other.timestamp, agent_id=other.agent_id)
        elif other.timestamp < self.timestamp:
            return self
        else:
            # Lexicographical tie-breaking on agent_id
            if other.agent_id > self.agent_id:
                return LWWRegister(value=other.value, timestamp=other.timestamp, agent_id=other.agent_id)
            return self


@dataclass
class PNCounter:
    """Positive-Negative Counter CRDT for distributed access/citation metrics."""

    p_map: Dict[str, int] = field(default_factory=dict)
    n_map: Dict[str, int] = field(default_factory=dict)

    def increment(self, agent_id: str, amount: int = 1) -> None:
        self.p_map[agent_id] = self.p_map.get(agent_id, 0) + amount

    def decrement(self, agent_id: str, amount: int = 1) -> None:
        self.n_map[agent_id] = self.n_map.get(agent_id, 0) + amount

    def value(self) -> int:
        return sum(self.p_map.values()) - sum(self.n_map.values())

    def merge(self, other: "PNCounter") -> "PNCounter":
        merged_p = {}
        all_p_keys = set(self.p_map.keys()).union(other.p_map.keys())
        for k in all_p_keys:
            merged_p[k] = max(self.p_map.get(k, 0), other.p_map.get(k, 0))

        merged_n = {}
        all_n_keys = set(self.n_map.keys()).union(other.n_map.keys())
        for k in all_n_keys:
            merged_n[k] = max(self.n_map.get(k, 0), other.n_map.get(k, 0))

        return PNCounter(p_map=merged_p, n_map=merged_n)


class DeltaCRDTSynchronizer:
    """Manages Delta-CRDT state synchronization across multi-agent memory nodes."""

    def __init__(self, agent_id: str) -> None:
        self.agent_id = agent_id
        self._registers: Dict[str, LWWRegister] = {}
        self._counters: Dict[str, PNCounter] = {}

    def update_register(self, key: str, value: T) -> LWWRegister[T]:
        reg = LWWRegister(value=value, timestamp=time.time(), agent_id=self.agent_id)
        self._registers[key] = reg
        return reg

    def merge_delta_register(self, key: str, delta: LWWRegister[T]) -> LWWRegister[T]:
        if key not in self._registers:
            self._registers[key] = delta
        else:
            self._registers[key] = self._registers[key].merge(delta)
        logger.debug("Merged CRDT register '%s'", key)
        return self._registers[key]

    def increment_counter(self, key: str, amount: int = 1) -> int:
        if key not in self._counters:
            self._counters[key] = PNCounter()
        self._counters[key].increment(self.agent_id, amount)
        return self._counters[key].value()

    def merge_delta_counter(self, key: str, delta: PNCounter) -> PNCounter:
        if key not in self._counters:
            self._counters[key] = delta
        else:
            self._counters[key] = self._counters[key].merge(delta)
        return self._counters[key]
