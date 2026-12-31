# OCR quality ladder — December 2026 corpus (24 pages, corrected truth)

31 Dec 2026, ~10:15 ET (UTC-05:00). All calls on the local model-gateway
lunaroute surface (no paid provider). Same 24 PNGs, same owner-corrected
truth, same TRANSCRIPTION_PROMPT (hash 3c6c4f63c665) unless noted.

Metrics: WER and CER from scripts/ocr_eval.py normalization (punctuation
stripped, whitespace collapsed); "content WER" = WER over alphanumeric
tokens only, which drops arrows/bullets/symbols (they are a big chunk of the
raw WER swings).

Baseline — glm-5.3-vision (the current reader default): WER 35.96%,
content 37.50%, CER 19.18%.

| configuration | WER | content WER | CER | note |
|---|---:|---:|---:|---|
| **glm-5.4 merge of muse-spark-open 2-shot + deepseek-4.1-flash 2-shot** | **26.60%** | **20.95%** | 13.37% | judge sees image + both drafts, returns the final text |
| **muse-spark-open + 2-shot** | **26.99%** | **21.50%** | 13.66% | 2 prior corrected pages as user/assistant turns |
| deepseek-4.1-flash + 2-shot | 27.42% | 22.56% | 14.31% | |
| muse-spark-open 2-shot + proofread pass | 27.56% | 22.22% | 13.18% | second look by the same model; no gain |
| ergo, reasoning high | 28.52% | 24.58% | - | 1 page empty |
| glm-5.4 + 2-shot | 28.98% | 24.76% | 14.65% | |
| glm-5.4 + 4-shot | 29.64% | 24.76% | 14.87% | more examples did not help |
| glm-5.4 + proofread pass | 29.83% | 28.64% | 16.31% | no gain |
| glm-5.4, zero-shot | 30.02% | 28.76% | 16.37% | best single zero-shot model |
| muse-spark-open, zero-shot | 30.35% | 25.04% | 16.05% | |
| deepseek-4.1-flash, zero-shot | 30.48% | 25.91% | 17.69% | |
| ergo, zero-shot | 30.58% | 25.64% | 15.26% | |
| glm-5.4, reasoning high | 30.62% | 28.82% | 16.66% | thinking did not help |
| deepseek-4.1-flash-1214, zero-shot | 31.74% | 26.79% | 18.01% | |
| glm-5.4, 3 tiles (blank-band split) | 33.56% | 30.92% | 18.90% | worse |
| glm-5.4, 2x upscale | 34.31% | 31.26% | 20.33% | worse |
| glm-5.4, 2 tiles | 34.40% | 31.42% | 18.97% | worse |
| glm-5.3-vision (baseline) | 35.96% | 37.50% | 19.18% | |
| ergo + 2-shot | 91.16% | 86.40% | 62.46% | multi-image turn broke this model |

How the winning pieces work
- 2-shot: the request carries two prior pages as user (image) / assistant
  (corrected truth text) turns, then the target page. Examples for each run
  were the two zero-shot-best pages other than the target (Methods-p01,
  Quick-p07 for muse-spark-open and deepseek-4.1-flash; Methods-p01, Quick-p07
  for glm-5.4). Those example slopes are in truth/ now, so the setup is
  reproducible without holding back any corpus page.
- Merge: glm-5.4 (reasoning_effort none) receives the image plus the two
  2-shot drafts and returns the final corrected transcription.
- reasoning_effort: "none" is mandatory for glm-5.4, deepseek-4.1-flash(-1214)
  and accepted by muse-spark-open and ergo: without it the reasoning models
  spend the whole max_tokens thinking and return empty content.
- All raw replies are under eval-corpus-2026-12/raw/<configuration>/<page>.json.

Take: quality-first on lunaroute is muse-spark-open 2-shot (or the two-draft
merge, a point better) — roughly 9 points better than the current default and
about 15 points better on content WER. Still about one in five content words
wrong: the OCR is not fixed, just materially better.

## Example count and kind (muse-spark-open)

| examples | WER | content WER | CER |
|---|---:|---:|---:|
| 0 (zero-shot) | 30.35% | 25.04% | 16.05% |
| 2 best (Methods-p01, Quick-p07) | 26.99% | 21.50% | 13.66% |
| 3 best (Methods-p01, Quick-p07, LFW-p06) | 26.55% | 20.98% | 13.48% |
| 3 diverse (Methods-p01 list, Quick-p07 how-to, Dev-p00 prose) | 26.55% | 20.75% | 13.41% |
| 4 best | 27.54% | 22.03% | 14.07% |

Read: two or three examples capture the gain; a fourth adds nothing and can
hurt; mixing kinds (a list, a how-to page, a prose page) is as good as three
best and a hair better on content WER. On 24 pages the run-to-run spread is
about ±1 point, so 2 vs 3 is not a real difference. Examples are selected
per target by leaving the target out.

## Vision System One models — tested 31 Dec

- **djev** (vision, noul/choice only, ~0.35 s/call): with the page image it picked
  the lower-WER of two drafts on 7/8 pages first pass; over all 24 pages picking
  between muse-fs3 and deepseek-4.1-flash-fs2 gave mean WER 25.67-25.89% (two
  runs; muse-fs3 alone 26.55%, deepseek 27.42%). A 3-way pick adding
  glm-5.4-fewshot gave 25.88% - no better. Raw: raw/djev-pick-muse-fs3+deepseek-fs2/.
- **clairic-flash** (systemone_extract "fields"): not a transcriber. A full-page
  "transcription" field returned only the page title (WER 91-99% on 3 pages).
- **clef-flash**: max_request_bytes 128 KB - a full-page PNG in base64 exceeds it.
- Verdict: System One helps only as a cheap selector/gate (sub-1-point WER gain);
  it cannot read the page and is not a handwriting model.
