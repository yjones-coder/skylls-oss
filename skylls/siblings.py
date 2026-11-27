"""Same-kind, same-name inventory rows, independent of tags or source."""
from skylls.findings import _body


def siblings_for(row: dict, rows: list[dict]) -> list[dict]:
    body = _body(row)
    result = []
    for other in rows:
        if other["id"] == row["id"] or (other["kind"], other["name"]) != (row["kind"], row["name"]):
            continue
        other_body = _body(other)
        result.append({"id": other["id"], "source": other["source"], "path": other["path"],
                       "tags": other.get("tags", []),
                       "file_mtime": other.get("file_mtime"), "tested_date": other.get("tested_date"),
                       "body_differs": None if body is None or other_body is None else body != other_body})
    return result
