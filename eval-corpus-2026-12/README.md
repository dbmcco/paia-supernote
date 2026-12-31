# OCR eval corpus — December 2026 (24 pages from the live page record)

Built 30 Dec 2026 21:35 ET by the record wake, from pages already read by the
record (record.db, 30 Dec 21:00 state). 24 rendered pages across 11 notebooks,
picked for text content and spread through each notebook's page order.

Layout:
- `<Notebook>-p<NN>.png` — rendered pages (zero-based page index in the name)
- `truth-drafts/<name>.txt` — the current reader's transcript
  (`glm-5.3-vision`, the supernote reader default), the starting draft
- `truth/<name>.txt` — placeholder; replace with the corrected transcript
- `raw/glm/<name>.json` — the same draft cached for the eval script (seconds,
  no re-call while the prompt hash matches)
- `sources.tsv` — name, notebook, page, page_id, page_hash, draft chars

## To finish the set (owner eyes, ~15-30 min)

1. For each page: open the PNG next to `truth-drafts/<name>.txt`, fix every
   transcription error against what you actually wrote, save the corrected text
   as `truth/<name>.txt` (overwrite the placeholder).
   - Keep your own line breaks as written.
   - Things you could not read yourself: write `[illegible]`.
2. Optional: tag writing style in `manifest.tsv`, one line per page:
   `<name>\t<class>` with class one of `normal | rushed | faint | cursive | numbers`.

## Run the measurement (one command, no model call while raw/glm is cached)

    .venv/bin/python scripts/ocr_eval.py --engines glm --pages eval-corpus-2026-12 --report docs/ocr-eval-2026-12.md

Add engines: `--engines local,luna,glm` (local = qwen3-vl:8b on Ollama;
luna = AtlasCloud openai/gpt-5.6-luna, paid; glm = the reader default via the
model gateway). A page with placeholder truth scores nonsense — the set is
only meaningful after step 1.
