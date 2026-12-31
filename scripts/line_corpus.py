"""Build a line-level (image, truth text) corpus from the corrected pages.

For each page in the OCR eval corpus:
  1. find text bands from the ink row projection of the PNG;
  2. align the bands to the lines of the reader draft that produced them
     (muse-spark-open-fs3, whose line breaks follow the written lines);
  3. align the draft words to the owner-corrected truth words, so every draft
     line gets the truth words that belong to it;
  4. crop the band image and save it with the truth line text.

Output: <out>/<page>/L<NN>.png and <out>/lines.tsv (page, line, image, text,
chars, split). Pages listed with --holdout go to split=eval, the rest train.

Usage:
  .venv/bin/python scripts/line_corpus.py --holdout Dev-p19,LFW-p01,Methods-p08,Navicyte-p00,Quick-p13,Technology-p04
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import numpy as np
from PIL import Image

DEFAULT_CORPUS = Path(__file__).resolve().parents[1] / "eval-corpus-2026-12"
DEFAULT_DRAFT = "muse-spark-open-fs3"
WORD_RE = re.compile(r"[A-Za-z0-9]+(?:'[A-Za-z0-9]+)?")


def segment_bands(gray: np.ndarray, *, thr: int = 170, min_ink_frac: float = 0.008,
                  min_gap: int = 8, min_height: int = 12) -> list[dict]:
    """Ink bands of a page: rows with ink, merged across gaps < min_gap."""
    ink = gray < thr
    width = gray.shape[1]
    row = ink.sum(axis=1)
    on = row > max(3, int(width * min_ink_frac))
    runs: list[list[int]] = []
    y = 0
    n = len(on)
    while y < n:
        if on[y]:
            y0 = y
            while y < n and on[y]:
                y += 1
            runs.append([y0, y])
        else:
            y += 1
    merged: list[list[int]] = []
    for a, b in runs:
        if merged and a - merged[-1][1] < min_gap:
            merged[-1][1] = b
        else:
            merged.append([a, b])
    bands: list[dict] = []
    for a, b in merged:
        if b - a < min_height:
            continue
        sub = ink[a:b]
        cols = np.where(sub.any(axis=0))[0]
        if len(cols) == 0:
            continue
        x0, x1 = int(cols.min()), int(cols.max())
        bands.append({"y0": a, "y1": b, "x0": x0, "x1": x1, "h": b - a, "w": x1 - x0 + 1,
                      "ink": int(sub.sum())})
    return bands


def align_bands_to_lines(bands: list[dict], line_texts: list[str], *, gap: float = 0.45) -> list[tuple[int, int]]:
    """Order-preserving alignment of ink bands to draft lines (DP, width vs chars)."""
    if not bands or not line_texts:
        return []
    lens = [max(4, len(t)) for t in line_texts]
    scale = sum(b["w"] for b in bands) / max(1, sum(lens))

    def cost(b: dict, L: int) -> float:
        expected = max(1.0, scale * L)
        return abs(b["w"] - expected) / max(b["w"], expected, 1.0)

    n, m = len(bands), len(line_texts)
    dp = [[0.0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        dp[i][0] = dp[i - 1][0] + gap
    for j in range(1, m + 1):
        dp[0][j] = dp[0][j - 1] + gap
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            dp[i][j] = min(
                dp[i - 1][j - 1] + cost(bands[i - 1], lens[j - 1]),
                dp[i - 1][j] + gap,
                dp[i][j - 1] + gap,
            )
    pairs: list[tuple[int, int]] = []
    i, j = n, m
    while i > 0 and j > 0:
        if dp[i][j] == dp[i - 1][j - 1] + cost(bands[i - 1], lens[j - 1]):
            pairs.append((i - 1, j - 1))
            i -= 1
            j -= 1
        elif dp[i][j] == dp[i - 1][j] + gap:
            i -= 1
        else:
            j -= 1
    pairs.reverse()
    return pairs


def _tokens(text: str) -> list[tuple[str, int, int]]:
    return [(m.group(0).lower(), m.start(), m.end()) for m in WORD_RE.finditer(text)]


def assign_truth_to_lines(draft_lines: list[str], truth_text: str) -> list[str]:
    """Truth text for each draft line, using a word-level alignment."""
    import difflib

    truth = _tokens(truth_text)
    draft: list[tuple[str, int]] = []  # (lower token, draft line index)
    for li, line in enumerate(draft_lines):
        for m in WORD_RE.finditer(line):
            draft.append((m.group(0).lower(), li))
    if not truth or not draft:
        return [""] * len(draft_lines)
    sm = difflib.SequenceMatcher(a=[t[0] for t in truth], b=[d[0] for d in draft], autojunk=False)
    per_line: list[list[int]] = [[] for _ in draft_lines]

    def put(line_idx: int, ti: int) -> None:
        if 0 <= line_idx < len(per_line):
            per_line[line_idx].append(ti)

    last_line = 0
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                put(draft[j1 + k][1], i1 + k)
                last_line = draft[j1 + k][1]
        elif tag == "replace":
            k = 0
            while k < min(i2 - i1, j2 - j1):
                put(draft[j1 + k][1], i1 + k)
                last_line = draft[j1 + k][1]
                k += 1
            for ti in range(i1 + k, i2):
                put(last_line, ti)
            if j2 > j1:
                last_line = draft[j2 - 1][1]
        elif tag == "delete":
            for ti in range(i1, i2):
                put(last_line, ti)
        # insert (draft words with no truth counterpart): nothing to assign
    out: list[str] = []
    for idxs in per_line:
        if not idxs:
            out.append("")
            continue
        lo, hi = min(idxs), max(idxs)
        text = truth_text[truth[lo][1]: truth[hi][2]]
        out.append(" ".join(text.split()))
    return out


def build_line_corpus(corpus_dir: Path, out_dir: Path, draft_subdir: str,
                      holdout: set[str]) -> list[dict]:
    draft_dir = corpus_dir / "raw" / draft_subdir
    rows: list[dict] = []
    for png in sorted(corpus_dir.glob("*.png")):
        name = png.stem
        draft_path = draft_dir / (name + ".json")
        truth_path = corpus_dir / "truth" / (name + ".txt")
        if not draft_path.exists() or not truth_path.exists():
            continue
        draft_lines = [ln.strip() for ln in json.loads(draft_path.read_text())["text"].splitlines() if ln.strip()]
        truth_text = truth_path.read_text()
        gray = np.asarray(Image.open(png).convert("L"))
        bands = segment_bands(gray)
        pairs = align_bands_to_lines(bands, draft_lines)
        labels = assign_truth_to_lines(draft_lines, truth_text)
        page_dir = out_dir / name
        page_dir.mkdir(parents=True, exist_ok=True)
        img = Image.open(png).convert("RGB")
        split = "eval" if name in holdout else "train"
        kept = 0
        for band_i, line_i in pairs:
            text = labels[line_i] if line_i < len(labels) else ""
            if not text:
                continue
            band = bands[band_i]
            pad = 6
            box = (max(0, band["x0"] - pad), max(0, band["y0"] - pad),
                   min(img.width, band["x1"] + pad + 1), min(img.height, band["y1"] + pad + 1))
            crop = img.crop(box)
            crop_path = page_dir / f"L{kept:02d}.png"
            crop.save(crop_path)
            rows.append({
                "page": name,
                "line": kept,
                "image": str(crop_path.relative_to(out_dir)),
                "text": text,
                "chars": len(text),
                "split": split,
            })
            kept += 1
        print(f"{name:16s} bands {len(bands):2d} draft lines {len(draft_lines):2d} pairs {len(pairs):2d} kept {kept:2d}")
    return rows


def write_manifest(out_dir: Path, rows: list[dict]) -> Path:
    manifest = out_dir / "lines.tsv"
    with manifest.open("w", encoding="utf-8") as fh:
        fh.write("page\tline\timage\ttext\tchars\tsplit\n")
        for row in rows:
            fh.write(f"{row['page']}\t{row['line']}\t{row['image']}\t{row['text']}\t{row['chars']}\t{row['split']}\n")
    return manifest


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build the line-level handwriting corpus")
    ap.add_argument("--corpus", default=str(DEFAULT_CORPUS))
    ap.add_argument("--out", default=str(DEFAULT_CORPUS / "lines"))
    ap.add_argument("--draft-subdir", default=DEFAULT_DRAFT)
    ap.add_argument("--holdout", default="")
    args = ap.parse_args(argv)
    holdout = {x.strip() for x in args.holdout.split(",") if x.strip()}
    out_dir = Path(args.out)
    rows = build_line_corpus(Path(args.corpus), out_dir, args.draft_subdir, holdout)
    write_manifest(out_dir, rows)
    train = sum(1 for r in rows if r["split"] == "train")
    print(f"lines: {len(rows)} total, {train} train, {len(rows) - train} eval -> {out_dir / 'lines.tsv'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
