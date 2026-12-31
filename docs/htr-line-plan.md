# Plan — personal handwriting model, line-level track (31 Dec 2026)

Braydon, 10:45 ET: "Let's do it. Make a plan and make it happen." — the line
HTR track proposed after the VLM few-shot ladder (best whole-page WER 26.55%).

## Goal

Answer one question on the corrected 24-page corpus: does a line-level
handwriting recogniser fine-tuned on Braydon's own lines beat the 26.55% WER
of muse-spark-open 3-shot on the same pages? Not to ship an OCR yet.

## Steps

1. Line corpus (scripts/line_corpus.py) — from each corrected page:
   - ink-row bands from the PNG (threshold 170, gap 8, height >= 12);
   - DP-align bands to the reader draft's lines (muse-spark-open-fs3, whose
     line breaks follow the written lines; width vs character-count cost);
   - word-align the draft to the owner-corrected truth so each line carries
     truth words only (no model errors in the labels);
   - write <lines>/<page>/LNN.png + lines.tsv (page, line, image, text, chars, split).
2. Split: 18 train pages, 6 eval pages across notebooks (Dev-p00, Aberdeen-p04,
   Navicyte-p00, Quick-p07, Technology-p04, Product-p05); page-level WER from
   joined lines is the comparison metric.
3. Fine-tune microsoft/trocr-base-handwritten (TrOCR, line-level) in a separate
   venv (.venv-htr, torch MPS) on the train lines; evaluate line CER and joined
   page WER on the eval pages.
4. Compare against the VLM numbers restricted to the same 6 pages, then write
   the result into docs/ocr-eval-2026-12-lines.md and decide the next step
   (bigger line corpus, Kraken/Transkribus, or stay on the VLM).
