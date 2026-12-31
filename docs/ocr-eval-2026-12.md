# Supernote OCR gate eval - glm

- Date: 2026-12-31 09:13-0500
- Pages: 24 | Engines: glm
- Prompt hash: 3c6c4f63c665 (TRANSCRIPTION_PROMPT in `ocr_contract.py`)
- Gate: mean WER <= 10.00%, no class > 25.00%, local within +5.00% of luna (normalized WER; strict WER reported alongside)

## glm: mean WER 35.96%, mean CER 19.18%, strict WER 36.67%, errors 0/24

## Per-page results (normalized WER / CER)

| page | class | glm WER | glm CER |
|---|---|---|---|
| Aberdeen-p04 | untagged | 72.00% | 33.97% |
| Dev-p00 | untagged | 60.00% | 24.44% |
| Dev-p10 | untagged | 40.43% | 23.44% |
| Dev-p19 | untagged | 37.14% | 20.43% |
| Dev-p29 | untagged | 41.18% | 34.41% |
| Dev-p38 | untagged | 78.95% | 36.36% |
| Dev-p46 | untagged | 43.90% | 21.05% |
| LFW-p01 | untagged | 42.86% | 22.06% |
| LFW-p06 | untagged | 39.62% | 16.00% |
| Methods-p01 | untagged | 11.76% | 1.84% |
| Methods-p08 | untagged | 39.44% | 19.03% |
| Mgmt-p00 | untagged | 42.99% | 17.67% |
| Navicyte-p00 | untagged | 25.71% | 7.43% |
| Navicyte-p06 | untagged | 13.04% | 8.16% |
| Product-p01 | untagged | 35.85% | 26.35% |
| Product-p05 | untagged | 58.33% | 43.61% |
| PwC-p00 | untagged | 7.14% | 7.61% |
| Quick-p00 | untagged | 12.28% | 12.73% |
| Quick-p07 | untagged | 18.92% | 12.95% |
| Quick-p13 | untagged | 30.36% | 23.40% |
| Synth-p00 | untagged | 26.19% | 10.39% |
| Synth-p14 | untagged | 50.00% | 20.56% |
| Technology-p01 | untagged | 11.43% | 6.58% |
| Technology-p04 | untagged | 23.40% | 9.79% |

## glm per-class mean WER

| class | mean WER |
|---|---|
| untagged | 35.96% |

