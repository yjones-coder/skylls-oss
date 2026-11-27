"""Keep shared workspace writes out of the operator's real local library."""
import pytest


@pytest.fixture(autouse=True)
def isolated_workspace_library(tmp_path, monkeypatch):
    monkeypatch.setenv("SKYLLS_LIBRARY_DIR", str(tmp_path / "workspace-library"))
    from skylls import mcp_server
    mcp_server._SNAPSHOTS = None
    mcp_server._BUDGET = None
    yield
    mcp_server._SNAPSHOTS = None
    mcp_server._BUDGET = None
