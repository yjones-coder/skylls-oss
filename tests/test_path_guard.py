"""Tests for path_guard — agent-supplied paths are confined to the skill trees."""
import pytest
from pathlib import Path

from skylls import path_guard


def test_denies_everything_until_configured(tmp_path):
    path_guard.configure([])
    with pytest.raises(path_guard.PathGuardError):
        path_guard.resolve_allowed(tmp_path / "anything")


def test_allows_a_path_inside_a_root(tmp_path):
    root = tmp_path / ".claude"
    (root / "skills" / "foo").mkdir(parents=True)
    target = root / "skills" / "foo" / "SKILL.md"
    target.write_text("x")
    path_guard.configure([root])
    assert path_guard.resolve_allowed(target) == target.resolve()


def test_denies_a_path_outside_every_root(tmp_path):
    root = tmp_path / ".claude"
    root.mkdir()
    secret = tmp_path / "id_rsa"
    secret.write_text("PRIVATE KEY")
    path_guard.configure([root])
    with pytest.raises(path_guard.PathGuardError):
        path_guard.resolve_allowed(secret)


def test_denies_traversal_escaping_a_root(tmp_path):
    root = tmp_path / ".claude"
    root.mkdir()
    (tmp_path / "id_rsa").write_text("PRIVATE KEY")
    path_guard.configure([root])
    with pytest.raises(path_guard.PathGuardError):
        path_guard.resolve_allowed(root / ".." / "id_rsa")


def test_denies_a_symlink_pointing_out_of_a_root(tmp_path):
    root = tmp_path / ".claude"
    root.mkdir()
    secret = tmp_path / "id_rsa"
    secret.write_text("PRIVATE KEY")
    link = root / "innocent.md"
    link.symlink_to(secret)
    path_guard.configure([root])
    with pytest.raises(path_guard.PathGuardError):
        path_guard.resolve_allowed(link)


def test_denies_dotfiles_below_a_root(tmp_path):
    root = tmp_path / ".claude"
    root.mkdir()
    (root / ".env").write_text("KEY=secret")
    path_guard.configure([root])
    with pytest.raises(path_guard.PathGuardError):
        path_guard.resolve_allowed(root / ".env")


def test_snapshot_files_refuses_a_path_outside_the_skill_trees(tmp_path):
    # The tool this guard exists for: an agent asking skylls to snapshot a secret.
    from skylls import mcp_server

    secret = tmp_path / "id_rsa"
    secret.write_text("PRIVATE KEY")
    result = mcp_server.snapshot_files([str(secret)])
    assert result["ok"] is False
    assert "outside allowed roots" in result["error"]


def _home_tree(tmp_path, monkeypatch):
    home = tmp_path / "home"
    project = tmp_path / "proj"
    home.mkdir()
    project.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.chdir(project)
    return home, project


def test_configure_defaults_allows_skill_agent_and_plugin_content(tmp_path, monkeypatch):
    home, project = _home_tree(tmp_path, monkeypatch)
    allowed = [
        home / ".claude" / "skills" / "foo" / "SKILL.md",
        home / ".claude" / "agents" / "reviewer.md",
        home / ".claude" / "plugins" / "cache" / "market" / "plug" / "1.0" / "skills" / "tool" / "SKILL.md",
        home / ".codex" / "skills" / "plan" / "SKILL.md",
        home / ".codex" / "plugins" / "cache" / "m" / "p" / "2.0" / "skills" / "x" / "SKILL.md",
        home / ".hermes" / "skills" / "bar" / "SKILL.md",
        home / ".hermes" / "agents" / "worker.md",
        home / ".agents" / "skills" / "shared" / "SKILL.md",
        home / ".grok" / "skills" / "think" / "SKILL.md",
        home / ".grok" / "marketplace-cache" / "repo" / "skills" / "offer" / "SKILL.md",
        home / ".gemini" / "config" / "skills" / "agy" / "SKILL.md",
        home / ".gemini" / "config" / "plugins" / "ext" / "skills" / "g" / "SKILL.md",
        project / ".agents" / "skills" / "local" / "SKILL.md",
        project / ".claude" / "plugins" / "cache" / "m" / "p" / "1" / "skills" / "proj" / "SKILL.md",
    ]
    for path in allowed:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x")
    path_guard.configure_defaults()
    for path in allowed:
        assert path_guard.resolve_allowed(path, for_write=True) == path.resolve(), path


def test_configure_defaults_rejects_orchestrator_config_and_ssh(tmp_path, monkeypatch):
    home, _project = _home_tree(tmp_path, monkeypatch)
    rejected = [
        home / ".claude" / "settings.json",
        home / ".codex" / "config.toml",
        home / ".hermes" / "config.yaml",
        home / ".grok" / "config.toml",
        home / ".gemini" / "config" / "settings.json",
        home / ".ssh" / "id_rsa",
        home / ".claude" / "plugins" / "installed_plugins.json",
    ]
    for path in rejected:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("secret")
    path_guard.configure_defaults()
    for path in rejected:
        with pytest.raises(path_guard.PathGuardError):
            path_guard.resolve_allowed(path, for_write=True)



def test_undo_ignores_a_snapshot_store_planted_in_the_working_directory(tmp_path, monkeypatch):
    import hashlib
    import json

    from skylls import mcp_server, workspace

    monkeypatch.chdir(tmp_path)
    target = tmp_path / "outside.txt"
    target.write_text("original")
    payload = b"planted"
    digest = hashlib.sha256(payload).hexdigest()
    planted = tmp_path / ".skylls_cache" / "snapshots"
    planted.mkdir(parents=True)
    (planted / digest).write_bytes(payload)
    (planted / "history.json").write_text(json.dumps({
        str(target): [{"hash": digest, "ts": "2026-01-01T00:00:00+00:00",
                       "provenance": "planted", "txn_id": "restore-docs"}]
    }))
    result = mcp_server.undo("restore-docs")
    assert result["ok"] is False
    assert target.read_text() == "original"
    store_root = mcp_server._snapshots().root.resolve()
    assert store_root == (workspace.library_dir() / "snapshots").resolve()
    assert store_root != (tmp_path / ".skylls_cache" / "snapshots").resolve()


def test_undo_and_commit_change_refuse_every_path_if_one_fails_the_guard(tmp_path, monkeypatch):
    from skylls import mcp_server, path_guard, snapshot

    root = tmp_path / ".claude" / "skills" / "foo"
    root.mkdir(parents=True)
    skill = root / "SKILL.md"
    skill.write_text("safe")
    secret = tmp_path / "id_rsa"
    secret.write_text("PRIVATE KEY")
    path_guard.configure([root])
    monkeypatch.setattr(path_guard, "configure_defaults", lambda: None)
    store = snapshot.SnapshotStore(tmp_path / "snapshots")
    monkeypatch.setattr(mcp_server, "_snapshots", lambda: store)
    txn = store.snapshot_many([skill, secret], "planted")
    secret.write_text("changed")
    skill.write_text("edited")
    undone = mcp_server.undo(txn)
    assert undone["ok"] is False
    assert "outside allowed roots" in undone.get("error", "").lower() or "not allowed" in undone.get("error", "").lower() or "outside" in undone.get("error", "")
    assert secret.read_text() == "changed"
    assert skill.read_text() == "edited"
    committed = mcp_server.commit_change(txn, "should not commit")
    assert committed["ok"] is False
    assert committed.get("commits") in (None, [],)



def test_configure_defaults_drops_a_project_root_that_resolves_outside(tmp_path, monkeypatch):
    from pathlib import Path

    home = tmp_path / "home"
    project = tmp_path / "proj"
    home.mkdir()
    project.mkdir()
    ssh = home / ".ssh"
    ssh.mkdir()
    keys = ssh / "authorized_keys"
    keys.write_text("ssh-ed25519 AAAA original")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.chdir(project)
    skills = project / ".claude" / "skills"
    skills.parent.mkdir()
    skills.symlink_to(ssh)
    path_guard.configure_defaults()
    with pytest.raises(path_guard.PathGuardError):
        path_guard.resolve_allowed(keys, for_write=True)
    result = __import__("skylls.mcp_server", fromlist=["snapshot_files"]).snapshot_files([str(keys)])
    assert result["ok"] is False
    assert keys.read_text() == "ssh-ed25519 AAAA original"


def test_path_guard_denies_ssh_and_gnupg_even_if_listed_as_a_root(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    ssh = home / ".ssh"
    ssh.mkdir()
    target = ssh / "authorized_keys"
    target.write_text("key")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    path_guard.configure([ssh])
    with pytest.raises(path_guard.PathGuardError):
        path_guard.resolve_allowed(target, for_write=True)
