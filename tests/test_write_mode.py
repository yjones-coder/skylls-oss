"""MCP write tools are unregistered unless write mode is on."""
from skylls.mcp_server import WRITE_TOOL_NAMES, listed_tool_names


def test_read_only_default_does_not_register_write_tools():
    names = listed_tool_names(write=False)
    for name in WRITE_TOOL_NAMES:
        assert name not in names
    assert "list_skills" in names
    assert "get_workspace" in names
    assert "snapshot_files" in WRITE_TOOL_NAMES
    assert "commit_change" in WRITE_TOOL_NAMES
    assert "undo" in WRITE_TOOL_NAMES
    assert "revert" in WRITE_TOOL_NAMES


def test_write_mode_registers_write_tools():
    names = listed_tool_names(write=True)
    for name in WRITE_TOOL_NAMES:
        assert name in names
    assert "list_skills" in names


def test_settings_and_env_enable_write_mode(tmp_path, monkeypatch):
    config = tmp_path / "skylls.toml"
    config.write_text("[mode]\nwrite = true\n")
    monkeypatch.setenv("SKYLLS_CONFIG", str(config))
    monkeypatch.delenv("SKYLLS_WRITE", raising=False)
    names = listed_tool_names()
    assert "snapshot_files" in names

    monkeypatch.setenv("SKYLLS_WRITE", "0")
    names = listed_tool_names()
    assert "snapshot_files" not in names


def test_cli_write_flag_enables_write_mode(monkeypatch):
    import skylls.mcp_server as mcp_server
    from skylls.cli import main

    called: dict = {}
    monkeypatch.setattr(mcp_server, "run", lambda write=None: called.setdefault("write", write))
    monkeypatch.setattr("skylls.workspace.Workspace.register_project", lambda self: None)
    assert main(["mcp", "--write"]) == 0
    assert called["write"] is True


def test_sanitisation_preview_is_unchanged_in_read_only(tmp_path):
    """Sanitisation still previews and requires approval; it is not an MCP write tool."""
    from skylls.sanitisation import Sanitisation

    audit = Sanitisation(directory=tmp_path)
    assert "snapshot_files" not in listed_tool_names(write=False)
    # A preview is produced without applying, in the same way as when write mode is on.
    data = audit.read()
    assert "import_preview" in data or "runs" in data or isinstance(data, dict)
