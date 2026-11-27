---
name: skill-consolidate
description: Detect duplicate/overlapping skills and suggest merges. Use when user says "find duplicates", "consolidate skills", or "which skills can be merged".
---

# /skill-consolidate

Find skills with overlapping capabilities, similar triggers, or redundant functionality. Suggest merges with concrete merge plans.

## When to Use

- User says "find duplicates" or "consolidate skills"
- User has 50+ skills and wants to reduce noise
- After installing a new plugin that might overlap with existing skills
- Periodic maintenance: "are there skills I can merge"

## Detection Methods

### 1. Trigger Overlap Detection

Skills with >50% trigger overlap are candidates for merge:

```python
def find_trigger_overlaps(skills):
    overlaps = []
    for a in skills:
        for b in skills:
            if a.name >= b.name:
                continue
            shared = set(a.triggers) & set(b.triggers)
            if len(shared) > len(a.triggers) * 0.5:
                overlaps.append((a.name, b.name, shared))
    return overlaps
```

### 2. Capability Overlap Detection

Skills with identical or near-identical capabilities:

```python
def find_capability_overlaps(extractions):
    overlaps = []
    names = list(extractions.keys())
    for i, a in enumerate(names):
        for b in names[i+1:]:
            shared_caps = set(extractions[a].capabilities) & set(extractions[b].capabilities)
            if len(shared_caps) >= 2:
                overlaps.append((a, b, shared_caps))
    return overlaps
```

### 3. Description Similarity Detection

Skills with >80% description similarity (cosine on embeddings):

```python
def find_description_overlaps(skills, embedder):
    overlaps = []
    embeddings = {s.name: embedder.embed(s.description) for s in skills}
    for a in skills:
        for b in skills:
            if a.name >= b.name:
                continue
            sim = cosine_similarity(embeddings[a.name], embeddings[b.name])
            if sim > 0.8:
                overlaps.append((a.name, b.name, sim))
    return overlaps
```

### 4. Domain Overlap Detection

Skills in the same domain with similar tools:

```python
def find_domain_overlaps(extractions):
    by_domain = {}
    for name, ext in extractions.items():
        for domain in ext.domains:
            by_domain.setdefault(domain, []).append((name, ext))
    
    overlaps = []
    for domain, skills in by_domain.items():
        if len(skills) > 1:
            # Check if they share tools
            for i, (a_name, a_ext) in enumerate(skills):
                for b_name, b_ext in skills[i+1:]:
                    shared_tools = set(a_ext.tools_used) & set(b_ext.tools_used)
                    if shared_tools:
                        overlaps.append((a_name, b_name, domain, shared_tools))
    return overlaps
```

## Merge Decision Tree

For each overlap pair, determine merge action:

```
Overlap detected
├── Same skill? (name differs but content identical)
│   └── YES → DELETE one, keep the other
├── Orchestrator + sub-skill?
│   └── YES → KEEP both (hierarchy is intentional)
├── Same domain + same tools + same capabilities?
│   └── YES → MERGE into one skill
├── Same domain + different tools?
│   └── KEEP both (complementary, not redundant)
├── Different domain + same triggers?
│   └── DIFFERENTIATE triggers (conflict, not merge)
└── Similar description but different capabilities?
    └── CLARIFY descriptions (ambiguous, not merge)
```

## Merge Plan Template

When merge is recommended, produce a concrete plan:

```markdown
## Merge Plan: skill-a + skill-b → skill-c

### Why Merge
- 80% trigger overlap
- 3 shared capabilities
- Same domain (devops)
- Same tools (python3, sqlite3)

### What to Keep
- From skill-a: [specific sections, unique capabilities]
- From skill-b: [specific sections, unique capabilities]

### What to Drop
- Duplicate triggers
- Redundant examples
- Overlapping pitfalls

### New Skill Structure
```yaml
name: skill-c
description: Combined description
triggers:
  - merged triggers from both
related_skills:
  - skill-d (was related to skill-a)
  - skill-e (was related to skill-b)
```

### Migration Steps
1. Create skill-c with merged content
2. Update related_skills in skill-d, skill-e
3. Delete skill-a and skill-b
4. Update any cron jobs or configs referencing old names
```

## Output Format

```
🔍 Consolidation Analysis

Found 3 merge candidates:

1. mcp-log-doctor + browsy-log-doctor (80% overlap)
   Shared: trigger "log scanner", capability "scan MCP logs", domain "monitoring"
   Action: KEEP BOTH (different servers, complementary)
   Reason: mcp-log-doctor handles generic MCP, browsy-log-doctor handles Camoufox

2. skill-search + grepai (60% overlap)
   Shared: trigger "semantic search", capability "search codebases"
   Action: DIFFERENTIATE triggers
   Reason: skill-search = search skills, grepai = search code

3. wiki-consult + wiki-query (70% overlap)
   Shared: capability "search wiki", domain "knowledge management"
   Action: MERGE
   Reason: wiki-consult is lightweight pre-check, wiki-query is deep dive → combine into single skill with depth flag
```

## Scratchpad Integration

Use the core Skylls scratchpad (`skylls.scratchpad.Scratchpad`) instead of writing raw markdown yourself.
Record candidate merge/keep decisions as `decision` entries and include the overlap evidence in the message.

```python
from skylls.scratchpad import Scratchpad

scratchpad = Scratchpad()
scratchpad.decision(
    'Keep mcp-log-doctor and browsy-log-doctor separate; they monitor different MCP logs.',
    skill='skill-consolidate',
)
scratchpad.finding(
    'skill-search and grepai overlap on semantic search triggers but serve different targets.',
    skill='skill-consolidate',
)
```

## Pitfalls

- **Orchestrators intentionally overlap**. Don't merge `ads` (orchestrator) with `ads-google` (sub-skill)
- **Plugin skills are namespaced**. `cloudflare:wrangler` and `cloudflare:agents-sdk` are intentional pairs
- **Family grouping ≠ duplication**. `seo-*` skills share domain but serve different purposes
- **Merge is destructive**. Always create a backup before merging skills
- **Test after merge**. Run the merged skill to verify it works as expected
