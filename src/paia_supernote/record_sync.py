"""Bring the page record up to date: observe the notebooks, read the unread pages, export, commit."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import sqlite3
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .page_record import Reading, Record

DEFAULT_RECORD_DIR = Path.home() / "supernote-record"
DEFAULT_RECORD_DB = Path.home() / ".paia" / "supernote" / "record.db"


@dataclass(frozen=True, slots=True)
class SyncOutcome:
    notebook: str
    pages: int
    added: tuple[str, ...]
    changed: tuple[str, ...]
    read: tuple[str, ...]
    failed: tuple[str, ...]
    unread: int


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


async def sync_notebook(
    notebook: str,
    note_bytes: bytes,
    *,
    record: Record,
    reader: Any,
    cap: int | None = None,
    now: str | None = None,
) -> SyncOutcome:
    """Observe one notebook as it is now and read its unread pages (up to cap)."""
    revision = hashlib.sha256(note_bytes).hexdigest()
    snapshot = reader.build_snapshot(note_bytes, notebook, revision=revision)
    pages = [
        (page_id, snapshot.pages[page_id].content_hash)
        for page_id in snapshot.page_order
    ]
    observed = record.observe(notebook, pages, now=now)
    queue = record.unread(notebook)
    if cap is not None:
        queue = queue[: max(0, cap)]

    read: list[str] = []
    failed: list[str] = []
    if queue:
        index_by_id = {
            page_id: snapshot.pages[page_id].page_index
            for page_id in snapshot.page_order
        }
        texts, failures = await reader.transcribe_pages(
            note_bytes, pages=[index_by_id[spot.page_id] for spot in queue]
        )
        stamp = now or _now_iso()
        model = str(getattr(reader, "vision_model_name", "") or "unknown")
        for spot in queue:
            text = texts.get(index_by_id[spot.page_id])
            if text is None:
                failed.append(spot.page_id)
                continue
            record.append(
                Reading(
                    page_id=spot.page_id,
                    page_hash=spot.page_hash,
                    model=model,
                    read_at=stamp,
                    text=text,
                )
            )
            read.append(spot.page_id)
    return SyncOutcome(
        notebook=notebook,
        pages=len(pages),
        added=observed.added,
        changed=observed.changed,
        read=tuple(read),
        failed=tuple(failed),
        unread=len(record.unread(notebook)),
    )


def import_page_state(record: Record, state_db: Path) -> int:
    """Bring the readings the ingest service already made into the record.

    A page_state row's source_revision is "{cloud_revision}:{notebook_hash}:{page_id}:{content_hash}";
    rows that do not carry both ids are skipped and the page will simply be read again.
    """
    conn = sqlite3.connect(str(state_db))
    try:
        rows = conn.execute(
            "SELECT notebook, source_revision, raw_text, ocr_model, ocr_updated_at FROM page_state"
        ).fetchall()
    finally:
        conn.close()
    imported = 0
    for _notebook, source_revision, raw_text, ocr_model, ocr_updated_at in rows:
        parts = str(source_revision or "").split(":")
        if len(parts) != 4 or not parts[2] or len(parts[3]) != 64:
            continue
        reading = Reading(
            page_id=parts[2],
            page_hash=parts[3],
            model=str(ocr_model or ""),
            read_at=str(ocr_updated_at or ""),
            text=str(raw_text or ""),
        )
        if record.append(reading):
            imported += 1
    return imported


def ensure_record_repo(root: Path) -> None:
    if not (root / ".git").exists():
        subprocess.run(["git", "-C", str(root), "init", "-q"], check=True)


def commit_record(root: Path, message: str) -> bool:
    """Commit the record tree; False when the tree already matches the last commit."""
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True, capture_output=True)
    status = subprocess.run(
        ["git", "-C", str(root), "status", "--porcelain"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    if not status.strip():
        return False
    subprocess.run(
        ["git", "-C", str(root), "commit", "-q", "-m", message],
        check=True,
        capture_output=True,
        text=True,
    )
    return True


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m paia_supernote.record_sync")
    parser.add_argument("--record-dir", default=str(DEFAULT_RECORD_DIR))
    parser.add_argument("--db", default=str(DEFAULT_RECORD_DB))
    parser.add_argument("--notebook", action="append", default=None)
    parser.add_argument("--cap", type=int, default=0)
    parser.add_argument("--import-state-db", default=None)
    parser.add_argument("--no-commit", action="store_true")
    return parser


def _notebook_names(entries: list[dict[str, Any]]) -> list[str]:
    from .organizer_api import is_cloud_artifact

    rows = []
    for entry in entries:
        if entry.get("isFolder") == "Y":
            continue
        file_name = str(entry.get("fileName") or "")
        if not file_name.endswith(".note"):
            continue
        name = file_name[: -len(".note")]
        if not name or is_cloud_artifact(name):
            continue
        rows.append((int(entry.get("updateTime") or 0), name))
    rows.sort(reverse=True)
    return [name for _time, name in rows]


async def _run_cloud(
    names: list[str] | None, record: Record, cap: int
) -> list[SyncOutcome]:
    from .main import load_config
    from .reader import build_reader
    from .uploader import SupernoteUploader

    reader = build_reader(load_config())
    uploader = SupernoteUploader()
    await uploader.start()
    outcomes: list[SyncOutcome] = []
    remaining = cap
    try:
        if names is None:
            names = _notebook_names(await uploader.list_note_files_recursive())
        for name in names:
            note_bytes = await uploader.download_notebook(f"{name}.note")
            outcome = await sync_notebook(
                name, note_bytes, record=record, reader=reader, cap=remaining
            )
            remaining -= len(outcome.read)
            outcomes.append(outcome)
    finally:
        await uploader.stop()
    return outcomes


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    record = Record(Path(args.db).expanduser())
    record.init_schema()
    if args.import_state_db:
        imported = import_page_state(record, Path(args.import_state_db).expanduser())
        print(f"imported {imported} readings from {args.import_state_db}")
    names = list(args.notebook) if args.notebook else None
    outcomes = asyncio.run(_run_cloud(names, record, max(0, args.cap)))
    for outcome in outcomes:
        print(
            f"{outcome.notebook}: {outcome.pages} pages, {len(outcome.read)} read, "
            f"{len(outcome.failed)} failed, {outcome.unread} unread"
        )
    root = Path(args.record_dir).expanduser()
    paths = record.export(root)
    print(f"wrote {len(paths)} files under {root}")
    if not args.no_commit:
        ensure_record_repo(root)
        read_total = sum(len(o.read) for o in outcomes)
        added_total = sum(len(o.added) for o in outcomes)
        unread_total = len(record.unread())
        message = (
            f"record: {read_total} page(s) read, {added_total} new page(s), "
            f"{unread_total} unread"
        )
        committed = commit_record(root, message)
        print(("committed: " if committed else "nothing to commit: ") + message)
    return 0


if __name__ == "__main__":
    sys.exit(main())
