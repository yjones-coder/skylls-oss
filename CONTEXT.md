# Skylls

Skylls is a local skill auditor and manager for Codex, Claude Code, Hermes,
Grok and Antigravity. It scans local skill and agent trees, reports findings,
and lets a connected agent act on them over MCP. The browser companion is a
loopback audit workspace.

## Language

Use these names consistently in docs and contributor notes.

**Skill.** A named, invokable capability identified by its directory name.
`SKILL.md` is its primary identity source. Supporting files belong to the
skill and are not separate entities.

**Agent file.** A dispatch-only capability defined by a file in an
orchestrator agent directory, for example `~/.claude/agents/`. The user does
not invoke it directly.

**Plugin.** A versioned, installable package that contributes skills under a
shared namespace.

**Source.** The scan tree a skill was found in: `.codex`, `.claude`,
`.hermes`, `.agents`, `.grok`, Antigravity paths, or a plugin. This is the
`source` field on an inventory row.

**Finding.** A deterministic report of divergence, conflict, overlap, gap,
unreachable, untracked, or new.

**Write mode.** Off by default. When it is on, MCP registers tools that can
change local skill files after an explicit action.

Do not hard-code a machine username in fixtures or docs. Use `~` or a generic
path such as `/home/user`.
