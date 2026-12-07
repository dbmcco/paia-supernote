# Test Fixtures

This directory contains test fixtures for the paia-supernote test suite.

For .note files, we use mocked supernotelib objects since creating real .note files requires the proprietary Supernote format.
## synthetic-notebook.note

Built by `make_synthetic_notebook.py` from a real notebook's *structure*: every
content blob replaced by `PAIA-SYNTHETIC-*` markers, layer bitmaps blank, cover,
titles, links and keywords removed, page and file ids randomized. Two pages; page
1 carries an EXTERNALLINKINFO block, page 2 an IDTABLE block, both carry
TOTALPATH / RECOGNFILE / RECOGNTEXT. Used by the writer and page-ops tests to
assert a rewrite keeps what the device shows. Rebuild (reads his backup, writes
only this file):

    uv run python tests/fixtures/make_synthetic_notebook.py ~/.paia/supernote/backups/<stamp>/Mgmt.note
