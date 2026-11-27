---
name: skill-audit
description: Run quality checklist on skills, detect issues, suggest fixes. Use when user says "audit this skill", "check quality", or wants to improve skill health.
---

# /skill-audit

Run a structured quality audit on one or more skills. Produces actionable findings with fix suggestions.

## When to Use

- User says "audit this skill" or "check quality"
- User wants to improve skill health before publishing
- Bulk audit: "audit all my SEO skills"
- Post-edit verification: "did my edit break anything"

## Quality Checklist

Each skill is scored on 10 dimensions (0-10 total):

### 1. Has Triggers (1 point)
Does the skill have `triggers` in frontmatter?
- ✅ Has 3+ trigger phrases → 1 point
- ⚠️ Has 1-2 trigger phrases → 0.5 points
- ❌ No triggers → 0 points

### 2. Has Description (1 point)
Does the skill have a clear `description` in frontmatter?
- ✅ Description >50 chars, explains when to use → 1 point
- ⚠️ Description <50 chars or vague → 0.5 points
- ❌ No description → 0 points

### 3. Has Related Skills (1 point)
Does the skill reference `related_skills`?
- ✅ 2+ related skills listed → 1 point
- ⚠️ 1 related skill → 0.5 points
- ❌ No related skills → 0 points

### 4. Has Pitfalls Section (1 point)
Does the SKILL.md have a "Pitfalls" section?
- ✅ Has pitfalls with specific gotchas → 1 point
- ⚠️ Has section but empty/generic → 0.5 points
- ❌ No pitfalls section → 0 points

### 5. Has Verification Steps (1 point)
Does the skill include verification/testing instructions?
- ✅ Has concrete "verify with" commands → 1 point
- ⚠️ Has vague "test it" instructions → 0.5 points
- ❌ No verification steps → 0 points

### 6. Trigger Overlap (1 point)
Do triggers overlap with other skills (conflict risk)?
- ✅ No overlap with other skills → 1 point
- ⚠️ Overlap with 1-2 skills (acceptable) → 0.5 points
- ❌ Overlap with 3+ skills (conflict risk) → 0 points

### 7. Description Quality (1 point)
Is the description specific enough for LLM tool selection?
- ✅ Describes WHAT it does + WHEN to use → 1 point
- ⚠️ Describes WHAT but not WHEN → 0.5 points
- ❌ Generic or copy-pasted from README → 0 points

### 8. Has Examples (1 point)
Does the skill include usage examples?
- ✅ Has concrete examples with expected output → 1 point
- ⚠️ Has examples but no expected output → 0.5 points
- ❌ No examples → 0 points

### 9. File Organization (1 point)
Is the skill directory well-organized?
- ✅ Has SKILL.md + references/ + scripts/ (if needed) → 1 point
- ⚠️ Has SKILL.md but messy supporting files → 0.5 points
- ❌ Missing SKILL.md or orphaned files → 0 points

### 10. Freshness (1 point)
Has the skill been updated recently?
- ✅ Updated within last 30 days → 1 point
- ⚠️ Updated 30-90 days ago → 0.5 points
- ❌ Updated >90 days ago or never → 0 points

## Audit Workflow

### Single Skill Audit

1. **Load the skill**. Read SKILL.md + supporting files
2. **Parse frontmatter**. Extract triggers, description, related_skills
3. **Run checklist**. Score each of 10 dimensions
4. **Check conflicts**. Search other skills for trigger overlap
5. **Generate findings**. For each score <1, create a finding with fix suggestion
6. **Present report**. Show score, findings, and fix suggestions

### Bulk Audit

1. **List all skills**. `ls ~/.hermes/skills/*/SKILL.md`
2. **Run checklist on each**. Score all 10 dimensions
3. **Aggregate**. Sort by score ascending (worst first)
4. **Group findings**. Same issue across multiple skills → bulk fix suggestion
5. **Present summary**. Overall health score + top issues

## Output Format

```
📋 Audit: skill-search

Score: 7/10

✅ Has Triggers (1/1)
✅ Has Description (1/1)
✅ Has Related Skills (1/1)
✅ Has Pitfalls (1/1)
✅ Has Verification (1/1)
⚠️ Trigger Overlap (0.5/1). Overlaps with "grepai" on "semantic search"
✅ Description Quality (1/1)
❌ Has Examples (0/1). No concrete examples
✅ File Organization (1/1)
✅ Freshness (1/1)

Findings:
1. ⚠️ Trigger overlap with grepai. Both have "semantic search" as trigger
   Fix: Differentiate triggers (skill-search = "find skills", grepai = "search code")
2. ❌ No examples. Add 2-3 usage examples with expected output
   Fix: Add "## Examples" section with query → result pairs
```

## Scratchpad Integration

Use the core Skylls scratchpad (`skylls.scratchpad.Scratchpad`) instead of writing raw markdown yourself.
Log audit findings as `finding` entries and record final quality decisions as `decision` entries.

```python
from skylls.scratchpad import Scratchpad

scratchpad = Scratchpad()
scratchpad.finding(
    'skill-search has trigger overlap with grepai on "semantic search".',
    skill='skill-search',
)
scratchpad.decision(
    'Keep both skills separate; differentiate triggers instead of merging.',
    skill='skill-search',
)
```

## Pitfalls

- **Don't audit skills you just created**. They need time to accumulate usage data
- **Trigger overlap isn't always bad**. Orchestrator skills intentionally overlap with sub-skills
- **Quality score is directional**. A 7/10 skill might be perfectly fine for its use case
- **Freshness is relative**. Stable skills (like `tdd`) don't need frequent updates
