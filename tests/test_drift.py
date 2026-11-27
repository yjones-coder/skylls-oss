"""Tests for commit-around-every-change (ticket 03).

The `wiki-ingest` case in one line: something edited a skill, it was not skylls, and
nobody found out for weeks. On a tracked root that edit is an uncommitted change — so
skylls can *see* it. Seeing it is the whole feature.

The hard rule here is that a scan is a read. It reports drift; it never commits it away.
"""
import subprocess
from pathlib import Path

import pytest

from skylls import track


def _skill(root: Path, rel: str, name: str, body: str = "d") -> Path:
    d = root / rel
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {body}\n---\n")
    return d


def _git(root: Path, *args: str) -> str:
    from skylls import gitutil
    r = gitutil.run(root, *args)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.fixture
def _tracked(tmp_path):
    """A skill root with a baseline commit — the state after `skylls track`."""
    root = tmp_path / ".hermes" / "skills"
    root.mkdir(parents=True)
    _skill(root, "category/alpha", "alpha")
    track.track(root)
    return root


def test_an_external_edit_to_a_tracked_root_is_reported_as_drift(_tracked):
    # Exactly the wiki-ingest shape: an automated edit corrupts a skill, and skylls
    # is not the thing that made it. On a tracked root it cannot hide.
    (_tracked / "category" / "alpha" / "SKILL.md").write_text("corrupted by something")

    d = track.drift(_tracked)

    assert d["dirty"] is True
    assert d["files"] == ["category/alpha/SKILL.md"]


def test_a_clean_tracked_root_reports_no_drift(_tracked):
    d = track.drift(_tracked)

    assert d["dirty"] is False
    assert d["files"] == []


def test_reporting_drift_never_commits_it_away(_tracked):
    # A scan is a read. If it quietly committed the drift, the one signal that would
    # have caught wiki-ingest is destroyed by the act of looking for it.
    (_tracked / "category" / "alpha" / "SKILL.md").write_text("corrupted by something")
    head = _git(_tracked, "rev-parse", "HEAD")

    track.drift(_tracked)

    assert _git(_tracked, "rev-parse", "HEAD") == head        # no new commit
    assert _git(_tracked, "status", "--porcelain") != ""      # still dirty, still visible


@pytest.fixture
def _mcp(tmp_path, monkeypatch):
    """The MCP tools, with the path guard and snapshot store pointed at tmp.

    `snapshot_files` re-arms the guard on the *real* home dirs every call (that is the
    point of it), so the fixture pins it to the tmp roots instead.
    """
    from skylls import mcp_server, path_guard, snapshot

    def _configure(roots):
        path_guard.configure(list(roots))
        monkeypatch.setattr(path_guard, "configure_defaults", lambda: None)
        store = snapshot.SnapshotStore(tmp_path / "snapshots")
        monkeypatch.setattr(mcp_server, "_snapshots", lambda: store)
        return mcp_server

    return _configure


def test_snapshot_before_an_edit_commits_the_pre_state_of_a_tracked_root(_tracked, _mcp):
    # An agent is about to edit. Whatever is uncommitted right now was put there by
    # something *else* — commit it first, so the agent's edit lands as its own diff
    # instead of being smeared together with an external change nobody has seen.
    m = _mcp([_tracked])
    skill = _tracked / "category" / "alpha" / "SKILL.md"
    skill.write_text("edited by something that was not skylls")

    result = m.snapshot_files([str(skill)], provenance="merge")

    assert result["ok"] is True
    assert _git(_tracked, "status", "--porcelain") == ""      # pre-state captured
    assert "external" in _git(_tracked, "log", "-1", "--pretty=%s")


def test_a_merge_edit_on_a_tracked_root_lands_as_a_commit_naming_the_verb(_tracked, _mcp):
    m = _mcp([_tracked])
    skill = _tracked / "category" / "alpha" / "SKILL.md"

    txn = m.snapshot_files([str(skill)], provenance="merge")["txn_id"]   # before
    skill.write_text("---\nname: alpha\ndescription: merged\n---\n")   # the agent edits
    result = m.commit_change(txn, "merge beta into alpha")                # after

    assert result["ok"] is True
    assert _git(_tracked, "log", "-1", "--pretty=%s") == "skylls: merge beta into alpha"
    assert _git(_tracked, "status", "--porcelain") == ""


def test_commit_change_reports_a_commit_git_refused(_tracked, _mcp, monkeypatch):
    # The lie this closes: {"ok": True, "commits": []} when git wrote nothing.
    m = _mcp([_tracked])
    skill = _tracked / "category" / "alpha" / "SKILL.md"
    txn = m.snapshot_files([str(skill)], provenance="improve")["txn_id"]
    skill.write_text("---\nname: alpha\ndescription: improved\n---\n")

    real = track._git

    def refuse_commit(root, *args):
        if args[0] == "commit":
            return subprocess.CompletedProcess(args, 128, "", "Author identity unknown")
        return real(root, *args)

    monkeypatch.setattr(track, "_git", refuse_commit)

    result = m.commit_change(txn, "improve description of alpha")

    assert result["ok"] is False
    assert "identity" in result["errors"][0]["error"]
    assert result["commits"] == []


def test_a_clean_tracked_root_gains_no_commit_from_being_snapshotted(_tracked, _mcp):
    m = _mcp([_tracked])
    skill = _tracked / "category" / "alpha" / "SKILL.md"
    head = _git(_tracked, "rev-parse", "HEAD")

    m.snapshot_files([str(skill)], provenance="improve")

    assert _git(_tracked, "rev-parse", "HEAD") == head        # nothing to commit
    assert _git(_tracked, "rev-list", "--count", "HEAD") == "1"


def test_undo_restores_on_a_tracked_root(_tracked, _mcp):
    m = _mcp([_tracked])
    skill = _tracked / "category" / "alpha" / "SKILL.md"
    before = skill.read_text()

    txn = m.snapshot_files([str(skill)], provenance="improve")["txn_id"]
    skill.write_text("regrettable")
    m.undo(txn)

    assert skill.read_text() == before


def test_an_untracked_root_behaves_exactly_as_it_does_today(tmp_path, _mcp):
    # 100% of pools. Snapshot only, no git calls, no crash — undo must still work.
    root = tmp_path / "untracked"
    _skill(root, "category/alpha", "alpha")
    m = _mcp([root])
    skill = root / "category" / "alpha" / "SKILL.md"
    before = skill.read_text()

    txn = m.snapshot_files([str(skill)], provenance="improve")["txn_id"]
    skill.write_text("regrettable")
    result = m.commit_change(txn, "improve description of alpha")
    m.undo(txn)

    assert skill.read_text() == before
    assert result["commits"] == []        # nowhere to commit, and it says so
    assert not (root / ".git").exists()   # and it did NOT helpfully create a repo


def test_startup_reports_drift_with_the_file_list(_tracked, tmp_path):
    # "Something edited your skills and it was not skylls" is the signal that would have
    # caught wiki-ingest. It is worth nothing if the user is not told at startup.
    from skylls.inventory import Root

    (_tracked / "category" / "alpha" / "SKILL.md").write_text("spliced")
    untracked = tmp_path / "untracked"
    _skill(untracked, "category/beta", "beta")
    roots = [Root(path=_tracked, source="hermes", scope="global"),
             Root(path=untracked, source="claude", scope="global")]

    lines = track.startup_report(roots)

    assert any(str(_tracked) in ln for ln in lines)
    assert any("category/alpha/SKILL.md" in ln for ln in lines)   # the file list
    assert not any(str(untracked) in ln for ln in lines)          # untracked: not drift


def test_startup_says_nothing_when_every_tracked_root_is_clean(_tracked):
    from skylls.inventory import Root

    assert track.startup_report([Root(path=_tracked, source="hermes", scope="global")]) == []


def test_drift_on_an_untracked_root_is_not_an_error(tmp_path):
    # 100% of pools today. It must not crash and must not claim to know anything.
    root = tmp_path / "untracked"
    _skill(root, "category/alpha", "alpha")

    d = track.drift(root)

    assert d["tracked"] is False
    assert d["dirty"] is False
