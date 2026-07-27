"""
Anka Orchestrator - Self-Healing Manager & Circuit Breaker
"""

import time
import logging
from enum import Enum
from typing import Dict

logger = logging.getLogger("anka.orchestrator.self_healing")


class CircuitState(str, Enum):
    CLOSED = "CLOSED"      # Normal operation
    OPEN = "OPEN"          # Circuit broken due to repeated failures
    HALF_OPEN = "HALF_OPEN"  # Testing recovery


class CircuitBreaker:
    """Circuit Breaker pattern for remote model adapters and tool sandboxes."""

    def __init__(self, failure_threshold: int = 3, cooldown_seconds: float = 30.0) -> None:
        self.failure_threshold = failure_threshold
        self.cooldown_seconds = cooldown_seconds
        self.failure_count = 0
        self.state = CircuitState.CLOSED
        self.last_failure_time: float = 0.0

    def record_success(self) -> None:
        self.failure_count = 0
        self.state = CircuitState.CLOSED

    def record_failure(self) -> None:
        self.failure_count += 1
        self.last_failure_time = time.time()
        if self.failure_count >= self.failure_threshold:
            self.state = CircuitState.OPEN
            logger.warning("Circuit Breaker state changed to OPEN (failures=%d)", self.failure_count)

    def allow_execution(self) -> bool:
        if self.state == CircuitState.CLOSED:
            return True
        if self.state == CircuitState.OPEN:
            if time.time() - self.last_failure_time >= self.cooldown_seconds:
                self.state = CircuitState.HALF_OPEN
                logger.info("Circuit Breaker state changed to HALF_OPEN (cooldown passed)")
                return True
            return False
        return True  # HALF_OPEN allows test trial


class SelfHealingManager:
    """Manages failure recovery actions for broken agent processes or model adapters."""

    def __init__(self) -> None:
        self._circuit_breakers: Dict[str, CircuitBreaker] = {}

    def get_circuit_breaker(self, target_name: str) -> CircuitBreaker:
        if target_name not in self._circuit_breakers:
            self._circuit_breakers[target_name] = CircuitBreaker()
        return self._circuit_breakers[target_name]
