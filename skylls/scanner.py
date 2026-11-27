"""Scanner: walks configured scan paths and discovers skill, agent, and plugin files.

Discovery only — no parsing of file content.
Skips symlinks; tracks (device, inode) pairs to prevent traversal loops.
"""
from __future__ import annotations

from skylls import safefs

import json
from dataclasses import dataclass
from enum import Enum, auto
from pathlib import Path

from skylls.logger import get_logger

_log = get_logger("scanner")


class FileType(Enum):
    SKILL = auto()
    AGENT = auto()
    CLAUDE_MD = auto()
    AGENTS_MD = auto()
    GEMINI_MD = auto()


@dataclass(frozen=True)
class FileDescriptor:
    """Lightweight descriptor returned by the scanner — no parsed content."""
    path: Path
    name: str
    file_type: FileType
    parent_skill: str | None = None  # set for Hermes-style nested agents
    plugin: str | None = None


def scan(raw_paths: list[str]) -> list[FileDescriptor]:
    """Walk each path in *raw_paths* and return all discovered FileDescriptors.

    Rules:
    - Skill: a directory that contains a file named ``SKILL.md``.
    - Agent: a ``*.md`` file found directly inside a scan root that looks like
      an agents directory (scan root itself has no SKILL.md children at top
      level — agents/*.md pattern).
    - Symlinked directories are skipped.
    - (device, inode) deduplication across all scan paths.
    """
    seen_inodes: set[tuple[int, int]] = set()
    results: list[FileDescriptor] = []

    for raw in raw_paths:
        root = Path(raw).expanduser()
        if not root.exists():
            _log.warning("scan path does not exist, skipping", path=str(root))
            continue

        # Track root inode
        root_stat = safefs.lstat(root)
        root_key = (root_stat.st_dev, root_stat.st_ino)
        if root_key in seen_inodes:
            _log.debug("scan root already visited, skipping", path=str(root))
            continue
        seen_inodes.add(root_key)

        _log.debug("scanning path", path=str(root))
        _discover_in_root(root, seen_inodes, results)

    _log.info("scan complete", total_descriptors=len(results))
    return results


def _discover_in_root(
    root: Path,
    seen_inodes: set[tuple[int, int]],
    results: list[FileDescriptor],
    *,
    depth: int = 0,
    plugin: str | None = None,
) -> None:
    """Discover skill directories and agent .md files under *root*.

    Agent .md files are only picked up at depth 0 (directly inside the scan
    root).  Subdirectories without SKILL.md are recursed one level deeper to
    support plugin namespace layouts (e.g. ``cloudflare/wrangler/SKILL.md``)
    and narrowly scoped system roots (e.g. ``.codex/skills/.system``).
    """
    for entry in safefs.iterdir(root):
        # Skip symlinks
        if entry.is_symlink():
            _log.debug("skipping symlink", path=str(entry))
            continue

        # Dot-directories below a scan root are not live skills — `.archive/` is the
        # common one, and the orchestrator will not load from it either. Auditing them
        # invents conflicts and overlaps against skills that can never fire. (Same
        # policy path_guard already applies to agent-supplied paths.)
        # Narrowly scoped exception: .codex/skills/.system
        if entry.name.startswith("."):
            is_codex_system = (
                entry.name == ".system"
                and (
                    root.parts[-2:] == (".codex", "skills")
                    or (root.name == "skills" and ".codex" in root.parts)
                )
            )
            if not is_codex_system:
                _log.debug("skipping dot-entry", path=str(entry))
                continue

        if safefs.is_dir(entry):
            try:
                entry_stat = safefs.lstat(entry)
            except OSError:
                continue
            inode_key = (entry_stat.st_dev, entry_stat.st_ino)
            if inode_key in seen_inodes:
                _log.debug("directory already visited, skipping", path=str(entry))
                continue
            seen_inodes.add(inode_key)

            # Hermes nests agents under an agents/ dir — per-skill
            # (<skill>/agents/) or shared (<x>-shared/agents/). Harvest wherever.
            _discover_nested_agents(entry, results, plugin=plugin)

            skill_md = entry / "SKILL.md"
            if skill_md.is_symlink():
                _log.debug("skipping symlinked SKILL.md", path=str(skill_md))
                continue
            if safefs.is_file(skill_md):
                _log.debug("found skill directory", name=entry.name, path=str(entry))
                results.append(FileDescriptor(
                    path=entry,
                    name=entry.name,
                    file_type=FileType.SKILL,
                    plugin=plugin,
                ))
            elif depth == 0 and root.name == "agents":
                agent_md = entry / "agent.md"
                if safefs.is_file(agent_md) and not agent_md.is_symlink():
                    _log.debug("found nested agent.md", name=entry.name, path=str(agent_md))
                    results.append(FileDescriptor(
                        path=agent_md,
                        name=entry.name,
                        file_type=FileType.AGENT,
                        plugin=plugin,
                    ))
            elif depth == 0:
                # Recurse one level for plugin namespacing (e.g. cloudflare/wrangler/)
                _discover_in_root(
                    entry, seen_inodes, results,
                    depth=depth + 1, plugin=plugin,
                )

        elif depth == 0 and not entry.is_symlink() and safefs.is_file(entry) and entry.suffix == ".md" and entry.stem != "SKILL":
            # Agent definition file: *.md directly in scan root
            _log.debug("found agent file", name=entry.stem, path=str(entry))
            results.append(FileDescriptor(
                path=entry,
                name=entry.stem,
                file_type=FileType.AGENT,
                plugin=plugin,
            ))


def _discover_nested_agents(
    skill_dir: Path,
    results: list[FileDescriptor],
    plugin: str | None = None,
) -> None:
    """Register Hermes-style nested agents: ``<skill_dir>/agents/*.md``.

    Claude keeps agents flat under ``~/.claude/agents``; Hermes nests them per
    skill. Attribute each to its parent skill so the inventory can group them.
    """
    agents_dir = skill_dir / "agents"
    if agents_dir.is_symlink() or not safefs.is_dir(agents_dir):
        return
    for f in sorted(safefs.iterdir(agents_dir)):
        if f.is_symlink() or not safefs.is_file(f) or f.suffix != ".md":
            continue
        _log.debug("found nested agent", name=f.stem, parent=skill_dir.name)
        results.append(FileDescriptor(
            path=f,
            name=f.stem,
            file_type=FileType.AGENT,
            parent_skill=skill_dir.name,
            plugin=plugin,
        ))


def scan_plugins(
    plugins_base: Path | None = None,
) -> list[FileDescriptor]:
    """Auto-discover plugin skills from ``~/.claude/plugins``.

    Reads ``installed_plugins.json`` (format: one ``<plugin>@<marketplace>`` entry
    per line), resolves the **latest cached version** of each plugin (by mtime),
    and scans its ``skills/`` sub-directory for SKILL.md directories.

    Safe to call when the plugins directory doesn't exist — returns [] in that case.

    Parameters
    ----------
    plugins_base :
        Override the base plugins directory (default: ``~/.claude/plugins``).
        Mainly useful for tests.
    """
    if plugins_base is None:
        plugins_base = Path.home() / ".claude" / "plugins"

    installed_path = plugins_base / "installed_plugins.json"
    cache_root = plugins_base / "cache"

    if not safefs.is_file(installed_path):
        _log.debug(
            "installed_plugins.json not found — plugin auto-discovery skipped",
            path=str(installed_path),
        )
        return []

    try:
        data = json.loads(safefs.read_text(installed_path, errors="replace"))
    except (OSError, json.JSONDecodeError) as exc:
        _log.warning("could not parse installed_plugins.json", error=str(exc))
        return []

    # Format v2: {"version": 2, "plugins": {"<plugin>@<marketplace>": [{"installPath": "...", ...}]}}
    plugins_dict: dict = data.get("plugins", {})
    if not plugins_dict:
        _log.debug("installed_plugins.json has no plugins entries")
        return []

    results: list[FileDescriptor] = []
    seen_inodes: set[tuple[int, int]] = set()

    for plugin_key, installations in plugins_dict.items():
        if not installations:
            continue

        # Multiple installations per plugin are possible (user + project scopes).
        # Use the most recently updated one.
        best = max(installations, key=lambda i: i.get("lastUpdated", ""))
        install_path_str = best.get("installPath", "")
        if not install_path_str:
            _log.debug("no installPath for plugin", plugin=plugin_key)
            continue

        skills_dir = Path(install_path_str) / "skills"
        if not safefs.is_dir(skills_dir):
            _log.debug(
                "plugin has no skills/ directory",
                plugin=plugin_key,
                install_path=install_path_str,
            )
            continue

        before = len(results)
        plugin_name = plugin_key.partition("@")[0]
        _discover_in_root(skills_dir, seen_inodes, results, plugin=plugin_name)
        found = len(results) - before
        _log.debug(
            "plugin skills discovered",
            plugin=plugin_key,
            version=best.get("version", "?"),
            skills_found=found,
        )

    _log.info(
        "plugin scan complete",
        plugins_checked=len(plugins_dict),
        skills_found=len(results),
    )
    return results


def scan_codex_plugins(
    plugins_base: Path | None = None,
) -> list[FileDescriptor]:
    """Auto-discover installed plugin skills from ~/.codex/plugins.

    Discovers skills under:
      .codex/plugins/cache/<marketplace>/<plugin>/<version>/skills

    Excludes .codex/.tmp, sessions, test fixtures, and non-skill files.
    Safe to call when the plugins directory does not exist.
    """
    if plugins_base is None:
        plugins_base = Path.home() / ".codex" / "plugins"

    if any(p == ".tmp" for p in plugins_base.parts):
        _log.debug("skipping .tmp codex plugins base", path=str(plugins_base))
        return []

    cache_root = plugins_base / "cache"
    if not safefs.is_dir(cache_root):
        _log.debug("codex plugin cache not found", path=str(cache_root))
        return []

    results: list[FileDescriptor] = []
    seen_inodes: set[tuple[int, int]] = set()

    for marketplace_dir in sorted(safefs.iterdir(cache_root)):
        if marketplace_dir.is_symlink() or not safefs.is_dir(marketplace_dir) or marketplace_dir.name.startswith("."):
            continue
        if marketplace_dir.name in ("tests", "fixtures", "sessions", ".tmp"):
            continue
        for plugin_dir in sorted(safefs.iterdir(marketplace_dir)):
            if plugin_dir.is_symlink() or not safefs.is_dir(plugin_dir) or plugin_dir.name.startswith("."):
                continue
            if plugin_dir.name in ("tests", "fixtures", "sessions", ".tmp"):
                continue
            version_dirs = [
                d for d in safefs.iterdir(plugin_dir)
                if safefs.is_dir(d) and not d.is_symlink() and not d.name.startswith(".")
                and d.name not in ("tests", "fixtures", "sessions", ".tmp")
            ]
            if not version_dirs:
                continue
            best_version = max(version_dirs, key=lambda d: safefs.lstat(d).st_mtime if d.exists() else 0)
            skills_dir = best_version / "skills"
            if not safefs.is_dir(skills_dir) or skills_dir.is_symlink():
                continue
            before = len(results)
            _discover_in_root(skills_dir, seen_inodes, results, plugin=plugin_dir.name)
            _log.debug(
                "codex plugin skills discovered",
                plugin=plugin_dir.name,
                skills_found=len(results) - before,
            )

    _log.info("codex plugin scan complete", skills_found=len(results))
    return results


def scan_grok_marketplace(
    marketplace_base: Path | None = None,
) -> list[FileDescriptor]:
    """Auto-discover live skill/plugin directories under ~/.grok/marketplace-cache.

    Excludes .codex/.tmp, Grok tests/fixtures, sessions, and non-skill Markdown.
    Safe to call when the directory does not exist.
    """
    if marketplace_base is None:
        marketplace_base = Path.home() / ".grok" / "marketplace-cache"

    if any(p == ".tmp" for p in marketplace_base.parts):
        return []

    if not safefs.is_dir(marketplace_base):
        _log.debug("grok marketplace cache not found", path=str(marketplace_base))
        return []

    results: list[FileDescriptor] = []
    seen_inodes: set[tuple[int, int]] = set()
    excluded_names = {"tests", "fixtures", "sessions", ".tmp", "node_modules"}

    for repo_dir in sorted(safefs.iterdir(marketplace_base)):
        if repo_dir.is_symlink() or not safefs.is_dir(repo_dir) or repo_dir.name.startswith("."):
            continue
        if repo_dir.name in excluded_names:
            continue

        _discover_grok_repo(repo_dir, seen_inodes, results, excluded_names, repo_root=repo_dir)

    _log.info("grok marketplace scan complete", skills_found=len(results))
    return results


def _discover_grok_repo(
    curr_dir: Path,
    seen_inodes: set[tuple[int, int]],
    results: list[FileDescriptor],
    excluded_names: set[str],
    *,
    repo_root: Path,
    current_plugin: str | None = None,
) -> None:
    """Recursively discover skill directories containing SKILL.md under a grok marketplace repo."""
    for entry in sorted(safefs.iterdir(curr_dir)):
        if entry.is_symlink():
            continue
        if entry.name.startswith("."):
            continue
        if entry.name in excluded_names:
            continue
        if not safefs.is_dir(entry):
            continue

        try:
            entry_stat = safefs.lstat(entry)
        except OSError:
            continue
        inode_key = (entry_stat.st_dev, entry_stat.st_ino)
        if inode_key in seen_inodes:
            continue
        seen_inodes.add(inode_key)

        skill_md = entry / "SKILL.md"
        if skill_md.is_symlink():
            continue
        if safefs.is_file(skill_md):
            plugin = current_plugin
            if plugin is None:
                # Infer plugin if under plugins/<p>/skills/<s> or <p>/skills/<s>
                rel_parts = entry.relative_to(repo_root).parts
                if len(rel_parts) >= 3 and rel_parts[-2] == "skills":
                    plugin = rel_parts[-3]
                elif len(rel_parts) >= 2 and rel_parts[0] in ("plugins", "external_plugins"):
                    plugin = rel_parts[1]
            _discover_nested_agents(entry, results, plugin=plugin)
            results.append(FileDescriptor(
                path=entry,
                name=entry.name,
                file_type=FileType.SKILL,
                plugin=plugin,
            ))
        else:
            next_plugin = current_plugin
            if curr_dir.name in ("plugins", "external_plugins"):
                next_plugin = entry.name
            _discover_grok_repo(
                entry, seen_inodes, results, excluded_names,
                repo_root=repo_root, current_plugin=next_plugin,
            )


def scan_agy_plugins(
    plugins_base: Path | None = None,
) -> list[FileDescriptor]:
    """Discover skills under ``~/.gemini/config/plugins``.

    A plugin is a directory that contains ``plugin.json`` in itself or in a
    ``.antigravity-plugin`` / ``.gemini-plugin`` subfolder, plus a ``skills/``
    directory. Safe to call when the folder does not exist.
    """
    if plugins_base is None:
        plugins_base = Path.home() / ".gemini" / "config" / "plugins"
    if not safefs.is_dir(plugins_base) or plugins_base.is_symlink():
        return []

    results: list[FileDescriptor] = []
    seen_inodes: set[tuple[int, int]] = set()
    for plugin_dir in sorted(safefs.iterdir(plugins_base)):
        if plugin_dir.is_symlink() or not safefs.is_dir(plugin_dir) or plugin_dir.name.startswith("."):
            continue
        manifest_dirs = (
            plugin_dir,
            plugin_dir / ".antigravity-plugin",
            plugin_dir / ".gemini-plugin",
        )
        if not any(safefs.is_file(d / "plugin.json") for d in manifest_dirs):
            # Still accept a skills/ directory so a partial fixture is visible.
            if not safefs.is_dir(plugin_dir / "skills"):
                continue
        skills_dir = plugin_dir / "skills"
        for d in manifest_dirs:
            if safefs.is_dir(d / "skills"):
                skills_dir = d / "skills"
                break
        if not safefs.is_dir(skills_dir) or skills_dir.is_symlink():
            continue
        before = len(results)
        _discover_in_root(skills_dir, seen_inodes, results, plugin=plugin_dir.name)
        _log.debug(
            "agy plugin skills discovered",
            plugin=plugin_dir.name,
            skills_found=len(results) - before,
        )
    _log.info("agy plugin scan complete", skills_found=len(results))
    return results


def scan_config_files(extra_paths: list[str] | None = None) -> list[FileDescriptor]:
    """Discover CLAUDE.md and AGENTS.md config files.

    Always checks:
    - ``~/.claude/CLAUDE.md``  → FileType.CLAUDE_MD  (name: "claude_md:global")
    - ``./CLAUDE.md``          → FileType.CLAUDE_MD  (name: "claude_md:project")
    - ``~/.claude/AGENTS.md``  → FileType.AGENTS_MD  (name: "agents_md:global")
    - ``./AGENTS.md``          → FileType.AGENTS_MD  (name: "agents_md:project")
    - Any paths in ``extra_paths`` (if provided)

    Uses (device, inode) deduplication so the same physical file is never
    returned twice (e.g. when CWD is ``~/.claude/``).
    """
    seen_inodes: set[tuple[int, int]] = set()
    results: list[FileDescriptor] = []

    def _try_add(path: Path, name: str, file_type: FileType) -> None:
        """Add *path* to results if it exists and hasn't been seen before."""
        if not path.exists() or not safefs.is_file(path):
            return
        try:
            st = safefs.lstat(path)
        except OSError:
            return
        key = (st.st_dev, st.st_ino)
        if key in seen_inodes:
            _log.debug("config file already seen (dedup), skipping", path=str(path))
            return
        seen_inodes.add(key)
        _log.debug("found config file", name=name, path=str(path), type=file_type.name)
        results.append(FileDescriptor(path=path, name=name, file_type=file_type))

    home_claude = Path.home() / ".claude"
    cwd = Path.cwd()

    _try_add(home_claude / "CLAUDE.md", "claude_md:global", FileType.CLAUDE_MD)
    _try_add(cwd / "CLAUDE.md", "claude_md:project", FileType.CLAUDE_MD)
    _try_add(home_claude / "AGENTS.md", "agents_md:global", FileType.AGENTS_MD)
    _try_add(cwd / "AGENTS.md", "agents_md:project", FileType.AGENTS_MD)

    if extra_paths:
        for raw in extra_paths:
            p = Path(raw).expanduser().resolve()
            # Determine file_type from filename
            if p.name == "CLAUDE.md":
                ft = FileType.CLAUDE_MD
                name = f"claude_md:{raw}"
            elif p.name == "AGENTS.md":
                ft = FileType.AGENTS_MD
                name = f"agents_md:{raw}"
            else:
                _log.warning("extra_paths entry is not CLAUDE.md or AGENTS.md, skipping", path=raw)
                continue
            _try_add(p, name, ft)

    _log.info("config file scan complete", found=len(results))
    return results
