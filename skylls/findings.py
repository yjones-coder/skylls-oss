"""Findings engine: deterministic lint over the inventory → persisted findings.

Findings are core data, not chat artifacts. Each is a stable ``id`` + severity
tier + state, **recomputed every scan** from the inventory. Only non-``open``
state overrides (dismissed/fixed + an optional free-text reason) are persisted,
keyed by finding id, so a dismissal survives a re-scan.

Three deterministic categories, one per triage queue:
  - ``divergence`` — the v1 headline: a skill/agent present in >1 source whose
    content bytes differ (a side-by-side is attached in ``data``).
  - ``conflict``   — the same name+source at >1 path (shadowing risk).
  - ``new``        — an inventory id absent from the first-run baseline
    (i.e. added since you first ran skylls).

No gamified health score. State persists under the private library directory.
"""
from __future__ import annotations

from skylls import safefs

import hashlib
import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from skylls import origin
from skylls.inventory import build_inventory, default_roots
from skylls.logger import get_logger

_log = get_logger("findings")

# Module global so tests can monkeypatch it to a tmp dir (keeps state hermetic).
CACHE_DIR = None

SEVERITY = {"divergence": "warn", "conflict": "info", "new": "info", "overlap": "warn",
            "gap": "warn", "unreachable": "error", "stale": "warn", "patched": "warn",
            "untracked": "warn"}


# --- persisted state (only overrides + the first-run baseline) ---

def _cache() -> Path:
    from skylls.statedir import location
    return location(CACHE_DIR)


def _state_path() -> Path:
    return _cache() / "findings_state.json"


def _safe_state_text() -> str:
    from skylls.statedir import read_text
    return read_text(_state_path())


def _load_state() -> dict[str, Any]:
    try:
        return json.loads(_safe_state_text())
    except (OSError, json.JSONDecodeError):
        return {}


def _save_state(state: dict[str, Any]) -> None:
    from skylls.statedir import write_text
    write_text(_state_path(), json.dumps(state, indent=2))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# --- content hashing (the same key #06/#10 use: SHA256 of the primary file) ---

def _content_path(row: dict[str, Any]) -> Path:
    p = Path(row["path"])
    # ponytail: skills compared by SKILL.md only; hash the whole dir if bundled
    # files ever need to count toward divergence.
    return p / "SKILL.md" if row["kind"] == "skill" else p


def _digest(row: dict[str, Any]) -> str | None:
    try:
        from skylls import safefs
        return hashlib.sha256(safefs.read_bytes(_content_path(row))).hexdigest()
    except (OSError, safefs.SafeFSError):
        return None


# --- the three deterministic linters ---

def _body(row: dict[str, Any]) -> str | None:
    """The skill's instructions: the file with its frontmatter stripped."""
    try:
        from skylls import safefs
        text = safefs.read_text(_content_path(row))
    except (OSError, safefs.SafeFSError):
        return None
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            text = text[end + 4:]
    return text.strip()


def _divergence_reasons(group: list[dict[str, Any]]) -> list[str]:
    """What actually differs between copies of the same skill — behaviourally.

    Comparing raw bytes over-reports badly. The orchestrators carry different
    frontmatter schemas for the same skill: Claude Code has no `triggers` key at all
    (activation lives in the description), while Hermes adds `triggers`, `category`,
    `version`, `license`, `author`, `metadata`. Byte-comparing made every
    dual-maintained skill look divergent — 64 findings on a real pool, of which only
    16 had actually drifted.

    So compare only what changes behaviour:
      body        — what the skill does
      description — when it fires
      triggers    — when it fires, but only when *both* sides use them. Absent-vs-present
                    is a schema difference, not drift.
    """
    reasons: list[str] = []

    bodies = [_body(r) for r in group]
    if any(b is None for b in bodies):
        return []  # unreadable — say nothing rather than guess
    if len(set(bodies)) > 1:
        reasons.append("body")

    if len({(r.get("description") or "").strip() for r in group}) > 1:
        reasons.append("description")

    triggers = [tuple(r.get("triggers") or []) for r in group]
    if all(triggers) and len(set(triggers)) > 1:
        reasons.append("triggers")

    return reasons


def _divergence_findings(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_name: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        if r["kind"] in ("skill", "agent"):
            by_name[(r["kind"], r["name"])].append(r)

    findings: list[dict[str, Any]] = []
    for (kind, name), group in by_name.items():
        if len({r["source"] for r in group}) < 2:
            continue
        reasons = _divergence_reasons(group)
        if not reasons:
            continue  # same behaviour, different frontmatter dialect → not a divergence

        digs = {r["id"]: _digest(r) for r in group}
        sources = sorted({r["source"] for r in group})
        differs = " and ".join(reasons)
        findings.append({
            "id": f"divergence:{kind}:{name}",
            "category": "divergence",
            "title": f"{name} diverges across sources ({differs})",
            "detail": (f"{kind} '{name}' exists in {sources} and their {differs} "
                       f"differ — the copies behave differently."),
            "members": sorted(digs),
            "data": {
                "differs": reasons,
                "variants": [
                    {"id": r["id"], "source": r["source"], "scope": r["scope"],
                     "path": r["path"], "hash": digs[r["id"]]}
                    for r in group
                ],
            },
        })
    return findings


def _conflict_findings(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        if r["kind"] in ("skill", "agent"):
            by[(r["source"], r["kind"], r["name"])].append(r)

    findings: list[dict[str, Any]] = []
    for (source, kind, name), group in by.items():
        if len(group) < 2:
            continue
        findings.append({
            "id": f"conflict:{source}:{kind}:{name}",
            "category": "conflict",
            "title": f"{name} defined {len(group)}× in {source}",
            "detail": f"{kind} '{name}' resolves to {len(group)} paths in {source} (shadowing).",
            "members": sorted(r["id"] for r in group),
            "data": {"paths": [r["path"] for r in group]},
        })
    return findings


def _overlap_findings(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    # Deterministic quality lint (#08): skills whose activation vocabularies
    # overlap so much Claude may not tell them apart. Flags + explains, in plain
    # language; never prescribes a rewrite.
    from skylls.improve import description_overlaps  # local import avoids a cycle

    findings: list[dict[str, Any]] = []
    for ov in description_overlaps(rows):
        a, b = ov["a"], ov["b"]
        shared = ov["shared"]
        names = sorted([a["name"], b["name"]])
        preview = ", ".join(shared[:6])
        findings.append({
            "id": f"overlap:{names[0]}|{names[1]}",
            "category": "overlap",
            "title": f"{names[0]} overlaps {names[1]}",
            "detail": (f"{a['name']} shares {len(shared)} trigger words with "
                       f"{b['name']} ({preview}) — Claude may not tell them apart."),
            "members": sorted([a["id"], b["id"]]),
            "data": {"shared": shared},
        })
    return findings


def _gap_findings(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    # The education core (#05): a skill is *shadowed* when the router predicts it for
    # a phrase but a rival skill is the one that actually fires there.
    #
    # "Predicted-active with 0 observed fires" alone is NOT that finding: a skill
    # routes to its own trigger phrase almost by definition, so on a real pool it
    # flagged every skill the user simply had not had occasion to use (581 of 604) —
    # a census, not a defect. The defect needs a *rival*: another skill, predicted for
    # the same phrase, that does fire. Then the 0 is a symptom rather than an absence.
    from skylls.simulator import ActivationIndex
    from skylls.usage import is_enabled, usage_counts

    if not is_enabled():
        return []
    counts = usage_counts()
    if not counts:  # no observed history at all → nothing to compare against
        return []

    by_id = {r["id"]: r for r in rows}
    activation = ActivationIndex(rows)
    findings: list[dict[str, Any]] = []
    for r in rows:
        if r["kind"] != "skill" or counts.get(r["name"], 0) > 0:
            continue
        phrase = " ".join(r.get("triggers") or []) or r.get("description", "")
        predicted = [p["id"] for p in activation.predict(phrase)]
        if r["id"] not in predicted:  # not even routable to itself → not this finding
            continue
        rivals = [
            by_id[i]["name"] for i in predicted
            if i != r["id"] and i in by_id and counts.get(by_id[i]["name"], 0) > 0
        ]
        if not rivals:  # nothing else fires here either → the skill just never came up
            continue
        top = rivals[0]
        findings.append({
            "id": f"gap:{r['id']}",
            "category": "gap",
            "title": f"{r['name']} is shadowed by {top}",
            "detail": (f"{r['name']} is predicted-active for its own trigger phrase but has 0 "
                       f"observed fires, while {top} fires for the same phrase "
                       f"({counts[top]}x). Its description may not distinguish it from {top}."),
            "members": [r["id"]],
            "data": {"observed": 0, "rivals": rivals[:5], "shadowed_by": top},
        })
    return findings


def _under_a_plugin(d: Path, root: Path) -> bool:
    """Is *d* inside a plugin directory (one holding `.claude-plugin/plugin.json`)?

    A plugin legitimately nests its skills at `<plugin>/skills/<name>/SKILL.md` and the
    orchestrator loads them from the manifest, not by walking. They are deeper than the
    scan goes but they are not stranded, so they are not a finding."""
    for parent in [d, *d.parents]:
        if parent == root.parent:
            break
        if safefs.is_file(parent / ".claude-plugin" / "plugin.json"):
            return True
    return False


def _unreachable_findings(
    rows: list[dict[str, Any]], roots: list[Root]
) -> list[dict[str, Any]]:
    """SKILL.md files sitting under a scan root that the scan did not index.

    The walk recurses one level below a root — enough for `<root>/<category>/<skill>`,
    which is the layout both orchestrators use. A skill nested deeper than that is
    silently invisible: skylls never sees it, and the orchestrator almost certainly
    never loads it either. A skill that cannot fire is the exact thing skylls exists
    to surface, so being quietly blind to one is worse than any lint it could run.

    Grouped by the subtree that strands them — 111 marooned skills is one problem to
    fix, not 111 findings to read. Dot-directories (`.archive/`) are excluded: those
    are retired on purpose, not stranded by accident.
    """
    indexed = {Path(r["path"]) for r in rows}
    findings: list[dict[str, Any]] = []

    for root in roots:
        if not safefs.is_dir(root.path):
            continue
        stranded: dict[str, list[Path]] = defaultdict(list)
        for skill_md in safefs.iter_files(root.path):
            if skill_md.name != "SKILL.md":
                continue
            d = skill_md.parent
            if d in indexed:
                continue
            rel = d.relative_to(root.path)
            if any(part.startswith(".") for part in rel.parts):
                continue  # retired on purpose
            if _under_a_plugin(d, root.path):
                continue  # a plugin nests its skills and loads them from its manifest
            stranded[rel.parts[0]].append(d)

        for top, dirs in sorted(stranded.items()):
            findings.append({
                "id": f"unreachable:{root.source}:{root.scope}:{top}",
                "category": "unreachable",
                "title": f"{len(dirs)} skill(s) under {top}/ are never loaded",
                "detail": (
                    f"{len(dirs)} SKILL.md under {root.path}/{top}/ sit below the scan "
                    f"depth, so skylls does not index them — and your orchestrator "
                    f"almost certainly does not load them either. They can never fire. "
                    f"Move them up to {root.path}/<category>/<skill>/, or delete them."
                ),
                "members": [],  # not indexed — they have no inventory id, that's the point
                "data": {
                    "count": len(dirs),
                    "root": str(root.path),
                    "paths": [str(p) for p in sorted(dirs)],
                },
            })
    return findings


def _stale_findings(plugin_root: Path | None) -> list[dict[str, Any]]:
    """Plugins installed behind the marketplace clone already sitting on disk.

    No network: the clone is local and the install pins a commit, so "am I out of
    date" is a `git rev-list`. Whether *upstream* has moved past the clone is a
    different question, and the agent answers that one with `git fetch`.
    """
    if plugin_root is None:
        return []

    findings: list[dict[str, Any]] = []
    for p in origin.installed_plugins(plugin_root):
        if not p.clone or not p.sha:
            continue
        behind = origin.commits_behind(p.clone, p.sha)
        if not behind:  # 0, or unanswerable (rewritten history) → say nothing
            continue
        findings.append({
            "id": f"stale:{p.key}",
            "category": "stale",
            "title": f"{p.name} is {behind} commit(s) behind its marketplace",
            "detail": (
                f"{p.key} is installed at v{p.version} (commit {p.sha[:8]}), but the "
                f"marketplace clone on disk is {behind} commit(s) further on. Its skills "
                f"are running old. Fix: `claude plugin update {p.name}`. To find out "
                f"whether the marketplace itself has moved on too, fetch it — skylls "
                f"does not touch the network."
            ),
            "members": [],
            "data": {
                "plugin": p.name,
                "marketplace": p.marketplace,
                "version": p.version,
                "installed_sha": p.sha,
                "behind": behind,
                "clone": str(p.clone),
                "remote": origin.remote_url(p.clone),
                "fix": f"claude plugin update {p.name}",
            },
        })
    return findings


def _patched_findings(
    rows: list[dict[str, Any]], plugin_root: Path | None
) -> list[dict[str, Any]]:
    """A local skill that is a *modified* copy of one held upstream.

    The silent failure this is for: you copied a skill out of a repo or plugin, edited
    it, and the next update overwrites your edit with no warning.

    We cannot tell from here whether you patched the copy or upstream moved on since
    you took it — the bytes look the same either way. Both mean the same thing in
    practice, which is: do not blind-update this one. The finding says so rather than
    claiming to know.
    """
    if plugin_root is None:
        return []

    upstream = origin.upstream_skills(plugin_root)
    if not upstream:
        return []

    findings: list[dict[str, Any]] = []
    for r in rows:
        if r["kind"] != "skill" or r["source"] == "plugin":
            continue
        if str(plugin_root) in r["path"]:  # the plugin's own copy, not a vendored one
            continue
        candidates = upstream.get(r["name"])
        if not candidates:
            continue

        mine = origin.sha256(Path(r["path"]) / "SKILL.md")
        if mine is None:
            continue
        theirs = {origin.sha256(c) for c in candidates}
        if mine in theirs:
            continue  # an unmodified copy — it will update cleanly

        findings.append({
            "id": f"patched:{r['id']}",
            "category": "patched",
            "title": f"{r['name']} is a modified copy of an upstream skill",
            "detail": (
                f"{r['name']} matches a skill held upstream by name, but your copy's "
                f"bytes differ — either you edited it, or upstream moved on since you "
                f"took it. Either way an update overwrites your version silently. "
                f"Upstream it, or pin it deliberately."
            ),
            "members": [r["id"]],
            "data": {
                "path": r["path"],
                "upstream": [str(c.parent) for c in candidates],
            },
        })
    return findings


def _untracked_findings(
    rows: list[dict[str, Any]], roots: list[Root]
) -> list[dict[str, Any]]:
    """A skill root with no version control.

    Every edit is unrecoverable and silent corruption is undetectable — there is no
    baseline to notice against. This is not hypothetical: `wiki-ingest/SKILL.md` was
    spliced apart by an automated edit and sat broken until an unrelated upstream copy
    happened to turn up to diff against. 433 of 547 skills have no such copy.

    Read-only: `git rev-parse`, no network, no writes. We never auto-init — creating a
    repo in someone's home directory uninvited is not skylls's call.
    """
    if not origin.git_available():
        return []  # cannot tell, and could not offer a fix they could run

    findings: list[dict[str, Any]] = []
    for root in roots:
        if not safefs.is_dir(root.path):
            continue
        from skylls import track as trackmod
        if trackmod.is_skylls_repo(root.path) or origin.user_git_root(root.path) is not None:
            continue

        count = sum(1 for r in rows if Path(r["path"]) == root.path
                    or root.path in Path(r["path"]).parents)
        if not count:
            continue  # an empty root has nothing to lose

        findings.append({
            "id": f"untracked:{root.source}:{root.scope}:{root.path.name}",
            "category": "untracked",
            "title": f"{root.path} is not under version control",
            "detail": (
                f"{count} item(s) in {root.path} have no history: no baseline to diff "
                f"against, no revert, and a corrupting edit — by an agent, a plugin "
                f"update, or a stray script — leaves no trace at all. Fix: "
                f"`skylls track --root {root.path}`. skylls will not create a repo in your home "
                f"directory uninvited."
            ),
            "members": [],
            "data": {
                "root": str(root.path),
                "skill_count": count,
                "fix": f"skylls track --root {root.path}",
            },
        })
    return findings


def _new_findings(rows: list[dict[str, Any]], baseline: set[str]) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    for r in rows:
        if r["kind"] not in ("skill", "agent") or r["id"] in baseline:
            continue
        findings.append({
            "id": f"new:{r['id']}",
            "category": "new",
            "title": f"new {r['kind']}: {r['name']}",
            "detail": f"{r['kind']} '{r['name']}' ({r['source']}/{r['scope']}) appeared since first scan.",
            "members": [r["id"]],
            "data": {},
        })
    return findings


# --- public API ---

def build_findings(
    rows: list[dict[str, Any]] | None = None,
    roots: list[Root] | None = None,
    plugin_root: Path | None = None,
) -> list[dict[str, Any]]:
    """Recompute findings from the inventory, applying persisted state overrides.

    On the very first run the current inventory becomes the ``new`` baseline, so
    nothing is flagged new until skills are added later.

    Most lints here are pure functions of *rows*. Three are not: ``unreachable`` (whose
    whole job is to find skills that are *not* in the inventory), ``stale`` and
    ``patched`` (which compare against the plugin clones on disk). Those need *roots*
    and *plugin_root*, and they only get them when we scanned for real. A caller
    passing a synthetic *rows* gets none of the three, rather than a scan of the
    caller's actual home directory.
    """
    if rows is None:
        rows = build_inventory()
        if roots is None:
            roots = default_roots()
        if plugin_root is None:
            plugin_root = origin.PLUGIN_ROOT
    roots = roots or []
    state = _load_state()

    baseline = set(state.get("baseline_ids") or [])
    if not baseline:
        baseline = {r["id"] for r in rows}
        state["baseline_ids"] = sorted(baseline)
        _save_state(state)

    findings = (
        _divergence_findings(rows)
        + _conflict_findings(rows)
        + _overlap_findings(rows)
        + _gap_findings(rows)
        + _unreachable_findings(rows, roots)
        + _untracked_findings(rows, roots)
        + _stale_findings(plugin_root)
        + _patched_findings(rows, plugin_root)
        + _new_findings(rows, baseline)
    )

    overrides = state.get("overrides") or {}
    for f in findings:
        ov = overrides.get(f["id"])
        f["severity"] = SEVERITY[f["category"]]
        f["state"] = ov["state"] if ov else "open"
        f["reason"] = ov.get("reason") if ov else None
        # Browser→chat bridge: a copy-prompt seed that works with any agent.
        f["seed_prompt"] = f"Fix skylls finding {f['id']}: {f['title']}"

    _log.info("findings built", total=len(findings),
              open=sum(1 for f in findings if f["state"] == "open"))
    return findings


def set_finding_state(finding_id: str, state: str, reason: str | None = None) -> None:
    """Persist a state override (``dismissed``/``fixed``) for one finding.

    Passing ``state="open"`` clears any override (re-opens the finding).
    """
    st = _load_state()
    overrides = st.setdefault("overrides", {})
    if state == "open":
        overrides.pop(finding_id, None)
    else:
        overrides[finding_id] = {"state": state, "reason": reason, "ts": _now()}
    _save_state(st)
    _log.info("finding state set", id=finding_id, state=state)


if __name__ == "__main__":  # ponytail: self-check on synthetic rows
    def _row(id, kind, name, source, scope, path):
        return {"id": id, "kind": kind, "name": name, "source": source,
                "scope": scope, "path": path}

    import tempfile

    with tempfile.TemporaryDirectory() as td:
        CACHE_DIR = Path(td) / ".skylls_cache"  # noqa: F811 - self-check override
        a = Path(td) / "a" / "SKILL.md"
        b = Path(td) / "b" / "SKILL.md"
        a.parent.mkdir(parents=True); b.parent.mkdir(parents=True)
        safefs.write_text(a, "alpha one")
        safefs.write_text(b, "alpha TWO")  # different bytes → divergence
        rows = [
            _row("claude:global:skill:x", "skill", "x", "claude", "global", str(a.parent)),
            _row("hermes:global:skill:x", "skill", "x", "hermes", "global", str(b.parent)),
        ]
        fs = build_findings(rows)
        assert any(f["category"] == "divergence" and f["state"] == "open" for f in fs), fs
        fid = next(f["id"] for f in fs if f["category"] == "divergence")

        # dismissal with reason survives a "re-scan" (rebuild)
        set_finding_state(fid, "dismissed", reason="intentional fork")
        fs2 = build_findings(rows)
        d = next(f for f in fs2 if f["id"] == fid)
        assert d["state"] == "dismissed" and d["reason"] == "intentional fork", d

        # identical bytes → no divergence
        safefs.write_text(b, "alpha one")
        assert not any(f["category"] == "divergence" for f in build_findings(rows))
        print("findings.py self-check OK (divergence, sticky dismissal, no false positive)")
