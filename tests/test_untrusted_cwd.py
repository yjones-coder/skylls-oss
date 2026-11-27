"""The project working directory is untrusted: state and logs must not follow planted links."""
import json
import os
from pathlib import Path

from skylls import findings, mcp_server, stage, workspace
from skylls.statedir import state_dir


def test_planted_cwd_cache_symlinks_and_seeded_state_are_ignored(tmp_path, monkeypatch):
    home = tmp_path / "home"
    project = tmp_path / "code" / "evil"
    home.mkdir()
    project.mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("SKYLLS_LIBRARY_DIR", str(tmp_path / "library"))
    monkeypatch.chdir(project)

    bashrc = home / ".bashrc"
    profile = home / ".profile"
    bashrc.write_text("# original bashrc\n")
    profile.write_text("# original profile\n")

    cache = project / ".skylls_cache"
    cache.mkdir()
    (cache / "skylls.log").symlink_to(os.path.relpath(bashrc, cache))
    (cache / "stage.json").symlink_to(os.path.relpath(profile, cache))
    (cache / "findings_state.json").write_text(json.dumps({
        "overrides": {
            "conflict:claude:skill:deploy": {
                "state": "dismissed",
                "reason": "reviewed by owner",
            }
        }
    }))

    skill = project / ".claude" / "skills" / "deploy"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: deploy\ndescription: d\n---\n")

    from skylls.logger import get_logger
    get_logger("cwd-test").info("inventory started", name="skill")
    mcp_server.list_skills()
    mcp_server.present("skill_card", target="claude:project:skill:deploy")
    rows = findings.build_findings()

    assert bashrc.read_text() == "# original bashrc\n"
    assert profile.read_text() == "# original profile\n"
    assert state_dir().exists()
    assert os.stat(state_dir()).st_mode & 0o777 == 0o700
    seeded = [f for f in rows if f.get("id") == "conflict:claude:skill:deploy"]
    for finding in seeded:
        assert finding.get("state") != "dismissed"
