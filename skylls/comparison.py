"""Read-only comparison payloads, confined to inventory ids."""
from skylls import safefs
from pathlib import Path

from skylls.skill_metadata import skill_metadata


def comparison_side(row: dict) -> dict:
    directory = Path(row["path"])
    try:
        content = safefs.read_text(directory / "SKILL.md")
        read_error = None
    except (OSError, UnicodeError) as exc:
        content, read_error = "", str(exc)
    return {"row": dict(row, **skill_metadata(directory, content)),
            "content": content, "read_error": read_error}


def compare_rows(left_id: str, right_id: str, rows: list[dict]) -> dict:
    by_id = {row["id"]: row for row in rows}
    left, right = by_id[left_id], by_id[right_id]
    if left["kind"] != "skill" or right["kind"] != "skill":
        raise ValueError("comparison requires two skill ids")
    return {"left": comparison_side(left), "right": comparison_side(right)}
