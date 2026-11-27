"""Parse and discover AGENTS.md, CLAUDE.md and GEMINI.md instruction files."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from skylls.locations import claude_instruction_dirs, project_dirs
from skylls import safefs
from skylls.scanner import FileType


@dataclass(frozen=True)
class InstructionDoc:
    description: str
    sections: list[dict[str, str]]


_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")


def parse_instruction_markdown(text: str) -> InstructionDoc:
    """Split a markdown instruction file into a description and headed sections."""
    lines = text.replace("\r\n", "\n").split("\n")
    sections: list[dict[str, str]] = []
    current_heading = ""
    current_body: list[str] = []

    def flush() -> None:
        body = "\n".join(current_body).strip()
        if current_heading or body:
            sections.append({"heading": current_heading, "body": body})

    for line in lines:
        match = _HEADING.match(line.strip())
        if match:
            flush()
            current_heading = match.group(2).strip()
            current_body = []
        else:
            current_body.append(line)
    flush()

    description = ""
    if sections:
        first = sections[0]
        description = first["body"].split("\n\n")[0].strip() if first["body"] else first["heading"]
    return InstructionDoc(description=description, sections=sections)


@dataclass
class InstructionFile:
    path: Path
    file_type: FileType
    source: str
    scope: str
    harnesses: list[str]
    name: str


def _type_for(path: Path) -> FileType | None:
    name = path.name
    if name in {"CLAUDE.md", "CLAUDE.local.md"}:
        return FileType.CLAUDE_MD
    if name in {"AGENTS.md", "AGENTS.override.md"}:
        return FileType.AGENTS_MD
    if name == "GEMINI.md":
        return FileType.GEMINI_MD
    return None


def _add(files: list[InstructionFile], seen: dict[tuple[int, int], InstructionFile],
         path: Path, *, source: str, scope: str, harness: str, name: str) -> None:
    if not safefs.is_file(path):
        return
    try:
        st = safefs.lstat(path)
    except safefs.SafeFSError:
        return
    if st.st_size == 0:
        return
    key = (st.st_dev, st.st_ino)
    file_type = _type_for(path)
    if file_type is None:
        return
    existing = seen.get(key)
    if existing:
        if harness not in existing.harnesses:
            existing.harnesses.append(harness)
        return
    item = InstructionFile(path=path, file_type=file_type, source=source,
                           scope=scope, harnesses=[harness], name=name)
    seen[key] = item
    files.append(item)


def discover_instruction_files(
    home: Path | None = None,
    cwd: Path | None = None,
) -> list[InstructionFile]:
    """Find instruction files each harness actually loads from this home and cwd."""
    home = (home or Path.home()).resolve()
    cwd = (cwd or Path.cwd()).resolve()
    files: list[InstructionFile] = []
    seen: dict[tuple[int, int], InstructionFile] = {}

    # Claude: user file, project CLAUDE.md / .claude/CLAUDE.md, parents, local notes.
    _add(files, seen, home / ".claude" / "CLAUDE.md",
         source="claude", scope="global", harness="claude", name="claude_md:global")
    for directory in claude_instruction_dirs(cwd):
        scope = "global" if directory == home else "project"
        rel = "home" if directory == home else directory.name
        _add(files, seen, directory / "CLAUDE.md",
             source="claude", scope=scope, harness="claude", name=f"claude_md:{rel}")
        _add(files, seen, directory / ".claude" / "CLAUDE.md",
             source="claude", scope=scope, harness="claude", name=f"claude_md:{rel}-dot")
        _add(files, seen, directory / "CLAUDE.local.md",
             source="claude", scope=scope, harness="claude", name=f"claude_local:{rel}")
    managed = Path("/etc/claude-code/CLAUDE.md")
    _add(files, seen, managed, source="claude", scope="global", harness="claude",
         name="claude_md:managed")

    # Claude reads AGENTS.md only when no CLAUDE.md or CLAUDE.local.md exists
    # in the working directory or above it.
    claude_has_claude_md = any(
        item.file_type == FileType.CLAUDE_MD and "claude" in item.harnesses
        and item.path.name in {"CLAUDE.md", "CLAUDE.local.md"}
        and item.scope in {"project", "global"}
        for item in files
        if item.path.is_relative_to(cwd) or cwd.is_relative_to(item.path.parent)
        or item.path == home / ".claude" / "CLAUDE.md"
    )
    # User-global ~/.claude/CLAUDE.md does not by itself block project AGENTS.md
    # according to the published table: "no CLAUDE.md or CLAUDE.local.md in your
    # working directory or above it". The user file is not above the project,
    # so only project-tree CLAUDE files block AGENTS.md.
    claude_project_instructions = any(
        item.file_type == FileType.CLAUDE_MD
        and item.path != home / ".claude" / "CLAUDE.md"
        and item.path != managed
        for item in files
    )
    if not claude_project_instructions:
        for directory in claude_instruction_dirs(cwd):
            _add(files, seen, directory / "AGENTS.md",
                 source="agents", scope="project", harness="claude",
                 name=f"agents_md:{directory.name}")
            _add(files, seen, directory / ".claude" / "AGENTS.md",
                 source="agents", scope="project", harness="claude",
                 name=f"agents_md:{directory.name}-dot")

    # Codex: one global file (override preferred), then repo root down to cwd.
    codex_home = home / ".codex"
    if safefs.is_file(codex_home / "AGENTS.override.md") and safefs.lstat(codex_home / "AGENTS.override.md").st_size:
        _add(files, seen, codex_home / "AGENTS.override.md",
             source="codex", scope="global", harness="codex", name="agents_md:codex-global")
    else:
        _add(files, seen, codex_home / "AGENTS.md",
             source="codex", scope="global", harness="codex", name="agents_md:codex-global")
    for directory in reversed(project_dirs(cwd)):
        override = directory / "AGENTS.override.md"
        standard = directory / "AGENTS.md"
        chosen = override if safefs.is_file(override) and safefs.lstat(override).st_size else standard
        _add(files, seen, chosen, source="agents" if chosen.name == "AGENTS.md" else "codex",
             scope="project", harness="codex",
             name=f"agents_md:codex-{directory.name}")

    # Antigravity / Gemini personal and workspace instruction files.
    for path, name in (
        (home / ".gemini" / "AGENTS.md", "agents_md:gemini-home"),
        (home / ".gemini" / "GEMINI.md", "gemini_md:gemini-home"),
        (home / ".gemini" / "config" / "AGENTS.md", "agents_md:gemini-config"),
        (home / ".gemini" / "config" / "GEMINI.md", "gemini_md:gemini-config"),
    ):
        file_type = _type_for(path)
        source = "agy" if file_type == FileType.GEMINI_MD else "agents"
        _add(files, seen, path, source=source, scope="global", harness="agy", name=name)
    for directory in project_dirs(cwd):
        for path, name in (
            (directory / "AGENTS.md", f"agents_md:agy-{directory.name}"),
            (directory / "GEMINI.md", f"gemini_md:agy-{directory.name}"),
            (directory / ".agents" / "AGENTS.md", f"agents_md:agy-dir-{directory.name}"),
            (directory / ".agents" / "GEMINI.md", f"gemini_md:agy-dir-{directory.name}"),
        ):
            file_type = _type_for(path)
            source = "agy" if file_type == FileType.GEMINI_MD else "agents"
            _add(files, seen, path, source=source, scope="project", harness="agy", name=name)

    return files
