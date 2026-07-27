"""
Anka Orchestrator - Dynamic Workflow DAG Execution Engine
"""

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Dict, List, Set, Optional

logger = logging.getLogger("anka.orchestrator.dag")


@dataclass
class TaskNode:
    task_id: str
    task_type: str  # "plan", "code", "review", "test"
    description: str
    required_capabilities: Set[str] = field(default_factory=set)
    dependencies: Set[str] = field(default_factory=set)  # task_ids that must complete first
    assigned_agent_id: Optional[str] = None
    completed: bool = False
    result: Optional[str] = None


class WorkflowDAG:
    """DAG Dependency Analyzer and Execution Manager."""

    def __init__(self, workflow_id: str) -> None:
        self.workflow_id = workflow_id
        self._nodes: Dict[str, TaskNode] = {}

    def add_task(
        self,
        task_id: str,
        task_type: str,
        description: str,
        capabilities: Optional[Set[str]] = None,
        dependencies: Optional[Set[str]] = None,
    ) -> TaskNode:
        node = TaskNode(
            task_id=task_id,
            task_type=task_type,
            description=description,
            required_capabilities=capabilities or set(),
            dependencies=dependencies or set(),
        )
        self._nodes[task_id] = node
        logger.debug("Added task node %s to workflow %s", task_id, self.workflow_id)
        return node

    def get_executable_tasks(self) -> List[TaskNode]:
        """Return tasks whose dependencies are fully completed."""
        ready = []
        completed_ids = {tid for tid, node in self._nodes.items() if node.completed}

        for tid, node in self._nodes.items():
            if not node.completed:
                if node.dependencies.issubset(completed_ids):
                    ready.append(node)
        return ready

    def mark_completed(self, task_id: str, result: str) -> None:
        if task_id in self._nodes:
            self._nodes[task_id].completed = True
            self._nodes[task_id].result = result
            logger.info("Workflow %s: Task %s marked COMPLETED", self.workflow_id, task_id)

    def is_finished(self) -> bool:
        return all(node.completed for node in self._nodes.values())
