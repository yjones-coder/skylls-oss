"""Saved review pages shared by the MCP and HTTP processes, outside the stage."""
from __future__ import annotations

import fcntl
import json
import os
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from skylls import stage, verdicts
from skylls.siblings import siblings_for
from skylls.statedir import location, lock_exclusive, read_text, state_dir, write_text


class PageChangedError(ValueError):
    """The browser tried to send a page that is no longer active."""


def get_pages() -> dict[str, Any]:
    # A missing store is an empty collection. Reads create no files.
    try:
        saved = json.loads(read_text(location(stage.CACHE_DIR) / "review_pages.json"))
    except (FileNotFoundError, OSError):
        return {"active_id": None, "pages": []}
    if not isinstance(saved, dict) or not isinstance(saved.get("pages"), list):
        raise ValueError("invalid review pages file")
    pages = saved["pages"]
    if any(not isinstance(p, dict) or not all(isinstance(p.get(key), str) for key in ("id", "created_at", "updated_at"))
           or not isinstance(p.get("ids"), list) or not all(isinstance(i, str) for i in p["ids"])
           for p in pages):
        raise ValueError("invalid review page")
    if saved.get("active_id") is not None and not any(p["id"] == saved["active_id"] for p in pages):
        raise ValueError("invalid active review page")
    if "active_id" not in saved:
        raise ValueError("missing active review page")
    return saved


@contextmanager
def _locked():
    with lock_exclusive(state_dir(stage.CACHE_DIR) / "review_pages.lock"):
        yield


def _write(saved: dict[str, Any]) -> None:
    write_text(state_dir(stage.CACHE_DIR) / "review_pages.json", json.dumps(saved))


def present_page(ids: list[str], page_id: str | None = None) -> dict[str, Any]:
    if not isinstance(ids, list) or not ids or not all(isinstance(i, str) and i for i in ids):
        raise ValueError("ids must be a non-empty list of inventory ids")
    if page_id is not None and (not isinstance(page_id, str) or not page_id):
        raise ValueError("page_id must be a saved page id")
    with _locked():
        saved = get_pages()
        now = datetime.now(timezone.utc).isoformat()
        if page_id is None:
            page = {"id": uuid4().hex, "created_at": now, "updated_at": now, "ids": list(dict.fromkeys(ids))}
            saved["pages"].append(page)
        else:
            page = next((p for p in saved["pages"] if p["id"] == page_id), None)
            if page is None:
                raise ValueError("unknown review page id")
            page.update(ids=list(dict.fromkeys(ids)), updated_at=now)
        saved["active_id"] = page["id"]
        _write(saved)
        return page


def select_page(page_id: str) -> None:
    if not isinstance(page_id, str) or not page_id:
        raise ValueError("active_id must be a saved page id")
    with _locked():
        saved = get_pages()
        if not any(p["id"] == page_id for p in saved["pages"]):
            raise ValueError("unknown review page id")
        saved["active_id"] = page_id
        _write(saved)


def with_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    saved = get_pages()
    by_id = {r["id"]: r for r in rows}
    return {"active_id": saved["active_id"], "pages": [
        dict(page, rows=[dict(by_id[i], siblings=siblings_for(by_id[i], rows))
                         for i in page["ids"] if i in by_id])
        for page in saved["pages"]
    ]}


def send_verdicts(ids: list[str], page_id: str | None = None) -> dict[str, Any]:
    # Hold the page lock through send, so switching/presenting cannot invalidate
    # the checked page between validation and writing the packet.
    with _locked():
        saved = get_pages()
        active = next((p for p in saved["pages"] if p["id"] == saved["active_id"]), None)
        if active is None or ids != active["ids"] or (page_id is not None and page_id != active["id"]):
            raise PageChangedError("active review page changed; refresh before sending")
        return verdicts.send_verdicts(ids)
