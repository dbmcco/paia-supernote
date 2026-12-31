#!/usr/bin/env python3
"""One-line health check for the Supernote page record and its daemons.

Exit 0 when everything is alive; exit 1 printing one line per problem.

Checks:
  - the four supernote daemons have a process (organizer, ingest, service, enrich)
  - the organizer answers 200 on GET /api/notebooks
  - the nightly record sync ran in the last 26 h (record.stdout.log mtime)
  - while pages are unread: the record repo committed in the last 26 h and the
    unread count is lower than the count seen at least 20 h ago (pace moving)

Read-only except the pace state file it writes beside the record db.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from paia_supernote.record_query import status  # noqa: E402
from paia_supernote.record_sync import DEFAULT_RECORD_DB, DEFAULT_RECORD_DIR  # noqa: E402

STATE_FILE = DEFAULT_RECORD_DB.parent / "health.json"
SYNC_LOG = Path.home() / "Library" / "Logs" / "paia-supernote" / "record.stdout.log"
ORGANIZER_URL = "http://127.0.0.1:8766/api/notebooks"
PROCESS_NEEDLES = (
    ("organizer", "paia_supernote organizer"),
    ("ingest", "paia_supernote ingest"),
    ("service", "paia-supernote service"),
    ("enrich", "paia-supernote enrich"),
)
MAX_AGE = 26 * 3600.0
PACE_AGE = 20 * 3600.0


def _ps_text() -> str:
    return subprocess.run(
        ["ps", "-axo", "command"], capture_output=True, text=True, check=False
    ).stdout


def _organizer_ok(url: str = ORGANIZER_URL, timeout: float = 5.0) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return resp.status == 200
    except Exception:  # noqa: BLE001 - any failure is a red flag
        return False


def _last_commit_epoch(record_dir: Path) -> float | None:
    out = subprocess.run(
        ["git", "-C", str(record_dir), "log", "-1", "--format=%ct"],
        capture_output=True,
        text=True,
        check=False,
    )
    if out.returncode != 0 or not out.stdout.strip():
        return None
    return float(out.stdout.strip())


def _read_state(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def check(
    now: float | None = None,
    *,
    ps_text: str | None = None,
    organizer_ok: bool | None = None,
    record_dir: Path = DEFAULT_RECORD_DIR,
    record_db: Path = DEFAULT_RECORD_DB,
    state_path: Path = STATE_FILE,
    sync_log: Path = SYNC_LOG,
    last_commit: float | None = None,
) -> list[str]:
    """Return the list of problems; empty means healthy."""
    now = time.time() if now is None else now
    issues: list[str] = []

    procs = _ps_text() if ps_text is None else ps_text
    for name, needle in PROCESS_NEEDLES:
        if needle not in procs:
            issues.append(f"{name} daemon is not running")

    ok = _organizer_ok() if organizer_ok is None else organizer_ok
    if not ok:
        issues.append("organizer does not answer 200 on :8766 /api/notebooks")

    try:
        log_age = now - sync_log.stat().st_mtime
        if log_age > MAX_AGE:
            issues.append(f"nightly record sync log is {log_age / 3600:.1f} h old")
    except OSError:
        issues.append(f"nightly record sync log is missing: {sync_log}")

    try:
        unread = int(status(record_db).get("unread", 0))
    except Exception as exc:  # noqa: BLE001
        issues.append(f"record db unreadable: {exc}")
        return issues

    if unread > 0:
        commit = _last_commit_epoch(record_dir) if last_commit is None else last_commit
        if commit is None:
            issues.append("record repo has no commit")
        elif now - commit > MAX_AGE:
            issues.append(
                f"record repo last commit is {(now - commit) / 3600:.1f} h old with {unread} unread pages"
            )
        prev = _read_state(state_path)
        if prev is not None:
            prev_at = float(prev.get("at", 0) or 0)
            prev_unread = int(prev.get("unread", 0) or 0)
            if now - prev_at >= PACE_AGE and unread >= prev_unread:
                issues.append(f"unread stuck at {unread} (was {prev_unread} at {int(prev_at)})")

    try:
        state_path.write_text(json.dumps({"at": now, "unread": unread}))
    except OSError:
        pass
    return issues


def main() -> int:
    issues = check()
    if issues:
        print("supernote record: " + "; ".join(issues))
        return 1
    print("supernote record: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())

