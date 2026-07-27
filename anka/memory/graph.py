"""
Anka Memory Subsystem - Knowledge Graph Engine (Entities, Relations, AST Links)
"""

import logging
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set

logger = logging.getLogger("anka.memory.graph")


@dataclass
class GraphNode:
    node_id: str
    node_type: str  # "function", "class", "file", "concept", "bug"
    properties: Dict[str, str] = field(default_factory=dict)


@dataclass
class GraphEdge:
    source_id: str
    target_id: str
    relation: str  # "calls", "defines", "imports", "depends_on", "fixed_by"
    weight: float = 1.0


class KnowledgeGraph:
    """Property Graph Engine for software engineering structural knowledge."""

    def __init__(self) -> None:
        self._nodes: Dict[str, GraphNode] = {}
        self._edges: List[GraphEdge] = []
        self._adjacency: Dict[str, Set[str]] = {}

    def add_node(self, node_id: str, node_type: str, properties: Optional[Dict[str, str]] = None) -> GraphNode:
        node = GraphNode(node_id=node_id, node_type=node_type, properties=properties or {})
        self._nodes[node_id] = node
        if node_id not in self._adjacency:
            self._adjacency[node_id] = set()
        logger.debug("Added graph node %s (%s)", node_id, node_type)
        return node

    def add_edge(self, source_id: str, target_id: str, relation: str, weight: float = 1.0) -> GraphEdge:
        if source_id not in self._nodes:
            self.add_node(source_id, "unknown")
        if target_id not in self._nodes:
            self.add_node(target_id, "unknown")

        edge = GraphEdge(source_id=source_id, target_id=target_id, relation=relation, weight=weight)
        self._edges.append(edge)
        self._adjacency[source_id].add(target_id)
        logger.debug("Added graph edge: %s -[%s]-> %s", source_id, relation, target_id)
        return edge

    def get_neighbors(self, node_id: str) -> List[GraphNode]:
        target_ids = self._adjacency.get(node_id, set())
        return [self._nodes[tid] for tid in target_ids if tid in self._nodes]

    def find_path(self, start_id: str, target_id: str, max_depth: int = 3) -> List[str]:
        """BFS path finding up to max_depth."""
        if start_id not in self._nodes or target_id not in self._nodes:
            return []

        queue = [(start_id, [start_id])]
        visited = {start_id}

        while queue:
            curr, path = queue.pop(0)
            if curr == target_id:
                return path

            if len(path) <= max_depth:
                for neighbor in self._adjacency.get(curr, set()):
                    if neighbor not in visited:
                        visited.add(neighbor)
                        queue.append((neighbor, path + [neighbor]))

        return []
