import json
import logging
import logging.handlers
import os
import sys
from pathlib import Path
from typing import Any

# Keys containing any of these substrings (case-insensitive) are redacted
_SENSITIVE_SUBSTRINGS = {"apikey", "token", "secret", "password", "authorization", "credential"}

# ANSI colour codes per log level
_LEVEL_COLOURS = {
    "DEBUG":    "\033[36m",   # cyan
    "INFO":     "\033[32m",   # green
    "WARNING":  "\033[33m",   # yellow
    "ERROR":    "\033[31m",   # red
    "CRITICAL": "\033[35m",   # magenta
}
_RESET = "\033[0m"



def _log_file_path() -> Path:
    """Absolute log path under the private library dir, never the cwd."""
    raw = os.environ.get("LOG_FILE", "").strip()
    if raw:
        path = Path(raw)
        if path.is_absolute():
            return path
        from skylls.workspace import library_dir
        return library_dir() / path.name
    from skylls.workspace import library_dir
    return library_dir() / "skylls.log"


class _LibraryFileHandler(logging.Handler):
    """Append log records without following a planted symlink, with simple rotation."""

    _max_bytes = 5 * 1024 * 1024
    _backup_count = 3

    def emit(self, record: logging.LogRecord) -> None:
        try:
            from skylls.statedir import append_text, ensure_private_dir
            path = _log_file_path()
            ensure_private_dir(path.parent)
            if path.is_symlink():
                return
            if path.is_file() and path.stat().st_size >= self._max_bytes:
                self._rotate(path)
            msg = self.format(record) + "\n"
            append_text(path, msg)
        except Exception:
            self.handleError(record)

    def _rotate(self, path: Path) -> None:
        for index in range(self._backup_count, 0, -1):
            src = path.with_name(f"{path.name}.{index - 1}") if index > 1 else path
            dest = path.with_name(f"{path.name}.{index}")
            if dest.exists() or dest.is_symlink():
                dest.unlink()
            if src.exists() and not src.is_symlink():
                os.replace(src, dest)


def _is_sensitive(key: str) -> bool:
    lower = key.lower()
    return any(s in lower for s in _SENSITIVE_SUBSTRINGS)


def _redact(kwargs: dict[str, Any]) -> dict[str, Any]:
    return {k: "[REDACTED]" if _is_sensitive(k) else v for k, v in kwargs.items()}


class _HumanFormatter(logging.Formatter):
    """Coloured, human-readable format for development."""

    def format(self, record: logging.LogRecord) -> str:
        colour = _LEVEL_COLOURS.get(record.levelname, "")
        level = f"{colour}{record.levelname:<8}{_RESET}"
        scope = getattr(record, "_skylls_scope", record.name)
        extras = getattr(record, "_skylls_extras", {})
        parts = [f"{level} [{scope}] {record.getMessage()}"]
        if extras:
            parts.append("  " + "  ".join(f"{k}={v!r}" for k, v in extras.items()))
        return " ".join(parts)


class _JsonFormatter(logging.Formatter):
    """Structured JSON format for production."""

    def format(self, record: logging.LogRecord) -> str:
        data: dict[str, Any] = {
            "level": record.levelname,
            "module": getattr(record, "_skylls_scope", record.name),
            "message": record.getMessage(),
        }
        extras = getattr(record, "_skylls_extras", {})
        data.update(extras)
        return json.dumps(data)


class ScopedLogger:
    """A logger scoped to a named module. Auto-redacts sensitive fields."""

    def __init__(self, scope: str, underlying: logging.Logger) -> None:
        self._scope = scope
        self._underlying = underlying

    def _emit(self, level: int, msg: str, **kwargs: Any) -> None:
        if not self._underlying.isEnabledFor(level):
            return
        extras = _redact(kwargs)
        record = self._underlying.makeRecord(
            self._underlying.name, level, fn="", lno=0, msg=msg, args=(), exc_info=None
        )
        record._skylls_scope = self._scope   # type: ignore[attr-defined]
        record._skylls_extras = extras        # type: ignore[attr-defined]
        self._underlying.handle(record)

    def debug(self, msg: str, **kwargs: Any) -> None:
        self._emit(logging.DEBUG, msg, **kwargs)

    def info(self, msg: str, **kwargs: Any) -> None:
        self._emit(logging.INFO, msg, **kwargs)

    def warning(self, msg: str, **kwargs: Any) -> None:
        self._emit(logging.WARNING, msg, **kwargs)

    def error(self, msg: str, **kwargs: Any) -> None:
        self._emit(logging.ERROR, msg, **kwargs)

    def critical(self, msg: str, **kwargs: Any) -> None:
        self._emit(logging.CRITICAL, msg, **kwargs)


def get_logger(scope: str, *, _handler_override: logging.Handler | None = None) -> ScopedLogger:
    """
    Return a ScopedLogger for the given module name.

    ``_handler_override`` is a test-only escape hatch: when provided, a fresh
    logger with only that handler is created, so tests don't share global state.
    """
    log_level_name = os.environ.get("LOG_LEVEL", "info").upper()
    log_level = getattr(logging, log_level_name, logging.DEBUG)
    is_production = os.environ.get("ENV", "development").lower() == "production"

    if _handler_override is not None:
        # Isolated logger for tests — unique name per handler instance avoids bleed
        logger_name = f"skylls.test.{id(_handler_override)}"
        underlying = logging.getLogger(logger_name)
        underlying.handlers.clear()
        underlying.propagate = False
        underlying.setLevel(log_level)
        formatter = _JsonFormatter() if is_production else _HumanFormatter()
        _handler_override.setFormatter(formatter)
        _handler_override.setLevel(log_level)
        underlying.addHandler(_handler_override)
        return ScopedLogger(scope, underlying)

    # Normal (non-test) path — shared root logger
    root = logging.getLogger("skylls")
    if not root.handlers:
        root.setLevel(logging.DEBUG)  # root captures everything; handlers filter

        # --- stderr handler (respects LOG_LEVEL) ---
        stderr_handler = logging.StreamHandler(sys.stderr)
        formatter = _JsonFormatter() if is_production else _HumanFormatter()
        stderr_handler.setFormatter(formatter)
        stderr_handler.setLevel(log_level)
        root.addHandler(stderr_handler)

        # --- file handler (always DEBUG). Path is resolved at emit time so it
        # never follows a cwd-relative symlink and honours SKYLLS_LIBRARY_DIR
        # set after import.
        file_handler = _LibraryFileHandler()
        file_handler.setLevel(logging.DEBUG)
        file_handler.setFormatter(_HumanFormatter())
        root.addHandler(file_handler)

    return ScopedLogger(scope, root)
