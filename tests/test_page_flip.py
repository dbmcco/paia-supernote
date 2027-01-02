from __future__ import annotations

import io
import json
import threading
from urllib.request import Request, urlopen

import pytest
from PIL import Image, ImageDraw

from paia_supernote import page_flip
from paia_supernote.page_record import Reading, Record


def _png(bands=((50, 80), (120, 150)), size=(400, 300)):
    img = Image.new("L", size, 255)
    d = ImageDraw.Draw(img)
    for y0, y1 in bands:
        d.rectangle([40, y0, 360, y1], fill=0)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _db(tmp_path, text="hello world this is a line\nsecond line here"):
    db = tmp_path / "record.db"
    rec = Record(db)
    rec.init_schema()
    rec.observe("Quick", [("P1", "h1")], now="2026-12-31T02:00:00+00:00")
    rec.append(
        Reading(
            page_id="P1",
            page_hash="h1",
            model="muse-spark-open",
            read_at="2026-12-31T02:05:00+00:00",
            text=text,
        )
    )
    return db


def test_list_pages_returns_read_pages_with_preview(tmp_path):
    pages = page_flip.list_pages(_db(tmp_path))
    assert [p["notebook"] for p in pages] == ["Quick"]
    assert pages[0]["page"] == 0
    assert pages[0]["page_id"] == "P1"
    assert pages[0]["model"] == "muse-spark-open"
    assert pages[0]["preview"] == "hello world this is a line"
    assert pages[0]["chars"] > 0


def test_page_payload_aligns_bands_to_lines(tmp_path):
    payload = page_flip.page_payload(
        _db(tmp_path), "Quick", "P1", image_bytes=_png()
    )
    assert payload["notebook"] == "Quick"
    assert payload["width"] == 400 and payload["height"] == 300
    assert payload["bands"] == 2
    assert payload["lines"] == 2
    assert len(payload["boxes"]) == 2
    assert payload["boxes"][0]["line"] == 0
    assert payload["boxes"][0]["text"] == "hello world this is a line"
    assert payload["boxes"][0]["band"]["y0"] == 50
    assert payload["boxes"][1]["band"]["y0"] == 120
    assert payload["unboxed_lines"] == []


def test_page_payload_names_an_unknown_page(tmp_path):
    with pytest.raises((KeyError, ValueError)):
        page_flip.page_payload(_db(tmp_path), "Quick", "NOPE", image_bytes=_png())


def test_save_edit_appends_a_hand_edited_reading(tmp_path, monkeypatch):
    db = _db(tmp_path)
    calls = []
    monkeypatch.setattr(
        page_flip, "commit_record", lambda root, msg: calls.append((str(root), msg)) or True
    )
    result = page_flip.save_edit(
        db, tmp_path / "record", "Quick", "P1", "edited line one\nedited line two",
        now="2027-01-02T12:00:00+00:00",
    )
    assert result["ok"] is True
    assert result["page_id"] == "P1"
    assert result["chars"] == len("edited line one\nedited line two")
    assert calls and "hand edit Quick p0" in calls[0][1]
    payload = page_flip.page_payload(db, "Quick", "P1", image_bytes=_png())
    assert payload["text"] == "edited line one\nedited line two"
    assert payload["model"] == "hand-edited"
    md = (tmp_path / "record" / "Quick" / "P1.md")
    assert md.exists() and "edited line one" in md.read_text(encoding="utf-8")


def _get(url):
    with urlopen(url, timeout=5) as r:
        return r.status, r.headers.get("Content-Type", ""), r.read()


def test_server_serves_pages_page_image_and_save(tmp_path, monkeypatch):
    db = _db(tmp_path)
    png = _png()
    monkeypatch.setattr(page_flip, "fetch_page_image", lambda nb, pid, **kw: png)
    monkeypatch.setattr(page_flip, "commit_record", lambda root, msg: True)
    server = page_flip.make_server(db, tmp_path / "record", port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        status, ctype, body = _get(base + "/")
        assert status == 200 and "text/html" in ctype and b"page flip" in body.lower()
        status, ctype, body = _get(base + "/api/pages")
        j = json.loads(body)
        assert j["pages"][0]["notebook"] == "Quick"
        status, ctype, body = _get(base + "/api/page?notebook=Quick&page_id=P1")
        j = json.loads(body)
        assert j["text"].startswith("hello world")
        assert len(j["boxes"]) == 2
        status, ctype, body = _get(base + "/img/Quick/P1.png")
        assert status == 200 and ctype == "image/png" and body[:4] == b"\x89PNG"
        req = Request(
            base + "/api/save",
            data=json.dumps({"notebook": "Quick", "page_id": "P1", "text": "new text"}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(req, timeout=5) as r:
            saved = json.loads(r.read())
        assert saved["ok"] is True and saved["chars"] == 8
    finally:
        server.shutdown()
        server.server_close()

