"""Unit tests for scripts/record_health.py."""

from __future__ import annotations

import importlib.util
import sys
import time
from pathlib import Path

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "record_health.py"
_spec = importlib.util.spec_from_file_location("record_health", _SCRIPT)
record_health = importlib.util.module_from_spec(_spec)
sys.modules["record_health"] = record_health
_spec.loader.exec_module(record_health)

from paia_supernote.page_record import Record  # noqa: E402

PS_OK = "\n".join(
    [
        "python -m paia_supernote organizer --host 127.0.0.1 --port 8766",
        "python -m paia_supernote ingest",
        "paia-supernote service",
        "paia-supernote enrich",
    ]
)


def _record_db(tmp_path, pages=(("P1", "h1"),)):
    db = tmp_path / "record.db"
    rec = Record(db)
    rec.init_schema()
    rec.observe("Quick", list(pages), now="2026-12-31T02:00:00+00:00")
    return db


def _args(tmp_path, db, **kw):
    log = tmp_path / "record.stdout.log"
    log.write_text("committed\n")
    base = dict(
        now=time.time(),
        ps_text=PS_OK,
        organizer_ok=True,
        record_db=db,
        state_path=tmp_path / "health.json",
        sync_log=log,
        last_commit=time.time() - 3600,
    )
    base.update(kw)
    return base


def test_healthy_record_reports_no_problems(tmp_path):
    db = _record_db(tmp_path)
    assert record_health.check(**_args(tmp_path, db)) == []


def test_missing_daemon_is_reported(tmp_path):
    db = _record_db(tmp_path)
    ps = PS_OK.replace("paia-supernote enrich", "")
    issues = record_health.check(**_args(tmp_path, db, ps_text=ps))
    assert issues == ["enrich daemon is not running"]


def test_organizer_not_answering_is_reported(tmp_path):
    db = _record_db(tmp_path)
    issues = record_health.check(**_args(tmp_path, db, organizer_ok=False))
    assert any("organizer does not answer" in i for i in issues)


def test_stale_sync_log_is_reported(tmp_path):
    db = _record_db(tmp_path)
    kw = _args(tmp_path, db)
    old = kw["now"] - 30 * 3600
    import os

    os.utime(kw["sync_log"], (old, old))
    issues = record_health.check(**kw)
    assert any("sync log is" in i for i in issues)


def test_stale_commit_with_unread_is_reported(tmp_path):
    db = _record_db(tmp_path)
    issues = record_health.check(
        **_args(tmp_path, db, last_commit=time.time() - 40 * 3600)
    )
    assert any("last commit is" in i for i in issues)


def test_stuck_unread_pace_is_reported(tmp_path):
    db = _record_db(tmp_path)
    state = tmp_path / "health.json"
    now = time.time()
    state.write_text('{"at": %f, "unread": 1}' % (now - 22 * 3600))
    issues = record_health.check(**_args(tmp_path, db, now=now, state_path=state))
    assert any("unread stuck at 1" in i for i in issues)


def test_pace_state_is_written(tmp_path):
    db = _record_db(tmp_path)
    state = tmp_path / "health.json"
    record_health.check(**_args(tmp_path, db, state_path=state))
    assert '"unread": 1' in state.read_text()

