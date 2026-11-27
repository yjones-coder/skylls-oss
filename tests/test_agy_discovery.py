"""Agy (Antigravity) discovery and honest shared-root attribution."""
from pathlib import Path

from skylls.inventory import build_inventory, default_roots


def _skill(root: Path, name: str, desc: str = "a skill") -> None:
    d = root / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: {desc}\n---\nbody\n"
    )


def _isolate(tmp_path: Path, monkeypatch, cwd: Path | None = None) -> Path:
    monkeypatch.setattr(Path, "home", classmethod(lambda cls, _home=tmp_path: _home))
    here = cwd or tmp_path
    here.mkdir(parents=True, exist_ok=True)
    monkeypatch.chdir(here)
    return here


def test_default_roots_include_agy_global_skill_locations(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    roots = default_roots(project_root=tmp_path)
    paths = {r.path for r in roots}
    assert tmp_path / ".gemini" / "config" / "skills" in paths
    assert tmp_path / ".gemini" / "antigravity-cli" / "skills" in paths
    assert tmp_path / ".gemini" / "skills" in paths
    agy = [r for r in roots if r.path in {
        tmp_path / ".gemini" / "config" / "skills",
        tmp_path / ".gemini" / "antigravity-cli" / "skills",
        tmp_path / ".gemini" / "skills",
    }]
    assert all(r.source == "agy" and r.scope == "global" for r in agy)


def test_project_agents_skills_walks_parents_to_repo_root(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    nested = repo / "services" / "api"
    _skill(repo / ".agents" / "skills", "root-skill", "from repo root")
    _skill(nested / ".agents" / "skills", "api-skill", "from nested cwd")
    _isolate(tmp_path, monkeypatch, cwd=nested)

    rows = build_inventory(include_plugins=False, include_configs=False)
    names = {r["name"]: r for r in rows if r["kind"] == "skill"}
    assert "root-skill" in names
    assert "api-skill" in names
    assert names["root-skill"]["source"] == "agents"
    assert names["api-skill"]["source"] == "agents"


def test_legacy_agent_folder_names_are_discovered_as_agy(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _skill(tmp_path / ".agent" / "skills", "legacy-dot-agent")
    _skill(tmp_path / "_agents" / "skills", "legacy-underscore-agents")
    _skill(tmp_path / "_agent" / "skills", "legacy-underscore-agent")
    rows = build_inventory(include_plugins=False, include_configs=False)
    by_name = {r["name"]: r for r in rows if r["kind"] == "skill"}
    assert set(by_name) >= {
        "legacy-dot-agent",
        "legacy-underscore-agents",
        "legacy-underscore-agent",
    }
    assert all(by_name[n]["source"] == "agy" for n in (
        "legacy-dot-agent",
        "legacy-underscore-agents",
        "legacy-underscore-agent",
    ))


def test_agy_agents_flat_and_agent_md_layouts(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    agents = tmp_path / ".agents" / "agents"
    agents.mkdir(parents=True)
    (agents / "reviewer.md").write_text(
        "---\nname: reviewer\ndescription: reviews code\n---\n"
    )
    nested = agents / "planner"
    nested.mkdir()
    (nested / "agent.md").write_text(
        "---\nname: planner\ndescription: plans work\n---\n"
    )
    gemini_agents = tmp_path / ".gemini" / "config" / "agents"
    gemini_agents.mkdir(parents=True)
    (gemini_agents / "writer.md").write_text(
        "---\nname: writer\ndescription: writes docs\n---\n"
    )

    rows = build_inventory(include_plugins=False, include_configs=False)
    agents_rows = {r["name"]: r for r in rows if r["kind"] == "agent"}
    assert "reviewer" in agents_rows
    assert "planner" in agents_rows
    assert "writer" in agents_rows
    assert agents_rows["writer"]["source"] == "agy"
    assert "agy" in agents_rows["reviewer"].get("harnesses", [])


def test_gemini_plugin_skills_are_agy(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    plugin = tmp_path / ".gemini" / "config" / "plugins" / "firebase"
    _skill(plugin / "skills", "deploy", "deploy firebase")
    (plugin / "plugin.json").write_text('{"name": "firebase"}\n')

    rows = build_inventory(include_plugins=True, include_configs=False)
    deploy = next(r for r in rows if r["name"] == "deploy")
    assert deploy["source"] == "agy"
    assert deploy["plugin"] == "firebase"
    assert "agy" in deploy.get("harnesses", [])


def test_shared_agents_skills_keep_one_row_and_list_every_harness(tmp_path, monkeypatch):
    """A skill in .agents/skills is one inventory row, loaded by several harnesses."""
    _isolate(tmp_path, monkeypatch)
    _skill(tmp_path / ".agents" / "skills", "tdd", "test first")
    rows = build_inventory(include_plugins=False, include_configs=False)
    skill_rows = [r for r in rows if r["kind"] == "skill" and r["name"] == "tdd"]
    assert len(skill_rows) == 1
    row = skill_rows[0]
    assert row["source"] == "agents"
    assert set(row["harnesses"]) >= {"agents", "codex", "hermes", "agy"}


def test_shared_root_does_not_invent_divergence_against_itself(tmp_path, monkeypatch):
    from skylls.findings import build_findings

    _isolate(tmp_path, monkeypatch)
    _skill(tmp_path / ".agents" / "skills", "tdd", "test first")
    rows = build_inventory(include_plugins=False, include_configs=False)
    findings = build_findings(rows)
    divergences = [f for f in findings if f.get("category") == "divergence"]
    assert divergences == []


def test_distinct_copy_in_claude_still_diverges(tmp_path, monkeypatch):
    from skylls.findings import build_findings

    _isolate(tmp_path, monkeypatch)
    _skill(tmp_path / ".agents" / "skills", "tdd", "test first")
    _skill(tmp_path / ".claude" / "skills", "tdd", "a different description")
    rows = build_inventory(include_plugins=False, include_configs=False)
    findings = build_findings(rows)
    divergences = [f for f in findings if f.get("category") == "divergence"]
    assert divergences
