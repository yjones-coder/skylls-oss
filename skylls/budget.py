"""Per-content-hash analysis cache with a hard per-session miss cap.

skylls makes zero LLM calls itself — a connected agent (Claude Code) brings
the intelligence over MCP. Asking the agent to analyse findings costs
tokens, so re-connecting with nothing changed must cost 0 tokens: this
module is the cache + cap that makes that possible.

Key: ``(finding_id, content_hash)`` where ``content_hash`` is the plain
SHA256 hex digest of the referenced file's raw bytes — the exact same value
:mod:`skylls.snapshot` uses as its ``skill_hash``. Value: the agent's stored
analysis (an opaque string this module never generates, only stores).

A hit (entry exists for the finding's *current* hash) costs no budget. A
miss (new finding, or file changed so the hash changed) counts against a
hard per-session cap on how many misses may be dispensed; beyond the cap,
misses are withheld even though uncached.

No LLM calls, no MCP wiring — stdlib hashlib/json/pathlib only.
"""
from __future__ import annotations

from skylls import safefs
from skylls.statedir import read_text as read_state_text, write_text as write_state_text

import hashlib
import json
from pathlib import Path

from skylls.logger import get_logger

_log = get_logger("budget")


class BudgetCache:
    """Persistent (finding_id, content_hash) -> analysis cache with a per-session miss cap."""

    def __init__(self, root: Path, session_cap: int = 3) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.session_cap = session_cap
        self._session_spent = 0
        self._store_path = self.root / "cache.json"
        self._store: dict[str, dict[str, str]] = self._load()

    def _load(self) -> dict[str, dict[str, str]]:
        if self._store_path.exists():
            return json.loads(read_state_text(self._store_path))
        return {}

    def _save(self) -> None:
        write_state_text(self._store_path, json.dumps(self._store, indent=2))

    @staticmethod
    def content_hash(path: Path) -> str:
        """SHA256 hex digest of *path*'s raw bytes — same key as snapshot.py's skill_hash."""
        return hashlib.sha256(safefs.read_bytes(path)).hexdigest()

    def get(self, finding_id: str, content_hash: str) -> str | None:
        """Return the cached analysis for (finding_id, content_hash), or None on a miss."""
        entry = self._store.get(finding_id)
        if entry is not None and entry["hash"] == content_hash:
            _log.debug("cache hit", finding_id=finding_id)
            return entry["analysis"]
        _log.debug("cache miss", finding_id=finding_id)
        return None

    def put(self, finding_id: str, content_hash: str, analysis: str) -> None:
        """Store *analysis* for (finding_id, content_hash), keyed on the current hash."""
        self._store[finding_id] = {"hash": content_hash, "analysis": analysis}
        self._save()
        _log.info("analysis stored", finding_id=finding_id, analysis_len=len(analysis))

    def select_misses(self, items: list[tuple[str, str]]) -> list[str]:
        """Return finding_ids from *items* that are cache misses, capped by session budget.

        *items* is [(finding_id, current_content_hash), ...], already sorted by
        the caller (e.g. top-N by severity). Hits consume no budget; only
        misses count against ``session_cap``.
        """
        misses: list[str] = []
        for finding_id, content_hash in items:
            if self._session_spent >= self.session_cap:
                break
            if self.get(finding_id, content_hash) is None:
                misses.append(finding_id)
                self._session_spent += 1
        _log.info("misses selected", count=len(misses), session_spent=self._session_spent)
        return misses


if __name__ == "__main__":  # ponytail: self-check
    import shutil
    import tempfile

    tmp = Path(tempfile.mkdtemp(prefix="skylls_budget_selfcheck_"))
    try:
        f = tmp / "skill.md"
        safefs.write_text(f, "v1")

        cache = BudgetCache(tmp / "cache", session_cap=3)

        h1 = BudgetCache.content_hash(f)
        assert h1 == hashlib.sha256(safefs.read_bytes(f)).hexdigest()

        assert cache.get("f1", h1) is None  # miss: nothing put yet
        cache.put("f1", h1, "analysis for f1")
        assert cache.get("f1", h1) == "analysis for f1"  # hit

        safefs.write_text(f, "v2")
        h2 = BudgetCache.content_hash(f)
        assert cache.get("f1", h2) is None  # miss: content changed

        # 0-token re-connect: everything already cached at current hash
        cache.put("f2", "h2", "a2")
        assert cache.select_misses([("f1", h1), ("f2", "h2")]) == []

        # selective invalidation: only the changed one is a miss
        assert cache.select_misses([("f1", h2), ("f2", "h2")]) == ["f1"]
        cache.put("f1", h2, "analysis for f1 v2")

        # cap enforcement: 5 uncached items, session_cap=3
        cache2 = BudgetCache(tmp / "cache", session_cap=3)
        items = [(f"n{i}", "nohash") for i in range(5)]
        first = cache2.select_misses(items)
        assert len(first) == 3
        second = cache2.select_misses(items)
        assert second == []
        for finding_id in first:  # caller would now send these to the agent
            cache2.put(finding_id, "nohash", f"analysis for {finding_id}")

        # persistence: fresh instance still sees prior puts; cap resets
        cache3 = BudgetCache(tmp / "cache", session_cap=3)
        assert cache3.get("f1", h2) == "analysis for f1 v2"
        assert cache3.select_misses([(first[0], "nohash")]) == []  # first[0] was cached by cache2

        print("budget self-check OK")
        print(f"  entries stored: {len(cache3._store)}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
