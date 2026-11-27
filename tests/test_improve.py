"""Tests for skylls.improve — description quality lint + Tier-1 verification."""
from pathlib import Path

import pytest

from skylls import findings, improve


def _row(name, triggers, desc, path="/x"):
    return {"id": f"claude:global:skill:{name}", "kind": "skill", "name": name,
            "source": "claude", "scope": "global", "path": path,
            "triggers": triggers, "description": desc}


def _confusable_pair():
    return [
        _row("crawler", ["crawlability"], "crawl index robots sitemap canonical redirect"),
        _row("auditor", ["scorecard"], "crawl index robots sitemap canonical review"),
    ]


def test_lint_flags_overlap_and_names_the_other_skill():
    ov = improve.description_overlaps(_confusable_pair())
    assert len(ov) == 1
    assert {ov[0]["a"]["name"], ov[0]["b"]["name"]} == {"crawler", "auditor"}
    assert len(ov[0]["shared"]) >= 5


def test_lint_is_descriptive_only_no_mutation():
    rows = _confusable_pair()
    before = [dict(r) for r in rows]
    improve.description_overlaps(rows)
    assert rows == before  # the lint never rewrites/mutates anything


def test_overlap_flows_into_findings_engine(tmp_path, monkeypatch):
    monkeypatch.setattr(findings, "CACHE_DIR", tmp_path / ".skylls_cache")
    fs = findings.build_findings(_confusable_pair())
    overlap = [f for f in fs if f["category"] == "overlap"]
    assert len(overlap) == 1
    assert overlap[0]["severity"] == "warn"
    assert "auditor" in overlap[0]["detail"] or "crawler" in overlap[0]["detail"]
    assert overlap[0]["id"] == "overlap:auditor|crawler"  # names sorted, stable


def test_staging_confirms_coverage_kept_and_overlap_dropped():
    rows = _confusable_pair()
    res = improve.stage_improve("auditor", "post-launch scorecard health summary metrics", rows)
    assert res["coverage"]["covered"] == ["scorecard"]  # distinctive trigger preserved
    assert res["coverage"]["dropped"] == []
    assert res["overlap_after"] < res["overlap_before"]
    assert res["overlap_reduced"] is True


def test_staging_unknown_skill_errors():
    assert "error" in improve.stage_improve("nope", "x", _confusable_pair())


def test_family_domain_vocabulary_is_not_evidence_of_confusion():
    # Siblings in a family share domain words by design. Counting them made ~1350
    # findings on a 600-skill pool, the great majority of them siblings.
    # Every skill here says "ads campaign platform audit spend", and nothing else.
    rows = [
        _row(f"ads-{p}", [p], f"ads campaign platform audit spend for {p}")
        for p in ("google", "meta", "tiktok", "linkedin", "apple", "amazon", "microsoft")
    ]
    assert improve.description_overlaps(rows) == []


def test_rare_shared_words_still_flag_a_genuine_pair():
    # Same family, but these two additionally share rare, specific vocabulary —
    # that is real competition for the same phrase, and must survive the filter.
    rows = [
        _row(f"ads-{p}", [p], f"ads campaign platform audit spend for {p}")
        for p in ("google", "meta", "tiktok", "linkedin", "apple", "amazon", "microsoft")
    ]
    rows += [
        _row("seo-google", ["crux"], "crux ga4 console lighthouse inp lcp field data"),
        _row("blog-google", ["crux"], "crux ga4 console lighthouse inp lcp organic"),
    ]
    ov = improve.description_overlaps(rows)
    assert [{o["a"]["name"], o["b"]["name"]} for o in ov] == [{"seo-google", "blog-google"}]


def test_same_name_pairs_are_left_to_divergence_and_conflict():
    # Same name across sources is a divergence/conflict finding. Reporting it again
    # as an overlap is duplicate noise.
    a = _row("crawler", ["crawlability"], "crawl index robots sitemap canonical redirect")
    b = dict(a, id="hermes:global:skill:crawler", source="hermes")
    assert improve.description_overlaps([a, b]) == []


def test_pairs_are_deduplicated_by_name_across_path_copies():
    # The same two skills existing at several paths must yield one finding, not one
    # per copy-pair.
    crawler, auditor = _confusable_pair()
    rows = []
    for i in (1, 2):  # same two skills, each present at two paths
        rows.append(dict(crawler, id=f"claude:global:skill:crawler@{i}", path=f"/p{i}"))
        rows.append(dict(auditor, id=f"claude:global:skill:auditor@{i}", path=f"/p{i}"))
    ov = improve.description_overlaps(rows)
    assert len(ov) == 1  # 4 copy-pairs collapse to one crawler~auditor finding
    assert {ov[0]["a"]["name"], ov[0]["b"]["name"]} == {"crawler", "auditor"}


def test_indexed_overlap_matches_pairwise_results_and_copy_order():
    import random
    from skylls.improve import discriminative_tokens, skill_tokens
    randomizer = random.Random(9)
    vocabulary = [f'word{i}' for i in range(40)]
    rows = []
    for index in range(60):
        rows.append({'id': f'copy-{index}', 'kind': 'skill', 'name': f'name-{index % 17}',
                     'description': ' '.join(randomizer.sample(vocabulary, 8)),
                     'triggers': randomizer.sample(vocabulary, 3),
                     'tags': ['automatt' if index % 2 else 'mattpocock']})
    for minimum in (0, 1, 3, 5):
        for frequency in (0.02, 0.25, 1.0):
            tokens = {row['id']: skill_tokens(row) for row in rows}
            by_name = {}
            for row in rows:
                by_name.setdefault(row['name'], tokens[row['id']])
            keep = discriminative_tokens(by_name, frequency)
            expected, seen = [], set()
            for i, left in enumerate(rows):
                for right in rows[i + 1:]:
                    pair = tuple(sorted((left['name'], right['name'])))
                    if left['name'] == right['name'] or pair in seen:
                        continue
                    shared = tokens[left['id']] & tokens[right['id']] & keep
                    if len(shared) >= minimum:
                        seen.add(pair)
                        expected.append({'a': left, 'b': right, 'shared': sorted(shared)})
            assert improve.description_overlaps(rows, minimum, frequency) == expected
