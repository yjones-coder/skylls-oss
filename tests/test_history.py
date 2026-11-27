"""Tests for `get_history` / `revert` (ticket 04) — the payoff.

This is the pair that would have turned the `wiki-ingest` repair from an archaeology
expedition into `git log -p` + `git revert`: see what happened to a skill, and put it
back — for ANY change, not just the ones skylls made.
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
    root = tmp_path / ".hermes" / "skills"
    root.mkdir(parents=True)
    _skill(root, "category/alpha", "alpha")
    _skill(root, "category/beta", "beta")
    track.track(root)
    return root


@pytest.fixture
def _mcp(tmp_path, monkeypatch):
    """MCP tools with the path guard, snapshot store and inventory pointed at tmp."""
    from skylls import mcp_server, path_guard, snapshot

    def _configure(roots, rows):
        path_guard.configure(list(roots))
        monkeypatch.setattr(path_guard, "configure_defaults", lambda: None)
        store = snapshot.SnapshotStore(tmp_path / "snapshots")
        monkeypatch.setattr(mcp_server, "_snapshots", lambda: store)
        monkeypatch.setattr(mcp_server, "build_inventory", lambda: rows)
        return mcp_server

    return _configure


def _rows(root: Path, *names: str):
    return [{"id": f"hermes:global:skill:{n}", "kind": "skill", "name": n,
             "source": "hermes", "scope": "global", "path": str(root / "category" / n)}
            for n in names]


def test_get_history_lists_commits_newest_first_with_sha_date_message_delta(_tracked, _mcp):
    m = _mcp([_tracked], _rows(_tracked, "alpha", "beta"))
    skill = _tracked / "category" / "alpha" / "SKILL.md"
    skill.write_text("---\nname: alpha\ndescription: revised\n---\n")
    track.commit_all(_tracked, "improve description of alpha")

    result = m.get_history("hermes:global:skill:alpha")

    assert result["tracked"] is True
    commits = result["commits"]
    assert len(commits) == 2                                    # baseline + the improve
    assert commits[0]["message"] == "skylls: improve description of alpha"  # newest first
    assert "baseline" in commits[1]["message"]
    assert len(commits[0]["sha"]) == 40
    assert commits[0]["date"]
    assert commits[0]["added"] == 1 and commits[0]["deleted"] == 1


def test_get_history_only_reports_commits_touching_that_skill(_tracked, _mcp):
    m = _mcp([_tracked], _rows(_tracked, "alpha", "beta"))
    (_tracked / "category" / "beta" / "SKILL.md").write_text("beta moved on")
    track.commit_all(_tracked, "improve description of beta")

    result = m.get_history("hermes:global:skill:alpha")

    assert len(result["commits"]) == 1                          # alpha only saw baseline
    assert "baseline" in result["commits"][0]["message"]


def test_revert_restores_the_file_and_the_revert_is_itself_undoable(_tracked, _mcp):
    m = _mcp([_tracked], _rows(_tracked, "alpha", "beta"))
    skill = _tracked / "category" / "alpha" / "SKILL.md"
    baseline_text = skill.read_text()
    baseline_sha = _git(_tracked, "rev-parse", "HEAD")

    skill.write_text("---\nname: alpha\ndescription: regrettable\n---\n")
    track.commit_all(_tracked, "improve description of alpha")
    regrettable = skill.read_text()

    result = m.revert("hermes:global:skill:alpha", baseline_sha)

    assert result["ok"] is True
    assert skill.read_text() == baseline_text          # back to the baseline

    # a revert is destructive, so it goes through snapshot + undo like any other verb
    m.undo(result["txn_id"])
    assert skill.read_text() == regrettable


def test_revert_restores_bundled_resources_not_just_skill_md(_tracked, _mcp):
    # A skill is a directory, not a file. Reverting SKILL.md while leaving a corrupted
    # references/ or scripts/ behind is a *partial* restore — which looks safe and is
    # not, the exact failure mode this whole feature exists to prevent.
    m = _mcp([_tracked], _rows(_tracked, "alpha", "beta"))
    alpha = _tracked / "category" / "alpha"
    (alpha / "references").mkdir()
    (alpha / "references" / "guide.md").write_text("the good guide")
    track.commit_all(_tracked, "add the guide")
    good_sha = _git(_tracked, "rev-parse", "HEAD")

    (alpha / "SKILL.md").write_text("corrupted skill")
    (alpha / "references" / "guide.md").write_text("corrupted guide")
    track.commit_all(_tracked, "an automated edit nobody reviewed")

    result = m.revert("hermes:global:skill:alpha", good_sha)

    assert result["ok"] is True
    assert (alpha / "references" / "guide.md").read_text() == "the good guide"
    assert "corrupted" not in (alpha / "SKILL.md").read_text()

    m.undo(result["txn_id"])                                  # and it is still undoable
    assert (alpha / "references" / "guide.md").read_text() == "corrupted guide"


def test_revert_removes_a_file_the_bad_commit_added(_tracked, _mcp):
    # Restoring the files that existed at `commit` is not enough: a file the bad commit
    # *introduced* would survive the revert and leave the skill in a state that never
    # existed. Undo must still put it back.
    m = _mcp([_tracked], _rows(_tracked, "alpha", "beta"))
    alpha = _tracked / "category" / "alpha"
    good_sha = _git(_tracked, "rev-parse", "HEAD")

    (alpha / "spliced.md").write_text("injected by the automated edit")
    track.commit_all(_tracked, "an automated edit nobody reviewed")

    result = m.revert("hermes:global:skill:alpha", good_sha)

    assert not (alpha / "spliced.md").exists()                # gone
    assert (alpha / "SKILL.md").exists()                      # the real skill survives

    m.undo(result["txn_id"])
    assert (alpha / "spliced.md").read_text() == "injected by the automated edit"


def test_revert_touches_only_the_named_skills_files(_tracked, _mcp):
    m = _mcp([_tracked], _rows(_tracked, "alpha", "beta"))
    alpha = _tracked / "category" / "alpha" / "SKILL.md"
    beta = _tracked / "category" / "beta" / "SKILL.md"
    baseline_sha = _git(_tracked, "rev-parse", "HEAD")

    alpha.write_text("alpha changed")
    beta.write_text("beta changed")
    track.commit_all(_tracked, "improve both")

    m.revert("hermes:global:skill:alpha", baseline_sha)

    assert "alpha changed" not in alpha.read_text()    # reverted
    assert beta.read_text() == "beta changed"          # untouched — not a tree checkout


def test_an_ambiguous_name_errors_with_the_candidates_and_an_id_resolves(_tracked, _mcp):
    # stage_update shipped with this bug: a bare name silently picked one of three
    # `cloudflare` rows and reviewed the wrong copy. A verb that *writes* must not.
    dupe = _tracked / "other" / "alpha"
    dupe.mkdir(parents=True)
    (dupe / "SKILL.md").write_text("---\nname: alpha\ndescription: other\n---\n")
    rows = _rows(_tracked, "alpha", "beta") + [
        {"id": "claude:global:skill:alpha", "kind": "skill", "name": "alpha",
         "source": "claude", "scope": "global", "path": str(dupe)}]
    m = _mcp([_tracked], rows)
    sha = _git(_tracked, "rev-parse", "HEAD")

    ambiguous = m.revert("alpha", sha)
    assert "error" in ambiguous
    assert {c["id"] for c in ambiguous["candidates"]} == {
        "hermes:global:skill:alpha", "claude:global:skill:alpha"}

    assert m.revert("hermes:global:skill:alpha", sha)["ok"] is True   # an id resolves


def test_the_wiki_ingest_splice_is_visible_and_undone_without_anyone_committing_it(
    _tracked, _mcp
):
    # The corruption that justifies this whole feature, reproduced HONESTLY: a real
    # external edit is *uncommitted*. Nothing commits it on skylls's behalf — so a
    # `git log` alone cannot see it, and an earlier version of this test only passed
    # because the test itself called commit_all() to fabricate the commit.
    m = _mcp([_tracked], _rows(_tracked, "alpha", "beta"))
    skill = _tracked / "category" / "alpha" / "SKILL.md"
    good = '---\nname: alpha\ndescription: d\n---\n\n```json\n{"manifest": true}\n```\n'
    skill.write_text(good)
    track.commit_all(_tracked, "write the manifest example")
    good_sha = _git(_tracked, "rev-parse", "HEAD")

    skill.write_text('---\nname: alpha\ndescription: d\n---\n\n```json\n{"manifest": '
                     '\n## Spliced Section\nduplicated paragraph\n')   # fence never closed

    # visible BEFORE anything commits it: an uncommitted change is still "what happened
    # to this skill", and reporting only committed history would hide the live corruption
    before = m.get_history("hermes:global:skill:alpha")
    assert before["uncommitted"] == ["category/alpha/SKILL.md"]

    result = m.revert("hermes:global:skill:alpha", good_sha)

    assert skill.read_text() == good
    assert skill.read_text().count("```") == 2         # the fence is closed again

    after = m.get_history("hermes:global:skill:alpha")
    messages = [c["message"] for c in after["commits"]]
    # the corrupting edit ENTERED history rather than being erased by the checkout...
    assert any("external" in msg for msg in messages), messages
    # ...and so did the repair
    assert any("revert" in msg for msg in messages), messages

    # tree left clean, so the next startup does not blame skylls for its own revert
    assert track.drift(_tracked)["dirty"] is False
    assert after["uncommitted"] == []


def test_revert_returns_a_txn_id_even_when_git_cannot_restore(_tracked, _mcp, monkeypatch):
    # revert deletes the files a bad commit added BEFORE restoring. If the restore then
    # fails and we return no txn_id, the caller is left with deleted files and no handle
    # to undo them. Every path that has taken a snapshot must hand back its txn_id.
    m = _mcp([_tracked], _rows(_tracked, "alpha", "beta"))
    alpha = _tracked / "category" / "alpha"
    good_sha = _git(_tracked, "rev-parse", "HEAD")
    (alpha / "spliced.md").write_text("injected by the automated edit")
    track.commit_all(_tracked, "an automated edit nobody reviewed")

    monkeypatch.setattr(track, "restore_dir", lambda *a, **k: False)   # git gives up

    result = m.revert("hermes:global:skill:alpha", good_sha)

    assert result["ok"] is False
    assert result["txn_id"]                            # the handle survives the failure
    assert not (alpha / "spliced.md").exists()         # files really were deleted

    m.undo(result["txn_id"])
    assert (alpha / "spliced.md").read_text() == "injected by the automated edit"


def test_an_unknown_commit_is_not_reported_as_a_missing_skill(_tracked, _mcp):
    # `git ls-tree` exits non-zero for a sha that does not exist, which read as "the
    # skill was not in that commit" — sending the user hunting for a skill problem when
    # they actually typo'd the sha.
    m = _mcp([_tracked], _rows(_tracked, "alpha", "beta"))

    result = m.revert("hermes:global:skill:alpha", "deadbeefdeadbeefdeadbeefdeadbeef")

    assert result["ok"] is False
    assert "deadbeef" in result["error"]
    assert "no such commit" in result["error"].lower()
    assert "does not exist at" not in result["error"]


def test_a_duplicate_id_is_ambiguous_rather_than_a_coin_toss(_tracked, _mcp):
    # The extraction of resolve_row() changed this: the original folded exact-id matches
    # into the ambiguity check, so two rows sharing an id errored. Returning the first
    # silently picks one — the very thing the function exists to prevent.
    from skylls.update import resolve_row

    rows = _rows(_tracked, "alpha") + _rows(_tracked, "alpha")   # same id twice

    result = resolve_row("hermes:global:skill:alpha", rows)

    assert "error" in result
    assert len(result["candidates"]) == 2


def test_revert_on_an_untracked_root_refuses_rather_than_guessing(tmp_path, _mcp):
    root = tmp_path / "untracked"
    _skill(root, "category/alpha", "alpha")
    m = _mcp([root], _rows(root, "alpha"))

    result = m.revert("hermes:global:skill:alpha", "HEAD")

    assert result["ok"] is False
    assert "skylls track" in result["error"]


def test_get_history_on_an_untracked_root_says_so_rather_than_returning_nothing(
    tmp_path, _mcp
):
    # An empty list reads as "nothing ever happened to this skill" — a lie. And falling
    # back to the snapshot store would be worse: it only knows what skylls itself did,
    # so presenting it as "the history" is the same lie of omission that hid wiki-ingest.
    root = tmp_path / "untracked"
    _skill(root, "category/alpha", "alpha")
    m = _mcp([root], _rows(root, "alpha"))

    result = m.get_history("hermes:global:skill:alpha")

    assert result["tracked"] is False
    assert result["commits"] == []
    assert "skylls track" in result["detail"]
