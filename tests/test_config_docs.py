"""Discovery and parsing of AGENTS.md, CLAUDE.md and GEMINI.md."""
from pathlib import Path

from skylls.inventory import build_inventory
from skylls.instruction_docs import parse_instruction_markdown


def _isolate(tmp_path: Path, monkeypatch, cwd: Path | None = None) -> Path:
    monkeypatch.setattr(Path, "home", classmethod(lambda cls, _home=tmp_path: _home))
    here = cwd or tmp_path
    here.mkdir(parents=True, exist_ok=True)
    monkeypatch.chdir(here)
    return here


def test_parse_instruction_markdown_sections_and_description():
    text = """# Team rules

Use the shared style guide.

## Testing

Run the unit tests before you push.

## Review

Leave a summary on the pull request.
"""
    doc = parse_instruction_markdown(text)
    assert "shared style guide" in doc.description
    headings = [s["heading"] for s in doc.sections]
    assert headings == ["Team rules", "Testing", "Review"]
    testing = next(s for s in doc.sections if s["heading"] == "Testing")
    assert "unit tests" in testing["body"]


def test_inventory_config_rows_include_parsed_sections(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    (tmp_path / "AGENTS.md").write_text("# Project agents\n\nBe concise.\n")
    rows = build_inventory(include_plugins=False, include_configs=True)
    configs = [r for r in rows if r["kind"] == "config" and r["path"].endswith("AGENTS.md")]
    assert configs
    row = configs[0]
    assert row["description"]
    assert row["sections"]
    assert any("Be concise" in s["body"] or "Be concise" in row["description"] for s in row["sections"])


def test_discovers_gemini_instruction_files(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    (tmp_path / ".gemini").mkdir()
    (tmp_path / ".gemini" / "GEMINI.md").write_text("# Personal Gemini\n\nPrefer short answers.\n")
    (tmp_path / ".gemini" / "AGENTS.md").write_text("# Personal agents\n\nPrefer tests.\n")
    cfg = tmp_path / ".gemini" / "config"
    cfg.mkdir()
    (cfg / "AGENTS.md").write_text("# Config agents\n\nConfig level.\n")
    (cfg / "GEMINI.md").write_text("# Config gemini\n\nConfig gemini level.\n")
    agents = tmp_path / ".agents"
    agents.mkdir()
    (agents / "AGENTS.md").write_text("# Workspace agents folder\n\nWorkspace pack.\n")
    (tmp_path / "GEMINI.md").write_text("# Workspace gemini\n\nWorkspace root.\n")

    rows = build_inventory(include_plugins=False, include_configs=True)
    paths = {Path(r["path"]) for r in rows if r["kind"] == "config"}
    assert tmp_path / ".gemini" / "GEMINI.md" in paths
    assert tmp_path / ".gemini" / "AGENTS.md" in paths
    assert cfg / "AGENTS.md" in paths
    assert cfg / "GEMINI.md" in paths
    assert agents / "AGENTS.md" in paths
    assert tmp_path / "GEMINI.md" in paths
    gemini_rows = [r for r in rows if r["kind"] == "config" and Path(r["path"]) == tmp_path / "GEMINI.md"]
    assert gemini_rows and "agy" in gemini_rows[0]["harnesses"]


def test_codex_agents_hierarchy_includes_override_and_nested_dir(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    nested = repo / "pkg"
    nested.mkdir()
    (tmp_path / ".codex").mkdir()
    (tmp_path / ".codex" / "AGENTS.md").write_text("# Global codex\n\nGlobal.\n")
    (tmp_path / ".codex" / "AGENTS.override.md").write_text("# Global override\n\nOverride wins.\n")
    (repo / "AGENTS.md").write_text("# Repo agents\n\nRepo.\n")
    (nested / "AGENTS.override.md").write_text("# Package override\n\nPackage.\n")
    _isolate(tmp_path, monkeypatch, cwd=nested)

    rows = build_inventory(include_plugins=False, include_configs=True)
    paths = {Path(r["path"]) for r in rows if r["kind"] == "config"}
    assert tmp_path / ".codex" / "AGENTS.override.md" in paths
    # Codex uses only the first non-empty global file, so AGENTS.md is skipped
    # when AGENTS.override.md exists.
    assert tmp_path / ".codex" / "AGENTS.md" not in paths or "codex" not in next(
        r["harnesses"] for r in rows if Path(r["path"]) == tmp_path / ".codex" / "AGENTS.md"
    )
    assert repo / "AGENTS.md" in paths
    assert nested / "AGENTS.override.md" in paths
    override = next(r for r in rows if Path(r["path"]) == tmp_path / ".codex" / "AGENTS.override.md")
    assert "codex" in override["harnesses"]
    assert "Override wins" in override["description"] or any("Override" in s["body"] for s in override["sections"])


def test_claude_parent_claude_md_and_local_file(tmp_path, monkeypatch):
    repo = tmp_path / "work" / "proj"
    nested = repo / "src"
    nested.mkdir(parents=True)
    (repo / "CLAUDE.md").write_text("# Project claude\n\nProject rules.\n")
    (nested / "CLAUDE.local.md").write_text("# Local claude\n\nLocal notes.\n")
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / "CLAUDE.md").write_text("# User claude\n\nUser rules.\n")
    _isolate(tmp_path, monkeypatch, cwd=nested)

    rows = build_inventory(include_plugins=False, include_configs=True)
    paths = {Path(r["path"]) for r in rows if r["kind"] == "config"}
    assert tmp_path / ".claude" / "CLAUDE.md" in paths
    assert repo / "CLAUDE.md" in paths
    assert nested / "CLAUDE.local.md" in paths
    user = next(r for r in rows if Path(r["path"]) == tmp_path / ".claude" / "CLAUDE.md")
    assert "claude" in user["harnesses"]
    assert user["description"]
