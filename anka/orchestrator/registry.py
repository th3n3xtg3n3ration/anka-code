"""
Anka Orchestrator - Agent & Capability Taxonomy Registry
"""

import logging
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set

logger = logging.getLogger("anka.orchestrator.registry")


@dataclass
class AgentCard:
    agent_id: str
    agent_type: str  # "planner", "coder", "reviewer", "debugger", "tester"
    capabilities: Set[str] = field(default_factory=set)  # e.g., {"python.async", "git.commit", "ast.parse"}
    performance_score: float = 0.90  # Historical accuracy [0, 1]
    base_cost_per_task: float = 0.05


class AgentRegistry:
    """Catalog for active agents, capability discovery, and performance tracking."""

    def __init__(self) -> None:
        self._agents: Dict[str, AgentCard] = {}
        self._capability_index: Dict[str, Set[str]] = {}

    def register_agent(self, agent: AgentCard) -> None:
        self._agents[agent.agent_id] = agent
        for cap in agent.capabilities:
            if cap not in self._capability_index:
                self._capability_index[cap] = set()
            self._capability_index[cap].add(agent.agent_id)
        logger.info("Registered agent %s (%s) with capabilities: %s", agent.agent_id, agent.agent_type, agent.capabilities)

    def find_by_capability(self, capability: str) -> List[AgentCard]:
        agent_ids = self._capability_index.get(capability, set())
        return [self._agents[aid] for aid in agent_ids if aid in self._agents]

    def list_all(self) -> List[AgentCard]:
        return list(self._agents.values())
