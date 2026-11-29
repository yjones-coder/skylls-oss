"""Inventory assembly: scanner descriptors + parsers -> inventory rows.

The row dicts produced here ARE the JSON contract that the MCP tools
(`list_skills`, `get_skill`) and the browser rail both consume. One row per
skill / agent / config file, attributed to a **source** (claude / hermes /
plugin) and **scope** (global / project) by declared file location — not
guessed from path substrings.

Malformed frontmatter is a known real-world case, so a parse failure yields a
row with ``parse_error`` set rather than crashing the whole scan.
"""
from __future__ import annotations

from skylls import safefs

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from skylls.agent_parser import parse_agent
from skylls.logger import get_logger
from skylls.scanner import (
    FileType,
    scan,
    scan_agy_plugins,
    scan_codex_plugins,
    scan_grok_marketplace,
    scan_plugins,
)
from skylls.locations import (
    AGY_LEGACY_DIRS,
    SHARED_SKILL_HARNESSES,
    project_dirs,
)
from skylls.instruction_docs import discover_instruction_files, parse_instruction_markdown
from skylls.skill_parser import parse_skill
from skylls.skill_metadata import skill_metadata

_log = get_logger("inventory")


@dataclass(frozen=True)
class Root:
    """A scan root with its declared provenance."""
    path: Path
    source: str  # "codex" | "claude" | "hermes" | "agents" | "grok" | "agy"
    scope: str   # "global" | "project"
    harnesses: tuple[str, ...] = ()


def _root(path: Path, source: str, scope: str, harnesses: tuple[str, ...] | None = None) -> Root:
    return Root(path, source, scope, harnesses or (source,))



def _stays_inside(path: Path, container: Path) -> bool:
    """True when *path* resolves inside *container* (project roots must not escape)."""
    try:
        path.expanduser().resolve().relative_to(container.expanduser().resolve())
        return True
    except (ValueError, OSError):
        return False


def default_roots(project_root: Path | None = None) -> list[Root]:
    """The standard skill and agent roots: orchestrator trees, global and project.

    ``.agents/skills`` is the shared skill pack. Codex, Hermes, Grok and
    Antigravity (agy) also load it. The source stays ``agents`` so a shared
    copy is one row, with ``harnesses`` listing every loader.
    """
    home = Path.home()
    pr = (project_root or Path.cwd())
    roots: list[Root] = []
    def _add(path: Path, source: str, scope: str, harnesses: tuple[str, ...] | None = None, *, container: Path | None = None) -> None:
        if scope == "project" and not _stays_inside(path, container if container is not None else pr):
            return
        roots.append(_root(path, source, scope, harnesses))

    for base, scope in ((home, "global"), (pr, "project")):
        _add(base / ".codex" / "skills", "codex", scope)
        for source in ("claude", "hermes"):
            _add(base / f".{source}" / "skills", source, scope)
            _add(base / f".{source}" / "agents", source, scope)
        _add(base / ".agents" / "skills", "agents", scope, SHARED_SKILL_HARNESSES)
        _add(base / ".agents" / "agents", "agents", scope, SHARED_SKILL_HARNESSES)
        _add(base / ".grok" / "skills", "grok", scope)
    roots.append(_root(home / ".grok" / "bundled" / "skills", "grok", "global"))
    for path in (
        home / ".gemini" / "config" / "skills",
        home / ".gemini" / "antigravity-cli" / "skills",
        home / ".gemini" / "skills",
    ):
        roots.append(_root(path, "agy", "global"))
    roots.append(_root(home / ".gemini" / "config" / "agents", "agy", "global"))
    # Workspace .agents (and legacy names) at cwd and each parent up to the repo root.
    seen = {r.path.resolve() for r in roots}
    for base in project_dirs(pr):
        for folder in (".agents", *AGY_LEGACY_DIRS):
            source = "agents" if folder == ".agents" else "agy"
            harnesses = SHARED_SKILL_HARNESSES if folder == ".agents" else ("agy",)
            for kind in ("skills", "agents"):
                path = base / folder / kind
                scope = "project" if base != home else "global"
                if scope == "project" and not _stays_inside(path, base):
                    continue
                key = path.resolve()
                if key in seen:
                    continue
                seen.add(key)
                roots.append(_root(path, source, scope, harnesses))
    return roots


def _row_id(source: str, scope: str, kind: str, local: str) -> str:
    """Stable, unique id. *local* is the path relative to the scan root, so
    flat-vs-namespaced copies of the same name (real Hermes collisions) stay
    distinct while a normal top-level skill keeps a clean ``…:name`` id."""
    return f"{source}:{scope}:{kind}:{local}"


def _skill_row(fd, source: str, scope: str, local: str, plugin: str | None = None,
               harnesses: tuple[str, ...] = ()) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": _row_id(source, scope, "skill", local),
        "kind": "skill",
        "name": fd.name,
        "source": source,
        "scope": scope,
        "path": str(fd.path),
        "plugin": plugin,
        "parent_skill": None,
        "harnesses": list(harnesses or (source,)),
        "description": "",
        "triggers": [],
        "tags": [],
        "user_invokable": True,
        "parse_error": None,
    }
    try:
        s = parse_skill(fd.path)
        row.update(
            description=s.description,
            triggers=list(s.triggers),
            tags=list(s.tags),
            user_invokable=s.user_invokable,
        )
    except Exception as exc:
        row["parse_error"] = str(exc)
        _log.warning("skill parse failed", name=fd.name, error=str(exc))
    try:
        row.update(skill_metadata(fd.path))
    except Exception as exc:
        row["parse_error"] = row["parse_error"] or str(exc)
        _log.warning("skill metadata failed", name=fd.name, error=str(exc))
    return row


def _agent_row(fd, source: str, scope: str, local: str,
               harnesses: tuple[str, ...] = ()) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": _row_id(source, scope, "agent", local),
        "kind": "agent",
        "name": fd.name,
        "source": source,
        "scope": scope,
        "path": str(fd.path),
        "plugin": None,
        "parent_skill": fd.parent_skill,
        "harnesses": list(harnesses or (source,)),
        "description": "",
        "model": None,
        "tools": [],
        "parse_error": None,
    }
    try:
        a = parse_agent(fd.path)
        row.update(description=a.description, model=a.model, tools=list(a.tools))
    except Exception as exc:
        row["parse_error"] = str(exc)
        _log.warning("agent parse failed", name=fd.name, error=str(exc))
    return row


def _merge_harnesses(row: dict[str, Any], harnesses: tuple[str, ...], source: str) -> None:
    existing = list(row.get("harnesses") or (row.get("source") or source,))
    for name in harnesses or (source,):
        if name not in existing:
            existing.append(name)
    row["harnesses"] = existing


def _add_descriptor(
    fd,
    source: str,
    scope: str,
    local: str,
    rows: list[dict[str, Any]],
    seen_skill_paths: dict[Path, dict[str, Any]],
    seen_agent_paths: dict[Path, dict[str, Any]],
    plugin: str | None = None,
    harnesses: tuple[str, ...] = (),
) -> None:
    """Resolve and deduplicate a file descriptor, appending the constructed row."""
    tags = harnesses or (source,)
    if fd.file_type == FileType.SKILL:
        skill_path = (fd.path / "SKILL.md").resolve()
        if skill_path in seen_skill_paths:
            _merge_harnesses(seen_skill_paths[skill_path], tags, source)
            return
        row = _skill_row(fd, source, scope, local, plugin=plugin, harnesses=tags)
        seen_skill_paths[skill_path] = row
        rows.append(row)
    elif fd.file_type == FileType.AGENT:
        agent_path = fd.path.resolve()
        if agent_path in seen_agent_paths:
            _merge_harnesses(seen_agent_paths[agent_path], tags, source)
            return
        row = _agent_row(fd, source, scope, local, harnesses=tags)
        row["plugin"] = plugin
        seen_agent_paths[agent_path] = row
        rows.append(row)


def build_inventory(
    roots: list[Root] | None = None,
    *,
    include_plugins: bool = True,
    include_configs: bool = True,
) -> list[dict[str, Any]]:
    """Scan the declared roots and return inventory rows (the JSON contract)."""
    roots = default_roots() if roots is None else roots
    rows: list[dict[str, Any]] = []
    seen_skill_paths: dict[Path, dict[str, Any]] = {}
    seen_agent_paths: dict[Path, dict[str, Any]] = {}

    for root in roots:
        if not root.path.exists():
            continue
        for fd in scan([str(root.path)]):
            try:
                local = fd.path.relative_to(root.path).as_posix()
            except ValueError:
                local = fd.name
            _add_descriptor(
                fd, root.source, root.scope, local,
                rows, seen_skill_paths, seen_agent_paths,
                harnesses=root.harnesses or (root.source,),
            )

    if include_plugins:
        for fd in scan_plugins():
            plugin = fd.plugin or (fd.path.parts[-2] if len(fd.path.parts) >= 2 else None)
            local = f"{plugin}/{fd.name}"
            _add_descriptor(
                fd, "plugin", "global", local,
                rows, seen_skill_paths, seen_agent_paths, plugin=plugin,
                harnesses=("claude",),
            )

        for fd in scan_codex_plugins():
            plugin = fd.plugin
            local = f"{plugin}/{fd.name}" if plugin else fd.name
            _add_descriptor(
                fd, "codex", "global", local,
                rows, seen_skill_paths, seen_agent_paths, plugin=plugin,
                harnesses=("codex",),
            )

        marketplace_cache_root = Path.home() / ".grok" / "marketplace-cache"
        for fd in scan_grok_marketplace():
            try:
                local = fd.path.relative_to(marketplace_cache_root).as_posix()
            except ValueError:
                local = fd.name
            _add_descriptor(
                fd, "grok", "global", local,
                rows, seen_skill_paths, seen_agent_paths, plugin=fd.plugin,
                harnesses=("grok",),
            )

        for fd in scan_agy_plugins():
            plugin = fd.plugin
            local = f"{plugin}/{fd.name}" if plugin else fd.name
            _add_descriptor(
                fd, "agy", "global", local,
                rows, seen_skill_paths, seen_agent_paths, plugin=plugin,
                harnesses=("agy",),
            )

    if include_configs:
        for item in discover_instruction_files():
            description = ""
            sections: list = []
            parse_error = None
            try:
                doc = parse_instruction_markdown(safefs.read_text(item.path))
                description = doc.description
                sections = list(doc.sections)
            except (OSError, UnicodeDecodeError) as exc:
                parse_error = str(exc)
            rows.append({
                "id": _row_id(item.source, item.scope, "config", item.name),
                "kind": "config",
                "name": item.name,
                "source": item.source,
                "scope": item.scope,
                "path": str(item.path),
                "plugin": None,
                "parent_skill": None,
                "description": description,
                "sections": sections,
                "harnesses": list(item.harnesses),
                "parse_error": parse_error,
            })

    # Observed usage counts (empty until mining is opted in; keyed by skill name).
    from skylls.review import is_reviewed, provenance
    from skylls.usage import usage_counts
    counts = usage_counts()
    for r in rows:
        if r["kind"] in ("skill", "agent"):
            r["usage_count"] = counts.get(r["name"], 0)
            # #09 living-pool state: new/unreviewed until reviewed; origin by location.
            r["reviewed"] = is_reviewed(r["id"])
            r["provenance"] = provenance(Path(r["path"]))

    _log.info("inventory built", rows=len(rows))
    return rows


if __name__ == "__main__":  # ponytail: self-check on the real pool
    inv = build_inventory()
    from collections import Counter
    by = Counter((r["source"], r["scope"], r["kind"]) for r in inv)
    assert inv, "expected a non-empty inventory on this machine"
    assert any(r["kind"] == "skill" for r in inv), "no skills found"
    assert all(r["id"] for r in inv), "every row needs a stable id"
    assert len({r["id"] for r in inv}) == len(inv), "row ids must be unique"
    print(f"{len(inv)} rows")
    for k, n in sorted(by.items()):
        print(f"  {k}: {n}")
