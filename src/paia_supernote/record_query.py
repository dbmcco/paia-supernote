"""Reading the page record index (record.db): the supernote CLI's `record` verbs.

The record's Markdown files in ~/supernote-record are the truth; this module
only reads the SQLite index that record_sync rebuilds from them. No cloud, no
OCR, no uploader.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

SNIPPET_RADIUS = 35

# The reading that counts: same rule as Record.latest (newest read_at wins,
# rowid breaks a tie) so search, show and notebook agree on what a page says.
_LATEST_ROW = """r.rowid = (
    SELECT r2.rowid FROM reading r2
    WHERE r2.page_id = r.page_id AND r2.page_hash = r.page_hash
    ORDER BY r2.read_at DESC, r2.rowid DESC LIMIT 1
)"""


def _connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    return conn


def _like_pattern(query: str) -> str:
    escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def status(db_path: Path) -> dict[str, Any]:
    path = Path(db_path)
    with _connect(path) as conn:
        rows = conn.execute(
            """
            SELECT n.name AS notebook,
                   COUNT(p.page_id) AS pages,
                   COALESCE(SUM(CASE WHEN EXISTS (
                       SELECT 1 FROM reading r
                       WHERE r.page_id = p.page_id AND r.page_hash = p.page_hash
                   ) THEN 1 ELSE 0 END), 0) AS read
            FROM notebook n
            LEFT JOIN page p ON p.notebook = n.name AND p.active = 1
            GROUP BY n.name
            ORDER BY n.name COLLATE NOCASE
            """
        ).fetchall()
        readings = conn.execute("SELECT COUNT(*) FROM reading").fetchone()[0]
    by_notebook = [
        {
            "notebook": row["notebook"],
            "pages": int(row["pages"]),
            "read": int(row["read"]),
            "unread": int(row["pages"]) - int(row["read"]),
        }
        for row in rows
    ]
    pages = sum(item["pages"] for item in by_notebook)
    read = sum(item["read"] for item in by_notebook)
    return {
        "index": str(path),
        "notebooks": len(by_notebook),
        "pages": pages,
        "read": read,
        "unread": pages - read,
        "readings": int(readings),
        "by_notebook": by_notebook,
    }


def _snippet(text: str, query: str) -> str:
    index = text.lower().find(query.lower())
    if index < 0:
        piece = " ".join(text[: SNIPPET_RADIUS * 2].split())
        return piece + ("…" if len(text) > SNIPPET_RADIUS * 2 else "")
    start = max(0, index - SNIPPET_RADIUS)
    end = min(len(text), index + len(query) + SNIPPET_RADIUS)
    piece = " ".join(text[start:end].split())
    return ("…" if start > 0 else "") + piece + ("…" if end < len(text) else "")


def search(
    db_path: Path,
    query: str,
    notebook: str | None = None,
    limit: int = 10,
) -> list[dict[str, Any]]:
    if not (query or "").strip():
        raise ValueError("search needs a word or phrase")
    sql = f"""
        SELECT p.notebook, p.page_index AS page, p.page_id, r.model, r.read_at, r.text
        FROM page p
        JOIN reading r ON r.page_id = p.page_id AND r.page_hash = p.page_hash
        WHERE p.active = 1 AND {_LATEST_ROW} AND r.text LIKE ? ESCAPE '\\'
    """
    params: list[Any] = [_like_pattern(query.strip())]
    if notebook:
        sql += " AND p.notebook = ?"
        params.append(notebook)
    sql += " ORDER BY p.notebook COLLATE NOCASE, p.page_index ASC, r.read_at DESC LIMIT ?"
    params.append(int(limit))
    with _connect(Path(db_path)) as conn:
        rows = conn.execute(sql, params).fetchall()
    return [
        {
            "notebook": row["notebook"],
            "page": row["page"],
            "page_id": row["page_id"],
            "model": row["model"],
            "read_at": row["read_at"],
            "snippet": _snippet(row["text"], query.strip()),
        }
        for row in rows
    ]


def _find_page(conn: sqlite3.Connection, notebook: str, page: str | int) -> sqlite3.Row:
    spec = str(page).strip()
    if spec.isdigit():
        row = conn.execute(
            "SELECT * FROM page WHERE notebook = ? AND page_index = ? AND active = 1",
            (notebook, int(spec)),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT * FROM page WHERE notebook = ? AND page_id = ? ORDER BY active DESC LIMIT 1",
            (notebook, spec),
        ).fetchone()
    if row is None:
        raise ValueError(f"{notebook} has no page {spec}")
    return row


def show(db_path: Path, notebook: str, page: str | int) -> dict[str, Any]:
    with _connect(Path(db_path)) as conn:
        spot = _find_page(conn, notebook, page)
        current = conn.execute(
            f"""
            SELECT r.page_hash, r.model, r.read_at, r.text FROM reading r
            WHERE r.page_id = ? AND r.page_hash = ? AND {_LATEST_ROW}
            ORDER BY r.read_at DESC, r.rowid DESC LIMIT 1
            """,
            (spot["page_id"], spot["page_hash"]),
        ).fetchone()
        earlier_rows = conn.execute(
            """
            SELECT r.page_hash, r.model, r.read_at, r.text FROM reading r
            WHERE r.page_id = ? AND r.page_hash != ?
              AND r.rowid = (
                  SELECT r2.rowid FROM reading r2
                  WHERE r2.page_id = r.page_id AND r2.page_hash = r.page_hash
                  ORDER BY r2.read_at DESC, r2.rowid DESC LIMIT 1
              )
            ORDER BY r.read_at ASC, r.rowid ASC
            """,
            (spot["page_id"], spot["page_hash"]),
        ).fetchall()
    reading = (
        {
            "page_hash": current["page_hash"],
            "model": current["model"],
            "read_at": current["read_at"],
            "text": current["text"],
        }
        if current is not None
        else None
    )
    earlier = []
    for row in earlier_rows:
        first = next((line.strip() for line in row["text"].splitlines() if line.strip()), "")
        earlier.append(
            {
                "page_hash": row["page_hash"],
                "model": row["model"],
                "read_at": row["read_at"],
                "preview": first[:80] + ("…" if len(first) > 80 else ""),
            }
        )
    return {
        "notebook": spot["notebook"],
        "page": spot["page_index"],
        "page_id": spot["page_id"],
        "page_hash": spot["page_hash"],
        "active": bool(spot["active"]),
        "state": "read" if reading else "unread",
        "reading": reading,
        "earlier": earlier,
    }


def notebook_pages(db_path: Path, notebook: str) -> list[dict[str, Any]]:
    with _connect(Path(db_path)) as conn:
        known = conn.execute("SELECT 1 FROM notebook WHERE name = ?", (notebook,)).fetchone()
        any_page = conn.execute(
            "SELECT 1 FROM page WHERE notebook = ? LIMIT 1", (notebook,)
        ).fetchone()
        if known is None and any_page is None:
            names = [
                row[0]
                for row in conn.execute("SELECT name FROM notebook ORDER BY name COLLATE NOCASE")
            ]
            raise ValueError(
                f"Unknown notebook: {notebook}. Known: {', '.join(names) or '(none)'}"
            )
        rows = conn.execute(
            f"""
            SELECT p.page_index AS page, p.page_id, r.text, r.model, r.read_at
            FROM page p
            LEFT JOIN reading r
              ON r.page_id = p.page_id AND r.page_hash = p.page_hash AND {_LATEST_ROW}
            WHERE p.notebook = ? AND p.active = 1
            ORDER BY p.page_index ASC
            """,
            (notebook,),
        ).fetchall()
    return [
        {
            "page": row["page"],
            "page_id": row["page_id"],
            "text": row["text"],
            "model": row["model"],
            "read_at": row["read_at"],
        }
        for row in rows
    ]


def format_status(payload: dict[str, Any]) -> str:
    lines = [f"The page record index: {payload['index']}"]
    lines.append(
        f"{payload['notebooks']} notebooks, {payload['pages']} pages: "
        f"{payload['read']} read, {payload['unread']} unread, "
        f"{payload['readings']} readings kept."
    )
    if payload["by_notebook"]:
        width = max(len(item["notebook"]) for item in payload["by_notebook"])
        for item in payload["by_notebook"]:
            lines.append(
                f"  {item['notebook']:<{width}}  {item['pages']:>4} pages  "
                f"{item['read']:>4} read  {item['unread']:>4} unread"
            )
    lines.append(
        'Next: supernote record notebook <notebook>  ·  supernote record search "<words>"'
    )
    return "\n".join(lines)


def format_search(query: str, matches: list[dict[str, Any]]) -> str:
    if not matches:
        return (
            f'No page\'s current reading contains "{query}".\n'
            "Next: try a shorter word, or drop --notebook, or run supernote record status."
        )
    lines = [f'"{query}" in the current reading of {len(matches)} page(s):']
    for item in matches:
        lines.append(
            f"  {item['notebook']} page {item['page']} ({item['page_id']}) — "
            f"{item['model']}, {item['read_at']}"
        )
        lines.append(f"    {item['snippet']}")
    first = matches[0]
    lines.append(f"Next: supernote record show {first['notebook']} {first['page']}")
    return "\n".join(lines)


def format_show(payload: dict[str, Any]) -> str:
    lines = [
        f"{payload['notebook']} page {payload['page']} — {payload['page_id']}",
        f"state: {payload['state']}",
    ]
    reading = payload.get("reading")
    if reading:
        lines.append(
            f"read by {reading['model']} at {reading['read_at']} "
            f"(ink {str(reading['page_hash'])[:12]})"
        )
        lines.append("")
        lines.append(str(reading["text"]).rstrip())
    else:
        lines.append("No reading yet for this ink — the nightly record run has not reached it.")
    earlier = payload.get("earlier") or []
    if earlier:
        lines.append("")
        lines.append("Earlier ink:")
        for item in earlier:
            lines.append(
                f"  {str(item['page_hash'])[:12]} — {item['model']}, "
                f"{item['read_at']}: {item['preview']}"
            )
    lines.append(f"Next: supernote record notebook {payload['notebook']}")
    return "\n".join(lines)


def format_notebook(notebook: str, rows: list[dict[str, Any]]) -> str:
    read = sum(1 for row in rows if row.get("text") is not None)
    lines = [f"{notebook} — {len(rows)} pages, {read} read, {len(rows) - read} unread."]
    for row in rows:
        if row.get("text") is None:
            lines.append(f"[page {row['page']}] {row['page_id']} — unread")
            continue
        lines.append(
            f"[page {row['page']}] {row['page_id']} — {row['model']}, {row['read_at']}"
        )
        lines.append(str(row["text"]).rstrip())
        lines.append("")
    lines.append(f"Next: supernote record show {notebook} <page>")
    return "\n".join(lines)
