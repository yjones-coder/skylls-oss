"""Tests for the `unreachable` finding — SKILL.md the scan can't reach.

The failure this exists for: 111 skills sat under ~/.hermes/skills/skills/, one level
below the scan depth. skylls indexed none of them and said nothing.
"""
from pathlib import Path

import pytest

from skylls import findings
from skylls.inventory import Root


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


def _roots(skills):
    return [Root(path=skills, source="hermes", scope="global")]


def _rows_for(*dirs):
    return [{"id": f"hermes:global:skill:{d.name}", "kind": "skill", "name": d.name,
             "source": "hermes", "scope": "global", "path": str(d),
             "triggers": [], "description": "d"} for d in dirs]


def test_a_skill_nested_below_scan_depth_is_reported(_root):
    indexed = _skill(_root, "category/live", "live")
    _skill(_root, "skills/category/marooned", "marooned")

    fs = findings._unreachable_findings(_rows_for(indexed), _roots(_root))
    assert len(fs) == 1
    assert fs[0]["data"]["count"] == 1
    assert fs[0]["category"] == "unreachable"
    assert "skills/" in fs[0]["title"]


def test_many_stranded_skills_are_one_finding_not_many(_root):
    indexed = _skill(_root, "category/live", "live")
    for i in range(20):
        _skill(_root, f"skills/category/marooned{i}", f"marooned{i}")

    fs = findings._unreachable_findings(_rows_for(indexed), _roots(_root))
    assert len(fs) == 1              # one subtree, one problem to fix
    assert fs[0]["data"]["count"] == 20


def test_a_correctly_nested_skill_is_not_reported(_root):
    # <root>/<category>/<skill> is the supported layout and IS indexed — the lint
    # must not fire on it, or it flags the entire pool.
    indexed = _skill(_root, "software-development/repo-analysis", "repo-analysis")
    assert findings._unreachable_findings(_rows_for(indexed), _roots(_root)) == []


def test_a_top_level_skill_is_not_reported(_root):
    indexed = _skill(_root, "dogfood", "dogfood")
    assert findings._unreachable_findings(_rows_for(indexed), _roots(_root)) == []


def test_archived_skills_are_not_reported_as_unreachable(_root):
    # `.archive/` is retired on purpose. Reporting it as "never loaded" is true but
    # useless — the user retired it deliberately.
    indexed = _skill(_root, "category/live", "live")
    _skill(_root, ".archive/old-skill", "old-skill")
    assert findings._unreachable_findings(_rows_for(indexed), _roots(_root)) == []


def test_a_skill_copy_nested_inside_a_skill_dir_is_reported(_root):
    # The scanner does not recurse into a directory that already has a SKILL.md, so a
    # copy hiding inside one is invisible too. (repo-x/repo-x/SKILL.md, seen for real.)
    indexed = _skill(_root, "repo-analysis", "repo-analysis")
    _skill(_root, "repo-analysis/repo-analysis", "repo-analysis")

    fs = findings._unreachable_findings(_rows_for(indexed), _roots(_root))
    assert len(fs) == 1
    assert fs[0]["data"]["count"] == 1


def test_unreachable_flows_into_the_findings_engine(_root, monkeypatch, tmp_path):
    monkeypatch.setattr(findings, "CACHE_DIR", tmp_path / ".skylls_cache")
    indexed = _skill(_root, "category/live", "live")
    _skill(_root, "skills/category/marooned", "marooned")

    fs = findings.build_findings(_rows_for(indexed), roots=_roots(_root))
    unreachable = [f for f in fs if f["category"] == "unreachable"]
    assert len(unreachable) == 1
    assert unreachable[0]["severity"] == "error"   # a skill that cannot fire
    assert unreachable[0]["seed_prompt"]


def test_synthetic_rows_do_not_scan_the_real_filesystem(_root, monkeypatch, tmp_path):
    # Every other lint is a pure function of `rows`. This one has to touch disk, so it
    # must only touch the roots it was *given*. Without this, calling build_findings()
    # with a synthetic inventory scanned the caller's actual home directory.
    monkeypatch.setattr(findings, "CACHE_DIR", tmp_path / ".skylls_cache")
    monkeypatch.setattr(findings, "default_roots", lambda: (_ for _ in ()).throw(
        AssertionError("default_roots() must not be consulted for a synthetic inventory")
    ))
    indexed = _skill(_root, "category/live", "live")
    _skill(_root, "skills/category/marooned", "marooned")

    fs = findings.build_findings(_rows_for(indexed))  # no roots passed
    assert [f for f in fs if f["category"] == "unreachable"] == []


def test_a_plugins_nested_skills_are_not_reported(_root):
    # A plugin nests skills at <plugin>/skills/<name>/SKILL.md and the orchestrator
    # loads them from .claude-plugin/plugin.json, not by walking. They sit below the
    # scan depth but they are not stranded. (skylls's own plugin tripped this.)
    indexed = _skill(_root, "category/live", "live")
    plugin = _root / "my-plugin"
    (plugin / ".claude-plugin").mkdir(parents=True)
    (plugin / ".claude-plugin" / "plugin.json").write_text('{"name": "my-plugin"}')
    _skill(_root, "my-plugin/skills/my-plugin", "my-plugin")

    assert findings._unreachable_findings(_rows_for(indexed), _roots(_root)) == []


def test_a_category_dir_that_is_also_a_skill_swallows_its_children(_root):
    # agent-initiative/ has its own SKILL.md AND child skill dirs. The scanner sees the
    # SKILL.md, registers the dir as a skill, and never recurses — so the children are
    # invisible. Subtle, and real.
    parent = _skill(_root, "agent-initiative", "agent-initiative")
    _skill(_root, "agent-initiative/grill-me", "grill-me")

    fs = findings._unreachable_findings(_rows_for(parent), _roots(_root))
    assert len(fs) == 1
    assert fs[0]["data"]["count"] == 1
    assert "grill-me" in fs[0]["data"]["paths"][0]
