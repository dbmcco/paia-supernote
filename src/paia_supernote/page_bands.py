"""Ink bands (text lines) on a rendered page, and band-to-line alignment.

Moved out of scripts/line_corpus.py so the flip viewer and the line corpus use
one copy. Bands come from the ink row projection of the page image; the
alignment is an order-preserving DP by band width against line length.
"""

from __future__ import annotations

import numpy as np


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
    """Order-preserving alignment of ink bands to text lines (DP, width vs chars)."""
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

