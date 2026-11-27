"""Tests for `stale` and `patched` — update-checking without touching the network.

Real git repos in tmp_path: the point of these lints is that they answer "am I out of
date" from the clone already on disk, so faking git would test nothing.
"""
import json
import subprocess
from pathlib import Path

import pytest

from skylls import findings, origin

SKILL = "---\nname: {n}\ndescription: d\n---\n\n{body}\n"


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True,
                   capture_output=True, text=True)


def _commit(repo, msg):
    git(repo, "add", "-A")
    git(repo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-m", msg)
    return subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"],
                          capture_output=True, text=True).stdout.strip()


class Fixture:
    """A ~/.claude/plugins lookalike: a marketplace git clone + an install manifest."""

    def __init__(self, root: Path, clone: Path):
        self.root = root
        self.clone = clone

    def manifest(self, sha, version="1.0.0"):
        (self.root / "installed_plugins.json").write_text(json.dumps({
            "version": 2,
            "plugins": {"myplugin@mkt": [
                {"scope": "user", "version": version, "gitCommitSha": sha,
                 "installPath": str(self.root / "cache" / "mkt" / "myplugin" / version)},
            ]},
        }))

    def advance_clone(self, body="v2"):
        """Upstream moves on; the install stays where it was."""
        (self.clone / "skills" / "widget" / "SKILL.md").write_text(
            SKILL.format(n="widget", body=body))
        return _commit(self.clone, body)


@pytest.fixture
def plugin(tmp_path):
    root = tmp_path / "plugins"
    clone = root / "marketplaces" / "mkt"
    (clone / "skills" / "widget").mkdir(parents=True)
    (clone / "skills" / "widget" / "SKILL.md").write_text(SKILL.format(n="widget", body="v1"))
    git(clone, "init", "-q")
    first = _commit(clone, "v1")

    f = Fixture(root, clone)
    f.manifest(first)
    return f


def _row(tmp_path, name, body):
    d = tmp_path / "skills" / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(SKILL.format(n=name, body=body))
    return {"id": f"claude:global:skill:{name}", "kind": "skill", "name": name,
            "source": "claude", "scope": "global", "path": str(d),
            "description": "d", "triggers": []}


# ── stale ─────────────────────────────────────────────────────────────────────

def test_a_plugin_at_the_clone_head_is_not_stale(plugin):
    assert findings._stale_findings(plugin.root) == []


def test_a_plugin_behind_its_clone_is_not_judged_without_git(plugin):
    # Marketplace clones are not skylls repos, so commits_behind is unanswerable
    # and stale findings stay quiet rather than guessing from a foreign git dir.
    plugin.advance_clone()
    assert findings._stale_findings(plugin.root) == []


def test_an_unknown_sha_says_nothing_rather_than_guessing(plugin):
    # Two real plugins pin a sha absent from their clone (rewritten upstream history).
    plugin.manifest("0" * 40)
    assert findings._stale_findings(plugin.root) == []


def test_no_plugin_root_means_no_stale_findings():
    assert findings._stale_findings(None) == []


# ── patched ───────────────────────────────────────────────────────────────────

def test_an_unmodified_copy_of_an_upstream_skill_is_not_patched(plugin, tmp_path):
    row = _row(tmp_path, "widget", "v1")          # identical to the clone's copy
    assert findings._patched_findings([row], plugin.root) == []


def test_a_modified_copy_of_an_upstream_skill_is_patched(plugin, tmp_path):
    row = _row(tmp_path, "widget", "v1 PLUS MY EDIT")

    fs = findings._patched_findings([row], plugin.root)
    assert len(fs) == 1
    assert fs[0]["category"] == "patched"
    assert fs[0]["members"] == [row["id"]]
    assert "widget" in fs[0]["data"]["upstream"][0]


def test_a_skill_with_no_upstream_counterpart_is_not_patched(plugin, tmp_path):
    row = _row(tmp_path, "home-grown", "mine")
    assert findings._patched_findings([row], plugin.root) == []


def test_the_plugins_own_skills_are_not_reported_as_patched(plugin):
    row = {"id": "plugin:global:skill:widget", "kind": "skill", "name": "widget",
           "source": "plugin", "scope": "global",
           "path": str(plugin.root / "cache" / "mkt" / "myplugin" / "1.0.0" / "widget"),
           "description": "d", "triggers": []}
    assert findings._patched_findings([row], plugin.root) == []


def test_no_plugin_root_means_no_patched_findings(tmp_path):
    assert findings._patched_findings([_row(tmp_path, "widget", "x")], None) == []


# ── wiring ────────────────────────────────────────────────────────────────────

def test_both_flow_into_the_findings_engine(plugin, tmp_path, monkeypatch):
    monkeypatch.setattr(findings, "CACHE_DIR", tmp_path / ".skylls_cache")
    plugin.advance_clone()
    row = _row(tmp_path, "widget", "v1 PLUS MY EDIT")

    fs = findings.build_findings([row], roots=[], plugin_root=plugin.root)
    cats = {f["category"] for f in fs}
    assert "patched" in cats
    assert "stale" not in cats
    assert all(f["severity"] == "warn" for f in fs if f["category"] == "patched")


def test_a_synthetic_inventory_does_not_scan_the_real_plugin_dir(tmp_path, monkeypatch):
    # Same trap as `unreachable`: these lints touch disk, so they must only touch the
    # plugin root they were *given*, never the caller's real ~/.claude/plugins.
    monkeypatch.setattr(findings, "CACHE_DIR", tmp_path / ".skylls_cache")
    monkeypatch.setattr(origin, "PLUGIN_ROOT", Path("/nonexistent-must-not-be-read"))
    fs = findings.build_findings([_row(tmp_path, "widget", "x")])  # no plugin_root
    assert not [f for f in fs if f["category"] in ("stale", "patched")]
