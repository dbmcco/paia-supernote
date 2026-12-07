"""Print our text where the device keeps PDFs and templates: a page's background.

A native Supernote page's MAINLAYER bitmap is the tablet's render of the page's strokes.
Our printed pages carried the text there and had no strokes, so the first pen stroke on
one (Mgmt page 8, 7 Dec 2026) made the tablet re-render the layer and the text went.
PDF imports never lose their page: the device stores it as a PNG in the page's
background (BGLAYER) under a ``user_`` page style with a per-page hash, and re-renders
only the main layer. The form below was read off the device's own PDF-backed notebook:
``PAGESTYLE`` ``user_pdf_<document>_<n>``, ``PAGESTYLEMD5`` ``<md5>_<size>``,
BGLAYER a 1404x1872 8-bit RGBA PNG, MAINLAYER RATTA_RLE, layers 1-3 empty.

In the file format a background is stored once per style as a ``STYLE_<name><hash>``
block and every page with that name and hash points at it, so the hash must differ
per page: two pages sharing one would share one background.
"""

from __future__ import annotations

import hashlib
import io
from functools import lru_cache

from PIL import Image

from paia_supernote import ratta_rle

MAINLAYER = "MAINLAYER"
BGLAYER = "BGLAYER"
BACKGROUND_TITLE = "paia"


def background_style(
    title: str = BACKGROUND_TITLE, page_number: int | None = None
) -> str:
    """The device's name for a PDF-backed page: ``user_pdf_<document>_<n>``."""
    if page_number is None:
        return f"user_pdf_{title}"
    return f"user_pdf_{title}_{page_number}"


def background_style_hash(png: bytes) -> str:
    """``<md5>_<size>``, the device's shape; unique per page because the PNG is."""
    return f"{hashlib.md5(png, usedforsecurity=False).hexdigest()}_{len(png)}"


def background_png(rle: bytes, width: int, height: int) -> bytes:
    """A rendered page (RATTA_RLE) as the device's background image: RGBA PNG."""
    page = ratta_rle.decode(rle, width, height).convert("L")
    opaque = Image.new("L", page.size, 255)
    rgba = Image.merge("RGBA", (page, page, page, opaque))
    out = io.BytesIO()
    rgba.save(out, format="PNG")
    return out.getvalue()


@lru_cache(maxsize=8)
def blank_bitmap(width: int, height: int) -> bytes:
    """An empty main layer: white, in plain RLE with no special-length marker."""
    return ratta_rle.encode(Image.new("L", (width, height), 255))


def print_page(
    page,
    rle: bytes,
    *,
    width: int,
    height: int,
    title: str = BACKGROUND_TITLE,
    page_number: int | None = None,
) -> None:
    """Put a rendered page (RATTA_RLE) into `page` the way the device keeps a PDF page.

    The text becomes the page's background; the main layer is emptied for his pen,
    unless the page already carries strokes, whose render the tablet owns.
    """
    png = background_png(rle, width, height)
    page.metadata["PAGESTYLE"] = background_style(title, page_number)
    page.metadata["PAGESTYLEMD5"] = background_style_hash(png)
    has_strokes = page.get_totalpath() is not None
    for layer in page.layers:
        name = layer.get_name()
        if name == BGLAYER:
            layer.set_content(png)
        elif name == MAINLAYER:
            if not has_strokes:
                layer.set_content(blank_bitmap(width, height))
        elif name:
            layer.set_content(b"")
