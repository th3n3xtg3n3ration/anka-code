"""
Anka Model Subsystem - LinUCB Contextual Bandit Model Router
"""

import math
import numpy as np
import logging
from typing import Dict, List, Optional, Tuple
from anka.models.base import ModelAdapter, ModelCapabilities

logger = logging.getLogger("anka.models.router")


class LinUCBRouter:
    """LinUCB Contextual Bandit Router for dynamic LLM selection in workflow graphs under budget constraints.
    
    Optimizes: Reward(m) = Quality(m) - lambda * Cost(m)
    Subject to: Cost(m) <= remaining_budget
    """

    def __init__(self, feature_dim: int = 6, alpha: float = 1.0, cost_penalty_lambda: float = 0.5) -> None:
        self.feature_dim = feature_dim
        self.alpha = alpha
        self.cost_penalty_lambda = cost_penalty_lambda
        self._adapters: Dict[str, ModelAdapter] = {}
        
        # LinUCB parameters per model arm: A_m (d x d), b_m (d x 1)
        self._A: Dict[str, np.ndarray] = {}
        self._b: Dict[str, np.ndarray] = {}

    def register_adapter(self, name: str, adapter: ModelAdapter) -> None:
        self._adapters[name] = adapter
        self._A[name] = np.identity(self.feature_dim, dtype=np.float64)
        self._b[name] = np.zeros((self.feature_dim, 1), dtype=np.float64)
        logger.info("Registered model arm '%s' in LinUCB router", name)

    def extract_features(
        self,
        task_complexity: float,
        context_length: int,
        remaining_budget_usd: float,
        urgency: float = 0.5,
        code_density: float = 0.5,
    ) -> np.ndarray:
        """Construct normalized feature vector x in R^d."""
        features = np.array(
            [
                1.0,  # Bias term
                min(1.0, max(0.0, task_complexity)),
                min(1.0, context_length / 100_000.0),
                min(1.0, remaining_budget_usd / 10.0),
                min(1.0, max(0.0, urgency)),
                min(1.0, max(0.0, code_density)),
            ],
            dtype=np.float64,
        ).reshape((self.feature_dim, 1))
        return features

    def select_model(self, features: np.ndarray, remaining_budget_usd: float) -> str:
        """Select optimal model arm maximizing UCB score under budget knapsack constraint."""
        best_arm: Optional[str] = None
        best_score: float = -float("inf")

        for name, adapter in self._adapters.items():
            caps = adapter.capabilities()
            estimated_cost = adapter.calculate_cost(tokens_input=2000, tokens_output=1000)

            # Knapsack constraint check
            if estimated_cost > remaining_budget_usd and len(self._adapters) > 1:
                logger.debug("Skipping arm '%s': estimated cost $%.4f exceeds budget $%.4f", name, estimated_cost, remaining_budget_usd)
                continue

            A_inv = np.linalg.inv(self._A[name])
            theta = np.dot(A_inv, self._b[name])

            # UCB score = theta^T * x + alpha * sqrt(x^T * A_inv * x)
            mean = float(np.dot(theta.T, features)[0, 0])
            var = float(np.dot(np.dot(features.T, A_inv), features)[0, 0])
            confidence_bound = self.alpha * math.sqrt(max(0.0, var))
            
            # Incorporate cost penalty into arm score
            cost_penalty = self.cost_penalty_lambda * (estimated_cost / (remaining_budget_usd + 1e-6))
            score = mean + confidence_bound - cost_penalty

            if score > best_score:
                best_score = score
                best_arm = name

        # Fallback to cheapest model if no arm fits budget constraint
        if best_arm is None:
            best_arm = min(self._adapters.keys(), key=lambda k: self._adapters[k].capabilities().input_cost_per_1m)

        logger.debug("LinUCB selected arm '%s' with score %.4f", best_arm, best_score)
        return best_arm

    def update(self, model_name: str, features: np.ndarray, quality_score: float, cost_usd: float) -> None:
        """Update LinUCB covariance matrix and reward vector for chosen model arm."""
        if model_name not in self._adapters:
            return

        # Reward formulation: R = quality - lambda * normalized_cost
        normalized_cost = min(1.0, cost_usd / 0.50)
        reward = quality_score - (self.cost_penalty_lambda * normalized_cost)

        self._A[model_name] += np.dot(features, features.T)
        self._b[model_name] += reward * features
        logger.debug("Updated LinUCB parameters for arm '%s' with reward %.4f", model_name, reward)
