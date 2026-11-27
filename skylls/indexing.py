"""Optional semantic embedders. The core stays usable without this extra."""
from __future__ import annotations

import json
import ipaddress
import os
import urllib.error
import urllib.request
from typing import Protocol
from urllib.parse import urlparse

from skylls.settings import IndexingSettings, Settings


class Embedder(Protocol):
    def embed(self, texts: list[str]) -> list[list[float]]:
        ...


class LocalEmbedder:
    """Default provider. Needs the optional `skylls[index]` extra (fastembed, CPU)."""

    def __init__(self, model: str):
        from fastembed import TextEmbedding  # type: ignore[import-not-found]

        self._model = TextEmbedding(model_name=model)

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors = []
        for vector in self._model.embed(list(texts)):
            vectors.append(vector.tolist() if hasattr(vector, "tolist") else list(vector))
        return vectors


_LOOPBACK_HOSTS = {"localhost"}


def _is_loopback(host: str | None) -> bool:
    if not host:
        return False
    name = host.lower().strip("[]")
    if name in _LOOPBACK_HOSTS:
        return True
    try:
        address = ipaddress.ip_address(name)
    except ValueError:
        return False
    return address.version == 6 and address == ipaddress.IPv6Address("::1") or (
        address.version == 4 and address in ipaddress.IPv4Network("127.0.0.0/8")
    )


def check_api_url(url: str) -> None:
    """Reject non-https URLs except on loopback. Never include a key in the error."""
    parsed = urlparse(url)
    if not parsed.scheme or not parsed.netloc:
        raise ValueError("indexing API URL is not valid")
    if _is_loopback(parsed.hostname):
        if parsed.scheme not in {"http", "https"}:
            raise ValueError("loopback indexing API URL must use http or https")
        return
    if parsed.scheme != "https":
        raise ValueError("indexing API URL must use https, except on loopback")


class _RefuseRedirects(urllib.request.HTTPErrorProcessor):
    """Do not follow redirects, so an Authorization header cannot move host."""

    def http_response(self, request, response):
        if 300 <= response.status < 400:
            raise urllib.error.HTTPError(
                request.full_url,
                response.status,
                "indexing API redirects are not followed",
                response.headers,
                response,
            )
        return response

    https_response = http_response


class ApiEmbedder:
    """Optional remote embeddings endpoint (OpenAI-compatible JSON)."""

    def __init__(self, url: str, model: str, api_key: str):
        check_api_url(url)
        self._url = url
        self._model = model
        self._api_key = api_key

    def embed(self, texts: list[str]) -> list[list[float]]:
        check_api_url(self._url)
        payload = json.dumps({"model": self._model, "input": texts}).encode("utf-8")
        request = urllib.request.Request(
            self._url,
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self._api_key}",
            },
            method="POST",
        )
        opener = urllib.request.build_opener(_RefuseRedirects)
        send = getattr(opener, "open")
        try:
            with send(request, timeout=30) as response:
                body = json.loads(response.read().decode("utf-8"))
        except Exception as exc:
            # Never include the request (and therefore the key) in a logged or raised message.
            raise RuntimeError("indexing API request failed") from exc
        items = sorted(body.get("data") or [], key=lambda item: item.get("index", 0))
        return [item["embedding"] for item in items]


def get_embedder(settings: Settings) -> Embedder | None:
    """Return an embedder, or None so callers can fall back to token mode."""
    indexing: IndexingSettings = settings.indexing
    if indexing.provider == "api":
        key = os.environ.get(indexing.api_key_env, "").strip()
        if not key:
            return None
        return ApiEmbedder(indexing.api_url, indexing.model, key)
    try:
        return LocalEmbedder(indexing.model)
    except ImportError:
        return None


def cosine(left: list[float], right: list[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    dot = sum(a * b for a, b in zip(left, right))
    norm_l = sum(a * a for a in left) ** 0.5
    norm_r = sum(b * b for b in right) ** 0.5
    if not norm_l or not norm_r:
        return 0.0
    return dot / (norm_l * norm_r)


def under_roots(path: str, roots: list[str]) -> bool:
    if not roots:
        return True
    resolved = os.path.abspath(path)
    for root in roots:
        prefix = os.path.abspath(root)
        if resolved == prefix or resolved.startswith(prefix.rstrip(os.sep) + os.sep):
            return True
    return False
