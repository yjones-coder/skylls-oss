"""Read file times and declared test dates without changing a skill."""
from skylls import safefs
from datetime import date, datetime, timezone
from pathlib import Path

from skylls.skill_parser import _parse_yaml, _split_frontmatter


def skill_metadata(directory: Path, content: str | None = None) -> dict:
    path = directory / "SKILL.md"
    result = {"file_mtime": None, "tested_date": None}
    try:
        result["file_mtime"] = datetime.fromtimestamp(safefs.lstat(path).st_mtime, timezone.utc).isoformat()
    except OSError:
        return result
    try:
        text = safefs.read_text(path) if content is None else content
        frontmatter, _ = _split_frontmatter(text, path)
        value = _parse_yaml(frontmatter, path).get("tested_date")
        if isinstance(value, (date, datetime)):
            result["tested_date"] = value.isoformat()
        elif isinstance(value, str):
            result["tested_date"] = value
    except (OSError, UnicodeError, ValueError, TypeError, ArithmeticError, RecursionError, MemoryError):
        pass
    return result
