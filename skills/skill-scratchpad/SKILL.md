---
name: skill-scratchpad
description: Skylls core scratchpad feature for agent thoughts, agent comments, user comments, findings, decisions, and open questions. Use when a Skylls skill needs durable working notes during multi-step operations.
---

# /skill-scratchpad

The scratchpad is a **core Skylls feature**, not a standalone skill. It gives Skylls skills a shared place to record the agent's reasoning, intermediate findings, user comments, decisions, and open questions.

## When to Use

Use the scratchpad during any multi-step Skylls operation:

- Searching the skill graph
- Auditing one or more skills
- Finding duplicate/overlapping skills
- Editing skill files
- Tracing relationships or impact
- Debugging a user-facing Skylls workflow

## Core API

The implementation lives in `skylls.scratchpad.Scratchpad`.

```python
from skylls.scratchpad import Scratchpad

scratchpad = Scratchpad()
scratchpad.start("Audit skill-search", skill="skill-audit")

scratchpad.agent_thought(
    "Trigger overlap looks intentional because skill-search searches skills, while grepai searches code.",
    skill="skill-audit",
)

scratchpad.user_comment(
    "User confirmed scratchpad support should be a core feature used by other Skylls skills.",
    skill="skill-scratchpad",
)

scratchpad.finding(
    "skill-search and grepai both mention semantic search, but their targets differ.",
    skill="skill-consolidate",
)

scratchpad.decision(
    "Keep skill-search and grepai separate; differentiate triggers instead of merging.",
    skill="skill-consolidate",
)

scratchpad.open_question(
    "Should the JarvisPanel expose a Scratchpad tab next to the chat panel?",
    skill="skill-scratchpad",
)
```

## Entry Kinds

Use the most specific kind available:

| Kind | Use For |
|---|---|
| `agent_thought` | Internal reasoning, hypotheses, or debugging notes |
| `agent_comment` | Agent-facing operation summaries or status updates |
| `user_comment` | User feedback, confirmations, or corrections |
| `finding` | Concrete audit/consolidation/trace findings |
| `decision` | Decisions that should survive the current turn |
| `open_question` | Unresolved questions for the user or future agent |
| `log` | Generic timestamped operation notes |

## Files

The default root is `.skylls/scratchpad/`:

```text
.skylls/scratchpad/
├── scratch.md       # Human-readable current working notes
├── entries.jsonl    # Structured entries for API/UI consumers
└── history/         # Archived scratchpad snapshots
```

`scratch.md` is the user-readable view. `entries.jsonl` is the structured sidecar used by the API.

## Server API

The backend exposes the scratchpad through the Skylls server:

```http
GET  /api/scratchpad
POST /api/scratchpad/start
POST /api/scratchpad/log
POST /api/scratchpad/archive
GET  /api/scratchpad/history
```

Example log request:

```json
{
  "kind": "user_comment",
  "message": "User confirmed scratchpad support should be a core feature.",
  "skill": "skill-scratchpad",
  "metadata": {
    "source": "ui"
  }
}
```

## Skill Integration Pattern

Each Skylls skill should log durable notes through the core API:

```python
from skylls.scratchpad import Scratchpad

scratchpad = Scratchpad()

scratchpad.agent_comment("Loaded 6 candidate skills for consolidation.", skill="skill-consolidate")
scratchpad.finding("Two candidates have >50% trigger overlap.", skill="skill-consolidate")
scratchpad.decision("Defer merge until user approves a backup plan.", skill="skill-consolidate")
```

Do **not** write raw markdown directly from skills unless you are implementing the core scratchpad feature itself.

## User Access

Users can inspect the scratchpad:

- In the current filesystem: `.skylls/scratchpad/scratch.md`
- Through the API: `GET /api/scratchpad`
- Through archived snapshots: `GET /api/scratchpad/history`

A future UI pass can add a Scratchpad tab to `JarvisPanel` that calls these endpoints.

## Privacy and Retention

- Scratchpad content is local only by default.
- It is plain text and not encrypted.
- Do not store secrets, API keys, tokens, or private credentials.
- Archive completed sessions with `archive()`.
- Clear or delete scratchpad files only on explicit user request.

## Pitfalls

- **Do not treat scratchpad as a skill artifact**. It is working state.
- **Do not include scratchpad content in skill quality scores**.
- **Do not let scratchpad grow unbounded**. Archive and clear regularly.
- **Do not assume the user is reading it**. Important decisions should still be reported in the response.
- **Do not write raw markdown from every skill**. Use `Scratchpad` so the UI/API can expose structured entries later.
