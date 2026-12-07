"""His marks on our printed pages, read back.

The Monday page ends with ``MARKS: ★ do · ✗ kill · → next week · ? ask me``: his pen on
an item is his answer. On 7 Dec 2026 a box over items 5–7 reached the cloud file and
went nowhere. ``marks`` reads the strokes on a printed page (one with a ``user_pdf_``
background), takes each stroke's bounding box from the device's own stroke record and
the device's own recognition of it (MyScript iink: the shapes and words it saw), maps
both to the items the layout says sit there, and gives the legend marks their meanings.
Anything else is his mark on an item, kept with what the device recognised, and given
no meaning.

Each mark is read once: keyed on the page id and the stroke's geometry, because the
tablet re-encodes stroke bytes when it re-saves a page (page 7 of the same notebook,
the same morning: 1,124 stroke markers became 913 with nothing lost). A re-save is
the same mark.
"""

from __future__ import annotations

import io
import json
import struct
import tempfile
import zipfile
from pathlib import Path

import supernotelib

from paia_supernote.layout import build_layout, page_ids_of
from paia_supernote.marks import (
    MarksLedger,
    classify,
    parse_recognition,
    parse_strokes,
    read_marks,
    stroke_key,
)
from paia_supernote.notebook_serializer import (
    load_notebook_preserving,
    reconstruct_preserving,
)
from paia_supernote.notebook_writer import append_page_to_notebook
from paia_supernote.writer import SupernoteWriter
from tests.notebook_probe import FIXTURE

W, H = 1404, 1872
TEXT = (
    "MON 07 DEC\n"
    "\n"
    "1. first item, his to do\n"
    "2. second item, his to do\n"
    "3. third item, a call\n"
    "    rec: yes\n"
    "4. fourth item, his to do\n"
    "\n"
    "MARKS: ★ do · ✗ kill · → next week · ? ask me\n"
)
ITEMS = [
    {"n": 1, "id": "lfw/one", "kind": "work", "lines": [3]},
    {"n": 2, "id": "lfw/two", "kind": "work", "lines": [4]},
    {"n": 3, "id": "lfw/three", "kind": "call", "lines": [5, 6]},
    {"n": 4, "id": "lfw/four", "kind": "work", "lines": [7]},
]


# -- fixture strokes, in the device's record layout ---------------------------------


def make_stroke(bbox: tuple[int, int, int, int], start=(0, 0)) -> bytes:
    """A TOTALPATH record shaped like the device's own (read 7 Dec 2026)."""
    x0, y0, x1, y1 = bbox
    header = struct.pack("<9i", 10, 0, 438, 10, 0, 32, -1, 8, 0)
    name = b"others\x00".ljust(52, b"\x00")
    body = header + struct.pack("<3i", 0, 5000, 0) + name
    body += struct.pack("<6i", x0, y0, x1, y1, start[0], start[1]) + struct.pack(
        "<i", 2
    )
    body += b"\x00" * 8
    return struct.pack("<II", 1, len(body)) + body


def make_recognition(shapes=(), words=()) -> bytes:
    """A MyScript iink document as the device writes it: objects and a table."""
    # the device numbers objects per type: text/1, rectangle/1, text/2 ...
    counts: dict[str, int] = {}
    objects = {}
    for name in shapes:
        counts[name] = counts.get(name, 0) + 1
        objects[f"{name}/{counts[name]}"] = {"pg": {"refCount": 1}}
    rel = json.dumps({"pages": {"pg": {"version": 5}}, "objects": objects}).encode()
    strings = [b"x-textBlockType", b"analyzerStroke", b"textBlock"] + [
        w.encode() for w in words
    ]
    table = b"BDOM\x00\x02" + b"".join(struct.pack("<I", len(s)) + s for s in strings)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("rel.json", rel)
        z.writestr("index.bdom", b"BDOM\x00\x02")
        z.writestr("pages/pg/page.bdom", table)
    return out.getvalue()


def printed_page(tmp_path: Path):
    """A notebook whose last page is printed from TEXT with ITEMS."""
    w = SupernoteWriter()
    pages = w.layout_content("v2", TEXT)
    data = FIXTURE.read_bytes()
    for page in pages:
        data = append_page_to_notebook(data, w.render_page("v2", page["text"]))
    first = supernotelib.load(io.BytesIO(FIXTURE.read_bytes())).get_total_pages() + 1
    layout = build_layout(
        notebook="Mgmt.note",
        agent="v2",
        pages=pages,
        items=ITEMS,
        page_ids=page_ids_of(data)[first - 1 :],
        first_page=first,
        device_width=W,
    )
    return data, layout


def box_of(layout: dict, n: int) -> tuple[int, int, int, int]:
    return tuple(
        next(it for p in layout["pages"] for it in p["items"] if it["n"] == n)["bbox"]
    )


def rewrite(data: bytes, edit) -> bytes:
    """Round-trip through the preserving pair, as real files do: the stock
    supernotelib reconstruct does not write a page's recognition back."""
    src = Path(tempfile.mkdtemp()) / "in.note"
    src.write_bytes(data)
    nb = load_notebook_preserving(str(src))
    edit(nb, nb.get_page(nb.get_total_pages() - 1))
    return reconstruct_preserving(nb)


def with_marks(
    data: bytes, strokes, recognition: bytes | None, fivestar: str | None = None
) -> bytes:
    def edit(nb, page):
        page.set_totalpath(b"".join(strokes))
        page.set_recogn_file(recognition)
        page.metadata["RECOGNSTATUS"] = "2"
        page.metadata["RECOGNFILESTATUS"] = "1" if recognition else "0"
        if fivestar:
            page.metadata["FIVESTAR"] = fivestar

    return rewrite(data, edit)


# -- the stroke record ---------------------------------------------------------------


def test_parse_strokes_reads_the_bounding_box_of_each_record() -> None:
    tp = make_stroke((731, 895, 1004, 1228), start=(739, 899)) + make_stroke(
        (100, 200, 140, 260)
    )
    strokes = parse_strokes(tp, W, H)
    assert [s.bbox for s in strokes] == [(731, 895, 1004, 1228), (100, 200, 140, 260)]
    assert len({s.key for s in strokes}) == 2


def test_stroke_key_is_geometry_so_a_resave_is_the_same_mark() -> None:
    a = parse_strokes(make_stroke((731, 895, 1004, 1228)), W, H)[0]
    again = make_stroke((731, 895, 1004, 1228), start=(739, 899))
    b = parse_strokes(again, W, H)[0]
    assert a.raw != b.raw, "the tablet re-encodes: different bytes"
    assert stroke_key(a) == stroke_key(b)


# -- the device's recognition --------------------------------------------------------


def test_recognition_gives_the_shapes_and_the_words() -> None:
    shapes, words = parse_recognition(make_recognition(["rectangle"]))
    assert (shapes, words) == (["rectangle"], [])
    shapes, words = parse_recognition(make_recognition([], ["?"]))
    assert (shapes, words) == ([], ["?"])
    assert parse_recognition(None) == ([], [])


def test_legend_meanings_come_from_the_recognition() -> None:
    assert classify([], ["?"]) == "ask"
    assert classify([], ["x"]) == "kill"
    assert classify([], ["X", "✗"]) == "kill"
    assert classify([], ["->"]) == "next_week"
    assert classify(["arrow"], []) == "next_week"
    assert classify([], ["*"]) == "do"
    assert classify(["star"], []) == "do"
    assert classify(["rectangle"], []) is None, "a box has no legend meaning"
    assert classify([], ["call", "Justin"]) is None, "words are his mark, not an answer"
    assert classify([], []) is None


# -- a printed page carrying one of each legend mark plus a box ------------------


def test_a_page_with_every_legend_mark_and_a_box(tmp_path) -> None:
    data, layout = printed_page(tmp_path)
    one, two, three, four = (box_of(layout, n) for n in (1, 2, 3, 4))

    def glyph(n: int, dx: int = 0):
        x0, y0, x1, y1 = box_of(layout, n)
        return (x1 - 70 + dx, y0 + 8, x1 - 70 + dx + 44, y0 + 8 + 44)

    strokes = [
        make_stroke(glyph(1)),  # ? beside item 1
        make_stroke((two[0], two[1] + 2, two[2], two[3] - 2)),  # a box over item 2
        make_stroke(glyph(3)),  # x over item 3 (a call)
        make_stroke(
            (four[0] + 20, four[1] + 6, four[0] + 90, four[1] + 50)
        ),  # -> on item 4
        make_stroke(
            (one[0] + 20, one[3] - 8, one[2] - 20, one[3] - 3)
        ),  # an underline under item 1
    ]
    # the device recognises each stroke in turn; the file names one object per stroke
    recognition = make_recognition(
        ["text", "rectangle", "text", "text", "line"], ["?", "x", "->"]
    )
    gx, gy = glyph(2)[0], glyph(2)[1]  # the device's own five-star, as five points
    star = (
        ",".join(
            str(v)
            for v in (
                gx + 22,
                gy,
                gx + 40,
                gy + 40,
                gx + 4,
                gy + 15,
                gx + 40,
                gy + 15,
                gx + 4,
                gy + 40,
            )
        )
        + ","
    )
    starred = with_marks(data, strokes, recognition, fivestar=star)
    (tmp_path / "marked.note").write_bytes(starred)

    marks = read_marks(starred, [layout], "Mgmt.note")
    by_meaning = {}
    for m in marks:
        by_meaning.setdefault(m.meaning or f"mark:{m.shapes or m.text}", []).append(m)
    assert sorted(by_meaning) == [
        "ask",
        "do",
        "kill",
        "mark:['line']",
        "mark:['rectangle']",
        "next_week",
    ]
    assert {m.items[0]["n"] for m in by_meaning["ask"]} == {1}
    assert {m.items[0]["n"] for m in by_meaning["kill"]} == {3} and by_meaning["kill"][
        0
    ].items[0]["kind"] == "call"
    assert {m.items[0]["n"] for m in by_meaning["next_week"]} == {4}
    assert {m.items[0]["n"] for m in by_meaning["do"]} == {2}, (
        "the native star on item 2"
    )
    box = by_meaning["mark:['rectangle']"][0]
    assert [(i["n"], i["coverage"]) for i in box.items] == [(2, "inside")]
    underline = by_meaning["mark:['line']"][0]
    assert [(i["n"], i["coverage"]) for i in underline.items] == [(1, "marked")], (
        "a thin mark goes to the nearest line"
    )
    for m in marks:
        assert m.key.startswith(m.page_id + ":") and m.page_id
    assert len({m.key for m in marks}) == len(marks)


def test_a_box_over_three_items_is_inside_one_and_clips_the_others(tmp_path) -> None:
    data, layout = printed_page(tmp_path)
    two, four = box_of(layout, 2), box_of(layout, 4)
    strokes = [make_stroke((two[0] - 10, two[1] + 10, two[2] + 10, four[1] + 20))]
    marked = with_marks(data, strokes, make_recognition(["rectangle"]))
    (mark,) = read_marks(marked, [layout], "Mgmt.note")
    assert [(i["n"], i["coverage"]) for i in mark.items] == [
        (2, "clipped"),
        (3, "inside"),
        (4, "clipped"),
    ]


def test_a_stroke_over_nothing_is_his_mark_with_no_item(tmp_path) -> None:
    data, layout = printed_page(tmp_path)
    marked = with_marks(
        data, [make_stroke((80, 1700, 300, 1760))], make_recognition(["line"])
    )
    (mark,) = read_marks(marked, [layout], "Mgmt.note")
    assert mark.items == [] and mark.meaning is None and mark.shapes == ["line"]


# -- read once ------------------------------------------------------------------------


def test_marks_are_read_once_by_page_and_geometry(tmp_path) -> None:
    data, layout = printed_page(tmp_path)
    two = box_of(layout, 2)
    box = (two[0], two[1] + 2, two[2], two[3] - 2)  # inside item 2's band only
    marked = with_marks(data, [make_stroke(box)], make_recognition(["rectangle"]))
    (tmp_path / "marked.note").write_bytes(marked)
    ledger = MarksLedger(tmp_path / "state.db")
    first = read_marks(marked, [layout], "Mgmt.note", ledger)
    assert len(first) == 1 and first[0].items[0]["n"] == 2
    ledger.record(first[0])
    assert read_marks(marked, [layout], "Mgmt.note", ledger) == [], "never read twice"
    # the tablet re-saves the page: the stroke is re-encoded, its geometry the same
    resaved = with_marks(
        marked, [make_stroke(box, start=(9, 9))], make_recognition(["rectangle"])
    )
    assert read_marks(resaved, [layout], "Mgmt.note", ledger) == []


def test_pages_that_are_not_ours_are_left_alone(tmp_path) -> None:
    data, layout = printed_page(tmp_path)
    marked = rewrite(
        data,
        lambda nb, last: nb.get_page(0).set_totalpath(
            make_stroke((100, 100, 500, 500))
        ),
    )
    assert read_marks(marked, [layout], "Mgmt.note") == []


def test_a_box_spans_the_lines_it_contains_clips_the_rest_and_ignores_a_graze(
    tmp_path,
) -> None:
    """His box of 7 Dec 2026: it starts above item 5's ink, spans items 5 and 6 whole,
    cuts item 7 at its bottom edge and grazes item 4's last rows by 9 px."""
    data, layout = printed_page(tmp_path)
    bands = {it["n"]: it["bbox"] for it in layout["pages"][0]["items"]}
    assert bands[1][3] <= bands[2][1] < bands[3][1] < bands[4][1]
    # a box over the right half of the column: from 25 px above item 2 to inside item 3
    x_half = (bands[2][0] + bands[2][2]) // 2 + 300
    box = (x_half, bands[2][1], x_half + 273, bands[3][1] + 60)
    marked = with_marks(data, [make_stroke(box)], make_recognition(["rectangle"]))
    (mark,) = read_marks(marked, [layout], "Mgmt.note")
    assert [(i["n"], i["coverage"]) for i in mark.items] == [
        (2, "inside"),
        (3, "clipped"),
    ]
    # a graze: a box whose edge takes 5 px off item 1's band covers item 1 not at all
    graze = (bands[1][0], bands[1][3] - 5, bands[1][2], bands[2][3] + 5)
    marked = with_marks(data, [make_stroke(graze)], make_recognition(["rectangle"]))
    (mark,) = read_marks(marked, [layout], "Mgmt.note")
    assert [(i["n"], i["coverage"]) for i in mark.items] == [(2, "inside")]
