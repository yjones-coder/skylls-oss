"""Improve verb — description quality lint + Tier-1 verification.

Single-file and non-destructive: sharpen a skill's description so Claude can
tell it apart from its neighbours. The lint **flags and explains in plain
language** ("shares 6 trigger words with seo-technical, so Claude can't tell
them apart") — it never prescribes or rewrites. The agent rewrites with its own
Edit tools; ``stage_improve`` then verifies the rewrite in memory (coverage
preserved, overlap reduced). Findings flow into the findings engine (02); undo
is the snapshot store (06).
"""
from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any

from skylls.inventory import build_inventory
from skylls.logger import get_logger
from skylls.simulator import simulate_token
from skylls.tokens import skill_vocabulary

_log = get_logger("improve")

MIN_SHARED = 5  # discriminative shared words at/above which two skills read as confusable

# A word in more than this fraction of the pool is the family's shared domain
# vocabulary ("seo", "campaign", "audit", "skill"), not evidence that Claude would
# confuse two skills. Counting it produced ~1350 findings on a 600-skill pool, of
# which the great majority were siblings that are *meant* to share language.
MAX_DOC_FREQ = 0.02

# Floor for the doc-frequency cutoff. Without it the *fraction* alone would demand a
# token appear in less than one skill on any pool under ~50 — silently disabling the
# lint on exactly the small pools a new user starts with.
MIN_DF_CUTOFF = 3


def skill_tokens(row: dict[str, Any]) -> set[str]:
    """A skill's activation vocabulary: trigger words + description tokens."""
    return skill_vocabulary(row.get("triggers") or [], row.get("description", ""))


def discriminative_tokens(
    toks_by_name: dict[str, set[str]], max_doc_freq: float = MAX_DOC_FREQ
) -> set[str]:
    """The tokens rare enough across the pool to carry activation signal.

    Frequency is what separates "both mention `seo`" (meaningless — a whole family
    does) from "both mention `crux` and `ga4`" (two skills genuinely competing for
    the same phrase).

    Keyed by skill *name*, never by row: a skill sitting at four paths must count
    once. Counting path-copies would let a duplicated skill inflate the frequency of
    its own vocabulary until that vocabulary looked generic — and the pools with the
    worst duplication are exactly the ones this lint is for."""
    n = len(toks_by_name)
    if not n:
        return set()
    cutoff = max(MIN_DF_CUTOFF, int(max_doc_freq * n))
    df: dict[str, int] = {}
    for t in toks_by_name.values():
        for tok in t:
            df[tok] = df.get(tok, 0) + 1
    return {tok for tok, c in df.items() if c <= cutoff}


def description_overlaps(
    rows: list[dict[str, Any]],
    min_shared: int = MIN_SHARED,
    max_doc_freq: float = MAX_DOC_FREQ,
) -> list[dict[str, Any]]:
    """Pairs of skills whose *discriminative* activation vocabularies overlap by
    >= *min_shared* words — Claude may not tell them apart. Descriptive only.

    Same-name pairs are skipped: they are already reported as `divergence` (differs
    across sources) or `conflict` (shadowed), and reporting them again as `overlap`
    is just noise. Pairs are deduplicated by name, so N path-copies of the same two
    skills yield one finding rather than N."""
    skills = [r for r in rows if r["kind"] == "skill"]
    toks = {r["id"]: skill_tokens(r) for r in skills}
    by_name: dict[str, set[str]] = {}
    for r in skills:
        by_name.setdefault(r["name"], toks[r["id"]])
    keep = discriminative_tokens(by_name, max_doc_freq)
    postings: dict[str, list[int]] = defaultdict(list)
    for index, skill in enumerate(skills):
        for token in toks[skill["id"]] & keep:
            postings[token].append(index)

    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for i in range(len(skills)):
        shared_counts = Counter(j for token in toks[skills[i]["id"]] & keep
                                for j in postings[token] if j > i)
        candidates = sorted(j for j, count in shared_counts.items() if count >= min_shared)
        if min_shared <= 0:
            candidates = range(i + 1, len(skills))
        for j in candidates:
            a, b = skills[i], skills[j]
            if a["name"] == b["name"]:
                continue  # divergence/conflict's job, not overlap's
            pair = (a["name"], b["name"]) if a["name"] < b["name"] else (b["name"], a["name"])
            if pair in seen:
                continue
            shared = toks[a["id"]] & toks[b["id"]] & keep
            if len(shared) >= min_shared:
                seen.add(pair)
                out.append({"a": a, "b": b, "shared": sorted(shared)})
    return out


def stage_improve(
    skill_name: str, new_description: str, rows: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    """Tier-1 (in-memory) verify a proposed rewrite: does the new description
    still activate on the skill's own trigger phrases, and does its worst
    overlap with a neighbour drop?"""
    rows = build_inventory() if rows is None else rows
    by_name = {r["name"]: r for r in rows if r["kind"] == "skill"}
    skill = by_name.get(skill_name)
    if skill is None:
        return {"error": f"no skill named {skill_name!r}"}

    phrases = sorted(set(skill.get("triggers") or []))
    node = {"id": skill_name, "label": skill_name, "type": "skill",
            "triggers": skill.get("triggers") or [], "description": new_description}
    graph = {"nodes": [node]}
    covered, dropped = [], []
    for phrase in phrases:
        (covered if simulate_token(phrase, graph) else dropped).append(phrase)

    def worst_overlap(tokens: set[str]) -> int:
        return max(
            (len(tokens & skill_tokens(r)) for r in rows
             if r["kind"] == "skill" and r["id"] != skill["id"]),
            default=0,
        )

    before = worst_overlap(skill_tokens(skill))
    after = worst_overlap(skill_vocabulary(skill.get("triggers") or [], new_description))

    _log.info("stage_improve", skill=skill_name, dropped=len(dropped),
              overlap_before=before, overlap_after=after)
    return {
        "coverage": {"covered": covered, "dropped": dropped},
        "overlap_before": before,
        "overlap_after": after,
        "overlap_reduced": after < before,
    }


if __name__ == "__main__":  # ponytail: self-check
    def _row(name, triggers, desc):
        return {"id": f"claude:global:skill:{name}", "kind": "skill", "name": name,
                "source": "claude", "scope": "global", "path": "", "triggers": triggers,
                "description": desc}

    # Shared *description* vocabulary is the confusable part; each keeps a
    # distinctive trigger. Rewriting the description can then drop the overlap
    # while the distinctive trigger keeps coverage.
    rows = [
        _row("crawler", ["crawlability"],
             "crawl index robots sitemap canonical redirect latency"),
        _row("auditor", ["scorecard"],
             "crawl index robots sitemap canonical review dashboard"),
    ]
    ov = description_overlaps(rows)
    assert len(ov) == 1 and len(ov[0]["shared"]) >= 5, ov

    res = stage_improve("auditor", "post-launch scorecard health summary metrics", rows)
    assert res["coverage"]["covered"] == ["scorecard"], res  # distinctive trigger kept
    assert res["overlap_after"] < res["overlap_before"], res  # shared desc words dropped
    print("improve.py self-check OK (overlap lint, coverage + overlap-reduction verify)")
