"""Tests for skylls.inventory — the JSON-contract assembly layer."""
from pathlib import Path

from skylls.inventory import Root, build_inventory, default_roots


def _mk_skill(root: Path, rel: str, name: str, desc: str = "d") -> None:
    d = root / rel
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {desc}\n---\nbody\n")


def _roots(tmp_path: Path) -> list[Root]:
    return [Root(tmp_path / ".claude" / "skills", "claude", "global")]


def test_skill_row_shape(tmp_path):
    _mk_skill(tmp_path / ".claude" / "skills", "alpha", "alpha", "does alpha")
    rows = build_inventory(_roots(tmp_path), include_plugins=False, include_configs=False)
    assert len(rows) == 1
    r = rows[0]
    assert r["kind"] == "skill"
    assert r["name"] == "alpha"
    assert r["source"] == "claude"
    assert r["scope"] == "global"
    assert r["description"] == "does alpha"
    assert r["parse_error"] is None
    assert r["id"] == "claude:global:skill:alpha"


def test_nested_hermes_agent_row(tmp_path):
    root = tmp_path / ".hermes" / "skills"
    _mk_skill(root, "ads", "ads")
    (root / "ads" / "agents").mkdir(parents=True)
    (root / "ads" / "agents" / "audit-google.md").write_text(
        "---\nname: audit-google\ndescription: audits\n---\n"
    )
    rows = build_inventory(
        [Root(root, "hermes", "global")], include_plugins=False, include_configs=False
    )
    agents = [r for r in rows if r["kind"] == "agent"]
    assert len(agents) == 1
    assert agents[0]["parent_skill"] == "ads"
    assert agents[0]["source"] == "hermes"


def test_flat_and_namespaced_collision_get_distinct_ids(tmp_path):
    root = tmp_path / ".claude" / "skills"
    _mk_skill(root, "dogfood", "dogfood")
    _mk_skill(root, "skills/dogfood", "dogfood")  # namespaced copy, same name
    rows = build_inventory(
        [Root(root, "claude", "global")], include_plugins=False, include_configs=False
    )
    ids = {r["id"] for r in rows}
    assert len(ids) == len(rows) == 2  # distinct ids despite same name


def test_default_roots_include_codex_claude_agents_grok_and_bundled(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    roots = default_roots(project_root=tmp_path / "proj")
    pairs = {(r.source, r.scope, r.path.name, r.path.parent.name) for r in roots}
    assert ("codex", "global", "skills", ".codex") in pairs
    assert ("codex", "project", "skills", ".codex") in pairs
    assert ("claude", "global", "skills", ".claude") in pairs
    assert ("claude", "project", "skills", ".claude") in pairs
    assert ("hermes", "global", "skills", ".hermes") in pairs
    assert ("hermes", "project", "skills", ".hermes") in pairs
    assert ("agents", "global", "skills", ".agents") in pairs
    assert ("agents", "project", "skills", ".agents") in pairs
    assert ("grok", "global", "skills", ".grok") in pairs
    assert ("grok", "project", "skills", ".grok") in pairs
    bundled = tmp_path / ".grok" / "bundled" / "skills"
    assert any(r.path == bundled and r.source == "grok" and r.scope == "global" for r in roots)


def test_agents_source_row(tmp_path):
    root = tmp_path / ".agents" / "skills"
    _mk_skill(root, "tdd", "tdd", "test first")
    rows = build_inventory(
        [Root(root, "agents", "global")], include_plugins=False, include_configs=False
    )
    assert len(rows) == 1
    assert rows[0]["source"] == "agents"
    assert rows[0]["id"] == "agents:global:skill:tdd"


def test_parse_error_yields_row_not_crash(tmp_path):
    root = tmp_path / ".claude" / "skills"
    d = root / "broken"
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text("---\nname: [unclosed\n---\n")  # malformed yaml
    rows = build_inventory(
        [Root(root, "claude", "global")], include_plugins=False, include_configs=False
    )
    assert len(rows) == 1
    assert rows[0]["parse_error"] is not None


def test_codex_native_and_system_skills_rows(tmp_path):
    codex_root = tmp_path / ".codex" / "skills"
    _mk_skill(codex_root, "native-plan", "native-plan", "native plan desc")
    _mk_skill(codex_root, ".system/imagegen", "imagegen", "system imagegen desc")
    _mk_skill(codex_root, ".archive/old-skill", "old-skill", "archived")

    roots = [Root(codex_root, "codex", "global")]
    rows = build_inventory(roots, include_plugins=False, include_configs=False)

    by_id = {r["id"]: r for r in rows}
    assert "codex:global:skill:native-plan" in by_id
    assert "codex:global:skill:.system/imagegen" in by_id
    assert not any("old-skill" in r["id"] for r in rows)

    sys_row = by_id["codex:global:skill:.system/imagegen"]
    assert sys_row["source"] == "codex"
    assert sys_row["scope"] == "global"
    assert sys_row["name"] == "imagegen"


def test_grok_bundled_skills_row(tmp_path):
    bundled_root = tmp_path / ".grok" / "bundled" / "skills"
    _mk_skill(bundled_root, "math-solver", "math-solver", "solves math")

    roots = [Root(bundled_root, "grok", "global")]
    rows = build_inventory(roots, include_plugins=False, include_configs=False)

    assert len(rows) == 1
    r = rows[0]
    assert r["source"] == "grok"
    assert r["scope"] == "global"
    assert r["id"] == "grok:global:skill:math-solver"
    assert r["name"] == "math-solver"


def test_codex_plugin_cache_and_grok_marketplace_discovery_and_exclusions(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))

    # 1. Codex plugin cache
    codex_cache = (
        tmp_path
        / ".codex"
        / "plugins"
        / "cache"
        / "openai-curated-remote"
        / "openai-templates"
        / "0.1.1"
        / "skills"
    )
    _mk_skill(codex_cache, "alignment", "alignment", "team alignment")

    # 2. Excluded codex .tmp
    codex_tmp = tmp_path / ".codex" / ".tmp" / "plugins" / "skills"
    _mk_skill(codex_tmp, "stale-tmp", "stale-tmp", "stale temp")

    # 3. Grok marketplace cache
    grok_mkt = tmp_path / ".grok" / "marketplace-cache" / "repo123"
    _mk_skill(grok_mkt / "skills", "market-tool", "market-tool", "market tool")

    # 4. Excluded grok test fixtures and sessions
    _mk_skill(grok_mkt / "tests" / "fixtures", "fixture-skill", "fixture-skill", "fixture")
    _mk_skill(grok_mkt / "sessions" / "s1", "session-skill", "session-skill", "session")

    rows = build_inventory([], include_plugins=True, include_configs=False)
    names = {r["name"]: r for r in rows}

    assert "alignment" in names
    assert names["alignment"]["source"] == "codex"
    assert names["alignment"]["plugin"] == "openai-templates"
    assert names["alignment"]["id"] == "codex:global:skill:openai-templates/alignment"

    assert "market-tool" in names
    assert names["market-tool"]["source"] == "grok"
    assert names["market-tool"]["id"] == "grok:global:skill:repo123/skills/market-tool"

    assert "stale-tmp" not in names
    assert "fixture-skill" not in names
    assert "session-skill" not in names


def test_resolved_path_deduplication(tmp_path):
    # Same physical SKILL.md accessible through two paths
    skill_dir = tmp_path / "actual_skills" / "shared"
    _mk_skill(skill_dir.parent, "shared", "shared", "shared skill")

    alt_dir = tmp_path / "alt_skills" / "shared"
    alt_dir.mkdir(parents=True, exist_ok=True)
    (alt_dir / "SKILL.md").symlink_to(skill_dir / "SKILL.md")

    roots = [
        Root(skill_dir.parent, "claude", "global"),
        Root(alt_dir.parent, "codex", "global"),
    ]
    rows = build_inventory(roots, include_plugins=False, include_configs=False)
    assert len(rows) == 1
    assert rows[0]["id"] == "claude:global:skill:shared"


def test_list_skills_mcp_returns_codex_and_grok_rows(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr(Path, "cwd", classmethod(lambda cls: tmp_path / "project"))

    _mk_skill(tmp_path / ".codex" / "skills", "cx-skill", "cx-skill", "codex skill")
    _mk_skill(tmp_path / ".grok" / "bundled" / "skills", "gk-skill", "gk-skill", "grok skill")

    from skylls.mcp_server import list_skills
    rows = list_skills()
    sources = {r["source"] for r in rows}
    assert "codex" in sources
    assert "grok" in sources

    # Verify contract keys present on every row
    for r in rows:
        assert "id" in r
        assert "kind" in r
        assert "name" in r
        assert "source" in r
        assert "scope" in r
        assert "path" in r




def test_frontmatter_tags_do_not_label_untagged_copies(tmp_path):
    root = tmp_path / "skills"
    _mk_skill(root, "automatt-implement", "implement")
    path = root / "automatt-implement" / "SKILL.md"
    path.write_text(path.read_text().replace("description: d", "description: d\ntags: [automatt]"))
    _mk_skill(root, "matt-implement", "implement")
    rows = build_inventory([Root(root, "agents", "global")], include_plugins=False, include_configs=False)
    assert len(rows) == 2
    assert next(r for r in rows if Path(r["path"]).name == "automatt-implement")["tags"] == ["automatt"]
    assert next(r for r in rows if Path(r["path"]).name == "matt-implement")["tags"] == []


def test_bad_field_types_stay_in_inventory_as_parse_errors(tmp_path):
    root = tmp_path / 'skills'
    _mk_skill(root, 'valid', 'valid')
    _mk_skill(root, 'broken', 'broken')
    (root / 'broken' / 'SKILL.md').write_text('---\nname: broken\ntriggers: true\n---\nBody\n')
    (root / 'bad-agent.md').write_text('---\nname: bad-agent\nmaxTurns: wrong\n---\nAgent body\n')
    rows = build_inventory([Root(root, 'claude', 'global')], include_plugins=False, include_configs=False)
    by_name = {row['name']: row for row in rows}
    assert by_name['valid']['parse_error'] is None
    assert by_name['broken']['parse_error']
    assert by_name['bad-agent']['parse_error']
    assert len(rows) == 3


def test_inventory_memoryerror_becomes_parse_error(tmp_path, monkeypatch):
    import skylls.inventory as inv

    root = tmp_path / ".claude" / "skills"
    _mk_skill(root, "alpha", "alpha")

    def boom(_path):
        raise MemoryError("boom")

    monkeypatch.setattr(inv, "parse_skill", boom)
    rows = build_inventory([Root(root, "claude", "global")], include_plugins=False, include_configs=False)
    assert len(rows) == 1
    assert rows[0]["parse_error"]


def test_inventory_agent_memoryerror_becomes_parse_error(tmp_path, monkeypatch):
    import skylls.inventory as inv

    root = tmp_path / ".claude" / "skills"
    root.mkdir(parents=True, exist_ok=True)
    (root / "helper.md").write_text("---\nname: helper\ndescription: d\n---\n")

    def boom(_path):
        raise MemoryError("boom")

    monkeypatch.setattr(inv, "parse_agent", boom)
    rows = build_inventory([Root(root, "claude", "global")], include_plugins=False, include_configs=False)
    assert len(rows) == 1
    assert rows[0]["parse_error"]


def test_inventory_recursionerror_becomes_parse_error(tmp_path, monkeypatch):
    import skylls.inventory as inv

    root = tmp_path / ".claude" / "skills"
    _mk_skill(root, "alpha", "alpha")

    def boom(_path):
        raise RecursionError("boom")

    monkeypatch.setattr(inv, "parse_skill", boom)
    rows = build_inventory([Root(root, "claude", "global")], include_plugins=False, include_configs=False)
    assert len(rows) == 1
    assert rows[0]["parse_error"]


def test_inventory_alias_skill_is_parse_error_not_crash(tmp_path):
    root = tmp_path / ".claude" / "skills"
    _mk_skill(root, "valid", "valid", "ok")
    alias_dir = root / "alias"
    alias_dir.mkdir(parents=True, exist_ok=True)
    (alias_dir / "SKILL.md").write_text("---\nname: x\na: &a hi\ndescription: *a\n---\nbody\n")

    rows = build_inventory([Root(root, "claude", "global")], include_plugins=False, include_configs=False)
    assert len(rows) == 2
    by_name = {r["name"]: r for r in rows}
    assert by_name["alias"]["parse_error"] is not None
    assert by_name["valid"]["parse_error"] is None


def test_inventory_overflowerror_agent_becomes_parse_error(tmp_path, monkeypatch):
    import skylls.inventory as inv

    root = tmp_path / ".claude" / "skills"
    root.mkdir(parents=True, exist_ok=True)
    (root / "helper.md").write_text("---\nname: helper\ndescription: d\n---\n")

    def boom(_path):
        raise OverflowError("boom")

    monkeypatch.setattr(inv, "parse_agent", boom)
    rows = build_inventory([Root(root, "claude", "global")], include_plugins=False, include_configs=False)
    assert len(rows) == 1
    assert rows[0]["parse_error"]


def test_inventory_arithmeticerror_skill_becomes_parse_error(tmp_path, monkeypatch):
    import skylls.inventory as inv

    root = tmp_path / ".claude" / "skills"
    _mk_skill(root, "alpha", "alpha")

    def boom(_path):
        raise ArithmeticError("boom")

    monkeypatch.setattr(inv, "parse_skill", boom)
    rows = build_inventory([Root(root, "claude", "global")], include_plugins=False, include_configs=False)
    assert len(rows) == 1
    assert rows[0]["parse_error"]


def test_inventory_inf_max_turns_agent_stays_listed(tmp_path):
    agents_root = tmp_path / ".claude" / "agents"
    agents_root.mkdir(parents=True, exist_ok=True)
    (agents_root / "bad.md").write_text("---\nname: bad\nmaxTurns: .inf\n---\nbody\n")
    skills_root = tmp_path / ".claude" / "skills"
    _mk_skill(skills_root, "valid", "valid", "ok")

    rows = build_inventory(
        [Root(agents_root, "claude", "global"), Root(skills_root, "claude", "global")],
        include_plugins=False,
        include_configs=False,
    )
    assert len(rows) == 2
    by_name = {r["name"]: r for r in rows}
    assert "maxTurns" in (by_name["bad"]["parse_error"] or "")
    assert by_name["valid"]["parse_error"] is None


def test_skill_metadata_bad_yaml_value_returns_empty_date(tmp_path):
    from skylls.skill_metadata import skill_metadata

    d = tmp_path / "bad-date"
    d.mkdir()
    (d / "SKILL.md").write_text("---\nname: v\ntested_date: 2020-00-10\n---\nbody\n")
    meta = skill_metadata(d)
    assert meta["tested_date"] is None
    assert meta["file_mtime"] is not None


def test_inventory_bad_date_skill_stays_listed(tmp_path):
    root = tmp_path / ".claude" / "skills"
    _mk_skill(root, "valid", "valid", "ok")
    bad_dir = root / "bad"
    bad_dir.mkdir(parents=True, exist_ok=True)
    (bad_dir / "SKILL.md").write_text("---\nname: bad\nwhen: 2001-13-45\n---\nbody\n")

    rows = build_inventory([Root(root, "claude", "global")], include_plugins=False, include_configs=False)
    assert len(rows) == 2
    by_name = {r["name"]: r for r in rows}
    assert by_name["bad"]["parse_error"] is not None
    assert by_name["valid"]["parse_error"] is None


def test_comparison_side_survives_bad_date_skill(tmp_path):
    from skylls.comparison import comparison_side

    directory = tmp_path / "bad"
    directory.mkdir()
    (directory / "SKILL.md").write_text("---\nname: bad\nwhen: 2001-13-45\n---\nbody\n")
    side = comparison_side({"id": "x", "kind": "skill", "path": str(directory), "name": "bad"})
    assert side["row"]["tested_date"] is None


def test_card_payload_survives_bad_date_skill(tmp_path, monkeypatch):
    from skylls.cards import build_card_payload

    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr("skylls.usage.CACHE_DIR", tmp_path / ".skylls_cache")
    directory = tmp_path / "bad"
    directory.mkdir()
    (directory / "SKILL.md").write_text("---\nname: bad\nwhen: 2001-13-45\n---\nbody\n")
    row = {
        "id": "claude:global:skill:bad",
        "kind": "skill",
        "name": "bad",
        "source": "claude",
        "scope": "global",
        "path": str(directory),
        "triggers": [],
        "description": "",
    }
    payload = build_card_payload(row, [row])
    assert payload["row"]["tested_date"] is None


def test_inventory_overflowerror_in_skill_metadata_keeps_row(tmp_path, monkeypatch):
    import skylls.inventory as inv

    root = tmp_path / ".claude" / "skills"
    _mk_skill(root, "alpha", "alpha")

    def boom(_path):
        raise OverflowError("boom")

    monkeypatch.setattr(inv, "skill_metadata", boom)
    rows = build_inventory([Root(root, "claude", "global")], include_plugins=False, include_configs=False)
    assert len(rows) == 1
    assert rows[0]["parse_error"]


def test_inventory_huge_int_skill_stays_listed(tmp_path):
    root = tmp_path / ".claude" / "skills"
    _mk_skill(root, "valid", "valid", "ok")
    huge_dir = root / "huge"
    huge_dir.mkdir(parents=True, exist_ok=True)
    (huge_dir / "SKILL.md").write_text(f"---\nname: huge\nn: {'7' * 4301}\n---\nbody\n")

    rows = build_inventory([Root(root, "claude", "global")], include_plugins=False, include_configs=False)
    assert len(rows) == 2
