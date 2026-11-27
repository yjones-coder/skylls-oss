# ADR-0004: Visual state priority stack. JARVIS > search > filter > default

## Status

Superseded. This decision described the retired JARVIS graph dashboard, which is not the current audit workspace. It is kept only as historical record.

## Context

Three features independently affect node opacity in the graph: search (dims non-matching nodes), filter (dims nodes outside the selected category), and JARVIS highlights (brightens nodes returned in a response). These states can apply simultaneously to the same node, and their effects conflict. A node could be simultaneously outside the search match, outside the active filter, and highlighted by JARVIS.

A priority order is required so the store computes a single resolved opacity for each node deterministically.

## Decision

Priority order (highest wins):

1. **JARVIS highlight**. Highlighted nodes always render at full opacity with a `box-shadow` glow in their family colour, regardless of active search or filter.
2. **Search match**. If search is active and a node matches, it renders at full opacity even if the active filter would dim it.
3. **Filter**. Applies when neither JARVIS nor search is overriding. Dims nodes outside the filtered category (conflicts, synergies, orphans).
4. **Default**. Full opacity, no dimming, when none of the above are active.

The rationale for JARVIS taking top priority: JARVIS has just told the user these nodes are relevant to their question. Dimming them because a filter or search happens to be active would directly contradict the assistant's response and confuse the user. Search takes priority over filter for the same reason. The user's active query intent overrides the passive filter state.

## Consequences

- The store computes `resolvedOpacity` for each node as a single derived value from the three state slices. Components read only `resolvedOpacity`, not the raw state flags.
- When JARVIS highlights clear (drawer closes or a new response arrives), search state takes effect immediately.
- A user with a Conflicts filter active may see non-conflict nodes light up when JARVIS highlights them. This is intentional and by design.
- Filter state is preserved when JARVIS or search is active; it reactivates when the higher-priority states clear.
