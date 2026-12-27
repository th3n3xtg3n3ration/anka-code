# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Fast mode of Claude models: a paid option that answers faster, at a higher price.

The prices are copied from the Anthropic pricing page, "Model pricing" and "Fast mode pricing",
read on the day this was written. A model that is not in the table has no fast mode here.
Anka never guesses a price: the fast price of a model is the one the page gives, and only that.
"""

from typing import Dict, NamedTuple, Optional

FAST_BETA = "fast-mode-2026-02-01"


class FastPrice(NamedTuple):
    """USD per million tokens: the normal price, then the fast one."""

    standard_input: float
    standard_output: float
    fast_input: float
    fast_output: float


FAST_PRICES: Dict[str, FastPrice] = {
    "claude-fable-5-2": FastPrice(8, 40, 16, 80),
    "claude-mythos-5-2": FastPrice(8, 40, 16, 80),
    "claude-opus-5-6": FastPrice(4, 20, 8, 40),
    "claude-opus-5-5": FastPrice(4, 20, 8, 40),
    "claude-opus-5": FastPrice(5, 25, 10, 50),
}


def fast_price(model: str) -> Optional[FastPrice]:
    """The prices of fast mode for this model, or None when the model has no fast mode."""
    return FAST_PRICES.get(model)


def fast_cost(model: str, tokens_input: int, tokens_output: int) -> Optional[float]:
    """What the answer costs at fast prices, or None when the model has no fast mode."""
    price = fast_price(model)
    if price is None:
        return None
    cost = tokens_input / 1_000_000.0 * price.fast_input
    cost += tokens_output / 1_000_000.0 * price.fast_output
    return round(cost, 6)
