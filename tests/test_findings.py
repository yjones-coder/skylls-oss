"""Tests for skylls.findings — deterministic lint + persisted state."""
from pathlib import Path

import pytest

from skylls import findings


def _skill_row(id, name, source, path):
    return {"id": id, "kind": "skill", "name": name, "source": source,
            "scope": "global", "path": str(path)}


def _mk(path: Path, body: str) -> Path:
    d = path
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(body)
    return d


@pytest.fixture(autouse=True)
def _hermetic_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(findings, "CACHE_DIR", tmp_path / ".skylls_cache")


def _two_source_rows(tmp_path, a_body, b_body):
    a = _mk(tmp_path / "claude" / "x", a_body)
    b = _mk(tmp_path / "hermes" / "x", b_body)
    return [
        _skill_row("claude:global:skill:x", "x", "claude", a),
        _skill_row("hermes:global:skill:x", "x", "hermes", b),
    ]


def test_divergence_one_finding_stable_id(tmp_path):
    rows = _two_source_rows(tmp_path, "alpha one", "alpha TWO")
    fs = findings.build_findings(rows)
    div = [f for f in fs if f["category"] == "divergence"]
    assert len(div) == 1
    assert div[0]["id"] == "divergence:skill:x"
    assert div[0]["state"] == "open"
    assert len(div[0]["data"]["variants"]) == 2


def test_identical_bytes_no_divergence(tmp_path):
    rows = _two_source_rows(tmp_path, "same", "same")
    assert not [f for f in findings.build_findings(rows) if f["category"] == "divergence"]


def test_dismissal_survives_rescan_with_reason(tmp_path):
    rows = _two_source_rows(tmp_path, "alpha one", "alpha TWO")
    findings.build_findings(rows)  # first build establishes baseline
    findings.set_finding_state("divergence:skill:x", "dismissed", reason="intentional fork")
    again = findings.build_findings(rows)
    d = next(f for f in again if f["id"] == "divergence:skill:x")
    assert d["state"] == "dismissed"
    assert d["reason"] == "intentional fork"


def test_conflict_finding_for_shadowed_name(tmp_path):
    a = _mk(tmp_path / "flat", "one")
    b = _mk(tmp_path / "nested" / "x", "two")
    rows = [
        _skill_row("claude:global:skill:flat", "dup", "claude", a),
        _skill_row("claude:global:skill:nested/x", "dup", "claude", b),
    ]
    conf = [f for f in findings.build_findings(rows) if f["category"] == "conflict"]
    assert len(conf) == 1
    assert conf[0]["id"] == "conflict:claude:skill:dup"
    assert len(conf[0]["data"]["paths"]) == 2


def test_new_finding_when_id_absent_from_baseline(tmp_path):
    # Pre-seed a baseline that excludes the row → it reads as "new".
    findings._save_state({"baseline_ids": ["some:other:id"]})
    row = _skill_row("claude:global:skill:fresh", "fresh", "claude", _mk(tmp_path / "f", "b"))
    new = [f for f in findings.build_findings([row]) if f["category"] == "new"]
    assert len(new) == 1
    assert new[0]["id"] == "new:claude:global:skill:fresh"


def test_first_run_captures_baseline_so_nothing_is_new(tmp_path):
    row = _skill_row("claude:global:skill:fresh", "fresh", "claude", _mk(tmp_path / "f", "b"))
    fs = findings.build_findings([row])
    assert not [f for f in fs if f["category"] == "new"]


def test_seed_prompt_contains_finding_id(tmp_path):
    rows = _two_source_rows(tmp_path, "alpha one", "alpha TWO")
    f = findings.build_findings(rows)[0]
    assert f["id"] in f["seed_prompt"]
