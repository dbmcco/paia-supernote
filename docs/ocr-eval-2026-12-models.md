# OCR model scan — December 2026 corpus (24 pages, corrected truth)

Date: 31 Dec 2026 09:40 ET (UTC-05:00). Same prompt (TRANSCRIPTION_PROMPT,
hash 3c6c4f63c665), same 24 PNGs, same truth as docs/ocr-eval-2026-12.md.
All models ride the local model-gateway lunaroute surface
(http://127.0.0.1:8792/p/lunaroute/v1), no paid provider.

| model | mean WER | mean CER | median s/page | slowest s | errors |
|---|---:|---:|---:|---:|---:|
| glm-5.4 | 30.02% | 16.37% | 2.6 | 10.5 | 0/24 |
| muse-spark-open | 30.35% | 16.05% | 21.1 | 50.4 | 0/24 |
| deepseek-4.1-flash | 30.48% | 17.69% | 1.2 | 4.0 | 0/24 |
| ergo | 30.58% | 15.26% | 6.6 | 12.8 | 0/24 |
| deepseek-4.1-flash-1214 | 31.74% | 18.01% | 1.6 | 3.6 | 0/24 |
| glm-5.3-vision (current reader default) | 35.96% | 19.18% | cached | - | 0/24 |

Notes:
- glm-5.4 and deepseek-4.1-flash(-1214) are reasoning models: a plain request
  burns all max_tokens (2048) in reasoning and returns empty content. The scan
  sends reasoning_effort: "none" (the gateway model metadata maps "off" to
  "none" for glm/ergo; deepseek-4.1-flash-1214 accepts "none" too). muse-spark-open
  also accepts "none".
- Raw replies cached under eval-corpus-2026-12/raw/<model>/<name>.json.
- Every candidate is ~5 points better than glm-5.3-vision but all sit near a
  third WER, far from the old 10% gate: changing the reader model alone does
  not fix handwriting misreads.
