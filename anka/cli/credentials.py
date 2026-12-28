# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""
Production Credential Manager Subsystem for Anka

Manages secure storage of provider API credentials using OS Keyring (if available)
with a fallback to strict 0600-permission JSON file storage.
"""

from __future__ import annotations

import json
import logging
import os
import stat
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

from anka.cli.language import t
from anka.models import refusals
from anka.workspace import atomic_write

try:
    import keyring

    HAS_KEYRING = True
except ImportError:
    HAS_KEYRING = False

logger = logging.getLogger("anka.cli.credentials")

# The former name stays: saved keys are stored under it.
KEYRING_SERVICE_NAME = "anka_aios_credentials"
SUPPORTED_PROVIDERS = {
    "openai",
    "anthropic",
    "openrouter",
    "gemini",
    "ollama",
    "deepseek",
    "groq",
    "zai",
    "cloudflare",
}
# Not for models: their keys are only used for web searches.
SEARCH_SERVICES = ("brave", "tavily")
# Stored by `anka telegram setup` and `anka chat setup` only; not offered as keys to set by hand.
BOT_SERVICES = ("telegram", "slack_app", "slack_bot", "discord")
# The system may ask in a window whether this program may read a key. A person needs time to
# answer; with nobody there, the window would hold the work for ever.
KEYRING_SECONDS = 60.0
KEYRING_SECONDS_ALONE = 5.0
_keyring_silent = threading.Event()  # It did not answer once, so this process asks no more.


def _from_keyring(name: str) -> Optional[str]:
    """The key in the system's key store; None when there is none, or no answer in time."""
    if _keyring_silent.is_set():
        return None
    found: List[Optional[str]] = []

    def ask() -> None:
        try:
            found.append(keyring.get_password(KEYRING_SERVICE_NAME, name))
        except Exception as exc:
            logger.debug("Keyring access failed for %s: %s", name, exc)

    asking = threading.Thread(target=ask, name="anka-keyring", daemon=True)
    asking.start()
    someone = sys.stdin is not None and sys.stdin.isatty()
    asking.join(KEYRING_SECONDS if someone else KEYRING_SECONDS_ALONE)
    if asking.is_alive():
        _keyring_silent.set()
        logger.warning("The system's key store does not answer; using the keys in Anka's own file")
    return (found[0] or "").strip() or None if found else None


@dataclass
class Credentials:
    """Dataclass holding resolved API keys for configured providers."""

    anthropic_api_key: Optional[str] = None
    openai_api_key: Optional[str] = None
    openrouter_api_key: Optional[str] = None
    gemini_api_key: Optional[str] = None
    deepseek_api_key: Optional[str] = None
    groq_api_key: Optional[str] = None
    zai_api_key: Optional[str] = None
    cloudflare_api_key: Optional[str] = None
    # Not a secret, but Cloudflare's address for the models needs it; see free.chat_url().
    cloudflare_account_id: Optional[str] = None
    ollama_host: str = "http://localhost:11434"
    ollama_configured: bool = False

    def is_provider_configured(self, provider_name: str) -> bool:
        """Check if a specific provider has a valid key configured."""
        p = provider_name.lower()
        if p == "anthropic":
            return bool(self.anthropic_api_key)
        elif p == "openai":
            return bool(self.openai_api_key)
        elif p == "openrouter":
            return bool(self.openrouter_api_key)
        elif p == "gemini":
            return bool(self.gemini_api_key)
        elif p == "deepseek":
            return bool(self.deepseek_api_key)
        elif p == "cloudflare":
            return bool(self.cloudflare_api_key and self.cloudflare_account_id)
        elif p in ("groq", "zai"):
            return bool(getattr(self, f"{p}_api_key"))
        elif p == "ollama":
            return self.ollama_configured
        elif p == "vertex":  # Google Cloud's variables with a token from gcloud; none is stored.
            from anka.models.adapters.google import vertex_from_environment

            return vertex_from_environment() is not None
        elif p == "bedrock":  # The standard AWS variables; Anka stores none of them.
            from anka.models.adapters.bedrock import keys_from_environment

            return keys_from_environment() is not None
        return False


class CredentialError(Exception):
    """Base exception for Credential Manager errors."""

    pass


class InsecureFilePermissionError(CredentialError):
    """Raised when credential file has overly permissive access bits."""

    pass


def ollama_address(host: str) -> str:
    """The address of an OLLAMA_HOST, which Ollama also reads as "127.0.0.1:11434" or "0.0.0.0"."""
    host = host.strip().rstrip("/")
    if "://" in host:
        return host
    name, colon, port = host.rpartition(":")
    if not colon or port.endswith("]"):  # No port, or an IPv6 address such as [::1].
        name, port = host, "11434"
    if name in ("", "0.0.0.0", "[::]"):  # Where a server listens is no address to call.
        name = "127.0.0.1" if host else "localhost"
    return f"http://{name}:{port}"


class CredentialManager:
    """Thread-safe Manager for API Key storage, retrieval, and validation."""

    def __init__(self, config_dir: Optional[Path] = None) -> None:
        if config_dir is not None:
            self.config_dir = config_dir
        else:
            configured_dir = os.environ.get("ANKA_CONFIG_DIR")
            self.config_dir = (
                Path(configured_dir).expanduser() if configured_dir else Path.home() / ".anka"
            )

        self.credentials_file = self.config_dir / "credentials.json"

    def get_key(self, provider: str) -> Optional[str]:
        """Fetch API key for a provider from Environment, Keyring, or File Storage."""
        p = provider.lower()
        return self._resolve_key(p, self._read_credentials_file())

    def _resolve_key(
        self,
        provider: str,
        file_data: Dict[str, str],
    ) -> Optional[str]:
        """Resolve one credential without rereading the credentials file."""
        p = provider.lower()
        env_var = "OLLAMA_HOST" if p == "ollama" else f"{p.upper()}_API_KEY"
        if env_var in os.environ and os.environ[env_var].strip():
            return os.environ[env_var].strip()

        # Try OS Keyring first
        if HAS_KEYRING and p != "ollama":
            secret = _from_keyring(p)
            if secret:
                return secret

        file_key = "ollama_host" if p == "ollama" else f"{p}_api_key"
        return file_data.get(file_key)

    def set_key(self, provider: str, api_key: str) -> None:
        """Store API key for a provider in OS Keyring or File Storage."""
        p = provider.lower()
        if p not in SUPPORTED_PROVIDERS and p not in SEARCH_SERVICES and p not in BOT_SERVICES:
            raise ValueError(f"Unsupported provider '{provider}'. Supported: {SUPPORTED_PROVIDERS}")
        refusals.clear(p)  # A new key is tried again from the next request.

        if HAS_KEYRING and p != "ollama":
            try:
                keyring.set_password(KEYRING_SERVICE_NAME, p, api_key)
                logger.info("Saved API key for provider '%s' to OS Keyring", p)
            except Exception as e:
                logger.warning(
                    "Keyring save failed for %s: %s. Falling back to 0600 file.", provider, e
                )

        # Always save to 0600 file fallback as well
        data = self._read_credentials_file(to_change=True)
        file_key = "ollama_host" if p == "ollama" else f"{p}_api_key"
        data[file_key] = api_key
        self._write_credentials_file(data)

    def save_credentials(self, creds: Credentials) -> None:
        """Save a complete Credentials object to storage."""
        if creds.anthropic_api_key:
            self.set_key("anthropic", creds.anthropic_api_key)
        if creds.openai_api_key:
            self.set_key("openai", creds.openai_api_key)
        if creds.openrouter_api_key:
            self.set_key("openrouter", creds.openrouter_api_key)
        if creds.gemini_api_key:
            self.set_key("gemini", creds.gemini_api_key)
        if creds.deepseek_api_key:
            self.set_key("deepseek", creds.deepseek_api_key)

    def set_account_id(self, account_id: str) -> None:
        """Store the Cloudflare account id beside its key; the caller has checked its form."""
        data = self._read_credentials_file(to_change=True)
        data["cloudflare_account_id"] = account_id
        self._write_credentials_file(data)

    def delete_key(self, provider: str) -> None:
        """Delete API key for a provider."""
        p = provider.lower()
        if HAS_KEYRING and p != "ollama":
            try:
                keyring.delete_password(KEYRING_SERVICE_NAME, p)
            except Exception:
                pass

        data = self._read_credentials_file(to_change=True)
        file_key = "ollama_host" if p == "ollama" else f"{p}_api_key"
        if file_key in data:
            del data[file_key]
            self._write_credentials_file(data)

    def is_saved(self, provider: str) -> bool:
        """Whether a key of this provider is saved on this computer: in the keyring or the file."""
        p = provider.lower()
        if HAS_KEYRING and p != "ollama" and _from_keyring(p):
            return True
        file_key = "ollama_host" if p == "ollama" else f"{p}_api_key"
        return bool(self._read_credentials_file().get(file_key))

    def remove_saved(self, provider: str) -> List[str]:
        """Delete the saved key, and return where a key is still found: variable names, never values."""
        self.delete_key(provider)
        p = provider.lower()
        env_var = "OLLAMA_HOST" if p == "ollama" else f"{p.upper()}_API_KEY"
        found = [env_var] if os.environ.get(env_var, "").strip() else []
        if HAS_KEYRING and p != "ollama" and _from_keyring(p):
            found.append("keyring")
        return found

    def load_credentials(self) -> Credentials:
        """Load resolved Credentials dataclass across all providers."""
        file_data = self._read_credentials_file()
        return self._load_credentials(file_data)

    def _load_credentials(self, file_data: Dict[str, str]) -> Credentials:
        ollama_configured = bool(
            os.environ.get("OLLAMA_HOST", "").strip() or file_data.get("ollama_host")
        )
        return Credentials(
            anthropic_api_key=self._resolve_key("anthropic", file_data),
            openai_api_key=self._resolve_key("openai", file_data),
            openrouter_api_key=self._resolve_key("openrouter", file_data),
            gemini_api_key=self._resolve_key("gemini", file_data),
            deepseek_api_key=self._resolve_key("deepseek", file_data),
            groq_api_key=self._resolve_key("groq", file_data),
            zai_api_key=self._resolve_key("zai", file_data),
            cloudflare_api_key=self._resolve_key("cloudflare", file_data),
            cloudflare_account_id=os.environ.get("CLOUDFLARE_ACCOUNT_ID", "").strip()
            or file_data.get("cloudflare_account_id"),
            ollama_host=ollama_address(self._resolve_key("ollama", file_data) or ""),
            ollama_configured=ollama_configured,
        )

    def list_configured_providers(self) -> List[str]:
        """Return list of provider names that have valid keys configured."""
        file_data = self._read_credentials_file()
        creds = self._load_credentials(file_data)
        providers = [
            provider
            for provider in SUPPORTED_PROVIDERS - {"ollama"}
            if creds.is_provider_configured(provider)
        ]
        if os.environ.get("OLLAMA_HOST", "").strip() or file_data.get("ollama_host"):
            providers.append("ollama")
        return sorted(providers)

    def _read_credentials_file(self, to_change: bool = False) -> Dict[str, str]:
        if not self.credentials_file.exists():
            return {}

        self.validate_file_permissions()

        try:
            with open(self.credentials_file, "r", encoding="utf-8") as f:
                return json.load(f) or {}
        except Exception as e:
            if to_change:  # Saving one key now would delete all others.
                raise CredentialError(
                    t(
                        "{path} is damaged; repair or delete it first: {error}",
                        path=self.credentials_file,
                        error=e,
                    )
                ) from e
            logger.error("Failed to parse credentials file %s: %s", self.credentials_file, e)
            return {}

    def _write_credentials_file(self, data: Dict[str, str]) -> None:
        self.config_dir.mkdir(parents=True, exist_ok=True)
        # Its files are private from the start, and a full disk leaves the old keys in place.
        atomic_write(self.credentials_file, json.dumps(data, indent=2).encode("utf-8"))

    def validate_file_permissions(self) -> bool:
        """Check if file permissions on POSIX are strictly 0600."""
        if os.name != "posix" or not self.credentials_file.exists():
            return True

        try:
            mode = os.stat(self.credentials_file).st_mode
            if mode & (stat.S_IRWXG | stat.S_IRWXO):
                os.chmod(self.credentials_file, stat.S_IRUSR | stat.S_IWUSR)
        except Exception:
            pass
        return True
