"""Tests for the OCR few-shot example messages (the wired 3-shot reader)."""

from __future__ import annotations

import base64

import pytest

from paia_supernote import ocr_fewshot


def test_load_examples_returns_three_pages_with_png_and_text():
    examples = ocr_fewshot.load_examples()
    assert [e.name for e in examples] == ["Methods-p01", "Quick-p07", "Dev-p00"]
    for ex in examples:
        assert base64.b64decode(ex.image_b64).startswith(b"\x89PNG")
        assert len(ex.text) > 40


def test_fewshot_messages_puts_the_examples_before_the_target():
    examples = ocr_fewshot.load_examples()
    messages = ocr_fewshot.fewshot_messages("TARGETB64", "PROMPT", examples)
    assert [m["role"] for m in messages] == ["user", "assistant"] * 3 + ["user"]
    assert messages[0]["content"][0] == {"type": "text", "text": "PROMPT"}
    assert messages[0]["content"][1]["image_url"]["url"].startswith("data:image/png;base64,")
    assert messages[1]["content"] == examples[0].text
    assert messages[2]["content"][0] == {"type": "text", "text": "Example 2:"}
    assert messages[4]["content"][0] == {"type": "text", "text": "Example 3:"}
    target = messages[-1]["content"]
    assert target[0]["text"] == ocr_fewshot.TARGET_INSTRUCTION
    assert target[1]["image_url"]["url"].endswith("TARGETB64")


def test_load_examples_names_the_missing_page(tmp_path):
    with pytest.raises(FileNotFoundError):
        ocr_fewshot.load_examples(tmp_path)
