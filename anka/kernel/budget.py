"""
Anka AI Kernel - Hierarchical Budget Tree & Conservation Manager
"""

import logging
from dataclasses import dataclass
from typing import Dict, Optional

logger = logging.getLogger("anka.kernel.budget")


@dataclass
class Budget:
    """Resource budget allocated to an agent process."""

    max_tokens: int = 100_000
    max_cost_usd: float = 5.0
    max_wall_clock_seconds: float = 300.0
    max_steps: int = 50
    tokens_used: int = 0
    cost_used: float = 0.0
    steps_used: int = 0
    wall_clock_seconds_used: float = 0.0

    def remaining_tokens(self) -> int:
        return max(0, self.max_tokens - self.tokens_used)

    def remaining_cost(self) -> float:
        return max(0.0, self.max_cost_usd - self.cost_used)

    def remaining_steps(self) -> int:
        return max(0, self.max_steps - self.steps_used)

    def remaining_wall_clock_seconds(self) -> float:
        return max(0.0, self.max_wall_clock_seconds - self.wall_clock_seconds_used)

    def is_exhausted(self) -> bool:
        return (
            self.tokens_used >= self.max_tokens
            or self.cost_used >= self.max_cost_usd
            or self.steps_used >= self.max_steps
            or self.wall_clock_seconds_used >= self.max_wall_clock_seconds
        )


class BudgetTreeManager:
    """Enforces the Budget Conservation Law: Σ child_budgets ≤ remaining(parent)."""

    def __init__(self) -> None:
        self._budgets: Dict[int, Budget] = {}
        self._parent_map: Dict[int, int] = {}

    def register_budget(self, pid: int, ppid: int, budget: Budget) -> bool:
        """Register process budget and verify tree conservation law."""
        if pid in self._budgets or min(
            budget.max_tokens,
            budget.max_steps,
        ) < 0 or min(
            budget.max_cost_usd,
            budget.max_wall_clock_seconds,
        ) < 0:
            return False
        if ppid != 0 and ppid not in self._budgets:
            logger.warning("Cannot register budget for PID %d: parent PID %d is missing", pid, ppid)
            return False
        if ppid != 0:
            parent = self._budgets[ppid]
            sibling_budgets = [
                child_budget
                for child_pid, child_budget in self._budgets.items()
                if self._parent_map.get(child_pid) == ppid
            ]
            available_tokens = parent.remaining_tokens() - sum(
                child.remaining_tokens() for child in sibling_budgets
            )
            available_cost = parent.remaining_cost() - sum(
                child.remaining_cost() for child in sibling_budgets
            )
            available_steps = parent.remaining_steps() - sum(
                child.remaining_steps() for child in sibling_budgets
            )
            available_wall_clock = parent.remaining_wall_clock_seconds() - sum(
                child.remaining_wall_clock_seconds() for child in sibling_budgets
            )
            if (
                budget.max_tokens > available_tokens
                or budget.max_cost_usd > available_cost
                or budget.max_steps > available_steps
                or budget.max_wall_clock_seconds > available_wall_clock
            ):
                logger.warning(
                    "Budget conservation violation by PID %d under parent PID %d",
                    pid,
                    ppid,
                )
                return False

        self._budgets[pid] = budget
        self._parent_map[pid] = ppid
        logger.debug("Registered budget for PID %d (Parent=%d)", pid, ppid)
        return True

    def record_usage(
        self,
        pid: int,
        tokens: int,
        cost: float,
        steps: int = 1,
        wall_clock_seconds: float = 0.0,
    ) -> bool:
        """Record usage and propagate to parent processes in hierarchy."""
        if min(tokens, steps) < 0 or min(cost, wall_clock_seconds) < 0:
            return False

        lineage = []
        curr: Optional[int] = pid
        while curr is not None and curr in self._budgets:
            lineage.append(curr)
            curr = self._parent_map.get(curr)
            if curr == 0:
                break
        if not lineage:
            return False

        for lineage_pid in lineage:
            b = self._budgets[lineage_pid]
            if (
                tokens > b.remaining_tokens()
                or cost > b.remaining_cost()
                or steps > b.remaining_steps()
                or wall_clock_seconds > b.remaining_wall_clock_seconds()
            ):
                logger.warning("Budget usage rejected for PID %d", lineage_pid)
                return False

        for lineage_pid in lineage:
            b = self._budgets[lineage_pid]
            b.tokens_used += tokens
            b.cost_used += cost
            b.steps_used += steps
            b.wall_clock_seconds_used += wall_clock_seconds
        return True

    def get_budget(self, pid: int) -> Optional[Budget]:
        return self._budgets.get(pid)
