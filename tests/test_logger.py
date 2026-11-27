import logging
import os
from io import StringIO

from skylls.logger import get_logger


# ---------------------------------------------------------------------------
# Test 5 — tracer bullet: scoped logger includes module name in output
# ---------------------------------------------------------------------------

def test_scoped_logger_includes_module_name():
    stream = StringIO()
    handler = logging.StreamHandler(stream)

    logger = get_logger("scanner", _handler_override=handler)
    logger.info("found skills", count=42)

    output = stream.getvalue()
    assert "scanner" in output


# ---------------------------------------------------------------------------
# Test 6 — sensitive fields are redacted; safe fields pass through
# ---------------------------------------------------------------------------

def test_sensitive_fields_are_redacted():
    stream = StringIO()
    handler = logging.StreamHandler(stream)
    logger = get_logger("embedder", _handler_override=handler)

    logger.info(
        "calling api",
        apiKey="sk-secret-123",
        token="Bearer xyz",
        password="hunter2",
        authorization="Basic abc",
        secret="shh",
        credential="my-cred",
        count=5,  # safe field — must NOT be redacted
    )

    output = stream.getvalue()
    assert "sk-secret-123" not in output
    assert "Bearer xyz" not in output
    assert "hunter2" not in output
    assert "Basic abc" not in output
    assert "shh" not in output
    assert "my-cred" not in output
    assert "[REDACTED]" in output
    # Safe field passes through
    assert "5" in output


# ---------------------------------------------------------------------------
# Test 7 — DEBUG suppressed at INFO level; INFO still appears
# ---------------------------------------------------------------------------

def test_debug_suppressed_at_info_level(monkeypatch):
    monkeypatch.setenv("LOG_LEVEL", "INFO")

    stream = StringIO()
    handler = logging.StreamHandler(stream)
    logger = get_logger("graph", _handler_override=handler)

    logger.debug("this should not appear")
    logger.info("this should appear")

    output = stream.getvalue()
    assert "this should not appear" not in output
    assert "this should appear" in output
