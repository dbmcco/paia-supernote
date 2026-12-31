"""Unit tests for scripts/line_corpus.py band segmentation and alignment."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import numpy as np
import pytest

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "line_corpus.py"
_spec = importlib.util.spec_from_file_location("line_corpus", _SCRIPT)
line_corpus = importlib.util.module_from_spec(_spec)
sys.modules["line_corpus"] = line_corpus
_spec.loader.exec_module(line_corpus)


def _bands(*ys):
    return [{"y0": y, "y1": y + 40, "x0": 0, "x1": w, "h": 40, "w": w, "ink": 100} for y, w in ys]


def test_segment_bands_finds_two_ink_bands():
    gray = np.full((200, 100), 255, dtype=np.uint8)
    gray[30:60, 10:50] = 0
    gray[120:150, 10:90] = 0
    bands = line_corpus.segment_bands(gray)
    assert [(b["y0"], b["y1"]) for b in bands] == [(30, 60), (120, 150)]
    assert bands[0]["w"] == 40 and bands[1]["w"] == 80


def test_segment_bands_ignores_tiny_bands():
    gray = np.full((100, 100), 255, dtype=np.uint8)
    gray[40:44, 10:20] = 0
    assert line_corpus.segment_bands(gray) == []


def test_align_bands_to_lines_pairs_by_width():
    bands = _bands((0, 100), (100, 300), (200, 120))
    lines = ["a", "a " * 11, "ab"]
    pairs = line_corpus.align_bands_to_lines(bands, lines)
    assert pairs == [(0, 0), (1, 1), (2, 2)]


def test_align_bands_to_lines_skips_a_noise_band():
    bands = _bands((0, 100), (100, 20), (200, 300))
    lines = ["a b", "a " * 11]
    pairs = line_corpus.align_bands_to_lines(bands, lines)
    assert pairs == [(0, 0), (2, 1)]


def test_assign_truth_to_lines_uses_truth_words_per_draft_line():
    draft = ["Repo clean up", "work graph in work book"]
    truth = "Repo clean up\nWork graph in Work book\n"
    assert line_corpus.assign_truth_to_lines(draft, truth) == ["Repo clean up", "Work graph in Work book"]


def test_assign_truth_to_lines_fixes_draft_errors():
    draft = ["rho work graph", "second line here"]
    truth = "Repo work graph\nsecond line here"
    labels = line_corpus.assign_truth_to_lines(draft, truth)
    assert labels[0] == "Repo work graph"
    assert labels[1] == "second line here"


def test_assign_truth_to_lines_drops_a_line_with_no_truth():
    draft = ["header not written", "real line"]
    truth = "real line"
    labels = line_corpus.assign_truth_to_lines(draft, truth)
    assert labels[0] == ""
    assert labels[1] == "real line"
