# ADR-0002: Plugin represented as a hub node, not colour-only grouping

## Status

Accepted

## Context

Skills installed via the plugin system (e.g. `cloudflare:wrangler`, `claude-mem:knowledge-agent`) needed a visual treatment in the graph. Two approaches were considered:

1. **Colour-only grouping**. All plugin-namespaced skills share a single "plugins" colour (purple). No plugin-level node exists in the graph. The namespace is purely a visual grouping convention, equivalent to how families use colour.
2. **Hub node**. Each plugin (`cloudflare`, `claude-mem`, `superpowers`, etc.) gets its own node in the graph. Its skills connect to it via hierarchy edges. The plugin node carries metadata: name, version, publisher, install date.

The key distinction between a plugin and a family: a plugin is a versioned, publishable package with a maintainer identity (`cloudflare@cloudflare v1.0.0`, `claude-mem@thedotmack v13.3.0`). A family like `ads-*` is a naming convention with no version, publisher, or install record. Treating them equivalently (colour only) would erase meaningful structural information.

With 7 installed plugins contributing ~55+ skills, a single "plugins = purple" colour would produce an undifferentiated mass where `cloudflare:*` skills are visually indistinguishable from `claude-mem:*` skills.

## Decision

Represent each plugin as a **hub node** with **per-plugin colour**.

- The plugin node carries: name, version, publisher, install date, skill count.
- Plugin skills connect to their plugin hub via hierarchy edges (plugin → skill).
- Each plugin has its own colour, distinct from family colours and from each other.
- Colour palette curation (ensuring perceptually distinct colours across all plugins and families) is deferred to a future version.

## Consequences

- Plugin provenance is visible in the graph. Users can see which skills come from the same installed package.
- Plugin-level relationships become detectable: two plugins providing semantically similar skills is a conflict at the package level.
- The plugin hub node is the structural anchor for V3 multi-framework support. When equivalent agent types from other frameworks are added, they attach to an existing node rather than requiring a new entity type.
- Adds 7 nodes to the graph (one per installed plugin). Acceptable given the structural value.
- Colour palette management grows in complexity as more plugins are installed. Mitigated by the deferred palette curation feature.
