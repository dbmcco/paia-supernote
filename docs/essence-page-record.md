# Essence: page record
Accepted: Braydon, 2026-12-30

## Asked
- "start OCR'ing the pages and keeping a version controlled record in the backend"
- "not from what we have, but from an ideal end state"
- the ideal he said yes to: complete, current, versioned, owned, queryable, honest, cheap
- the record files are the truth and the database is an index

## Does
Keeps every Supernote page's text as a record that cannot be lost: a Markdown file per page in git, keyed by page id and content hash, a new reading appended whenever the ink changes.

## Maths
- identity: a page is its page id and its ink is a content hash, so a reading belongs to (page id, hash) and never to a page number
- facts and views: a reading is appended and never edited; the page's text now is the newest reading of its current hash
- one-way authority: ink to record; nothing ever writes text back into a note
- cost per revision: the vision read happens once per (page, hash), and reorder, move, rename and polling cost nothing
- labelled reader: a reading names its model and its time, so two readings disagree in the open

## Blocks
- have sn-reader: SupernoteReader.read_pages_resilient renders a page and the vision model says what it says
- have sn-ledger: cloud_change_ledger holds notebook snapshots and page revisions by page id and content hash
- have sn-uploader: SupernoteUploader.download_notebook returns a note's bytes over the cached cloud session
- make src/paia_supernote/page_record.py: readings appended by (notebook, page id, hash, model, at) and exported as one Markdown file per page (next: a re-read pass with a better model, and the organizer's page text)
- make src/paia_supernote/record_sync.py: the ledger's snapshots find unread hashes, read them under a cap, write the tree and commit (next: the nightly daemon and Folio search)

## Decides
- model page text: what the ink says; code never substitutes for it
- model better reading: which of two readings is closer, when someone asks
- code identity: page ids, content hashes, order, whether a page changed
- policy queue: which unread page is read next and how many a night
- person acceptance: this card and what ships

## Language
Python against the record's four verbs, unread(), has(page, hash), append(reading), export(), with the reader's one call for a page.

## Forbids
- writing text into a note
- editing or deleting a reading
- keying anything by page number
- reading a hash that already has a reading, unless a re-read is asked for
- code deciding what a page says
- the SQLite index being the only copy
- reading past the night's cap

## Example
```
for page in record.unread():      # (notebook, page id, content hash) with no reading yet
    text = read_page(page)        # the vision model says what the ink says
    record.append(page, text)     # appended, never overwritten
record.export()                   # one Markdown file per page, one git commit
```
