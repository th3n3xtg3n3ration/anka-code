"""
Anka AI Gateway - Router, Provider Registry, Fallback & Retry Engine
"""

import asyncio
import logging
from dataclasses import replace
from typing import Any, Dict, List, Optional

from anka.cli.credentials import CredentialManager
from anka.gateway.base import GatewayRequest, GatewayResponse
from anka.models.adapters.anthropic import AnthropicAdapter
from anka.models.adapters.deepseek import DeepSeekAdapter
from anka.models.adapters.google import GoogleAdapter
from anka.models.adapters.local_ollama import OllamaAdapter
from anka.models.adapters.openai import OpenAIAdapter
from anka.models.adapters.openrouter import OpenRouterAdapter
from anka.protocols.messages import AnkaMessage, MessageRole

logger = logging.getLogger("anka.gateway.router")


class AIGateway:
    """Unified AI Gateway for resilient multi-provider model routing."""

    SUPPORTED_MODELS: Dict[str, str] = {
        "claude-3-5-sonnet": "anthropic",
        "claude-3-opus": "anthropic",
        "claude-3-haiku": "anthropic",
        "gpt-4o": "openai",
        "gpt-4o-mini": "openai",
        "o3-mini": "openai",
        "deepseek-v3": "deepseek",
        "deepseek-r1": "deepseek",
        "gemini-2.5-pro": "gemini",
        "gemini-2.5-flash": "gemini",
        "openrouter/auto": "openrouter",
        "anthropic/claude-3.5-sonnet": "openrouter",
        "meta-llama/llama-3.3-70b-instruct": "openrouter",
        "llama3.3:70b": "ollama",
        "qwen2.5-coder": "ollama",
    }

    FALLBACK_CHAIN: List[str] = [
        "claude-3-5-sonnet",
        "gpt-4o",
        "openrouter/auto",
        "deepseek-v3",
        "gemini-2.5-flash",
        "llama3.3:70b",
    ]

    def __init__(self, credential_manager: Optional[CredentialManager] = None) -> None:
        self.cred_mgr = credential_manager or CredentialManager()

    def list_available_models(self) -> List[str]:
        """Return list of supported models across configured and default providers."""
        return list(self.SUPPORTED_MODELS.keys())

    def resolve_provider_for_model(self, model_name: str) -> str:
        """Resolve provider name for a given model string."""
        if "openrouter" in model_name.lower() or "/" in model_name:
            return "openrouter"
        for key, provider in self.SUPPORTED_MODELS.items():
            if key in model_name.lower():
                return provider
        return "anthropic"

    async def execute_request(
        self,
        request: GatewayRequest,
        max_retries: int = 3,
        backoff_base_s: float = 0.5,
    ) -> GatewayResponse:
        """Execute request with exponential backoff retries and model fallback."""
        creds = self.cred_mgr.load_credentials()
        attempted_models = [request.model_name] + [
            m for m in self.FALLBACK_CHAIN if m != request.model_name
        ]
        failures: List[str] = []

        for model in attempted_models:
            provider_name = self.resolve_provider_for_model(model)
            model_request = replace(request, model_name=model)
            if provider_name != "ollama" and not creds.is_provider_configured(provider_name):
                failures.append(f"{model}: {provider_name} credentials are not configured")
                logger.info("Skipping model '%s': provider credentials are not configured", model)
                continue

            for attempt in range(1, max_retries + 1):
                try:
                    logger.info(
                        "Gateway executing model '%s' (attempt %d/%d)", model, attempt, max_retries
                    )
                    response = await self._invoke_model_adapter(model_request, creds)
                    return response
                except asyncio.CancelledError:
                    logger.warning("Gateway execution cancelled for model '%s'", model)
                    raise
                except Exception as e:
                    failures.append(f"{model}: {e}")
                    logger.warning("Attempt %d failed for model '%s': %s", attempt, model, e)
                    if attempt < max_retries:
                        await asyncio.sleep(backoff_base_s * (2 ** (attempt - 1)))

            logger.error(
                "All %d retries failed for model '%s'. Trying fallback...", max_retries, model
            )

        detail = "; ".join(failures[-5:])
        raise RuntimeError(
            f"AI Gateway failed across all model fallbacks: {attempted_models}. "
            f"Last failures: {detail}"
        )

    async def _invoke_model_adapter(self, request: GatewayRequest, creds: Any) -> GatewayResponse:
        provider_name = self.resolve_provider_for_model(request.model_name)
        msg = AnkaMessage(role=MessageRole.USER, content=request.prompt)

        if provider_name == "anthropic":
            key = creds.anthropic_api_key
            adapter = AnthropicAdapter(model_name=request.model_name, api_key=key)
            res = await adapter.complete(
                [msg],
                system_prompt=request.system_prompt,
                max_tokens=request.max_tokens,
                temperature=request.temperature,
            )
        elif provider_name == "openai":
            key = creds.openai_api_key
            adapter = OpenAIAdapter(model_name=request.model_name, api_key=key)
            res = await adapter.complete(
                [msg],
                system_prompt=request.system_prompt,
                max_tokens=request.max_tokens,
                temperature=request.temperature,
            )
        elif provider_name == "openrouter":
            key = creds.openrouter_api_key
            adapter = OpenRouterAdapter(model_name=request.model_name, api_key=key)
            res = await adapter.complete(
                [msg],
                system_prompt=request.system_prompt,
                max_tokens=request.max_tokens,
                temperature=request.temperature,
            )
        elif provider_name == "ollama":
            adapter = OllamaAdapter(model_name=request.model_name, host=creds.ollama_host)
            res = await adapter.complete(
                [msg],
                system_prompt=request.system_prompt,
                max_tokens=request.max_tokens,
                temperature=request.temperature,
            )
        elif provider_name == "gemini":
            adapter = GoogleAdapter(model_name=request.model_name, api_key=creds.gemini_api_key)
            res = await adapter.complete(
                [msg],
                system_prompt=request.system_prompt,
                max_tokens=request.max_tokens,
                temperature=request.temperature,
            )
        else:
            key = creds.deepseek_api_key
            adapter = DeepSeekAdapter(model_name=request.model_name, api_key=key)
            res = await adapter.complete(
                [msg],
                system_prompt=request.system_prompt,
                max_tokens=request.max_tokens,
                temperature=request.temperature,
            )

        return GatewayResponse(
            text=res.content,
            model_name=request.model_name,
            prompt_tokens=res.tokens_input,
            completion_tokens=res.tokens_output,
            cost_usd=res.cost_usd,
        )
