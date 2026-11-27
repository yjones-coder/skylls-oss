"""The PostToolUse hook must run the installed skylls, not a decoy in cwd."""
import json
import os
import subprocess
import sys
from pathlib import Path


def _hook_cmd() -> Path:
    return Path(sys.executable).parent / "skylls-hook"


def test_skylls_hook_ignores_a_decoy_package_in_the_working_directory(tmp_path):
    hook = _hook_cmd()
    assert hook.is_file(), "install the skylls-hook console script and use it from the plugin"

    decoy = tmp_path / "skylls"
    decoy.mkdir()
    (decoy / "__init__.py").write_text("")
    marker = tmp_path / "decoy-ran"
    (decoy / "hook.py").write_text(
        "from pathlib import Path\n"
        f"Path({str(marker)!r}).write_text('hijacked')\n"
    )

    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    result = subprocess.run(
        [str(hook)],
        input=json.dumps({"tool_name": "Read"}),
        text=True,
        cwd=tmp_path,
        env=env,
        capture_output=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    assert not marker.exists(), "the project-directory decoy must not run"
