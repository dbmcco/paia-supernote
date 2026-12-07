# The uploader deletes his notebook before the new copy is in place (Claude's brief, 7 Dec)

Found this morning by the intent-command agent (`~/projects/personal/intent-command-v2/BRIEF-supernote-monday.md`, change 064). `uploader.py`'s upload path deletes the cloud notebook **before** the finish call that links the new file. At 05:58 a finish failed with `403 CSRF_TOKEN_EXPIRED`, and the cloud was left with **no Mgmt.note at all**. It was restored from the service's own backup. Any expired token or killed process at that moment loses his notebook in the cloud. That's his real data.

1. **Fix the order at the root:** upload and finish the new file first, verify it, and only then remove the old one. If the cloud API can't hold two files of one name, upload under a temporary name, verify it, then swap. Whatever the API allows, at no point should the cloud hold zero copies. Refresh the CSRF token before the finish call, not after a 403.
2. **Test it first:** a test where finish fails after upload must leave the old notebook in the cloud. Use the existing contract tests (`tests/integration/test_cloud_change_contract.py` in the review copy shows the shape).
3. **Second finding to check:** the append's rewrite shrank Mgmt.note from 13.8 MB to 3.6 MB with every page hash identical. Find out what the serializer drops. If it's anything he'd see on the device (templates, links, layers, handwriting-recognition data), that's data loss too. Fix it the same way.
- Keep the backups as they are. Don't touch his notebooks beyond what the tests need; use a test notebook for live checks.

Report at the end of this file, ending with the standalone line: UPLOAD SAFE

## Report (7 Dec, Avery)

**Landed on `main` (`a59ceca..e132776`), pushed, up to date with origin.**

**1. Upload order — fixed at the root (`b844ef3`).** A replace now stages the new bytes under
`<stem>.paia-uploading.note` while the old copy stays, reads the staged copy back and requires it to match the local
file, and only then deletes the old copy and renames the staged one into place (`POST /api/file/rename {newName, id}`,
the shape the cloud SPA sends, read from its bundle). A failure before the swap leaves the old notebook untouched; one
between delete and rename leaves the verified staged copy, which the next run discards by age (younger than ten
minutes = another process's upload in flight, left alone and refused). E0310 with the old copy already byte-identical
uploads nothing. Live on a probe notebook, twice: create and replace clean, one copy, bytes read back equal.

**The 403 was a second cause, found while probing (`b844ef3`).** The cloud rotates the XSRF token on *every request*
from any client on the shared session — the three daemons plus any CLI run — so the cookie the old code sent was stale
by `finish`, and its retry reloaded the page and re-sent that same stale cookie. Measured: one token reused across 20
calls, 0 and 12 OK; a fresh `GET /api/csrf` token in the same breath as each call, 20/20. `_api_call` now does that,
with a bounded retry on 403. The cloud-api lock makes the pair atomic against the other daemons in production.

**2. Serializer shrink — fixed the same way (`383d11a`).** Measured on the 05:58 backup: `TOTALPATH` (2.72 MB, his
strokes) was never lost — supernotelib keeps it in memory and writes it back. What every rewrite dropped on pages 5–7
was `RECOGNFILE` 139 KB, `RECOGNTEXT` 26 KB and `IDTABLE` 10 KB, with the status flags forced to 0. The other ~10 MB
of the 13.8 → 3.3 MB shrink is unreferenced bytes the device never compacts; dropping those is harmless. Page hashes
matched because they cover bitmaps only. New `notebook_serializer.py` writes all four sections back at fresh offsets;
append, page move, remove and reorder all go through it. On the real backup: all 7 existing pages byte-identical in
every section after the rewrite, 3.49 MB. Fixture: `tests/fixtures/synthetic-notebook.note`, structure only, markers
for content.

**Tests:** `tests/test_uploader.py` 62, writer/ops/reorder 22, whole suite 620 passed / 17 skipped. Integration:
`test_cloud_change_contract.py::test_ocr_spy_runs_only_for_new_or_content_updated_pages` fails on clean `main` too
(reproduced with my changes stashed) — not mine, by name. Live probes: `tests/test_uploader_live.py` (opt-in,
`SN_LIVE_PROBE=1`, probe notebook only, cleans up after itself).

**Stuck / not done:**
- **The four daemons still run the old code** (`service`, `enrich`, `organizer`, `ingest`, up 3–4 days, editable
  install). The CLI `append` is a fresh process and already on the fix. I did not restart them: their plists were
  "moved-to-daemon" and the restart runbook the root AGENTS.md points at isn't where it says. Restart at a quiet
  moment with the cloud-api lock free; until then the organizer's write routes keep the delete-first path.
- **`Mgmt_CONFLICT_20261207072326524.note` is in his root folder and it matters.** The cloud's `Mgmt.note` is now
  the tablet's copy (15.36 MB, 7 pages, the newer id); the recovery's 8-page upload with the Monday page is the one
  parked as the CONFLICT copy (3.6 MB). The tablet pushed its own copy over the 06:23 restore. **Today's Monday page is
  not in `Mgmt.note`.** The conflict guard refuses every Mgmt.note upload until it's resolved. Which copy is canonical
  and whether to re-append the page is his call; I deleted nothing of his.
- **One unexplained conflict in eight live replaces**, under the old code's token churn; not reproduced since (seven
  clean, including after a 3-minute sit for the tablet to sync). The guard fails closed and now says which copy holds
  the new bytes and how to finish the swap.

**Tried and left alone:** two-upload swap (works, but leaves B sharing the staging S3 object on every replace; unknown
what emptying the recycle bin does to it); `tasks_sync._replace_all_pages` still clears recognition — correct, it
replaces every page of the agent-owned tasks notebook. Worth his eyes on the tablet after the next append: a handwritten
page's strokes still editable, search still finding recognized text.

Nothing outward, no spend, none of his notebooks written; probe files cleaned, `/tmp` artifacts disposable.

UPLOAD SAFE
