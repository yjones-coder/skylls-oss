---
name: skill-trace
description: Trace skill relationships, including dispatch hierarchy, conflict/synergy/similar edges, and co-occurrence. Use when user says "trace relationships", "what calls this skill", or "show dependencies".
---

# /skill-trace

Map the relationship graph around a skill: what it calls, what calls it, what conflicts, what synergizes.

## When to Use

- User says "trace relationships" or "show dependencies"
- User wants to understand a skill's position in the ecosystem
- Before editing: "what will break if I change this skill"
- After editing: "did my edit create new conflicts"

## Relationship Types

| Type | Meaning | Detection Method |
|---|---|---|
| **Hierarchy** | Orchestrator dispatches sub-skill | `subagent_type` reference in SKILL.md |
| **Conflict** | Skills compete for same user intent | Trigger word overlap |
| **Synergy** | Skills work well together | Co-occurrence in sessions |
| **Similar** | Semantic closeness without conflict | Cosine similarity 0.55-0.71 |
| **Suppresses** | Config prevents/discourages skill | CLAUDE.md/AGENTS.md reference |
| **Reinforces** | Config encourages/requires skill | CLAUDE.md/AGENTS.md reference |

## Trace Workflow

### 1. Outgoing Edges (What This Skill Calls)

```python
# Find hierarchy edges (orchestrator → sub-skill)
out_edges = [e for e in edges if e.source == skill_name]

# Group by type
hierarchy = [e for e in out_edges if e.type == 'hierarchy']
synergy = [e for e in out_edges if e.type == 'synergy']
conflict = [e for e in out_edges if e.type == 'conflict']
```

### 2. Incoming Edges (What Calls This Skill)

```python
# Find what references this skill
in_edges = [e for e in edges if e.target == skill_name]

# Who dispatches me?
orchestrators = [e.source for e in in_edges if e.type == 'hierarchy']

# Who conflicts with me?
conflicts = [e.source for e in in_edges if e.type == 'conflict']

# What configs reference me?
configs = [e.source for e in in_edges if e.type in ('suppresses', 'reinforces')]
```

### 3. Transitive Dependencies

```python
# Follow hierarchy chains
def trace_transitive(skill_name, edges, depth=3):
    visited = set()
    queue = [(skill_name, 0)]
    while queue:
        current, d = queue.pop(0)
        if current in visited or d > depth:
            continue
        visited.add(current)
        # Find outgoing hierarchy edges
        for e in edges:
            if e.source == current and e.type == 'hierarchy':
                queue.append((e.target, d+1))
    return visited
```

### 4. Impact Analysis

Before editing a skill, check:
- **Direct callers:** Who dispatches me? (orchestrators)
- **Transitive callers:** Who dispatches my callers? (2-hop)
- **Conflict partners:** Who competes with me? (might need trigger update)
- **Synergy partners:** Who works with me? (might need related_skills update)
- **Config references:** Who mentions me in CLAUDE.md/AGENTS.md? (might need doc update)

## Output Format

```
🔗 Trace: skill-search

Outgoing:
├── hierarchy: (none, a leaf skill)
├── synergy: grepai (co-occurs in 3 sessions)
├── similar: wiki-consult (cosine=0.62)
└── conflict: (none)

Incoming:
├── hierarchy: (none, not dispatched by an orchestrator)
├── conflict: grepai (overlap on "semantic search" trigger)
├── reinforces: AGENTS.md ("use skill-search before editing")
└── suppresses: (none)

Transitive (2-hop):
└── skill-search → grepai → subagent-driven-development

Impact Analysis:
- Direct callers: 0 (leaf skill)
- Conflict partners: 1 (grepai)
- Config references: 1 (AGENTS.md)
- Safe to edit: YES (no orchestrator depends on this)
```

## Scratchpad Integration

Use the core Skylls scratchpad (`skylls.scratchpad.Scratchpad`) instead of writing raw markdown yourself.
Log impact analysis as `agent_comment` entries and record risky dependencies as `finding` entries.

```python
from skylls.scratchpad import Scratchpad

scratchpad = Scratchpad()
scratchpad.agent_comment(
    'skill-search is a leaf skill with one conflict edge and one config reinforcement.',
    skill='skill-trace',
)
scratchpad.finding(
    'Editing skill-search may affect AGENTS.md because it is reinforced there.',
    skill='skill-trace',
)
```

## Pitfalls

- **Co-occurrence ≠ causation**. Two skills in the same session might be coincidental
- **Conflict detection is fuzzy**. Trigger overlap doesn't always mean real conflict
- **Transitive depth matters**. 2-hop is usually enough; 3+ hops gets noisy
- **Config references are strong signals**. If AGENTS.md mentions a skill, editing it affects the whole system
