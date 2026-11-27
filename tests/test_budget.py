"""Tests for skylls.budget — per-content-hash analysis cache with a session miss cap."""
import hashlib
from pathlib import Path

from skylls.budget import BudgetCache


def _cache(tmp_path: Path, session_cap: int = 3) -> BudgetCache:
    return BudgetCache(tmp_path / ".skylls_cache" / "budget", session_cap=session_cap)


def test_put_then_get_same_hash_returns_analysis(tmp_path):
    cache = _cache(tmp_path)
    cache.put("f1", "hash-a", "the analysis")

    assert cache.get("f1", "hash-a") == "the analysis"


def test_get_different_hash_is_a_miss(tmp_path):
    cache = _cache(tmp_path)
    cache.put("f1", "hash-a", "the analysis")

    assert cache.get("f1", "hash-b") is None


def test_content_hash_matches_plain_sha256_of_bytes(tmp_path):
    f = tmp_path / "skill.md"
    f.write_text("hello world")

    assert BudgetCache.content_hash(f) == hashlib.sha256(f.read_bytes()).hexdigest()


def test_zero_token_reconnect_when_all_cached(tmp_path):
    cache = _cache(tmp_path)
    cache.put("f1", "h1", "a1")
    cache.put("f2", "h2", "a2")

    assert cache.select_misses([("f1", "h1"), ("f2", "h2")]) == []


def test_selective_invalidation_only_changed_item_is_a_miss(tmp_path):
    cache = _cache(tmp_path)
    cache.put("f1", "h1", "a1")
    cache.put("f2", "h2", "a2")

    # f1's file changed, so its current hash no longer matches the cached one
    assert cache.select_misses([("f1", "h1-changed"), ("f2", "h2")]) == ["f1"]


def test_cap_enforcement_limits_misses_per_session(tmp_path):
    cache = _cache(tmp_path, session_cap=3)
    items = [(f"f{i}", "h") for i in range(5)]

    first = cache.select_misses(items)
    assert len(first) == 3

    second = cache.select_misses(items)
    assert second == []


def test_cache_persists_across_instances_fresh_session_cap_resets(tmp_path):
    root = tmp_path / ".skylls_cache" / "budget"
    cache1 = BudgetCache(root, session_cap=3)
    cache1.put("f1", "h1", "a1")

    items = [(f"n{i}", "h") for i in range(5)]
    dispensed = cache1.select_misses(items)
    assert len(dispensed) == 3
    for finding_id in dispensed:
        cache1.put(finding_id, "h", f"analysis-{finding_id}")

    cache2 = BudgetCache(root, session_cap=3)  # new process/session
    assert cache2.get("f1", "h1") == "a1"  # prior put still visible
    # the previously-dispensed misses are now cache hits and cost no budget
    assert cache2.select_misses([(dispensed[0], "h")]) == []
    # fresh cap: still able to dispense misses this session
    assert len(cache2.select_misses([(f"m{i}", "h") for i in range(3)])) == 3
