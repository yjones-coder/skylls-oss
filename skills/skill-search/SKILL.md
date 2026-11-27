---
name: skill-search
description: Semantic search across skills by capability, domain, tools, or natural language query. Use when the user asks "find skills that...", "which skills do X", or needs to discover relevant skills.
---

# /skill-search

Search the skill graph by semantic intent, not just keyword matching.

## When to Use

- User asks "find skills that handle authentication"
- User asks "which skills use FFmpeg"
- User asks "what SEO skills do I have"
- User needs to discover skills by capability, not name
- Before editing. Find related skills that might be affected

## How It Works

The search stack has three layers:

| Layer | Method | Use When |
|---|---|---|
| **Keyword** | Token match against `name`, `description`, `triggers` | Exact tool/skill names |
| **Entity** | Search `capabilities`, `tools_used`, `domains`, `patterns` from knowledge graph | Domain/capability queries |
| **Semantic** | Embedding similarity against skill content | Vague intent, "something that..." |

## Search Workflow

### 1. Parse the Query

Extract intent from the user's natural language:
- **Capability intent:** "skills that monitor logs" → search `capabilities` for "monitor", "log"
- **Tool intent:** "skills using FFmpeg" → search `tools_used` for "ffmpeg"
- **Domain intent:** "SEO skills" → search `domains` for "seo"
- **Pattern intent:** "skills that use subagents" → search `patterns` for "subagent", "delegate"

### 2. Search Entity Extractions First

```python
# Search the knowledge graph extractions
matches = []
for name, ext in extractions.items():
    score = 0
    # Capability match (highest signal)
    if query_term in ext.capabilities:
        score += 3
    # Tool match
    if query_term in ext.tools_used:
        score += 2
    # Domain match
    if query_term in ext.domains:
        score += 2
    # Pattern match
    if query_term in ext.patterns:
        score += 1
    # Name match (exact)
    if query_term in name:
        score += 2
    if score > 0:
        matches.append((name, score))
```

### 3. Fall Back to Keyword Search

If entity search returns <3 results, search raw skill content:
- `grep -ri "query_term" ~/.hermes/skills/*/SKILL.md`
- Match against `triggers` field in frontmatter
- Match against `description` field

### 4. Rank and Present

Sort by score descending. Present top 5 with:
- Skill name + family colour
- Why it matched (capability? tool? domain?)
- Quality score if available
- Quick action: "View", "Edit", "Trace relationships"

## Output Format

```
🔍 Search: "monitor logs"

Found 3 skills:

1. mcp-log-doctor (devops). Quality: 8/10
   Match: capability="scan MCP server logs", tool="mcp-log-scanner.py"
   → View | Edit | Trace

2. tyght-log-doctor (devops). Quality: 7/10
   Match: capability="diagnose Tyght MCP health", domain="monitoring"
   → View | Edit | Trace

3. browsy-log-doctor (devops). Quality: 7/10
   Match: capability="diagnose Browsy MCP health", domain="monitoring"
   → View | Edit | Trace
```

## Scratchpad Integration

Use the core Skylls scratchpad (`skylls.scratchpad.Scratchpad`) instead of writing raw markdown yourself.
Log the search result summary as an `agent_comment` and keep any open questions as `open_question`.

```python
from skylls.scratchpad import Scratchpad

scratchpad = Scratchpad()
scratchpad.agent_comment(
    'Search "monitor logs" found 3 matches; top match mcp-log-doctor.',
    skill='skill-search',
)
scratchpad.open_question(
    'Should semantic matches include skills with stale entity extractions?',
    skill='skill-search',
)
```

## Pitfalls

- **Don't trust name alone**. `skill-search` might not match a skill named `grepai` even though it does semantic search
- **Entity extractions may be stale**. If a skill was just added, its extraction might not exist yet. Fall back to keyword search.
- **Capabilities are the strongest signal**. Tools_used and domains are secondary. A skill that "monitors logs" is a better match than one that "uses grep" when searching for "monitor logs".
