# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Free model sources, and the order in which they take over from each other.

The table was read from the providers' pages on CHECKED; change it there when a page changes.
Only the models named here are ever used as free, so a paid model cannot come in through a
name in a project, an answer or a setting.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from anka.cli.language import t
from anka.workspace import atomic_write, config_root

CHECKED = "2026-12-26"
# Used when neither the provider's header nor the table says when a limit comes back.
DEFAULT_REST_SECONDS = 1_800.0
# A header that names a time further away than this is taken for a mistake.
MAX_HEADER_REST_SECONDS = 26 * 3_600.0
UTC = dt.timezone.utc


@dataclass(frozen=True)
class FreeModel:
    # The name in the chain and in the user's settings: "free/<provider>/<model id>", except
    # OpenRouter's router, which keeps its own name. Never the same as a name the user chose.
    id: str
    # The model id the provider itself knows.
    api: str
    # Not every provider says it; the guess is small so that a request fits most of them.
    context_window: int = 100_000
    # 0 when the table knows no such limit.
    tokens_per_minute: int = 0


@dataclass(frozen=True)
class FreeSource:
    provider: str
    label: str
    models: Tuple[FreeModel, ...]
    # "utc" or "pacific": when the daily limit comes back, at midnight in that zone. "": unknown.
    reset: str = ""
    # Address of an OpenAI-compatible chat server; "" when the provider has its own adapter.
    url: str = ""
    # False while the source cannot be reached yet, for example without the account id it needs.
    wired: bool = True


SOURCES: Tuple[FreeSource, ...] = (
    FreeSource(
        "openrouter",
        "OpenRouter",
        (FreeModel("openrouter/free", "openrouter/free"),),
        reset="utc",
    ),
    FreeSource(
        "gemini",
        "Google Gemini",
        (
            FreeModel("free/gemini/gemini-3.8-flash", "gemini-3.8-flash"),
            FreeModel("free/gemini/gemini-3.6-flash", "gemini-3.6-flash"),
        ),
        reset="pacific",
    ),
    FreeSource(
        "groq",
        "Groq",
        (
            FreeModel(
                "free/groq/openai/gpt-oss-120b", "openai/gpt-oss-120b", tokens_per_minute=8_000
            ),
            FreeModel("free/groq/qwen/qwen3.8-27b", "qwen/qwen3.8-27b", tokens_per_minute=8_000),
        ),
        url="https://api.groq.com/openai/v1/chat/completions",
    ),
    FreeSource(
        "zai",
        "Z.ai",
        (FreeModel("free/zai/glm-4.7-flash", "glm-4.7-flash"),),
        url="https://api.z.ai/api/paas/v4/chat/completions",
    ),
    FreeSource(
        "cloudflare",
        "Cloudflare Workers AI",
        (FreeModel("free/cloudflare/@cf/openai/gpt-oss-120b", "@cf/openai/gpt-oss-120b"),),
        reset="utc",
        # Needs the account id the user gives at login; see chat_url().
        url="https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1/chat/completions",
    ),
)

# The states a free model can be in; see states().
READY, RESTING, NO_KEY, NOT_AGREED, NOT_AVAILABLE = (
    "ready",
    "resting",
    "no key",
    "not agreed",
    "not available",
)
# Why a free source gave way, as sent with FREE_MOVED.
WHYS = ("day", "minute", "size", "refused")
FREE_MOVED = "free_moved"
# Prefix of the state file's keys for models a provider refused today.
REFUSED = "refused "


@dataclass(frozen=True)
class SourceState:
    label: str
    provider: str
    model: str
    state: str
    # Seconds since 1970 when a resting model is asked again; None otherwise.
    back_at: Optional[float] = None


class FreeRestError(RuntimeError):
    """Every free source the user agreed to has used up its limit for now."""

    def __init__(self, back_at: float, label: str) -> None:
        self.back_at = back_at
        self.label = label
        super().__init__(
            t(
                "Free models are used up for now. {label} comes back first, at {when}.",
                label=label,
                when=local_time(back_at),
            )
        )


# Cloudflare shows its account ids as 32 lowercase hexadecimal characters.
ACCOUNT_ID = re.compile(r"[0-9a-f]{32}")


def valid_account_id(value: str) -> bool:
    return bool(ACCOUNT_ID.fullmatch(value))


def account_question() -> str:
    return t("Cloudflare account id (32 letters and digits, from the dashboard)")


def account_problem() -> str:
    return t("That is not an account id: it has 32 letters and digits.")


def chat_url(source: FreeSource, account_id: str = "") -> str:
    """Return the chat address of a source; an account id is checked before it goes into one."""
    if "{account_id}" not in source.url:
        return source.url
    if not valid_account_id(account_id):
        raise ValueError(account_problem())
    return source.url.format(account_id=account_id)


def source_of(model: str) -> Optional[FreeSource]:
    """Return the free source that offers this model id, if it is one of the table's."""
    for source in SOURCES:
        if any(item.id == model for item in source.models):
            return source
    return None


def model_providers() -> Dict[str, str]:
    """Return every free model id with the provider that serves it."""
    return {item.id: source.provider for source in SOURCES for item in source.models}


def model_of(model: str) -> Optional[FreeModel]:
    """Return the table's entry for a free model id, if it is one."""
    for source in SOURCES:
        for item in source.models:
            if item.id == model:
                return item
    return None


def api_model(model: str) -> str:
    """Return the id a provider knows for a free model id; any other name is returned as is."""
    for source in SOURCES:
        for item in source.models:
            if item.id == model:
                return item.api
    return model


def moved_event(source_from: str, source_to: str, why: str, back_at: Optional[float]) -> str:
    """Return what a FREE_MOVED event carries, as JSON; ``why`` is one of WHYS."""
    if why not in WHYS:
        raise ValueError(f"unknown reason for a move: {why}")
    return json.dumps(
        {"from": source_from, "to": source_to, "why": why, "back_at": back_at}, ensure_ascii=False
    )


def local_time(back_at: float, now: Optional[float] = None) -> str:
    """Return a time on this computer: "03:00", with the date when it is 24 hours away or more."""
    now = time.time() if now is None else now
    when = time.localtime(back_at)
    if abs(back_at - now) < 24 * 3600:
        return time.strftime("%H:%M", when)
    return time.strftime("%Y-%m-%d %H:%M", when)


def states(creds: Any, now: Optional[float] = None) -> List[SourceState]:
    """Say, for every free model in the table, whether it can take over now and why not."""
    now = time.time() if now is None else now
    agreed = load_agreed(agreed_path())
    rests = load_rests(rests_path())
    found: List[SourceState] = []
    for source in SOURCES:
        for item in source.models:
            found.append(_state(source, item, creds, agreed, rests, now))
    return found


def _state(
    source: FreeSource,
    item: FreeModel,
    creds: Any,
    agreed: Set[str],
    rests: Dict[str, float],
    now: float,
) -> SourceState:
    def at(state: str, back_at: Optional[float] = None) -> SourceState:
        return SourceState(source.label, source.provider, item.id, state, back_at)

    if not source.wired:
        return at(NOT_AVAILABLE)
    if not creds.is_provider_configured(source.provider):
        return at(NO_KEY)
    if source.provider != "openrouter" and source.provider not in agreed:
        return at(NOT_AGREED)
    if rests.get(REFUSED + item.id, 0.0) > now:
        return at(NOT_AVAILABLE)
    until = max(rests.get(source.provider, 0.0), rests.get(item.id, 0.0))
    if until > now:
        return at(RESTING, until)
    return at(READY)


def nth_sunday(year: int, month: int, n: int) -> dt.date:
    first = dt.date(year, month, 1)
    return first + dt.timedelta(days=(6 - first.weekday()) % 7 + 7 * (n - 1))


def pacific_is_summer(day: dt.date) -> bool:
    """Whether midnight of this day is in US daylight time (the change itself is at 2 a.m.).

    The rule since 2007: from the second Sunday of March to the first Sunday of November.
    No zone data is needed, which matters on Windows.
    """
    return nth_sunday(day.year, 3, 2) < day <= nth_sunday(day.year, 11, 1)


def midnight_utc(rule: str, day: dt.date) -> dt.datetime:
    if rule == "utc":
        hours = 0
    elif rule == "pacific":
        hours = 7 if pacific_is_summer(day) else 8
    else:
        raise ValueError(f"unknown reset rule: {rule}")
    return dt.datetime(day.year, day.month, day.day, tzinfo=UTC) + dt.timedelta(hours=hours)


def next_reset(rule: str, now: float) -> float:
    """Return the first midnight of the rule's zone after ``now``, in seconds since 1970."""
    current = dt.datetime.fromtimestamp(now, UTC)
    # Pacific is 7 or 8 hours behind UTC, so the zone's date is one of these three.
    first = (current - dt.timedelta(hours=8)).date()
    for offset in range(3):
        reset = midnight_utc(rule, first + dt.timedelta(days=offset)).timestamp()
        if reset > now:
            return reset
    raise AssertionError("no midnight in three days")  # pragma: no cover


def rest_until(source: FreeSource, now: float, header_reset: Optional[float] = None) -> float:
    """Return when a source that used up its daily limit can be asked again."""
    if header_reset is not None and now < header_reset <= now + MAX_HEADER_REST_SECONDS:
        return header_reset
    if source.reset:
        return next_reset(source.reset, now)
    return now + DEFAULT_REST_SECONDS


def rests_path() -> Path:
    return config_root() / "free_rest.json"


def load_rests(path: Path) -> Dict[str, float]:
    """Return when each provider can be asked again; a damaged file counts as none."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(name): float(until) for name, until in data.items() if _is_number(until)}


def save_rests(rests: Dict[str, float], path: Path) -> Dict[str, float]:
    """Write the rests with those on disk, keeping the later time for each; return the result.

    Another Anka process may have written the file since this one read it.
    """
    merged = dict(rests)
    for name, until in load_rests(path).items():
        merged[name] = max(until, merged.get(name, 0.0))
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path, json.dumps(merged, indent=2, sort_keys=True).encode("utf-8"))
    return merged


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


# Providers whose free use the user is asked about at login; the answer decides the chain.
ASKED = ("gemini", "groq", "zai", "cloudflare")


def consent_question(provider: str) -> str:
    """Say, in one plain question, what agreeing to free use of a provider's key means."""
    if provider == "gemini":
        return t(
            "Use it for free work? Google uses free requests to improve its products."
            " Only if billing is off in this project."
        )
    if provider == "groq":
        return t("Use it for free work? Only with the free plan: a paid plan's key costs money.")
    return t("Use it for free work? Only the free models Anka lists are used.")


def record_consent(provider: str, agreed: bool, path: Optional[Path] = None) -> None:
    path = path or agreed_path()
    names = load_agreed(path)
    save_agreed(names | {provider} if agreed else names - {provider}, path)


def agreed_path() -> Path:
    return config_root() / "free_sources.json"


def load_agreed(path: Path) -> Set[str]:
    """Return the providers the user agreed to use for free; anything else counts as none."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    names = data.get("agreed", []) if isinstance(data, dict) else []
    return {str(name) for name in names if isinstance(name, str)}


def save_agreed(names: Iterable[str], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"agreed": sorted(set(names))}
    atomic_write(path, json.dumps(data, indent=2).encode("utf-8"))
