"""Live check of the replace flow against Supernote Cloud.

ABOUTME: Opt-in live check of the replace flow (``-m live``; skipped by default).
ABOUTME: ``SN_LIVE_PROBE=1 uv run pytest -m live tests/test_uploader_live.py``
ABOUTME: Touches only a probe notebook (``PaiaUploadProbe.note``), never his.

The probe notebook is created, replaced through the staging + read-back +
rename path, read back after each step, and deleted at the end. The ingest
allowlist (``cloud_change_ledger_notebooks``) does not name it, so nothing
ingests it. Skipped unless ``SN_LIVE_PROBE=1`` so a stray ``-m live`` run
cannot touch the cloud.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
from pathlib import Path

import pytest

from paia_supernote.uploader import SupernoteUploader, staging_name_for

pytestmark = pytest.mark.live

PROBE = "PaiaUploadProbe.note"
STAGING = staging_name_for(PROBE)
REAL_LOCK = Path("~/.paia/supernote/cloud-api.lock").expanduser()


@pytest.fixture(autouse=True)
def _real_cloud_api_lock():
    """Live probes serialize against the running service with the real lock.

    The conftest points tests at a private lock so a wedged service cannot
    stall the suite; a live probe is the one place that must behave like
    production, where the lock makes each /api/csrf + POST pair atomic
    against every other lock-holder on the shared session.
    """
    original = SupernoteUploader.CLOUD_API_LOCK_FILE
    SupernoteUploader.CLOUD_API_LOCK_FILE = REAL_LOCK
    try:
        yield
    finally:
        SupernoteUploader.CLOUD_API_LOCK_FILE = original


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


async def _probe_entries(uploader: SupernoteUploader) -> list[dict]:
    """Every cloud file whose name starts with the probe stem, conflicts included."""
    stem = PROBE.removesuffix(".note").lower()
    return [
        f
        for f in await uploader.list_note_files_recursive()
        if str(f.get("fileName") or "").lower().startswith(stem)
    ]


async def _discard(uploader: SupernoteUploader) -> None:
    """Delete every cloud probe file and wait for them to leave the listing."""
    entries = await _probe_entries(uploader)
    if entries:
        await uploader._delete_by_ids([str(f["id"]) for f in entries])
    for _ in range(10):
        if not await _probe_entries(uploader):
            return
        await asyncio.sleep(0.5)
    left = [f.get("fileName") for f in await _probe_entries(uploader)]
    raise AssertionError(f"probe files still in cloud: {left}")


@pytest.fixture
def probe_file(tmp_path: Path) -> Path:
    return tmp_path / PROBE


@pytest.mark.asyncio
async def test_csrf_route_serves_a_token():
    """The SPA's token source answers; the token then authenticates a call."""
    if os.environ.get("SN_LIVE_PROBE") != "1":
        pytest.skip("set SN_LIVE_PROBE=1 to touch the real cloud")
    uploader = SupernoteUploader()
    await uploader.start()
    try:
        result = await uploader._fetch_csrf_token()
        assert result["status"] == 200, result
        assert result["token"], result
        listing = await uploader._api_call(
            "/api/file/list/query",
            {"directoryId": uploader.NOTE_FOLDER_ID, "pageNo": 1, "pageSize": 1},
        )
        assert listing["status"] == 200, listing
    finally:
        await uploader.stop()


@pytest.mark.asyncio
async def test_every_api_call_survives_the_shared_session_token_rotation():
    """A burst of calls all succeed while the service's pollers share the session.

    2026-12-07: the cloud rotates the XSRF token on every request from any
    client, so a token held even a second was stale (20 calls with one token:
    0 and 12 OK; a fresh /api/csrf per call: 20/20).
    """
    if os.environ.get("SN_LIVE_PROBE") != "1":
        pytest.skip("set SN_LIVE_PROBE=1 to touch the real cloud")
    uploader = SupernoteUploader()
    await uploader.start()
    try:
        statuses = []
        for _ in range(20):
            result = await uploader._api_call(
                "/api/file/list/query",
                {"directoryId": uploader.NOTE_FOLDER_ID, "pageNo": 1, "pageSize": 1},
            )
            statuses.append(result["status"])
        assert statuses == [200] * 20, statuses
    finally:
        await uploader.stop()


@pytest.mark.asyncio
async def test_probe_notebook_is_created_then_replaced_by_staging_and_rename(
    probe_file: Path,
):
    """Create, then replace: one probe notebook with the latest bytes, nothing
    staged left over."""
    if os.environ.get("SN_LIVE_PROBE") != "1":
        pytest.skip("set SN_LIVE_PROBE=1 to touch the real cloud")
    uploader = SupernoteUploader()
    await uploader.start()
    try:
        await _discard(uploader)

        v1 = b"paia upload probe v1" + b"\0" * 1024
        v2 = b"paia upload probe v2" + b"\1" * 1024

        probe_file.write_bytes(v1)
        assert await uploader.upload_notebook(str(probe_file), PROBE) is True
        assert _sha(await uploader.download_notebook(PROBE)) == _sha(v1)
        assert not await uploader._find_file_ids(STAGING)

        probe_file.write_bytes(v2)
        assert await uploader.upload_notebook(str(probe_file), PROBE) is True
        names = sorted(str(f.get("fileName")) for f in await _probe_entries(uploader))
        assert names == [PROBE], names  # no conflict copy, no staging left
        assert _sha(await uploader.download_notebook(PROBE)) == _sha(v2)
        assert len(await uploader._find_file_ids(PROBE)) == 1
    finally:
        await _discard(uploader)
        await uploader.stop()
