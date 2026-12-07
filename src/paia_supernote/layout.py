"""A printed page's layout: where every line and item sits, saved from print time.

``<run>.layout.json`` beside a run is what makes his pen readable. The CLI writes it
when it prints (``append --items --layout-out``), never from a picture:

    {"notebook": "Mgmt.note", "agent": "v2", "printed_at": "...",
     "pages": [
       {"page": 8, "page_id": "6EAF...", "style": "user_pdf_paia_8",
        "lines": [{"line": 0, "text": "MON 07 DEC", "bbox": [80, 140, 1324, 208]}, ...],
        "items": [{"n": 5, "id": "lfw/...", "kind": "work", "lines": [10],
                   "bbox": [80, 826, 1324, 962]}]}]}

``line`` is 0-based in the printed text; an item's ``lines`` are 1-based, as the daily
counts them. An item split across pages has a box on each.
"""

from __future__ import annotations

import hashlib
import io
import json
from datetime import datetime, timezone
from pathlib import Path

import supernotelib


def page_ids_of(notebook_bytes: bytes) -> list[str]:
    """Every page's PAGEID, in order (a stock load reads metadata only)."""
    nb = supernotelib.load(io.BytesIO(notebook_bytes))
    return [str(nb.get_page(i).get_pageid()) for i in range(nb.get_total_pages())]


def build_layout(
    *,
    notebook: str,
    agent: str,
    pages: list[dict],
    items: list[dict],
    page_ids: list[str],
    first_page: int,
    device_width: int,
    margin: int = 80,
    printed_at: datetime | None = None,
) -> dict:
    """The layout of pages just printed: ``first_page`` is the first one's number."""
    out_pages = []
    for offset, page in enumerate(pages):
        number = first_page + offset
        bands = {line["line"] + 1: line for line in page["lines"]}
        page_items = []
        for item in items:
            mine = [bands[n] for n in item.get("lines", []) if n in bands]
            if not mine:
                continue
            page_items.append(
                {
                    "n": item["n"],
                    "id": item["id"],
                    "kind": item.get("kind", "work"),
                    "text": item.get("text", mine[0]["text"]),
                    "lines": [line["line"] + 1 for line in mine],
                    "page": number,
                    "bbox": [
                        margin,
                        min(line["top"] for line in mine),
                        device_width - margin,
                        max(line["bottom"] for line in mine),
                    ],
                }
            )
        out_pages.append(
            {
                "page": number,
                "page_id": page_ids[offset],
                "style": f"user_pdf_paia_{number}",
                "text_sha256": hashlib.sha256(page["text"].encode("utf-8")).hexdigest(),
                "lines": [
                    {
                        "line": line["line"],
                        "text": line["text"],
                        "bbox": [
                            margin,
                            line["top"],
                            device_width - margin,
                            line["bottom"],
                        ],
                    }
                    for line in page["lines"]
                ],
                "items": page_items,
            }
        )
    return {
        "notebook": notebook,
        "agent": agent,
        "printed_at": (printed_at or datetime.now(timezone.utc)).isoformat(),
        "pages": out_pages,
    }


def load_layouts(directory: Path) -> list[dict]:
    """Every ``*.layout.json`` in a run directory, newest first by name."""
    found = []
    for path in sorted(Path(directory).glob("*.layout.json"), reverse=True):
        try:
            found.append(json.loads(path.read_text()))
        except (OSError, ValueError):
            continue
    return found


def find_page(layouts: list[dict], notebook: str, page_id: str) -> dict | None:
    """The layout page for a notebook page, by its PAGEID."""
    target = notebook if notebook.endswith(".note") else f"{notebook}.note"
    for layout in layouts:
        if layout.get("notebook") != target:
            continue
        for page in layout.get("pages", []):
            if page.get("page_id") == page_id:
                return page
    return None
