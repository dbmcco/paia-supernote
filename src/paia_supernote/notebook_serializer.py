"""Load and reconstruct .note files without dropping what the device shows.

ABOUTME: supernotelib's ``reconstruct()`` writes back layer bitmaps, TOTALPATH
ABOUTME: and the notebook records, but never the per-page RECOGNFILE, RECOGNTEXT,
ABOUTME: EXTERNALLINKINFO and IDTABLE blocks: it leaves their old file offsets in
ABOUTME: the page metadata. Callers zeroed them to avoid dangling pointers
ABOUTME: (the device closes such a file), which quietly dropped handwriting
ABOUTME: recognition, links and the element table on every rewrite.

Here those blocks are read at load time and kept on the page object, so a
deepcopy carries them across page moves, and written back at fresh offsets.
"""

from __future__ import annotations

import io
from typing import Any

import supernotelib.manipulator as sn_manip
import supernotelib.parser as sn_parser
from supernotelib import utils as sn_utils
from supernotelib.manipulator import _construct_metadata_block
from supernotelib.parser import _get_content_at_address

#: Per-page blocks the device reads that ``sn_manip.reconstruct`` never writes.
PRESERVED_PAGE_SECTIONS = ("RECOGNFILE", "RECOGNTEXT", "EXTERNALLINKINFO", "IDTABLE")
#: Of those, the ones supernotelib has no slot for on the page object.
_RAW_SECTIONS = ("EXTERNALLINKINFO", "IDTABLE")
#: Attribute set on every page at load time: ``{section: bytes | None}``.
SECTIONS_ATTR = "_paia_sections"


def load_notebook_preserving(path: str) -> Any:
    """``sn_parser.load_notebook`` plus the sections it never reads, per page."""
    notebook = sn_parser.load_notebook(path)
    with open(path, "rb") as handle:
        for index in range(notebook.get_total_pages()):
            page = notebook.get_page(index)
            sections: dict[str, bytes | None] = {}
            for key in _RAW_SECTIONS:
                address = int(page.metadata.get(key, "0") or 0)
                sections[key] = (
                    _get_content_at_address(handle, address) if address else None
                )
            setattr(page, SECTIONS_ATTR, sections)
    return notebook


def clear_page_sections(page: Any) -> None:
    """Strip every preserved section from a page that must start with none."""
    page.set_recogn_file(None)
    page.set_recogn_text(None)
    page.set_totalpath(None)
    setattr(page, SECTIONS_ATTR, {key: None for key in _RAW_SECTIONS})


def reconstruct_preserving(notebook: Any) -> bytes:
    """``sn_manip.reconstruct``, with every page's sections at fresh offsets."""
    expected = sn_parser.SupernoteXParser.SN_SIGNATURES[-1]
    metadata = notebook.get_metadata()
    if metadata.signature != expected:
        raise ValueError(
            f"Only latest file format version is supported "
            f"({metadata.signature} != {expected})"
        )

    builder = sn_manip.NotebookBuilder()
    sn_manip._pack_type(builder, notebook)
    sn_manip._pack_signature(builder, notebook)
    sn_manip._pack_header(builder, notebook)
    sn_manip._pack_cover(builder, notebook)
    sn_manip._pack_keywords(builder, notebook)
    sn_manip._pack_titles(builder, notebook)
    sn_manip._pack_links(builder, notebook)
    sn_manip._pack_backgrounds(builder, notebook)
    _pack_pages_preserving(builder, notebook)
    sn_manip._pack_footer(builder)
    sn_manip._pack_tail(builder)
    sn_manip._pack_footer_address(builder)
    data = builder.build()
    try:
        sn_parser.SupernoteXParser().parse_stream(io.BytesIO(data))
    except Exception as exc:  # noqa: BLE001 - same check as sn_manip.reconstruct
        raise ValueError(f"generated file fails validation: {exc}") from exc
    return data


def _pack_pages_preserving(builder: sn_manip.NotebookBuilder, notebook: Any) -> None:
    """Mirrors ``supernotelib.manipulator._pack_pages`` (0.7.1) and adds the
    sections it leaves out, each written as its own block and pointed at from
    the page metadata by its new address (0 when the page has none)."""
    for index in range(notebook.get_total_pages()):
        page_number = index + 1
        original = notebook.get_page(index)
        page = sn_utils.WorkaroundPageWrapper.from_page(original)

        for layer in page.get_layers():
            layer_name = layer.get_name()
            if layer_name is None:
                continue
            if layer_name == "BGLAYER":
                style = page.get_style()
                if style.startswith("user_"):
                    style += page.get_style_hash()
                layer.metadata["LAYERNAME"] = layer_name
                style_address = builder.get_block_address(f"STYLE_{style}")
                layer.metadata["LAYERBITMAP"] = str(style_address)
                builder.append(
                    f"PAGE{page_number}/{layer_name}/metadata",
                    _construct_metadata_block(layer.metadata),
                )
            else:
                content = layer.get_content()
                builder.append(f"PAGE{page_number}/{layer_name}/LAYERBITMAP", content)
                layer.metadata["LAYERNAME"] = layer_name
                bitmap_address = builder.get_block_address(
                    f"PAGE{page_number}/{layer_name}/LAYERBITMAP"
                )
                layer.metadata["LAYERBITMAP"] = str(bitmap_address)
                builder.append(
                    f"PAGE{page_number}/{layer_name}/metadata",
                    _construct_metadata_block(layer.metadata),
                )

        totalpath_block = page.get_totalpath()
        if totalpath_block is not None:
            builder.append(f"PAGE{page_number}/TOTALPATH", totalpath_block)

        raw_sections = getattr(original, SECTIONS_ATTR, {}) or {}
        blobs = {
            "RECOGNFILE": original.get_recogn_file(),
            "RECOGNTEXT": original.get_recogn_text(),
            "EXTERNALLINKINFO": raw_sections.get("EXTERNALLINKINFO"),
            "IDTABLE": raw_sections.get("IDTABLE"),
        }
        for label in PRESERVED_PAGE_SECTIONS:
            if blobs[label]:
                builder.append(f"PAGE{page_number}/{label}", blobs[label])

        page_metadata = page.metadata
        page_metadata.pop("__layers__", None)
        for prop in ("MAINLAYER", "LAYER1", "LAYER2", "LAYER3", "BGLAYER"):
            meta_address = builder.get_block_address(
                f"PAGE{page_number}/{prop}/metadata"
            )
            page_metadata[prop] = meta_address
        page_metadata["TOTALPATH"] = builder.get_block_address(
            f"PAGE{page_number}/TOTALPATH"
        )
        for label in PRESERVED_PAGE_SECTIONS:
            page_metadata[label] = builder.get_block_address(
                f"PAGE{page_number}/{label}"
            )
        page_block = _construct_metadata_block(page_metadata)
        builder.append(f"PAGE{page_number}/metadata", page_block)
