"""Pages keep items whole.

The 7 Dec Monday brief reached the tablet with items cut across page breaks (item 23
split over pages 9/10, a ``Landed`` bullet over 12/13): ``paginate_content`` packed
display lines. A page now breaks only between items: a numbered line with its indented
continuation, one ``Landed`` bullet, one legend line. An item taller than a page on its
own is the one thing that may split.

The shape fixture is today's page with its words swapped for unique tokens (same
indents, numbering, blank lines and word counts), so the test can name the page of
every word without carrying Braydon's text in the repo. The same checks run on the
real page when the daily's file is on this Mac.
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

import pytest
from PIL import ImageChops

from paia_supernote import ratta_rle
from paia_supernote.writer import SupernoteWriter

SHAPE = Path(__file__).parent / "fixtures" / "monday-page-shape.txt"
REAL = (
    Path.home() / "projects/personal/intent-command-v2/runs/monday-page-2026-12-07.txt"
)
NUMBERED = re.compile(r"^(\d+)\. ")
CONTINUATION = "    "  # the daily indents an item's ``rec:`` line four spaces
BULLET = "  "  # and every ``Landed:`` bullet two


def pages_of(text: str) -> list[str]:
    return SupernoteWriter().paginate_content("v2", text)


def counters(pages: list[str]) -> list[Counter]:
    return [Counter(page.split()) for page in pages]


def page_holding(tokens: list[list[str]], words: list[str]) -> list[int]:
    """Pages holding `words` as one run, in order."""
    run = " ".join(words)
    return [i for i, t in enumerate(tokens) if run in " ".join(t)]


def assert_nothing_dropped(text: str, pages: list[str]) -> None:
    assert sum(counters(pages), Counter()) == Counter(text.split())


def assert_fully_drawn(chunk: str) -> None:
    """render_page draws every line of the chunk: it stops at the bottom edge else."""
    normal = ratta_rle.decode(
        SupernoteWriter().render_page("v2", chunk), 1404, 1872
    ).convert("L")
    tall = ratta_rle.decode(
        SupernoteWriter(device_height=6000).render_page("v2", chunk), 1404, 6000
    ).convert("L")
    bottom = SupernoteWriter()._body_bottom_limit()
    body = (0, 0, 1404, bottom)
    assert ImageChops.difference(normal.crop(body), tall.crop(body)).getbbox() is None


def test_items_stay_whole_on_the_monday_page_shape() -> None:
    text = SHAPE.read_text()
    lines = text.split("\n")
    pages = pages_of(text)
    tokens = [page.split() for page in pages]

    assert len(pages) > 1, "the shape must span pages for this test to mean anything"
    assert_nothing_dropped(text, pages)

    split = [
        (n, line[:40])
        for n, line in enumerate(lines, start=1)
        if line.strip() and not page_holding(tokens, line.split())
    ]
    assert not split, f"lines whose words land on more than one page: {split}"

    orphaned = [
        n
        for n, line in enumerate(lines, start=1)
        if line.startswith(CONTINUATION)
        and page_holding(tokens, lines[n - 2].split())
        != page_holding(tokens, line.split())
    ]
    assert not orphaned, f"continuation lines separated from their item: {orphaned}"

    landed = lines.index("Landed:")
    heading = page_holding(tokens, ["Landed:"])
    first_bullet = page_holding(tokens, lines[landed + 1].split())
    assert heading == first_bullet, (
        "the Landed: heading must stay with its first bullet"
    )

    for page in pages:
        assert_fully_drawn(page)


@pytest.mark.skipif(not REAL.exists(), reason="the daily's page is not on this Mac")
def test_items_stay_whole_on_the_real_monday_page() -> None:
    text = REAL.read_text()
    lines = text.split("\n")
    pages = pages_of(text)
    tokens = [page.split() for page in pages]

    assert_nothing_dropped(text, pages)

    cut = [
        n
        for n, line in enumerate(lines, start=1)
        if (NUMBERED.match(line) or line.startswith(BULLET))
        and not page_holding(tokens, line.split())
    ]
    assert not cut, f"items or bullets whose words land on more than one page: {cut}"

    orphaned = [
        n
        for n, line in enumerate(lines, start=1)
        if line.startswith(CONTINUATION)
        and page_holding(tokens, lines[n - 2].split())
        != page_holding(tokens, line.split())
    ]
    assert not orphaned, f"rec: lines separated from their item: {orphaned}"


def test_an_item_taller_than_a_page_is_split_and_nothing_is_lost() -> None:
    long_item = "1. " + " ".join(f"word{i}" for i in range(900))
    text = f"{long_item}\n2. tail item\n"
    pages = pages_of(text)

    assert len(pages) >= 3
    assert_nothing_dropped(text, pages)
    assert counters(pages)[-1]["tail"] == 1, (
        "the item after the giant one lands whole on the last page"
    )
    for page in pages:
        assert_fully_drawn(page)


def test_blank_lines_end_a_unit() -> None:
    """A blank line is a hard separator; text after it never joins the unit above."""
    text = "1. " + " ".join(f"a{i}" for i in range(400)) + "\n\n2. after the blank\n"
    pages = pages_of(text)
    counts = counters(pages)
    assert_nothing_dropped(text, pages)
    assert counts[-1]["after"] == 1
