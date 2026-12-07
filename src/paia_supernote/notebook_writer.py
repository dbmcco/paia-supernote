"""
ABOUTME: Notebook page-append helper — wraps RATTA_RLE bytes into a .note file.
ABOUTME: Appends a new page with agent content, then reconstructs the binary.
"""

from __future__ import annotations

import copy
import os
import tempfile
import uuid
from pathlib import Path
from typing import Union

from .notebook_serializer import (
    clear_page_sections,
    load_notebook_preserving,
    reconstruct_preserving,
)
from .page_print import print_page

OFFSET_FIELDS = (
    "RECOGNTEXT",
    "RECOGNFILE",
    "TOTALPATH",
    "EXTERNALLINKINFO",
    "IDTABLE",
)


def clear_recognition_metadata(page) -> None:
    """Zero stale recognition offsets and status fields on a notebook page.

    Only for a page that must start with nothing of the kind (the appended
    page, a blank placeholder). Existing pages keep their offsets: the
    serializer re-offsets them, and zeroing is what dropped handwriting
    recognition, links and the element table on every rewrite.
    """
    for key in OFFSET_FIELDS:
        if key in page.metadata:
            page.metadata[key] = "0"
    page.metadata["RECOGNSTATUS"] = "0"
    page.metadata["RECOGNFILESTATUS"] = "0"


def append_page_to_notebook(
    note_source: Union[str, Path, bytes], ratta_rle_bytes: bytes
) -> bytes:
    """Parse an existing .note file and append a new page containing ratta_rle_bytes.

    Uses sn_parser.load_notebook() which loads layer bitmap content, required for
    reconstruct() to work correctly.

    Args:
        note_source: Either an absolute path to the existing .note file (str or Path),
                     or the raw bytes of the .note file (downloaded from cloud).
        ratta_rle_bytes: RATTA_RLE-encoded bitmap; it becomes the new page's background.

    Returns:
        Raw bytes of the modified .note with the new page appended.

    Raises:
        FileNotFoundError: If note_source is a path that does not exist.
    """
    if isinstance(note_source, bytes):
        # Write bytes to a temp file so load_notebook can read from a path.
        tmp_fd, tmp_path = tempfile.mkstemp(suffix=".note")
        try:
            os.write(tmp_fd, note_source)
            os.close(tmp_fd)
            return _append_from_path(tmp_path, ratta_rle_bytes)
        finally:
            os.unlink(tmp_path)
    else:
        path = Path(note_source)
        if not path.exists():
            raise FileNotFoundError(f"Note file not found: {note_source}")
        return _append_from_path(str(path), ratta_rle_bytes)


def _append_from_path(note_path: str, ratta_rle_bytes: bytes) -> bytes:
    """Internal: load notebook from path, append page, reconstruct.
    """
    # load_notebook_preserving reads, per page, what supernotelib keeps in
    # memory (strokes, recognition) and what it never reads (links, id table),
    # so reconstruct_preserving can write all of it back at fresh offsets.
    # The old path zeroed every existing page's offsets here because the stock
    # reconstruct left them dangling; that dropped the device-visible data.
    notebook = load_notebook_preserving(note_path)

    # Template: deepcopy the last page to inherit all metadata fields and structure
    last_idx = notebook.get_total_pages() - 1
    template_page = copy.deepcopy(notebook.get_page(last_idx))

    # Give the new page a fresh unique ID
    new_page_id = str(uuid.uuid4()).replace("-", "").upper()[:32]
    template_page.metadata["PAGEID"] = new_page_id

    # The new page starts with no strokes, recognition, links or id table of
    # its own (the deepcopy would otherwise carry the template page's).
    clear_page_sections(template_page)
    clear_recognition_metadata(template_page)

    # Replace the page's background with our text; the main layer is left empty for
    # his pen (page_print keeps its render when the page already carries strokes).
    if template_page.is_layer_supported():
        print_page(
            template_page,
            ratta_rle_bytes,
            width=notebook.get_width(),
            height=notebook.get_height(),
            page_number=notebook.get_total_pages() + 1,
        )
    else:
        # Legacy format: content stored directly on the page
        template_page.set_content(ratta_rle_bytes)

    # Append the new page — also update notebook.metadata.pages so the header
    # page count stays in sync. Mismatch causes the device to close the file.
    notebook.pages.append(template_page)
    if hasattr(notebook, "metadata") and hasattr(notebook.metadata, "pages"):
        notebook.metadata.pages.append(template_page.metadata)
    return reconstruct_preserving(notebook)
