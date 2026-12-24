"""With no Linear key, the task sync does not run at all.

The live service has no LINEAR_API_KEY; its sync polled Linear anyway for eleven
days straight (269 consecutive not_authorized fetches by 24 Dec 2026), one warning
an hour since the 8 Nov backoff, and 126,255 lines of every-minute history before
that. A loop that cannot succeed has nothing to retry: start() says so once and
starts nothing. Decision owner: code; the presence of a credential is a fact.
"""

from __future__ import annotations

import asyncio
from unittest.mock import MagicMock, patch

import pytest
from structlog.testing import capture_logs

from paia_supernote.tasks_sync import TasksSync

pytestmark = pytest.mark.asyncio


def _sync(api_key) -> TasksSync:
    return TasksSync(
        uploader=MagicMock(),
        writer=MagicMock(),
        linear_api_key=api_key,
        linear_team_key="LFW",
    )


async def test_no_key_means_no_loop_and_one_line() -> None:
    sync = _sync(None)
    poll = MagicMock()
    with patch.object(sync, "_poll_once", new=poll), capture_logs() as logs:
        sync.start()
        await asyncio.sleep(0.05)
    assert sync._task is None
    assert sync._running is False
    poll.assert_not_called()
    disabled = [e for e in logs if e["event"] == "tasks_sync_disabled"]
    assert len(disabled) == 1
    assert disabled[0]["reason"] == "no linear_api_key"
    assert not [e for e in logs if e["event"] == "tasks_sync_started"]


async def test_an_empty_key_is_no_key() -> None:
    sync = _sync("")
    with capture_logs():
        sync.start()
    assert sync._task is None


async def test_a_key_still_starts_the_loop() -> None:
    sync = _sync("a-key")

    async def _quiet():
        await asyncio.sleep(30)

    with patch.object(sync, "_loop", new=_quiet), capture_logs() as logs:
        sync.start()
        await asyncio.sleep(0.05)
        assert sync._task is not None
        assert sync._running is True
        await sync.stop()
    assert [e for e in logs if e["event"] == "tasks_sync_started"]
    assert not [e for e in logs if e["event"] == "tasks_sync_disabled"]
