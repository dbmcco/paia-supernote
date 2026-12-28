"""Text boxes typed on a page in the organizer web app.

Kept beside the notes in the state database, keyed by the notebook's name
and the page's stable PAGEID. Coordinates and the font size are in the page's
own pixels (origin top-left), so a box lands on the same spot at any zoom or
render scale.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from paia_supernote.db import connect

DEFAULT_FONT_SIZE = 34.0
MIN_FONT_SIZE = 10.0
MAX_FONT_SIZE = 160.0


@dataclass(slots=True)
class TextBox:
    id: str
    notebook: str
    page_id: str
    x: float
    y: float
    w: float
    h: float
    text: str
    font_size: float
    updated_at: str


def serialize_text_box(box: TextBox) -> dict[str, Any]:
    return {
        "id": box.id,
        "notebook": box.notebook,
        "page_id": box.page_id,
        "x": box.x,
        "y": box.y,
        "w": box.w,
        "h": box.h,
        "text": box.text,
        "font_size": box.font_size,
        "updated_at": box.updated_at,
    }


def _number(value: Any, *, default: float, low: float, high: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if number != number:  # NaN
        return default
    return max(low, min(high, number))


class TextBoxStore:
    def __init__(self, db_path: Path | str) -> None:
        self._db_path = Path(db_path)
        self._ready = False

    def init_schema(self) -> None:
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        with connect(self._db_path) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS text_boxes (
                    notebook TEXT NOT NULL,
                    id TEXT NOT NULL,
                    page_id TEXT NOT NULL,
                    x REAL NOT NULL,
                    y REAL NOT NULL,
                    w REAL NOT NULL,
                    h REAL NOT NULL,
                    text TEXT NOT NULL,
                    font_size REAL NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (notebook, id)
                )
                """
            )
        self._ready = True

    def _ensure(self) -> None:
        if not self._ready:
            self.init_schema()

    def list(self, notebook: str) -> list[TextBox]:
        self._ensure()
        with connect(self._db_path) as conn:
            rows = conn.execute(
                """
                SELECT id, notebook, page_id, x, y, w, h, text, font_size, updated_at
                FROM text_boxes WHERE notebook = ? ORDER BY updated_at, id
                """,
                (notebook,),
            ).fetchall()
        return [TextBox(*row) for row in rows]

    def save(self, notebook: str, payload: dict[str, Any]) -> TextBox:
        self._ensure()
        box_id = str(payload.get("id") or "").strip() or uuid.uuid4().hex[:12]
        page_id = str(payload.get("page_id") or "").strip()
        if not page_id:
            raise ValueError("page_id is required")
        w = _number(payload.get("w"), default=480.0, low=24.0, high=4000.0)
        h = _number(payload.get("h"), default=120.0, low=24.0, high=4000.0)
        box = TextBox(
            id=box_id,
            notebook=notebook,
            page_id=page_id,
            x=max(0.0, _number(payload.get("x"), default=0.0, low=0.0, high=4000.0)),
            y=max(0.0, _number(payload.get("y"), default=0.0, low=0.0, high=4000.0)),
            w=w,
            h=h,
            text=str(payload.get("text") or ""),
            font_size=_number(
                payload.get("font_size"),
                default=DEFAULT_FONT_SIZE,
                low=MIN_FONT_SIZE,
                high=MAX_FONT_SIZE,
            ),
            updated_at=datetime.now(timezone.utc).isoformat(),
        )
        with connect(self._db_path) as conn:
            conn.execute(
                """
                INSERT INTO text_boxes (notebook, id, page_id, x, y, w, h, text, font_size, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(notebook, id) DO UPDATE SET
                    page_id = excluded.page_id, x = excluded.x, y = excluded.y,
                    w = excluded.w, h = excluded.h, text = excluded.text,
                    font_size = excluded.font_size, updated_at = excluded.updated_at
                """,
                (
                    box.notebook,
                    box.id,
                    box.page_id,
                    box.x,
                    box.y,
                    box.w,
                    box.h,
                    box.text,
                    box.font_size,
                    box.updated_at,
                ),
            )
        return box

    def remove(self, notebook: str, box_id: str) -> bool:
        self._ensure()
        with connect(self._db_path) as conn:
            cursor = conn.execute(
                "DELETE FROM text_boxes WHERE notebook = ? AND id = ?",
                (notebook, box_id),
            )
        return cursor.rowcount > 0
