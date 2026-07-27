"""
Anka Model Subsystem - Parallel Speculative Execution Manager
"""

import asyncio
import logging
from typing import Any, Dict, List, Optional
from anka.models.base import ModelAdapter, ModelResponse
from anka.protocols.messages import AnkaMessage

logger = logging.getLogger("anka.models.speculative")


class SpeculativeExecutor:
    """Executes parallel speculative requests across cheap and expensive models to reduce latency."""

    def __init__(self, cheap_adapter: ModelAdapter, expensive_adapter: ModelAdapter) -> None:
        self.cheap_adapter = cheap_adapter
        self.expensive_adapter = expensive_adapter

    async def execute_speculative(
        self,
        messages: List[AnkaMessage],
        system_prompt: Optional[str] = None,
        confidence_threshold: float = 0.8,
    ) -> ModelResponse:
        """Run cheap and expensive adapters speculatively."""
        cheap_task = asyncio.create_task(
            self.cheap_adapter.complete(messages, system_prompt=system_prompt)
        )
        expensive_task = asyncio.create_task(
            self.expensive_adapter.complete(messages, system_prompt=system_prompt)
        )

        try:
            # Wait for cheap task first with timeout
            cheap_resp: ModelResponse = await cheap_task
            
            # Simple heuristic confidence check (e.g. valid non-empty response without truncated finish)
            if cheap_resp.finish_reason == "stop" and len(cheap_resp.content.strip()) > 10:
                # Cancel expensive task if cheap response is confident
                expensive_task.cancel()
                logger.info(
                    "Speculative execution success: Cheap model '%s' satisfied request. Canceled expensive model '%s'.",
                    self.cheap_adapter.model_name, self.expensive_adapter.model_name
                )
                return cheap_resp

        except Exception as e:
            logger.warning("Cheap model speculative call failed: %s. Falling back to expensive model.", e)

        # Fallback to expensive model completion
        expensive_resp: ModelResponse = await expensive_task
        logger.info("Using expensive model '%s' response.", self.expensive_adapter.model_name)
        return expensive_resp
