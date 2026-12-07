"""Where each line sits on a printed page, known from print time.

His pen on a printed page is his answer, and reading it needs to know which item a
stroke covers. That is only exact from the renderer itself: ``layout_content`` returns,
with every page's text, the band each physical line occupies on that page, and
``cmd_append`` writes it beside the run with the page ids and the record ids the daily
passed in. Nothing is inferred from a picture afterwards.
"""

from __future__ import annotations

import io
import json
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
import supernotelib
from PIL import Image

from paia_supernote import ratta_rle
from paia_supernote.layout import build_layout, page_ids_of
from paia_supernote.writer import SupernoteWriter
from tests.notebook_probe import FIXTURE

W, H = 1404, 1872
SHAPE = Path(__file__).parent / "fixtures" / "monday-page-shape.txt"


def ink_rows(img: Image.Image) -> set[int]:
    data = img.load()
    return {
        y
        for y in range(img.height)
        if any(data[x, y] < 128 for x in range(0, img.width, 2))
    }


def test_each_lines_band_is_where_render_page_puts_its_ink() -> None:
    w = SupernoteWriter()
    text = SHAPE.read_text()
    pages = w.layout_content("v2", text)
    assert [p["text"] for p in pages] == w.paginate_content("v2", text)

    for page in pages:
        img = ratta_rle.decode(w.render_page("v2", page["text"]), W, H).convert("L")
        body = ink_rows(img.crop((0, w._body_start_y(), W, w._body_bottom_limit())))
        body = {y + w._body_start_y() for y in body}
        bands = set()
        for line in page["lines"]:
            assert line["bottom"] > line["top"]
            band = set(range(line["top"], line["bottom"]))
            if line["text"].strip():
                assert body & band, f"line {line['line']} has no ink in its band"
            bands |= band
        assert body <= bands, "no ink outside the line bands"
        text_lines = text.split("\n")
        for line in page["lines"]:
            assert line["text"] == text_lines[line["line"]]


def test_an_item_split_across_pages_gets_a_box_on_each() -> None:
    w = SupernoteWriter()
    long_item = "1. " + " ".join(f"word{i}" for i in range(900))
    pages = w.layout_content("v2", long_item + "\n2. tail\n")
    layout = build_layout(
        notebook="T.note",
        agent="v2",
        pages=pages,
        items=[{"n": 1, "id": "a/1", "kind": "work", "lines": [1]}],
        page_ids=[f"p{i}" for i in range(len(pages))],
        first_page=1,
        device_width=W,
    )
    boxes = [it for p in layout["pages"] for it in p["items"]]
    assert len(boxes) >= 3
    assert [b["page"] for b in boxes] == list(range(1, len(pages) + 1))
    assert all(b["bbox"][0] == w.MARGIN and b["bbox"][2] == W - w.MARGIN for b in boxes)
    first = pages[0]["lines"][0]
    assert boxes[0]["bbox"][1] == first["top"]


def test_item_boxes_carry_the_record_id_and_kind() -> None:
    w = SupernoteWriter()
    text = "1. first\n2. second\n    rec: yes\n3. third\n"
    pages = w.layout_content("v2", text)
    items = [
        {"n": 1, "id": "lfw/one", "kind": "work", "lines": [1]},
        {"n": 2, "id": "lfw/two", "kind": "call", "lines": [2, 3]},
        {"n": 3, "id": "lfw/three", "kind": "work", "lines": [4]},
    ]
    layout = build_layout(
        notebook="T.note",
        agent="v2",
        pages=pages,
        items=items,
        page_ids=["p1"],
        first_page=8,
        device_width=W,
    )
    boxes = layout["pages"][0]["items"]
    assert layout["pages"][0]["page"] == 8 and layout["pages"][0]["page_id"] == "p1"
    assert [(b["id"], b["kind"]) for b in boxes] == [
        ("lfw/one", "work"),
        ("lfw/two", "call"),
        ("lfw/three", "work"),
    ]
    assert (
        boxes[1]["bbox"][3] > boxes[0]["bbox"][3]
        and boxes[1]["bbox"][1] > boxes[0]["bbox"][1]
    )
    assert boxes[1]["lines"] == [2, 3]


@pytest.mark.asyncio
async def test_cmd_append_writes_the_layout_with_page_ids(
    tmp_path, monkeypatch
) -> None:
    from paia_supernote.cli import cmd_append

    text = (
        "1. first item\n2. second item\n"
        + "3. "
        + " ".join(f"w{i}" for i in range(500))
        + "\n"
    )
    items = [
        {"n": 1, "id": "lfw/one", "kind": "work", "lines": [1]},
        {"n": 2, "id": "lfw/two", "kind": "call", "lines": [2]},
        {"n": 3, "id": "lfw/three", "kind": "work", "lines": [3]},
    ]
    uploader = AsyncMock()
    holder = {"bytes": FIXTURE.read_bytes()}
    uploader.download_notebook.side_effect = lambda name: holder["bytes"]

    async def fake_upload(path: str, name: str) -> bool:
        holder["bytes"] = Path(path).read_bytes()
        return True

    uploader.upload_notebook.side_effect = fake_upload
    monkeypatch.setattr("paia_supernote.cli.verify_notebook_bytes", lambda name, raw: 5)
    out = tmp_path / "layout.json"
    config = type("C", (), {"backups_root": tmp_path})()

    result = await cmd_append(
        config, uploader, "Mgmt", text, agent="v2", items=items, layout_out=out
    )
    assert result["pages_appended"] >= 2
    layout = json.loads(out.read_text())
    assert layout["notebook"] == "Mgmt.note"
    assert [p["page"] for p in layout["pages"]] == list(
        range(3, 3 + result["pages_appended"])
    ), "pages are numbered from 1 in the notebook, after the fixture's two"
    ids = page_ids_of(holder["bytes"])[-result["pages_appended"] :]
    assert [p["page_id"] for p in layout["pages"]] == ids
    every = [it for p in layout["pages"] for it in p["items"]]
    assert {it["id"] for it in every} == {"lfw/one", "lfw/three", "lfw/two"}
    split = [it for it in every if it["id"] == "lfw/three"]
    assert [it["page"] for it in split] == [4, 5], (
        "the long item has a box on each page"
    )
    assert all(len(it["bbox"]) == 4 and it["bbox"][3] <= H for it in every)


def test_page_ids_of_reads_every_pages_id() -> None:
    ids = page_ids_of(FIXTURE.read_bytes())
    nb = supernotelib.load(io.BytesIO(FIXTURE.read_bytes()))
    assert ids == [nb.get_page(i).get_pageid() for i in range(nb.get_total_pages())]
