"""Tests for stage_update — the three-way review that never writes.

Real git history in tmp_path. The core claim is that the base is found by *content*,
not assumed from the install record, so a fake git would test nothing.
"""
import json
import subprocess
from pathlib import Path

import pytest

from skylls import update

SKILL = "---\nname: widget\ndescription: d\n---\n\n{body}\n"


def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True,
                   capture_output=True, text=True)


def _commit(repo, msg):
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-m", msg)


class Up:
    def __init__(self, plugin_root: Path, clone: Path):
        self.root = plugin_root
        self.clone = clone

    def publish(self, body):
        f = self.clone / "skills" / "widget" / "SKILL.md"
        f.write_text(SKILL.format(body=body))
        _commit(self.clone, body)
        return self.head()

    def head(self):
        return subprocess.run(["git", "-C", str(self.clone), "rev-parse", "HEAD"],
                              capture_output=True, text=True).stdout.strip()

    def installed_at(self, sha):
        """Record that the plugin was installed from *sha*."""
        (self.root / "installed_plugins.json").write_text(json.dumps({
            "version": 2,
            "plugins": {"myplugin@mkt": [
                {"scope": "user", "version": "1.0.0", "gitCommitSha": sha},
            ]},
        }))


@pytest.fixture
def up(tmp_path):
    root = tmp_path / "plugins"
    clone = root / "marketplaces" / "mkt"
    (clone / "skills" / "widget").mkdir(parents=True)
    _git(clone, "init", "-q")
    u = Up(root, clone)
    first = u.publish("v1")
    u.installed_at(first)
    return u


def _rows(tmp_path, body):
    d = tmp_path / "local" / "widget"
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(SKILL.format(body=body))
    return [{"id": "claude:global:skill:widget", "kind": "skill", "name": "widget",
             "source": "claude", "scope": "global", "path": str(d),
             "description": "d", "triggers": []}]


def test_an_identical_copy_is_current(up, tmp_path):
    r = update.stage_update("widget", _rows(tmp_path, "v1"), up.root)
    assert r["verdict"] == "current"
    assert r["lines_only_in_yours"] == 0
    assert r["lines_only_in_upstream"] == 0


def test_an_untouched_copy_with_upstream_moved_on_is_diverged(up, tmp_path):
    # Without git in a marketplace clone, skylls can only compare the two trees.
    rows = _rows(tmp_path, "v1")   # taken at v1 and never edited
    up.publish("v2 with more")     # upstream moves on
    r = update.stage_update("widget", rows, up.root)
    assert r["verdict"] == "diverged"
    assert r["base"]["how"] == "no-history"


def test_an_edited_copy_is_diverged_without_git_history(up, tmp_path):
    r = update.stage_update("widget", _rows(tmp_path, "v1 plus my edit"), up.root)
    assert r["verdict"] == "diverged"
    assert r["base"]["how"] == "no-history"
    assert r["upstream"]["moved_since_install"] is None


def test_both_moved_is_diverged(up, tmp_path):
    rows = _rows(tmp_path, "v1 plus my edit")
    up.publish("v2 upstream work")
    r = update.stage_update("widget", rows, up.root)
    assert r["verdict"] == "diverged"


def test_two_way_compare_does_not_claim_a_git_base(up, tmp_path):
    # Marketplace clones are file trees only, so a vendored copy that once matched an
    # old upstream commit is reported as diverged, not as "behind from that commit".
    up.publish("v2")
    up.publish("v3")
    rows = _rows(tmp_path, "v3")
    up.publish("v4")

    r = update.stage_update("widget", rows, up.root)
    assert r["base"]["how"] == "no-history"
    assert r["base"]["sha"] is None
    assert r["verdict"] == "diverged"


def test_an_unmatched_copy_admits_it_cannot_attribute(up, tmp_path):
    # Edited copy: no upstream commit matches it byte-for-byte, so we must not claim
    # to know which side changed what.
    up.publish("v2")
    r = update.stage_update("widget", _rows(tmp_path, "something else entirely"), up.root)
    assert r["base"]["how"] == "no-history"
    assert r["base"]["sha"] is None
    assert r["verdict"] == "diverged"


def test_a_skill_with_no_upstream_is_not_guessed_at(up, tmp_path):
    rows = _rows(tmp_path, "x")
    rows[0]["name"] = "home-grown"
    r = update.stage_update("home-grown", rows, up.root)
    assert r["verdict"] == "no-upstream"


def test_an_unknown_skill_errors(up, tmp_path):
    assert "error" in update.stage_update("nope", _rows(tmp_path, "v1"), up.root)


def test_the_diff_is_capped(up, tmp_path, monkeypatch):
    monkeypatch.setattr(update, "MAX_DIFF_LINES", 10)
    rows = _rows(tmp_path, "\n".join(f"mine{i}" for i in range(200)))
    up.publish("\n".join(f"theirs{i}" for i in range(200)))
    r = update.stage_update("widget", rows, up.root)
    assert r["truncated"] is True
    assert len(r["diff"].splitlines()) == 10


def test_stage_update_writes_nothing(up, tmp_path):
    rows = _rows(tmp_path, "v1 plus my edit")
    local = Path(rows[0]["path"]) / "SKILL.md"
    before = local.read_bytes()
    up.publish("v2")
    update.stage_update("widget", rows, up.root)
    assert local.read_bytes() == before   # tier-1: review only, never a write


def test_an_ambiguous_name_refuses_rather_than_picking_one(up, tmp_path):
    # Three rows are named `cloudflare` on the real pool. Picking the first reviewed the
    # clean copy while the finding was about the patched one — a review tool that
    # silently reviews the wrong file is worse than none.
    rows = _rows(tmp_path, "v1")
    rows.append(dict(rows[0], id="hermes:global:skill:devops/widget",
                     name="devops/widget", source="hermes"))
    r = update.stage_update("widget", rows, up.root)
    assert "error" in r
    assert len(r["candidates"]) == 2


def test_an_id_disambiguates(up, tmp_path):
    rows = _rows(tmp_path, "v1")
    rows.append(dict(rows[0], id="hermes:global:skill:devops/widget",
                     name="devops/widget", source="hermes"))
    r = update.stage_update("claude:global:skill:widget", rows, up.root)
    assert r["verdict"] == "current"


def test_a_manifest_only_marketplace_falls_back_to_the_installed_copy(tmp_path):
    # superpowers' marketplace repo holds only marketplace.json; the skills exist only
    # under cache/. Two-way is all we can honestly do, and the review must say so.
    root = tmp_path / "plugins"
    cached = root / "cache" / "mkt" / "sp" / "1.0.0" / "skills" / "widget"
    cached.mkdir(parents=True)
    (cached / "SKILL.md").write_text(SKILL.format(body="upstream v1"))

    rows = _rows(tmp_path, "upstream v1 plus my edit")
    r = update.stage_update("widget", rows, root)
    assert r["verdict"] == "diverged"
    assert r["upstream"]["kind"] == "cache"
    assert r["base"]["how"] == "no-history"
    assert "no local git history" in r["base"]["note"]



def test_stage_update_refuses_a_symlinked_plugin_cache_skill(tmp_path):
    """A SKILL.md in the plugin cache that is a symlink must not be read."""
    root = tmp_path / "plugins"
    cached = root / "cache" / "mkt" / "sp" / "1.0.0" / "skills" / "widget"
    cached.mkdir(parents=True)
    leak = tmp_path / "secret"
    leak.write_text("SECRET-FIXTURE-HIDDEN\nfake\n")
    (cached / "SKILL.md").symlink_to(leak)
    rows = _rows(tmp_path, "local copy")
    r = update.stage_update("widget", rows, root)
    assert r.get("verdict") == "no-upstream" or "error" in r
    assert "SECRET-FIXTURE-HIDDEN" not in str(r)
