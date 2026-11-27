---
name: skylls
description: Audit and manage the local skill pool with skylls. Use when the user says "skylls", "audit my skills", "find divergent skills", "which skills never fire", "merge these skills", or wants to review skill quality, conflicts, or usage. Drives the skylls MCP tools; skylls itself makes no LLM calls.
---

# Skylls: skill auditor and manager

Skylls scans the local skill and agent pool (`.codex`, `.claude`, `.hermes`, `.agents`, `.grok`, and `Plugins`, global + project) and exposes it over MCP. **Skylls holds no API key and makes zero LLM calls**. You (the connected agent) bring the intelligence.

A browser companion mirrors what you present and lets the owner mark rows and edit skill tags. Chat stays in this terminal (Codex, Claude Code, or Grok).

## Run vs. MCP connection

- **UI Companion (long-running process):**
  Users start the companion from any directory with `uvx --from git+https://github.com/yjones-coder/skylls-oss@v0.1.0 skylls` (or `skylls` after `pip install -e .` from a clone). The `v0.1.0` tag is created when this release is published.
  Skylls binds to loopback (`127.0.0.1:7432`), prints `skylls → http://127.0.0.1:7432/` to stdout, and automatically opens a private local launcher page in the browser (or run `skylls --no-open` to serve without opening a browser). The token is not printed and is not placed on the browser command line. Stop with `Ctrl+C`.
  Optional CLI command: `skylls track` (or `skylls track --root <path>`) gives skill roots git history.
- **MCP Registration (stdio server):**
  Orchestrators connect to the stdio entry point `skylls mcp` on demand. This is distinct from the long-running UI companion.
  - **Codex:** `codex mcp add skylls -- uvx --from git+https://github.com/yjones-coder/skylls-oss@v0.1.0 skylls mcp` (writes to `~/.codex/config.toml`)
  - **Claude:** `claude mcp add skylls -- uvx --from git+https://github.com/yjones-coder/skylls-oss@v0.1.0 skylls mcp` (writes to `~/.claude.json`)
  - **Grok:** `grok mcp add skylls -- uvx --from git+https://github.com/yjones-coder/skylls-oss@v0.1.0 skylls mcp` (writes to `~/.grok/config.toml`)

## Rail sources & zero-live-skills

The browser rail groups inventory by source: `.codex`, `.claude`, `.hermes`, `.agents`, `.grok`, and `Plugins`.
When an orchestrator has no live skill root present on disk (or contains zero skills), its orchestrator group is absent/empty on the rail. Skylls only discovers and audits existing local skills on disk. It does not install, download, or sync skills for orchestrators.

## Read the pool
- `list_skills()`. Every skill/agent/config row (id, source, scope, usage_count, reviewed, provenance).
- `get_skill(id)`. One row plus its **full** file content. Use when you need whole-file context to rewrite something.
- `get_diff(finding_id)`. **the cheap way to inspect a `divergence` or `conflict`.** Returns a unified diff of the two sides. Prefer it over two `get_skill` calls: on a real pool, pulling both sides of every divergence in full runs to ~335k tokens, and the diffs are ~95% smaller because most divergent skills differ in a handful of lines. Reach for `get_skill` only once you know what changed and need the rest of the file.
- `get_findings()`. Deterministic findings: `divergence` (same name differs across sources), `conflict` (shadowed name), `overlap` (two descriptions sharing rare, specific vocabulary. Not merely the same domain words), `gap` (predicted-active for a phrase a *rival* skill actually fires for. I.e. Shadowed), `unreachable` (too nested to load), `untracked`, `stale` (plugin behind the local marketplace clone), `patched` (local copy differs from the clone), `new`. Dismiss with `dismiss_finding(id, reason)`.
- `get_verdicts()`. No arguments, read-only. Returns `{verdicts, last_sent}` from the shared cache files. `verdicts` is the full live map keyed by inventory row id; each entry has `id`, `name`, `path`, `mark` (`keep` or `delete`), and `updated_at`. `last_sent` is null before the first send, then contains `sent_at`, the full `verdicts` snapshot, and `stage_ids`.
- `get_usage()`. Observed firing counts (only if the user opted in to usage mining).
- `get_priming_plan(top_n=3)`. On connect, analyse only the top unresolved findings; results are cached per content hash so re-connecting with nothing changed costs 0 tokens. Write your analysis back with `record_analysis(finding_id, analysis)`.
- `get_history(skill, limit=20)`. Git history on a tracked skill root (`skylls track`).

## Show the user
Drive the browser stage over the fixed menu. `present(view, target, ids)` where view is `"skill_card"`, `"table"`, `"subgraph"`, or `"diff"`. Never dump all ~380 skills; `subgraph` is bounded to ≤20 nodes.

The table has Keep, Delete, and Clear controls. Marks persist across `present()` calls, skill cards, and browser refreshes. **Send verdicts** saves the full map plus the displayed table ids for you to read with `get_verdicts()`; it sends no chat message and deletes no files. A delete mark is a review choice, not permission to delete. Tag controls edit only the selected skill's YAML tags list. Tags do not hide same-name siblings or divergence findings.

## Manage (destructive: you do the edits, skylls advises and undoes)
- **Merge:** `merge_impact(skill)` for blast radius, then `stage_merge(absorbed, surviving, merged_description, merged_triggers)` to preview coverage/conflicts/⚡orchestrator-breaks in the review cockpit. On the user's confirmation, call `snapshot_files(paths)`, then perform the edits **with your own Edit tools**. To persist to git history, call `commit_change(txn_id, message)`. If needed, `undo(txn_id)` restores everything in one transaction.
- **Improve:** an `overlap` finding names the confusable pair. Rewrite the description with your own tools, then `stage_improve(skill, new_description)` verifies coverage held and overlap dropped.
- **Update:** `stage_update(skill)`. Three-way review of an upstream plugin skill before you take it. Skylls does not write. For trees that are not Claude plugins (`.agents`, `.grok`), `git fetch` the clone yourself, then diff with your own tools.
- **Revert:** `revert(skill, commit)`. Revert a tracked skill root to a specific git commit. Confirm revert with the user first.

Always state the surviving name explicitly, and confirm destructive ops with the user before editing.
