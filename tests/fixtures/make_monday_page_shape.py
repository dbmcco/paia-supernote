"""Regenerate ``monday-page-shape.txt``: the shape of a Monday page without its content.

Reads the daily's printed page (``runs/monday-page-2026-12-07.txt`` in intent-command-v2),
keeps every structural property the paginator can see (line count, indentation, numbered-item
prefixes, blank lines, the structural lines ``Landed:``, ``MON:``..``FRI:`` and the MARKS legend,
and the word count of every line) and replaces each word with a unique five-character token, so a
test can say exactly which page every word landed on. Braydon's text is never copied.

    uv run python tests/fixtures/make_monday_page_shape.py
"""

from __future__ import annotations

import re
from pathlib import Path

SOURCE = Path.home() / "projects/personal/intent-command-v2/runs/monday-page-2026-12-07.txt"
TARGET = Path(__file__).with_name("monday-page-shape.txt")
VERBATIM = {"MON 07 DEC", "Landed:", "MON:", "TUE:", "WED:", "THU:", "FRI:",
            "MARKS: ★ do · ✗ kill · → next week · ? ask me"}
NUMBERED = re.compile(r"^(\d+)\. ")


def shape_of(text: str) -> list[str]:
    """Return one neutral line per source line, same indent, numbering and word count."""
    out: list[str] = []
    for n, line in enumerate(text.split("\n"), start=1):
        if not line.strip():
            out.append(line)
            continue
        if line.strip() in VERBATIM:
            out.append(line)
            continue
        indent = line[: len(line) - len(line.lstrip())]
        body = line.strip()
        prefix = ""
        if m := NUMBERED.match(body):
            prefix, body = f"{m.group(1)}. ", body[m.end():]
        words = [f"t{n:03d}{chr(ord('a') + k)}" for k in range(len(body.split()))]
        out.append(indent + prefix + " ".join(words))
    return out


if __name__ == "__main__":
    lines = shape_of(SOURCE.read_text())
    TARGET.write_text("\n".join(lines))
    print(f"wrote {TARGET} ({len(lines)} lines)")
