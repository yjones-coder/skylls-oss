"""Tests for the `untracked` finding — a skill root with no version control.

The failure this exists for: ~/.hermes/skills/wiki-ingest/SKILL.md was silently
corrupted by an automated edit and sat broken for an unknown length of time. It was
caught only because an upstream copy happened to exist to diff against. 433 of 547
skills have no upstream at all — in a pool with no history, that corruption is
undetectable and unrecoverable.
"""
import subprocess
from pathlib import Path

import pytest

from skylls import findings
from skylls.inventory import Root, default_roots


def _skill(root: Path, rel: str, name: str) -> Path:
    d = root / rel
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: d\n---\n")
    return d


@pytest.fixture
def _root(tmp_path):
    skills = tmp_path / ".hermes" / "skills"
    skills.mkdir(parents=True)
    return skills


def _roots(*paths):
    return [Root(path=p, source="hermes", scope="global") for p in paths]


def _rows_for(*dirs):
    return [{"id": f"hermes:global:skill:{d.name}", "kind": "skill", "name": d.name,
             "source": "hermes", "scope": "global", "path": str(d),
             "triggers": [], "description": "d"} for d in dirs]


def test_an_untracked_root_is_reported_once(_root):
    a = _skill(_root, "category/alpha", "alpha")
    b = _skill(_root, "category/beta", "beta")

    fs = findings._untracked_findings(_rows_for(a, b), _roots(_root))

    assert len(fs) == 1
    assert fs[0]["category"] == "untracked"
    assert fs[0]["data"]["root"] == str(_root)
    assert fs[0]["data"]["skill_count"] == 2
    assert "skylls track" in fs[0]["data"]["fix"]


def test_a_root_inside_a_git_work_tree_is_not_reported(_root):
    a = _skill(_root, "category/alpha", "alpha")
    subprocess.run(["git", "init", "-q", str(_root)], check=True)

    assert findings._untracked_findings(_rows_for(a), _roots(_root)) == []


def test_a_root_below_a_git_work_tree_is_not_reported(_root, tmp_path):
    # The repo need not be *at* the root — a skills dir inside an already-tracked
    # dotfiles repo has a history like any other.
    a = _skill(_root, "category/alpha", "alpha")
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)

    assert findings._untracked_findings(_rows_for(a), _roots(_root)) == []


def test_a_root_that_does_not_exist_is_not_reported(tmp_path):
    missing = tmp_path / "nope"
    assert findings._untracked_findings([], _roots(missing)) == []


def test_an_empty_root_is_not_reported(_root):
    # Nothing in it, nothing to lose. Nagging about it is noise.
    assert findings._untracked_findings([], _roots(_root)) == []


def test_no_git_on_path_says_nothing_rather_than_guessing(_root, monkeypatch):
    # Without git we cannot tell whether the root is tracked, AND the user could not
    # act on the finding if we raised it. Both fixes we would offer are `git`.
    a = _skill(_root, "category/alpha", "alpha")
    monkeypatch.setattr(findings.origin, "git_available", lambda: False)

    assert findings._untracked_findings(_rows_for(a), _roots(_root)) == []


def test_untracked_flows_into_the_findings_engine(_root, monkeypatch, tmp_path):
    monkeypatch.setattr(findings, "CACHE_DIR", tmp_path / ".skylls_cache")
    a = _skill(_root, "category/alpha", "alpha")

    fs = findings.build_findings(_rows_for(a), roots=_roots(_root))

    untracked = [f for f in fs if f["category"] == "untracked"]
    assert len(untracked) == 1
    assert untracked[0]["severity"] == "warn"  # not broken now, but nothing is recoverable
    assert untracked[0]["seed_prompt"]


def test_no_scan_root_is_ever_a_plugin_cache_or_marketplace_clone(tmp_path):
    # Upstream's, not the user's: plugin caches are replaced wholesale on update and
    # marketplace clones are someone else's repo. Tracking either means fighting
    # `claude plugin update` forever. They are excluded by construction today — this
    # guards the *construction*, so a future root gaining a plugin path fails here.
    for r in default_roots(project_root=tmp_path):
        assert "plugins" not in r.path.parts, r.path


def test_synthetic_rows_do_not_scan_the_real_filesystem(_root, monkeypatch, tmp_path):
    # The same bug has now been introduced twice (`unreachable`, then `stale`/`patched`):
    # a filesystem lint that reaches for default_roots() scans the *caller's* home
    # directory from inside the test suite. Roots come in explicitly or not at all.
    monkeypatch.setattr(findings, "CACHE_DIR", tmp_path / ".skylls_cache")
    monkeypatch.setattr(findings, "default_roots", lambda: (_ for _ in ()).throw(
        AssertionError("default_roots() must not be consulted for a synthetic inventory")
    ))
    a = _skill(_root, "category/alpha", "alpha")

    fs = findings.build_findings(_rows_for(a))  # no roots passed

    assert [f for f in fs if f["category"] == "untracked"] == []
