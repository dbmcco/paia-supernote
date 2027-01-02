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



def _split_band(ink: np.ndarray, band: dict, *, min_height: int, valley_frac: float,
                max_ratio: float, med: int) -> list[dict]:
    """Split one band at low-ink valleys inside it (a band that merged lines)."""
    y0, y1 = band["y0"], band["y1"]
    rows = ink[y0:y1].sum(axis=1)
    if len(rows) == 0:
        return [band]
    peak = int(rows.max())
    thr = max(3, int(peak * valley_frac))
    cuts: list[int] = []
    i, n = 0, len(rows)
    while i < n:
        if rows[i] <= thr:
            j = i
            while j < n and rows[j] <= thr:
                j += 1
            if i > min_height and n - j > min_height:
                cuts.append(y0 + (i + j) // 2)
            i = j
        else:
            i += 1
    if not cuts:
        return [band]
    out: list[dict] = []
    prev = y0
    for c in cuts + [y1]:
        sub = ink[prev:c]
        if len(sub) == 0 or c - prev < min_height:
            prev = c
            continue
        cols = np.where(sub.any(axis=0))[0]
        if len(cols) == 0:
            prev = c
            continue
        out.append({"y0": prev, "y1": c, "x0": int(cols.min()), "x1": int(cols.max()),
                    "h": c - prev, "w": int(cols.max() - cols.min() + 1),
                    "ink": int(sub.sum())})
        prev = c
    if not out:
        return [band]
    final: list[dict] = []
    for nb in out:
        if nb["h"] > max_ratio * med:
            final.extend(_split_band(ink, nb, min_height=min_height, valley_frac=valley_frac,
                                     max_ratio=max_ratio, med=med))
        else:
            final.append(nb)
    return final


def line_bands(gray: np.ndarray, *, thr: int = 170) -> list[dict]:
    """Ink bands with tall merged bands split at their low-ink valleys.

    segment_bands merges rows across gaps < min_gap, which for handwriting
    chains several written lines into one band (Quick p0: one 223 px band for
    three lines). Bands taller than 1.6 x the page's median band height are
    cut at the low-ink run inside them, recursively.
    """
    bands = segment_bands(gray, thr=thr)
    if not bands:
        return []
    heights = sorted(b["h"] for b in bands)
    med = heights[len(heights) // 2]
    if med <= 0:
        return bands
    ink = gray < thr
    out: list[dict] = []
    for b in bands:
        if b["h"] > 1.6 * med:
            out.extend(_split_band(ink, b, min_height=12, valley_frac=0.22,
                                   max_ratio=1.6, med=med))
        else:
            out.append(b)
    return out

