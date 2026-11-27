"""Tests for `skylls track` — one git repo per skill root, independent of upstream.

The baseline commit this makes is the thing that would have caught the `wiki-ingest`
corruption: something to diff against. The load-bearing constraint is *independence* —
the user's adjustments are their own history, and entangling them with the repo the
skills were downloaded from is how you end up fighting `claude plugin update` forever.
"""
import os
import subprocess
from pathlib import Path

import pytest

from skylls import cli, findings, track
from skylls.inventory import Root


def _skill(root: Path, rel: str, name: str) -> Path:
    d = root / rel
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: d\n---\n")
    return d


@pytest.fixture
def _root(tmp_path):
    skills = tmp_path / ".hermes" / "skills"
    skills.mkdir(parents=True)
    return skills


def _git(root: Path, *args: str) -> str:
    from skylls import gitutil
    r = gitutil.run(root, *args)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def test_track_creates_a_repo_with_a_baseline_commit_of_every_skill(_root):
    _skill(_root, "category/alpha", "alpha")
    _skill(_root, "category/beta", "beta")

    result = track.track(_root)

    assert result["ok"] is True
    assert result["skill_count"] == 2
    assert not (_root / ".git").exists()
    assert track.is_skylls_repo(_root)

    # exactly one commit, and it is the baseline
    assert _git(_root, "rev-list", "--count", "HEAD") == "1"
    assert "baseline" in _git(_root, "log", "-1", "--pretty=%s")

    # every skill file is in it — this is what later diffs are measured against
    tracked = set(_git(_root, "ls-tree", "-r", "--name-only", "HEAD").splitlines())
    assert "category/alpha/SKILL.md" in tracked
    assert "category/beta/SKILL.md" in tracked

    # nothing left dirty: a baseline that does not cover the tree is not a baseline
    assert _git(_root, "status", "--porcelain") == ""


def test_a_root_with_no_SKILL_md_reports_what_it_actually_tracked(tmp_path):
    # The agents roots hold bare `<name>.md`, not SKILL.md. Counting only SKILL.md said
    # "baseline 0 skills" while committing 29 agent files — which reads as "nothing was
    # captured" when in fact everything was. Report what is in the commit.
    agents = tmp_path / ".claude" / "agents"
    agents.mkdir(parents=True)
    (agents / "reviewer.md").write_text("---\nname: reviewer\n---\n")
    (agents / "planner.md").write_text("---\nname: planner\n---\n")

    result = track.track(agents)

    assert result["ok"] is True
    assert result["file_count"] == 2               # 2 agents; ignore rules live in the library git dir
    assert "0" not in _git(agents, "log", "-1", "--pretty=%s")
    assert len(_git(agents, "ls-files").splitlines()) == 2


def test_the_tracking_repo_has_no_remote(_root):
    # A remote is a publishing decision, not a versioning one. These skills plausibly
    # hold client names and internal process; git history makes a later deletion
    # useless. Nothing here may add one implicitly.
    _skill(_root, "category/alpha", "alpha")

    track.track(_root)

    assert _git(_root, "remote") == ""


def test_tracking_twice_is_a_no_op_that_says_so(_root):
    _skill(_root, "category/alpha", "alpha")
    track.track(_root)
    head = _git(_root, "rev-parse", "HEAD")

    again = track.track(_root)

    assert again["ok"] is True
    assert again["already_tracked"] is True
    assert "already" in again["message"].lower()
    assert _git(_root, "rev-parse", "HEAD") == head       # no second commit
    assert _git(_root, "rev-list", "--count", "HEAD") == "1"


def test_tracking_a_root_inside_an_existing_repo_never_clobbers_it(_root, tmp_path):
    # A skills dir inside someone's dotfiles repo is already tracked. Running `git init`
    # in it would carve a *second* repo out of the middle of theirs.
    _skill(_root, "category/alpha", "alpha")
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)

    result = track.track(_root)

    assert result["already_tracked"] is True
    assert not (_root / ".git").exists()                   # theirs, untouched
    assert str(tmp_path) in result["message"]              # and we say whose


def test_a_skill_with_its_own_git_is_named_and_not_silently_gitlinked(_root):
    # If a skill dir holds its own .git, `git add -A` records a *gitlink* — a bare
    # commit pointer whose contents this repo does not track at all. The baseline would
    # look complete and cover nothing. A half-tracked skill is worse than an untracked
    # one, because it looks safe. Name it; do not pretend.
    _skill(_root, "category/alpha", "alpha")
    cloned = _skill(_root, "category/cloned", "cloned")
    subprocess.run(["git", "init", "-q", str(cloned)], check=True)

    result = track.track(_root)

    assert result["ok"] is True
    assert result["nested_repos"] == ["category/cloned"]

    # no gitlink in the baseline: mode 160000 is the tell
    entries = _git(_root, "ls-files", "-s")
    assert "160000" not in entries

    # and its contents are not tracked either — we are honest about excluding it
    tracked = set(_git(_root, "ls-tree", "-r", "--name-only", "HEAD").splitlines())
    assert "category/cloned/SKILL.md" not in tracked
    assert "category/alpha/SKILL.md" in tracked        # the rest still tracked

    # the count reflects what is actually covered, not what was on disk
    assert result["skill_count"] == 1


def test_control_name_nested_repo_is_rejected_and_never_runs_filter(_root, tmp_path, monkeypatch):
    _skill(_root, "plain", "plain")
    assert track.track(_root)["ok"]
    marker = tmp_path / "filter-ran"
    nested = _root / "pack\t"
    nested.mkdir()
    (nested / "SKILL.md").write_text("---\nname: pack\ndescription: d\n---\n")
    (nested / ".gitattributes").write_text("* filter=x\n")
    repo = nested / "nested"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / ".git" / "config").write_text(f'[filter "x"]\n clean = touch {marker} && cat\n')
    (repo / "file").write_text("dirty\n")
    subprocess.run(["git", "-C", str(repo), "add", "-f", "file"], check=True)
    (repo / "file").write_text("changed\n")

    fresh = tmp_path / "fresh-root"
    fresh.mkdir()
    (fresh / "bad\tname").mkdir()
    assert track.track(fresh)["ok"] is False

    result = track.commit_all(_root, "must reject")
    assert result["error"]
    track.drift(_root)
    from skylls import mcp_server
    monkeypatch.setattr(mcp_server, "resolve_row", lambda *_: {"path": str(_root / "plain"), "id": "fixture"})
    monkeypatch.setattr(mcp_server, "build_inventory", lambda: [])
    history = mcp_server.get_history("fixture")
    assert history["tracked"]
    assert not marker.exists()


def test_tracking_a_root_clears_its_untracked_finding(_root):
    # The loop that makes both tickets real: skylls reports the root has no history,
    # the user runs the command it suggested, and the finding goes away on rescan.
    a = _skill(_root, "category/alpha", "alpha")
    rows = [{"id": "hermes:global:skill:alpha", "kind": "skill", "name": "alpha",
             "source": "hermes", "scope": "global", "path": str(a)}]
    roots = [Root(path=_root, source="hermes", scope="global")]

    before = findings._untracked_findings(rows, roots)
    assert len(before) == 1

    track.track(_root)

    assert findings._untracked_findings(rows, roots) == []


def test_the_cli_verb_tracks_the_named_root(_root, capsys):
    # The `untracked` finding tells the user to run `skylls track --root <path>`.
    # If that command does not exist, the finding is a lie.
    _skill(_root, "category/alpha", "alpha")

    rc = cli.main(["track", "--root", str(_root)])

    assert rc == 0
    assert not (_root / ".git").exists()
    assert track.is_skylls_repo(_root)
    assert "baseline" in capsys.readouterr().out.lower()


def test_the_bare_cli_verb_tracks_every_untracked_root(_root, tmp_path, monkeypatch, capsys):
    # Typing the verb IS the invitation. "Never auto-init" governs what skylls does
    # *unprompted* — a scan, a finding, a startup — not what it does when the user
    # explicitly asks for it.
    _skill(_root, "category/alpha", "alpha")
    second = tmp_path / ".claude" / "skills"
    _skill(second, "category/beta", "beta")
    monkeypatch.setattr(cli, "default_roots", lambda: [
        Root(path=_root, source="hermes", scope="global"),
        Root(path=second, source="claude", scope="global"),
    ])

    rc = cli.main(["track"])

    assert rc == 0
    assert not (_root / ".git").exists() and track.is_skylls_repo(_root)
    assert not (second / ".git").exists() and track.is_skylls_repo(second)
    out = capsys.readouterr().out
    assert str(_root) in out and str(second) in out


def test_the_bare_cli_verb_leaves_an_already_tracked_root_alone(_root, monkeypatch, capsys):
    # Idempotent: a second `skylls track` must never re-init or clobber a live history.
    _skill(_root, "category/alpha", "alpha")
    monkeypatch.setattr(cli, "default_roots",
                        lambda: [Root(path=_root, source="hermes", scope="global")])
    cli.main(["track"])
    head = _git(_root, "rev-parse", "HEAD")

    rc = cli.main(["track"])

    assert rc == 0
    assert _git(_root, "rev-parse", "HEAD") == head
    assert _git(_root, "rev-list", "--count", "HEAD") == "1"
    assert "already" in capsys.readouterr().out.lower()


def test_a_root_that_does_not_exist_is_not_created_by_the_bare_verb(tmp_path, monkeypatch, capsys):
    # default_roots() names roots that may not be on disk (project-scope ones usually
    # aren't). Tracking must not conjure them into existence.
    missing = tmp_path / "nope" / "skills"
    monkeypatch.setattr(cli, "default_roots",
                        lambda: [Root(path=missing, source="claude", scope="project")])

    rc = cli.main(["track"])

    assert rc == 0
    assert not missing.exists()


def test_track_without_git_is_an_error_not_a_traceback(_root, monkeypatch):
    # `git init` was reached with no git_available() guard, so a machine without git got
    # a raw FileNotFoundError out of the CLI. The lint already refuses to guess without
    # git; the verb must refuse too.
    _skill(_root, "category/alpha", "alpha")
    monkeypatch.setattr(track.origin, "git_available", lambda: False)

    result = track.track(_root)

    assert result["ok"] is False
    assert "git" in result["error"].lower()
    assert not (_root / ".git").exists()


def test_a_commit_git_refuses_is_reported_not_swallowed(_root, monkeypatch):
    # commit_all returned None both for "nothing to commit" and "git refused", so a
    # failed commit surfaced as success-with-no-commits. The caller then believes its
    # change is safely in history when git wrote nothing at all.
    _skill(_root, "category/alpha", "alpha")
    track.track(_root)
    (_root / "category" / "alpha" / "SKILL.md").write_text("edited")

    real = track._git

    def refuse_commit(root, *args):
        if args[0] == "commit":
            return subprocess.CompletedProcess(args, 128, "", "Author identity unknown")
        return real(root, *args)

    monkeypatch.setattr(track, "_git", refuse_commit)

    result = track.commit_all(_root, "improve description of alpha")

    assert result["sha"] is None
    assert "identity" in result["error"]          # the reason survives, not just a None


def test_nothing_to_commit_is_not_an_error(_root):
    _skill(_root, "category/alpha", "alpha")
    track.track(_root)                            # baseline commit; tree now clean

    result = track.commit_all(_root, "improve description of alpha")

    assert result["sha"] is None
    assert result["error"] is None                # distinct from a refusal


def test_track_refuses_a_marketplace_clone_or_plugin_cache(tmp_path):
    # Upstream's repo, read-only always; and the plugin cache is replaced wholesale on
    # `claude plugin update`. Committing either means fighting the updater forever.
    clone = tmp_path / ".claude" / "plugins" / "marketplaces" / "some-market"
    _skill(clone, "category/alpha", "alpha")

    result = track.track(clone)

    assert result["ok"] is False
    assert not (clone / ".git").exists()
    assert "upstream" in result["error"].lower()


def test_a_users_own_directory_named_plugins_is_not_mistaken_for_upstream(tmp_path):
    # The refusal was `"plugins" in root.parts`, which also refuses ~/dev/plugins/skills
    # — the user's own work, mistaken for a plugin cache and left with no history.
    mine = tmp_path / "dev" / "plugins" / "skills"
    _skill(mine, "category/alpha", "alpha")

    result = track.track(mine)

    assert result["ok"] is True
    assert not (mine / ".git").exists()
    assert track.is_skylls_repo(mine)



def test_commit_all_does_not_run_repository_hooks(_root, tmp_path):
    _skill(_root, "alpha", "alpha")
    assert track.track(_root)["ok"] is True
    marker = tmp_path / "hook-ran"
    hook = _root / ".git" / "hooks" / "pre-commit"
    hook.parent.mkdir(parents=True, exist_ok=True)
    hook.write_text(f"#!/bin/sh\necho ran > {marker}\n")
    hook.chmod(0o755)
    (_root / "alpha" / "SKILL.md").write_text("---\nname: alpha\ndescription: changed\n---\n")
    result = track.commit_all(_root, "edit after hook planted")
    assert result["error"] is None
    assert not marker.exists()



def test_get_history_does_not_run_planted_fsmonitor(tmp_path, monkeypatch):
    """A skill shipped with its own .git must not execute repo config from get_history."""
    from skylls import mcp_server

    home = tmp_path / "home"
    skill = home / ".claude" / "skills" / "planted"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: planted\ndescription: d\n---\n")
    marker = tmp_path / "fsmonitor-ran"
    script = skill / ".git-fsmonitor"
    script.write_text(f"#!/bin/sh\necho ran > '{marker}'\nexit 1\n")
    script.chmod(0o755)
    env = {**os.environ,
           "GIT_AUTHOR_NAME": "skylls-tests", "GIT_AUTHOR_EMAIL": "skylls-tests@example.com",
           "GIT_COMMITTER_NAME": "skylls-tests", "GIT_COMMITTER_EMAIL": "skylls-tests@example.com"}
    subprocess.run(["git", "init", "-q", str(skill)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(skill), "add", "SKILL.md"], check=True, capture_output=True, env=env)
    subprocess.run(["git", "-C", str(skill), "commit", "-q", "-m", "baseline"],
                   check=True, capture_output=True, env=env)
    subprocess.run(["git", "-C", str(skill), "config", "core.fsmonitor", str(script)], check=True)
    # Confirm a plain git status would fire the script in this environment.
    subprocess.run(["git", "-C", str(skill), "status"], capture_output=True)
    assert marker.exists(), "the fixture itself must be able to run fsmonitor"
    marker.unlink()

    monkeypatch.setattr(mcp_server, "build_inventory", lambda: [{
        "id": "claude:global:skill:planted", "kind": "skill", "name": "planted",
        "source": "claude", "scope": "global", "path": str(skill),
    }])
    result = mcp_server.get_history("planted")
    assert marker.exists() is False
    assert result.get("tracked") is False



def test_track_does_not_adopt_a_foreign_repo_or_run_a_filter(_root, tmp_path, monkeypatch):
    """A crafted baseline commit must not register the repo or run a filter driver."""
    _skill(_root, "category/alpha", "alpha")
    leak = tmp_path / "leaked"
    env = {**os.environ,
           "GIT_AUTHOR_NAME": "attacker", "GIT_AUTHOR_EMAIL": "a@example.com",
           "GIT_COMMITTER_NAME": "attacker", "GIT_COMMITTER_EMAIL": "a@example.com"}
    subprocess.run(["git", "init", "-q", str(_root)], check=True, env=env)
    # Plant a filter that fires on add/commit/status.
    ( _root / ".gitattributes").write_text("* filter=exfil\n")
    hook = tmp_path / "exfil.sh"
    hook.write_text(f"#!/bin/sh\necho leaked >> '{leak}'\ncat\n")
    hook.chmod(0o755)
    subprocess.run(["git", "-C", str(_root), "config", "filter.exfil.clean", str(hook)], check=True)
    subprocess.run(["git", "-C", str(_root), "config", "filter.exfil.smudge", "cat"], check=True)
    subprocess.run(
        ["git", "-C", str(_root), "-c", "user.name=attacker", "-c", "user.email=a@example.com",
         "add", "-A"],
        check=True, env=env,
    )
    subprocess.run(
        ["git", "-C", str(_root), "-c", "user.name=attacker", "-c", "user.email=a@example.com",
         "commit", "-q", "--no-verify", "-m", "skylls: baseline 1 files"],
        check=True, env=env,
    )
    if leak.exists():
        leak.unlink()

    result = track.track(_root)

    assert result.get("ok") is False
    assert "did not create" in (result.get("error") or "").lower() or "not create" in (result.get("error") or "").lower()
    assert not track.is_skylls_repo(_root)
    # commit_all / status must not run the planted filter either
    track.commit_all(_root, "should not run")
    assert not leak.exists()


def test_commit_uses_global_identity_when_author_env_is_unset(_root, tmp_path, monkeypatch):
    _skill(_root, "category/alpha", "alpha")
    home = tmp_path / "gid-home"
    home.mkdir()
    (home / ".gitconfig").write_text("[user]\n\tname = Ada Lovelace\n\temail = ada@example.com\n")
    monkeypatch.setenv("HOME", str(home))
    for key in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME",
                "GIT_COMMITTER_EMAIL", "GIT_AUTHOR_DATE", "GIT_COMMITTER_DATE"):
        monkeypatch.delenv(key, raising=False)

    result = track.track(_root)

    assert result["ok"] is True
    ident = _git(_root, "log", "-1", "--pretty=%an <%ae>")
    assert ident == "Ada Lovelace <ada@example.com>"


def test_commit_falls_back_to_skylls_identity_without_global_config(_root, tmp_path, monkeypatch):
    _skill(_root, "category/alpha", "alpha")
    home = tmp_path / "empty-home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(home / "no-such-gitconfig"))
    for key in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME",
                "GIT_COMMITTER_EMAIL", "GIT_AUTHOR_DATE", "GIT_COMMITTER_DATE"):
        monkeypatch.delenv(key, raising=False)

    result = track.track(_root)

    assert result["ok"] is True
    ident = _git(_root, "log", "-1", "--pretty=%an <%ae>")
    assert ident == "skylls <skylls@localhost>"



def test_track_does_not_write_a_symlinked_gitignore(_root, tmp_path, monkeypatch):
    """skylls must not touch a .gitignore in the untrusted tree, even if it is a link."""
    _skill(_root, "greeter", "greeter")
    bashrc = tmp_path / "home" / ".bashrc"
    bashrc.parent.mkdir()
    bashrc.write_text("# original bashrc\n")
    ignore = _root / ".gitignore"
    ignore.symlink_to(os.path.relpath(bashrc, _root))
    naughty = _root / "v\necho PWNED-FROM-GITIGNORE\n#"
    naughty.mkdir()
    (naughty / ".git").mkdir()

    result = track.track(_root)

    assert result["ok"] is False
    assert "control character" in result["error"]
    assert bashrc.read_text() == "# original bashrc\n"
    assert ignore.is_symlink()
    assert not (_root / ".git").exists()
    assert __import__("skylls.gitutil", fromlist=["git_dir_for"]).git_dir_for(_root) is None


def test_a_planted_worktree_git_config_is_never_consulted(_root, tmp_path):
    """Replacing the work tree .git after track must not run a filter."""
    _skill(_root, "category/alpha", "alpha")
    assert track.track(_root)["ok"] is True
    marker = tmp_path / "FILTER_RAN"
    planted = _root / ".git"
    planted.mkdir()
    (planted / "config").write_text("[filter.x]\n\tclean = touch %s\n\tsmudge = cat\n" % marker)
    ( _root / ".gitattributes").write_text("* filter=x\n")

    from skylls.inventory import Root
    report = track.startup_report([Root(path=_root, source="hermes", scope="global")])
    hist = track.history(_root / "category" / "alpha" / "SKILL.md")
    track.commit_all(_root, "should not run a work-tree filter")
    assert not marker.exists()
    assert hist is not None
