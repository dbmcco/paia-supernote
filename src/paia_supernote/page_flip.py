"""Flip viewer for a record page: the page's ink under its reading, editable.

Local stdlib server (127.0.0.1). The page image comes from the organizer
service (it renders the notebook page); the text comes from the record index
(record.db). Ink bands on the page align to the reading's lines and draw as
editable boxes over the ink; "flip" toggles the text layer. Saving appends a
new reading (model "hand-edited") to the record, exports the record tree and
commits it.
"""

from __future__ import annotations

import argparse
import asyncio
import io
import json
import urllib.parse
import urllib.request
from collections import OrderedDict
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np
from PIL import Image

from paia_supernote.page_bands import align_bands_to_lines, line_bands
from paia_supernote.page_flip_ui import FLIP_HTML
from paia_supernote.page_record import Reading, Record
from paia_supernote.record_query import notebook_pages, show as record_show, status as record_status
from paia_supernote.record_sync import (
    DEFAULT_RECORD_DB,
    DEFAULT_RECORD_DIR,
    commit_record,
)

DEFAULT_PORT = 8768
ORGANIZER_URL = "http://127.0.0.1:8766"


def list_pages(db_path: Path) -> list[dict]:
    """Every read record page: notebook, page index, page id, model, first line."""
    out: list[dict] = []
    for item in record_status(db_path)["by_notebook"]:
        notebook = item["notebook"]
        for row in notebook_pages(db_path, notebook):
            text = row.get("text") or ""
            if not text.strip():
                continue
            first = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
            out.append(
                {
                    "notebook": notebook,
                    "page": row["page"],
                    "page_id": row["page_id"],
                    "model": row.get("model"),
                    "read_at": row.get("read_at"),
                    "chars": len(text),
                    "preview": first[:70],
                }
            )
    out.sort(key=lambda r: (r["notebook"].lower(), r["page"]))
    return out


def fetch_page_image(
    notebook: str, page_id: str, *, organizer_url: str = ORGANIZER_URL
) -> bytes:
    """The organizer's full-resolution render of the page (PNG bytes)."""
    url = (
        organizer_url.rstrip("/")
        + "/api/notebooks/"
        + urllib.parse.quote(notebook, safe="")
        + "/pages/"
        + urllib.parse.quote(page_id, safe="")
        + "/image?scale=1.0"
    )
    with urllib.request.urlopen(url, timeout=120) as resp:
        return resp.read()


_IMAGE_CACHE: "OrderedDict[tuple[str, str], bytes]" = OrderedDict()
_IMAGE_CACHE_MAX = 8


def cached_page_image(
    notebook: str, page_id: str, *, organizer_url: str = ORGANIZER_URL
) -> bytes:
    """fetch_page_image with a small in-memory cache (page view reads it twice)."""
    key = (notebook, page_id)
    if key in _IMAGE_CACHE:
        _IMAGE_CACHE.move_to_end(key)
        return _IMAGE_CACHE[key]
    raw = fetch_page_image(notebook, page_id, organizer_url=organizer_url)
    _IMAGE_CACHE[key] = raw
    while len(_IMAGE_CACHE) > _IMAGE_CACHE_MAX:
        _IMAGE_CACHE.popitem(last=False)
    return raw


def page_payload(
    db_path: Path,
    notebook: str,
    page_id: str,
    *,
    image_bytes: bytes | None = None,
    organizer_url: str = ORGANIZER_URL,
) -> dict:
    """Reading text + ink bands aligned to its lines, for one page."""
    spot = record_show(db_path, notebook, page_id)
    reading = spot.get("reading") or {}
    text = reading.get("text") or ""
    raw = image_bytes if image_bytes is not None else cached_page_image(
        notebook, page_id, organizer_url=organizer_url
    )
    img = Image.open(io.BytesIO(raw))
    bands = line_bands(np.array(img.convert("L")))
    lines = [ln for ln in text.splitlines() if ln.strip()]
    pairs = align_bands_to_lines(bands, lines)
    boxes = [
        {
            "band": bands[bi],
            "line": li,
            "text": lines[li],
        }
        for bi, li in pairs
    ]
    boxed = {li for _bi, li in pairs}
    return {
        "notebook": spot["notebook"],
        "page": spot["page"],
        "page_id": spot["page_id"],
        "page_hash": spot["page_hash"],
        "state": spot["state"],
        "model": reading.get("model"),
        "read_at": reading.get("read_at"),
        "text": text,
        "width": img.width,
        "height": img.height,
        "bands": len(bands),
        "lines": len(lines),
        "boxes": boxes,
        "unboxed_lines": [i for i in range(len(lines)) if i not in boxed],
    }


def save_edit(
    db_path: Path,
    record_dir: Path,
    notebook: str,
    page_id: str,
    text: str,
    *,
    now: str | None = None,
) -> dict:
    """Append the edited text as a new reading, export the record, commit."""
    spot = record_show(db_path, notebook, page_id)
    rec = Record(Path(db_path))
    rec.init_schema()
    stamp = now or datetime.now(timezone.utc).isoformat()
    added = rec.append(
        Reading(
            page_id=spot["page_id"],
            page_hash=spot["page_hash"],
            model="hand-edited",
            read_at=stamp,
            text=text,
        )
    )
    rec.export(Path(record_dir))
    commit_record(Path(record_dir), f"record: hand edit {notebook} p{spot['page']}")
    return {
        "ok": True,
        "notebook": notebook,
        "page_id": spot["page_id"],
        "page": spot["page"],
        "read_at": stamp,
        "appended": bool(added),
        "chars": len(text),
    }


def reread_page(
    db_path: Path,
    record_dir: Path,
    notebook: str,
    page_id: str,
    *,
    now: str | None = None,
) -> dict:
    """Transcribe one page again with the wired reader; append that reading."""
    spot = record_show(db_path, notebook, page_id)
    from paia_supernote.main import load_config
    from paia_supernote.reader import build_reader
    from paia_supernote.uploader import SupernoteUploader

    async def _run():
        reader = build_reader(load_config())
        uploader = SupernoteUploader()
        await uploader.start()
        try:
            note_bytes = await uploader.download_notebook(f"{notebook}.note")
        finally:
            await uploader.stop()
        texts, failures = await reader.transcribe_pages(note_bytes, pages=[spot["page"]])
        model = str(getattr(reader, "vision_model_name", "") or "unknown")
        return texts, failures, model

    texts, failures, model = asyncio.run(_run())
    text = texts.get(spot["page"])
    if text is None:
        raise RuntimeError(f"the reader returned nothing for page {spot['page']}")
    stamp = now or datetime.now(timezone.utc).isoformat()
    rec = Record(Path(db_path))
    rec.init_schema()
    rec.append(
        Reading(
            page_id=spot["page_id"],
            page_hash=spot["page_hash"],
            model=model,
            read_at=stamp,
            text=text,
        )
    )
    rec.export(Path(record_dir))
    commit_record(Path(record_dir), f"record: re-read {notebook} p{spot['page']} ({model})")
    return {
        "ok": True,
        "notebook": notebook,
        "page_id": spot["page_id"],
        "page": spot["page"],
        "model": model,
        "read_at": stamp,
        "text": text,
        "chars": len(text),
    }


def make_handler(
    db_path: Path, record_dir: Path, *, organizer_url: str = ORGANIZER_URL
):
    class Handler(BaseHTTPRequestHandler):
        server_version = "page-flip"

        def log_message(self, _format: str, *_args: object) -> None:
            return

        def _query(self) -> dict[str, str]:
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            return {k: v[0] for k, v in q.items() if v}

        def do_GET(self) -> None:  # noqa: N802
            path = urllib.parse.urlparse(self.path).path
            if path in ("/", "/index.html"):
                self._send_bytes(FLIP_HTML.encode("utf-8"), "text/html; charset=utf-8")
                return
            if path == "/api/pages":
                self._send_json({"pages": list_pages(db_path)})
                return
            if path == "/api/page":
                q = self._query()
                try:
                    payload = page_payload(
                        db_path,
                        q.get("notebook", ""),
                        q.get("page_id", ""),
                        organizer_url=organizer_url,
                    )
                except (KeyError, ValueError, OSError) as exc:
                    self._send_json(
                        {"ok": False, "error": str(exc)}, HTTPStatus.NOT_FOUND
                    )
                    return
                self._send_json(payload)
                return
            parts = [urllib.parse.unquote(p) for p in path.strip("/").split("/") if p]
            if len(parts) == 3 and parts[0] == "img" and parts[2].endswith(".png"):
                page_id = parts[2][:-4]
                try:
                    raw = cached_page_image(
                        parts[1], page_id, organizer_url=organizer_url
                    )
                except OSError as exc:
                    self._send_json(
                        {"ok": False, "error": str(exc)}, HTTPStatus.NOT_FOUND
                    )
                    return
                self._send_bytes(raw, "image/png")
                return
            self._send_json({"ok": False, "error": "not found"}, HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:  # noqa: N802
            route = urllib.parse.urlparse(self.path).path
            if route not in ("/api/save", "/api/reread"):
                self._send_json({"ok": False, "error": "not found"}, HTTPStatus.NOT_FOUND)
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
                payload = json.loads(self.rfile.read(length) or b"{}")
                notebook = str(payload.get("notebook") or "")
                page_id = str(payload.get("page_id") or "")
                if route == "/api/save":
                    text = payload.get("text")
                    if not isinstance(text, str):
                        raise ValueError("text must be a string")
                    result = save_edit(db_path, record_dir, notebook, page_id, text)
                else:
                    result = reread_page(db_path, record_dir, notebook, page_id)
            except (KeyError, ValueError) as exc:
                self._send_json(
                    {"ok": False, "error": str(exc)}, HTTPStatus.NOT_FOUND
                )
                return
            except json.JSONDecodeError as exc:
                self._send_json(
                    {"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST
                )
                return
            except Exception as exc:  # noqa: BLE001 - reader/uploader failures
                self._send_json(
                    {"ok": False, "error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR
                )
                return
            self._send_json(result)

        def _send_json(self, payload: object, status: HTTPStatus = HTTPStatus.OK) -> None:
            body = json.dumps(payload).encode("utf-8")
            self._send_bytes(body, "application/json; charset=utf-8", status=status)

        def _send_bytes(
            self, body: bytes, content_type: str, status: HTTPStatus = HTTPStatus.OK
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

    return Handler


def make_server(
    db_path: Path,
    record_dir: Path,
    *,
    host: str = "127.0.0.1",
    port: int = DEFAULT_PORT,
    organizer_url: str = ORGANIZER_URL,
) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((host, port), make_handler(db_path, record_dir, organizer_url=organizer_url))
    server.daemon_threads = True
    return server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Flip viewer: page ink under its reading, editable")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--record-db", default=str(DEFAULT_RECORD_DB))
    parser.add_argument("--record-dir", default=str(DEFAULT_RECORD_DIR))
    parser.add_argument("--organizer-url", default=ORGANIZER_URL)
    args = parser.parse_args(argv)
    server = make_server(
        Path(args.record_db).expanduser(),
        Path(args.record_dir).expanduser(),
        host=args.host,
        port=args.port,
        organizer_url=args.organizer_url,
    )
    print(f"page flip: http://{args.host}:{args.port}/", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

