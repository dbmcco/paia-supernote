# Line-level HTR pilot — TrOCR fine-tune on the 24-page corpus (31 Dec 2026)

Goal (docs/htr-line-plan.md): does a line-level handwriting recogniser fine-tuned
on Braydon's own lines beat the whole-page VLM few-shot (26.55% WER on the full
24 pages; 23.04% on the 6 holdout pages)?

## Data

eval-corpus-2026-12/lines: 275 line pairs (207 train / 68 eval on 6 holdout
pages: Dev-p00, Aberdeen-p04, Navicyte-p00, Quick-p07, Technology-p04,
Product-p05), built by scripts/line_corpus.py from 24 corrected pages (ink-band
segmentation, DP band-to-draft-line alignment, word alignment of the draft to
the owner truth so labels are truth-only). Lines are cropped PNGs, 500-1200px
wide; Dev-p00 L00 reads "I like having 5-10+ Tmux".

## Model and training

microsoft/trocr-base-handwritten (334M), full fine-tune, MPS, AdamW, batch 8,
12 epochs, **lr 1e-5** (lr 5e-5 collapses generation after one epoch: line CER
93%). ~30 s/epoch; train loss falls to 0.012 by epoch 12 (memorised the 207
lines). Best checkpoint by eval line CER: epoch 10.
No dataset augmentation, square 384x384 processor resize (standard TrOCR).

## Results (6 holdout pages, 68 lines)

| model | line CER | page WER (joined lines) |
|---|---:|---:|
| TrOCR-base zero-shot | 32.58% | 55.71% |
| TrOCR-base fine-tuned on 207 lines (best ep. 10) | 28.22% | 51.43% |
| **VLM muse-spark-open 3-shot (reader reference)** | **9.07%** | **23.04%** |
| VLM glm-5.4 zero-shot | 8.08% | 23.10% |
| VLM glm-5.3-vision (old default) | 20.58% | 43.06% |

Per page (fine-tuned TrOCR page WER): Aberdeen-p04 52.0%, Dev-p00 49.2%,
Navicyte-p00 57.1%, Product-p05 43.8%, Quick-p07 55.4%, Technology-p04 51.1%.

## Reading

The line HTR fine-tune learned something (line CER 32.6 -> 28.2, page WER
55.7 -> 51.4) but overfit almost immediately, and with 207 training lines it is
nowhere near the whole-page VLM (23.0% page WER, 9.1% line CER). The line-level
track is data-starved: a personal handwriting model needs many hundreds to
thousands of corrected lines; the 24-page corpus cannot supply that. The
whole-page VLM with examples is the reader that works. If the HTR track
continues, the next step is data: draft the remaining record pages with the best
VLM, correct a larger sample, and grow the line corpus before trying again.
