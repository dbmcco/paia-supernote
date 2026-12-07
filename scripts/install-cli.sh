#!/bin/sh
# Install the supernote CLI from this checkout with the dependencies uv.lock pins, so
# the daily's pages render with the same Pillow (and everything else) the daemons' venv
# has. The lock is exported to a constraints file at install time: nothing is pinned twice.
# The editable path sources (tool.uv.sources) are not pins and are left out of the
# constraints; uv resolves them from the project as it does for `uv sync`.
#
#   scripts/install-cli.sh            install (or reinstall) ~/.local/bin/supernote, then check
#   scripts/install-cli.sh --check    only check the installed environment against the lock
set -eu
cd "$(dirname "$0")/.."

if [ "${1:-}" = "--check" ]; then
  exec uv run python scripts/check_cli_env.py
fi

lock=$(mktemp -t supernote-lock)
trap 'rm -f "$lock"' EXIT
uv export --frozen --no-dev --no-emit-project --no-emit-workspace \
  --no-header --no-annotate --no-hashes --format requirements-txt -o "$lock" > /dev/null
grep -v '^-e ' "$lock" > "$lock.pins" && mv "$lock.pins" "$lock"
uv tool install --force --editable . --constraints "$lock"
exec uv run python scripts/check_cli_env.py
