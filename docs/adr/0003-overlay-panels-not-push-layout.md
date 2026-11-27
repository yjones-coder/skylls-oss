# ADR-0003: Dashboard panels as graph overlays, not push layout

## Status

Superseded. This decision described the retired JARVIS graph dashboard, which is not the current audit workspace. It is kept only as historical record.

## Context

The React dashboard has two side panels: a node detail panel (left) and the JARVIS chat panel (right). Two layout models were considered:

1. **Push layout**. Panels slide in and push the graph canvas, shrinking it to fill the remaining viewport. The graph always remains fully visible within its reduced area.
2. **Overlay layout**. Panels float over the graph at fixed opacity. The graph canvas remains `100vw × 100vh` at all times; panels cover part of it.

The key constraint is that users need to keep navigating (panning, zooming, clicking nodes) while a panel is open. Push layout preserves the visible graph area but requires responsive graph resizing on every panel open/close, which is expensive with XYFlow and creates jarring reflow. Overlay layout means part of the graph is obscured, but the canvas is always full size and always interactive.

The panels are set to `rgba(20, 20, 40, 0.85)` with `backdrop-filter: blur(8px)`. 85% opaque. Brightly highlighted nodes (via `box-shadow` glow) remain visible as colour/light sources through the panel. An off-screen indicator handles nodes that are entirely outside the viewport.

## Decision

Use **overlay layout**. Both panels are `position: fixed`, `360px` wide, and float over the graph at 85% opacity. The graph canvas is always `100vw × 100vh` and always interactive underneath the panels.

## Consequences

- Graph interaction (pan, zoom, node click) is never interrupted by panel state changes.
- Nodes behind an open panel are partially obscured but remain detectable via their glow bleeding through the 85% opacity.
- The off-screen indicator system (glowing edge chevrons) compensates for nodes that are fully outside the current viewport. This system is required by this decision.
- Push layout (and its associated responsive graph resizing) is not needed, removing a significant source of layout complexity.
- If panels ever need to be widened beyond ~40% of viewport width, the overlay model degrades (too much graph is hidden). This is acceptable at 360px on any screen wider than 900px.
