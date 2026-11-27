# Skylls contributor instructions

This file is for people working in this repository. It is not a personal rules
file, and it does not point at any private notes or vault.

## What this project is

Skylls is a local skill auditor and manager for Codex, Claude Code, Hermes,
Grok and Antigravity (agy). The core is deterministic and makes no LLM calls.

## Working here

- Read the README and the ADRs under `docs/adr/` before changing discovery,
  indexing or the MCP server.
- Keep the existing tests green. Add tests first for behaviour changes.
- Do not add API keys to the core path. Semantic indexing is optional
  (`pip install -e ".[index]"` from a clone), and token mode is the fallback.
- The MCP server is read-only unless write mode is turned on. Sanitisation
  still uses preview and approve in the browser companion.
- Public docs use plain British English. Avoid em dashes and filler.
- Release install examples use the `v0.1.0` tag. Users who need a stronger pin
  can replace it with the full commit SHA of that tag once the release is published.

## Licence

MIT. See [LICENSE](LICENSE).
