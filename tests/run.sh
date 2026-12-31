#!/bin/sh
# tests/run.sh — paia-supernote's suite, in one command (the declaration the landing
# gate reads: check-land refuses a repo whose suite it cannot count, and this repo
# has no check.json entry, so the gate derived a bare homebrew python that cannot
# import the project — this repo's landing bounced with "could not count tests").
#
#   tests/run.sh
#
# The gate runs this inside a FRESH WORKTREE that has no .venv of its own, so:
#   - the interpreter is the main checkout's venv (absolute; the deps live there);
#   - the code under test is THIS tree's src — PYTHONPATH puts it ahead of the
#     venv's editable install, so the worktree's code is what the tests import,
#     not the main checkout's (which may sit on another branch).
# Everything else is the plain suite: pytest -q, no cacheprovider, tests/.
set -eu

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
VENV=/Users/braydon/projects/experiments/paia/paia-supernote/.venv/bin/python

PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}" \
  exec "$VENV" -m pytest -q -p no:cacheprovider "$ROOT/tests" "$@"
