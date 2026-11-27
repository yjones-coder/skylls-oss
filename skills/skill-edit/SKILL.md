---
name: skill-edit
description: Edit SKILL.md files with validation, diff preview, and rollback. Use when user says "edit this skill", "fix the description", or wants to modify skill content.
---

# /skill-edit

Edit skill files with safety: validate before saving, show diff preview, enable rollback.

## When to Use

- User says "edit this skill" or "fix the description"
- User wants to update triggers, add examples, fix pitfalls
- After audit findings: "fix the issues found in skill-audit"
- Bulk edit: "update all skills with missing examples"

## Edit Workflow

### 1. Load Current Content

```python
# Read current SKILL.md
content = read_file(skill_path)

# Parse frontmatter
frontmatter = parse_yaml_frontmatter(content)
body = strip_frontmatter(content)
```

### 2. Validate Edit Intent

Before applying changes, validate:
- **Frontmatter changes:** Ensure YAML is valid
- **Body changes:** Ensure markdown structure is preserved
- **Trigger changes:** Ensure no unintended conflicts with other skills
- **Related skills:** Ensure referenced skills exist

### 3. Apply Changes

Use targeted edits, not full rewrites:

```python
# Good: targeted edit
patch(skill_path, old_string="description: old", new_string="description: new")

# Bad: full rewrite (loses formatting, comments, structure)
write_file(skill_path, new_content)
```

### 4. Show Diff Preview

Before saving, show the user what will change:

```diff
--- a/skill-search/SKILL.md
+++ b/skill-search/SKILL.md
@@ -3,7 +3,7 @@
 name: skill-search
-description: Semantic search across skills
+description: Semantic search across skills by capability, domain, tools, or natural language query
 triggers:
   - find skills
   - search skills
```

### 5. Validate After Save

After applying changes:
- Check YAML frontmatter is valid
- Check markdown renders correctly
- Check no broken wikilinks
- Run skill-audit checklist on edited skill

## Edit Types

### Frontmatter Edits

```yaml
# Add triggers
triggers:
  - existing trigger
  - new trigger  # ← add this

# Update description
description: New description that explains WHEN to use

# Add related skills
related_skills:
  - existing-skill
  - new-related-skill  # ← add this
```

### Body Edits

```markdown
## Add Examples
Add a new section after the workflow:
### Examples
\`\`\`
User: "find skills that handle auth"
Result: [skill-search, skill-audit, skill-consolidate]
\`\`\`

## Fix Pitfalls
Update existing pitfalls with more specific gotchas:
### Pitfalls
- **Don't trust name alone**. Skill-search might not match grepai
- **NEW: Entity extractions may be stale**. Fall back to keyword search
```

### Bulk Edits

For applying the same change to multiple skills:

```python
# Add examples section to all skills missing it
for skill in skills_missing_examples:
    content = read_file(skill.path)
    if "## Examples" not in content:
        # Find insertion point (after workflow section)
        insert_after = find_section(content, "## Workflow")
        new_content = insert_at(content, insert_after, EXAMPLES_TEMPLATE)
        diff = compute_diff(content, new_content)
        if user_approves(diff):
            write_file(skill.path, new_content)
```

## Rollback

If an edit breaks something:

```bash
# Git rollback (if skills are in a repo)
git checkout HEAD~1 -- skill-search/SKILL.md

# Manual rollback (if backed up)
cp /tmp/skill-backup/SKILL.md skill-search/SKILL.md
```

## Validation Rules

| Rule | Check | Action |
|---|---|---|
| YAML valid | `yaml.safe_load(frontmatter)` succeeds | Reject if invalid |
| Has name | `frontmatter['name']` exists | Reject if missing |
| Has description | `frontmatter['description']` exists and >20 chars | Warn if missing |
| No broken links | All `[[wikilinks]]` resolve to existing pages | Warn if broken |
| Triggers unique | No exact duplicate triggers across skills | Warn if duplicate |
| Markdown valid | No unclosed code blocks or broken headers | Reject if invalid |

## Scratchpad Integration

Use the core Skylls scratchpad (`skylls.scratchpad.Scratchpad`) instead of writing raw markdown yourself.
Log each edit as an `agent_comment`, and record validation failures as `finding` entries.

```python
from skylls.scratchpad import Scratchpad

scratchpad = Scratchpad()
scratchpad.agent_comment(
    'Updated skill-search triggers and description; validation passed.',
    skill='skill-edit',
)
scratchpad.finding(
    'Frontmatter YAML was invalid before the targeted patch; corrected description quoting.',
    skill='skill-edit',
)
```

## Pitfalls

- **Don't rewrite entire files**. Use targeted patches to preserve formatting
- **Validate YAML before saving**. A broken frontmatter breaks the entire skill
- **Back up before bulk edits**. Git stash or copy to /tmp
- **Test after editing**. Run the skill to verify it still works
- **Don't edit skills you don't own**. Plugin skills may be overwritten on update
