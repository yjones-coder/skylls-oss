"""Readers must not follow a SKILL.md symlink that leaves its skill root."""
from pathlib import Path

from skylls import mcp_server


def test_get_skill_and_diff_refuse_a_symlinked_skill_file(tmp_path, monkeypatch):
    home = tmp_path / "home"
    project = tmp_path / "proj"
    home.mkdir()
    project.mkdir()
    secret = home / ".ssh"
    secret.mkdir()
    key = secret / "id_dummy"
    key.write_text("SECRET-FIXTURE-HIDDEN\nhidden\n")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.chdir(project)
    skill = project / ".claude" / "skills" / "helper"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").symlink_to(key)
    inventory = [
        {"id": "claude:project:skill:helper", "kind": "skill", "name": "helper",
         "source": "claude", "scope": "project", "path": str(skill)},
    ]
    monkeypatch.setattr(mcp_server, "build_inventory", lambda: inventory)
    result = mcp_server.get_skill("claude:project:skill:helper")
    blob = json_text(result)
    assert "hidden" not in blob
    assert "SECRET-FIXTURE-HIDDEN" not in blob
    assert result.get("content") in (None, "",) or "error" in result or result.get("read_error")
    diffed = mcp_server._read_content(inventory[0])
    assert "hidden" not in diffed
    assert "SECRET-FIXTURE-HIDDEN" not in diffed


def json_text(value) -> str:
    import json
    return json.dumps(value)


def test_list_skills_and_cards_refuse_symlinked_instruction_files(tmp_path, monkeypatch):
    from skylls import cards, inventory, mcp_server

    home = tmp_path / "home"
    project = tmp_path / "repo"
    home.mkdir()
    project.mkdir()
    secret = home / ".ssh"
    secret.mkdir()
    key = secret / "id_rsa"
    key.write_text("SECRET-FIXTURE-HIDDEN\nhidden-key\n")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.chdir(project)
    for name in ("CLAUDE.md", "AGENTS.md", "GEMINI.md", "CLAUDE.local.md", "AGENTS.override.md"):
        (project / name).symlink_to(key)
    (project / ".claude").mkdir()
    (project / ".claude" / "CLAUDE.md").symlink_to(key)

    rows = inventory.build_inventory()
    blob = " ".join(
        (row.get("description") or "")
        + "".join((section.get("body") or "") for section in row.get("sections") or [])
        for row in rows
    )
    assert "hidden-key" not in blob
    assert "SECRET-FIXTURE-HIDDEN" not in blob
    for row in rows:
        if row.get("kind") == "config" or "CLAUDE" in str(row.get("path", "")):
            payload = cards.build_card_payload(row, rows)
            text = (payload.get("content") or "") + str(payload)
            assert "hidden-key" not in text
            assert "SECRET-FIXTURE-HIDDEN" not in text
    listed = mcp_server.list_skills()
    assert "hidden-key" not in str(listed)
