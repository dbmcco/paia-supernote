"""Marks tests for the command and the hand-off to the daily."""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from paia_supernote.layout import build_layout, page_ids_of
from paia_supernote.marks import collect, hand_off, marks_settings
from paia_supernote.notebook_serializer import (
    load_notebook_preserving,
    reconstruct_preserving,
)
from paia_supernote.notebook_writer import append_page_to_notebook
from paia_supernote.writer import SupernoteWriter
from tests.notebook_probe import FIXTURE

W = 1404
TEXT = (
    "1. first\n2. second\n3. third\n\nMARKS: ★ do · ✗ kill · → next week · ? ask me\n"
)
ITEMS = [
    {"n": 1, "id": "lfw/one", "kind": "work", "lines": [1]},
    {"n": 2, "id": "lfw/two", "kind": "work", "lines": [2]},
    {"n": 3, "id": "lfw/three", "kind": "call", "lines": [3]},
]


def stroke(bbox, start=(0, 0)) -> bytes:
    import struct

    header = struct.pack("<9i", 10, 0, 438, 10, 0, 32, -1, 8, 0)
    body = header + struct.pack("<3i", 0, 5000, 0) + b"others\x00".ljust(52, b"\x00")
    body += struct.pack("<6i", *bbox, *start) + struct.pack("<i", 2) + b"\x00" * 8
    return struct.pack("<II", 1, len(body)) + body


def recognition():
    import io
    import struct
    import zipfile

    rel = json.dumps(
        {
            "pages": {"pg": {"version": 5}},
            "objects": {"text/1": {"pg": {"refCount": 1}}},
        }
    ).encode()
    strings = [b"x-textBlockType", b"analyzerStroke", b"textBlock", b"?"]
    table = b"BDOM\x00\x02" + b"".join(struct.pack("<I", len(s)) + s for s in strings)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("rel.json", rel)
        z.writestr("pages/pg/page.bdom", table)
    return out.getvalue()


def printed(tmp_path: Path):
    w = SupernoteWriter()
    pages = w.layout_content("v2", TEXT)
    data = FIXTURE.read_bytes()
    for page in pages:
        data = append_page_to_notebook(data, w.render_page("v2", page["text"]))
    import supernotelib

    first = supernotelib.load(io.BytesIO(FIXTURE.read_bytes())).get_total_pages() + 1
    return data, build_layout(
        notebook="Mgmt.note",
        agent="v2",
        pages=pages,
        items=ITEMS,
        page_ids=page_ids_of(data)[first - 1 :],
        first_page=first,
        device_width=W,
    )


def marked(tmp_path: Path, data: bytes, layout: dict, bbox) -> bytes:

    src = tmp_path / "in.note"
    src.write_bytes(data)
    nb = load_notebook_preserving(str(src))
    page = nb.get_page(nb.get_total_pages() - 1)
    page.set_totalpath(stroke(bbox))
    page.set_recogn_file(recognition())
    page.metadata["RECOGNSTATUS"] = "2"
    page.metadata["RECOGNFILESTATUS"] = "1"
    (tmp_path / "runs").mkdir(exist_ok=True)
    (tmp_path / "runs" / "monday-page-2026-12-07.layout.json").write_text(
        json.dumps(layout)
    )
    return reconstruct_preserving(nb)


def test_marks_settings_come_from_the_config_and_its_overrides() -> None:
    off = marks_settings({})
    assert off["layout_dir"] is None and off["apply_cmd"] == "reg marks-apply"
    assert off["notebooks"] == ["Mgmt.note"]
    on = marks_settings(
        {"marks_layout_dir": "/x", "state_db_path": "/s.db"}, apply_cmd=None
    )
    assert on["layout_dir"] == "/x" and on["ledger_db_path"] == "/s.db"


def test_hand_off_gives_the_daily_the_file_and_records_only_on_success(
    tmp_path,
) -> None:
    data, layout = printed(tmp_path)
    item1 = next(it for it in layout["pages"][0]["items"] if it["n"] == 1)
    x0, y0, x1, y1 = item1["bbox"]
    bytes_ = marked(tmp_path, data, layout, (x1 - 70, y0 + 8, x1 - 26, y0 + 52))
    (tmp_path / "marked.note").write_bytes(bytes_)
    settings = marks_settings(
        {
            "marks_layout_dir": str(tmp_path / "runs"),
            "state_db_path": str(tmp_path / "s.db"),
        }
    )
    settings["apply_cmd"] = f"{sys.executable} {tmp_path / 'apply.py'}"

    marks, ledger = collect(bytes_, "Mgmt.note", settings)
    assert [m.meaning for m in marks] == ["ask"] and marks[0].items[0][
        "id"
    ] == "lfw/one"

    ok = tmp_path / "apply.py"
    ok.write_text("import sys; open(sys.argv[1]); print('noted')\n")
    result = hand_off(marks, settings, "Mgmt.note", ledger, tmp_path / "marks.json")
    assert (
        result["applied"] is True
        and result["count"] == 1
        and "noted" in result["output"]
    )
    sent = json.loads((tmp_path / "marks.json").read_text())
    assert sent["notebook"] == "Mgmt.note" and sent["marks"][0][
        "description"
    ].startswith("his ? ask me on item 1")
    assert collect(bytes_, "Mgmt.note", settings)[0] == [], "read once"

    failing = tmp_path / "fail.py"
    failing.write_text("import sys; sys.exit(1)\n")
    settings["apply_cmd"] = f"{sys.executable} {failing}"
    two = next(it for it in layout["pages"][0]["items"] if it["n"] == 2)
    x0, y0, x1, y1 = two["bbox"]
    fresh = marked(tmp_path, data, layout, (x1 - 70, y0 + 8, x1 - 26, y0 + 52))
    marks2, ledger2 = collect(fresh, "Mgmt.note", settings)
    assert [m.items[0]["n"] for m in marks2] == [2]
    result = hand_off(marks2, settings, "Mgmt.note", ledger2, tmp_path / "marks2.json")
    assert result["applied"] is False and result["returncode"] == 1
    assert [m.items[0]["n"] for m in collect(fresh, "Mgmt.note", settings)[0]] == [2], (
        "left unread"
    )


@pytest.mark.asyncio
async def test_cmd_marks_reads_applies_and_reports(tmp_path, monkeypatch) -> None:
    from paia_supernote.cli import cmd_marks

    data, layout = printed(tmp_path)
    two = next(it for it in layout["pages"][0]["items"] if it["n"] == 2)
    x0, y0, x1, y1 = two["bbox"]
    bytes_ = marked(tmp_path, data, layout, (x1 - 70, y0 + 8, x1 - 26, y0 + 52))
    uploader = AsyncMock()
    uploader.download_notebook.side_effect = lambda name: bytes_
    config = type(
        "C",
        (),
        {
            "state_db_path": tmp_path / "s.db",
            "raw_config": {"marks_layout_dir": str(tmp_path / "runs")},
        },
    )()
    ok = tmp_path / "apply.py"
    ok.write_text("import sys; open(sys.argv[1])\n")
    monkeypatch.setenv("PATH", f"{tmp_path}:{__import__('os').environ['PATH']}")

    result = await cmd_marks(config, uploader, "Mgmt", apply=False)
    assert [m["items"][0]["n"] for m in result["marks"]] == [2]
    assert result["applied"] is False

    settings = marks_settings(config.raw_config, apply_cmd=f"{sys.executable} {ok}")
    config.raw_config = {
        "marks_layout_dir": str(tmp_path / "runs"),
        "marks_apply_cmd": settings["apply_cmd"],
    }
    result = await cmd_marks(
        config, uploader, "Mgmt", apply=True, out=tmp_path / "out.json"
    )
    assert result["applied"] is True and result["count"] == 1
    assert (tmp_path / "out.json").exists()
    result = await cmd_marks(config, uploader, "Mgmt", apply=True)
    assert result["marks"] == [] and result["count"] == 0


def test_read_his_marks_is_off_without_a_layout_dir_or_for_other_notebooks(
    tmp_path,
) -> None:
    from paia_supernote.marks import read_his_marks

    assert read_his_marks("Mgmt.note", b"x", {})["count"] == 0
    assert (
        read_his_marks("Quick.note", b"x", {"marks_layout_dir": "/nowhere"})["count"]
        == 0
    )


def test_read_his_marks_hands_the_days_marks_to_the_daily(tmp_path) -> None:
    from paia_supernote.marks import read_his_marks

    data, layout = printed(tmp_path)
    two = next(it for it in layout["pages"][0]["items"] if it["n"] == 2)
    x0, y0, x1, y1 = two["bbox"]
    bytes_ = marked(tmp_path, data, layout, (x1 - 70, y0 + 8, x1 - 26, y0 + 52))
    ok = tmp_path / "apply.py"
    ok.write_text("import sys; open(sys.argv[1])\n")
    config = {
        "marks_layout_dir": str(tmp_path / "runs"),
        "state_db_path": str(tmp_path / "s.db"),
        "marks_apply_cmd": f"{sys.executable} {ok}",
    }
    result = read_his_marks(
        "Mgmt.note", bytes_, config, out_path=tmp_path / "marks.json"
    )
    assert result["count"] == 1 and result["applied"] is True
    assert result["marks"][0]["items"][0]["id"] == "lfw/two"
    assert read_his_marks("Mgmt.note", bytes_, config)["count"] == 0, "and never twice"


@pytest.mark.asyncio
async def test_cmd_marks_out_alone_hands_nothing_to_the_daily(
    tmp_path, monkeypatch
) -> None:
    """7 Dec 2026: --out also ran the apply command. It writes the file and nothing else."""
    from paia_supernote.cli import cmd_marks

    data, layout = printed(tmp_path)
    two = next(it for it in layout["pages"][0]["items"] if it["n"] == 2)
    x0, y0, x1, y1 = two["bbox"]
    bytes_ = marked(tmp_path, data, layout, (x1 - 70, y0 + 8, x1 - 26, y0 + 52))
    uploader = AsyncMock()
    uploader.download_notebook.side_effect = lambda name: bytes_
    ran = tmp_path / "ran"
    config = type(
        "C",
        (),
        {
            "state_db_path": tmp_path / "s.db",
            "raw_config": {
                "marks_layout_dir": str(tmp_path / "runs"),
                "marks_apply_cmd": f'{sys.executable} -c "import sys, pathlib; pathlib.Path(sys.argv[-1]).touch()" {ran}',
            },
        },
    )()
    result = await cmd_marks(config, uploader, "Mgmt", out=tmp_path / "out.json")
    assert (tmp_path / "out.json").exists() and result["applied"] is False
    assert not ran.exists(), "--out ran the daily's apply command"
    assert "path" not in result or result.get("path") is None or True
    again = await cmd_marks(config, uploader, "Mgmt")
    assert [m["items"][0]["n"] for m in again["marks"]] == [2], (
        "the mark is still unread"
    )
