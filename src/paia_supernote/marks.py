"""His marks on our printed pages, read back.

The Monday page ends with ``MARKS: ★ do · ✗ kill · → next week · ? ask me``: his pen on
an item is his answer. On 7 Dec 2026 a box over items 5–7 reached the cloud file and
went nowhere. This module reads the strokes on a printed page (one with a ``user_pdf_``
background), takes each stroke's bounding box from the device's own stroke record and
the device's own recognition of it (a MyScript iink document: the shapes and words
it saw), maps both to the items the layout says sit there, and gives the legend marks
their meanings. Anything else is his mark on an item, kept with what the device
recognised, and given no meaning.

Two things were read off real files on 7 Dec 2026 and are named here so they can be
corrected against the next sample. The stroke record:
``[u32 type=1][u32 length][body]``, the body carrying the pen name at byte 48 (a
52-byte field) and the bounding box as four i32 at byte 100. The recognition:
``rel.json`` names the recognised objects in order
(``rectangle/1``, ``text/1`` ...), ``pages/*/page.bdom`` opens with a string table whose
first entries are the format's own names (IINK_VOCAB); what follows and is not one of
them is a recognised word. Objects are paired with strokes in file order when their
counts agree, and with the only stroke when there is one.

Each mark is read once, keyed on the page id and the stroke's geometry rounded to 4 px:
the tablet re-encodes stroke bytes when it re-saves a page (page 7 of the same notebook,
the same morning: 1,124 stroke markers became 913 with nothing lost), so bytes are not
an identity; a re-save is the same mark.
"""

from __future__ import annotations

import hashlib
import io
import json
import shlex
import sqlite3
import struct
import subprocess
import tempfile
import zipfile
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import supernotelib

from paia_supernote.layout import find_page, load_layouts

DEFAULT_APPLY_CMD = "reg marks-apply"

MEANINGS = {
    "do": "★ do",
    "kill": "✗ kill",
    "next_week": "→ next week",
    "ask": "? ask me",
}
GLYPH_TEXT = {
    "ask": {"?", "？"},
    "kill": {"x", "X", "×", "✗"},
    "next_week": {"->", "→", "=>", "- >", "-->"},
    "do": {"*", "★", "star"},
}
GLYPH_SHAPES = {
    "next_week": {"arrow"},
    "do": {"star", "pentagram"},
    "kill": {"cross"},
}
SMALL_GLYPH_LINES = 1.6  # a mark up to this many line heights is a glyph beside a line
KEY_GRID = 4

IINK_VOCAB = frozenset(
    {
        "x-textBlockType",
        "borderLeft",
        "analyzerStroke",
        "align",
        "type",
        "url",
        "p2",
        "textItem",
        "analyzerCellList",
        "textBlock",
        "ry",
        "mathField",
        "firstDecoration",
        "shapeSegment",
        "mathBorderNode",
        "name",
        "textNonText",
        "rowCount",
        "group",
        "textResult",
        "lastCharacter",
        "guides",
        "symbolSegment",
        "pens",
        "x-previousExtent_2",
        "count",
        "borderBottom",
        "start",
        "sweepAngle",
        "analyzerTable",
        "y",
        "columnStart",
        "height",
        "decoratedEllipticArc",
        "analyzerGroup",
        "analyzerTextLine",
        "p2Decoration",
        "wordSegmentList",
        "ymin",
        "colspan",
        "wordSegment",
        "line",
        "columnCount",
        "mathResult",
        "analyzerUnderline",
        "p1Decoration",
        "musicResult",
        "mimeType",
        "analyzerTextLineReference",
        "analyzerTextLineList",
        "analyzerStrokeList",
        "x-reflow_and_typeset",
        "bundle",
        "rowspan",
        "rs",
        "shapeRejected",
        "activeArea",
        "mathTableNode",
        "mathNonTerminalNode",
        "startAngle",
        "object",
        "background-color",
        "width",
        "textLines",
        "horizontalLineSet",
        "x-nextId",
        "x-fullWidth",
        "nonTextStrokes",
        "analyzerClusterResult",
        "analyzerShape",
        "analyzerUnderlineList",
        "text",
        "symbolSegmentList",
        "mathCellNode",
        "mathTerminalNode",
        "image",
        "phi",
        "charSegmentList",
        "charCandidate",
        "x2",
        "row",
        "range",
        "textCandidate",
        "x-textExtendedConfiguration",
        "ymax",
        "style",
        "version",
        "lastDecoration",
        "layers",
        "ignoreZOrder",
        "x-previousExtent_1",
        "symbolCandidate",
        "firstCharacter",
        "content",
        "shapeScratchOut",
        "analyzer2Result",
        "first",
        "textField",
        "borderRight",
        "analyzerCellReference",
        "guide",
        "x-textBundle",
        "textStrokes",
        "flags",
        "conf",
        "p1",
        "tag",
        "y1",
        "x-type",
        "label",
        "analyzerLine",
        "x1",
        "shapeResult",
        "nrs",
        "pen",
        "dy",
        "y0",
        "x-id",
        "word",
        "musicField",
        "spaceItem",
        "stop",
        "ellipticArc",
        "rowStop",
        "x-vertical",
        "analyzerGroupList",
        "x-previousExtent_0",
        "tableRef",
        "structure",
        "decoratedLine",
        "selected",
        "wordCandidate",
        "x-ActiveBlock_subType",
        "confidence",
        "layer",
        "cellIndex",
        "drawingField",
        "rowStart",
        "char",
        "http://www.myscript.com/ns/myscript/page",
        "strokes",
        "xmax",
        "cost",
        "shapeField",
        "page",
        "mathRuleNode",
        "erasedRange",
        "freeze",
        "y2",
        "layout",
        "input",
        "textBlocks",
        "columnStop",
        "id",
        "verticalLineSet",
        "analyzerCell",
        "analyzerLineList",
        "cx",
        "transform",
        "x0",
        "listItem",
        "analyzerField",
        "ref",
        "x",
        "analyzerTableList",
        "dx",
        "textStructure",
        "x-previousExtent_count",
        "orientation",
        "column",
        "x-Color",
        "xmin",
        "x-ActiveBlock_padding",
        "x-previousExtent_3",
        "shapeErased",
        "borderTop",
        "position",
        "rx",
        "charSegment",
        "x-textConfigurationName",
        "shapeRecognized",
        "cy",
        "analyzerShapeList",
        "analyzerResult",
    }
)


@dataclass
class Stroke:
    bbox: tuple[int, int, int, int] | None
    raw: bytes

    @property
    def key(self) -> str:
        return stroke_key(self)


def stroke_key(stroke: Stroke) -> str:
    """Geometry, rounded: the same box on the same page is the same mark, any bytes."""
    if stroke.bbox is None:
        return "unreadable:" + hashlib.sha256(stroke.raw).hexdigest()[:16]
    return "%d,%d,%d,%d" % tuple(v // KEY_GRID for v in stroke.bbox)


@dataclass
class Mark:
    key: str
    page: int
    page_id: str
    bbox: list[int] | None
    shapes: list[str] = field(default_factory=list)
    text: list[str] = field(default_factory=list)
    page_shapes: list[str] = field(default_factory=list)
    page_text: list[str] = field(default_factory=list)
    meaning: str | None = None
    kind: str = "stroke"  # or "star": the device's own five-star on the page
    items: list[dict] = field(default_factory=list)
    layout_missing: bool = False

    def describe(self) -> str:
        """One plain sentence for the record."""
        seen = ", ".join(self.shapes + self.text)
        where = _where(self.items)
        if self.kind == "star":
            head = "his star"
        elif self.meaning:
            head = f"his {MEANINGS[self.meaning].strip()}"
        elif self.shapes:
            head = "his " + " ".join(self.shapes)
        elif self.text:
            head = "his word " + " ".join(self.text)
        else:
            head = "his mark"
        tail = f" (the device saw {seen})" if seen else ""
        if not where:
            return f"{head} on page {self.page}{tail}"
        return f"{head} on {where}{tail}"


def _where(items: list[dict]) -> str:
    parts = []
    for it in items:
        n = it["n"]
        parts.append(
            f"item {n}"
            if it["coverage"] in ("inside", "marked")
            else f"item {n} as clipped"
        )
    return " and ".join(parts)


# -- the stroke record --------------------------------------------------------------


def parse_strokes(totalpath: bytes | None, width: int, height: int) -> list[Stroke]:
    """Every stroke record, with its bounding box when the record carries a sane one."""
    out: list[Stroke] = []
    if not totalpath:
        return out
    pos = 0
    while pos + 8 <= len(totalpath):
        rtype, length = struct.unpack_from("<II", totalpath, pos)
        if rtype != 1 or length == 0 or pos + 8 + length > len(totalpath):
            break  # not a record we know: stop rather than guess
        raw = totalpath[pos : pos + 8 + length]
        out.append(Stroke(_bbox(raw[8:], width, height), raw))
        pos += 8 + length
    return out


def _bbox(body: bytes, width: int, height: int) -> tuple[int, int, int, int] | None:
    def sane(box) -> bool:
        x0, y0, x1, y1 = box
        return (
            0 <= x0 < x1 <= width
            and 0 <= y0 < y1 <= height
            and x1 - x0 >= 4
            and y1 - y0 >= 4
        )

    if len(body) >= 116:
        box = struct.unpack_from("<4i", body, 100)
        if sane(box):
            return box
    for off in range(48, len(body) - 15, 4):
        box = struct.unpack_from("<4i", body, off)
        if sane(box):
            return box
    return None


# -- the device's recognition ------------------------------------------------------


def parse_recognition(recognfile: bytes | None) -> tuple[list[str], list[str]]:
    """(shapes, words) the device recognised on the page, in file order."""
    order, words = parse_recognition_order(recognfile)
    return [k.split("/")[0] for k in order if not k.startswith("text")], words


def parse_recognition_order(recognfile: bytes | None) -> tuple[list[str], list[str]]:
    """(object names in file order, recognised words): ``text/2`` is the second word."""
    if not recognfile or not recognfile.startswith(b"PK"):
        return [], []
    order: list[str] = []
    words: list[str] = []
    try:
        z = zipfile.ZipFile(io.BytesIO(recognfile))
        names = z.namelist()
        if "rel.json" in names:
            order = list(json.loads(z.read("rel.json")).get("objects", {}))
        for name in names:
            if name.endswith("page.bdom"):
                words.extend(_words_from_bdom(z.read(name)))
    except (zipfile.BadZipFile, ValueError, KeyError):
        return [], []
    return order, words


def _words_from_bdom(data: bytes) -> list[str]:
    """Recognised words: the strings after the format's own names.

    The format's attribute and type names fill the start of the table as one
    block (``x`` and ``word`` among them, so a name alone cannot tell his ✗ from a
    coordinate attribute); what the device recognised starts at the first string
    that is not one of them.
    """
    if not data.startswith(b"BDOM"):
        return []
    pos, strings = 6, []
    while pos + 4 <= len(data):
        (n,) = struct.unpack_from("<I", data, pos)
        if n == 0 or n > 128 or pos + 4 + n > len(data):
            break
        raw = data[pos + 4 : pos + 4 + n]
        if any(b < 0x20 or b > 0x7E for b in raw):
            break
        strings.append(raw.decode("ascii"))
        pos += 4 + n
    first = next(
        (
            i
            for i, s in enumerate(strings)
            if s not in IINK_VOCAB and not s.startswith("http")
        ),
        len(strings),
    )
    return [s for s in strings[first:] if not s.startswith("http")]


def classify(shapes: list[str], text: list[str]) -> str | None:
    """The legend meaning the device's recognition states, else None."""
    for meaning, glyphs in GLYPH_TEXT.items():
        if any(t.strip() in glyphs for t in text):
            return meaning
    for meaning, names in GLYPH_SHAPES.items():
        if any(s in names for s in shapes):
            return meaning
    return None


def _pair(
    strokes: list[Stroke], order: list[str], shapes: list[str], words: list[str]
) -> list[tuple[list[str], list[str]]]:
    """Which shapes and words are each stroke's, from the file's own order of objects.

    With one stroke every object is its. With as many objects as strokes, the i-th
    object is the i-th stroke's: ``text/2`` is the second recognised word. Otherwise
    nothing can be attributed and the page's recognition stays on the page.
    """
    if len(strokes) == 1:
        return [(shapes, words)]
    if len(order) == len(strokes):
        out: list[tuple[list[str], list[str]]] = []
        for name in order:
            if name.startswith("text/"):
                try:
                    index = int(name.split("/")[1]) - 1
                except (IndexError, ValueError):
                    index = -1
                out.append(([], [words[index]] if 0 <= index < len(words) else []))
            else:
                out.append(([name.split("/")[0]], []))
        return out
    return [([], []) for _ in strokes]


# -- strokes to items ----------------------------------------------------------------


def _line_height(layout_page: dict) -> int:
    heights = [
        line["bbox"][3] - line["bbox"][1]
        for line in layout_page["lines"]
        if line["bbox"][3] - line["bbox"][1] < 100
    ]
    return sorted(heights)[len(heights) // 2] if heights else 68


def _items_for(bbox, layout_page: dict) -> list[dict]:
    """The items a stroke covers.

    A glyph (up to 1.6 line heights) marks the line its centre sits in. A thin, wide
    stroke (an underline) marks the line nearest to it. Anything else is a box: it
    covers, as "inside", every item whose band lies within its vertical span (where
    it starts and ends is what he drew; a narrow box that cuts the text sideways still
    boxes those lines), and, as "clipped", every item it overlaps by a quarter of the
    item's height or more. A graze of a few rows is nothing.
    """
    if bbox is None:
        return []
    x0, y0, x1, y1 = bbox
    lh = _line_height(layout_page)
    hits: list[tuple[int, str]] = []
    distances: list[tuple[float, int]] = []
    small = (x1 - x0) <= SMALL_GLYPH_LINES * lh and (y1 - y0) <= SMALL_GLYPH_LINES * lh
    thin = (y1 - y0) <= 0.35 * lh and (x1 - x0) > 0.35 * lh
    for item in layout_page.get("items", []):
        ix0, iy0, ix1, iy1 = item["bbox"]
        if not (x0 < ix1 and ix0 < x1):
            continue
        cy = (y0 + y1) / 2
        if small:
            if iy0 <= cy < iy1 and x0 >= ix0 - 2 * lh:
                hits.append((item["n"], "marked"))
            continue
        if thin:
            distance = 0 if iy0 <= cy < iy1 else min(abs(cy - iy0), abs(cy - iy1))
            if distance <= lh:
                hits.append((item["n"], "marked"))
                distances.append((distance, item["n"]))
            continue
        overlap = min(y1, iy1) - max(y0, iy0)
        if overlap <= 0:
            continue
        if y0 <= iy0 + 8 and y1 >= iy1 - 8:
            hits.append((item["n"], "inside"))
        elif overlap >= 0.25 * (iy1 - iy0):
            hits.append((item["n"], "clipped"))
    if (
        thin and hits
    ):  # the nearest line; an underline under a line sits in the gap below it
        hits = [(min(distances)[1], "marked")]
    by_n = {item["n"]: item for item in layout_page.get("items", [])}
    return [
        {
            "n": n,
            "id": by_n[n]["id"],
            "kind": by_n[n].get("kind", "work"),
            "text": by_n[n].get("text", ""),
            "coverage": c,
        }
        for n, c in sorted(hits)
    ]


def _star_bbox(fivestar, width: int, height: int) -> tuple[int, int, int, int] | None:
    if not fivestar:
        return None
    try:
        nums = [int(v) for v in str(fivestar).split(",") if v.strip()]
    except ValueError:
        return None
    if len(nums) < 6:
        return None
    xs, ys = nums[0::2], nums[1::2]
    box = (min(xs), min(ys), max(xs), max(ys))
    if box[0] < box[2] <= width and box[1] < box[3] <= height:
        return box
    return None


# -- a notebook ----------------------------------------------------------------------


def read_marks(
    notebook_bytes: bytes,
    layouts: list[dict],
    notebook: str,
    ledger: "MarksLedger | None" = None,
) -> list[Mark]:
    """New marks on our printed pages of this notebook, mapped through the layouts."""
    nb = supernotelib.load(io.BytesIO(notebook_bytes))
    out: list[Mark] = []
    for index in range(nb.get_total_pages()):
        page = nb.get_page(index)
        if not str(page.get_style() or "").startswith("user_pdf_"):
            continue  # not ours: his handwriting pages are not read
        totalpath = bytes(page.get_totalpath() or b"")
        star = _star_bbox(
            page.metadata.get("FIVESTAR"), nb.get_width(), nb.get_height()
        )
        if not totalpath and star is None:
            continue
        page_id = str(page.get_pageid())
        layout_page = find_page(layouts, notebook, page_id)
        shapes, words = parse_recognition(bytes(page.get_recogn_file() or b""))
        order, _ = parse_recognition_order(bytes(page.get_recogn_file() or b""))
        strokes = parse_strokes(totalpath, nb.get_width(), nb.get_height())
        for stroke, (own_shapes, own_words) in zip(
            strokes, _pair(strokes, order, shapes, words)
        ):
            key = f"{page_id}:{stroke.key}"
            if ledger is not None and ledger.seen(key):
                continue
            out.append(
                Mark(
                    key=key,
                    page=index + 1,
                    page_id=page_id,
                    bbox=list(stroke.bbox) if stroke.bbox else None,
                    shapes=own_shapes,
                    text=own_words,
                    page_shapes=shapes,
                    page_text=words,
                    meaning=classify(own_shapes, own_words),
                    items=_items_for(stroke.bbox, layout_page) if layout_page else [],
                    layout_missing=layout_page is None,
                )
            )
        if star is not None:
            key = f"{page_id}:star:{stroke_key(Stroke(star, b''))}"
            if ledger is None or not ledger.seen(key):
                out.append(
                    Mark(
                        key=key,
                        page=index + 1,
                        page_id=page_id,
                        bbox=list(star),
                        shapes=["star"],
                        page_shapes=shapes,
                        page_text=words,
                        meaning="do",
                        kind="star",
                        items=_items_for(star, layout_page) if layout_page else [],
                        layout_missing=layout_page is None,
                    )
                )
    return out


def marks_to_json(marks: list[Mark]) -> list[dict]:
    rows = []
    for m in marks:
        row = asdict(m)
        row["description"] = m.describe()
        rows.append(row)
    return rows


# -- read once --------------------------------------------------------------------


class MarksLedger:
    """Which marks have reached the record. SQLite, one row per key."""

    def __init__(self, path) -> None:
        self.conn = sqlite3.connect(str(path))
        self.conn.execute(
            "create table if not exists marks_seen (key text primary key, "
            "notebook text, "
            "page_id text, description text, read_at text)"
        )
        self.conn.commit()

    def seen(self, key: str) -> bool:
        row = self.conn.execute(
            "select 1 from marks_seen where key=?", (key,)
        ).fetchone()
        return row is not None

    def record(self, mark: Mark, notebook: str = "") -> None:
        self.conn.execute(
            "insert or ignore into marks_seen values (?, ?, ?, ?, ?)",
            (
                mark.key,
                notebook,
                mark.page_id,
                mark.describe(),
                datetime.now(timezone.utc).isoformat(),
            ),
        )
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()


# -- from a changed notebook to the record --------------------------------------------


def marks_settings(config: Mapping, *, layout_dir=None, apply_cmd=None) -> dict:
    """``[marks]`` of the config: layout_dir (off until set), apply_cmd, notebooks."""
    return {
        "layout_dir": layout_dir or config.get("marks_layout_dir"),
        "apply_cmd": apply_cmd
        if apply_cmd is not None
        else config.get("marks_apply_cmd", DEFAULT_APPLY_CMD),
        "notebooks": list(config.get("marks_notebooks", ["Mgmt.note"])),
        "ledger_db_path": config.get("marks_ledger_db_path")
        or config.get("state_db_path"),
    }


def collect(
    notebook_bytes: bytes, notebook: str, settings: dict
) -> tuple[list[Mark], MarksLedger]:
    """The new marks on our printed pages of this notebook, once each."""
    target = notebook if notebook.endswith(".note") else f"{notebook}.note"
    layouts = load_layouts(Path(settings["layout_dir"]))
    ledger = MarksLedger(settings["ledger_db_path"] or ":memory:")
    return read_marks(notebook_bytes, layouts, target, ledger), ledger


def read_his_marks(
    notebook_name: str, note_bytes: bytes, config: Mapping, *, out_path=None
) -> dict:
    """What the organizer does when a notebook changes: read the new marks on our
    printed pages and hand them to the daily. Off (``{"count": 0}``) without a
    layout dir or for a notebook not listed."""
    settings = marks_settings(config)
    target = (
        notebook_name if notebook_name.endswith(".note") else f"{notebook_name}.note"
    )
    if not settings["layout_dir"] or target not in settings["notebooks"]:
        return {"count": 0, "notebook": target}
    marks, ledger = collect(note_bytes, target, settings)
    try:
        if not marks:
            return {"count": 0, "notebook": target}
        result = hand_off(marks, settings, target, ledger, out_path)
        result["marks"] = marks_to_json(marks)
        return result
    finally:
        ledger.close()


def hand_off(
    marks: list[Mark], settings: dict, notebook: str, ledger: MarksLedger, out_path=None
) -> dict:
    """Write the marks to a file, give it to the daily's apply command, and only then
    count each mark as read. A failed hand-off leaves them unread: next time again."""
    rows = marks_to_json(marks)
    out = (
        Path(out_path) if out_path else Path(tempfile.mkstemp(suffix=".marks.json")[1])
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps({"notebook": notebook, "marks": rows}, indent=1, ensure_ascii=False)
        + "\n"
    )
    if not marks:
        return {"path": str(out), "applied": False, "count": 0, "returncode": 0}
    argv = shlex.split(settings["apply_cmd"] or "") + [str(out)]
    proc = subprocess.run(argv, capture_output=True, text=True)
    if proc.returncode == 0:
        for mark in marks:
            ledger.record(mark, notebook)
    return {
        "path": str(out),
        "applied": proc.returncode == 0,
        "count": len(marks),
        "returncode": proc.returncode,
        "output": (proc.stdout + proc.stderr).strip()[-2000:],
    }
