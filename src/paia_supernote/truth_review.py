"""Local review server for correcting the OCR golden-corpus truth files.

One page per entry: the rendered PNG beside the current reader draft, and a
textarea that saves the corrected transcript straight into truth/<name>.txt.
Stdlib only. Binds 127.0.0.1; exposed on the tailnet with tailscale serve.
"""

from __future__ import annotations

import argparse
import json
import os
import re
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

from paia_supernote.truth_review_ui import PAGE_HTML

PLACEHOLDER = "(uncorrected draft)"
DEFAULT_CORPUS_DIR = Path(__file__).resolve().parents[2] / "eval-corpus-2026-12"
DEFAULT_PORT = 8767
_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")


@dataclass(frozen=True)
class Entry:
    name: str
    notebook: str
    page: int
    page_id: str
    page_hash: str
    chars: int
    draft: str


def is_corrected(text: str | None) -> bool:
    stripped = (text or "").strip()
    return bool(stripped) and stripped != PLACEHOLDER


def read_sources(corpus_dir: Path) -> list[Entry]:
    sources = corpus_dir / "sources.tsv"
    if not sources.exists():
        return []
    entries: list[Entry] = []
    for line in sources.read_text(encoding="utf-8").splitlines()[1:]:
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        name, notebook, page = parts[0], parts[1], int(parts[2])
        draft_path = corpus_dir / "truth-drafts" / (name + ".txt")
        draft = draft_path.read_text(encoding="utf-8") if draft_path.exists() else ""
        entries.append(
            Entry(
                name=name,
                notebook=notebook,
                page=page,
                page_id=parts[3] if len(parts) > 3 else "",
                page_hash=parts[4] if len(parts) > 4 else "",
                chars=int(parts[5]) if len(parts) > 5 and parts[5].isdigit() else len(draft),
                draft=draft,
            )
        )
    return entries


def truth_path(corpus_dir: Path, name: str) -> Path:
    return corpus_dir / "truth" / (name + ".txt")


def read_truth(corpus_dir: Path, name: str) -> str:
    path = truth_path(corpus_dir, name)
    return path.read_text(encoding="utf-8") if path.exists() else ""


def list_pages(corpus_dir: Path) -> list[dict]:
    out: list[dict] = []
    for entry in read_sources(corpus_dir):
        truth = read_truth(corpus_dir, entry.name)
        out.append(
            {
                "name": entry.name,
                "notebook": entry.notebook,
                "page": entry.page,
                "draft": entry.draft,
                "truth": truth,
                "corrected": is_corrected(truth),
                "has_image": (corpus_dir / (entry.name + ".png")).exists(),
            }
        )
    return out


def save_truth(corpus_dir: Path, name: str, text: str) -> dict:
    if name not in {entry.name for entry in read_sources(corpus_dir)}:
        raise KeyError(name)
    path = truth_path(corpus_dir, name)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
    return {"ok": True, "name": name, "corrected": is_corrected(text), "chars": len(text.strip())}


def make_handler(corpus_dir: Path):
    names = {entry.name for entry in read_sources(corpus_dir)}

    class Handler(BaseHTTPRequestHandler):
        server_version = "truth-review"

        def log_message(self, _format: str, *_args: object) -> None:
            return

        def do_GET(self) -> None:  # noqa: N802
            path = urlparse(self.path).path
            if path in ("/", "/index.html"):
                self._send_bytes(PAGE_HTML.encode("utf-8"), "text/html; charset=utf-8")
            elif path == "/api/pages":
                self._send_json({"pages": list_pages(corpus_dir)})
            elif path.startswith("/img/"):
                name = unquote(path[len("/img/"):])
                if name.endswith(".png"):
                    name = name[:-4]
                if not _NAME_RE.match(name) or name not in names:
                    self._send_json({"ok": False, "error": "unknown page"}, HTTPStatus.NOT_FOUND)
                    return
                image = corpus_dir / (name + ".png")
                if not image.exists():
                    self._send_json({"ok": False, "error": "no image"}, HTTPStatus.NOT_FOUND)
                    return
                self._send_bytes(image.read_bytes(), "image/png")
            else:
                self._send_json({"ok": False, "error": "not found"}, HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:  # noqa: N802
            if urlparse(self.path).path != "/api/save":
                self._send_json({"ok": False, "error": "not found"}, HTTPStatus.NOT_FOUND)
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
                payload = json.loads(self.rfile.read(length) or b"{}")
                name = str(payload.get("name") or "")
                text = payload.get("text")
                if not isinstance(text, str):
                    raise ValueError("text must be a string")
                result = save_truth(corpus_dir, name, text)
            except KeyError:
                self._send_json({"ok": False, "error": "unknown page"}, HTTPStatus.NOT_FOUND)
                return
            except (ValueError, json.JSONDecodeError) as exc:
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            self._send_json(result)

        def _send_json(self, payload: object, status: HTTPStatus = HTTPStatus.OK) -> None:
            body = json.dumps(payload).encode("utf-8")
            self._send_bytes(body, "application/json; charset=utf-8", status=status)

        def _send_bytes(self, body: bytes, content_type: str, status: HTTPStatus = HTTPStatus.OK) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

    return Handler


def make_server(corpus_dir: Path, host: str = "127.0.0.1", port: int = DEFAULT_PORT) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((host, port), make_handler(corpus_dir))
    server.daemon_threads = True
    return server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Review and correct the OCR corpus truth files")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--corpus", default=str(DEFAULT_CORPUS_DIR))
    args = parser.parse_args(argv)
    corpus_dir = Path(args.corpus)
    server = make_server(corpus_dir, args.host, args.port)
    print(f"truth review: {len(read_sources(corpus_dir))} pages from {corpus_dir} on http://{args.host}:{args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
