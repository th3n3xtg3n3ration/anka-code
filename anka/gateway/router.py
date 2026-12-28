# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""
Anka AI Gateway - Router, Provider Registry, Fallback & Retry Engine
"""

import asyncio
import json
import logging
import os
import re
import time
from dataclasses import replace
from pathlib import Path
from typing import Any, Awaitable, Dict, List, Optional, Set, Tuple

from anka.cli.config.manager import ConfigManager, EndpointConfig
from anka.cli.credentials import CredentialManager
from anka.cli.language import t
from anka.company import rules as company_rules
from anka.gateway import free, ledger, retention
from anka.gateway.base import EFFORTS, GatewayRequest, GatewayResponse
from anka.models import local_progress, plain_errors, refusals
from anka.models.adapters.anthropic import AnthropicAdapter
from anka.models.adapters.bedrock import BEDROCK_PREFIX, BedrockAdapter, keys_from_environment
from anka.models.adapters.compatible import CompatibleAdapter, is_local, list_endpoint_models
from anka.models.adapters.deepseek import DeepSeekAdapter
from anka.models.adapters.fixed import FixedAdapter
from anka.models.adapters.google import VERTEX_PREFIX, GoogleAdapter, vertex_from_environment
from anka.models.adapters.http import EmptyReplyError, ProviderError
from anka.models.adapters.local_ollama import LOCAL_PREFIX, OllamaAdapter, list_local_models
from anka.models.adapters.openai import OpenAIAdapter
from anka.models.adapters.openrouter import OpenRouterAdapter
from anka.models.base import ModelAdapter, ModelResponse
from anka.protocols.messages import AnkaMessage, MessageRole
from anka.workspace import atomic_write, config_root

logger = logging.getLogger("anka.gateway.router")

MAX_RETRY_AFTER_SECONDS = 30.0
FREE_MODEL = "openrouter/free"
# fixed:FILE answers from the replies of a JSON file; see anka/models/adapters/fixed.py.
FIXED_PREFIX = "fixed:"
# A watched request must show signs of life. Shared free capacity gets less
# patience than a provider the user pays for or a model loading from disk.
FIRST_OUTPUT_SECONDS = {"openrouter/free": 20.0}
DEFAULT_FIRST_OUTPUT_SECONDS = 60.0
LOCAL_FIRST_OUTPUT_SECONDS = 300.0
STALL_SECONDS = 45.0
# After this much silence the user is told that the model is quiet; it is still waited for.
QUIET_NOTICE_SECONDS = 60.0
# The free router picks a different model each time; assume a modest one.
FREE_CONTEXT_WINDOW = 100_000
SLOW_MODEL_COOLDOWN_SECONDS = 300.0
# Waiting a few seconds does not help here, unlike with "too many requests per minute".
USED_UP = re.compile(
    r"per[-_ ]?day|daily|insufficient[-_ ](?:quota|credit|balance|fund)", re.IGNORECASE
)
# Some providers say this with the status of a malformed request.
UNPAID = re.compile(
    r"credit balance|billing[-_ ](?:hard[-_ ])?limit|insufficient[-_ ](?:credit|balance|fund)", re.I
)
# "Quota" alone can mean either; these say that it comes back soon.
QUOTA = re.compile(r"quota", re.IGNORECASE)
SOON = re.compile(r"per[-_ ]?(?:minute|second)|retry in|try again in", re.IGNORECASE)
# The request itself was refused. The agent knows how to change it, for example for
# a model without tools; another model would only hide that.
REFUSED_REQUEST = {400, 413, 422}
USED_UP_COOLDOWN_SECONDS = 1_800.0
# A free source that says "too many requests" without saying when is rested this long.
MINUTE_REST_SECONDS = 60.0
# With less room, an answer would be cut off more often than not.
MIN_ANSWER_TOKENS = 1_024
# With one of these, the effort setting may be what the provider did not accept.
EFFORT_REFUSED = {400, 422}


def is_used_up(error: Exception) -> bool:
    """Return whether a limit was reached that does not come back within a minute."""
    if not isinstance(error, ProviderError):
        return False
    if error.status == 402 or UNPAID.search(str(error)):
        return True
    if USED_UP.search(str(error)):
        return error.status not in REFUSED_REQUEST
    unclear = error.retryable and QUOTA.search(str(error))
    return bool(unclear) and error.retry_after is None and not SOON.search(str(error))


def _refuses_model(error: Exception, model: str) -> bool:
    """Whether a provider does not know the model: 404, or a 400 that names it."""
    if not isinstance(error, ProviderError):
        return False
    item = free.model_of(model)
    named = item is not None and item.api in str(error)
    return error.status == 404 or (error.status == 400 and named)


def _changes_source(leaving: Optional[Tuple[str, str]], model: str) -> bool:
    """Whether a move from the free source given up goes to another provider."""
    if leaving is None:
        return False
    before, after = free.source_of(leaving[0]), free.source_of(model)
    return before is not None and after is not None and before.provider != after.provider


def _request_tokens(request: GatewayRequest) -> int:
    """Estimate the tokens a request sends, as the conversation's compaction does: a quarter each."""
    messages = request.messages or [AnkaMessage(role=MessageRole.USER, content=request.prompt)]
    size = sum(len(message.content) for message in messages) + len(request.system_prompt or "")
    size += len(json.dumps(request.tools, ensure_ascii=False)) if request.tools else 0
    return size // 4


def _answer_room(model: str, tokens: int, answer: int) -> int:
    """How long an answer a free model's limits leave to this request; 0 when it does not fit.

    The tokens per minute count the answer that is asked for, not only the one that comes.
    """
    item = free.model_of(model)
    if item is None:
        return answer
    if tokens > item.context_window:
        return 0
    if item.tokens_per_minute:
        room = item.tokens_per_minute - tokens
        return min(answer, room) if room >= min(answer, MIN_ANSWER_TOKENS) else 0
    return answer


def _continues_task(request: GatewayRequest) -> bool:
    """Whether this request is a step of a task already under way, not a new user request."""
    return bool(request.messages) and request.messages[-1].role is not MessageRole.USER


def _selection_path() -> Path:
    return config_root() / "model"


def saved_model() -> str:
    """Return the model chosen in the console, if any."""
    try:
        return _selection_path().read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return ""


def save_model(model_name: str) -> None:
    """Remember a model for later sessions; an empty name means automatic."""
    path = _selection_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path, f"{model_name}\n".encode())


# What "/model auto" saves: a choice made for each request, free or on this computer only.
AUTO = "auto"
# A short plain question goes to a model on this computer first; other work to a free source.
QUICK_CHARS = 200


def auto_wanted(override: str) -> bool:
    """Whether the model is chosen for each request, from the console's choice or the saved one."""
    return (override or saved_model()) == AUTO


def request_kind(mode: str, text: str) -> str:
    """ "quick" for a short question in ask mode, "work" for everything else."""
    return "quick" if mode == "ask" and len(text.strip()) <= QUICK_CHARS else "work"


def auto_model(creds: Any, kind: str, strict: bool = True) -> str:
    """The model "auto" uses for a request: a free source or a local model, never a paid one.

    Without one of these, a strict choice says why and sends nothing; the display asks
    non-strictly and gets the free source's name, which then fails with its own message.
    """
    free_ready = creds.is_provider_configured("openrouter") or _agreed_free_source(creds)
    local = list_local_models(creds.ollama_host)
    ways = ("local", "free") if kind == "quick" else ("free", "local")
    for way in ways:
        if way == "free" and free_ready:
            return FREE_MODEL
        if way == "local" and local:
            return local[0]
    if not strict:
        return FREE_MODEL
    raise RuntimeError(
        t(
            "Auto found no free or local model. Add a free key with anka login --provider openrouter, "
            "start Ollama, or choose a model with /model"
        )
    )


def resolve_default_model(creds: Any) -> str:
    """Pick the model for a session: ANKA_MODEL, the saved choice, then a provider."""
    configured_model = os.environ.get("ANKA_MODEL", "").strip()
    if configured_model:
        return configured_model
    selected = saved_model()
    if selected == AUTO:
        return auto_model(creds, "work", strict=False)
    if selected:
        return selected
    from anka.company import brand  # A branded build's default, only when the user chose none.

    built = brand.default_setting("model")
    if built:
        return built
    if (creds.openrouter_api_key and not refusals.refused("openrouter")) or _agreed_free_source(
        creds
    ):
        return FREE_MODEL
    if creds.anthropic_api_key and not refusals.refused("anthropic"):
        return "claude-sonnet-5-6"
    if creds.openai_api_key and not refusals.refused("openai"):
        return "gpt-4o"
    if creds.deepseek_api_key and not refusals.refused("deepseek"):
        return "deepseek-v3"
    if creds.gemini_api_key and not refusals.refused("gemini"):
        return "gemini-2.5-flash"
    own = endpoint_models(load_endpoints())
    if own:
        return own[0]
    # No model is named when none is there: a name that is not installed fails with a bare error.
    local_models = list_local_models(creds.ollama_host)
    return local_models[0] if local_models else ""


def _agreed_free_source(creds: Any) -> bool:
    """Whether a free source the user agreed to has its key, so that free work can start."""
    agreed = free.load_agreed(free.agreed_path())
    return any(
        source.wired and source.provider in agreed and creds.is_provider_configured(source.provider)
        for source in free.SOURCES
    )


def load_fallbacks() -> List[str]:
    """Return the substitutes the user named, never those of a project."""
    return ConfigManager(workspace_path=config_root()).load_config().fallback_models


def load_endpoints() -> Dict[str, EndpointConfig]:
    """Return the servers from the user's own settings, never from a project's."""
    return ConfigManager(workspace_path=config_root()).load_config().endpoints


# The jobs that the user may give a model of their own; see ModelRolesConfig.
ROLE_LABELS = {
    "plan": "plan mode",
    "subagents": "sub-agents",
    "review": "review",
    "summary": "summary",
    "write": "write",
    "approve": "small approval questions",
    "easy": "easy requests",
    "stronger": "a stronger model",
}


def load_roles() -> Dict[str, str]:
    """Return the models set for jobs in the user's own settings, never a project's."""
    roles = ConfigManager(workspace_path=config_root()).load_config().models
    return {job: model for job, model in roles.model_dump().items() if model}


def endpoint_models(endpoints: Dict[str, EndpointConfig]) -> List[str]:
    """Return the models of all configured servers as "server/model"."""
    return [
        f"{name}/{model}"
        for name, endpoint in endpoints.items()
        for model in list_endpoint_models(endpoint)
    ]


class UnreachableError(RuntimeError):
    """The provider failed in a way that passes by itself, such as too many requests."""


class NoOutputError(ProviderError):
    """A model accepted the request but produced nothing in time."""


class PrivacyError(RuntimeError):
    """A model that the user's privacy setting does not allow: nothing is sent to its provider."""

    def __init__(self, model: str, provider: str) -> None:
        super().__init__(
            t(
                "{model} is not used: its provider ({provider}) may keep what is sent to it, and "
                "your setting privacy.hosted is no_data_kept. Use a provider you said keeps "
                "nothing (privacy.providers in /config), or set privacy.hosted to any",
                model=model,
                provider=provider,
            )
        )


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
        **free.model_providers(),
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
        self.endpoints = load_endpoints()
        self.fallback_models = load_fallbacks()
        self.role_settings = load_roles()
        # Whose requests these are, unless a request says so itself.
        self.project = ""
        self._installed_models: Set[str] = set()
        self._slow_until: Dict[str, float] = {}
        self._fixed_readers: Dict[str, FixedAdapter] = {}
        # The one fixed:FILE that `anka run --model` named on its own command line. Nothing else
        # (a project file, a saved choice, the console) may speak as a fixed model.
        self.fixed_model = ""
        # Models that refused an effort setting; it is not sent to them again.
        self.no_effort: Set[str] = set()
        # The free model the last request used; a task that goes on keeps it.
        self._free_current = ""
        # When each free provider's daily limit comes back; kept so that a new process knows.
        self._free_rests = free.load_rests(free.rests_path())
        now = time.time()
        for source in free.SOURCES:
            until = self._free_rests.get(source.provider, 0.0)
            if until > now:
                self._slow_until.update({item.id: until for item in source.models})
            for item in source.models:
                own = max(
                    self._free_rests.get(item.id, 0.0),
                    self._free_rests.get(free.REFUSED + item.id, 0.0),
                )
                if own > now:
                    self._slow_until[item.id] = own

    def list_available_models(self) -> List[str]:
        """Return list of supported models across configured and default providers."""
        return list(self.SUPPORTED_MODELS.keys())

    def default_model(self) -> str:
        """Return the model used when a caller does not choose one."""
        return resolve_default_model(self.cred_mgr.load_credentials())

    def configured_roles(self) -> Dict[str, str]:
        """Return the models the user set for jobs, by job; a job without one is left out."""
        return dict(self.role_settings)

    def role_model(self, role: str) -> str:
        """Return the model the user set for a job, after checking it; "" if none is set.

        A job that names several models answers with the first one; see role_models.
        """
        names = self.role_models(role)
        return names[0] if names else ""

    def role_models(self, role: str) -> List[str]:
        """Every model the user set for a job, each checked; [] if none is set."""
        names = [name.strip() for name in self.role_settings.get(role, "").split(",")]
        names = [name for name in names if name]
        for model in names:
            problem = self._role_problem(role, model)
            if problem:
                raise RuntimeError(problem)
        return names

    def check_roles(self) -> None:
        """Refuse to start work when a job's model is unknown or cannot be used."""
        for role in self.role_settings:
            self.role_model(role)

    def _role_problem(self, role: str, model: str) -> str:
        """Say, with the job's name, why its model cannot be used; "" if it can."""
        job = t(ROLE_LABELS[role])
        if not self.is_known_model(model):
            return t(
                "The model {model} set for {job} is not known. /model lists the usable ones",
                model=model,
                job=job,
            )
        provider = self.resolve_provider_for_model(model)
        if provider in self.endpoints:
            return ""
        creds = self.cred_mgr.load_credentials()
        if provider == "ollama":
            if self._is_installed(model, creds.ollama_host):
                return ""
            return t("The model {model} set for {job} is not installed", model=model, job=job)
        if creds.is_provider_configured(provider):
            return ""
        return t(
            "The model {model} set for {job} needs a key: none is set for {provider}."
            " Run anka login --provider {provider}",
            model=model,
            job=job,
            provider=provider,
        )

    def is_known_model(self, model_name: str) -> bool:
        """Accept registered models and any locally installed Ollama tag."""
        if model_name.startswith(FIXED_PREFIX):
            return model_name == self.fixed_model
        return model_name in self.SUPPORTED_MODELS or (
            bool(model_name)
            and self.resolve_provider_for_model(model_name)
            in {"ollama", "bedrock", "vertex", *self.endpoints}
        )

    def resolve_provider_for_model(self, model_name: str) -> str:
        """Resolve provider name for a given model string."""
        if model_name.startswith(FIXED_PREFIX):
            # Refused unless the run command named it: no key, no adapter, no fallback to it.
            return "fixed" if model_name == self.fixed_model else "refused"
        source = free.source_of(model_name)
        if source is not None:
            return source.provider
        if model_name.startswith(BEDROCK_PREFIX):
            return "bedrock"
        if model_name.startswith(VERTEX_PREFIX):
            return "vertex"
        if model_name.partition("/")[0] in self.endpoints:
            return model_name.partition("/")[0]
        if model_name.startswith(LOCAL_PREFIX):
            return "ollama"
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
        if request.effort and request.effort not in EFFORTS:
            raise ValueError(f"effort must be one of: {', '.join(EFFORTS)}")
        if request.speed not in ("", "fast"):
            raise ValueError("speed must be fast or empty")
        free_chain = request.model_name == FREE_MODEL
        if not request.model_name:
            # No model is ready: say so, rather than try a name that is not there.
            raise plain_errors.NoModelReady()
        chain = self._free_chain(creds) if free_chain else []
        size = _request_tokens(request) if free_chain else 0
        attempted_models = list(chain) if free_chain else [request.model_name]
        # A task that goes on stays with the free source it moved to; a new request starts afresh.
        if free_chain and self._free_current in chain and _continues_task(request):
            attempted_models.remove(self._free_current)
            attempted_models.insert(0, self._free_current)
        attempted_models.extend(self._chosen_fallbacks(request.model_name))
        if request.allow_fallbacks:
            attempted_models.extend(self._fallbacks(request.model_name, creds))
        attempted_models = list(dict.fromkeys(attempted_models))
        # Every request comes here: the setting is checked for the model asked for and for each
        # model the chain may move to. A refused one is never sent to.
        hosted, providers = retention.from_file(config_root() / "anka.yaml")
        refused = [
            model
            for model in attempted_models
            if not retention.allowed(self.resolve_provider_for_model(model), hosted, providers)
        ]
        attempted_models = [model for model in attempted_models if model not in refused]
        if refused and not attempted_models:
            raise PrivacyError(refused[0], self.resolve_provider_for_model(refused[0]))
        # The same for the company's and the computer's list of models, fallbacks included.
        barred = [model for model in attempted_models if not company_rules.model_allowed(model)]
        attempted_models = [model for model in attempted_models if model not in barred]
        if barred and not attempted_models:
            raise company_rules.ModelRefused(barred[0])
        # Some just kept the user waiting; do not repeat that for every request.
        rested = [m for m in attempted_models if self._slow_until.get(m, 0) <= time.time()]
        # The others are only asked if none of these can be used at all.
        attempted_models = rested + [m for m in attempted_models if m not in rested]
        if free_chain and not any(m not in chain for m in attempted_models):
            self._check_free_chain_rest(chain)
        tried: List[str] = []
        failures: List[str] = []
        attempted = False
        unavailable_local = ""
        used_up = refused = False
        last: Optional[Exception] = None
        last_model = ""  # The model that the last failure came from.
        # The free source given up in this request, and why.
        leaving: Optional[Tuple[str, str]] = None

        for model in attempted_models:
            if attempted and model not in rested:
                break
            provider_name = self.resolve_provider_for_model(model)
            model_request = replace(request, model_name=model)
            # An installed local model the caller named needs no credentials.
            is_local_choice = (
                provider_name == "ollama"
                and (
                    model in {request.model_name, *self.fallback_models}
                    or model in self._installed_models
                )
                and not creds.ollama_configured
                and self._is_installed(model, creds.ollama_host)
            )
            # A fixed reply file needs no key: it never leaves the computer.
            own_endpoint = provider_name in self.endpoints or provider_name == "fixed"
            if not (is_local_choice or own_endpoint) and not creds.is_provider_configured(
                provider_name
            ):
                if provider_name == "ollama" and model == request.model_name:
                    unavailable_local = model
                failures.append(f"{model}: {provider_name} credentials are not configured")
                logger.info("Skipping model '%s': provider credentials are not configured", model)
                continue

            in_chain = free_chain and model in chain
            if in_chain:
                room = _answer_room(model, size, request.max_tokens)
                if not room:
                    # The request is too big for this source; the next one may hold it.
                    leaving = leaving or (model, "size")
                    continue
                model_request = replace(model_request, max_tokens=room)
            attempted = True
            tried.append(model)
            if in_chain:
                self._free_current = model
                if _changes_source(leaving, model) and request.on_stream is not None:
                    request.on_stream(free.FREE_MOVED, self._moved(leaving, model))
                leaving = None
            elif model != request.model_name and request.on_stream is not None:
                # A local model may take minutes; waiting without a word looks like a hang.
                request.on_stream("replaced", model)
            for attempt in range(1, attempt_limit + 1):
                try:
                    logger.info(
                        "Gateway executing model '%s' (attempt %d/%d)",
                        model,
                        attempt,
                        attempt_limit,
                    )
                    response = await self._invoke_model_adapter(model_request, creds)
                    self._record(request, model, response)
                    # A working answer lifts an earlier refusal of its provider for this run.
                    refusals.clear(self.resolve_provider_for_model(model))
                    return response
                except asyncio.CancelledError:
                    logger.debug("Gateway execution cancelled for model '%s'", model)
                    raise
                except Exception as e:
                    last, last_model = e, model
                    failures.append(f"{model}: {e}")
                    logger.info("Attempt %d failed for model '%s': %s", attempt, model, e)
                    if isinstance(e, ProviderError) and e.status == 401:
                        # Only a wrong or switched-off key is remembered for this run. A 403 can
                        # mean this model or region is not allowed, so the key stays in use.
                        refusals.refuse(self.resolve_provider_for_model(model), e.status)
                    if is_used_up(e):
                        self._rest_used_up(model, e)
                        used_up = True
                        if in_chain:
                            leaving = (model, "day")
                        break
                    if in_chain and _refuses_model(e, model):
                        self._refuse_model(model)
                        leaving = (model, "refused")
                        break
                    if in_chain and isinstance(e, ProviderError) and e.status == 413:
                        leaving = (model, "size")
                        break
                    if in_chain and isinstance(e, ProviderError) and e.status == 429:
                        self._rest_minute(model, e)
                        if self._another_ready(rested, model):
                            leaving = (model, "minute")
                            break
                        # Nothing else can take over: wait as before, unless the wait is long.
                        if e.retry_after is None or e.retry_after > MAX_RETRY_AFTER_SECONDS:
                            leaving = (model, "minute")
                            break
                    if isinstance(e, ProviderError) and not e.retryable:
                        refused = e.status in REFUSED_REQUEST and model == request.model_name
                        break
                    if isinstance(e, EmptyReplyError) and not request.retry_empty:
                        if model == request.model_name:
                            raise
                        break
                    if isinstance(e, NoOutputError):
                        # The free router picks another model each time, so one silent model
                        # says little about the next: ask once more before giving up on it.
                        if model == FREE_MODEL and attempt == 1 < attempt_limit:
                            self._say_resend(request, model)
                            continue
                        self._slow_until[model] = time.time() + SLOW_MODEL_COOLDOWN_SECONDS
                        if len(rested) > 1:
                            break
                        if attempt < attempt_limit:
                            self._say_resend(request, model)
                    if attempt < attempt_limit:
                        await asyncio.sleep(self._retry_delay(e, attempt, backoff_base_s))

            logger.info("Giving up on model '%s'", model)
            if refused and not request.allow_fallbacks:
                break

        if free_chain and not any(m not in chain for m in tried):
            self._check_free_chain_rest(chain)
        if not attempted and leaving is not None:
            raise RuntimeError(t("This request is too long for the free models that are ready."))
        if not attempted and unavailable_local:
            raise NoProviderError(
                f"The local model {unavailable_local} is not available. Start Ollama, "
                "install the model, or choose another one"
            )
        if not attempted:
            raise NoProviderError(
                "No model provider is configured. Run `anka login --provider openrouter`, "
                "or start Ollama to use a local model."
            )
        tried = [failure for failure in failures if "credentials are not configured" not in failure]
        hint = ""
        if used_up and not self.fallback_models:
            hint = (
                ". The limit of this model or account is used up. Choose another with /model or "
                "--model, or name substitutes as fallback_models in ~/.anka/anka.yaml"
            )
        message = "Model request failed: " + "; ".join(dict.fromkeys(tried[-5:])) + hint
        passing = isinstance(last, ProviderError) and last.retryable and not used_up
        error: RuntimeError = UnreachableError(message) if passing else RuntimeError(message)
        if isinstance(last, ProviderError):
            # What the console shows in two plain sentences; the raw text stays in the details.
            error.failure = plain_errors.Failure(  # type: ignore[attr-defined]
                provider=self.resolve_provider_for_model(last_model),
                model=last_model,
                status=last.status,
                connection=str(last).startswith("Provider connection failed"),
            )
        raise error

    def _free_chain(self, creds: Any) -> List[str]:
        """Return the free models in the order they take over; FREE_MODEL leads when it is set.

        OpenRouter's free router is the first link whenever its key is set, as it always was.
        Every other source must be agreed to by the user and have its key.
        """
        agreed = free.load_agreed(free.agreed_path())
        names: List[str] = []
        for source in free.SOURCES:
            if not source.wired or not creds.is_provider_configured(source.provider):
                continue
            if source.provider != "openrouter" and source.provider not in agreed:
                continue
            names.extend(item.id for item in source.models)
        return names or [FREE_MODEL]

    def _free_window(self, chain: List[str]) -> int:
        """The largest window of a ready free source, so that compaction makes a request fit it."""
        now = time.time()
        items = [free.model_of(model) for model in chain]
        ready = [item.context_window for item in items if self._slow_until.get(item.id, 0.0) <= now]
        return max(ready or [item.context_window for item in items] or [FREE_CONTEXT_WINDOW])

    def _check_free_chain_rest(self, chain: List[str]) -> None:
        """Raise FreeRestError when every free source rests for longer than a short wait."""
        now = time.time()
        if not chain or any(self._slow_until.get(m, 0.0) <= now for m in chain):
            return
        back_at = min(self._slow_until[m] for m in chain)
        if back_at - now <= MAX_RETRY_AFTER_SECONDS:
            return  # A short wait is done by the retries, as it always was.
        first = min(chain, key=lambda m: self._slow_until[m])
        source = free.source_of(first)
        raise free.FreeRestError(back_at, source.label if source else first)

    def _another_ready(self, rested: List[str], model: str) -> bool:
        now = time.time()
        return any(m != model and self._slow_until.get(m, 0.0) <= now for m in rested)

    def _rest_minute(self, model: str, error: ProviderError) -> None:
        """Rest a free model for the time its provider named, in memory only."""
        wait = MINUTE_REST_SECONDS if error.retry_after is None else error.retry_after
        self._slow_until[model] = time.time() + wait

    def _moved(self, leaving: Tuple[str, str], to_model: str) -> str:
        """Say, as a FREE_MOVED event, which source gave way to which, and why."""
        from_model, why = leaving
        source_from = free.source_of(from_model)
        source_to = free.source_of(to_model)
        back_at = self._slow_until.get(from_model) if why != "size" else None
        return free.moved_event(
            source_from.label if source_from else from_model,
            source_to.label if source_to else to_model,
            why,
            back_at,
        )

    def _refuse_model(self, model: str) -> None:
        """Keep a free model its provider refused out of use for the day, and remember that."""
        until = free.next_reset("utc", time.time())
        self._slow_until[model] = until
        self._free_rests[free.REFUSED + model] = until
        self._free_rests = free.save_rests(self._free_rests, free.rests_path())
        logger.info("Free model %s is not available until %s", model, until)

    def _rest_used_up(self, model: str, error: ProviderError) -> None:
        """Keep a used-up model out of use until its limit comes back.

        Google and Groq count each model by itself, so the others of a source go on.
        """
        now = time.time()
        source = free.source_of(model)
        if source is None:
            self._slow_until[model] = now + USED_UP_COOLDOWN_SECONDS
            return
        until = free.rest_until(source, now, error.reset_at)
        self._slow_until[model] = until
        self._free_rests[model if len(source.models) > 1 else source.provider] = until
        self._free_rests = free.save_rests(self._free_rests, free.rests_path())
        logger.info("Free source %s is used up until %s", source.provider, until)

    def _chosen_fallbacks(self, model: str) -> List[str]:
        """Return the user's own substitutes; a local model is only replaced by local ones."""
        if not self._stays_here(model):
            return list(self.fallback_models)
        return [name for name in self.fallback_models if self._stays_here(name)]

    def _stays_here(self, model: str) -> bool:
        provider = self.resolve_provider_for_model(model)
        if provider == "fixed":
            return True
        endpoint = self.endpoints.get(provider)
        if endpoint is not None:
            return is_local(endpoint)
        # Ollama passes these on to its own cloud.
        return provider == "ollama" and not model.endswith((":cloud", "-cloud"))

    def _fallbacks(self, model: str, creds: Any) -> List[str]:
        """Choose substitutes that respect why the model was chosen.

        A local model keeps the code on this machine and a free one keeps the
        bill at zero, so neither may be replaced by a paid cloud model.
        """
        if model == FREE_MODEL:
            local = list_local_models(creds.ollama_host)
            self._installed_models.update(local)
            return local[:1]
        # A fixed reply file never hands over to a model that is paid for.
        if self.resolve_provider_for_model(model) in {"ollama", "fixed", *self.endpoints}:
            return []
        return [name for name in self.FALLBACK_CHAIN if name != model]

    def _is_installed(self, model: str, host: str) -> bool:
        """Remember models once seen, so a busy server cannot end a running task."""
        model = model.removeprefix(LOCAL_PREFIX)
        if ":" not in model:
            model += ":latest"  # As Ollama itself reads it.
        if model not in self._installed_models:
            self._installed_models.update(list_local_models(host))
        return model in self._installed_models

    def _record(self, request: GatewayRequest, model: str, response: GatewayResponse) -> None:
        """Note what a finished request used; every way to run Anka passes here."""
        own = self.resolve_provider_for_model(model) in self.endpoints
        ledger.record(
            ledger.UsageEntry(
                time=time.time(),
                project=request.project or self.project,
                # Own servers do not say their name; OpenRouter says whom it picked.
                model=model if own else response.model_name,
                prompt_tokens=response.prompt_tokens,
                completion_tokens=response.completion_tokens,
                cost_usd=max(0.0, response.cost_usd) if response.cost_known else None,
            )
        )

    @staticmethod
    def _say_resend(request: GatewayRequest, model: str) -> None:
        """A silent request is sent again; a paid one must not be sent twice without a word."""
        if request.on_stream is not None:
            request.on_stream("resend", model)

    @staticmethod
    def _retry_delay(error: Exception, attempt: int, backoff_base_s: float) -> float:
        """Follow the provider's Retry-After, within reason, or back off exponentially."""
        requested = getattr(error, "retry_after", None)
        if requested is not None:
            return min(requested, MAX_RETRY_AFTER_SECONDS)
        return backoff_base_s * (2 ** (attempt - 1))

    def context_window(self, model: str) -> int:
        """Return how many tokens a conversation with this model may hold."""
        if model == FREE_MODEL:
            return self._free_window(self._free_chain(self.cred_mgr.load_credentials()))
        creds = self.cred_mgr.load_credentials()
        return self._make_adapter(model, creds).capabilities().max_context_window

    def supports_pictures(self, model: str) -> bool:
        """Whether the model sees pictures, as its own adapter says. Unknown and the free chain: no."""
        if not model or model == FREE_MODEL:
            return False
        try:
            creds = self.cred_mgr.load_credentials()
            return bool(self._make_adapter(model, creds).capabilities().supports_vision)
        except Exception:  # A model that cannot be looked up is not trusted with pictures.
            return False

    def _make_adapter(self, model: str, creds: Any) -> ModelAdapter:
        provider_name = self.resolve_provider_for_model(model)
        # A free model is known to its provider by its own name, not by the chain's.
        api = free.api_model(model)
        if provider_name in self.endpoints:
            endpoint = self.endpoints[provider_name]
            return CompatibleAdapter(model.partition("/")[2], provider_name, endpoint)
        if provider_name == "fixed":
            # One reader per file, so that its next reply is the next one, not the first again.
            path = model[len(FIXED_PREFIX) :]
            if path not in self._fixed_readers:
                self._fixed_readers[path] = FixedAdapter(Path(path))
            return self._fixed_readers[path]
        if provider_name == "ollama":
            return OllamaAdapter(model_name=model, host=creds.ollama_host)
        if provider_name == "openai":
            return OpenAIAdapter(model_name=model, api_key=creds.openai_api_key)
        if provider_name == "vertex":
            vertex = vertex_from_environment() or {"token": "", "project": "", "region": ""}
            name = model.removeprefix(VERTEX_PREFIX)
            if name.startswith("claude"):
                return AnthropicAdapter(model_name=name, vertex=vertex)
            return GoogleAdapter(model_name=name, vertex=vertex)
        if provider_name == "bedrock":
            keys = keys_from_environment() or {"region": "", "access_key": "", "secret_key": ""}
            return BedrockAdapter(model, **keys)
        source = free.source_of(model)
        if source is not None and provider_name in ("groq", "zai", "cloudflare"):
            key = getattr(creds, f"{provider_name}_api_key")
            adapter = OpenAIAdapter(model_name=api, api_key=key)
            adapter.api_url = free.chat_url(source, creds.cloudflare_account_id or "")
            return adapter
        if provider_name == "openrouter":
            return OpenRouterAdapter(model_name=api, api_key=creds.openrouter_api_key)
        if provider_name == "gemini":
            return GoogleAdapter(model_name=api, api_key=creds.gemini_api_key)
        if provider_name == "deepseek":
            return DeepSeekAdapter(model_name=model, api_key=creds.deepseek_api_key)
        return AnthropicAdapter(model_name=model, api_key=creds.anthropic_api_key)

    async def _invoke_model_adapter(self, request: GatewayRequest, creds: Any) -> GatewayResponse:
        model = request.model_name
        adapter = self._make_adapter(model, creds)
        adapter.effort = "" if model in self.no_effort else request.effort
        adapter.speed = request.speed
        adapter.schema = request.schema
        adapter.think_refused = model in self.no_effort
        try:
            return await self._complete(adapter, request)
        except ProviderError as exc:
            if not getattr(adapter, "sent_effort", False) or exc.status not in EFFORT_REFUSED:
                raise
        # The field may be what was refused: if the same request works without it, it was.
        retry = self._make_adapter(model, creds)
        retry.schema, retry.think_refused = request.schema, True
        response = await self._complete(retry, request)
        self.no_effort.add(model)
        logger.info("Model '%s' refused the effort setting; it is no longer sent", model)
        if request.on_stream is not None:
            request.on_stream("no_effort", model)
        return response

    async def _complete(self, adapter: ModelAdapter, request: GatewayRequest) -> GatewayResponse:
        timeout = request.timeout_seconds
        if isinstance(adapter, CompatibleAdapter) and is_local(adapter.endpoint):
            timeout = max(timeout, LOCAL_FIRST_OUTPUT_SECONDS)
        reply = adapter.complete(
            request.messages or [AnkaMessage(role=MessageRole.USER, content=request.prompt)],
            system_prompt=request.system_prompt,
            max_tokens=request.max_tokens,
            temperature=request.temperature,
            tools=request.tools or None,
            timeout_seconds=timeout,
        )
        if request.on_stream is None:
            res = await reply
        else:
            res = await self._watch(adapter, reply, request)

        cost_usd, cost_known = res.cost_usd, res.cost_known
        if free.model_of(request.model_name) is not None:
            # A free model costs nothing, whatever price the adapter guesses for its name.
            cost_usd, cost_known = 0.0, True
        elif cost_known is None:
            prices = adapter.capabilities()
            unpriced = not (prices.input_cost_per_1m or prices.output_cost_per_1m)
            # For other names the adapters guess, so that the budget still counts.
            listed = request.model_name in self.SUPPORTED_MODELS or isinstance(
                adapter, CompatibleAdapter
            )
            cost_known = unpriced or (listed and bool(res.tokens_input or res.tokens_output))
        return GatewayResponse(
            text=res.content,
            model_name=res.model_name,
            prompt_tokens=res.tokens_input,
            completion_tokens=res.tokens_output,
            cost_usd=cost_usd,
            cost_known=cost_known,
            finish_reason=res.finish_reason,
            tool_calls=res.tool_calls,
            native=res.native,
            thinking_tokens=getattr(res, "thinking_tokens", 0),
        )

    async def _watch(
        self,
        adapter: ModelAdapter,
        reply: Awaitable[ModelResponse],
        request: GatewayRequest,
    ) -> ModelResponse:
        """Forward output as it arrives and give up on a model that goes quiet."""
        assert request.on_stream is not None
        forward = request.on_stream
        first_limit = FIRST_OUTPUT_SECONDS.get(request.model_name, DEFAULT_FIRST_OUTPUT_SECONDS)
        if isinstance(adapter, OllamaAdapter):
            first_limit = max(first_limit, request.timeout_seconds)
        if isinstance(adapter, CompatibleAdapter) and is_local(adapter.endpoint):
            first_limit = LOCAL_FIRST_OUTPUT_SECONDS  # The model may have to be loaded.
        activity = {"at": time.monotonic(), "started": False, "told": False, "pieces": 0}
        # A model on this computer shows what its server says it does, instead of "quiet".
        local = isinstance(adapter, OllamaAdapter)
        local_name = request.model_name.removeprefix(LOCAL_PREFIX)
        began = shown = time.monotonic()

        def on_stream(kind: str, fragment: str) -> None:
            activity.update(at=time.monotonic(), started=True, told=False)
            if kind == "text":
                activity["pieces"] += 1
            forward(kind, fragment)

        adapter.on_stream = on_stream
        forward("start", request.model_name)
        task = asyncio.ensure_future(reply)
        try:
            while True:
                done, _pending = await asyncio.wait({task}, timeout=0.5)
                if done:
                    answer = task.result()
                    if local:
                        await asyncio.to_thread(
                            local_progress.remember, local_name, time.monotonic() - began
                        )
                    return answer
                limit = STALL_SECONDS if activity["started"] else first_limit
                silent = time.monotonic() - activity["at"]
                if local:
                    if time.monotonic() - shown >= 2.0:
                        shown = time.monotonic()
                        text = await asyncio.to_thread(
                            local_progress.line,
                            local_name,
                            shown - began,
                            activity["pieces"],
                            adapter.host,
                        )
                        if text:
                            forward("progress", text)
                elif silent > QUIET_NOTICE_SECONDS and not activity["told"]:
                    activity["told"] = True
                    forward("quiet", request.model_name)
                if silent > limit:
                    raise NoOutputError(f"no output for {limit:.0f}s")
        finally:
            task.cancel()
