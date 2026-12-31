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
