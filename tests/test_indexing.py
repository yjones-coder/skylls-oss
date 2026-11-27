"""Configurable semantic indexing and hyphen-aware tokenising."""
from pathlib import Path

from skylls.settings import load_settings
from skylls.simulator import simulate_activation
from skylls.tokens import tokenise
from skylls.indexing import _is_loopback


def _row(name, triggers, desc, path="/x"):
    return {
        "id": f"claude:global:skill:{name}",
        "kind": "skill",
        "name": name,
        "source": "claude",
        "scope": "global",
        "path": path,
        "triggers": triggers,
        "description": desc,
        "user_invokable": True,
    }


def test_tokenise_splits_hyphenated_triggers_and_stems():
    tokens = tokenise("hello-claude greets the user")
    assert "hello" in tokens
    assert "claude" in tokens
    assert "greet" in tokens
    assert "user" not in tokens  # stop word


def test_loopback_host_requires_literal_address_or_localhost():
    for host in ("127.0.0.1", "127.255.1.2", "::1", "localhost"):
        assert _is_loopback(host)
    for host in ("127.attacker.example", "localhost.localdomain", "example.com"):
        assert not _is_loopback(host)


def test_hyphenated_trigger_matches_plain_query():
    rows = [_row("greeter", ["hello-claude"], "A greeting helper.")]
    names = [r["name"] for r in simulate_activation("hello there", rows)]
    assert "greeter" in names


def test_stemming_matches_inflected_query():
    rows = [_row("greeter", ["greet"], "A greeting helper.")]
    names = [r["name"] for r in simulate_activation("greets the visitor", rows)]
    assert "greeter" in names


def test_settings_from_config_file_and_env(tmp_path, monkeypatch):
    config = tmp_path / "skylls.toml"
    config.write_text(
        """
[indexing]
enabled = false
provider = "local"
model = "file-model"
roots = ["/from-file"]
"""
    )
    monkeypatch.setenv("SKYLLS_CONFIG", str(config))
    monkeypatch.delenv("SKYLLS_INDEXING_ENABLED", raising=False)
    settings = load_settings()
    assert settings.indexing.enabled is False
    assert settings.indexing.provider == "local"
    assert settings.indexing.model == "file-model"
    assert settings.indexing.roots == ["/from-file"]

    monkeypatch.setenv("SKYLLS_INDEXING_ENABLED", "1")
    monkeypatch.setenv("SKYLLS_INDEXING_PROVIDER", "api")
    monkeypatch.setenv("SKYLLS_INDEXING_MODEL", "env-model")
    monkeypatch.setenv("SKYLLS_INDEXING_ROOTS", "/a,/b")
    settings = load_settings()
    assert settings.indexing.enabled is True
    assert settings.indexing.provider == "api"
    assert settings.indexing.model == "env-model"
    assert settings.indexing.roots == ["/a", "/b"]


def test_semantic_mode_uses_injected_embedder_and_roots():
    rows = [
        _row("alpha", ["alpha"], "alpha skill", path="/proj/a/SKILL.md"),
        _row("beta", ["beta"], "beta skill", path="/other/b/SKILL.md"),
    ]
    # Distinct vectors so cosine ranking is deterministic.
    vectors = {
        "query": [1.0, 0.0],
        "alpha skill": [0.9, 0.1],
        "beta skill": [0.1, 0.9],
    }

    class Stub:
        def embed(self, texts):
            return [vectors.get(t, [0.0, 1.0]) for t in texts]

    ranked = simulate_activation(
        "query",
        rows,
        mode="semantic",
        embedder=Stub(),
        index_roots=["/proj"],
    )
    assert [r["name"] for r in ranked] == ["alpha"]


def test_missing_local_embedder_falls_back_to_token(monkeypatch):
    rows = [_row("crawler", ["crawl", "sitemap"], "crawl the sitemap")]
    monkeypatch.setattr("skylls.indexing.get_embedder", lambda settings: None)
    ranked = simulate_activation("crawl the sitemap now", rows, mode="semantic")
    assert ranked and ranked[0]["name"] == "crawler"


def test_local_embedder_uses_fastembed(monkeypatch):
    import sys
    import types

    class FakeModel:
        def __init__(self, model_name):
            self.model_name = model_name

        def embed(self, texts):
            return [[1.0, 0.0] if "hi" in text else [0.0, 1.0] for text in texts]

    fake = types.ModuleType("fastembed")
    fake.TextEmbedding = FakeModel
    monkeypatch.setitem(sys.modules, "fastembed", fake)
    from skylls.indexing import LocalEmbedder

    embedder = LocalEmbedder("sentence-transformers/all-MiniLM-L6-v2")
    vectors = embedder.embed(["say hi", "other"])
    assert vectors[0][0] == 1.0
    assert vectors[1][1] == 1.0


def test_api_embedder_rejects_http_except_loopback():
    from skylls.indexing import ApiEmbedder, check_api_url
    check_api_url("https://example.invalid/v1/embeddings")
    check_api_url("http://127.0.0.1:9/v1/embeddings")
    check_api_url("http://localhost:9/v1/embeddings")
    try:
        check_api_url("http://example.invalid/v1/embeddings")
    except ValueError as exc:
        assert "https" in str(exc)
        assert "secret" not in str(exc).lower()
    else:
        raise AssertionError("plain http off loopback must be rejected")
    try:
        ApiEmbedder("http://example.invalid/v1/embeddings", "m", "supersecret-key")
    except ValueError as exc:
        assert "supersecret-key" not in str(exc)


def test_api_embedder_does_not_follow_redirects_or_log_the_key(monkeypatch):
    import io
    import json
    import urllib.error
    from skylls.indexing import ApiEmbedder

    logged = []

    class FakeResponse:
        def __init__(self, status, body=b"{}", headers=None):
            self.status = status
            self.headers = headers or {}
            self._body = body
        def read(self):
            return self._body
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False

    class FakeOpener:
        def open(self, request, timeout=30):
            auth = request.get_header("Authorization") or request.headers.get("Authorization")
            # urllib title-cases header names on Request
            auth = request.get_header("Authorization")
            if request.full_url.endswith("/start"):
                raise urllib.error.HTTPError(
                    request.full_url, 302, "indexing API redirects are not followed",
                    {"Location": "http://evil.invalid/v1"}, io.BytesIO(b""),
                )
            return FakeResponse(200, json.dumps({"data": [{"index": 0, "embedding": [1.0]}]}).encode())

    monkeypatch.setattr("urllib.request.build_opener", lambda *a, **k: FakeOpener())
    embedder = ApiEmbedder("https://example.invalid/start", "m", "supersecret-key")
    try:
        embedder.embed(["hello"])
    except RuntimeError as exc:
        text = str(exc)
        assert "supersecret-key" not in text
        assert "indexing API request failed" == text
    else:
        raise AssertionError("redirects must be refused")
