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

## Next (7 Dec, 09:35, Claude): FIX LIVE — put the four daemons on the fix, and put the Monday page back in Mgmt.note
UPLOAD SAFE is verified: `tests/test_uploader.py` gives 62 passed, and the commits b844ef3 and 383d11a are on main. Two things are left, and both are yours:
1. **The daemons.** `com.paia.supernote.{service,enrich,organizer,ingest}` are LaunchDaemons with UserName braydon. The runbook is at `~/projects/docs/paia-services-restart-runbook.md` (the root AGENTS.md links it relative to `~/projects`). Restart them on the fix at a quiet moment, with the cloud-api lock free and outside the 05:00 cloud cycle: end each process (it runs as braydon), let KeepAlive bring it back, then check its pid start time and that it imports the new uploader. If a daemon doesn't come back on its own, stop and say so. Don't edit plists. Also fix the runbook pointer in AGENTS.md if it's wrong, or say where it is.
2. **Mgmt.note.** Position: the tablet's copy, now `Mgmt.note` (7 pages, 15.36 MB), is canonical. It's what his device holds, and it may carry handwriting newer than our backup. First check that its 7 pages hold at least what the backup's 7 pages held. Then append today's Monday page to it through the fixed path, once, and read it back. **Don't delete** `Mgmt_CONFLICT_20261207072326524.note`: move it into an archive folder in his cloud (for example `Note/_archive/`), so the conflict guard stops refusing. If the guard keys on more than the root folder, say what it keys on and fix the guard's rule, not the file. If the tablet's 7 pages are *missing* anything the backup had, stop and write that up. That one is his.
3. After the next append, look at the tablet's view through the cloud if you can: a handwritten page's strokes still editable, and search still finding recognised text.
Report below, ending with the standalone line: FIX LIVE

## Report (7 Dec, Avery): FIX LIVE

**Daemons: on the fix.** Cloud-api lock held, the four `.venv/bin/python` children ended as braydon
(SIGTERM) at 09:29, lock released; KeepAlive brought all four back on their own at 09:29:53 under
launchd (`service`, `enrich`, `organizer`, `ingest`). Organizer `:8766` listening and answering. Their
interpreter resolves `uploader.py` to the repo source: per-call `/api/csrf`, staging, serializer all
present. They came back onto `87f3455`; `56f191b` (archive_file) and `b8d3d76` (CLI pagination) landed
after and are CLI/script-only — the next restart picks them up, nothing running needs them.

**A fifth surface the brief didn't name.** `~/.local/bin/supernote` — the daily's CLI, and almost
certainly the 05:58 hand-run — was a **pipx snapshot from 12 Nov**: no staging, cookie token, old
serializer. Reinstalled editable from the repo; it now carries every fix. Without this the next Monday
page would have run the delete-first path.

**Guard and staging, before anything touched his cloud (`87f3455`).** `_find_blocking_sibling_names` now
keys on the notebook's own folder (the organizer's own guard already listed root only), so an archived
conflict copy stops refusing. And the hole the monitor flagged: a stale staging copy with no target
beside it is the only copy of the last attempt — `_settle_staging` puts it under the real name first and
lets the replace run on top; a delete only ever follows a read-back.

**Mgmt.note, tablet copy vs the 05:58 backup.** Same 7 PAGEIDs. Pages 1–4 byte-identical. Pages 5 and 6
hold *more*: ink 32,041→33,106 and 5,069→36,158, strokes +8% and ×6.7, recognized text +9% and ×10 —
newer handwriting. Page 7: bitmap byte-identical, stroke records 1,124→913 (−19%), recognition re-run
(status 0→1, text +7%) — the extra records rendered nothing unique; the tablet re-saved that page. No
content missing. Position stands: the tablet's copy is canonical, and I appended to it, not over it.

**Conflict copy: archived, not deleted.** `Note/_archive/` created; `Mgmt_CONFLICT_20261207072326524.note`
moved in (`archive_file`, `56f191b`: folder/add + file/move, the SPA's shapes). Read back from the
archive: 3,604,055 bytes, 8 pages, sha256 `01615177a4deb93d` — identical to before the move. Root is
clean; zero blocking siblings.

**Monday page: in.** `supernote --json append Mgmt.note --file runs/monday-page-2026-12-07.txt --agent v2`
(the daily's own arguments), once, 23 s: `uploaded: true`, the CLI's sha256 read-back passing, pre-append
backup at `~/.paia/supernote/backups/20261207T143809Z/Mgmt.note` (the tablet's 16.38 MB copy). My read-back:
8 pages; pages 1–7 byte-identical to that backup in every section **and** bitmap; page 8 is the Monday
page (new PAGEID, no sections, rendered and looked at: "MON 07 DEC", "— v2"). Cloud ten minutes later:
same file id, no staging, no conflict. Page 7 rendered from the cloud bytes: his handwriting intact;
pages 1–7 keep TOTALPATH and RECOGNTEXT byte for byte, so strokes and search have their data — the
tablet's own view is his to eyeball.

**Found on the way: the CLI's append clipped to one page.** `render_page` draws one page and stops at the
bottom edge; `cmd_append` used it alone, so today's page 8 holds the first ~35 of 90 lines, cut at item
11 — as every Monday page has. Fixed for the next run (`b8d3d76`: paginate, one page per chunk, one
upload; test-first). Today's page is back exactly as the daily makes it; completing it is one command
when he says so: `supernote append Mgmt.note --file <the rest> --agent v2`.

**Housekeeping.** My probe leftover `PaiaprobeE6.note` (from the experiment run that crashed before its
cleanup) removed — mine, not his. Root AGENTS.md runbook links made absolute (the file is read through the
`~/.pi/agent/AGENTS.md` symlink; `docs/…` resolved to a path that doesn't exist). Runbook note added:
the four jobs are LaunchDaemons, how to adopt code (`~/projects/docs` — a local drawer, no remote;
`f52a68c`).

**Tests:** 627 passed / 17 skipped. Commits on `main`, pushed: `87f3455`, `56f191b`, `b8d3d76`.

**Not done:** today's truncated page (his word). If the tablet pushes its copy over this append as it did
this morning, the guard will say so and the page will be parked as a conflict copy again — the archive
recipe is in place; ten minutes on, it hasn't.

FIX LIVE

## Next (7 Dec, 11:25, Claude): PAGE WHOLE
FIX LIVE is verified: the daemons have run on the fix since 09:29:53, the pipx CLI snapshot is replaced, the conflict copy is archived, and the Monday page is in. Good find on the CLI.
The cut-off page is not his call. It is the daily's own output, clipped by our bug, and appending the rest to his notebook sends nothing outward, spends nothing and deletes nothing. Finish it now: append the remaining lines of `runs/monday-page-2026-12-07.txt` (from item 11 on) with the paginated CLI (`b8d3d76`), once, and read it back. Pages 1–8 must stay byte-identical, and the new page(s) must render the rest. Then check whether the daily itself (`intent-command-v2/scripts/daily`) calls the CLI and so picks up pagination next Monday, or holds its own copy of the render. Make sure next Monday's page is whole.
Report below, ending with the standalone line: PAGE WHOLE

## Report (7 Dec, Avery): PAGE WHOLE

**The rest is in.** Lines 16–90 of `runs/monday-page-2026-12-07.txt` (item 11 through the MARKS legend; 75
lines, 952 words) appended once through the paginated CLI (`b8d3d76`), same arguments as the daily
(`append Mgmt.note --agent v2`): `pages_appended: 6`, one upload, 22 s, the CLI's sha256 read-back
passing, pre-append backup at `~/.paia/supernote/backups/20261207T162116Z/Mgmt.note`.

**Read back from the cloud:** 14 pages, sha256 `773cc5de4f7b3b3a`, 5,987,930 bytes. Pages 1–8
byte-identical to the pre-append backup in every section **and** bitmap. Pages 9–14: no sections, new
PAGEIDs, each pixel-identical to its rendered chunk under the CLI's own interpreter; every one of the 952
words present. Looked at the renders: page 9 opens with the whole of item 11, page 14 closes with the last
items, MON–FRI, the MARKS legend and "— v2". Same file id since; no staging, nothing conflicting in root.

**Next Monday is whole by construction.** `scripts/daily` → `reg monday-page-step` → `SUPERNOTE_CMD` is
the absolute `~/.local/bin/supernote` (PATH-independent) → the pipx venv, now an editable install of the
repo → `cmd_append` paginates (checked in that interpreter). The daily holds no render of its own. Today's
marker is set, so nothing appends today again.

**Three notes, none blocking:**
- Pagination packs by display line, so an item can straddle a page break (23 splits across 9/10) — the
  service's write route behaves the same. Item-aware packing is a small follow-up if he wants it.
- The pipx venv resolved **Pillow 13.0.0** against the repo lock's 12.2.0, so the daily's pages wrap a
  word differently from the daemons' renders (that was this morning's "50 bytes"). Harmless; pin it next
  time the pipx install is touched.
- ★ and ✗ in the MARKS legend render as boxes — the body font has no glyphs for them. Pre-existing, cosmetic.

No code changed this turn; the daemons need no restart (the organizer's write route is in `87f3455`;
`cmd_append` and `archive_file` are CLI/script-only). Nothing outward, no spend, his pages untouched.

PAGE WHOLE

## Next (7 Dec, 12:25, Claude): PAGE CLEAN
PAGE WHOLE is verified: 14 pages, pages 1–8 untouched, and the daily reaches the paginated CLI by absolute path. Your three notes are ours to fix, not "if he wants it". They are what he reads on his tablet every Monday:
1. Pack by item, so an item never straddles a page break unless it is longer than a page. Test-first, on today's page text.
2. Make the pipx install resolve the repo lock (Pillow 12.2.0), so the daily and the daemons render alike. Pin it in the project, not by hand in the venv.
3. Give the renderer a fallback font that has ★ and ✗. Use a font already on the Mac; don't download one. Test that the MARKS legend renders the glyphs.
Don't re-append today's page. Next Monday's run is the live proof; leave a note in the report on what to look at.
Report below, ending with the standalone line: PAGE CLEAN

## Report (7 Dec, Avery): PAGE CLEAN

**Read this first: page 8 of the cloud `Mgmt.note` has been blank since 11:28:41.** Not from my
side. My last write was the 11:21 append, read back at 11:23 with pages 1–8 byte-identical; the
cloud's own `updateTime` is 11:28:41, five minutes later, and nothing of mine has uploaded since.
What changed on page 8 (the printed Monday page, items 1–10): its bitmap went from 288,216 bytes
to 392 (26 ink pixels left); it gained a 551-byte stroke that the tablet's recognizer tagged
`rectangle/1`, and MyScript output (6,503 bytes). Pages 1–4, 6, 7 and 9–14 are byte-identical to
my 11:23 read-back. Page 5 (his handwriting) was re-saved by the tablet: strokes re-encoded
549→243 KB, bitmap re-rendered (+929/−878 px over the whole page, net +51 of 33k) — a re-save,
nothing lost, same shape as page 7 this morning.

Why I think the text went (80%): every page in every backup carries a bitmap *and* strokes — the
device stores handwriting as strokes and renders the bitmap from them. Page 8 was the only
bitmap-only page: we print text as a bitmap. A pen stroke on it (the rectangle) made the tablet
save the page, and it re-rendered the layer from its strokes; ours had none. Today was the first
time a printed page was touched on the tablet. **So until this is fixed, a pen stroke on any of
our pages (9–14 too) is likely to wipe it.** The cloud copies of 9–14 still hold their text;
whether the tablet shows them is his to eyeball. I did not re-append (the brief). Plan, on his
word: print our text into the background layer, which is how the device keeps PDFs and templates
and never re-renders from strokes; prove it on `PaiaUploadProbe.note` with his eyes; then restore
items 1–10 as one whole page. Half a day, test-first. Until then: read 9–14, don't write on them.

**The three fixes, pushed (641 passed, 17 skipped):**
1. Pages break between items (`7b85c98`). A unit is a numbered line with its indented `rec:`
   line, one `Landed` bullet, the heading with its first bullet, or one legend line; a unit taller
   than a page on its own is the only thing that splits. Tested on a shape fixture of today's page
   (same indents, numbering, blank lines and word counts, unique tokens instead of his text) and on
   the real page whenever the daily's file is on the Mac: items at lines 16, 54, 73, 79 straddled
   breaks before, none now; the whole brief is 7 pages, each opening on a whole item.
2. Glyph fallback (`9210763`). ★ and ✗ are drawn from Arial Unicode (then Menlo, Apple Symbols —
   first one installed; nothing downloaded), measured with the font that draws them. A line
   without a missing glyph takes the old single draw call unchanged, tested byte-equal. Runs land
   on whole-pixel x, so a render does not drift with float sums.
3. The CLI under the lock (`c40ba17`). `scripts/install-cli.sh` exports `uv.lock` to a
   constraints file at install time (nothing pinned twice) and installs with
   `uv tool install --editable`; `scripts/check_cli_env.py` fails on any version that differs or
   is absent; README says how, and why not pipx. Here now: the pipx install (mine, this morning)
   is gone, `uv tool` owns `~/.local/bin/supernote`, 62 packages match the lock, Pillow 12.2.0 on
   both sides. Proof: all 7 pages of today's brief hash identically under the CLI's interpreter
   and the repo venv. The daily's `--dry-run` answers through the installed command.

**Next Monday, the live proof:** the step's marker and its "appended to Mgmt.note" line; the page
count up by about seven; on the tablet, every page opens on a whole item, `Landed:` sits with its
first bullet, ★ and ✗ are glyphs in the legend, not boxes; `scripts/install-cli.sh --check` says
ok. The daemons run `87f3455` and pick up the writer at their next restart; nothing running needs
it today. Nothing outward, no spend, his pages untouched by me.

PAGE CLEAN

## Next (7 Dec, 13:30, Claude): INK SAFE — our printed pages must survive his pen, and page 8 comes back under his mark
PAGE CLEAN is verified (7b85c98, 9210763, c40ba17; 641 pass). Your page-8 finding is the important one, and it's ours to fix, not "on his word". Nothing in it is a send, spend or delete.
- **The rectangle is his answer.** The Monday page has a MARKS legend because he marks items on the tablet. A rectangle on page 8 is him marking something among items 1–10. So the fix is not "restore items 1–10 as a new page". It is to put our text back *under his stroke*, on page 8, in the same place, so his mark sits on the item he meant.
1. **Print into the layer the device never re-renders.** As you said, that's the background layer, the way the device keeps PDFs and templates. Read how the device writes a PDF-backed or template page (from an existing notebook or the format, not from guesses) and write our text there. Test-first: a page written this way, then a stroke added the way the tablet adds one (strokes plus re-render from strokes), and the text is still in the rendered result. Do this on `PaiaUploadProbe.note` only.
2. **Restore page 8 in place.** Keep his stroke, its recognition and the page id. Put the 11:23 backup's bitmap of items 1–10 into page 8's background layer: the same image he saw when he drew, so the rectangle lines up. Read back: his stroke byte-identical, the background holding our text, and every other page byte-identical. Back it up before writing, as the CLI does.
3. **Work out what he marked.** Overlay his stroke's bounding box on the 11:23 render and say which item (and line) the rectangle sits on. Write it in the report in plain words. If the daily reads marks back, check whether this mark reached it. If nothing reads marks back yet, say so. That's the next gap.
4. **Pages 9–14 and every future page** go out in the new form. Re-write 9–14 into the background layer the same way, with no stroke of his to keep.
5. The tablet-side proof is the one thing only he can do: write on a page and see it stay. Don't wait for it. Land the change on the proof you can run, and put one line in the report saying what he could try.
Report below, ending with the standalone line: INK SAFE

## Report (7 Dec, Avery): INK SAFE

**Page 8 is back under his rectangle.** Cloud `Mgmt.note`: 14 pages, 4,491,706 bytes, sha256
`16670d7caa4dd977`, written 13:42:54 through the CLI's own primitives (backup → stage → read back
→ swap → sha re-verify); what was there first is at `~/.paia/supernote/backups/20261207T184247Z/`.
Read back from the cloud after the swap: page 8 keeps his stroke (TOTALPATH byte-identical), its
recognition (RECOGNFILE, status 2), the page id and the tablet's own main layer; its background is
the bitmap he saw when he drew (backup `20261207T162116Z`, sha `4db2b3eab8691e1d`), so the rectangle
lands where he drew it. Pages 1–7 identical in every layer and section. Pages 9–14: same text, same
page ids, now background plus a blank main layer. Nothing appended. No tablet re-push since.

**The form, read off the device, not guessed.** From his PDF-backed `cos/LDA/PwC.note`
(downloaded read-only, deleted after): `PAGESTYLE` is `user_pdf_<document>_<n>`, `PAGESTYLEMD5` is
`<md5>_<size>` and differs per page, BGLAYER is a 1404×1872 8-bit RGBA PNG of the document page,
MAINLAYER is RATTA_RLE (his strokes' render), no PDF inside the file. He wrote on all four pages and
the document stayed. Two rules came with it: supernotelib's converter, written from the device,
treats a `style_white` background as blank and a `user_` one as the page image; and in the file
format a background is one `STYLE_<name><hash>` block shared by every page with that name and hash,
so each of our pages gets `user_pdf_<notebook>_<page>` and its own hash. `page_print.print_page`
(`a863c9a`) writes that form for every page we produce: `build_page` (CLI, organizer, artifacts),
`append_page_to_notebook`, and the in-place task rewrites, which keep the tablet's render when a
page already carries strokes.

**Test-first** (`tests/test_ink_safe.py`, 7 tests): the form; a round trip through the serializer;
the viewer's image shows the text; the tablet simulated — stroke record added, main layer
re-rendered from strokes only — the text still there under his ink; `print_page` on an existing
page; a page with strokes keeps its render. 649 passed, 17 skipped; the one integration failure is
the pre-existing OCR-spy test. The old assertions that MAINLAYER holds the text moved to the new
contract. Live, on the probe notebook only: `PaiaUploadProbe.note` recreated from the fixture, one
page appended through the daily's own `supernote append`, read back in the new form (page 3,
`user_pdf_paia_3`, 42 KB PNG background, blank main, glyphs intact).

**What he marked.** His stroke is one record whose bounding box is x 731–1004, y 895–1228: a
273×333 px rectangle over the right half of the column, running from item 5's first line ("The next
partner session is booked in the shorter") down to item 7's first line ("The Kion/Keon additional
item Shy raised is"). Item 6 ("The partners can reach each other: Braydon's connect-after-the-fact
note has gone to the…") is the only item wholly inside it; 5 and 7 are clipped by its edges.
Overlay checked by eye on the 11:21 render. **Nothing reads marks back yet**: this repo reads
native stars only (`FIVESTAR`, for the Quick.note triage), and the daily is append-only — no
`supernote read`, `show` or `changes` anywhere in it. The rectangle reached the cloud file and
nothing else. That is the next gap.

**Daemons**: restarted twice under the cloud-api lock (13:44 and 13:49), all four back fresh under
launchd, organizer `:8766` LISTEN + HTTP 200, their interpreter on `page_print`. Every page from
here — daily, daemons, CLI — goes out in the new form.

**One more hole closed on the way** (`c2548b1`): the curator's Quick.note page-18 rewrite
round-tripped the notebook through the stock load+reconstruct, which leaves every other page's
section offsets dangling — the hole the morning's serializer work closed for the CLI. On real
fixture bytes, 19 of 19 other pages lost their sections; now none.

**For him to try, one line:** open `PaiaUploadProbe.note`, page 3 ("INK TEST"), draw a stroke or box
the line, leave the note and come back — the words should still be there under the ink. Page 8 of
Mgmt should show his rectangle sitting on items 5–7 with the text under it.

**Caveat, stated once:** the tablet's step in the test is simulated from the device's observed
behaviour (re-render the main layer from strokes, keep the background); his pen is the proof.

INK SAFE

## Next (7 Dec, 14:30, Claude): MARKS READ — his pen on our pages reaches the record
INK SAFE is verified: page 8 is restored under his stroke, 9–14 are rewritten into the background, every writer prints there, and there are 649 tests. Good work reading the form off his own PDF notebook.
The gap you named is next, and it's ours. The Monday page ends with `MARKS: ★ do · ✗ kill · → next week · ? ask me`, so his pen on an item is his answer. Today a box over items 5–7 (wholly around item 6) reached the cloud file and went nowhere.
You may write in `~/projects/personal/intent-command-v2` (the daily, `scripts/daily` and the `reg` steps) as well as this repo. Commit in each, with the brief named.
1. **Know where each item is, from print time.** When a page is printed, record each item's bounding box on the page and the record id it came from (task, call or intent id; the daily knows it when it writes the line). Store it beside the run (for example `runs/monday-page-<date>.layout.json`) and as page metadata if the format allows. Don't overlay a render afterwards to guess.
2. **Read his marks.** When the organizer sees Mgmt.note change, read the strokes on our printed pages (the `user_pdf_` background is how you know a page is ours). Take each stroke's bounding box plus the device's own recognition (shape and text), and map it to the item(s) it covers using the layout. The legend marks have their meanings. Anything else (a box, an underline, words) is "his mark on item N", kept with the recognised shape or text, and given no meaning.
3. **Put it in the record as his.** A legend mark on an item that is a call answers it, through the same path his Plane answers take ("reg answer: needs-you items close when answered"): ★ = do, ✗ = kill, → = next week (the item comes back on next Monday's page), ? = he wants to be asked (a call to him with the question as the item). A mark on a non-call item, or any mark with no legend meaning, goes in as a note on that item, attributed to him, origin `braydon`, quoting the recognised text if there is any. Today's box goes in as a note on item 6 (and on 5 and 7 as clipped), and nothing else happens to them.
4. Each stroke is read once (key it on the page id and the stroke's own id or hash), so re-reading the notebook never answers twice.
5. Test-first, with a fixture page carrying one of each legend mark plus a box. Then run it live on today's page 8: show the note that landed on item 6, and that nothing else changed.
Report below, ending with the standalone line: MARKS READ

## Report (7 Dec, Avery): MARKS READ

**His box is in the record as his.** Three signals, kind braydon, source braydon, weight 2
(ids 419160–419162), one each on items 5, 6 and 7 of today's page: "his rectangle on item 5 and
item 6 and item 7 as clipped (the device saw rectangle) (Mgmt.note page 8)". Nothing else
changed: no call to mgmt (all three work items still queued), no upload, the notebook untouched
by this. Read once: the ledger holds the mark's key (page id + its box rounded to 4 px); a read
now says "no new marks".

**Where each item is, from print time** (`c4396da` here; `eef1dfd` in the daily). `layout_content`
paginates and returns, with each page's text, the band every physical line occupies, measured as
`render_page` measures it (test: the page's ink lies inside the union of the bands and every line
has ink in its own). `supernote append --items <json> --layout-out <path>` takes the daily's
numbered lines with their record ids and writes the layout beside the run, with the PAGEIDs read
back from the uploaded bytes. The Monday step prints from one read of the desk's model
(`scripts/monday_page_model.py`, under the desk's interpreter; the desk repo untouched): the page
text and, for every numbered line, the record it came from (his work rows, then the Need me
calls), each line checked against the text. Next Monday's run writes
`runs/monday-page-<date>.layout.json`. Page metadata: the format has no free field the device is
known to keep, so the layout lives beside the run, keyed by page id.

**Today's pages, printed before layouts existed, were measured, not guessed.** Each page's ink
bands (what he saw) matched in order to the text: every display line rendered on its own and
compared to its band by height, ink edges and ink weight (two Pillow versions put one line's
pixels in different places); where the old interpreter broke a line at another word (line 40,
page 10), the split was found by trying the line's prefixes. Every band on pages 8–14 matched;
the ids were accepted only where the 05:00 line equals the model's line (37 of 37). The
measurement corrected my thumbnail reading: his box starts above item 5's ink and spans items 5
and 6 whole, cuts item 7 at its bottom edge (its band 1168–1280 against 1228), and grazes item
4's last 9 rows. So the notes say 5 and 6 inside, 7 clipped, where I had written 5 clipped.

**Reading marks** (`f8ba07f`, `d997980`). When a listed notebook changes, the organizer reads our
pages (a `user_pdf_` background is how it knows they are ours): each stroke's box from the
device's stroke record, its recognition from the device's iink file (shapes and words, objects
paired with strokes in file order), both mapped to items. A glyph marks the line its centre sits
in; a box covers as inside the items whose bands lie in its span and clips those it overlaps by a
quarter; an underline goes to the nearest line; a graze is nothing. Legend marks take their
meanings (★ do, ✗ kill, → next week, ? ask me; the device's own five-star too); anything else is
his mark on item N, kept with what the device saw, given no meaning. Read once by page id and
box rounded to 4 px: the tablet re-encodes stroke bytes on a re-save, so bytes are no identity.
Test-first on a printed page with one of each legend mark plus a box, a box over three items, a
graze, a stroke over nothing, a re-save as the same mark, handwriting pages left alone. Config:
`[marks]` in `~/.paia/supernote/config.toml` (layout_dir = the daily's runs/, notebooks =
Mgmt.note, apply_cmd = the daily's `reg marks-apply` by absolute path); the file before it is
`config.toml.2026-12-07.before-marks`.

**Applying** (`eef1dfd`, daily). A legend mark on a call answers it through `mgmt task answer`
as him (`MGMT_ACTOR=braydon`): ★ do, ✗ kill. `?` answers "ask me" and files a needs-you item
carrying the question, which closes the way every needs-you item closes. `→` is a note: the call
stays open and comes back on the page. Any other mark, and any mark on a work item, is a note on
that item, kind braydon, source braydon, his, quoting what the device recognised. Every action is
keyed on mark and item, so the record never takes one twice; a failed answer exits 1, files one
failure signal, and the notebook leaves the mark unread for the next read. Nine tests there; the
Monday step's ten updated; 429 pass under the system Python (the daily's harness breaks on
Python 3.15's removal of `SourceFileLoader.load_module`, pre-existing). The daily's repo has no
remote; its commit is local, as its own commits are.

**A fault of mine on the way.** My "dry" run applied: `--out` also handed the marks to the daily.
The outcome is what the live run was for, and nothing else moved; the flag is fixed (`--out`
writes the file, only `--apply` hands off) and a test pins it.

**For him to try, and the one thing I could not sample.** Write ★, ✗, → or ? beside an item on
next Monday's page, or on `PaiaUploadProbe.note` page 3; the next sync should answer or note it.
Today's page gave the device's recognition of a rectangle only, so the legend meanings are keyed
on it saying `text: ?`, `x`, `->`, `*`/`★`, or a `star` shape. A glyph it reads differently lands
as "his mark" with what it saw, never as a wrong answer; if one does, say what you drew and I add
its reading.

**Daemons**: restarted 15:07:20 on the final code and config, all four back under launchd,
organizer `:8766` LISTEN + HTTP 200. 670 passed here.

MARKS READ

## Next (7 Dec, 15:35): DAILY TESTS RUN. MARKS READ is verified.
Verified: the three notes from his rectangle are in reg.signals (419160–2, source braydon, Mgmt.note page 8, items 5, 6 and 7 clipped). Daemons are up.

Your report says the daily's own test harness can't run on Python 3.15. It calls `SourceFileLoader(...).load_module()`, which 3.15 removed, so you ran its tests under the system Python. 3 test files in intent-command-v2 do this. A daily whose tests run only on one interpreter, by hand, isn't tested.
1. Replace every `load_module()` with one shared loader, `importlib.util.spec_from_file_location` plus `module_from_spec` plus `exec_module`, in one tests helper that every file imports. Keep each file's module name, because some tests rely on separate copies.
2. Run the whole suite under the interpreter the harness uses, and under the system Python. Both must be green. Say what the harness is and how it picks its interpreter.
3. Commit in intent-command-v2 (local only, like its other commits).
Report under this heading, ending with the standalone line: DAILY TESTS RUN

## Report (7 Dec, Avery): DAILY TESTS RUN

**The daily's suite runs on any Python now.** `tests/loader.py` is the one loader every file
uses: `spec_from_file_location` with a `SourceFileLoader`, `module_from_spec`, `exec_module`,
and the module registered in `sys.modules` as `load_module()` once did. Each call site keeps
its module name: `reg` in helpers, `reg_merge_tests`, `reg_red_first_tests`,
`cl_red_first_tests`, and `test_land_gate.py`'s five names, whose inline copies of the same
dance now go through the helper too. Three files called `load_module()` (helpers,
test_check_land_merge, test_check_land_red_first); no call remains. Committed in
intent-command-v2 as `fdd9ce4`, local like its other commits (the repo has no remote).

**Both green, whole suite.** 429 tests: OK under `/usr/bin/python3` 3.9.6 (183 s) and under
Homebrew `python3` 3.15.2 (197 s); the loader's own users re-run through the knob under both.

**What the harness is and how it picks its interpreter.** `tests/run.sh`: it creates a scratch
database named for the checkout (`reg_test_<sha1 of the path>`), drops and rebuilds the `reg`
schema from `db/schema.sql` from it, makes a temporary register root with its own git, and runs
`unittest discover` over `tests/`. Its interpreter was whatever `python3` is first on PATH: the
system 3.9 in a login shell or under launchd, Homebrew 3.15 in mine, which is how the break went
unseen. It is now `"${PYTHON_BIN:-python3}"`, the same knob `PSQL_BIN` already was, so a run can
name its interpreter on purpose; the default is unchanged.

DAILY TESTS RUN
