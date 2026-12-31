"""``supernote`` — agent-facing CLI for Supernote Cloud page & note management.

The CLI is the single source of truth for both capability and instruction: every
command is verbose by default (human- and model-readable), states what it found /
did / skipped and why, and suggests the next command. Write commands run the full
safe pipeline (backup → mutate → verify → upload → re-verify) internally via the
``move_pipeline`` orchestrator, so an agent only has to say "move all starred
notes".

Cloud source only. Auth persists to ``~/.paia/supernote/session.json``; a valid
session needs no per-call login. On stale auth the CLI prints an actionable
recovery message instead of a raw 403.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import io
import json
import os
import sys
import tempfile
from dataclasses import asdict, dataclass, is_dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from .agent_read_contracts import (
    AdvanceAgentCursorRequest,
    LatestNotebookStateRequest,
    NotebookChangesRequest,
    ReadContractError,
    SupernoteReadContract,
)
from .contract_errors import (
    AgentError,
    agent_error_json,
    cloud_auth_error,
    format_agent_error,
)
from .main import DEFAULT_CONFIG_PATH, _filing_destination_map, load_config
from .marks import collect, hand_off, marks_settings, marks_to_json
from .move_pipeline import (
    MovePlan,
    MoveResult,
    _load_notebook,
    execute_move_plan,
    plan_explicit_move,
    plan_starred_moves,
    verify_notebook_bytes,
)
from .note_page_ops import remove_pages
from .note_snapshot import build_snapshot_from_notebook
from .notebook_writer import append_page_to_notebook
from . import record_query
from .page_state import PageStateStore
from .quick_filing_service import QuickFilingService
from .record_sync import DEFAULT_RECORD_DB
from .reader import build_reader
from .uploader import SupernoteUploader, UploadAuthError
from .writer import SupernoteWriter

BACKUPS_ROOT = Path("~/.paia/supernote/backups").expanduser()
DEFAULT_RENDER_DIR = Path("/tmp")


def _normalize_notebook(name: str) -> str:
    """Strip a trailing .note so 'Quick.note' and 'Quick' name the same notebook."""
    return name[:-5] if name.lower().endswith(".note") else name


@dataclass
class CliConfig:
    ledger_db_path: Path
    state_db_path: Path
    backups_root: Path
    destination_map: dict[str, str]
    reader: Any
    raw_config: dict[str, Any] | None = None


def load_cli_config(config_path: Path | None = None) -> CliConfig:
    raw = load_config(config_path)
    return CliConfig(
        ledger_db_path=Path(raw["filing_ledger_db_path"]),
        state_db_path=Path(raw["state_db_path"]),
        backups_root=BACKUPS_ROOT,
        destination_map=_filing_destination_map(raw),
        reader=build_reader(raw),
        raw_config=raw,
    )


def _build_service(
    uploader: Any, config: CliConfig, notebook: str
) -> QuickFilingService:
    return QuickFilingService(
        uploader=uploader,
        ledger_db_path=config.ledger_db_path,
        source_notebook=notebook,
        destination_map=config.destination_map,
        dry_run=False,
        reader=config.reader,
    )


def auth_recovery_message() -> str:
    """Actionable recovery message; adapts to whether env credentials are set."""
    if os.environ.get("SN_PHONE") and os.environ.get("SN_PASSWORD"):
        return (
            "Supernote Cloud login failed even though SN_PHONE/SN_PASSWORD are set. "
            "Check the credentials in your .env and that the login form has not "
            "changed. No notes were changed."
        )
    return (
        "Supernote Cloud auth is stale (403) and no SN_PHONE/SN_PASSWORD env vars "
        "are set, so login could not be refreshed automatically. Set them in your "
        ".env, or run `supernote auth login` to log in manually, then retry. "
        "No notes were changed."
    )


def _parse_pages(spec: str | None) -> list[int] | None:
    """Parse a page spec like '3,4,5' or '3-8' into a sorted list of zero-based ints."""
    if not spec:
        return None
    pages: set[int] = set()
    try:
        for part in spec.split(","):
            part = part.strip()
            if not part:
                continue
            if "-" in part:
                start, end = part.split("-", 1)
                pages.update(range(int(start), int(end) + 1))
            else:
                pages.add(int(part))
    except ValueError:
        raise SystemExit(f"invalid --pages spec {spec!r}: use '3,4,5' or '3-8'")
    return sorted(pages)


# ---------------------------------------------------------------------------
# Commands (each takes injected deps so the cloud/model boundary is mockable)
# ---------------------------------------------------------------------------


async def cmd_ls(uploader: Any) -> list[dict]:
    # Prefer the recursive walker so notebooks filed in cloud subfolders (cos/)
    # appear alongside root notebooks; fall back to the root listing otherwise.
    list_recursive = getattr(uploader, "list_note_files_recursive", None)
    if list_recursive is not None:
        files = await list_recursive()
    else:
        files = await uploader.list_note_files()
    return [
        {"name": f.get("fileName"), "id": f.get("id")}
        for f in files
        if f.get("isFolder") != "Y" and str(f.get("fileName") or "").endswith(".note")
    ]


async def cmd_show(
    config: CliConfig, uploader: Any, notebook: str, *, pages: list[int] | None = None
) -> list[dict]:
    source_bytes = await uploader.download_notebook(f"{notebook}.note")
    notebook_obj = _load_notebook(source_bytes)
    revision = hashlib.sha256(source_bytes).hexdigest()
    snapshot = build_snapshot_from_notebook(
        notebook_obj, notebook_name=notebook, revision=revision
    )
    page_state = PageStateStore(config.state_db_path)
    page_state.init_schema()
    cached = {state.page: state for state in page_state.list_pages(notebook)}

    total = len(snapshot.page_order)
    indices = pages if pages is not None else list(range(total))
    rows: list[dict] = []
    for idx in indices:
        if idx < 0 or idx >= total:
            continue
        page_id = snapshot.page_order[idx]
        rec = snapshot.pages[page_id]
        state = cached.get(idx)
        raw = getattr(state, "raw_text", "") if state else ""
        preview = (raw.splitlines()[0] if raw else "")[:80]
        heading = rec.headings[0].label if rec.headings else None
        rows.append(
            {
                "page": idx,
                "starred": rec.starred,
                "heading": heading,
                "preview": preview,
                "content_hash": rec.content_hash[:8],
            }
        )
    return rows


async def cmd_read(
    config: CliConfig,
    uploader: Any,
    notebook: str,
    *,
    pages: list[int] | None = None,
    render: bool = False,
    render_dir: str | None = None,
) -> list[dict]:
    source_bytes = await uploader.download_notebook(f"{notebook}.note")
    reader = config.reader
    if pages is not None:
        results = await reader.read_pages(source_bytes, notebook, pages=pages)
    else:
        results = await reader.read_all_pages(source_bytes, notebook)
    out_dir = Path(render_dir) if render_dir else DEFAULT_RENDER_DIR
    rows: list[dict] = []
    for result in results:
        row = {"page": int(result.page_num), "text": str(result.text)}
        if render and getattr(result, "page_image", None) is not None:
            img_path = out_dir / f"{notebook}-page-{int(result.page_num)}.png"
            result.page_image.save(str(img_path))
            row["image"] = str(img_path)
        rows.append(row)
    return rows


async def _upload_bytes(uploader: Any, name: str, data: bytes) -> bool:
    fd, path = tempfile.mkstemp(suffix=".note")
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(data)
        return bool(await uploader.upload_notebook(path, name))
    finally:
        if os.path.exists(path):
            os.unlink(path)


async def _reverify_sha256(uploader: Any, name: str, expected: bytes) -> None:
    """Re-download and confirm the cloud holds exactly the bytes we uploaded."""
    redownloaded = await uploader.download_notebook(name)
    if hashlib.sha256(redownloaded).hexdigest() != hashlib.sha256(expected).hexdigest():
        raise RuntimeError(f"{name}: post-upload re-verify failed (sha256 mismatch)")


def _backup(
    config: CliConfig, name: str, data: bytes, *, now: datetime | None = None
) -> Path:
    timestamp = (now or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
    backup_dir = config.backups_root / timestamp
    backup_dir.mkdir(parents=True, exist_ok=True)
    (backup_dir / name).write_bytes(data)
    return backup_dir


async def cmd_append(
    config: CliConfig,
    uploader: Any,
    notebook: str,
    text: str,
    *,
    agent: str = "Avery",
    dry_run: bool = False,
    now: datetime | None = None,
    items: list[dict] | None = None,
    layout_out: Path | None = None,
) -> dict:
    """Append the text as pages; with ``items`` (the daily's numbered lines and their
    record ids) write where every line and item landed (``layout_out``)."""
    writer = SupernoteWriter()
    target = f"{notebook}.note"
    notebook_bytes = await uploader.download_notebook(target)
    if dry_run:
        return {"notebook": notebook, "dry_run": True, "would_append": True}
    backup_dir = _backup(config, target, notebook_bytes, now=now)
    # One page per chunk of the content, as the service's write route does;
    # render_page alone draws one page and stops at its bottom edge, which is
    # how a 90-line Monday brief landed as its first ~35 lines on 2026-12-07.
    pages = writer.layout_content(agent, text)
    updated = notebook_bytes
    for page in pages:
        rendered = writer.render_page(agent, page["text"])
        updated = append_page_to_notebook(updated, rendered)
    verify_notebook_bytes(target, updated)
    layout = None
    if items is not None or layout_out is not None:
        import supernotelib

        from .layout import build_layout, page_ids_of

        first_page = supernotelib.load(io.BytesIO(notebook_bytes)).get_total_pages() + 1
        ids = page_ids_of(updated)
        layout = build_layout(
            notebook=target,
            agent=agent,
            pages=pages,
            items=items or [],
            page_ids=ids[first_page - 1 :],
            first_page=first_page,
            device_width=writer.device_width,
            printed_at=now or datetime.now(timezone.utc),
        )
        if layout_out is not None:
            layout_out.parent.mkdir(parents=True, exist_ok=True)
            layout_out.write_text(json.dumps(layout, indent=1) + "\n")
    ok = await _upload_bytes(uploader, target, updated)
    await _reverify_sha256(uploader, target, updated)
    return {
        "notebook": notebook,
        "uploaded": bool(ok),
        "backup_dir": backup_dir,
        "pages_appended": len(pages),
        "layout": str(layout_out) if layout_out else None,
        "items_placed": sum(len(p["items"]) for p in layout["pages"]) if layout else 0,
    }


def _format_marks(result: dict) -> str:
    marks = result.get("marks", [])
    if not marks:
        return f"{result['notebook']}: no new marks" + (
            f" ({result['reason']})" if result.get("reason") else ""
        )
    lines = [f"{result['notebook']}: {len(marks)} mark{'s' if len(marks) != 1 else ''}"]
    for m in marks:
        lines.append(f"  page {m['page']}: {m['description']}")
    if result.get("applied"):
        lines.append(f"  handed to the daily: {result.get('path')}")
    elif result.get("applied") is False and result.get("path"):
        lines.append(
            f"  the daily did not take them (rc {result.get('returncode')}): "
            f"{result.get('output', '')[-200:]}"
        )
    return "\n".join(lines)


def _load_items(path: Path | None) -> list[dict] | None:
    """The daily's sidecar: a list of items, or {"items": [...]}."""
    if path is None:
        return None
    data = json.loads(Path(path).read_text())
    return data["items"] if isinstance(data, dict) else data


async def cmd_marks(
    config: CliConfig,
    uploader: Any,
    notebook: str,
    *,
    file: Path | None = None,
    layout_dir: Path | None = None,
    out: Path | None = None,
    apply: bool = False,
    apply_cmd: str | None = None,
) -> dict:
    """Read his marks on our printed pages of a notebook; with ``apply`` hand them to
    the daily (``[marks] apply_cmd``) and count each read."""
    target = f"{notebook}.note"
    settings = marks_settings(
        config.raw_config or {}, layout_dir=layout_dir, apply_cmd=apply_cmd
    )
    if not settings["layout_dir"]:
        return {"notebook": notebook, "marks": [], "reason": "no layout_dir configured"}
    settings["ledger_db_path"] = settings["ledger_db_path"] or config.state_db_path
    data = Path(file).read_bytes() if file else await uploader.download_notebook(target)
    marks, ledger = collect(data, target, settings)
    result: dict = {
        "notebook": notebook,
        "layout_dir": str(settings["layout_dir"]),
        "marks": marks_to_json(marks),
        "applied": False,
    }
    if apply:
        result.update(hand_off(marks, settings, target, ledger, out))
    elif out is not None:
        # --out alone writes the marks and hands them to nobody (7 Dec 2026: it handed them off)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(
            json.dumps({"notebook": target, "marks": marks_to_json(marks)}, indent=1, ensure_ascii=False) + "\n"
        )
        result["path"] = str(out)
    ledger.close()
    return result


async def cmd_plan(
    config: CliConfig,
    uploader: Any,
    notebook: str,
    *,
    by_stars: bool = False,
    pages: list[int] | None = None,
    to: str | None = None,
) -> MovePlan:
    service = _build_service(uploader, config, notebook)
    source_bytes = await uploader.download_notebook(f"{notebook}.note")
    if by_stars:
        return await plan_starred_moves(service, source_bytes, to_override=to)
    if not pages or to is None:
        raise SystemExit("explicit plan requires --pages and --to")
    return plan_explicit_move(
        service, source_bytes=source_bytes, pages=list(pages), target=to
    )


async def cmd_move(
    config: CliConfig,
    uploader: Any,
    notebook: str,
    *,
    by_stars: bool = False,
    pages: list[int] | None = None,
    to: str | None = None,
    dry_run: bool = False,
    now: datetime | None = None,
) -> MoveResult:
    service = _build_service(uploader, config, notebook)
    source_bytes = await uploader.download_notebook(f"{notebook}.note")
    if by_stars:
        plan = await plan_starred_moves(service, source_bytes, to_override=to)
    else:
        if not pages or to is None:
            raise SystemExit("explicit move requires --pages and --to")
        plan = plan_explicit_move(
            service, source_bytes=source_bytes, pages=list(pages), target=to
        )
    return await execute_move_plan(
        service,
        plan,
        source_bytes=source_bytes,
        backups_root=config.backups_root,
        dry_run=dry_run,
        now=now,
    )


async def cmd_remove(
    config: CliConfig,
    uploader: Any,
    notebook: str,
    *,
    pages: list[int],
    dry_run: bool = False,
    now: datetime | None = None,
) -> dict:
    target = f"{notebook}.note"
    notebook_bytes = await uploader.download_notebook(target)
    if dry_run:
        return {"notebook": notebook, "dry_run": True, "would_remove": list(pages)}
    backup_dir = _backup(config, target, notebook_bytes, now=now)
    updated = remove_pages(notebook_bytes, pages=list(pages))
    verify_notebook_bytes(target, updated)
    ok = await _upload_bytes(uploader, target, updated)
    await _reverify_sha256(uploader, target, updated)
    return {
        "notebook": notebook,
        "uploaded": bool(ok),
        "backup_dir": backup_dir,
        "removed": list(pages),
    }


async def cmd_auth_status(uploader: Any) -> dict:
    await uploader.ensure_authenticated()
    auto_login = bool(os.environ.get("SN_PHONE") and os.environ.get("SN_PASSWORD"))
    return {
        "authenticated": True,
        "session_file": str(uploader.SESSION_FILE),
        "auto_login": auto_login,
    }


def cmd_changes(
    config: CliConfig,
    notebook: str,
    *,
    since: str | None = None,
    agent: str | None = None,
    advance: bool = False,
    latest: bool = False,
    include_text: bool = False,
) -> BaseModel:
    """Read cached ledger changes/state without Cloud or uploader access."""
    contract = SupernoteReadContract(config.raw_config or {}, config.state_db_path)
    if latest:
        return contract.get_latest_notebook_state(
            LatestNotebookStateRequest(notebook=notebook, include_text=include_text)
        )
    if include_text:
        raise SystemExit("changes --include-text requires --latest")
    response = contract.get_changes(
        NotebookChangesRequest(notebook=notebook, since=since, agent=agent)
    )
    if advance:
        if agent is None:
            raise SystemExit("changes --advance requires --agent")
        return contract.advance_agent_cursor(
            AdvanceAgentCursorRequest(
                agent=agent,
                notebook=notebook,
                change_id=response.next_cursor,
            )
        )
    return response


# ---------------------------------------------------------------------------
# Verbose formatting (the guidance the model reads)
# ---------------------------------------------------------------------------


def format_ls(notebooks: list[dict]) -> str:
    if not notebooks:
        return "No notebooks found in the cloud Note folder."
    lines = [f"Found {len(notebooks)} notebook(s):"]
    for nb in notebooks:
        lines.append(f"  {nb['name']}")
    lines.append("")
    lines.append("Next: `supernote show <notebook>` for a per-page overview.")
    return "\n".join(lines)


def format_show(notebook: str, rows: list[dict]) -> str:
    if not rows:
        return f"{notebook} has no pages."
    lines = [f"{notebook} — {len(rows)} page(s):", ""]
    for row in rows:
        star = "★" if row["starred"] else " "
        head = row["heading"] or ""
        preview = row["preview"] or ""
        lines.append(
            f"  {row['page']:>3} {star} {head:<20} {preview}  ({row['content_hash']})"
        )
    starred = [r for r in rows if r["starred"]]
    if starred:
        lines.append("")
        lines.append(
            f"{len(starred)} starred page(s). Next: "
            f"`supernote plan {notebook} --by-stars` to preview filing."
        )
    else:
        lines.append("")
        lines.append(
            f"Next: `supernote read {notebook} --pages N` for full page text "
            f"(pages are zero-based)."
        )
    return "\n".join(lines)


def format_plan(plan: MovePlan) -> str:
    lines = [
        f"Move plan for {plan.source_notebook} ({len(plan.annotations)} page(s)).",
        "This is a preview — nothing was changed.",
        "",
    ]
    if not plan.annotations:
        lines.append("Nothing to move.")
        return "\n".join(lines)
    for ann in plan.annotations:
        target = ann.target_notebook or "—"
        if ann.ledger_status == "already_moved":
            state = "already moved"
        elif ann.target_notebook is None:
            state = "needs review"
        else:
            state = "would move"
        lines.append(
            f"  page {ann.page} → {target}  [{state}]  "
            f"conf {ann.confidence:.2f}  op {ann.operation_id[:8]}"
        )
    ready = [
        a
        for a in plan.annotations
        if a.target_notebook and a.ledger_status != "already_moved"
    ]
    if ready:
        lines.append("")
        lines.append(
            f"Next: `supernote move {plan.source_notebook} --by-stars` to file "
            f"{len(ready)} page(s) through the safe pipeline."
        )
    return "\n".join(lines)


def format_move_result(result: MoveResult) -> str:
    lines: list[str] = []
    if result.dry_run:
        lines.append("Dry run — nothing was changed.")
    else:
        lines.append(f"Backed up to: {result.backup_dir}")
    for outcome in result.outcomes:
        lines.append(
            f"  {outcome.notebook}: {outcome.before_pages} → "
            f"{outcome.after_pages} pages"
        )
    if result.completed_pages:
        lines.append(f"Moved pages: {result.completed_pages}")
    if result.skipped_pages:
        lines.append(f"Skipped (already moved): {result.skipped_pages}")
    if result.needs_review_pages:
        lines.append(f"Needs review: {result.needs_review_pages}")
    if result.operation_ids:
        lines.append("Operation ids: " + ", ".join(result.operation_ids))
    lines.append("")
    lines.append("Next: `supernote show <notebook>` to verify the result.")
    return "\n".join(lines)


def format_changes(payload: BaseModel) -> str:
    data = payload.model_dump(mode="json")
    if "pages" in data:
        lines = [
            f"{data['notebook']} cached state at {data['notebook_revision']} ",
            f"({data['page_count']} page(s), next cursor {data['next_cursor']}).",
        ]
        for page in data["pages"]:
            preview = f" — {page['text_preview']}" if page.get("text_preview") else ""
            lines.append(
                f"  page {page['page_index']}: {page['page_id']} "
                f"[{page['ocr_status']}]{preview}"
            )
        return "\n".join(lines)

    if "changes" in data:
        lines = [
            f"{data['notebook']} changes since {data['cursor_kind']} "
            f"{data['cursor']} (next cursor {data['next_cursor']})."
        ]
        if not data["changes"]:
            lines.append("No cached changes found after that cursor.")
        for change in data["changes"]:
            idx = change["new_index"] if change["new_index"] is not None else "removed"
            preview = (
                f" — {change['text_preview']}" if change.get("text_preview") else ""
            )
            lines.append(
                f"  #{change['change_id']} {change['change_type']} "
                f"page {idx} ({change['page_id']}){preview}"
            )
        lines.append("Next: rerun with --advance --agent <agent> after consuming it.")
        return "\n".join(lines)

    if {"agent", "cursor", "advanced"}.issubset(data):
        state = "advanced" if data["advanced"] else "unchanged"
        return (
            f"{data['agent']} cursor for {data['notebook']} "
            f"{state}: {data['cursor']}"
        )

    if {"agent", "cursor"}.issubset(data):
        return f"{data['agent']} cursor for {data['notebook']}: {data['cursor']}"

    return json.dumps(data, indent=2)


def format_contract_error(error: ReadContractError | AgentError) -> str:
    payload = error.error if isinstance(error, ReadContractError) else error
    return format_agent_error(payload)


def _guidance(command: str, notebook: str | None = None) -> str:
    """Contextual next-step hint appended to every prose command output.

    The CLI is its own manual: each return points at the most sensible next
    command so an agent never has to guess what to do. Suppressed under --json/-q
    since it travels only with prose output.
    """
    nb = notebook or "<notebook>"
    hints: dict[str, str] = {
        "read": (
            f"\n\nNext: `supernote show {nb}` for the page index, or "
            f"`supernote move {nb} --by-stars` to file starred pages."
        ),
        "append": f"\n\nNext: `supernote show {nb}` to confirm the page landed.",
        "remove": f"\n\nNext: `supernote show {nb}` to confirm the new page list.",
        "auth_status": (
            "\n\nNext: run any read/write command — auth refreshes "
            "automatically when the session expires."
        ),
        "auth_login": "\n\nNext: run any read/write command; the session is fresh.",
    }
    return hints.get(command, "")


# ---------------------------------------------------------------------------
# argparse wiring + dispatch
# ---------------------------------------------------------------------------


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="supernote",
        description="Agent-facing Supernote Cloud CLI.",
        epilog=(
            "Conventions a cold agent must know:\n"
            "  - Auth is automatic: set SN_PHONE and SN_PASSWORD in your env so the\n"
            "    session refreshes itself when it expires. If unset, `auth login`\n"
            "    opens a visible browser and waits for a human.\n"
            "  - Notebook names may be bare or carry .note: 'Quick' == 'Quick.note'.\n"
            "  - Pages are ZERO-BASED: page 29 is the 30th page in the app.\n"
            "  - Every write command accepts --dry-run and is idempotent.\n"
            "  - Run `plan` before `move --by-stars` so routing is visible first.\n"
            "Run `supernote <command> --help` for per-command detail."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH)
    parser.add_argument(
        "--json", action="store_true", help="emit machine-readable JSON"
    )
    parser.add_argument("-q", "--quiet", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("ls", help="list cloud notebooks")

    p_show = sub.add_parser("show", help="per-page overview of a notebook")
    p_show.add_argument("notebook")
    p_show.add_argument("--pages", help="page spec, e.g. '3,4,5' or '3-8'")

    p_read = sub.add_parser("read", help="full OCR text of pages")
    p_read.add_argument("notebook")
    p_read.add_argument("--pages")
    p_read.add_argument("--render", action="store_true", help="write page PNGs to /tmp")

    p_append = sub.add_parser("append", help="append a page to a notebook")
    p_append.add_argument("notebook")
    p_append.add_argument("--text")
    p_append.add_argument("--file", type=Path)
    p_append.add_argument("--stdin", action="store_true")
    p_append.add_argument("--agent", default="Avery")
    p_append.add_argument("--dry-run", action="store_true")
    p_append.add_argument(
        "--items", type=Path, help="JSON of the numbered lines and their record ids"
    )
    p_append.add_argument(
        "--layout-out", type=Path, help="write where every line and item landed"
    )

    p_move = sub.add_parser("move", help="move pages through the full safe pipeline")
    p_move.add_argument("notebook")
    p_move.add_argument("--by-stars", action="store_true")
    p_move.add_argument("--pages", help="explicit page spec (with --to)")
    p_move.add_argument("--to", help="target notebook name")
    p_move.add_argument("--dry-run", action="store_true")

    p_plan = sub.add_parser("plan", help="read-only move preview (no writes)")
    p_plan.add_argument("notebook")
    p_plan.add_argument("--by-stars", action="store_true")
    p_plan.add_argument("--pages")
    p_plan.add_argument("--to")

    p_remove = sub.add_parser("remove", help="remove pages (safe pipeline)")
    p_remove.add_argument("notebook")
    p_remove.add_argument("--pages", required=True)
    p_remove.add_argument("--dry-run", action="store_true")

    p_marks = sub.add_parser("marks", help="read his marks on our printed pages")
    p_marks.add_argument("notebook")
    p_marks.add_argument("--file", type=Path, help="read this .note, not the cloud")
    p_marks.add_argument("--layout-dir", type=Path, help="where the runs' layouts are")
    p_marks.add_argument("--out", type=Path, help="also write the marks JSON here")
    p_marks.add_argument("--apply", action="store_true", help="hand them to the daily")

    p_changes = sub.add_parser(
        "changes",
        help="query cached ledger changes without contacting Supernote Cloud",
    )
    p_changes.add_argument("notebook")
    p_changes.add_argument("--since", help="change ID or ISO timestamp cursor")
    p_changes.add_argument("--agent", help="read changes after this agent's cursor")
    p_changes.add_argument(
        "--advance",
        action="store_true",
        help="after a successful agent query, advance that agent cursor",
    )
    p_changes.add_argument(
        "--latest",
        action="store_true",
        help="return latest cached notebook/page state instead of changes",
    )
    p_changes.add_argument(
        "--include-text",
        action="store_true",
        help=(
            "with --latest, return full cached page OCR text "
            "(default latest output is preview-only)"
        ),
    )

    p_record = sub.add_parser(
        "record",
        help="query the page OCR record index (no cloud, no uploader)",
    )
    p_record.add_argument(
        "--db",
        type=Path,
        default=None,
        help="record index path (default: the record index in the supernote state folder)",
    )
    record_sub = p_record.add_subparsers(dest="record_command", required=True)
    r_status = record_sub.add_parser(
        "status", help="notebooks, pages, read, unread, per notebook"
    )
    r_search = record_sub.add_parser(
        "search", help="find words in the current reading of each page"
    )
    r_search.add_argument("query")
    r_search.add_argument("--notebook")
    r_search.add_argument("--limit", type=int, default=10)
    r_show = record_sub.add_parser(
        "show", help="one page's current reading and its earlier ink"
    )
    r_show.add_argument("notebook")
    r_show.add_argument("page", help="zero-based page index or a page id")
    r_notebook = record_sub.add_parser(
        "notebook", help="every page of one notebook with its current text"
    )
    r_notebook.add_argument("notebook")
    for r_sub in (r_status, r_search, r_show, r_notebook):
        # --db is accepted after the verb too: supernote record status --db PATH
        r_sub.add_argument("--db", type=Path, default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    p_auth = sub.add_parser("auth", help="cloud auth")
    auth_sub = p_auth.add_subparsers(dest="auth_command", required=True)
    auth_sub.add_parser("status")
    auth_sub.add_parser("login")
    return parser


def _read_append_text(args: argparse.Namespace) -> str:
    if args.stdin:
        return sys.stdin.read()
    if args.file:
        return Path(args.file).read_text()
    if args.text is None:
        raise SystemExit("append requires one of --text, --file, or --stdin")
    return str(args.text)


def _jsonable(obj: Any) -> Any:
    if isinstance(obj, BaseModel):
        return obj.model_dump(mode="json")
    if is_dataclass(obj):
        return asdict(obj)
    if isinstance(obj, list) and obj and is_dataclass(obj[0]):
        return [asdict(item) for item in obj]
    return obj


def _format_read(rows: list[dict]) -> str:
    parts = []
    for r in rows:
        chunk = f"[page {r['page']}]"
        if r.get("image"):
            chunk += f"\n(image: {r['image']})"
        chunk += f"\n{r['text']}"
        parts.append(chunk)
    return "\n\n".join(parts) or "(empty)"


async def _run_command(
    args: argparse.Namespace, config: CliConfig, uploader: Any
) -> None:
    # Accept both 'Quick' and 'Quick.note'; verbs append '.note' internally.
    if getattr(args, "notebook", None):
        args.notebook = _normalize_notebook(args.notebook)
    if getattr(args, "to", None):
        args.to = _normalize_notebook(args.to)

    def emit(payload: Any, text: str) -> None:
        if args.json:
            print(json.dumps(_jsonable(payload), default=str, indent=2))
        elif not args.quiet:
            print(text)

    if args.command == "ls":
        rows = await cmd_ls(uploader)
        emit(rows, format_ls(rows))
    elif args.command == "show":
        rows = await cmd_show(
            config, uploader, args.notebook, pages=_parse_pages(args.pages)
        )
        emit(rows, format_show(args.notebook, rows))
    elif args.command == "read":
        rows = await cmd_read(
            config,
            uploader,
            args.notebook,
            pages=_parse_pages(args.pages),
            render=args.render,
        )
        emit(rows, _format_read(rows) + _guidance("read", args.notebook))
    elif args.command == "append":
        text = _read_append_text(args)
        result = await cmd_append(
            config,
            uploader,
            args.notebook,
            text,
            agent=args.agent,
            dry_run=args.dry_run,
            items=_load_items(args.items),
            layout_out=args.layout_out,
        )
        msg = (
            "Dry run — no page appended."
            if result.get("dry_run")
            else (
                f"Appended a page to {result['notebook']}. "
                f"Backed up to {result['backup_dir']}."
            )
        )
        emit(result, msg + _guidance("append", args.notebook))
    elif args.command == "plan":
        plan = await cmd_plan(
            config,
            uploader,
            args.notebook,
            by_stars=args.by_stars,
            pages=_parse_pages(args.pages),
            to=args.to,
        )
        emit(plan.annotations, format_plan(plan))
    elif args.command == "move":
        move_result = await cmd_move(
            config,
            uploader,
            args.notebook,
            by_stars=args.by_stars,
            pages=_parse_pages(args.pages),
            to=args.to,
            dry_run=args.dry_run,
        )
        emit(move_result, format_move_result(move_result))
    elif args.command == "remove":
        result = await cmd_remove(
            config,
            uploader,
            args.notebook,
            pages=_parse_pages(args.pages) or [],
            dry_run=args.dry_run,
        )
        msg = (
            "Dry run — nothing removed."
            if result.get("dry_run")
            else (
                f"Removed {result['removed']} from {result['notebook']}. "
                f"Backed up to {result['backup_dir']}."
            )
        )
        emit(result, msg + _guidance("remove", args.notebook))
    elif args.command == "marks":
        result = await cmd_marks(
            config,
            uploader,
            args.notebook,
            file=args.file,
            layout_dir=args.layout_dir,
            out=args.out,
            apply=args.apply,
        )
        emit(result, _format_marks(result))
    elif args.command == "changes":
        result = cmd_changes(
            config,
            args.notebook,
            since=args.since,
            agent=args.agent,
            advance=args.advance,
            latest=args.latest,
            include_text=args.include_text,
        )
        emit(result, format_changes(result))
    elif args.command == "auth":
        if args.auth_command == "status":
            result = await cmd_auth_status(uploader)
            armed = (
                "armed (SN_PHONE/SN_PASSWORD set)"
                if result["auto_login"]
                else "NOT set — login will open a browser and wait for a human"
            )
            emit(
                result,
                f"Authenticated. Session at {result['session_file']}. "
                f"Auto-login: {armed}." + _guidance("auth_status"),
            )
        else:
            raise SystemExit(
                "`supernote auth login` runs before this dispatch point. "
                "If you see this, report it as a bug."
            )


def _run_record(args: argparse.Namespace) -> int:
    db_path = Path(args.db) if getattr(args, "db", None) else DEFAULT_RECORD_DB
    if not db_path.exists():
        message = (
            f"The page record index is missing at {db_path}. Build it with "
            "`python -m paia_supernote.record_sync --cap 0` (downloads the cloud "
            "notes and indexes what is already read; no OCR)."
        )
        if args.json:
            print(
                json.dumps(
                    {"error": "missing_record_index", "db": str(db_path), "message": message}
                ),
                file=sys.stderr,
            )
        else:
            print(message, file=sys.stderr)
        return 1
    try:
        if args.record_command == "status":
            payload: Any = record_query.status(db_path)
            text = record_query.format_status(payload)
        elif args.record_command == "search":
            notebook = _normalize_notebook(args.notebook) if args.notebook else None
            payload = record_query.search(
                db_path, args.query, notebook=notebook, limit=args.limit
            )
            text = record_query.format_search(args.query, payload)
        elif args.record_command == "show":
            payload = record_query.show(
                db_path, _normalize_notebook(args.notebook), args.page
            )
            text = record_query.format_show(payload)
        else:
            notebook = _normalize_notebook(args.notebook)
            payload = record_query.notebook_pages(db_path, notebook)
            text = record_query.format_notebook(notebook, payload)
    except ValueError as exc:
        if args.json:
            print(json.dumps({"error": "not_found", "message": str(exc)}), file=sys.stderr)
        else:
            print(str(exc), file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(payload, default=str, indent=2))
    elif not args.quiet:
        print(text)
    return 0


async def _dispatch(args: argparse.Namespace, config: CliConfig) -> int:
    if args.command == "record":
        return _run_record(args)

    if args.command == "changes":
        await _run_command(args, config, uploader=None)
        return 0

    if args.command == "auth" and args.auth_command == "login":
        # With SN_PHONE/SN_PASSWORD set, login is headless + automatic; otherwise
        # a visible browser opens so a human can complete the login.
        headless = bool(os.environ.get("SN_PHONE") and os.environ.get("SN_PASSWORD"))
        uploader = SupernoteUploader(headless=headless)
        try:
            await uploader.start()
            await uploader.ensure_authenticated()
            print(f"Session saved to {uploader.SESSION_FILE}" + _guidance("auth_login"))
        finally:
            await uploader.stop()
        return 0

    uploader = SupernoteUploader()
    try:
        await uploader.start()
        await _run_command(args, config, uploader)
    finally:
        await uploader.stop()
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    config = load_cli_config(args.config)
    try:
        return asyncio.run(_dispatch(args, config))
    except ReadContractError as exc:
        if args.json:
            print(agent_error_json(exc.error), file=sys.stderr)
        else:
            print(format_contract_error(exc), file=sys.stderr)
        return 2
    except UploadAuthError:
        error = cloud_auth_error(auth_recovery_message())
        if args.json:
            print(agent_error_json(error), file=sys.stderr)
        else:
            print(format_contract_error(error), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
