"""User settings from a config file and environment variables."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib  # type: ignore[no-redef]


@dataclass
class IndexingSettings:
    enabled: bool = False
    provider: str = "local"
    model: str = "sentence-transformers/all-MiniLM-L6-v2"
    roots: list[str] = field(default_factory=list)
    api_url: str = "https://api.openai.com/v1/embeddings"
    api_key_env: str = "SKYLLS_INDEXING_API_KEY"


@dataclass
class ModeSettings:
    write: bool = False


@dataclass
class Settings:
    indexing: IndexingSettings = field(default_factory=IndexingSettings)
    mode: ModeSettings = field(default_factory=ModeSettings)


def _truthy(value: str | None) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes", "on"}


def _load_toml(path: Path) -> dict[str, Any]:
    try:
        with path.open("rb") as handle:
            return tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def _config_path() -> Path | None:
    override = os.environ.get("SKYLLS_CONFIG")
    if override is not None:
        return Path(override) if override.strip() else None
    xdg = os.environ.get("XDG_CONFIG_HOME")
    if xdg:
        candidate = Path(xdg) / "skylls" / "config.toml"
        if candidate.is_file():
            return candidate
    candidate = Path.home() / ".config" / "skylls" / "config.toml"
    return candidate if candidate.is_file() else None


def load_settings() -> Settings:
    """Load settings. File values win over defaults; environment variables win over both."""
    settings = Settings()
    path = _config_path()
    data = _load_toml(path) if path and path.is_file() else {}

    indexing = data.get("indexing") or {}
    if "enabled" in indexing:
        settings.indexing.enabled = bool(indexing["enabled"])
    if indexing.get("provider"):
        settings.indexing.provider = str(indexing["provider"])
    if indexing.get("model"):
        settings.indexing.model = str(indexing["model"])
    if "roots" in indexing:
        settings.indexing.roots = [str(item) for item in indexing["roots"]]
    if indexing.get("api_url"):
        settings.indexing.api_url = str(indexing["api_url"])
    if indexing.get("api_key_env"):
        settings.indexing.api_key_env = str(indexing["api_key_env"])

    mode = data.get("mode") or {}
    if "write" in mode:
        settings.mode.write = bool(mode["write"])

    if "SKYLLS_INDEXING_ENABLED" in os.environ:
        settings.indexing.enabled = _truthy(os.environ.get("SKYLLS_INDEXING_ENABLED"))
    if os.environ.get("SKYLLS_INDEXING_PROVIDER"):
        settings.indexing.provider = os.environ["SKYLLS_INDEXING_PROVIDER"].strip()
    if os.environ.get("SKYLLS_INDEXING_MODEL"):
        settings.indexing.model = os.environ["SKYLLS_INDEXING_MODEL"].strip()
    if os.environ.get("SKYLLS_INDEXING_ROOTS"):
        raw = os.environ["SKYLLS_INDEXING_ROOTS"]
        settings.indexing.roots = [part.strip() for part in raw.replace(":", ",").split(",") if part.strip()]
    if os.environ.get("SKYLLS_INDEXING_API_URL"):
        settings.indexing.api_url = os.environ["SKYLLS_INDEXING_API_URL"].strip()
    if os.environ.get("SKYLLS_INDEXING_API_KEY_ENV"):
        settings.indexing.api_key_env = os.environ["SKYLLS_INDEXING_API_KEY_ENV"].strip()
    if "SKYLLS_WRITE" in os.environ:
        settings.mode.write = _truthy(os.environ.get("SKYLLS_WRITE"))
    return settings
