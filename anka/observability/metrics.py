"""
Anka Observability Subsystem - Prometheus Metrics Collector
"""

import logging
from dataclasses import dataclass, field
from typing import Dict, Any

logger = logging.getLogger("anka.observability.metrics")


@dataclass
class SystemMetrics:
    total_tasks_submitted: int = 0
    total_tasks_completed: int = 0
    total_tasks_failed: int = 0
    total_tokens_used: int = 0
    total_cost_usd: float = 0.0
    active_agent_processes: int = 0
    model_request_counts: Dict[str, int] = field(default_factory=dict)


class PrometheusMetricsCollector:
    """Collects and exports Prometheus-compatible system telemetry."""

    def __init__(self) -> None:
        self.metrics = SystemMetrics()

    def record_task_submitted(self) -> None:
        self.metrics.total_tasks_submitted += 1

    def record_task_completed(self, tokens: int, cost_usd: float, model_name: str) -> None:
        self.metrics.total_tasks_completed += 1
        self.metrics.total_tokens_used += tokens
        self.metrics.total_cost_usd += cost_usd
        self.metrics.model_request_counts[model_name] = self.metrics.model_request_counts.get(model_name, 0) + 1

    def record_task_failed(self) -> None:
        self.metrics.total_tasks_failed += 1

    def export_prometheus_text(self) -> str:
        """Export metrics formatted for Prometheus scraping."""
        lines = [
            f"# HELP anka_tasks_submitted_total Total tasks submitted",
            f"# TYPE anka_tasks_submitted_total counter",
            f"anka_tasks_submitted_total {self.metrics.total_tasks_submitted}",
            f"# HELP anka_tasks_completed_total Total tasks completed",
            f"# TYPE anka_tasks_completed_total counter",
            f"anka_tasks_completed_total {self.metrics.total_tasks_completed}",
            f"# HELP anka_tokens_used_total Total tokens consumed",
            f"# TYPE anka_tokens_used_total counter",
            f"anka_tokens_used_total {self.metrics.total_tokens_used}",
            f"# HELP anka_cost_usd_total Total cost in USD",
            f"# TYPE anka_cost_usd_total counter",
            f"anka_cost_usd_total {self.metrics.total_cost_usd:.6f}",
        ]
        for model, count in self.metrics.model_request_counts.items():
            lines.append(f'anka_model_requests_total{{model="{model}"}} {count}')
        return "\n".join(lines)
