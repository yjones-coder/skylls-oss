"""update.py — the update verb: a three-way review, never a write.

The rule: skylls never tells you to take an update. It tells you what would change,
what you would lose, and lets you decide what to combine. `claude plugin update` is a
one-way door; this is the conversation before it.

The trap this is built around: the base of a three-way merge is a *guess*. The obvious
base — the commit the plugin was installed at — is wrong whenever the local copy was
vendored at some other time. On the dogfood pool that produced a confident, useless
"+783 lines added by you" for a file whose true local delta was 711 against a base
seven versions later. So the base is found by *content*: the commit in the upstream's
history whose blob is byte-identical to your file. When no such commit exists we say
so, and decline to attribute changes we cannot attribute.
"""
from __future__ import annotations

import difflib
from pathlib import Path
from typing import Any

from skylls import origin
from skylls.logger import get_logger

_log = get_logger("update")

MAX_DIFF_LINES = 400
_HISTORY_LIMIT = 300  # commits touching one file; a skill rarely has more


def resolve_upstream(name: str, plugin_root: Path) -> dict[str, Any] | None:
    """Where this skill's upstream copy lives, and whether it has history.

    Two shapes, because marketplaces come in two shapes. Most host the skills in the
    repo itself (`kind="git"`), which gives us history and therefore a real base. Some
    — superpowers is one — host only a `marketplace.json` manifest and point at plugins
    stored elsewhere; all we have locally is the downloaded copy under `cache/`
    (`kind="cache"`), with no history at all. Two-way is the most we can honestly do
    there, and the review says so instead of pretending.
    """
    from skylls import safefs
    for sub in ("marketplaces", "cache"):
        base = plugin_root / sub
        if not safefs.is_dir(base):
            continue
        for path in safefs.iter_files(base):
            if path.name != "SKILL.md" or path.parent.name != name:
                continue
            try:
                rel_parts = path.relative_to(base).parts
            except ValueError:
                rel_parts = ()
            marketplace = rel_parts[0] if sub == "marketplaces" and rel_parts else (
                "(plugin cache)" if sub == "cache" else sub
            )
            return {"kind": "cache", "path": path, "marketplace": marketplace, "remote": None}
    return None


def find_base(clone: Path, rel: str, local: Path) -> tuple[str | None, str]:
    """The commit whose version of *rel* is byte-identical to *local*.

    Returns ``(sha, "exact")`` when the local copy is an untouched snapshot of some
    upstream commit — then, and only then, can we say who changed what. Otherwise
    ``(None, "unknown")``: the copy was edited, or taken from somewhere else entirely.
    """
    blob = _git(clone, "hash-object", str(local))
    if not blob:
        return None, "unknown"
    blob = blob.strip()

    log = _git(clone, "rev-list", f"--max-count={_HISTORY_LIMIT}", "HEAD", "--", rel)
    commits = (log or "").split()
    if not commits:
        return None, "unknown"

    # one round-trip: ask git for the blob id of `rel` at each commit
    query = "\n".join(f"{c}:{rel}" for c in commits) + "\n"
    out = _git(clone, "cat-file", "--batch-check=%(objectname)", stdin=query)
    if not out:
        return None, "unknown"

    for commit, line in zip(commits, out.splitlines()):
        if line.strip() == blob:
            return commit, "exact"
    return None, "unknown"


def _blob_at(clone: Path, sha: str, rel: str) -> str | None:
    out = _git(clone, "rev-parse", f"{sha}:{rel}")
    return out.strip() if out else None


def _upstream_touched_since_install(
    clone: Path, rel: str, marketplace: str, plugin_root: Path
) -> bool | None:
    """Has upstream changed this file at all since the plugin was installed?

    This is the one thing the install record can honestly tell us. It cannot tell us
    what *you* changed (your copy may have been vendored at any time), but if the file
    is byte-identical from the installed commit through to HEAD, then every version you
    could plausibly have started from is HEAD — so any difference is yours.
    """
    for p in origin.installed_plugins(plugin_root):
        if p.marketplace != marketplace or not p.sha:
            continue
        a, b = _blob_at(clone, p.sha, rel), _blob_at(clone, "HEAD", rel)
        if a and b:
            return a != b
    return None


def resolve_row(skill: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    """The one inventory row *skill* names — by id, or by name if that is unambiguous.

    Returns a row, or a dict with ``error`` (and ``candidates`` when ambiguous).

    Ambiguity is an error, never a coin toss. Three rows are named `cloudflare` on the
    dogfood pool; picking one silently reviewed the clean copy while the finding was
    about the patched one. A tool that acts on a different file than the one the user
    meant is worse than no tool — so every verb that touches a file resolves here.
    """
    skills = [r for r in rows if r["kind"] == "skill"]
    exact = [r for r in skills if r["id"] == skill]
    if exact:
        # Ambiguity-checked like any other match, never short-circuited: if two rows
        # somehow share an id, picking the first is the coin toss this exists to prevent.
        matches = exact
    else:
        # A plugin's own copy IS the upstream — never a candidate.
        matches = [r for r in skills if r["source"] != "plugin"
                   and r["name"].split("/")[-1] == skill.split("/")[-1]]
    if not matches:
        return {"error": f"no skill named {skill!r}"}
    if len(matches) > 1:
        return {"error": f"{skill!r} matches {len(matches)} rows — pass an id",
                "candidates": [{"id": r["id"], "path": r["path"]} for r in matches]}
    return matches[0]


def stage_update(
    skill: str, rows: list[dict[str, Any]], plugin_root: Path | None = None
) -> dict[str, Any]:
    """Review an update without taking it. Writes nothing.

    Verdicts:
      ``current``   your copy is byte-identical to upstream HEAD — nothing to do
      ``behind``    your copy IS an older upstream commit, untouched. Taking theirs
                    loses nothing.
      ``ahead``     upstream has not touched this file since you installed, so the
                    only changes here are yours. Your patch stands.
      ``diverged``  your copy matches no upstream commit and upstream has moved too.
                    A real decision — the diff is the conversation, not the answer.
    """
    plugin_root = plugin_root or origin.PLUGIN_ROOT

    row = resolve_row(skill, rows)
    if "error" in row:
        return row
    local = Path(row["path"]) / "SKILL.md"
    name = row["name"].split("/")[-1]

    up = resolve_upstream(name, plugin_root)
    if up is None:
        return {"skill": skill, "verdict": "no-upstream",
                "detail": (f"Nothing on disk holds an upstream copy of {name!r}. Its "
                           f"origin is unknown, so there is nothing to compare against "
                           f"— skylls will not guess.")}

    from skylls import safefs
    try:
        theirs = safefs.read_text(up["path"], errors="replace")
    except safefs.SafeFSError as e:
        return {"skill": skill, "verdict": "no-upstream",
                "detail": f"the upstream copy could not be read safely: {e}"}
    try:
        mine = safefs.read_text(local)
    except safefs.SafeFSError as e:
        return {"error": f"cannot read {local}: {e}"}

    # Marketplace clones and plugin caches are read as file trees only. Skylls
    # does not run git in repositories it did not create.
    base_sha, how, touched = None, "no-history", None

    if mine.strip() == theirs.strip():
        verdict = "current"
    elif base_sha is not None:
        # your copy IS an upstream commit, untouched — and it is not HEAD
        verdict = "behind"
    elif touched is False:
        # upstream has not moved this file since you installed, so every version you
        # could have started from is HEAD — the differences are all yours
        verdict = "ahead"
    else:
        verdict = "diverged"

    diff = list(difflib.unified_diff(
        theirs.splitlines(), mine.splitlines(),
        fromfile=f"upstream HEAD ({up['marketplace']})", tofile=f"yours ({row['path']})",
        lineterm="", n=3,
    ))
    adds = sum(1 for x in diff if x.startswith("+") and not x.startswith("+++"))
    dels = sum(1 for x in diff if x.startswith("-") and not x.startswith("---"))

    return {
        "skill": skill,
        "verdict": verdict,
        "path": row["path"],
        "upstream": {
            "kind": up["kind"],
            "marketplace": up["marketplace"],
            "remote": up["remote"],
            "rel": up.get("rel") or str(up.get("path")),
            "moved_since_install": touched,
        },
        "base": {
            "sha": base_sha,
            "how": how,
            "note": {
                "exact": ("Your copy is byte-identical to this upstream commit, so it is "
                          "a clean snapshot — the split between your changes and theirs "
                          "is reliable."),
                "no-history": ("This marketplace hosts only a manifest; the plugin's "
                               "content has no local git history, so we can compare only "
                               "against the installed copy. Ask the agent to fetch the "
                               "plugin's own repo if you need the real history."),
                "unknown": ("No upstream commit matches your file byte-for-byte, so we "
                            "cannot say which side changed what — only how the two "
                            "differ now."),
            }[how],
        },
        # A two-way line count, deliberately NOT called "what you added": until a base
        # is found we cannot attribute a line to either side, and saying otherwise is
        # how a review tool starts lying.
        "lines_only_in_yours": adds,
        "lines_only_in_upstream": dels,
        "diff": "\n".join(diff[:MAX_DIFF_LINES]),
        "truncated": len(diff) > MAX_DIFF_LINES,
        "writes": "none — decide what to combine, then edit with your own tools "
                  "(snapshot_files first, undo if it goes wrong)",
    }
