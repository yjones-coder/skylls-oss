# Local invocation evidence

Qualified on 2026-11-06. The collectors read local records only after the shared
usage opt-in. They export derived event identity, name, recorded location when
available, origin and time; they never export conversation bodies.

## Claude Code

The inspected installed writer is Claude Code 2.1.318. Its official
[hook reference](https://code.claude.com/docs/en/hooks#posttooluse) defines
successful PostToolUse records and stable `session_id` / `tool_use_id` linkage.
The [skills reference](https://code.claude.com/docs/en/skills) distinguishes
explicit commands, model invocation and ordinary built-in commands.

The history collector requires a native Skill tool-use block and a matching
successful tool result. Failure wins if inconsistent records reuse the same ID.
A pending call, ordinary file read or supporting-file inspection does not prove
activation. A structured model-issued call proves selection beyond the message's
role alone. An unqualified envelope retains Unknown origin.

A source-human command can establish Human origin when its native parent chain
connects it to that successful load. A direct command with a loaded-skill body
can establish one Human invocation without a Skill tool call. A bare command
name cannot distinguish a built-in command or an unsuccessful request. Such
requests do not become successful activations. The standalone command UUID is
aliased to its eventual native call so history/hook replays still count once.

The inspected writer has explicit `origin.kind` human and machine-origin
variants. Meta, sidechain, tool-companion, compact-summary and synthetic input
flags prevent command-looking text from being classified as a human invocation.
Absent provenance remains Unknown. Name and timestamp proximity are not native
command correlation.

Only the inspected writer version can establish complete source coverage.
Unknown versions, malformed records, missing completion evidence and unresolved
origin make coverage Partial. Known positive evidence remains useful. Missing
or empty unqualified sources cannot establish non-use. Older transcripts may
therefore show less precise origin coverage than newer records.

A history timestamp refines a hook's live observation timestamp for the same
native call. Explicitly invalid or timezone-ambiguous timestamps are excluded.
The collector does not infer historical directories or whole-skill versions
from the current installation.

## Hermes

No local Hermes runtime version was established on this host. The structural
source contract was inspected at upstream revision
[`b2e4ded57c795542f5d058c4e13daa5dd7aa0d77`](https://github.com/NousResearch/hermes-agent/tree/b2e4ded57c795542f5d058c4e13daa5dd7aa0d77),
committed 2026-11-06T16:55:38Z. Relevant primary sources are:

- [skill_view implementation](https://github.com/NousResearch/hermes-agent/blob/b2e4ded57c795542f5d058c4e13daa5dd7aa0d77/tools/skills_tool.py)
- [skill command rendering](https://github.com/NousResearch/hermes-agent/blob/b2e4ded57c795542f5d058c4e13daa5dd7aa0d77/agent/skill_commands.py)
- [schema 32](https://github.com/NousResearch/hermes-agent/blob/b2e4ded57c795542f5d058c4e13daa5dd7aa0d77/hermes_state_common.py)
- [native message identity persistence](https://github.com/NousResearch/hermes-agent/blob/b2e4ded57c795542f5d058c4e13daa5dd7aa0d77/hermes_state_messages.py)

A native skill_view result must report success, an absolute recorded skill_dir,
and a main-file path. The returned path is root-relative, for example
`category/tdd/SKILL.md`; it is not necessarily literal `SKILL.md`. The separate
skill_dir is the location evidence. Joining that directory to the root-relative
path would invent a different path.

Correlated tool-call arguments distinguish main loads from nonempty file_path
supporting reads. An arbitrary JSON result from another tool is not a skill
activation. Stable native tool_call_uid identifies an occurrence even when a
provider reuses tool_call_id. A native message UID is a conservative fallback;
legacy numeric row IDs require database/session scope and remain incomplete.

A correlated model-issued skill_view call proves Agent selection. A native
successful load lacking sufficient correlation remains Unknown. Explicit slash
commands are persisted as rendered user-message scaffolding without a generally
proven actor/command ID. User role or text claiming a human invocation is
insufficient. Automatic preload scaffolding is never classified Human.

Hermes coverage remains Partial because its explicit-command/preload histories
are not completely measured by this qualified tool-result contract. A missing
or unsupported schema is Partial or Unavailable, never a confident zero.
Recorded directories remain location evidence; historical fingerprints remain
unknown unless the source actually records them.

## Derived-index qualification

Earlier collectors guessed origin and counted incomplete calls. On the next
explicit refresh, their derived events and aliases are copied into separate
`legacy_unqualified_events` and `legacy_unqualified_aliases` tables. They are
preserved for inspection but excluded from qualified invocation totals. Native
history and live hooks repopulate the qualified index. No review records, skill
files, raw histories or old project caches are deleted.

Qualified history can correct origin and time for the exact native event.
An exact native failure invalidates only that occurrence and records a rejection
so replaying an old hook cannot resurrect it. Incomplete history alone never
removes a newer hook-proven successful event. All writes still obey the shared
opt-in and refresh generation guard.

The source tests use independently constructed, sanitized structural fixtures
and compare HTTP/MCP aggregates. They do not copy operator conversations.
