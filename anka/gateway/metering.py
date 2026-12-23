"""Per-task accounting for every model request, including retries and repairs."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Optional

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
    models: Dict[str, int] = field(default_factory=dict)

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens

    def record(self, response: GatewayResponse) -> None:
        self.requests += 1
        self.prompt_tokens += response.prompt_tokens
        self.completion_tokens += response.completion_tokens
        self.cost_usd += max(0.0, response.cost_usd)
        self.models[response.model_name] = self.models.get(response.model_name, 0) + 1


class MeteredGateway:
    """Wrap a gateway so that no stage can spend outside the task budget."""

    def __init__(self, gateway: Any, model_name: Optional[str] = None) -> None:
        self.gateway = gateway
        self.model_name = model_name
        self.usage = TaskUsage()
        self.max_budget_usd: Optional[float] = None
        self.on_stream: Optional[Callable[[str, str], None]] = None

    def start_task(self, max_budget_usd: Optional[float]) -> None:
        if max_budget_usd is not None and max_budget_usd <= 0:
            raise ValueError("max_budget_usd must be greater than zero")
        self.usage = TaskUsage()
        self.max_budget_usd = max_budget_usd

    async def execute_request(self, request: GatewayRequest) -> GatewayResponse:
        model_name = self.model_name
        if model_name is None:
            resolver = getattr(self.gateway, "default_model", None)
            model_name = resolver() if callable(resolver) else None
        if model_name:
            request.model_name = model_name
        request.on_stream = request.on_stream or self.on_stream
        response = await self.gateway.execute_request(request)
        self.usage.record(response)
        if self.max_budget_usd is not None and self.usage.cost_usd > self.max_budget_usd:
            raise BudgetExceededError(
                f"Task budget exceeded: spent ${self.usage.cost_usd:.4f} "
                f"of ${self.max_budget_usd:.4f}"
            )
        return response
