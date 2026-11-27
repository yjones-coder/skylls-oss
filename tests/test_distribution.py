"""Tests for #11 — distribution artifacts are present and well-formed."""
import json
import os
import re
import site
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "plugin" / "skylls"


def test_license_is_mit():
    text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert "MIT License" in text
    assert "WITHOUT WARRANTY" in text


def test_pyproject_publish_metadata():
    # string checks (tomllib is 3.11+; the test suite runs on 3.10)
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert 'name = "skylls"' in text
    assert "description = " in text
    assert 'license = { file = "LICENSE" }' in text
    assert 'skylls = "skylls.cli:main"' in text  # uvx / console entry point


def test_pyproject_pins_packages_and_ships_the_compiled_ui():
    # Without an explicit package list, setuptools flat-layout discovery sees
    # ui/, hooks/, plugin/, skills/ as top-level packages and refuses to build
    # at all — pip install and uvx both die. Without the static package-data,
    # it builds but serves a blank page.
    # ponytail: string checks, not a real wheel build — a build is ~3s and this
    # catches the exact regression. Build the wheel here if packaging grows.
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert 'packages = ["skylls"]' in text
    assert 'skylls = ["static/*", "static/assets/*"]' in text


def test_plugin_manifest_valid():
    manifest = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text())
    assert manifest["name"] == "skylls"
    assert manifest["version"]


def test_plugin_bundles_mcp_server():
    mcp = json.loads((PLUGIN / ".mcp.json").read_text())
    assert "skylls" in mcp["mcpServers"]
    assert "mcp" in mcp["mcpServers"]["skylls"]["args"]  # runs `skylls mcp`


def test_plugin_bundles_the_fixed_stdin_hook():
    hooks = json.loads((PLUGIN / "hooks" / "hooks.json").read_text())
    cmds = [h["command"] for group in hooks["hooks"]["PostToolUse"] for h in group["hooks"]]
    assert any("skylls-hook" in c and "uvx --from" in c and "@v0.1.0" in c for c in cmds)


def test_plugin_bundles_the_skylls_skill():
    skill = (PLUGIN / "skills" / "skylls" / "SKILL.md").read_text(encoding="utf-8")
    assert skill.startswith("---")
    assert "name: skylls" in skill


def test_hook_module_records_only_skill_tool(tmp_path, monkeypatch):
    from skylls import hook, usage
    monkeypatch.setattr(usage, "CACHE_DIR", tmp_path / ".skylls_cache")
    usage.enable()
    hook._handle({"tool_name": "Bash", "tool_input": {"command": "ls"}, "session_id": "s"})
    assert usage.usage_counts() == {}
    hook._handle({"tool_name": "Skill", "tool_input": {"skill": "tdd"},
                  "session_id": "s", "cwd": "/home/u/proj"})
    assert usage.usage_counts() == {"tdd": 1}


def test_readme_and_skill_instructions_parity():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    skill = (PLUGIN / "skills" / "skylls" / "SKILL.md").read_text(encoding="utf-8")

    # Both documents must contain separate registration examples for Codex, Claude, and Grok
    for doc, name in [(readme, "README.md"), (skill, "SKILL.md")]:
        assert "codex" in doc.lower(), f"{name} must contain Codex registration"
        assert "claude" in doc.lower(), f"{name} must contain Claude registration"
        assert "grok" in doc.lower(), f"{name} must contain Grok registration"

        # Explicit commands for each orchestrator invoking skylls mcp
        assert "codex mcp add" in doc, f"{name} must show `codex mcp add`"
        assert "claude mcp add" in doc, f"{name} must show `claude mcp add`"
        assert "grok mcp add" in doc, f"{name} must show `grok mcp add`"
        assert "skylls mcp" in doc, f"{name} must invoke `skylls mcp`"

        # Run from the GitHub source; never a bare uvx of the unregistered PyPI name
        assert "uvx --from git+https://github.com/yjones-coder/skylls-oss" in doc
        assert ("uvx" + " skylls") not in doc

        # Zero-live-skills explanation
        doc_lower = doc.lower()
        assert (
            "absent" in doc_lower or "empty" in doc_lower
        ), f"{name} must explain that an orchestrator group is absent/empty when no live skills exist"
        assert (
            "install" in doc_lower or "sync" in doc_lower
        ), f"{name} must clarify that skylls does not install or sync skills"

    # README specifics (AC 1, 2, 3)
    # 1. Local workflow that does not require repo root cwd
    assert "Ctrl+C" in readme or "ctrl+c" in readme.lower(), "README must explain how to stop the UI"
    assert "127.0.0.1:7432" in readme or "http://127.0.0.1" in readme
    assert "token" in readme.lower(), "README must mention session token in loopback URL"

    # 3. Rail sources named in README
    for source in [".codex", ".claude", ".hermes", ".agents", ".grok"]:
        assert source in readme, f"README must name rail source {source}"


def test_packaged_distribution_and_clean_cwd_launch(tmp_path, monkeypatch):
    dependency_site = site.getusersitepackages()
    dist_dir = tmp_path / "dist"
    env_dir = tmp_path / "env"
    clean_cwd = tmp_path / "clean_cwd"
    fake_home = tmp_path / "home"

    dist_dir.mkdir(parents=True)
    env_dir.mkdir(parents=True)
    clean_cwd.mkdir(parents=True)
    fake_home.mkdir(parents=True)

    # 1. Build wheel and install into temporary environment
    if shutil.which("uv"):
        subprocess.run(
            ["uv", "build", "--wheel", "--offline", "--out-dir", str(dist_dir)],
            cwd=ROOT,
            check=True,
            capture_output=True,
        )
    else:
        subprocess.run(
            [sys.executable, "-m", "pip", "wheel", "--no-deps", "-w", str(dist_dir), str(ROOT)],
            check=True,
            capture_output=True,
        )
    wheel = next(dist_dir.glob("*.whl"))

    if shutil.which("uv"):
        subprocess.run(
            ["uv", "pip", "install", "--offline", "--no-deps", "--target", str(env_dir), str(wheel)],
            check=True,
            capture_output=True,
        )
    else:
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "--no-deps", "-t", str(env_dir), str(wheel)],
            check=True,
            capture_output=True,
        )

    # Verify packaged static files exist in installed directory
    static_root = env_dir / "skylls" / "static"
    assert (static_root / "index.html").is_file()
    assets_dir = static_root / "assets"
    assert assets_dir.is_dir()
    css_files = list(assets_dir.glob("*.css"))
    js_files = list(assets_dir.glob("*.js"))
    assert len(css_files) > 0, "Packaged wheel must contain compiled CSS asset"
    assert len(js_files) > 0, "Packaged wheel must contain compiled JS asset"

    # 2. Isolate environment (home, cwd, sys.path)
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setenv("LOG_FILE", str(tmp_path / "test.log"))
    monkeypatch.chdir(clean_cwd)

    # Remove existing skylls modules from cache so imports load from env_dir
    saved_modules = {}
    for mod_name in list(sys.modules.keys()):
        if mod_name == "skylls" or mod_name.startswith("skylls."):
            saved_modules[mod_name] = sys.modules.pop(mod_name)

    monkeypatch.syspath_prepend(str(env_dir))

    try:
        import skylls
        import skylls.app
        import skylls.cli

        assert Path(skylls.__file__).is_relative_to(env_dir)
        assert Path(skylls.app._UI_DIST).is_relative_to(env_dir)

        # 3. Intercept ThreadingHTTPServer to control shutdown and capture URLs
        created_servers: list[ThreadingHTTPServer] = []
        orig_init = ThreadingHTTPServer.__init__

        def intercept_init(self, server_address, RequestHandlerClass, bind_and_activate=True):
            orig_init(self, server_address, RequestHandlerClass, bind_and_activate)
            created_servers.append(self)

        monkeypatch.setattr(ThreadingHTTPServer, "__init__", intercept_init)

        opened_urls: list[str] = []
        monkeypatch.setattr(skylls.app.webbrowser, "open", lambda url: opened_urls.append(url))

        # Launch console entry point from clean cwd on ephemeral port
        server_thread = threading.Thread(
            target=lambda: skylls.cli.main(["--port", "0"]),
            daemon=True,
        )
        server_thread.start()

        # Wait for server to bind and open browser URL
        for _ in range(50):
            if opened_urls and created_servers:
                break
            time.sleep(0.1)

        assert len(opened_urls) == 1, f"Expected 1 opened URL, got {opened_urls}"
        opened_url = opened_urls[0]
        parsed = urllib.parse.urlparse(opened_url)
        assert parsed.hostname == "127.0.0.1"
        bound_port = parsed.port
        assert bound_port is not None and bound_port > 0

        qs = urllib.parse.parse_qs(parsed.query)
        assert "token" in qs
        token = qs["token"][0]
        assert token

        # 4. Prove packaged static UI is served
        resp = urllib.request.urlopen(f"http://127.0.0.1:{bound_port}/")
        assert resp.status == 200
        assert "text/html" in resp.headers.get("Content-Type", "")
        html_content = resp.read().decode("utf-8")
        assert f'window.__SKYLLS_TOKEN__="{token}"' in html_content
        assert '<div id="root"></div>' in html_content

        # Prove packaged static assets are served
        css_name = css_files[0].name
        resp_css = urllib.request.urlopen(f"http://127.0.0.1:{bound_port}/assets/{css_name}")
        assert resp_css.status == 200
        assert len(resp_css.read()) > 0

        # Prove loopback server API is reachable
        api_req = urllib.request.Request(
            f"http://127.0.0.1:{bound_port}/api/inventory?token={token}"
        )
        resp_api = urllib.request.urlopen(api_req)
        assert resp_api.status == 200
        inventory_data = json.loads(resp_api.read().decode("utf-8"))
        assert "rows" in inventory_data
        assert isinstance(inventory_data["rows"], list)

    finally:
        if created_servers:
            created_servers[0].shutdown()
        server_thread.join(timeout=3)
        # Restore modules
        for mod_name in list(sys.modules.keys()):
            if mod_name == "skylls" or mod_name.startswith("skylls."):
                sys.modules.pop(mod_name, None)
        sys.modules.update(saved_modules)


    # Exercise the installed console script in its own process. Its HOME and cwd
    # cannot fall back to the source checkout or the operator's shared library.
    child_env = {**os.environ, 'PYTHONPATH': os.pathsep.join([str(env_dir), dependency_site]),
        'PYTHONUNBUFFERED': '1', 'SKYLLS_LIBRARY_DIR': str(tmp_path / 'start-library')}
    installed_cli = env_dir / 'bin' / 'skylls'
    assert installed_cli.is_file()
    help_result = subprocess.run([str(installed_cli), 'start', '--help'], cwd=clean_cwd,
        env=child_env, text=True, capture_output=True, timeout=10)
    assert help_result.returncode == 0
    assert 'browser companion' in help_result.stdout
    assert '--no-open' in help_result.stdout and '--port' in help_result.stdout
    assert 'Ctrl+C' in help_result.stdout
    origin = subprocess.run([sys.executable, '-c', 'import skylls; print(skylls.__file__)'],
        cwd=clean_cwd, env=child_env, text=True, capture_output=True, check=True, timeout=10)
    assert Path(origin.stdout.strip()).is_relative_to(env_dir)
    log_path = tmp_path / 'start-process.log'
    with log_path.open('w') as output:
        child = subprocess.Popen([str(installed_cli), 'start', '--no-open', '--port', '0'],
            cwd=clean_cwd, env=child_env, stdout=output, stderr=output)
        try:
            started_url = None
            for _ in range(100):
                match = re.search(r'http://127[.]0[.]0[.]1:\d+/\?token=[A-Za-z0-9_-]+', log_path.read_text())
                if match:
                    started_url = urllib.parse.urlparse(match.group())
                    break
                assert child.poll() is None, 'Installed start process exited before binding'
                time.sleep(.05)
            assert started_url is not None, 'Installed start did not bind in time'
            base = f'http://127.0.0.1:{started_url.port}'
            with urllib.request.urlopen(base, timeout=5) as response:
                html = response.read().decode()
                assert '<div id="root"></div>' in html
            with urllib.request.urlopen(base + '/assets/' + css_files[0].name, timeout=5) as response:
                assert response.status == 200 and response.read()
            with pytest.raises(urllib.error.HTTPError) as denied:
                urllib.request.urlopen(base + '/api/workspace', timeout=5)
            assert denied.value.code == 401
            start_token = urllib.parse.parse_qs(started_url.query)['token'][0]
            request = urllib.request.Request(base + '/api/workspace', headers={'X-Skylls-Token': start_token})
            with urllib.request.urlopen(request, timeout=5) as response:
                workspace = json.load(response)
            assert workspace['usage_enabled'] is False
            assert isinstance(workspace['rows'], list)
        finally:
            child.terminate()
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill(); child.wait(timeout=5)
        assert child.poll() is not None



def test_no_bare_uvx_skylls_command():
    """The package is not on PyPI; every uvx invocation must use --from git+..."""
    bare = "uvx" + " skylls"
    skip_dirs = {".git", "node_modules", "dist", "build", "__pycache__", ".venv",
                 "tests", ".pytest_cache"}
    offenders = []
    for path in ROOT.rglob("*"):
        if any(part in skip_dirs or part.endswith(".egg-info") for part in path.parts):
            continue
        if not path.is_file() or path.suffix in {".png", ".ico", ".woff", ".woff2", ".map"}:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if bare in text:
            offenders.append(str(path.relative_to(ROOT)))
    assert offenders == []
