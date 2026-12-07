"""Our printed pages must survive his pen.

On 7 Dec 2026 the first pen stroke on a printed page (Mgmt page 8: a rectangle he drew
around an item) made the tablet wipe the page's text. The device keeps a native page's
bitmap as the render of its strokes; ours had no strokes, so the render was empty. PDF
imports and templates never lose their page: the device stores it as a PNG in the
page's background under a ``user_`` style, and re-renders only the main layer.

Evidence, from the device's own ``PwC.note`` (read from the cloud, never copied here):
``PAGESTYLE`` is ``user_pdf_<document>_<n>``, ``PAGESTYLEMD5`` is ``<md5>_<size>`` and
differs per page, BGLAYER holds a 1404x1872 8-bit RGBA PNG, MAINLAYER is RATTA_RLE, and
he wrote on every page without the document moving. supernotelib's converter, written
from the device's behaviour, treats a ``style_white`` background as blank and a
``user_`` one as the page's image.

These tests pin that form, and simulate the tablet: a stroke added, the main layer
re-rendered from strokes only, and the text still in what a viewer renders.
"""

from __future__ import annotations

import io
import json
import re
import struct

import supernotelib.parser as sn_parser
from PIL import Image, ImageDraw
from supernotelib.converter import ImageConverter

from paia_supernote import ratta_rle
from paia_supernote.notebook_serializer import (
    load_notebook_preserving,
    reconstruct_preserving,
)
from paia_supernote.notebook_writer import append_page_to_notebook
from paia_supernote.page_print import background_png, blank_bitmap, print_page
from paia_supernote.writer import SupernoteWriter
from tests.notebook_probe import FIXTURE, page_sections

W, H = 1404, 1872
TEXT = "MON 07 DEC\n\n1. Publish: put the first fieldnote out and\n2. tail"
STYLE_HASH = re.compile(r"^[0-9a-f]{32}_\d+$")
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def png_form(png: bytes) -> tuple:
    assert png[:8] == PNG_MAGIC, "the background must be a PNG, as the device writes"
    return struct.unpack(">IIBBBBB", png[16:29])


def ink(img: Image.Image) -> int:
    return sum(1 for v in img.convert("L").getdata() if v < 128)


def layer(page, name: str):
    return next(x for x in page.layers if x.get_name() == name)


def assert_printed_form(page, rle: bytes) -> None:
    """The device's PDF-backed form: our page as the background, main layer blank."""
    bg, main = layer(page, "BGLAYER"), layer(page, "MAINLAYER")
    png = bytes(bg.get_content())
    assert png_form(png) == (W, H, 8, 6, 0, 0, 0), "1404x1872 8-bit RGBA, as the device's"
    shown = Image.open(io.BytesIO(png)).convert("L")
    assert ratta_rle.encode(shown) == rle, "the background holds the rendered page"
    assert bytes(main.get_content()) == blank_bitmap(W, H), "main is his to write on"
    assert page.get_style().startswith("user_pdf_")
    assert STYLE_HASH.match(page.get_style_hash()), page.get_style_hash()
    assert page.metadata["LAYERSEQ"] == "MAINLAYER,BGLAYER"
    info = page.get_layer_info()
    if isinstance(info, str):
        info = json.loads(info.replace("#", ":"))
    background = [x for x in info if x["isBackgroundLayer"]]
    assert len(background) == 1
    assert background[0]["isVisible"] and not background[0]["isDeleted"]


def viewer_image(notebook, index: int) -> Image.Image:
    """What the device and the desktop show: every visible layer, flattened."""
    return ImageConverter(notebook).convert(index).convert("L")


def appended(tmp_path, rle: bytes):
    path = tmp_path / "appended.note"
    path.write_bytes(append_page_to_notebook(FIXTURE.read_bytes(), rle))
    return path


def test_build_page_takes_the_devices_pdf_backed_form() -> None:
    w = SupernoteWriter()
    rle = w.render_page("v2", TEXT)
    page = w.build_page(rle, page_number=8)
    assert_printed_form(page, rle)
    assert page.get_style() == "user_pdf_paia_8"
    assert page.get_totalpath() is None and page.get_recogn_status() == 0


def test_appended_page_lands_in_the_background_and_survives_the_file_format(tmp_path):
    w = SupernoteWriter()
    rle = w.render_page("v2", TEXT)
    before = page_sections(FIXTURE)

    path = appended(tmp_path, rle)
    nb = load_notebook_preserving(str(path))
    assert nb.get_total_pages() == len(before) + 1
    assert_printed_form(nb.get_page(nb.get_total_pages() - 1), rle)
    assert page_sections(path)[: len(before)] == before, "existing pages unchanged"

    # Through the serializer again (the CLI's dry run, the daemons' re-saves).
    again = tmp_path / "again.note"
    again.write_bytes(reconstruct_preserving(nb))
    nb2 = load_notebook_preserving(str(again))
    assert_printed_form(nb2.get_page(nb2.get_total_pages() - 1), rle)


def test_a_viewer_shows_the_printed_text(tmp_path):
    w = SupernoteWriter()
    rle = w.render_page("v2", TEXT)
    path = appended(tmp_path, rle)
    nb = sn_parser.load_notebook(str(path))
    shown = viewer_image(nb, nb.get_total_pages() - 1)
    printed = ratta_rle.decode(rle, W, H).convert("L")
    assert ink(shown) >= 0.9 * ink(printed)


def test_his_stroke_keeps_the_printed_text(tmp_path):
    """The tablet's two steps on a touched page: add the stroke, re-render the main
    layer from strokes. Before, that replaced our text; now it only adds his ink."""
    w = SupernoteWriter()
    rle = w.render_page("v2", TEXT)
    path = appended(tmp_path, rle)
    nb = sn_parser.load_notebook(str(path))
    page = nb.get_page(nb.get_total_pages() - 1)
    printed = ratta_rle.decode(rle, W, H).convert("L")

    # 1. the stroke: the fixture's own stroke record, the way a page carries one
    fixture_nb = sn_parser.load_notebook(str(FIXTURE))
    page.set_totalpath(bytes(fixture_nb.get_page(0).get_totalpath()))
    # 2. re-render from strokes: the main layer is now only what the strokes draw
    strokes = ratta_rle.decode(blank_bitmap(W, H), W, H).convert("L")
    ImageDraw.Draw(strokes).rectangle((90, 300, 700, 420), outline=0, width=6)
    layer(page, "MAINLAYER").set_content(ratta_rle.encode(strokes))
    assert layer(page, "MAINLAYER").get_content() != rle, "the main layer lost the text"

    shown = viewer_image(nb, nb.get_total_pages() - 1)
    box = (90, 440, W, H)  # below his rectangle: untouched text
    assert ink(shown.crop(box)) >= 0.9 * ink(printed.crop(box))
    assert shown.getpixel((300, 300)) < 128, "and his ink is on top (the top edge)"


def test_print_page_moves_an_existing_pages_text_to_the_background() -> None:
    """The tasks route rewrites pages in place; it takes the same form."""
    w = SupernoteWriter()
    rle = w.render_page("v2", TEXT)
    nb = sn_parser.load_notebook(str(FIXTURE))
    page = nb.get_page(0)
    print_page(page, rle, width=W, height=H, title="Tasks", page_number=1)
    assert_printed_form(page, rle)
    assert page.get_style() == "user_pdf_Tasks_1"


def test_print_page_keeps_the_render_of_strokes_a_page_already_carries() -> None:
    """A page he has written on keeps the tablet's render of his ink; only the
    background is replaced."""
    w = SupernoteWriter()
    rle = w.render_page("v2", TEXT)
    nb = sn_parser.load_notebook(str(FIXTURE))
    page = nb.get_page(0)
    page.set_totalpath(b"\x01\x00\x00\x00\x04\x00\x00\x00stroke")
    his_render = b"the tablet's render of his strokes"
    layer(page, "MAINLAYER").set_content(his_render)
    print_page(page, rle, width=W, height=H)
    assert bytes(layer(page, "MAINLAYER").get_content()) == his_render
    assert bytes(layer(page, "BGLAYER").get_content()).startswith(PNG_MAGIC)


def test_background_png_is_the_rendered_page_in_the_devices_shape() -> None:
    w = SupernoteWriter()
    rle = w.render_page("v2", TEXT)
    png = background_png(rle, W, H)
    assert png_form(png) == (W, H, 8, 6, 0, 0, 0)
    assert background_png(rle, W, H) == png, "deterministic within a process"
