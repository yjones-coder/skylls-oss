"""Skylls MCP server over the inventory.

Runs as a stdio server (`skylls mcp`). It shares the same deterministic core
(`build_inventory`) as the HTTP companion window and makes no LLM calls.

Write tools (`snapshot_files`, `commit_change`, `undo`, `revert`) are not
registered unless write mode is enabled with `skylls mcp --write`, the
`SKYLLS_WRITE` environment variable, or `[mode] write = true` in the config
file. Sanitisation keeps its browser preview-and-approve flow in both modes.
"""
from __future__ import annotations

import difflib
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from skylls import safefs, path_guard, priming, review, review_pages, stage, track
from skylls.budget import BudgetCache
from skylls.findings import build_findings, set_finding_state
from skylls.inventory import build_inventory, default_roots
from skylls.logger import get_logger
from skylls.improve import stage_improve as _stage_improve
from skylls.merge import merge_impact as _merge_impact, stage_merge as _stage_merge
from skylls.update import resolve_row, stage_update as _stage_update
from skylls.snapshot import SnapshotStore
from skylls.usage import usage_counts
from skylls.siblings import siblings_for
from skylls.verdicts import get_verdicts as _get_verdicts

_SUBGRAPH_MAX = 20  # bounded by construction — fixes the old all-~200-node freeze

# A diff exists to keep a finding cheap to look at. An unbounded one on two files
# that share nothing would cost more than the two files it replaced.
MAX_DIFF_LINES = 400

# One budget cache per MCP session so the per-session miss cap persists across
# tool calls within a connection. Lazy so tests can reset it.
_BUDGET: BudgetCache | None = None


def _data_dir() -> Path:
    from skylls.workspace import library_dir
    return library_dir()


def _budget() -> BudgetCache:
    global _BUDGET
    if _BUDGET is None:
        _BUDGET = BudgetCache(_data_dir() / "budget")
    return _BUDGET


_SNAPSHOTS: SnapshotStore | None = None


def _snapshots() -> SnapshotStore:
    global _SNAPSHOTS
    if _SNAPSHOTS is None:
        _SNAPSHOTS = SnapshotStore(_data_dir() / "snapshots")
    return _SNAPSHOTS

_log = get_logger("mcp_server")

mcp = FastMCP("skylls")


def _workspace():
    from skylls.workspace import Workspace
    return Workspace(build_inventory, build_findings)


def _present_view(kind, payload, source='agent'):
    view = stage.set_view(kind, payload, source=source)
    _workspace().present(view)
    return view


@mcp.tool()
def get_workspace(period: str = 'all') -> dict[str, Any]:
    """Read the shared inventory, fixed/live review sets, version verdicts,
    findings, usage coverage, agent pages and pending action requests.
    period: all, 7, 30, 90. Unknown usage is never reported as zero.
    """
    workspace = _workspace()
    result = workspace.snapshot(period)
    from skylls.sanitisation import Sanitisation
    result['sanitisation'] = Sanitisation(directory=workspace.directory).read()
    return result


@mcp.tool()
def manage_workspace(command: dict[str, Any]) -> dict[str, Any]:
    """Manage review records and read-only discovery; never edits skill files.

    Actions: source.add(path), source.scan(id), source.stop(id);
    set.save(name, kind=fixed|live, ids=[], rules={}, purpose='', notes='',
    id and expected_revision for updates); set.members(id, expected_revision,
    operation=add|remove, ids); finding.add(id, fingerprint, title, detail,
    proposal=''); request.acknowledge(id, message).
    Use get_workspace first for IDs, versions and revisions. Sets are shared
    with the owner. Agents cannot change owner verdicts. Discovery does not
    authorize installation, deletion, or changes to manager path guards.
    """
    allowed = {'source.add', 'source.update', 'source.refresh', 'source.scan', 'source.stop', 'set.save', 'set.members', 'finding.add', 'request.acknowledge'}
    if command.get('action') not in allowed:
        return {'error': 'unsupported agent workspace action'}
    try:
        return _workspace().command(command, author='Agent')
    except (ValueError, KeyError, OSError) as exc:
        return {'error': str(exc)}


@mcp.tool()
def inspect_workspace_skill(id: str, file: str = 'SKILL.md') -> dict[str, Any]:
    """Read a discovered skill or supporting file by workspace inventory ID.
    Includes cloned skills outside installed roots; never grants write access.
    """
    try:
        workspace = _workspace()
        return workspace.detail(id) if file == 'SKILL.md' else workspace.file(id, file)
    except (ValueError, KeyError, OSError) as exc:
        return {'error': str(exc)}


@mcp.tool()
def present_workspace_set(set_id: str) -> dict[str, Any]:
    """Present an existing owner/agent review set as a saved page.
    Creates a notification; the owner must click to change their view.
    """
    workspace = _workspace()
    snapshot = workspace.snapshot()
    review_set = next((item for item in snapshot['sets'] if item['id'] == set_id), None)
    if review_set is None:
        return {'error': 'unknown review set'}
    rows = [row for row in snapshot['rows'] if row['id'] in review_set['ids']]
    view = {'kind': 'table', 'source': 'agent', 'ts': review_set['updated_at'], 'payload': {'rows': rows}}
    return {'page_id': workspace.present(view, review_set['name'], set_id)}


@mcp.tool()
def get_verdicts() -> dict[str, Any]:
    """Read the full live verdict map and last sent packet. No writes or arguments."""
    return _get_verdicts()


@mcp.tool()
def list_skills() -> list[dict[str, Any]]:
    """List every skill, agent, and config in the inventory.

    Returns the inventory rows: id, kind (skill|agent|config), name, source
    (codex|claude|hermes|agents|grok|plugin), scope (global|project), path, description, and
    (for skills) triggers/user_invokable, (for agents) model/tools.
    """
    rows = build_inventory()
    _log.info("list_skills", rows=len(rows))
    return rows


@mcp.tool()
def get_skill(id: str) -> dict[str, Any]:  # noqa: A002 - "id" matches the contract field
    """Fetch one inventory row by its stable ``id``, including file content.

    For a skill the content is its SKILL.md; for an agent, the agent .md file.
    Returns ``{"error": ...}`` if no row matches the id.
    """
    row = next((r for r in build_inventory() if r["id"] == id), None)
    if row is None:
        return {"error": f"no inventory row with id {id!r}"}
    from skylls.workspace_files import read_primary
    try:
        content = read_primary(row)
    except (OSError, ValueError) as exc:
        return {**row, "content": "", "read_error": str(exc)}
    return {**row, "content": content}


@mcp.tool()
def get_findings() -> list[dict[str, Any]]:
    """List the deterministic findings over the inventory (same set the browser shows).

    Each finding: id, category (divergence|conflict|new), severity, state
    (open|dismissed|fixed), reason, title, detail, members (inventory ids), and
    a ``seed_prompt`` for seeding a fix. Cross-source ``divergence`` findings
    carry a ``data.variants`` side-by-side.
    """
    fs = build_findings()
    _log.info("get_findings", total=len(fs))
    return fs


@mcp.tool()
def dismiss_finding(id: str, reason: str | None = None) -> dict[str, Any]:  # noqa: A002
    """Dismiss a finding by id (persists across re-scans). ``reason`` is optional
    free text returned by ``get_findings`` as context. Pass no reason to just
    dismiss; use ``state`` semantics via re-dismissing to change it."""
    set_finding_state(id, "dismissed", reason=reason)
    return {"ok": True, "id": id, "state": "dismissed"}


def _read_content(row: dict[str, Any]) -> str:
    from skylls.workspace_files import read_primary
    try:
        return read_primary(row)
    except (OSError, ValueError):
        return ""


def _pair_for(
    target: str | None, ids: list[str] | None, by_id: dict[str, dict[str, Any]]
) -> tuple[dict[str, Any], dict[str, Any]] | dict[str, str]:
    """The two rows to compare: an explicit ``[left, right]``, or the first two
    members of a finding. ``divergence`` carries ``data.variants``; ``conflict``
    only carries ``members`` — accept either. Returns ``{"error": ...}`` on failure."""
    pair = list(ids or [])
    if not pair and target:
        f = next((x for x in build_findings() if x["id"] == target), None)
        if f is None:
            return {"error": f"no finding with id {target!r}"}
        variants = (f.get("data") or {}).get("variants") or []
        pair = [v["id"] for v in variants[:2]] or list(f.get("members") or [])[:2]
    if len(pair) < 2:
        return {"error": "need `ids=[left, right]`, or a finding with two members"}
    left, right = by_id.get(pair[0]), by_id.get(pair[1])
    if left is None or right is None:
        return {"error": "ids not found in inventory"}
    return left, right


def _subgraph(center_id: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    """A bounded (≤20 node) *structural* neighbourhood around one row — nested
    agents, parent skill, and same-name divergence twins. Deterministic, no LLM
    edges. Bounded by construction: you cannot request 'all'."""
    by_id = {r["id"]: r for r in rows}
    center = by_id.get(center_id)
    if center is None:
        return {"center": center_id, "nodes": [], "edges": []}

    edges: list[dict[str, str]] = []
    picked: dict[str, dict[str, Any]] = {center_id: center}

    def add(r: dict[str, Any], rel: str) -> None:
        if len(picked) >= _SUBGRAPH_MAX or r["id"] == center_id:
            return
        picked.setdefault(r["id"], r)
        edges.append({"source": center_id, "target": r["id"], "rel": rel})

    for r in rows:
        if len(picked) >= _SUBGRAPH_MAX:
            break
        if r["id"] == center_id:
            continue
        if r.get("parent_skill") and r["parent_skill"] == center["name"]:
            add(r, "nested-agent")
        elif center.get("parent_skill") and r["name"] == center["parent_skill"] and r["kind"] == "skill":
            add(r, "parent-skill")
        elif r["kind"] == center["kind"] and r["name"] == center["name"] and r["source"] != center["source"]:
            add(r, "diverges")

    def node(r: dict[str, Any]) -> dict[str, Any]:
        return {"id": r["id"], "name": r["name"], "kind": r["kind"], "source": r["source"], "tags": r.get("tags", [])}

    return {"center": center_id, "nodes": [node(r) for r in picked.values()], "edges": edges}


def build_card_payload(
    row: dict[str, Any],
    rows: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build a card through the shared HTTP/MCP payload module."""
    from skylls.cards import build_card_payload as build_card
    return build_card(row, build_inventory() if rows is None else rows)

@mcp.tool()
def present(view: str, target: str | None = None, ids: list[str] | None = None,
            page_id: str | None = None) -> dict[str, Any]:
    """Present a saved review page or a view from a fixed stage menu:

    - ``skill_card`` — one skill/agent's card. ``target`` = inventory id.
    - ``table`` — a saved review page. ``ids`` = the inventory ids to show.
      Creates a new page by default; pass a returned ``page_id`` to update that
      page during the same review round. Both actions make the page active.
      Older pages and owner verdicts are preserved.
    - ``subgraph`` — a ≤20-node structural neighbourhood. ``target`` = centre id.
    - ``diff`` — a side-by-side of two rows. ``ids`` = ``[left_id, right_id]``
      (or ``target`` = a ``divergence:*`` finding id to diff its two variants).

    Tables use the review-page store, independent of stage content. Other views
    use the stage channel; the browser (if open) renders them. No
    arbitrary HTML — that escape hatch stays behind a flag, unbuilt."""
    # merge_review is stage_merge's to raise
    _menu = ("skill_card", "table", "subgraph", "diff", "update_review")
    if view not in _menu:
        return {"error": f"unknown view {view!r}; pick one of {_menu}"}
    if page_id is not None and view != "table":
        return {"error": "page_id is only supported for table"}
    rows = build_inventory()
    by_id = {r["id"]: r for r in rows}

    if view == "update_review":
        if not target:
            return {"error": "update_review requires `target` (the skill name)"}
        payload = _stage_update(target, rows)
        if "error" in payload:
            return payload
        _present_view(view, payload, source="agent")
        _log.info("present", view=view, target=target)
        return {"ok": True, "view": view}

    if view == "skill_card":
        row = by_id.get(target or "")
        if row is None:
            return {"error": f"no inventory row with id {target!r}"}
        payload = build_card_payload(row, rows)
        if not payload.get("read_error"):
            review.mark_reviewed(row["id"])  # #09: opening a card is an explicit review act

    elif view == "table":
        if not ids:
            return {"error": "table requires `ids` (the rows to show)"}
        if not isinstance(ids, list) or not all(isinstance(i, str) and i in by_id for i in ids):
            return {"error": "table ids must be inventory row ids"}
        try:
            page = review_pages.present_page(ids, page_id)
        except ValueError as exc:
            return {"error": str(exc)}
        _log.info("present", view=view, page_id=page["id"])
        workspace = _workspace()
        with workspace.transaction() as state:
            workspace._legacy(state)
            shared = next(item for item in state['sets'] if item['id'] == 'legacy-' + page['id'])
            shared.update(ids=ids,
                          revision=shared['revision'] + 1, author='Agent', updated_at=page['updated_at'])
        workspace.present({'kind': 'table', 'source': 'agent', 'ts': page['updated_at'],
                              'payload': {'rows': [by_id[i] for i in ids]}}, set_id='legacy-' + page['id'])
        return {"ok": True, "view": view, "page_id": page["id"]}

    elif view == "subgraph":
        if not target:
            return {"error": "subgraph requires `target` (the centre id)"}
        payload = _subgraph(target, rows)

    else:  # diff
        resolved = _pair_for(target, ids, by_id)
        if isinstance(resolved, dict):  # error
            return resolved
        left, right = resolved
        payload = {
            "left": {"label": left["id"], "content": _read_content(left)},
            "right": {"label": right["id"], "content": _read_content(right)},
        }

    _present_view(view, payload, source="agent")
    _log.info("present", view=view, target=target)
    return {"ok": True, "view": view}


@mcp.tool()
def get_diff(
    finding_id: str | None = None,
    ids: list[str] | None = None,
    context: int = 3,
    max_lines: int = MAX_DIFF_LINES,
) -> dict[str, Any]:
    """Unified diff between the two sides of a `divergence` or `conflict` finding —
    what actually differs, instead of both files in full.

    Prefer this over two `get_skill` calls when you only need to see what changed:
    fetching both sides of every divergence in a large pool runs to hundreds of
    thousands of tokens, and most divergent skills differ in a handful of lines.
    Reach for `get_skill` when you need a file's full context to rewrite it.

    Pass ``finding_id`` (the usual case) or an explicit ``ids=[left, right]``.
    Truncated at ``max_lines``; ``truncated`` says so, and the diff is not the whole
    story when it is set."""
    by_id = {r["id"]: r for r in build_inventory()}
    resolved = _pair_for(finding_id, ids, by_id)
    if isinstance(resolved, dict):  # error
        return resolved
    left, right = resolved

    lines = list(difflib.unified_diff(
        _read_content(left).splitlines(),
        _read_content(right).splitlines(),
        fromfile=left["id"], tofile=right["id"],
        lineterm="", n=context,
    ))
    truncated = len(lines) > max_lines
    return {
        "left": left["id"],
        "right": right["id"],
        "identical": not lines,
        "truncated": truncated,
        "diff": "\n".join(lines[:max_lines]),
    }


@mcp.tool()
def get_usage() -> dict[str, int]:
    """Observed usage aggregates: ``{skill_name: firing_count}`` from the derived
    index. Returns only counts (no raw transcript text ever crosses MCP). Empty
    until usage mining is opted in (default off)."""
    counts = usage_counts()
    _log.info("get_usage", skills=len(counts))
    return counts


@mcp.tool()
def get_priming_plan(top_n: int = 3) -> dict[str, Any]:
    """Budget-guarded proactive plan for connect-time analysis.

    Lint is free and already ran. This returns the top-``top_n`` **unresolved**
    findings by severity, split into ``cached`` (finding_id → prior analysis,
    costs 0 tokens) and ``needs_analysis`` (the findings you should actually
    analyse now — already capped by the per-session budget). After analysing a
    finding, call ``record_analysis`` so the next connect is a cache hit. Empty
    ``needs_analysis`` when the master off-switch is set."""
    plan = priming.priming_plan(top_n, _budget())
    _log.info("get_priming_plan", cached=len(plan["cached"]), needs=len(plan["needs_analysis"]))
    return plan


@mcp.tool()
def record_analysis(finding_id: str, analysis: str) -> dict[str, Any]:
    """Store your analysis of a finding, keyed on the referenced files' current
    hash, so re-connecting with nothing changed serves it for 0 tokens."""
    ok = priming.record_analysis(finding_id, analysis, _budget())
    return {"ok": ok}


@mcp.tool()
def merge_impact(skill: str) -> dict[str, Any]:
    """Blast radius of absorbing *skill* (by name): orchestrators that dispatch
    it (``subagent_type:`` references) + config files that mention it. Offer to
    fix these references in the same merge op."""
    return _merge_impact(skill)


@mcp.tool()
def stage_merge(absorbed: list[str], surviving: str, merged_description: str,
                merged_triggers: list[str]) -> dict[str, Any]:
    """Tier-1 staging (free, in-memory, no files written): preview a merge of
    the *absorbed* skills into *surviving*. Returns coverage (does the draft
    still activate on every phrase the parents caught?), new name-conflicts, and
    blast radius (the ⚡ orchestrator-break headline), then presents the review
    cockpit on the browser stage. Nothing is written until the agent, on the
    user's confirmation, snapshots and performs the edits itself.

    To act: `snapshot_files` → edit with your own tools → `commit_change(txn_id,
    "merge <absorbed> into <surviving>")`. Skipping the commit does not lose the edit,
    but it leaves it to be swept up later and labelled as an *external* change — your
    own work, filed under "something edited your skills and it was not skylls"."""
    review = _stage_merge(absorbed, surviving, merged_description, merged_triggers)
    _present_view("merge_review", review, source="agent")
    return review


@mcp.tool()
def stage_improve(skill: str, new_description: str) -> dict[str, Any]:
    """Tier-1 (in-memory) check of a proposed description rewrite for *skill*:
    does it still activate on the skill's trigger phrases (coverage), and does
    its worst overlap with a neighbour drop? Nothing is written; the agent
    rewrites with its own Edit tools and can undo via the snapshot store.

    To act: `snapshot_files` → edit with your own tools → `commit_change(txn_id,
    "improve description of <skill>")`, so the change lands as a reviewable commit
    rather than being mistaken later for an external edit."""
    return _stage_improve(skill, new_description)


@mcp.tool()
def stage_update(skill: str) -> dict[str, Any]:
    """Review an update to *skill* against its upstream — WITHOUT taking it.

    `claude plugin update` is a one-way door. This is the conversation before it: what
    upstream has that you lack, what you have that upstream lacks, and whether the two
    can be combined. Writes nothing.

    Verdicts: ``current`` (identical), ``behind`` (you never touched it — taking theirs
    loses nothing), ``ahead`` (upstream never moved), ``diverged`` (both moved — a real
    decision), ``no-upstream`` (origin unknown; skylls will not guess).

    ``base.how == "exact"`` means we found the upstream commit your copy was taken from,
    so the split between your changes and theirs is reliable. Otherwise the diff shows
    only how the two differ *now* — do not read it as "what you changed".

    Present it with ``present("update_review", target=<skill>)``. To act: `snapshot_files`
    → edit with your own tools → `commit_change(txn_id, "update <skill> from upstream")`;
    `undo(txn_id)` if it goes wrong."""
    result = _stage_update(skill, build_inventory())
    _log.info("stage_update", skill=skill, verdict=result.get("verdict"))
    return result


@mcp.tool()
def get_history(skill: str, limit: int = 20) -> dict[str, Any]:
    """What happened to this skill: commits touching its file, newest first, with sha,
    date, message and line delta. Reads the tracking repo (`skylls track`) — so it sees
    EVERY change, not only the ones skylls made.

    Pass an inventory id when a name is ambiguous. Untracked root: says so, and does not
    pretend the snapshot store is the file's history."""
    row = resolve_row(skill, build_inventory())
    if "error" in row:
        return row

    # The whole skill directory, not just SKILL.md: bundled resources are part of the
    # skill, and `revert` restores them — a change history that cannot see what revert
    # can undo is lying by omission.
    skill_dir = Path(row["path"])
    commits = track.history(skill_dir, limit=limit)
    if commits is None:
        return {"skill": row["id"], "tracked": False, "commits": [], "uncommitted": [],
                "detail": (
            f"{row['path']} is not under version control, so this skill has no history "
            f"to show. Start one: `skylls track --root <root>`. (skylls will not present "
            f"its snapshot store as 'the history' — that only knows what skylls itself "
            f"did, which is exactly how a corrupting external edit stays invisible.)"
        )}

    # An external edit is UNCOMMITTED — that is what makes it external. Showing only
    # committed history would hide the live corruption, which is the one thing here
    # that actually needs looking at.
    uncommitted = track.uncommitted_under(skill_dir)
    return {"skill": row["id"], "tracked": True, "path": str(skill_dir),
            "commits": commits, "uncommitted": uncommitted}


def revert(skill: str, commit: str) -> dict[str, Any]:
    """Put this skill's file back to its state at *commit* (see `get_history`).

    Destructive, so it takes the same route as merge/improve: snapshot first, and the
    returned ``txn_id`` undoes the revert itself. Writes ONLY this skill's file — never
    a whole-tree checkout."""
    path_guard.configure_defaults()
    row = resolve_row(skill, build_inventory())
    if "error" in row:
        return row

    skill_dir = Path(row["path"])
    was = track.files_at(skill_dir, commit)
    if was is None:
        return {"ok": False, "error": (
            f"{row['path']} is not under version control, so there is nothing to revert "
            f"to. Start a history: `skylls track --root <root>`."
        )}
    if not track.commit_exists(skill_dir, commit):
        return {"ok": False, "error": (
            f"no such commit {commit!r} in the repo holding {row['name']!r} — check the "
            f"sha against `get_history`."
        )}
    if not was:
        return {"ok": False, "error": (
            f"{row['name']!r} does not exist at {commit!r} — see `get_history` for the "
            f"commits that actually touch it."
        )}

    # Snapshot the whole directory, not just SKILL.md: a skill's bundled resources are
    # part of it, and a half-reverted skill looks repaired without being repaired.
    now = list(safefs.iter_files(skill_dir))
    try:
        safe = [path_guard.resolve_allowed(str(p), for_write=True) for p in now]
    except path_guard.PathGuardError as exc:
        return {"ok": False, "error": str(exc)}
    txn = _snapshots().snapshot_many(safe, f"revert to {commit[:8]}")

    # Commit whatever is uncommitted BEFORE overwriting it. A real corrupting edit is
    # uncommitted — that is what "external" means — so without this the `git checkout`
    # below would erase it from the work tree and it would never enter history at all.
    # The evidence of what went wrong is worth more than a tidy log.
    root = track.roots_for([skill_dir])
    pre = track.commit_all(root[0], "snapshot before external edit") if root else None
    if pre and pre["error"]:
        return {"ok": False, "txn_id": txn, "error": pre["error"]}

    # A file the bad commit *added* would otherwise survive the revert, leaving the skill
    # in a state that never existed. It is snapshotted above, so undo puts it back.
    for p in safe:
        if p not in was:
            p.unlink()
    if not track.restore_dir(skill_dir, commit):
        # The files above are already gone. Hand back the txn_id or the caller cannot undo.
        return {"ok": False, "txn_id": txn,
                "error": f"git could not restore {row['path']} at {commit!r}"}

    post = track.commit_all(root[0], f"revert {row['name']} to {commit[:8]}") if root else None
    if post and post["error"]:
        return {"ok": False, "txn_id": txn, "error": post["error"]}

    _log.info("reverted", skill=row["id"], commit=commit[:8], files=len(was), txn=txn)
    return {"ok": True, "skill": row["id"], "commit": commit, "txn_id": txn,
            "files": [str(p) for p in was],
            "commits": [c["sha"] for c in (pre, post) if c and c["sha"]]}


def snapshot_files(paths: list[str], provenance: str = "edit") -> dict[str, Any]:
    """Snapshot every file about to be edited/deleted, as one transaction, BEFORE
    the agent performs a merge or improve. Returns a ``txn_id`` for one-shot undo.

    Paths come from the agent, so they are confined to the skill/agent trees —
    skylls will not snapshot ``~/.ssh/id_rsa`` because something asked it to."""
    path_guard.configure_defaults()
    try:
        safe = [path_guard.resolve_allowed(p, for_write=True) for p in paths]
    except path_guard.PathGuardError as exc:
        return {"ok": False, "error": str(exc)}

    # Anything uncommitted at this moment was put there by something that is not skylls.
    # Commit it first so the agent's edit lands as its own reviewable diff instead of
    # being smeared together with an external change nobody has looked at yet.
    warnings = []
    for root in track.roots_for(safe):
        r = track.commit_all(root, "snapshot before external edit")
        if r["error"]:
            # Not fatal — the snapshot store still protects the edit. But the pre-state
            # did NOT reach git, so say so rather than let the agent assume it did.
            warnings.append({"root": str(root), "error": r["error"]})

    txn = _snapshots().snapshot_many(safe, provenance)
    return {"ok": True, "txn_id": txn, "warnings": warnings}


def _guard_transaction_paths(txn_id: str) -> dict[str, Any] | None:
    """Return an error result if any path in *txn_id* fails the write path guard."""
    path_guard.configure_defaults()
    try:
        for path in _snapshots().paths_in(txn_id):
            path_guard.resolve_allowed(str(path), for_write=True)
    except path_guard.PathGuardError as exc:
        return {"ok": False, "txn_id": txn_id, "error": str(exc)}
    return None


def commit_change(txn_id: str, message: str) -> dict[str, Any]:
    """Commit the edit you just made, naming the verb: ``merge foo into bar``,
    ``improve description of baz``. Call this AFTER a merge/improve edit, passing the
    ``txn_id`` from the ``snapshot_files`` you called before it — the two are a pair.

    A no-op on an untracked root: there is nowhere to write history, and skylls does not
    create a repo in your home directory uninvited (that is `skylls track`)."""
    refused = _guard_transaction_paths(txn_id)
    if refused is not None:
        return {**refused, "commits": [], "errors": [refused["error"]]}
    commits, errors = [], []
    for root in track.roots_for(_snapshots().paths_in(txn_id)):
        r = track.commit_all(root, message)
        if r["error"]:
            errors.append({"root": str(root), "error": r["error"]})
        elif r["sha"]:
            commits.append({"root": str(root), "sha": r["sha"]})
    # git refusing the commit is NOT success with an empty list: say so, or the agent
    # walks away believing its edit is recorded when nothing was written.
    return {"ok": not errors, "txn_id": txn_id, "commits": commits, "errors": errors}


def undo(txn_id: str) -> dict[str, Any]:
    """Undo a merge: restore every file in the transaction to its pre-op bytes,
    atomically (via the snapshot store)."""
    refused = _guard_transaction_paths(txn_id)
    if refused is not None:
        return refused
    try:
        _snapshots().restore_transaction(txn_id)
    except (KeyError, FileNotFoundError) as exc:
        return {"ok": False, "txn_id": txn_id, "error": str(exc)}
    return {"ok": True, "txn_id": txn_id}


WRITE_TOOL_NAMES = ("snapshot_files", "commit_change", "undo", "revert")


def write_mode_enabled(write: bool | None = None) -> bool:
    """CLI `write=True` wins; otherwise the config file and SKYLLS_WRITE decide."""
    if write is not None:
        return write
    from skylls.settings import load_settings
    return load_settings().mode.write


def configure_server(*, write: bool | None = None):
    """Register or remove write tools on the module MCP server."""
    enabled = write_mode_enabled(write)
    existing = {tool.name for tool in mcp._tool_manager.list_tools()}
    for name in WRITE_TOOL_NAMES:
        if enabled and name not in existing:
            mcp.add_tool(globals()[name])
        elif not enabled and name in existing:
            mcp.remove_tool(name)
    return mcp


def listed_tool_names(*, write: bool | None = None) -> list[str]:
    configure_server(write=write)
    return [tool.name for tool in mcp._tool_manager.list_tools()]


def run(write: bool | None = None) -> None:
    """Run the MCP server over stdio (blocks)."""
    configure_server(write=write)
    _log.info("starting skylls MCP server (stdio)", write=write_mode_enabled(write))
    # Logged, never printed: stdout is the MCP protocol channel here.
    # One summary. The full drift list is tens of thousands of lines here, and
    # each warning is written before mcp.run(). That fills the stderr pipe and
    # the client times out before the server can answer initialize.
    lines = track.startup_report(default_roots())
    if lines:
        _log.warning("drift", lines=len(lines))
    _workspace().start_usage_refresh()  # no-op unless opted in; keeps the derived index fresh
    mcp.run()


if __name__ == "__main__":
    run()
