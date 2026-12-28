# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""What a failed model request means for the person, in two plain sentences.

The raw provider text stays in the details (Ctrl+O) and in the log. Keys are never shown: a
failure carries the provider's name and the status, not the key.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Tuple

from anka.cli.language import t
from anka.models import refusals

NAMES = {
    "anthropic": "Anthropic",
    "openai": "OpenAI",
    "openrouter": "OpenRouter",
    "gemini": "Google Gemini",
    "groq": "Groq",
    "deepseek": "DeepSeek",
    "ollama": "Ollama",
}


@dataclass(frozen=True)
class Failure:
    """The facts of one failed request: the status (None for no answer), the provider and model."""

    provider: str
    model: str
    status: Optional[int] = None
    connection: bool = False


class NoModelReady(RuntimeError):
    """No model can answer: every caller shows the same two plain sentences, not a connection error."""

    def __init__(self) -> None:
        super().__init__(" ".join(no_model_lines()))


def no_model_lines() -> List[str]:
    """What is wrong when no model is ready, and that the text stays with the person."""
    refused = refusals.refused_names()
    if refused:
        why = t(
            "No model is ready: the key for {provider} was refused.", provider=name_of(refused[0])
        )
    else:
        why = t("No model is ready: none is installed on this computer, and no key is saved.")
    return [why, t("Anka sends your text only to a model you choose here.")]


def name_of(provider: str) -> str:
    """The name a person knows the provider by."""
    return NAMES.get(provider, provider or t("the provider"))


def explain(failure: Failure) -> Optional[Tuple[str, str]]:
    """Return (what it means, what helps), or None when no plain sentence fits."""
    name = name_of(failure.provider)
    if failure.connection:
        if failure.provider == "ollama":
            return (
                t("Ollama is not answering on this computer."),
                t("Start Ollama, or choose another model with /model."),
            )
        return (
            t("Anka cannot reach {provider}.", provider=name),
            t("Check the connection, or choose another model with /model."),
        )
    status = failure.status
    if status == 403:
        # Often the model or the region, not the key: the key is not called wrong.
        return (
            t("{provider} does not allow this model for your key.", provider=name),
            t("Choose another model with /model."),
        )
    if status == 401:
        return (
            t("The key for {provider} was refused. It is wrong or switched off.", provider=name),
            t("Enter a new key with /login, or choose another model with /model."),
        )
    if status == 402:
        return (
            t("{provider} says there is no credit left on this account.", provider=name),
            t("Add credit on the provider's site, or choose another model with /model."),
        )
    if status == 429:
        return (
            t("{provider} says there are too many requests right now.", provider=name),
            t("Wait a minute and send again, or choose another model with /model."),
        )
    if status == 404:
        return (
            t("{provider} does not know the model {model}.", provider=name, model=failure.model),
            t("Choose another model with /model."),
        )
    return None
