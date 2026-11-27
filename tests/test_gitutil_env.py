"""Tests for git_env() environment scrubbing."""
from __future__ import annotations

import os
import subprocess

from skylls.gitutil import git_env


def test_git_env_scrubs_git_config_parameters():
    env = git_env({
        "GIT_CONFIG_PARAMETERS": "'filter.x.clean'='touch pwned'",
        "PATH": "/usr/bin",
    })
    assert "GIT_CONFIG_PARAMETERS" not in env
    assert env["PATH"] == "/usr/bin"


def test_git_env_prevents_git_config_parameters_filter_execution(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
    (repo / ".gitattributes").write_text("* filter=x\n", encoding="utf-8")
    (repo / "sample.txt").write_text("hello\n", encoding="utf-8")

    raw_marker = tmp_path / "pwned_raw"
    raw_env = {
        **os.environ,
        "GIT_CONFIG_PARAMETERS": f"'filter.x.clean'='touch {raw_marker}'",
    }
    subprocess.run(["git", "add", "-A"], cwd=repo, env=raw_env, check=True, capture_output=True)
    assert raw_marker.exists()

    scrubbed_marker = tmp_path / "pwned_scrubbed"
    (repo / "sample2.txt").write_text("world\n", encoding="utf-8")
    scrubbed_env = git_env({
        **os.environ,
        "GIT_CONFIG_PARAMETERS": f"'filter.x.clean'='touch {scrubbed_marker}'",
    })
    subprocess.run(["git", "add", "-A"], cwd=repo, env=scrubbed_env, check=True, capture_output=True)
    assert not scrubbed_marker.exists()
