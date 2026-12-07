"""Test helper: read every device-visible section of every page straight from a .note.

The page hash the pipelines compare covers layer bitmaps only, which is why an
append that dropped stroke paths and recognition data looked lossless. This
reads what the device would miss: TOTALPATH (strokes), RECOGNFILE / RECOGNTEXT
(handwriting recognition), EXTERNALLINKINFO and IDTABLE (links, element table),
and the recognition status flags.
"""

from __future__ import annotations

from pathlib import Path

import supernotelib.parser as sn_parser
from supernotelib.parser import _get_content_at_address

FIXTURE = Path(__file__).parent / "fixtures" / "synthetic-notebook.note"


def page_sections(path: Path) -> list[dict]:
    """One dict per page: each section's bytes (None when the page has none)."""
    notebook = sn_parser.load_notebook(str(path))
    rows: list[dict] = []
    with open(path, "rb") as handle:
        for index in range(notebook.get_total_pages()):
            page = notebook.get_page(index)
            meta = page.metadata
            row = {
                "PAGEID": meta.get("PAGEID"),
                "TOTALPATH": page.get_totalpath(),
                "RECOGNFILE": page.get_recogn_file(),
                "RECOGNTEXT": page.get_recogn_text(),
                "RECOGNSTATUS": meta.get("RECOGNSTATUS"),
                "RECOGNFILESTATUS": meta.get("RECOGNFILESTATUS"),
            }
            for key in ("EXTERNALLINKINFO", "IDTABLE"):
                address = int(meta.get(key, "0") or 0)
                row[key] = _get_content_at_address(handle, address) if address else None
            rows.append(row)
    return rows


def page_ids(path: Path) -> list[str]:
    notebook = sn_parser.load_notebook(str(path))
    return [str(notebook.get_page(i).metadata.get("PAGEID")) for i in range(notebook.get_total_pages())]
