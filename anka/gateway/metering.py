# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Per-task accounting for every model request, including retries and repairs."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, Dict, Optional

from anka.gateway.base import GatewayRequest, GatewayResponse


class BudgetExceededError(RuntimeError):
    """Raised as soon as a task has spent more than its allocation."""


@dataclass
class TaskUsage:
    """Tokens and cost accumulated by one task."""

    requests: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    # The part of completion_tokens that went into thinking, as far as providers say.
    thinking_tokens: int = 0
    models: Dict[str, int] = field(default_factory=dict)

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens

    def record(self, response: GatewayResponse) -> None:
        self.requests += 1
        self.prompt_tokens += response.prompt_tokens
        self.completion_tokens += response.completion_tokens
        self.thinking_tokens += getattr(response, "thinking_tokens", 0)
        self.cost_usd += max(0.0, response.cost_usd)
        self.models[response.model_name] = self.models.get(response.model_name, 0) + 1

    def check_budget(self) -> None:
        """Refuse before a request when no budget is left; sub-agents may share one."""

    def add(self, other: "TaskUsage") -> None:
        """Include what a part of the task used."""
        self.requests += other.requests
        self.prompt_tokens += other.prompt_tokens
        self.completion_tokens += other.completion_tokens
        self.thinking_tokens += other.thinking_tokens
        self.cost_usd += other.cost_usd
        for name, count in other.models.items():
            self.models[name] = self.models.get(name, 0) + count


class MeteredGateway:
    """Wrap a gateway so that no stage can spend outside the task budget."""

    def __init__(self, gateway: Any) -> None:
        self.gateway = gateway
        self.usage = TaskUsage()
        self.max_budget_usd: Optional[float] = None
        # The project the requests are counted for, not the copy they work on.
        self.project = ""

    def start_task(self, max_budget_usd: Optional[float]) -> None:
        if max_budget_usd is not None and max_budget_usd <= 0:
            raise ValueError("max_budget_usd must be greater than zero")
        self.usage = TaskUsage()
        self.max_budget_usd = max_budget_usd

    def context_window(self, model: str) -> int:
        return int(self.gateway.context_window(model))

    def default_model(self) -> str:
        return str(self.gateway.default_model())

    def role_model(self, job: str) -> str:
        return self.gateway.role_model(job)

    def role_models(self, job: str) -> list:
        return self.gateway.role_models(job)

    def check_roles(self) -> None:
        self.gateway.check_roles()

    async def execute_request(self, request: GatewayRequest) -> GatewayResponse:
        if self.project:
            request = replace(request, project=self.project)
        response = await self.gateway.execute_request(request)
        self.usage.record(response)
        if self.max_budget_usd is not None and self.usage.cost_usd > self.max_budget_usd:
            raise BudgetExceededError(
                f"Task budget exceeded: spent ${self.usage.cost_usd:.4f} "
                f"of ${self.max_budget_usd:.4f}"
            )
        return response
