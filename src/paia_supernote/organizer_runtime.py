from __future__ import annotations

import hashlib
import os
import tempfile
from pathlib import Path
from typing import Any

import supernotelib.parser as sn_parser
from supernotelib.converter import ImageConverter

from paia_supernote.note_snapshot import (
    NotebookSnapshot,
    build_snapshot_from_notebook,
)
from paia_supernote.organizer_api import OrganizerApi
from paia_supernote.organizer_images import PageImageCache
from paia_supernote.page_state import PageStateStore


class OrganizerRuntime:
    def __init__(self) -> None:
        self._notebooks: dict[tuple[str, str], Any] = {}

    def snapshot_loader(self, notebook_name: str, note_bytes: bytes) -> NotebookSnapshot:
        revision = _revision(note_bytes)
        notebook = load_notebook_from_bytes(note_bytes)
        snapshot = build_snapshot_from_notebook(
            notebook,
            notebook_name=notebook_name,
            revision=revision,
        )
        self._notebooks[(notebook_name, revision)] = notebook
        return snapshot

    def page_renderer(self, snapshot: NotebookSnapshot, page_id: str):
        if page_id not in snapshot.page_order:
            raise KeyError(f"unknown page_id: {page_id}")
        notebook = self.cached_notebook(snapshot.notebook_name, snapshot.revision)
        if notebook is None:
            raise KeyError(
                f"cached notebook not found for {snapshot.notebook_name}@{snapshot.revision}"
            )
        page_index = snapshot.page_order.index(page_id)
        return ImageConverter(notebook).convert(page_index)

    def cached_notebook(self, notebook_name: str, revision: str) -> Any | None:
        return self._notebooks.get((notebook_name, revision))


def page_text_reader(state_db_path: Path | str) -> Any:
    """Per-page OCR text from the state database, by notebook name.

    Read-only lookup the organizer uses to label headings; an absent or
    unreadable database is an empty map, never an error on the page.
    """
    store = PageStateStore(Path(state_db_path))

    def read(notebook_name: str) -> dict[int, str]:
        try:
            return {state.page: state.raw_text for state in store.list_pages(notebook_name)}
        except Exception:
            return {}

    return read


DEFAULT_BACKUPS_ROOT = Path("~/.paia/supernote/backups").expanduser()


def create_organizer_api(
    *,
    uploader: Any,
    cache_dir: Path | str | None = None,
    page_text: Any = None,
    text_boxes: Any = None,
    backups_root: Path | str | None = None,
    record_db: Path | str | None = None,
) -> OrganizerApi:
    from .page_record import Record
    from .record_sync import DEFAULT_RECORD_DB

    runtime = OrganizerRuntime()
    record_path = Path(record_db) if record_db else DEFAULT_RECORD_DB
    record = Record(record_path) if record_path.exists() else None
    return OrganizerApi(
        uploader=uploader,
        snapshot_loader=runtime.snapshot_loader,
        image_cache=PageImageCache(Path(cache_dir) if cache_dir else _default_cache_dir()),
        page_renderer=runtime.page_renderer,
        page_text=page_text,
        text_boxes=text_boxes,
        backups_root=Path(backups_root) if backups_root else DEFAULT_BACKUPS_ROOT,
        record=record,
    )


def load_notebook_from_bytes(note_bytes: bytes) -> Any:
    fd, path = tempfile.mkstemp(suffix=".note")
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(note_bytes)
        return sn_parser.load_notebook(path)
    finally:
        if os.path.exists(path):
            os.unlink(path)


def _revision(note_bytes: bytes) -> str:
    return hashlib.sha256(note_bytes).hexdigest()


def _default_cache_dir() -> Path:
    return Path("~/.cache/paia-supernote/organizer-images").expanduser()
