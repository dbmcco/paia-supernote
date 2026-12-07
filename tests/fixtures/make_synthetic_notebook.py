"""Build ``tests/fixtures/synthetic-notebook.note`` from a real notebook's structure.

ABOUTME: Run once: ``uv run python tests/fixtures/make_synthetic_notebook.py <real.note>``
ABOUTME: Keeps the file format's shape and replaces every content blob with marker
ABOUTME: bytes, so nothing of the source's handwriting, text or ids remains.

What stays: the header/footer layout, page metadata keys, the blank ``style_white``
background layer. What goes: layer bitmaps (become a blank RATTA_RLE page), the
cover thumbnail, titles, links, keywords, page and file ids (randomized). Stroke
paths, recognition file/text, external links and the id table become short
markers so a test can assert they survive a rewrite byte for byte.

The page packer here mirrors ``supernotelib.manipulator._pack_pages`` (0.7.1)
plus the four per-page sections supernotelib never writes back.
"""

from __future__ import annotations

import io
import sys
import uuid
from pathlib import Path

from PIL import Image

import supernotelib.manipulator as sn_manip
import supernotelib.parser as sn_parser
from supernotelib import utils as sn_utils
from supernotelib.manipulator import _construct_metadata_block
from supernotelib.parser import _get_content_at_address

from paia_supernote import ratta_rle

EXTRA_SECTIONS = ("RECOGNFILE", "RECOGNTEXT", "EXTERNALLINKINFO", "IDTABLE")


def _marker(label: str, page_number: int) -> bytes:
    return f"PAIA-SYNTHETIC-{label}-PAGE{page_number}-".encode() * 6


def _pack_pages_with_sections(builder, notebook) -> None:
    for i in range(notebook.get_total_pages()):
        page_number = i + 1
        original = notebook.get_page(i)
        page = sn_utils.WorkaroundPageWrapper.from_page(original)
        for layer in page.get_layers():
            name = layer.get_name()
            if name is None:
                continue
            if name == "BGLAYER":
                style = page.get_style()
                if style.startswith("user_"):
                    style += page.get_style_hash()
                layer.metadata["LAYERNAME"] = name
                layer.metadata["LAYERBITMAP"] = str(builder.get_block_address(f"STYLE_{style}"))
                builder.append(
                    f"PAGE{page_number}/{name}/metadata", _construct_metadata_block(layer.metadata)
                )
            else:
                content = layer.get_content()
                builder.append(f"PAGE{page_number}/{name}/LAYERBITMAP", content)
                layer.metadata["LAYERNAME"] = name
                layer.metadata["LAYERBITMAP"] = str(
                    builder.get_block_address(f"PAGE{page_number}/{name}/LAYERBITMAP")
                )
                builder.append(
                    f"PAGE{page_number}/{name}/metadata", _construct_metadata_block(layer.metadata)
                )
        totalpath = page.get_totalpath()
        if totalpath is not None:
            builder.append(f"PAGE{page_number}/TOTALPATH", totalpath)
        for label, blob in (
            ("RECOGNFILE", original.get_recogn_file()),
            ("RECOGNTEXT", original.get_recogn_text()),
            ("EXTERNALLINKINFO", getattr(original, "_paia_sections", {}).get("EXTERNALLINKINFO")),
            ("IDTABLE", getattr(original, "_paia_sections", {}).get("IDTABLE")),
        ):
            if blob:
                builder.append(f"PAGE{page_number}/{label}", blob)
        page_metadata = page.metadata
        page_metadata.pop("__layers__", None)
        for prop in ("MAINLAYER", "LAYER1", "LAYER2", "LAYER3", "BGLAYER"):
            page_metadata[prop] = builder.get_block_address(f"PAGE{page_number}/{prop}/metadata")
        page_metadata["TOTALPATH"] = builder.get_block_address(f"PAGE{page_number}/TOTALPATH")
        for label in EXTRA_SECTIONS:
            page_metadata[label] = builder.get_block_address(f"PAGE{page_number}/{label}")
        builder.append(f"PAGE{page_number}/metadata", _construct_metadata_block(page_metadata))


def build(source: Path, dest: Path) -> None:
    notebook = sn_parser.load_notebook(str(source))
    metadata = notebook.get_metadata()
    width, height = notebook.get_width(), notebook.get_height()

    # Pick the page with the most non-zero preserved sections, plus page 0.
    def score(page_index: int) -> int:
        m = notebook.get_page(page_index).metadata
        return sum(1 for k in ("TOTALPATH", *EXTRA_SECTIONS) if int(m.get(k, "0") or 0) > 0)

    richest = max(range(notebook.get_total_pages()), key=score)
    chosen = [0] if richest == 0 else [0, richest]

    blank_rle = ratta_rle.encode(Image.new("L", (width, height), 255))
    pages = []
    with open(source, "rb") as f:
        for new_number, page_index in enumerate(chosen, start=1):
            page = notebook.get_page(page_index)
            if page.is_layer_supported():
                for layer in page.get_layers():
                    if layer.get_name() != "BGLAYER":
                        layer.set_content(blank_rle if layer.get_name() == "MAINLAYER" else b"")
            else:
                page.set_content(blank_rle)
            page.set_totalpath(_marker("TOTALPATH", new_number))
            page.set_recogn_file(_marker("RECOGNFILE", new_number))
            page.set_recogn_text(_marker("RECOGNTEXT", new_number))
            sections = {}
            for key in ("EXTERNALLINKINFO", "IDTABLE"):
                address = int(page.metadata.get(key, "0") or 0)
                sections[key] = _get_content_at_address(f, address) if address else None
            # one page carries a link table, the other an id table
            page._paia_sections = {
                "EXTERNALLINKINFO": _marker("EXTERNALLINKINFO", new_number)
                if new_number == 1
                else None,
                "IDTABLE": _marker("IDTABLE", new_number) if new_number == 2 else None,
            }
            page.metadata["PAGEID"] = uuid.uuid4().hex.upper()
            pages.append(page)

    notebook.pages = pages
    metadata.pages = [p.metadata for p in pages]
    footer = metadata.footer
    for key in ("__titles__", "__links__", "__keywords__"):
        if key in footer:
            footer[key] = []
    # the Notebook keeps its own record lists built at load time
    notebook.keywords = []
    notebook.titles = []
    notebook.links = []
    notebook.get_cover().set_content(None)
    for key, value in list(metadata.header.items()):
        if not isinstance(value, str) or len(value) > 200:
            metadata.header[key] = "0"
    if "FILE_ID" in metadata.header:
        metadata.header["FILE_ID"] = uuid.uuid4().hex[:24]

    builder = sn_manip.NotebookBuilder()
    sn_manip._pack_type(builder, notebook)
    sn_manip._pack_signature(builder, notebook)
    sn_manip._pack_header(builder, notebook)
    sn_manip._pack_cover(builder, notebook)
    sn_manip._pack_keywords(builder, notebook)
    sn_manip._pack_titles(builder, notebook)
    sn_manip._pack_links(builder, notebook)
    sn_manip._pack_backgrounds(builder, notebook)
    _pack_pages_with_sections(builder, notebook)
    sn_manip._pack_footer(builder)
    sn_manip._pack_tail(builder)
    sn_manip._pack_footer_address(builder)
    data = builder.build()
    sn_parser.SupernoteXParser().parse_stream(io.BytesIO(data))  # must load

    dest.write_bytes(data)
    check = sn_parser.load_notebook(str(dest))
    print(f"wrote {dest} ({len(data):,d} bytes), pages={check.get_total_pages()}")
    for i in range(check.get_total_pages()):
        p = check.get_page(i)
        print(
            f"  page {i + 1}: totalpath={len(p.get_totalpath() or b'')} "
            f"recogn_file={len(p.get_recogn_file() or b'')} "
            f"recogn_text={len(p.get_recogn_text() or b'')} "
            f"EXTERNALLINKINFO={p.metadata.get('EXTERNALLINKINFO')} "
            f"IDTABLE={p.metadata.get('IDTABLE')} "
            f"RECOGNSTATUS={p.metadata.get('RECOGNSTATUS')}"
        )


if __name__ == "__main__":
    build(Path(sys.argv[1]), Path(__file__).with_name("synthetic-notebook.note"))
