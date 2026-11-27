"""TDD tests for skylls.scanner — file discovery only, no parsing."""
import os
from pathlib import Path

import pytest

from skylls.scanner import FileDescriptor, FileType, scan


# ---------------------------------------------------------------------------
# Test 1 — tracer bullet: scan an empty directory returns no descriptors
# ---------------------------------------------------------------------------

def test_scan_empty_directory_returns_nothing(tmp_path):
    result = scan([str(tmp_path)])
    assert result == []


# ---------------------------------------------------------------------------
# Test 2 — skill directory (contains SKILL.md) is discovered as skill type
# ---------------------------------------------------------------------------

def test_skill_directory_discovered(tmp_path):
    skill_dir = tmp_path / "my-skill"
    skill_dir.mkdir()
    (skill_dir / "SKILL.md").write_text("---\nname: my-skill\n---\n")

    result = scan([str(tmp_path)])
    assert len(result) == 1
    fd = result[0]
    assert fd.file_type == FileType.SKILL
    assert fd.path == skill_dir
    assert fd.name == "my-skill"


# ---------------------------------------------------------------------------
# Test 3 — agent .md files in agents/ path discovered as agent type
# ---------------------------------------------------------------------------

def test_agent_file_discovered(tmp_path):
    agents_dir = tmp_path / "agents"
    agents_dir.mkdir()
    (agents_dir / "my-agent.md").write_text("---\nname: my-agent\n---\n")

    result = scan([str(agents_dir)])
    assert len(result) == 1
    fd = result[0]
    assert fd.file_type == FileType.AGENT
    assert fd.name == "my-agent"


# ---------------------------------------------------------------------------
# Test 3b — Hermes nests agents per-skill: <skill>/agents/*.md
# ---------------------------------------------------------------------------

def test_hermes_nested_agents_discovered(tmp_path):
    skill_dir = tmp_path / "ads-google"
    (skill_dir / "agents").mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text("---\nname: ads-google\n---\n")
    (skill_dir / "agents" / "audit-google.md").write_text("---\nname: audit-google\n---\n")

    result = scan([str(tmp_path)])
    skills = [r for r in result if r.file_type == FileType.SKILL]
    agents = [r for r in result if r.file_type == FileType.AGENT]

    assert len(skills) == 1
    assert len(agents) == 1
    assert agents[0].name == "audit-google"
    assert agents[0].parent_skill == "ads-google"


# ---------------------------------------------------------------------------
# Test 4 — multiple skills in the same scan path are all discovered
# ---------------------------------------------------------------------------

def test_multiple_skills_all_discovered(tmp_path):
    for name in ["skill-alpha", "skill-beta", "skill-gamma"]:
        d = tmp_path / name
        d.mkdir()
        (d / "SKILL.md").write_text(f"---\nname: {name}\n---\n")

    result = scan([str(tmp_path)])
    names = {fd.name for fd in result}
    assert names == {"skill-alpha", "skill-beta", "skill-gamma"}


# ---------------------------------------------------------------------------
# Test 5 — non-skill directories (no SKILL.md) are skipped
# ---------------------------------------------------------------------------

def test_directory_without_skill_md_is_skipped(tmp_path):
    other = tmp_path / "not-a-skill"
    other.mkdir()
    (other / "README.md").write_text("just a readme")

    result = scan([str(tmp_path)])
    assert result == []


# ---------------------------------------------------------------------------
# Test 6 — symlinked directories are skipped
# ---------------------------------------------------------------------------

def test_symlinked_skill_directory_is_skipped(tmp_path):
    real_skill = tmp_path / "real-skill"
    real_skill.mkdir()
    (real_skill / "SKILL.md").write_text("---\nname: real-skill\n---\n")

    link = tmp_path / "link-skill"
    link.symlink_to(real_skill)

    result = scan([str(tmp_path)])
    # Only the real directory, not the symlink
    assert len(result) == 1
    assert result[0].name == "real-skill"


# ---------------------------------------------------------------------------
# Test 7 — inode tracking prevents visiting the same directory twice
# ---------------------------------------------------------------------------

def test_inode_deduplication_prevents_double_counting(tmp_path):
    skill_dir = tmp_path / "my-skill"
    skill_dir.mkdir()
    (skill_dir / "SKILL.md").write_text("---\nname: my-skill\n---\n")

    # Pass same path twice — should yield one result
    result = scan([str(tmp_path), str(tmp_path)])
    assert len(result) == 1


# ---------------------------------------------------------------------------
# Test 8 — multiple scan paths are all walked
# ---------------------------------------------------------------------------

def test_multiple_scan_paths_combined(tmp_path):
    path_a = tmp_path / "a"
    path_b = tmp_path / "b"
    path_a.mkdir()
    path_b.mkdir()

    skill_a = path_a / "skill-a"
    skill_a.mkdir()
    (skill_a / "SKILL.md").write_text("---\nname: skill-a\n---\n")

    skill_b = path_b / "skill-b"
    skill_b.mkdir()
    (skill_b / "SKILL.md").write_text("---\nname: skill-b\n---\n")

    result = scan([str(path_a), str(path_b)])
    names = {fd.name for fd in result}
    assert names == {"skill-a", "skill-b"}


# ---------------------------------------------------------------------------
# Test 9 — non-existent scan path is handled gracefully (no exception)
# ---------------------------------------------------------------------------

def test_nonexistent_scan_path_is_skipped_gracefully(tmp_path):
    result = scan([str(tmp_path / "does-not-exist")])
    assert result == []


# ---------------------------------------------------------------------------
# Test 10 — FileDescriptor has expected fields
# ---------------------------------------------------------------------------

def test_file_descriptor_fields(tmp_path):
    skill_dir = tmp_path / "my-skill"
    skill_dir.mkdir()
    (skill_dir / "SKILL.md").write_text("---\nname: my-skill\n---\n")

    result = scan([str(tmp_path)])
    assert len(result) == 1
    fd = result[0]
    assert hasattr(fd, "path")
    assert hasattr(fd, "name")
    assert hasattr(fd, "file_type")
    assert isinstance(fd.path, Path)


# ---------------------------------------------------------------------------
# Test 11 — plugin namespace in directory name treated as skill (colon in name
#            signals plugin membership; discovery still returns FileType.SKILL)
# ---------------------------------------------------------------------------

def test_plugin_namespaced_skill_discovered_as_skill(tmp_path):
    # Plugin skills appear under a plugins dir with colon-named subdirs
    plugin_dir = tmp_path / "cloudflare"
    plugin_dir.mkdir()
    skill_dir = plugin_dir / "wrangler"
    skill_dir.mkdir()
    # Simulate: skill name includes namespace from parent path
    (skill_dir / "SKILL.md").write_text("---\nname: cloudflare:wrangler\n---\n")

    result = scan([str(tmp_path)])
    assert any(fd.file_type == FileType.SKILL for fd in result)


# ---------------------------------------------------------------------------
# Tests 12-14 — scan_config_files discovery
# ---------------------------------------------------------------------------

def test_scan_config_files_returns_list(tmp_path, monkeypatch):
    """scan_config_files returns an empty list when no config files exist."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    from skylls.scanner import scan_config_files
    result = scan_config_files()
    assert isinstance(result, list)
    # tmp_path has no CLAUDE.md / AGENTS.md so result should be empty
    assert len(result) == 0


def test_scan_config_files_finds_claude_md(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    claude_md = tmp_path / ".claude" / "CLAUDE.md"
    claude_md.parent.mkdir(parents=True)
    claude_md.write_text("# Global config")
    from skylls.scanner import scan_config_files, FileType
    result = scan_config_files()
    types = [fd.file_type for fd in result]
    assert FileType.CLAUDE_MD in types


def test_scan_config_files_finds_agents_md(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    agents_md = tmp_path / "AGENTS.md"
    agents_md.write_text("# Agents")
    from skylls.scanner import scan_config_files, FileType
    result = scan_config_files()
    types = [fd.file_type for fd in result]
    assert FileType.AGENTS_MD in types


# ---------------------------------------------------------------------------
# scan_plugins tests
# ---------------------------------------------------------------------------

import json as _json


def _make_plugin(
    base: Path, marketplace: str, plugin: str, version: str, skills: list
) -> Path:
    """Build a fake plugin cache structure. Returns the install_path (version dir)."""
    install_path = base / "cache" / marketplace / plugin / version
    skills_dir = install_path / "skills"
    skills_dir.mkdir(parents=True)
    for skill_name in skills:
        skill_dir = skills_dir / skill_name
        skill_dir.mkdir()
        (skill_dir / "SKILL.md").write_text(
            f"---\nname: {skill_name}\ndescription: {skill_name} skill\n---\nContent."
        )
    return install_path


def _write_installed(base: Path, entries: dict[str, str]) -> None:
    """Write installed_plugins.json in v2 JSON format.

    entries: mapping of "<plugin>@<marketplace>" → install_path string
    """
    plugins = {
        key: [{"installPath": str(path), "version": "1.0.0",
               "lastUpdated": "2026-01-01T00:00:00.000Z"}]
        for key, path in entries.items()
    }
    (base / "installed_plugins.json").write_text(
        _json.dumps({"version": 2, "plugins": plugins})
    )


def test_scan_plugins_empty_when_no_installed_json(tmp_path):
    """Returns [] when installed_plugins.json does not exist."""
    from skylls.scanner import scan_plugins
    result = scan_plugins(plugins_base=tmp_path)
    assert result == []


def test_scan_plugins_finds_skills(tmp_path):
    """Discovers skills from a correctly-structured plugin cache."""
    from skylls.scanner import scan_plugins, FileType

    install = _make_plugin(tmp_path, "mymarketplace", "myplugin", "1.0.0", ["foo", "bar"])
    _write_installed(tmp_path, {"myplugin@mymarketplace": install})

    result = scan_plugins(plugins_base=tmp_path)
    assert len(result) == 2
    names = {fd.name for fd in result}
    assert names == {"foo", "bar"}
    assert all(fd.file_type == FileType.SKILL for fd in result)


def test_scan_plugins_picks_latest_version(tmp_path):
    """When multiple installations are listed, the most-recently-updated wins."""
    from skylls.scanner import scan_plugins

    old = _make_plugin(tmp_path, "m", "p", "1.0.0", ["old-skill"])
    new = _make_plugin(tmp_path, "m", "p", "2.0.0", ["new-skill"])
    # Two entries for the same plugin key — latest lastUpdated wins
    plugins = {
        "p@m": [
            {"installPath": str(old), "version": "1.0.0", "lastUpdated": "2025-01-01T00:00:00Z"},
            {"installPath": str(new), "version": "2.0.0", "lastUpdated": "2026-01-01T00:00:00Z"},
        ]
    }
    (tmp_path / "installed_plugins.json").write_text(
        _json.dumps({"version": 2, "plugins": plugins})
    )

    result = scan_plugins(plugins_base=tmp_path)
    names = {fd.name for fd in result}
    assert "new-skill" in names
    assert "old-skill" not in names


def test_scan_plugins_multiple_plugins(tmp_path):
    """All installed plugins contribute their skills."""
    from skylls.scanner import scan_plugins

    a = _make_plugin(tmp_path, "marketplace-a", "alpha", "1.0.0", ["alpha-skill"])
    b = _make_plugin(tmp_path, "marketplace-b", "beta",  "1.0.0", ["beta-skill-1", "beta-skill-2"])
    _write_installed(tmp_path, {"alpha@marketplace-a": a, "beta@marketplace-b": b})

    result = scan_plugins(plugins_base=tmp_path)
    assert len(result) == 3
    names = {fd.name for fd in result}
    assert names == {"alpha-skill", "beta-skill-1", "beta-skill-2"}


def test_scan_plugins_skips_missing_install_path(tmp_path):
    """A plugin whose installPath doesn't exist on disk is silently skipped."""
    from skylls.scanner import scan_plugins

    _write_installed(tmp_path, {"ghost@nowhere": tmp_path / "cache" / "nowhere" / "ghost" / "1.0.0"})
    result = scan_plugins(plugins_base=tmp_path)
    assert result == []


def test_scan_plugins_skips_plugin_with_no_skills_dir(tmp_path):
    """A plugin install_path with no skills/ sub-dir is skipped gracefully."""
    from skylls.scanner import scan_plugins

    install = tmp_path / "cache" / "market" / "noskills" / "1.0.0"
    install.mkdir(parents=True)
    # No skills/ directory
    _write_installed(tmp_path, {"noskills@market": install})

    result = scan_plugins(plugins_base=tmp_path)
    assert result == []


def test_archived_skills_are_not_scanned(tmp_path):
    # `.archive/` below a scan root holds retired skills. The orchestrator will not
    # load them, so auditing them invents conflicts against skills that cannot fire.
    live = tmp_path / "live-skill"
    live.mkdir()
    (live / "SKILL.md").write_text("---\nname: live-skill\ndescription: d\n---\n")

    archived = tmp_path / ".archive" / "live-skill"
    archived.mkdir(parents=True)
    (archived / "SKILL.md").write_text("---\nname: live-skill\ndescription: old\n---\n")

    result = scan([str(tmp_path)])
    assert {fd.name for fd in result} == {"live-skill"}
    assert not any(".archive" in str(fd.path) for fd in result)


def test_codex_system_skills_scanned_and_archive_excluded(tmp_path):
    codex_skills = tmp_path / ".codex" / "skills"
    
    # 1. Native skill directly in .codex/skills
    live = codex_skills / "native-skill"
    live.mkdir(parents=True)
    (live / "SKILL.md").write_text("---\nname: native-skill\n---\n")

    # 2. Codex system skill in .codex/skills/.system
    system_skill = codex_skills / ".system" / "system-skill"
    system_skill.mkdir(parents=True)
    (system_skill / "SKILL.md").write_text("---\nname: system-skill\n---\n")

    # 3. Archived skill in .codex/skills/.archive
    archive_skill = codex_skills / ".archive" / "archived-skill"
    archive_skill.mkdir(parents=True)
    (archive_skill / "SKILL.md").write_text("---\nname: archived-skill\n---\n")

    # 4. Nested archive inside .system
    nested_archive = codex_skills / ".system" / ".archive" / "nested-archive"
    nested_archive.mkdir(parents=True)
    (nested_archive / "SKILL.md").write_text("---\nname: nested-archive\n---\n")

    result = scan([str(codex_skills)])
    names = {fd.name for fd in result}
    assert "native-skill" in names
    assert "system-skill" in names
    assert "archived-skill" not in names
    assert "nested-archive" not in names
    assert not any(".archive" in str(fd.path) for fd in result)


def test_system_hidden_directory_not_scanned_in_other_orchestrators(tmp_path):
    claude_skills = tmp_path / ".claude" / "skills"
    fake_system = claude_skills / ".system" / "fake-system-skill"
    fake_system.mkdir(parents=True)
    (fake_system / "SKILL.md").write_text("---\nname: fake-system-skill\n---\n")

    result = scan([str(claude_skills)])
    assert result == []


def test_scan_codex_plugins_discovers_skills_and_excludes_tmp(tmp_path):
    from skylls.scanner import scan_codex_plugins, FileType

    codex_base = tmp_path / ".codex" / "plugins"
    skill_dir = (
        codex_base
        / "cache"
        / "openai-curated-remote"
        / "openai-templates"
        / "0.1.1"
        / "skills"
        / "team-alignment"
    )
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text("---\nname: team-alignment\n---\n")

    # Excluded: .tmp tree
    tmp_skill = (
        tmp_path
        / ".codex"
        / ".tmp"
        / "plugins"
        / "skills"
        / "bad-temp"
    )
    tmp_skill.mkdir(parents=True)
    (tmp_skill / "SKILL.md").write_text("---\nname: bad-temp\n---\n")

    result = scan_codex_plugins(plugins_base=codex_base)
    assert len(result) == 1
    assert result[0].name == "team-alignment"
    assert result[0].file_type == FileType.SKILL
    assert result[0].plugin == "openai-templates"


def test_scan_grok_marketplace_discovers_skills_and_excludes_fixtures_and_sessions(tmp_path):
    from skylls.scanner import scan_grok_marketplace, FileType

    market_base = tmp_path / ".grok" / "marketplace-cache"

    # Live skill
    live_dir = market_base / "repo1" / "skills" / "wrangler"
    live_dir.mkdir(parents=True)
    (live_dir / "SKILL.md").write_text("---\nname: wrangler\n---\n")

    # Live plugin skill
    plugin_dir = market_base / "repo2" / "plugins" / "my-plugin" / "skills" / "tool-helper"
    plugin_dir.mkdir(parents=True)
    (plugin_dir / "SKILL.md").write_text("---\nname: tool-helper\n---\n")

    # Excluded: tests/fixtures
    fixture_dir = market_base / "repo1" / "tests" / "fixtures" / "contracts" / "skills" / "example"
    fixture_dir.mkdir(parents=True)
    (fixture_dir / "SKILL.md").write_text("---\nname: example\n---\n")

    # Excluded: sessions
    session_dir = market_base / "repo1" / "sessions" / "stale-session" / "skills" / "session-skill"
    session_dir.mkdir(parents=True)
    (session_dir / "SKILL.md").write_text("---\nname: session-skill\n---\n")

    # Excluded: non-skill markdown
    (market_base / "repo1" / "README.md").write_text("# Repo Readme\n")

    result = scan_grok_marketplace(marketplace_base=market_base)
    names = {fd.name for fd in result}
    assert names == {"wrangler", "tool-helper"}
    assert "example" not in names
    assert "session-skill" not in names
    assert all(fd.file_type == FileType.SKILL for fd in result)

