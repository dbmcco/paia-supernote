# Page record

Card: `docs/essence-page-record.md` (accepted by Braydon, 30 Dec 2026).

Every Supernote page's text as a durable, versioned record: a Markdown file per
page in a local git repo, keyed by page id and content hash, a reading appended
whenever the ink changes.

## Where things live

- **The record (the files):** `~/supernote-record` — local git repo, no remote
  (paia-supernote is public). One folder per notebook: `_notebook.md` (order)
  and `<page id>.md` per page; `_unfiled/` for readings of pages no notebook holds.
- **The index:** `record.db` in the supernote state folder beside
  `supernote-state.db` (SQLite: `reading`, `page`, `notebook`). Rebuildable from
  the files: `page_record.load_record(root, db)`.
- **Code:** `src/paia_supernote/page_record.py` (Record, Reading, load_record),
  `src/paia_supernote/record_sync.py` (sync_notebook, import_page_state,
  commit_record, CLI), `reader.transcribe_pages` / `reader.vision_model_name`.
- **Nightly job:** launchd `com.paia.supernote.record`, 02:00 daily, cap 60 pages,
  plist `scripts/paia-supernote-record.plist`, logs under the paia-supernote
  logs folder (`record.stdout.log`, `record.stderr.log`).

## Run it

```
cd ~/projects/experiments/paia-supernote
.venv/bin/python -m paia_supernote.record_sync --cap 60
.venv/bin/python -m paia_supernote.record_sync --notebook Quick --cap 5
```

`--cap 0` observes the notebooks and reads nothing. Each run exports the tree
and commits in `~/supernote-record` only when something changed.

## Facts learned

- Supernote page ids are not unique: a duplicated page keeps its id (Zettle has
  one id twice, same ink), and PKM and Zettle share two ids (one same ink, one
  diverged). So a spot is (notebook, page id) and a reading is (page id, hash).
- A copy in two notebooks reads the same ink once; a move carries its text.

## Where to read it

- organizer page view: open a page, the text is under the page with who read it
  and when (GET /api/notebooks/{nb}/pages/{id}/text); unread ink says "Not read yet"
- the files: any editor, grep, git log under ~/supernote-record
- workbench notebooks.text: reads the record through `supernote --json record notebook <nb>` (switched 30 Dec 2026 21:05 ET)
- agent CLI verbs (6704896): `supernote record status|search|show|notebook`, local index only
- chat: agents grep the files; no dedicated search verb yet

## State, 30 Dec 2026 12:50 ET

27 notebooks, 681 pages, 238 readings, 487 unread. Fully read: Quick, Navicyte,
LFW, Dev, Product, Methods, Technology, Aberdeen, PwC (and Mgmt, Synth).
Biggest unread: Zettle 107, Oracle 98, Oracle(1) 79, PKM 78, Meetings 35, Personal 34.

## Not done yet

- The ingest daemon still OCRs into `page_state`; it does not write the record.
- Folio search, a re-read pass with a better model.
- The record repo is local only.

## State, 30 Dec 2026 21:08 ET

26 notebooks, 681 pages: 194 read by the current hash, 238 readings kept, 487
unread. `supernote record status` is the live number: the old 27 was a count
before one notebook left the record.

## State, 31 Dec 2026 09:13 ET

26 notebooks, 681 pages: 254 read by the current hash, 298 readings kept
(`supernote record status` is the live number).

OCR baseline — first scored eval on owner-corrected truth
(`docs/ocr-eval-2026-12.md`): 24 pages across 11 notebooks, engine glm
(the reader default, glm-5.3-vision via the lunaroute gateway) mean WER
35.96%, mean CER 19.18%, strict WER 36.67%, errors 0/24. Worst pages:
Dev-p38 78.95%, Aberdeen-p04 72.00%, Dev-p00 60.00%, Product-p05 58.33%,
Synth-p14 50.00%. Best: PwC-p00 7.14%, Technology-p01 11.43%,
Methods-p01 11.76%, Quick-p00 12.28%. The old gate line (mean WER <= 10%,
no class > 25%) is far away — the current reader misreads about a third of
words on handwriting. Next: compare engines (local qwen3-vl:8b, luna) and
test image prep / prompt changes against this corpus.
