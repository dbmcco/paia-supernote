# OCR reader wired to the VLM 3-shot (31 Dec 2026, 12:05 ET)

Owner word 11:16 ET: "Let's wire the vlm 3-shot".

## What runs now

The lunaroute reader call (`SupernoteReader._transcribe_page_lunaroute`) sends:

- model **muse-spark-open** (new DEFAULT_LUNAROUTE_VISION_MODEL)
- **three corrected example pages** as in-context turns (user image → assistant
  corrected text): Methods-p01 (list), Quick-p07 (how-to), Dev-p00 (prose)
  — files in `src/paia_supernote/ocr_examples/`, code in
  `src/paia_supernote/ocr_fewshot.py`
- the target page, then `reasoning_effort: "none"` (the model reasons by
  default and returns empty content otherwise), temperature 0, max_tokens 2048.

Measured on the 21 December-corpus pages that are not themselves examples
(same pages, same truth):

| reader | WER | content WER | CER |
|---|---:|---:|---:|
| **wired 3-shot muse-spark-open** | **28.85%** | **22.33%** | **14.41%** |
| old default glm-5.3-vision zero-shot | 36.77% | - | - |
| glm-5.4 zero-shot | 32.46% | - | - |
| muse-spark-open zero-shot | 33.19% | - | - |

Live check after wiring: Technology-p01 read in 6 s, WER 11.43% (matches the
eval row), model muse-spark-open, fewshot True.

## Rollback

- `SUPERNOTE_LUNAROUTE_FEWSHOT=0` (or `lunaroute_fewshot = false` in the
  supernote config file) → single-message prompt, no examples.
- `SUPERNOTE_LUNAROUTE_VISION_MODEL=glm-5.3-vision` → previous model.

## Eval

`scripts/ocr_eval.py --engines reader` reproduces the wired payload
(`_reader_body` builds the same fewshot messages; model from the reader
default). The three example pages are part of the 24-page eval corpus and are
excluded from the wired comparison above (they would be repeated in their own
prompt).

## Services

Restarted after the change so the running daemons pick up the new default:
organizer (health 200, port 8766), service, ingest, enrich.

Tests: 774 passed, 17 skipped (new: tests/test_ocr_fewshot.py 3, reader
few-shot/rollback 2, ocr_eval reader engine 1, line corpus 7).
