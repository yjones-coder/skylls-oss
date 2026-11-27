# ADR-0005: Git tracking alongside the snapshot store, two undo mechanisms, on purpose

## Status

Accepted

## Context

skylls now has two ways to undo a change to a skill, and that is a smell. This ADR
exists so the next reader knows it was a decision rather than an accident.

`snapshot.py` is a content-addressed blob store with a per-file history log and
transactional undo (`snapshot_many` → `txn_id` → `restore_transaction`). It is a worse
reimplementation of git, with a fatal limitation: **it only ever sees changes skylls
itself made**. It cannot give a file history retroactively.

That limitation is not theoretical. `~/.hermes/skills/wiki-ingest/SKILL.md` was corrupted
by an automated edit that spliced a section into the middle of two JSON code fences,
leaving both manifest examples unterminated. The snapshot store did not catch it, and
could not have: skylls was not the thing that made the edit. It was caught only because
`claude-obsidian` happened to hold an uncorrupted upstream copy to diff against, and
433 of the user's 547 skills have no upstream at all.

Git tracking (`skylls track`, ADR context: tickets 01 to 04) gives each skill root its own
repo and a baseline commit. Every change becomes visible, whoever made it.

## Decision

**Where a root is tracked, git is the source of truth for history and revert. Where it is
not, the snapshot store is all there is.** Both stay.

- `snapshot.py` is **not** removed. Today **zero** skill roots are inside a git work
  tree, so it is not dead code. It is the *only* safety net for 100% of pools as
  shipped, and it remains the fallback for any root the user never tracks.
- `undo(txn_id)` keeps working identically on tracked and untracked roots. The caller
  does not have to know which kind of root it is holding.
- Git is additive, not a replacement: `snapshot_files` still snapshots. On a tracked
  root it *also* commits the pre-state, and `commit_change(txn_id, message)` commits the
  post-state, so an agent's edit lands as one reviewable commit.
- `get_history`/`revert` (ticket 04) are **git-only**. On an untracked root they say so
  and point at `skylls track`. They do **not** fall back to the snapshot store: a store
  that only knows what skylls itself did is not "the file's history", and presenting it
  as such is a lie of omission. Precisely the lie that let wiki-ingest rot.

## Consequences

- Two mechanisms coexist, with a clear rule for which is authoritative (tracked → git).
  The cost is real: a reader must learn both. The alternative, ripping out snapshot, would leave every untracked pool, i.e. all of them, with no undo at all.
- The redundancy is expected to shrink, not grow. As roots get tracked, snapshot's role
  narrows to "the fallback". If a day comes when every root is tracked, snapshot can be
  deleted; until then it cannot.
- Never auto-init to collapse the two. Creating a git repo in someone's home directory
  uninvited is not skylls's call. The `untracked` finding surfaces the problem and
  offers the command, and the user runs it.
