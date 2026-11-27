"""simulator.py — Trigger simulator for Skylls.

Two simulation modes:

1. Token overlap (fast, no API)
   Tokenises the query with the same extractor logic used by the graph
   builder, then intersects with each skill's trigger tokens.
   Shows *Skylls' own conflict-detection logic* — useful for debugging
   false-positive conflict edges.

2. Semantic similarity (accurate, requires embedder)
   Embeds the query and compares it against each skill's description
   embedding via cosine similarity.  This is the closest approximation
   to how Claude Code actually routes to skills — Claude reads
   descriptions semantically, not by keyword lookup.

Both return the same result shape so the frontend can switch modes
without changing rendering logic.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any

from skylls.logger import get_logger
from skylls.tokens import skill_vocabulary, tokenise as _tokenise

_log = get_logger("simulator")


# ── Result shape ───────────────────────────────────────────────────────────────

def _make_result(
    node: dict[str, Any],
    score: float,
    matched_tokens: list[str],
    mode: str,
) -> dict[str, Any]:
    return {
        "node_id":        node["id"],
        "label":          node.get("label", node["id"]),
        "node_type":      node.get("type", "skill"),
        "path":           node.get("path", ""),
        "description":    (node.get("description") or "")[:200],
        "score":          round(score, 4),
        "matched_tokens": matched_tokens,
        "mode":           mode,
    }


# ── Token mode ─────────────────────────────────────────────────────────────────

def simulate_token(
    query: str,
    graph_dict: dict[str, Any],
    *,
    min_score: float = 0.0,
) -> list[dict[str, Any]]:
    """Token-overlap simulation.

    Tokenises *query* and intersects with each node's trigger token set.
    Score = |overlap| / |node_triggers|  (fraction of skill's triggers matched).

    Args:
        query:      The user's input phrase.
        graph_dict: Serialised graph (graph.to_dict()).
        min_score:  Filter out results below this threshold.

    Returns:
        List of result dicts sorted by score descending.
    """
    if not query.strip():
        return []

    query_tokens = _tokenise(query)
    if not query_tokens:
        return []

    results: list[dict[str, Any]] = []

    for node in graph_dict.get("nodes", []):
        if node.get("type") not in ("skill", "agent", "plugin_hub"):
            continue

        all_triggers = skill_vocabulary(node.get("triggers") or [], node.get("description", ""))

        if not all_triggers:
            continue

        overlap = query_tokens & all_triggers
        if not overlap:
            continue

        score = len(overlap) / len(all_triggers)
        if score < min_score:
            continue

        results.append(_make_result(
            node, score, sorted(overlap), mode="token"
        ))

    results.sort(key=lambda r: r["score"], reverse=True)
    _log.debug("token simulation", query=query, hits=len(results))
    return results


# ── Activation over inventory rows (#05) ───────────────────────────────────────

class ActivationIndex:
    """Prepare activation vocabulary once for many phrases over the same pool.

    Matches simulate_activation's scores, rounded-score ordering, input-order
    ties and top-k limit. Same-name rows remain separate candidates.
    """
    def __init__(self, rows: list[dict[str, Any]]):
        self._skills = [row for row in rows if row["kind"] == "skill"]
        self._sizes: list[int] = []
        self._postings: dict[str, list[int]] = defaultdict(list)
        for index, row in enumerate(self._skills):
            tokens = skill_vocabulary(row.get("triggers") or [], row.get("description", ""))
            self._sizes.append(len(tokens))
            for token in tokens:
                self._postings[token].append(index)

    def predict(self, phrase: str, *, top_k: int = 5, min_score: float = 0.0) -> list[dict[str, Any]]:
        overlaps = Counter(index for token in _tokenise(phrase) for index in self._postings.get(token, ()))
        hits = []
        for index in sorted(overlaps):
            score = overlaps[index] / self._sizes[index]
            if score >= min_score:
                row = self._skills[index]
                hits.append({"id": row["id"], "name": row["name"], "score": round(score, 4)})
        hits.sort(key=lambda hit: hit["score"], reverse=True)
        return hits[:top_k]

def simulate_semantic(
    phrase: str,
    rows: list[dict[str, Any]],
    embedder: Any,
    *,
    top_k: int = 5,
    min_score: float = 0.0,
    index_roots: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Rank skills by cosine similarity between the phrase and each description."""
    from skylls.indexing import cosine, under_roots

    skills = [row for row in rows if row["kind"] == "skill"]
    if index_roots:
        skills = [row for row in skills if under_roots(row.get("path") or "", index_roots)]
    if not phrase.strip() or not skills:
        return []
    texts = [phrase] + [(row.get("description") or row.get("name") or "") for row in skills]
    vectors = embedder.embed(texts)
    if not vectors or len(vectors) != len(texts):
        return []
    query_vec = vectors[0]
    hits: list[dict[str, Any]] = []
    for row, vector in zip(skills, vectors[1:]):
        score = cosine(query_vec, vector)
        if score >= min_score:
            hits.append({"id": row["id"], "name": row["name"], "score": round(score, 4)})
    hits.sort(key=lambda hit: hit["score"], reverse=True)
    return hits[:top_k]


def simulate_activation(
    phrase: str,
    rows: list[dict[str, Any]],
    *,
    top_k: int = 5,
    min_score: float = 0.0,
    mode: str | None = None,
    embedder: Any | None = None,
    index_roots: list[str] | None = None,
    settings: Any | None = None,
) -> list[dict[str, Any]]:
    """Predicted-active skills for *phrase*.

    Token mode is the default fallback: deterministic, no embedder or API call.
    Semantic mode is used when requested (or when indexing is enabled in settings)
    and an embedder is available; otherwise it falls back to token mode.
    Returns ``[{id, name, score}, ...]`` ranked, best first.
    """
    if mode != "token":
        if settings is None and (mode == "semantic" or embedder is not None or index_roots is not None):
            from skylls.settings import Settings
            settings = Settings()
            settings.indexing.enabled = True
        elif settings is None:
            from skylls.settings import load_settings
            settings = load_settings()
        use_semantic = mode == "semantic" or (mode is None and settings.indexing.enabled)
        if use_semantic:
            from skylls.indexing import get_embedder
            chosen = embedder if embedder is not None else get_embedder(settings)
            roots = index_roots if index_roots is not None else list(settings.indexing.roots)
            if chosen is not None:
                return simulate_semantic(
                    phrase, rows, chosen, top_k=top_k, min_score=min_score, index_roots=roots or None,
                )
    graph = {"nodes": [
        {"id": r["id"], "label": r["name"], "type": "skill",
         "triggers": r.get("triggers") or [], "description": r.get("description", "")}
        for r in rows if r["kind"] == "skill"
    ]}
    hits = simulate_token(phrase, graph, min_score=min_score)[:top_k]
    return [{"id": h["node_id"], "name": h["label"], "score": h["score"]} for h in hits]
