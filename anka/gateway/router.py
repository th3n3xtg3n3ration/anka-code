"""
Anka AI Gateway - Router, Provider Registry, Fallback & Retry Engine
"""

import asyncio
import logging
import os
from dataclasses import replace
from typing import Any, Dict, List, Optional, Set

from anka.cli.credentials import CredentialManager
from anka.gateway.base import GatewayRequest, GatewayResponse
from anka.models.adapters.anthropic import AnthropicAdapter
from anka.models.adapters.deepseek import DeepSeekAdapter
from anka.models.adapters.google import GoogleAdapter
from anka.models.adapters.http import ProviderError
from anka.models.adapters.local_ollama import OllamaAdapter, list_local_models
from anka.models.adapters.openai import OpenAIAdapter
from anka.models.adapters.openrouter import OpenRouterAdapter
from anka.models.base import ModelAdapter
from anka.protocols.messages import AnkaMessage, MessageRole

logger = logging.getLogger("anka.gateway.router")

MAX_RETRY_AFTER_SECONDS = 30.0


def resolve_default_model(creds: Any) -> str:
    """Pick the model for a session: ANKA_MODEL first, then the configured provider."""
    configured_model = os.environ.get("ANKA_MODEL", "").strip()
    if configured_model:
        return configured_model
    if creds.openrouter_api_key:
        return "openrouter/free"
    if creds.anthropic_api_key:
        return "claude-sonnet-5-6"
    if creds.openai_api_key:
        return "gpt-4o"
    if creds.deepseek_api_key:
        return "deepseek-v3"
    if creds.gemini_api_key:
        return "gemini-2.5-flash"
    local_models = list_local_models(creds.ollama_host)
    return local_models[0] if local_models else "llama3.3:70b"


class NoProviderError(RuntimeError):
    """No configured provider can serve the request."""


class AIGateway:
    """Unified AI Gateway for resilient multi-provider model routing."""

    SUPPORTED_MODELS: Dict[str, str] = {
        "claude-sonnet-5-6": "anthropic",
        "claude-opus-5-6": "anthropic",
        "claude-haiku-5-5": "anthropic",
        "gpt-4o": "openai",
        "gpt-4o-mini": "openai",
        "o3-mini": "openai",
        "deepseek-v3": "deepseek",
        "deepseek-r1": "deepseek",
        "gemini-2.5-pro": "gemini",
        "gemini-2.5-flash": "gemini",
        "openrouter/free": "openrouter",
        "openrouter/auto-beta": "openrouter",
        "openrouter/auto": "openrouter",
        "anthropic/claude-3.5-sonnet": "openrouter",
        "meta-llama/llama-3.3-70b-instruct": "openrouter",
        "llama3.3:70b": "ollama",
        "qwen2.5-coder": "ollama",
    }

    FALLBACK_CHAIN: List[str] = [
        "claude-sonnet-5-6",
        "gpt-4o",
        "openrouter/free",
        "deepseek-v3",
        "gemini-2.5-flash",
        "llama3.3:70b",
    ]

    def __init__(self, credential_manager: Optional[CredentialManager] = None) -> None:
        self.cred_mgr = credential_manager or CredentialManager()
        self._installed_models: Set[str] = set()

    def list_available_models(self) -> List[str]:
        """Return list of supported models across configured and default providers."""
        return list(self.SUPPORTED_MODELS.keys())

    def default_model(self) -> str:
        """Return the model used when a caller does not choose one."""
        return resolve_default_model(self.cred_mgr.load_credentials())

    def is_known_model(self, model_name: str) -> bool:
        """Accept registered models and any locally installed Ollama tag."""
        return model_name in self.SUPPORTED_MODELS or (
            bool(model_name) and self.resolve_provider_for_model(model_name) == "ollama"
        )

    def resolve_provider_for_model(self, model_name: str) -> str:
        """Resolve provider name for a given model string."""
        if "openrouter" in model_name.lower() or "/" in model_name:
            return "openrouter"
        if ":" in model_name:  # Ollama tags look like "qwen3:4b"
            return "ollama"
        for key, provider in self.SUPPORTED_MODELS.items():
            if key in model_name.lower():
                return provider
        return "anthropic"

    async def execute_request(
        self,
        request: GatewayRequest,
        max_retries: Optional[int] = None,
        backoff_base_s: float = 0.5,
    ) -> GatewayResponse:
        """Execute request with exponential backoff retries and model fallback."""
        creds = self.cred_mgr.load_credentials()
        attempt_limit = request.max_attempts if max_retries is None else max_retries
        if attempt_limit < 1:
            raise ValueError("max_retries must be at least one")
        attempted_models = [request.model_name]
        if request.allow_fallbacks:
            attempted_models.extend(m for m in self.FALLBACK_CHAIN if m != request.model_name)
        failures: List[str] = []
        attempted = False

        for model in attempted_models:
            provider_name = self.resolve_provider_for_model(model)
            model_request = replace(request, model_name=model)
            # An installed local model the caller named needs no credentials.
            is_local_choice = (
                provider_name == "ollama"
                and model == request.model_name
                and not creds.ollama_configured
                and self._is_installed(model, creds.ollama_host)
            )
            if not is_local_choice and not creds.is_provider_configured(provider_name):
                failures.append(f"{model}: {provider_name} credentials are not configured")
                logger.info("Skipping model '%s': provider credentials are not configured", model)
                continue

            attempted = True
            for attempt in range(1, attempt_limit + 1):
                try:
                    logger.info(
                        "Gateway executing model '%s' (attempt %d/%d)",
                        model,
                        attempt,
                        attempt_limit,
                    )
                    response = await self._invoke_model_adapter(model_request, creds)
                    return response
                except asyncio.CancelledError:
                    logger.debug("Gateway execution cancelled for model '%s'", model)
                    raise
                except Exception as e:
                    failures.append(f"{model}: {e}")
                    logger.info("Attempt %d failed for model '%s': %s", attempt, model, e)
                    if isinstance(e, ProviderError) and not e.retryable:
                        break
                    if attempt < attempt_limit:
                        await asyncio.sleep(self._retry_delay(e, attempt, backoff_base_s))

            logger.info("Giving up on model '%s'", model)

        if not attempted:
            raise NoProviderError(
                "No model provider is configured. Run `anka login --provider openrouter`, "
                "or start Ollama to use a local model."
            )
        tried = [failure for failure in failures if "credentials are not configured" not in failure]
        raise RuntimeError("Model request failed: " + "; ".join(dict.fromkeys(tried[-5:])))

    def _is_installed(self, model: str, host: str) -> bool:
        """Remember models once seen, so a busy server cannot end a running task."""
        if model not in self._installed_models:
            self._installed_models.update(list_local_models(host))
        return model in self._installed_models

    @staticmethod
    def _retry_delay(error: Exception, attempt: int, backoff_base_s: float) -> float:
        """Follow the provider's Retry-After, within reason, or back off exponentially."""
        requested = getattr(error, "retry_after", None)
        if requested is not None:
            return min(requested, MAX_RETRY_AFTER_SECONDS)
        return backoff_base_s * (2 ** (attempt - 1))

    async def _invoke_model_adapter(self, request: GatewayRequest, creds: Any) -> GatewayResponse:
        provider_name = self.resolve_provider_for_model(request.model_name)
        msg = AnkaMessage(role=MessageRole.USER, content=request.prompt)

        model = request.model_name
        adapter: ModelAdapter
        if provider_name == "ollama":
            adapter = OllamaAdapter(model_name=model, host=creds.ollama_host)
        elif provider_name == "openai":
            adapter = OpenAIAdapter(model_name=model, api_key=creds.openai_api_key)
        elif provider_name == "openrouter":
            adapter = OpenRouterAdapter(model_name=model, api_key=creds.openrouter_api_key)
        elif provider_name == "gemini":
            adapter = GoogleAdapter(model_name=model, api_key=creds.gemini_api_key)
        elif provider_name == "deepseek":
            adapter = DeepSeekAdapter(model_name=model, api_key=creds.deepseek_api_key)
        else:
            adapter = AnthropicAdapter(model_name=model, api_key=creds.anthropic_api_key)
        res = await adapter.complete(
            [msg],
            system_prompt=request.system_prompt,
            max_tokens=request.max_tokens,
            temperature=request.temperature,
            timeout_seconds=request.timeout_seconds,
        )

        return GatewayResponse(
            text=res.content,
            model_name=res.model_name,
            prompt_tokens=res.tokens_input,
            completion_tokens=res.tokens_output,
            cost_usd=res.cost_usd,
            finish_reason=res.finish_reason,
        )
