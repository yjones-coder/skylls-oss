# ADR-0001: Semantic-only parsing for CLAUDE.md/AGENTS.md with exact-name shadow mode

## Status

Accepted

## Context

When parsing CLAUDE.md and AGENTS.md files to detect relationships to skills, two approaches were considered:

1. **Exact-name-first with semantic fallback**. Scan the section text for literal skill names; if found, draw an edge immediately; only fall back to semantic similarity for unmatched sections.
2. **Semantic-only**. Embed every section and cosine-compare against all skill descriptions, regardless of whether the skill name appears literally in the text.

The primary driver for this decision is the open-source future of skylls. Once published, skylls will parse CLAUDE.md files written by users with wildly different styles, conventions, and vocabularies. Exact-name matching is brittle against this variation: a user who writes "always test-drive my code" instead of "use /tdd" would produce no match despite a clear relationship.

## Decision

Use **semantic-only** parsing as the live system.

Run **exact-name matching in shadow mode**. For every section-skill pair evaluated, log `exact_name_match: true/false` alongside the semantic score in the classification SQLite table. This shadow data is never surfaced in the UI but accumulates for analysis.

Shadow mode schema addition to the classification log:

```json
{
  "section": "## Agent skills",
  "skill": "tdd",
  "semantic_score": 0.81,
  "exact_name_match": true,
  "classification": "references",
  "reasoning": "..."
}
```

## Consequences

- The live system is robust to vocabulary variation across any user's CLAUDE.md style.
- The shadow mode accumulates empirical data to answer: does exact-name matching consistently agree with high-confidence semantic matches? What does semantic catch that exact-name misses?
- Over time the shadow data enables a principled decision on whether exact-name matching could replace or augment semantic matching in a future version. With evidence rather than assumption.
- Shadow mode has negligible performance cost: exact-name matching is a string `in` check, computed alongside the semantic score that is already being calculated.
- If semantic-only ever proves insufficient, the shadow data provides a ready training set for an exact-name system that has been improving since day one.
