"""Three corrected pages as in-context examples for the lunaroute OCR call.

Owner-approved wiring (31 Dec 2026: "Let's wire the vlm 3-shot"). The reader
sends three corrected pages to the gateway vision model as user (image) /
assistant (corrected text) turns, then the target page. On the 24-page
December corpus muse-spark-open with these three examples scored 26.55% WER /
20.75% content WER against 35.96% WER for zero-shot glm-5.3-vision
(docs/ocr-eval-2026-12-quality.md).

The example images and their owner-corrected texts live with the package so a
read never depends on the eval corpus.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from pathlib import Path

EXAMPLES_DIR = Path(__file__).resolve().parent / "ocr_examples"
# One list page, one how-to page, one prose page (the "diverse 3" set).
FEWSHOT_PAGES = ("Methods-p01", "Quick-p07", "Dev-p00")
TARGET_INSTRUCTION = "Now transcribe this page exactly, the same way."


@dataclass(frozen=True)
class FewshotExample:
    name: str
    image_b64: str
    text: str


def load_examples(examples_dir: Path | None = None) -> tuple[FewshotExample, ...]:
    """Load the three example pages (image base64 + corrected text)."""
    d = examples_dir or EXAMPLES_DIR
    out: list[FewshotExample] = []
    for name in FEWSHOT_PAGES:
        img = d / f"{name}.png"
        txt = d / f"{name}.txt"
        if not img.exists() or not txt.exists():
            raise FileNotFoundError(
                f"OCR few-shot example missing: {img} / {txt}"
            )
        out.append(
            FewshotExample(
                name=name,
                image_b64=base64.b64encode(img.read_bytes()).decode(),
                text=txt.read_text(encoding="utf-8").strip(),
            )
        )
    return tuple(out)


def fewshot_messages(
    target_b64: str,
    prompt: str,
    examples: tuple[FewshotExample, ...] | None = None,
) -> list[dict]:
    """Chat messages: the example pages as turns, then the target page."""
    ex = examples if examples is not None else load_examples()
    messages: list[dict] = []
    for i, item in enumerate(ex):
        lead = prompt if i == 0 else f"Example {i + 1}:"
        messages.append(
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": lead},
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:image/png;base64,{item.image_b64}"},
                    },
                ],
            }
        )
        messages.append({"role": "assistant", "content": item.text})
    messages.append(
        {
            "role": "user",
            "content": [
                {"type": "text", "text": TARGET_INSTRUCTION},
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/png;base64,{target_b64}"},
                },
            ],
        }
    )
    return messages
