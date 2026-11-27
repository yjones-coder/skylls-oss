"""Tests for skylls.usage + the rewritten PostToolUse hook."""
import importlib.util
import json
from pathlib import Path

import pytest

from skylls import usage


@pytest.fixture(autouse=True)
def _hermetic(tmp_path, monkeypatch):
    monkeypatch.setattr(usage, "CACHE_DIR", tmp_path / ".skylls_cache")


def _write_transcript(root: Path, session: str, skill: str) -> Path:
    proj = root / "demo"
    proj.mkdir(parents=True, exist_ok=True)
    firing = {
        "type": "assistant", "sessionId": session, "cwd": str(proj),
        "timestamp": "2026-07-11T10:00:00Z",
        "message": {"content": [
            {"type": "text", "text": "should be ignored"},
            {"type": "tool_use", "name": "Skill", "input": {"skill": skill}},
        ]},
    }
    (proj / f"{session}.jsonl").write_text(json.dumps(firing) + "\n")
    return root


def test_default_off_mines_nothing(tmp_path):
    root = _write_transcript(tmp_path / "projects", "s1", "tdd")
    assert not usage.is_enabled()
    assert usage.mine_transcripts(root) == 0
    assert usage.usage_counts() == {}


def test_opt_in_mines_firings_and_is_idempotent(tmp_path):
    root = _write_transcript(tmp_path / "projects", "s1", "tdd")
    usage.enable()
    assert usage.mine_transcripts(root) == 1
    assert usage.mine_transcripts(root) == 0  # re-mine adds nothing
    assert usage.usage_counts() == {"tdd": 1}


def test_derived_aggregates_only(tmp_path):
    usage.enable()
    usage.record_event("tdd", "s1", "demo")
    usage.record_event("tdd", "s2", "demo")
    counts = usage.usage_counts()
    assert counts == {"tdd": 2}
    assert usage.usage_for("tdd")["sessions"] == 2


def test_hook_records_from_stdin_payload(tmp_path):
    """The rewritten hook, fed a representative PostToolUse JSON, records a row
    (the old env-var path recorded none)."""
    usage.enable()
    hook_path = Path(__file__).resolve().parent.parent / "hooks" / "post_tool_use.py"
    spec = importlib.util.spec_from_file_location("post_tool_use", hook_path)
    hook = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hook)

    hook._handle({
        "hook_event_name": "PostToolUse", "tool_name": "Skill",
        "tool_input": {"skill": "diagnosing-bugs", "args": "x"},
        "session_id": "sess-9", "cwd": "/home/u/projects/myapp",
    })
    assert usage.usage_counts() == {"diagnosing-bugs": 1}


def test_hook_ignores_non_skill_tools(tmp_path):
    usage.enable()
    hook_path = Path(__file__).resolve().parent.parent / "hooks" / "post_tool_use.py"
    spec = importlib.util.spec_from_file_location("post_tool_use2", hook_path)
    hook = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hook)
    hook._handle({"tool_name": "Bash", "tool_input": {"command": "ls"}, "session_id": "s"})
    assert usage.usage_counts() == {}


def test_inventory_rows_carry_usage_count(tmp_path, monkeypatch):
    from skylls.inventory import Root, build_inventory
    skills = tmp_path / ".claude" / "skills" / "tdd"
    skills.mkdir(parents=True)
    (skills / "SKILL.md").write_text("---\nname: tdd\ndescription: d\n---\n")
    usage.enable()
    usage.record_event("tdd", "s1", "demo")
    rows = build_inventory(
        [Root(tmp_path / ".claude" / "skills", "claude", "global")],
        include_plugins=False, include_configs=False,
    )
    assert rows[0]["usage_count"] == 1
