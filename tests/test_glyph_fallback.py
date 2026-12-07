"""The renderer carries a fallback font for glyphs the body font lacks.

The MARKS legend of the Monday page (``★ do · ✗ kill · → next week · ? ask me``) reached
the tablet with boxes for ★ and ✗: the body font (Arial) has no glyph for them and
FreeType draws ``.notdef``. The writer now draws such glyphs from a font already on
the Mac (Arial Unicode first, then Menlo, then Apple Symbols), measuring and wrapping
with the same fonts it draws with. Nothing is downloaded; lines without a missing
glyph render exactly as before.
"""

from __future__ import annotations

from PIL import Image, ImageChops, ImageDraw, ImageFont

from paia_supernote import ratta_rle
from paia_supernote.writer import SupernoteWriter

LEGEND = "MARKS: ★ do · ✗ kill · → next week · ? ask me"


def writer() -> SupernoteWriter:
    return SupernoteWriter()


def page_image(agent: str, content: str):
    w = writer()
    raw = w.render_page(agent, content)
    return w, ratta_rle.decode(raw, w.device_width, w.device_height).convert("L")


def as_page_bitmap(w: SupernoteWriter, img: Image.Image) -> Image.Image:
    """An 8-bit drawing as the tablet's 1-bit page would hold it (encode, decode)."""
    raw = ratta_rle.encode(img)
    return ratta_rle.decode(raw, w.device_width, w.device_height).convert("L")


def test_the_marks_legend_renders_the_real_glyphs() -> None:
    w, page = page_image("v2", LEGEND)
    draw = ImageDraw.Draw(page)
    body = w._load_font("v2", size=w.BODY_FONT_SIZE)
    runs = w._line_runs(draw, LEGEND, body)
    y = w._body_start_y()
    assert [font for _, font, _ in runs if True]  # the helper speaks

    for mark in ("★", "✗"):
        run = next(r for r in runs if mark in r[0])
        font = run[1]
        assert w.has_glyph(font, mark), f"the run drawing {mark} must carry the glyph"
        x = w.MARGIN + run[2]
        box = (x - 6, y - 6, x + int(font.getlength(mark)) + 6, y + 90)

        expected = as_page_bitmap(
            w, _marked_page(page.size, (x, y), mark, font)
        )
        on_page = page.crop(box)
        assert ImageChops.difference(on_page, expected.crop(box)).getbbox() is None, (
            f"{mark} on the page is not the fallback font's glyph at its run position"
        )

        boxed = as_page_bitmap(w, _marked_page(page.size, (x, y), mark, body))
        assert ImageChops.difference(on_page, boxed.crop(box)).getbbox() is not None, (
            f"{mark} on the page still looks like the body font's .notdef box"
        )


def _marked_page(size, xy, mark: str, font) -> Image.Image:
    page = Image.new("L", size, 255)
    ImageDraw.Draw(page).text(xy, mark, fill=0, font=font)
    return page


def test_lines_without_missing_glyphs_render_exactly_as_before(monkeypatch) -> None:
    plain = "1. Publish: put the first fieldnote out, and → next week · ? ask me\n2. tail"  # noqa: E501
    _, before = page_image("v2", plain)
    monkeypatch.setattr(SupernoteWriter, "GLYPH_FALLBACK_FONTS", ())
    w = SupernoteWriter()
    after = ratta_rle.decode(
        w.render_page("v2", plain), w.device_width, w.device_height
    ).convert("L")
    assert ImageChops.difference(before, after).getbbox() is None


def test_the_fallback_is_a_font_already_on_the_mac() -> None:
    w = writer()
    body = w._load_font("v2", size=w.BODY_FONT_SIZE)
    fallback = w._fallback_font(body)
    assert fallback is not None
    assert fallback.path.startswith("/System/Library/Fonts/"), fallback.path
    assert fallback.size == body.size
    for mark in "★✗✓":
        assert w.has_glyph(fallback, mark)


def test_runs_use_the_fallback_only_where_the_body_font_lacks_the_glyph() -> None:
    w = writer()
    bare = ImageFont.load_default(size=w.BODY_FONT_SIZE)  # no ★ anywhere in it
    assert not w.has_glyph(bare, "★")
    runs = w._runs("a★b", bare)
    assert [text for text, _ in runs] == ["a", "★", "b"]
    assert runs[0][1] is bare and runs[2][1] is bare
    assert runs[1][1] is not bare and w.has_glyph(runs[1][1], "★")
    assert w._runs("abc", bare) == [("abc", bare)]


def test_wrapping_measures_the_glyph_it_draws() -> None:
    w = writer()
    page = Image.new("L", (w.device_width, w.device_height), 255)
    draw = ImageDraw.Draw(page)
    body = w._load_font("v2", size=w.BODY_FONT_SIZE)
    max_width = w.device_width - 2 * w.MARGIN
    lines = w._iter_wrapped_body_lines(draw, "★ ✗ " * 300, body)
    assert len(lines) > 1
    for line in lines:
        left, _, right, _ = w._text_bbox(draw, line, body)
        assert right - left <= max_width


def test_without_any_fallback_font_the_page_still_renders(monkeypatch) -> None:
    monkeypatch.setattr(SupernoteWriter, "GLYPH_FALLBACK_FONTS", ())
    w, page = page_image("v2", LEGEND)
    assert ImageChops.difference(page, Image.new("L", page.size, 255)).getbbox()
