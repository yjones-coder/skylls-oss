# Skylls

Skylls is an open-source skill auditor and manager for AI orchestrators
(Codex, Claude Code, Hermes, Grok and Antigravity). It scans your local skill
and agent pool, finds problems deterministically, and lets a connected agent
act on the findings: merge duplicates, sharpen descriptions, and explain why
a skill does or does not fire.

The core is deterministic and holds no API key. It makes zero LLM calls.
The intelligence comes from the agent you connect over MCP. The browser is a
local auditing workspace: browse skills, build review sets, compare versions,
and record decisions without an agent. Connected agents share those sets and
can add presentations. Chat stays in your agent application.

## What it does

- Scans `.codex`, `.claude`, `.hermes`, `.agents`, `.grok` and Antigravity skills and agents, global and project, with no config required.
- Findings: **divergence** (a same-named skill differs across sources),
  **conflict** (a shadowed name), **overlap** (two descriptions an orchestrator can't tell
  apart), **gap** (a skill predicted-active that never fires), **unreachable** (a skill the scan cannot access), **untracked** (a skill with no version history), **new**.
- Manager verbs (the agent does the edits with its own tools; skylls advises,
  stages, and undoes): **merge** (blast-radius + review cockpit + one-transaction
  undo), **improve** (description quality), and **update** (inspect divergence, apply staged updates).
- Skill versioning. Each skill root gets its own git repo, independent of upstream, with tracked commits. History is available over MCP. Revert is a write-mode tool. Corrupted skills are detected.
- Optional, opt-in usage mining pairs *predicted* activation with *observed*
  firing. The gap between them is the lesson.

## What it is not

- Not a hosted SaaS. You run it on your machine against your local skill pool.
- Not the emma Hackathon 2026 Showcases build. That work is a separate repo.
- Not a dump of a private skill pool or private product ops. This repository is the tool; your skills stay on your disk.

## Rail sources and skill discovery

Skylls inventories skills and agents across local orchestrator roots and groups them on the UI rail by source. Defaults live under `$HOME` (shown as `~` below). Override by pointing a scan at a project directory; do not hard-code a machine username.
- `.codex`: OpenAI Codex skills (`~/.codex/skills`, project `.codex/skills`, `.system` skills, and cached plugins in `~/.codex/plugins`).
- `.claude`: Claude Code skills (`~/.claude/skills`, project `.claude/skills`) and agents (`~/.claude/agents`).
- `.hermes`: Hermes skills and agents (`~/.hermes/`).
- `.agents`: shared skill pack (`~/.agents/skills`, project `.agents/skills`). Codex, Hermes, Grok and Antigravity also load this tree, so one inventory row lists every orchestrator that uses the file.
- `.grok`: Grok-native skills (`~/.grok/skills`, bundled skills in `~/.grok/bundled/skills`, and marketplace clones).
- Antigravity (`agy`): personal skills under `~/.gemini/config/skills`, `~/.gemini/antigravity-cli/skills` and `~/.gemini/skills`; workspace `.agents/skills` and `.agents/agents`; legacy `.agent/`, `_agents/` and `_agent/`; and plugins under `~/.gemini/config/plugins/`.
- `Plugins`: installed plugins that contribute skills under a plugin namespace.

When an orchestrator has no live skill root on disk, or that root contains no skills, its group is absent from the rail. Skylls only discovers and audits existing local skills and configurations. It does not install, download or sync skills for orchestrators.

## Audit workspace

The default UI has **Browse**, **Review sets**, and **Agent views**, with a skill
inspector alongside the results. Agent presentations never change your selected
view. Select row checkboxes to add locations to a set or compare two copies;
select the skill name to read it without selecting an action target.

- Automatic discovery includes global and current-project `.claude`, `.grok`,
  `.agents`, `.hermes`, and `.codex` skill directories and supported plugins.
- **Scan folder** recursively discovers skills in cloned repositories, or accepts
  an individual skill directory / `SKILL.md` path. Sources are persistent and can
  be rescanned, edited, or stopped. Discovery never grants manager write access.
- **Fixed sets** have editable membership. **Live sets** save search rules, with
  pinned additions and explicit exclusions. A changed result list waits for your
  **Update results** action while reviewing.
- Verdicts, notes, review tags, agent findings, and proposals belong to the whole
  skill version. Identical content across locations shares a verdict. Changed
  supporting files require review again. Opening a reader does not set a verdict.
- **Send request** records an instruction, set snapshot, reviewed versions, and
  explicitly selected locations. It does not launch an agent or delete files.
- Shared data lives in the platform user-data directory (`$XDG_DATA_HOME/skylls`,
  normally `~/.local/share/skylls`). Set `SKYLLS_LIBRARY_DIR` to isolate a library.
  Existing review pages are imported without changing their original files.
  Legacy verdicts without content evidence need confirmation.

Usage collection is opt-in through the inspector. The UI separates Human
(explicit slash commands), Agent (proven agent-selected calls), and Unknown.
Name-only historical events are shown separately from location counts. Claude
structured calls and conservatively parsed Hermes loads can provide evidence;
Codex and Grok currently show **Unavailable** rather than invented zero counts.
Raw conversation text never crosses MCP. Historical whole-tree versions are not
inferred from current disk contents.

New MCP tools are `get_workspace`, `manage_workspace`,
`inspect_workspace_skill`, and `present_workspace_set`. Read `get_workspace`
first for set IDs, canonical location IDs, fingerprints, revisions, usage
coverage, and pending requests. `manage_workspace` accepts documented commands
for discovery, set edits, findings/proposals, and request acknowledgement. It
cannot change owner verdicts. Existing presentation and companion APIs remain
available.

For a safe interactive fixture preview, start the UI dev server and visit
`http://127.0.0.1:5173/?preview=workspace`. The banner marks all data as sample;
its controls do not call local skill APIs. The previous companion is available
with `?companion=legacy` for compatibility.

## Run the UI companion

You can launch the Skylls UI from any clean directory; it does not require this repository root as your current working directory.

```bash
# From a clone of this repo
pip install -e .
skylls

# Or, without cloning, run the published git source. The v0.1.0 tag is
# created when this release is published.
uvx --from git+https://github.com/yjones-coder/skylls-oss@v0.1.0 skylls
```

The tag keeps installs on the v0.1.0 release. If you need a stronger pin, replace
`v0.1.0` with the full commit SHA to which that tag points. The SHA is available
when the release is published.

When started:
- Skylls binds to loopback (`127.0.0.1:7432`), generates a per-run session token, prints the URL to stdout (`skylls → http://127.0.0.1:7432/`), and automatically opens a private local launcher page in your default browser. The token is not printed and is not placed on the browser command line.
- Pass `--no-open` to start the companion server without launching a browser:
  ```bash
  skylls --no-open
  ```
- To stop the UI companion, press `Ctrl+C` in the terminal where it is running.

```bash
# Optional: track skill changes with automatic versioning
skylls track            # track every untracked root
skylls track --root path/to/skill-root   # track a specific skill root
```

## Connect an agent (MCP)

Skylls provides an MCP server over stdio via the packaged `skylls mcp` entry point.

> [!IMPORTANT]
> **MCP registration vs. the UI companion:** Registering `skylls mcp` configures your orchestrator to run the MCP server on demand during chat sessions in your terminal. This is distinct from the long-running `skylls` UI companion process described above. The browser UI companion runs independently in its own process, while the agent communicates with `skylls mcp` over stdio.

### Codex

Register Skylls with the OpenAI Codex CLI (writes to `~/.codex/config.toml`):

```bash
codex mcp add skylls -- skylls mcp
codex mcp add skylls -- uvx --from git+https://github.com/yjones-coder/skylls-oss@v0.1.0 skylls mcp
```

### Claude Code

Register Skylls with Claude Code (writes to `~/.claude.json`):

```bash
claude mcp add skylls -- skylls mcp
claude mcp add skylls -- uvx --from git+https://github.com/yjones-coder/skylls-oss@v0.1.0 skylls mcp
```

### Grok

Register Skylls with the Grok CLI (writes to `~/.grok/config.toml`). Chat stays in the Grok CLI:

```bash
grok mcp add skylls -- skylls mcp
grok mcp add skylls -- uvx --from git+https://github.com/yjones-coder/skylls-oss@v0.1.0 skylls mcp
```

### Available MCP capabilities

Once connected, your agent has read tools (`list_skills`, `get_skill`, `get_diff`, `get_findings`, `dismiss_finding`, `get_usage`, `get_priming_plan`, `record_analysis`, `get_history`), the presentation tool (`present`), and staging tools (`merge_impact`, `stage_merge`, `stage_improve`, `stage_update`). Staging tools prepare a change for you to review in the companion; they do not write skill files on their own.

The MCP server is **read-only by default**. Write tools (`snapshot_files`, `commit_change`, `undo`, `revert`) are not registered at all unless you turn write mode on, with any of:

```bash
skylls mcp --write
```

```bash
export SKYLLS_WRITE=1
```

or in the config file (`SKYLLS_CONFIG`, or `~/.config/skylls/config.toml`):

```toml
[mode]
write = true
```

With write mode on, those tools can change files in your local skill directories after an explicit action. That is deliberate. Skylls does not enable a silent AFK fleet and does not ship a private route table.

Sanitisation is unchanged in both modes: preview the repairs in the browser companion, then approve them there. MCP can read sanitisation records through `get_workspace`; it cannot apply them through `manage_workspace`.

## Run safely

- The companion binds **loopback only** (`127.0.0.1`).
- Usage mining is **off until you pass `--enable-usage`**.
- `skylls track` keeps git metadata under Skylls' library directory and never writes a `.git` or `.gitignore` in your tree. It does not add a remote or push. See [docs/migration-tracked-repos.md](docs/migration-tracked-repos.md) if you used an earlier release.
- Stop the companion with `Ctrl+C` in the terminal that started it.

## Configuration

The core needs no API key. Settings come from a config file (`SKYLLS_CONFIG` if set, otherwise `~/.config/skylls/config.toml` when it exists) and from environment variables, which override the file. Names and dummy values live in [`.env.example`](.env.example). Copy it to a local `.env` file. Real env files are gitignored.

| Variable | Example | Meaning |
|---|---|---|
| `LOG_LEVEL` | `info` | Log verbosity (`debug`, `info`, `warning`, `error`). |
| `LOG_FILE` | `skylls.log` | Log path. An absolute path is used as given; a relative name is stored under the skylls library directory, never the working directory. |
| `ENV` | `development` | Set to `production` only if you want production log behaviour. |
| `SKYLLS_CONFIG` | `~/skylls.toml` | Path to the config file. An empty value skips the file. |
| `SKYLLS_LIBRARY_DIR` | `/path/to/library` | Isolated library directory. Default is `$XDG_DATA_HOME/skylls`. |
| `SKYLLS_WRITE` | `1` | Register MCP write tools. Off by default. |
| `SKYLLS_INDEXING_ENABLED` | `1` | Turn on semantic indexing. Off by default; token mode is the fallback. |
| `SKYLLS_INDEXING_PROVIDER` | `local` | `local` (default, optional `skylls[index]` extra) or `api`. |
| `SKYLLS_INDEXING_MODEL` | `sentence-transformers/all-MiniLM-L6-v2` | Embedder model name. |
| `SKYLLS_INDEXING_ROOTS` | `/path,/other` | Limit indexing to these skill roots. Empty means all. |
| `SKYLLS_INDEXING_API_URL` | `https://api.openai.com/v1/embeddings` | Used only when the provider is `api`. |
| `SKYLLS_INDEXING_API_KEY_ENV` | `SKYLLS_INDEXING_API_KEY` | Name of the environment variable that holds the API key. |
| `SKYLLS_INDEXING_API_KEY` | | The API key itself, only when the provider is `api`. Keep it in `.env`. |

Example config file:

```toml
[mode]
write = false

[indexing]
enabled = false
provider = "local"
model = "sentence-transformers/all-MiniLM-L6-v2"
roots = []
```

Install the optional local embedder from a clone with `pip install -e ".[index]"`, or run `uvx --from git+https://github.com/yjones-coder/skylls-oss@v0.1.0 --with 'skylls[index]' skylls`. That extra
uses fastembed and ONNX Runtime on CPU. It does not install PyTorch. If the extra
or an API key is missing, Skylls stays on token mode.

A `sentence-transformers` install from PyPI pulls the default Linux PyTorch wheel,
which includes CUDA libraries and is several gigabytes. The official CPU-only
PyTorch index is `https://download.pytorch.org/whl/cpu`, but Skylls does not use
that path, so installing the `skylls[index]` extra from this repository stays small and CPU-only. There is no PyPI package named skylls; do not run `pip install skylls`.

## Plugin bundle

`plugin/skylls/` bundles the MCP server config, a `/skylls` skill, and the
PostToolUse usage hook together for one-step install as a Claude Code plugin.

## Usage mining (opt-in, default off)

Skylls can read your **local** transcripts to show which skills actually fire.
It is **off by default** and reads raw transcripts only in the deterministic core
(they never cross MCP). Usage mining itself makes no outbound calls. The companion
preview does not fetch remote images from skill markdown.

```bash
skylls --enable-usage      # opt in;  --disable-usage to opt out
```

To capture firings live, add the PostToolUse hook (the modern, stdin-based one):

```json
{ "hooks": { "PostToolUse": [ { "command": "uvx --from git+https://github.com/yjones-coder/skylls-oss@v0.1.0 skylls-hook" } ] } }
```

## Teardown

1. Stop the companion with `Ctrl+C`.
2. Remove the `skylls` MCP server entry from the orchestrator config named under [Connect an agent](#connect-an-agent-mcp) (`~/.codex/config.toml`, `~/.claude.json`, or `~/.grok/config.toml`).
3. Optional: `pip uninstall skylls`. If you installed the Claude Code plugin, remove that plugin from your Claude Code plugin list.

## Development

```bash
pip install -e ".[dev]"
python3 -m pytest -q          # Python core
cd ui && npm install && npm run test && npm run build   # browser companion
```

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Changes land through pull requests and
are reviewed before they are merged.

## Security

See [SECURITY.md](SECURITY.md) for how to report a vulnerability. Do not open
a public issue for a security problem.

## License

MIT. See [LICENSE](LICENSE).

## Sanitisation after a skills cut

Open **Sanitisation** in the workspace to import the latest saved Keep/Delete
verdicts. Confirm the checklist, preferred locations and target harnesses, then
run a check. A mixed Keep/Delete name retains the preferred version and removes
unwanted locations. Missing files remain in the checklist, so removal can be
verified after inventory rows disappear. You can add missing decisions manually.

Select skills and choose **Preview repairs**. The preview lists exact paths and
native visibility changes. Applying requires explicit approval of that preview;
changed content, settings or checklist revisions invalidate it. After applying,
Skylls scans again. **Repair history and recovery** supports Undo after restart,
and refuses to overwrite later user changes. Removed directories are renamed
into the library's `quarantine/` directory. Cross-filesystem renames are refused.
Links are unlinked without deleting their targets. Quarantine is never purged
automatically.

This adds bounded browser-driven filesystem repairs to the existing read-only
review workspace. MCP can read sanitisation records through `get_workspace`;
it cannot apply repairs through `manage_workspace`. Existing review verdicts and
IDs are unchanged. Checklist, scan and transaction records are stored in
`sanitisation.json` in the shared library. Reads do not create these records.

Checks preserve each discovered path, even when several harnesses share a target.
Codex shared roots and Grok shared, compatibility and configured roots are included.
Managed removals use Claude `skillOverrides`, Codex per-path `skills.config`, or
Grok `skills.disabled` where supported, rather than changing cached plugin files.
Previews and journals store only skill settings changes, not full configuration
contents. Hermes link repairs and unsupported managed controls remain blocked.
Plugin enablement/trust, custom harness homes and incomplete discovery remain
explicitly unverified. A clean result requires complete coverage of the selected
scope; it does not prove runtime portability or inspect already-running sessions,
command-line overrides or other machines. Archives and history may retain cut
skills. Restart a harness when its configuration change requires it.
