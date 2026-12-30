# Handoff: exposing the page record to agents and the workbench

State at 30 Dec 2026 14:15 ET. Last commit on main: `348d149` (phone/tablet
layout for the open note). Everything is committed and pushed; the record index
(record.db in the supernote state folder) and `~/supernote-record` are clean.

## In flight

Braydon asked: "how do we expose the api or cli functionality (with verbose
responses) for other consumers of this like agents or the workbench?"

Decided shape: the `supernote` CLI (cli.py) is the agent-facing surface —
verbose prose by default, `--json` for machines — and the workbench desk
sources already shell out to it (`notebooks-text.js` runs
`supernote --json changes <nb> --latest --include-text`). So the record gets
CLI verbs, reading the record index only (no cloud, no OCR):

- `supernote record status` — notebooks, pages, read, unread, per notebook
- `supernote record search <query> [--notebook N] [--limit K]` — matches in the
  current reading of each page, with a snippet
- `supernote record show <notebook> <page|page-id>` — one page's reading + earlier ink
- `supernote record notebook <notebook>` — every page with its current text
  (the row shape `notebooks-text.js` needs: page, page_id, text, model, read_at)
- all take `--db PATH` (default: `DEFAULT_RECORD_DB` from record_sync)

## What was being written when context ran out

`src/paia_supernote/record_query.py` — a new module holding the queries
(`status`, `search`, `show`, `notebook_pages`) and the verbose formatters
(`format_status`, `format_search`, `format_show`, `format_notebook`). The
write FAILED (JS syntax error in the generator), so the file does not exist yet.
The bodies were drafted: SQL over `page` + `reading` (latest reading per
(page_id, page_hash) by MAX(rowid)), LIKE search with %/_ escaped, page lookup by
zero-based `page_index` or `P...` page id.

## Exact next step

1. Write `src/paia_supernote/record_query.py` (as above).
2. Wire in `src/paia_supernote/cli.py`:
   - parser: `p_record = sub.add_parser("record", ...)` with `--db`, then
     sub-parsers status / search / show / notebook (`dest="record_command"`);
   - `_dispatch`: `if args.command == "record": return _run_record(args)` BEFORE
     the uploader start (like `changes` — no browser);
   - `_run_record`: resolve `--db` or `DEFAULT_RECORD_DB`, return 1 with a plain
     message if the index is missing, print JSON when `args.json`, else verbose text.
3. Tests in `tests/test_cli.py`: build a temp record with `page_record.Record`
   (observe + append), then `main(["record", "status", "--db", ...])` etc. with
   capsys; cover search hit/miss, show by number and by page id, notebook rows.
4. Live check: `.venv/bin/python -m paia_supernote.cli record status` — hmm, the
   CLI entry is the `supernote` script (`~/.local/bin/supernote`) or
   `.venv/bin/supernote`; run from the repo with `--db` default.
5. Update the supernote skill (`~/.agents/skills/supernote/SKILL.md`) with the
   record verbs, and switch the desk source `notebooks-text.js` (tessera repo,
   experiments/tessera/workbench/sources/mine/) from `changes --latest
   --include-text` to `record notebook <name>`.
6. Commit and push; note the numbers in docs/page-record.md.

## Ground truth of the record, 30 Dec 12:50 ET

27 notebooks, 681 pages, 238 readings, 487 unread. Nightly launchd job
`com.paia.supernote.record` runs 02:00 with cap 60 (plist in
`scripts/paia-supernote-record.plist`, installed). Organizer page view flips to
the text (`GET /api/notebooks/{nb}/pages/{id}/text`). Ingest daemon still writes
`page_state`, not the record.
