"""Shared tokenising for activation, overlap and the token-mode fallback."""
from __future__ import annotations

import re
from functools import lru_cache

_SPLIT_RE = re.compile(r"[^\w]+")

_STOP_WORDS: frozenset[str] = frozenset(
    {
        "a", "an", "the", "and", "or", "but", "if", "in", "on", "at", "to",
        "for", "of", "with", "by", "from", "as", "is", "was", "are", "were",
        "be", "been", "being", "have", "has", "had", "do", "does", "did",
        "will", "would", "could", "should", "may", "might", "can", "need",
        "shall", "use", "used", "using", "this", "that", "these", "those",
        "it", "its", "also", "not", "no", "nor", "so", "yet", "both",
        "either", "each", "any", "all", "more", "most", "other", "such",
        "than", "then", "too", "very", "just", "into", "about", "when",
        "user", "wants", "want", "like", "make", "makes", "get", "gets",
        "new", "one", "two", "three", "your", "their", "our", "my", "his",
        "her", "how", "what", "which", "who", "why", "where", "here",
        "there", "they", "them", "we", "you", "he", "she", "me", "him",
        "says", "via", "check", "checks", "tracking", "reports", "report",
        "uses", "covering", "evaluates", "across", "deep",
        "analysis", "audit", "seo", "ads", "google", "campaign",
        "advertising", "quality", "page", "content", "data", "search",
        "optimization", "platform", "paid", "creative", "generate",
        "keyword", "structure", "schema", "strategy", "technical",
    }
)


def light_stem(token: str) -> str:
    """A light English stemmer for triggers and queries (plurals and simple tense)."""
    if len(token) <= 3:
        return token
    if token.endswith("ies") and len(token) > 4:
        return token[:-3] + "y"
    if token.endswith("ing") and len(token) > 5:
        return token[:-3]
    if token.endswith("ed") and len(token) > 4:
        return token[:-2]
    if token.endswith("es") and len(token) > 4:
        return token[:-2]
    if token.endswith("s") and not token.endswith(("ss", "us", "is")):
        return token[:-1]
    return token


@lru_cache(maxsize=4096)
def tokenise(text: str) -> frozenset[str]:
    """Split on non-word characters (including hyphens), drop stop words, stem."""
    tokens: set[str] = set()
    for raw in _SPLIT_RE.split(text.lower()):
        if not raw or len(raw) < 3 or raw in _STOP_WORDS:
            continue
        stemmed = light_stem(raw)
        if stemmed and len(stemmed) >= 3 and stemmed not in _STOP_WORDS:
            tokens.add(stemmed)
    return frozenset(tokens)


def skill_vocabulary(triggers: list[str] | None, description: str = "") -> set[str]:
    """Tokenise both trigger strings and the description into one set."""
    tokens: set[str] = set()
    for trigger in triggers or []:
        tokens |= tokenise(trigger)
    tokens |= tokenise(description or "")
    return tokens
