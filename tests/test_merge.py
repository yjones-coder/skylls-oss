"""Tests for skylls.merge — impact analysis + Tier-1 staging + undo."""
from pathlib import Path

import pytest

from skylls import merge
from skylls.snapshot import SnapshotStore


def _skill(root: Path, name: str, body: str, triggers=None):
    d = root / name
    d.mkdir(parents=True, exist_ok=True)
    trig = "".join(f"  - {t}\n" for t in (triggers or []))
    tblock = f"triggers:\n{trig}" if triggers else ""
    (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: d\n{tblock}---\n{body}\n")
    return {"id": f"claude:global:skill:{name}", "kind": "skill", "name": name,
            "source": "claude", "scope": "global", "path": str(d),
            "triggers": triggers or [], "description": ""}


@pytest.fixture(autouse=True)
def _no_real_configs(monkeypatch):
    # Keep merge_impact hermetic by default: no scanning of the real ~/.claude configs.
    monkeypatch.setattr(merge, "scan_config_files", lambda: [])


def test_merge_impact_finds_orchestrators(tmp_path):
    orch = _skill(tmp_path, "orch", 'dispatch subagent_type: "old" now')
    old = _skill(tmp_path, "old", "body", ["alpha"])
    imp = merge.merge_impact("old", [orch, old])
    assert imp["orchestrators"] == ["claude:global:skill:orch"]


def test_merge_impact_config_mention_whole_token(tmp_path, monkeypatch):
    cfg = tmp_path / "CLAUDE.md"
    cfg.write_text("We use old for X. Beware of golden retrievers.")  # 'golden' must NOT match
    from types import SimpleNamespace
    monkeypatch.setattr(merge, "scan_config_files", lambda: [SimpleNamespace(path=cfg)])
    imp = merge.merge_impact("old", [_skill(tmp_path, "old", "b")])
    assert imp["config_mentions"] == [str(cfg)]

    imp2 = merge.merge_impact("gold", [_skill(tmp_path, "gold", "b")])
    assert imp2["config_mentions"] == []  # 'gold' not matched inside 'golden'


def test_stage_merge_coverage_blast_deletions(tmp_path):
    orch = _skill(tmp_path, "orch", 'subagent_type: old')
    old = _skill(tmp_path, "old", "b", ["alpha", "beta"])
    keep = _skill(tmp_path, "keep", "b", ["gamma"])
    review = merge.stage_merge(["old"], "keep", "merged alpha gamma", ["alpha", "gamma"],
                               [orch, old, keep])
    assert review["surviving_name"] == "keep"
    assert "alpha" in review["coverage"]["covered"]      # merged still catches old's phrase
    assert "beta" in review["coverage"]["dropped"]       # dropped trigger surfaced honestly
    assert review["blast_radius"]["orchestrators"] == ["claude:global:skill:orch"]
    assert review["deletions"] == [old["path"]]


def test_stage_merge_flags_new_conflict(tmp_path):
    a = _skill(tmp_path / "c", "keep", "b", ["x"])
    b = _skill(tmp_path / "h", "keep", "b", ["y"])  # a second skill also named 'keep'
    b["id"] = "hermes:global:skill:keep"  # real inventory gives collisions distinct ids
    old = _skill(tmp_path, "old", "b", ["z"])
    review = merge.stage_merge(["old"], "keep", "d", ["x"], [a, b, old])
    assert len(review["new_conflicts"]) >= 1  # surviving name shadows another 'keep'


def test_merge_undo_restores_all_files_in_one_transaction(tmp_path):
    """AC5: undo returns every affected file (including a deleted one) to pre-op bytes."""
    surviving = tmp_path / "keep.md"
    absorbed = tmp_path / "old.md"
    surviving.write_text("keep original")
    absorbed.write_text("old original")

    store = SnapshotStore(tmp_path / "snapshots")
    txn = store.snapshot_many([surviving, absorbed], "merge")

    # simulate the agent's own edits: rewrite surviving, delete absorbed
    surviving.write_text("keep MERGED")
    absorbed.unlink()

    store.restore_transaction(txn)
    assert surviving.read_text() == "keep original"
    assert absorbed.read_text() == "old original"  # deleted file brought back


def test_merge_impact_skips_skill_with_bad_yaml_date(tmp_path):
    orch = _skill(tmp_path, "orch", 'dispatch subagent_type: "old" now')
    old = _skill(tmp_path, "old", "body", ["alpha"])
    dated_dir = tmp_path / "dated"
    dated_dir.mkdir(parents=True, exist_ok=True)
    (dated_dir / "SKILL.md").write_text("---\nname: dated\nwhen: 2001-13-45\n---\nbody\n")
    dated_row = {
        "id": "claude:global:skill:dated",
        "kind": "skill",
        "name": "dated",
        "source": "claude",
        "scope": "global",
        "path": str(dated_dir),
        "triggers": [],
        "description": "",
    }
    imp = merge.merge_impact("old", [orch, old, dated_row])
    assert imp["orchestrators"] == ["claude:global:skill:orch"]
