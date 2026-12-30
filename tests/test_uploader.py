"""Tests for Supernote Cloud uploader module."""

import asyncio
import hashlib
import json
import os
import signal
import subprocess
import sys
import time
from contextlib import asynccontextmanager, contextmanager, ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from urllib.parse import urlparse

import pytest
from playwright.async_api import (
    Error as PlaywrightError,
)
from playwright.async_api import (
    TimeoutError as PlaywrightTimeoutError,
)

from paia_supernote.uploader import (
    SupernoteUploadConflictError,
    SupernoteUploader,
    UploadAuthError,
    UploadSyncInProgressError,
    staging_name_for,
)


@contextmanager
def replace_steps(uploader: SupernoteUploader, **overrides):
    """Patch the replace flow's steps as no-ops, for tests that mock the steps.

    The flow stages under a staging name, verifies the staged copy, swaps
    (delete + rename) and settles; a test that cares about one step patches
    that one and lets the rest be quiet.
    """
    quiet = {
        "_ensure_authenticated": AsyncMock(),
        "_find_blocking_sibling_names": AsyncMock(return_value=[]),
        "_settle_staging": AsyncMock(),
        "_verify_cloud_copy": AsyncMock(return_value=True),
        "_rename_cloud_file": AsyncMock(),
        "_wait_for_target_absent": AsyncMock(),
        "_wait_for_stable_single_target": AsyncMock(),
    }
    quiet.update(overrides)
    with ExitStack() as stack:
        yield SimpleNamespace(
            **{
                name: stack.enter_context(patch.object(uploader, name, new=mock))
                for name, mock in quiet.items()
            }
        )


@pytest.fixture
def uploader():
    """Create a fresh uploader instance."""
    return SupernoteUploader()


@pytest.fixture
def mock_note_file(tmp_path):
    """Create a temporary .note file with test data."""
    note_file = tmp_path / "test.note"
    test_data = b"mock note file data"
    note_file.write_bytes(test_data)
    return str(note_file)


@pytest.fixture
def mock_session_file(tmp_path):
    """Create a temporary session file."""
    session_file = tmp_path / "session.json"
    session_data = {
        "cookies": [
            {
                "name": "session_cookie",
                "value": "abc123",
                "domain": "cloud.supernote.com",
            }
        ]
    }
    session_file.write_text(json.dumps(session_data))
    return session_file


class TestSupernoteUploader:
    """Test the Supernote Cloud uploader functionality."""

    @pytest.mark.asyncio
    async def test_upload_raises_error_if_browser_not_started(self, uploader):
        """Test that upload raises error if browser is not started."""
        # Don't start browser
        uploader.page = None

        with pytest.raises(RuntimeError, match="Browser not started"):
            await uploader.upload_notebook("/path/to/test.note", "Quick.note")

    @pytest.mark.asyncio
    async def test_ensure_authenticated_requires_browser(self, uploader):
        """_ensure_authenticated raises RuntimeError when browser not started."""
        with pytest.raises(RuntimeError, match="Browser not started"):
            await uploader._ensure_authenticated()

    @pytest.mark.asyncio
    async def test_initiate_upload_raises_without_browser(self, uploader):
        """Test that _initiate_upload raises RuntimeError when browser not started."""
        uploader.page = None
        with pytest.raises(RuntimeError, match="Browser not started"):
            await uploader._initiate_upload("/path/to/file.note", "Quick.note")

    @pytest.mark.asyncio
    async def test_upload_to_s3_raises_on_missing_file(self, uploader):
        """Test that _upload_to_s3 raises FileNotFoundError for missing file."""
        upload_info = {"uploadUrl": "https://s3.example.com/bucket/key"}
        with pytest.raises(FileNotFoundError):
            await uploader._upload_to_s3("/path/to/nonexistent/file", upload_info)

    @pytest.mark.asyncio
    async def test_finish_upload_requires_browser(self, uploader):
        """Test that _finish_upload raises RuntimeError when browser not started."""
        upload_info = {"url": "https://s3.example.com/key.note", "fileServer": "2"}
        with pytest.raises(RuntimeError, match="Browser not started"):
            await uploader._finish_upload("/tmp/fake.note", "fake.note", upload_info)

    @pytest.mark.asyncio
    async def test_upload_notebook_calls_three_step_flow(self, uploader, mock_note_file):
        """Test that upload_notebook calls the three-step upload flow."""
        uploader.page = Mock()

        with replace_steps(
            uploader,
            _resolve_notebook_location=AsyncMock(return_value=(None, ROOT_ID)),
            _initiate_upload=AsyncMock(
                return_value={"uploadUrl": "https://s3.example.com/key"}
            ),
            _upload_to_s3=AsyncMock(),
            _finish_upload=AsyncMock(),
        ) as steps:
            result = await uploader.upload_notebook(mock_note_file, "Quick.note")
            assert result is True
            steps._ensure_authenticated.assert_awaited_once()
            steps._find_blocking_sibling_names.assert_awaited_once_with(
                "Quick.note", directory_id=ROOT_ID
            )
            steps._initiate_upload.assert_awaited_once()
            steps._upload_to_s3.assert_awaited_once()
            steps._finish_upload.assert_awaited_once()
            steps._verify_cloud_copy.assert_awaited_once_with(
                staging_name_for("Quick.note"), b"mock note file data"
            )
            steps._rename_cloud_file.assert_awaited_once_with(
                staging_name_for("Quick.note"), "Quick.note"
            )
            steps._wait_for_stable_single_target.assert_awaited_once_with(
                "Quick.note", directory_id=ROOT_ID
            )

    @pytest.mark.asyncio
    async def test_upload_notebook_blocks_when_conflict_or_numbered_copy_exists(
        self, uploader, mock_note_file
    ):
        """Existing conflict/numbered siblings must be cleaned before upload."""
        uploader.page = Mock()

        with (
            patch.object(uploader, "_ensure_authenticated", new_callable=AsyncMock),
            patch.object(uploader, "_settle_staging", new_callable=AsyncMock),
            patch.object(
                uploader, "_resolve_notebook_location", new_callable=AsyncMock, return_value=(None, ROOT_ID)
            ),
            patch.object(
                uploader,
                "_find_blocking_sibling_names",
                new_callable=AsyncMock,
                return_value=["Quick_CONFLICT_20260507154554506.note", "Quick(1).note"],
            ),
            patch.object(
                uploader, "_find_file_ids", new_callable=AsyncMock
            ) as mock_find,
        ):

            with pytest.raises(
                SupernoteUploadConflictError, match="blocking cloud copies"
            ):
                await uploader.upload_notebook(mock_note_file, "Quick.note")

            mock_find.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_delete_by_ids_raises_when_cloud_delete_fails(self, uploader):
        """Failed deletes cannot be ignored because they lead to target(1).note."""
        uploader._api_call = AsyncMock(
            return_value={
                "status": 200,
                "body": {"success": False, "errorCode": "E999", "errorMsg": "nope"},
            }
        )

        with pytest.raises(RuntimeError, match="delete failed"):
            await uploader._delete_by_ids(["old-id"])

    @pytest.mark.asyncio
    async def test_initiate_upload_raises_sync_in_progress_on_e0301(
        self, uploader, mock_note_file
    ):
        """Supernote's sync-in-progress response is a mechanical retry condition."""
        uploader.page = Mock()
        uploader._api_call = AsyncMock(
            return_value={
                "status": 200,
                "body": {
                    "success": False,
                    "errorCode": "E0301",
                    "errorMsg": "Sync in progress, please wait",
                },
            }
        )

        with pytest.raises(UploadSyncInProgressError, match="Sync in progress"):
            await uploader._initiate_upload(mock_note_file, "Walk.note")

    @pytest.mark.asyncio
    async def test_session_reload_from_disk_works(self, uploader, mock_session_file):
        """Test that session can be reloaded from disk storage."""
        # Mock playwright components
        mock_playwright = Mock()
        mock_browser = Mock()
        mock_context = Mock()
        mock_page = Mock()

        mock_browser.new_context = AsyncMock(return_value=mock_context)
        mock_context.new_page = AsyncMock(return_value=mock_page)
        mock_page.url = "about:blank"
        mock_page.goto = AsyncMock()
        mock_page.wait_for_function = AsyncMock()
        mock_page.evaluate = AsyncMock(return_value={"status": 200, "token": "xsrf"})

        # Patch the session file path to use our mock
        uploader.SESSION_FILE = mock_session_file

        with patch("paia_supernote.uploader.async_playwright") as mock_pw:
            mock_pw.return_value.start = AsyncMock(return_value=mock_playwright)
            mock_playwright.chromium.launch = AsyncMock(return_value=mock_browser)

            # Start uploader
            await uploader.start()

            # Verify session file was used
            mock_browser.new_context.assert_called_once_with(
                storage_state=str(mock_session_file)
            )
            # The page lands on the cloud origin once, then the token comes
            # from the csrf route (no reload for the cookie)
            mock_page.goto.assert_awaited_once_with(
                uploader.CLOUD_HOME_URL, wait_until="domcontentloaded"
            )
            mock_page.wait_for_function.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_upload_flow_with_mocked_network(self, uploader, mock_note_file):
        """Test the complete upload flow with mocked network responses."""
        uploader.page = Mock()

        with replace_steps(
            uploader,
            _resolve_notebook_location=AsyncMock(return_value=(None, ROOT_ID)),
            _initiate_upload=AsyncMock(
                return_value={
                    "uploadUrl": "https://s3.amazonaws.com/bucket/key",
                    "uploadId": "abc123",
                    "headers": {"Authorization": "AWS4-HMAC-SHA256 ..."},
                }
            ),
            _upload_to_s3=AsyncMock(),
            _finish_upload=AsyncMock(),
        ) as steps:
            result = await uploader.upload_notebook(mock_note_file, "Quick.note")

            assert result is True
            steps._ensure_authenticated.assert_awaited_once()
            steps._initiate_upload.assert_awaited_once_with(
                mock_note_file, staging_name_for("Quick.note"), ROOT_ID
            )
            steps._upload_to_s3.assert_awaited_once()
            steps._finish_upload.assert_awaited_once()
            steps._rename_cloud_file.assert_awaited_once_with(
                staging_name_for("Quick.note"), "Quick.note"
            )

    @pytest.mark.asyncio
    async def test_compute_file_md5(self, uploader, mock_note_file):
        """Test that file MD5 is computed correctly."""
        # This will fail because the method doesn't exist yet
        file_data = Path(mock_note_file).read_bytes()
        expected_md5 = hashlib.md5(file_data).hexdigest()

        computed_md5 = uploader._compute_file_md5(mock_note_file)
        assert computed_md5 == expected_md5

    @pytest.mark.asyncio
    async def test_ensure_authenticated_skips_reauth_when_api_probe_succeeds(
        self, uploader
    ):
        """A live session returns from the file-list probe; no re-auth needed."""
        uploader.page = Mock()

        with (
            patch.object(
                uploader, "_list_note_files", new_callable=AsyncMock
            ) as mock_list,
            patch.object(
                uploader, "_interactive_reauth", new_callable=AsyncMock
            ) as mock_reauth,
        ):
            mock_list.return_value = []
            await uploader._ensure_authenticated()
            mock_list.assert_called_once()
            mock_reauth.assert_not_called()

    @pytest.mark.asyncio
    async def test_ensure_authenticated_reauths_when_api_probe_is_unauthorized(
        self, uploader
    ):
        """A dead session (403 from the file-list probe) triggers re-auth."""
        uploader.page = Mock()

        with (
            patch.object(
                uploader, "_list_note_files", new_callable=AsyncMock
            ) as mock_list,
            patch.object(
                uploader, "_interactive_reauth", new_callable=AsyncMock
            ) as mock_reauth,
        ):
            mock_list.side_effect = UploadAuthError("list/query returned 403")
            await uploader._ensure_authenticated()
            mock_list.assert_called_once()
            mock_reauth.assert_called_once()

    @pytest.mark.asyncio
    async def test_ensure_authenticated_reauths_when_probe_hits_navigation_error(
        self, uploader
    ):
        """A probe fetch aborted by SPA navigation also triggers re-auth."""
        uploader.page = Mock()
        with (
            patch.object(
                uploader, "_list_note_files", new_callable=AsyncMock
            ) as mock_list,
            patch.object(
                uploader, "_interactive_reauth", new_callable=AsyncMock
            ) as mock_reauth,
        ):
            mock_list.side_effect = PlaywrightError("Failed to fetch")
            await uploader._ensure_authenticated()
            mock_list.assert_called_once()
            mock_reauth.assert_called_once()

    @pytest.mark.asyncio
    async def test_interactive_reauth_logs_in_programmatically_with_env_creds(
        self, uploader, monkeypatch
    ):
        """With SN_PHONE/SN_PASSWORD set, reauth fills the form automatically."""
        uploader.page = Mock()
        monkeypatch.setenv("SN_PHONE", "+15555550100")
        monkeypatch.setenv("SN_PASSWORD", "hunter2")
        with (
            patch.object(
                uploader, "_login_programmatically", new_callable=AsyncMock
            ) as mock_prog,
            patch.object(
                uploader, "_wait_for_human_login", new_callable=AsyncMock
            ) as mock_human,
            patch.object(
                uploader, "_persist_session", new_callable=AsyncMock
            ) as mock_persist,
        ):
            await uploader._interactive_reauth()
            mock_prog.assert_called_once_with("+15555550100", "hunter2")
            mock_human.assert_not_called()
            mock_persist.assert_called_once()

    @pytest.mark.asyncio
    async def test_interactive_reauth_waits_for_human_when_no_env_creds(
        self, uploader, monkeypatch
    ):
        """Without env creds, reauth falls back to a visible-browser human login."""
        uploader.page = Mock()
        monkeypatch.delenv("SN_PHONE", raising=False)
        monkeypatch.delenv("SN_PASSWORD", raising=False)
        with (
            patch.object(
                uploader, "_login_programmatically", new_callable=AsyncMock
            ) as mock_prog,
            patch.object(
                uploader, "_wait_for_human_login", new_callable=AsyncMock
            ) as mock_human,
            patch.object(uploader, "_persist_session", new_callable=AsyncMock),
        ):
            await uploader._interactive_reauth()
            mock_human.assert_called_once()
            mock_prog.assert_not_called()

    @pytest.mark.asyncio
    async def test_login_programmatically_fills_form_in_order(self, uploader):
        """Programmatic login fills phone, then password, then submits."""
        page = AsyncMock()
        locator = AsyncMock()
        checkbox = AsyncMock()
        checkbox.get_attribute.return_value = ""  # unchecked
        page.get_by_role = Mock(return_value=locator)  # sync in real Playwright
        page.query_selector.return_value = checkbox
        uploader.page = page

        await uploader._login_programmatically("+15555550100", "hunter2")

        page.goto.assert_called_once()
        page.wait_for_selector.assert_called_once_with(
            "input[type='text']", timeout=20_000
        )
        values = [call.args[1] for call in page.fill.call_args_list]
        assert values == ["+15555550100", "hunter2"]
        checkbox.click.assert_called_once()  # ticked because it was unchecked
        locator.click.assert_called_once()  # Login button clicked
        page.wait_for_function.assert_called_once()

    @pytest.mark.asyncio
    async def test_login_programmatically_skips_already_checked_box(self, uploader):
        """If the agreement checkbox is already checked, we do not toggle it off."""
        page = AsyncMock()
        locator = AsyncMock()
        checkbox = AsyncMock()
        checkbox.get_attribute.return_value = "el-checkbox is-checked"
        page.get_by_role = Mock(return_value=locator)  # sync in real Playwright
        page.query_selector.return_value = checkbox
        uploader.page = page

        await uploader._login_programmatically("+15555550100", "hunter2")

        checkbox.click.assert_not_called()
        locator.click.assert_called_once()

    @pytest.mark.asyncio
    async def test_login_timeout_raises_actionable_auth_error(
        self, uploader, monkeypatch
    ):
        """A login that times out surfaces as UploadAuthError, not a raw timeout."""
        page = AsyncMock()
        page.wait_for_function.side_effect = PlaywrightTimeoutError("timed out")
        page.query_selector.return_value = None
        page.get_by_role = Mock(return_value=AsyncMock())  # sync in real Playwright
        uploader.page = page
        monkeypatch.setenv("SN_PHONE", "+15555550100")
        monkeypatch.setenv("SN_PASSWORD", "hunter2")

        with pytest.raises(UploadAuthError, match="did not complete"):
            await uploader._interactive_reauth()

    @pytest.mark.asyncio
    async def test_initiate_upload_posts_to_apply_endpoint(
        self, uploader, mock_note_file
    ):
        """Test that _initiate_upload makes POST request to upload/apply endpoint."""
        mock_page = Mock()

        # Real API returns: url, s3Authorization, xamzDate, fileServer
        api_body = {
            "success": True,
            "url": "https://s3.amazonaws.com/bucket/key.note",
            "s3Authorization": "AWS4-HMAC-SHA256 Credential=...",
            "xamzDate": "20260414T200355Z",
            "fileServer": "2",
            "innerName": None,
        }
        mock_page.evaluate = AsyncMock(return_value={"status": 200, "body": api_body})
        uploader.page = mock_page

        result = await uploader._initiate_upload(mock_note_file, "Quick.note")

        assert result["url"] == api_body["url"]
        assert result["s3Authorization"] == api_body["s3Authorization"]
        mock_page.evaluate.assert_called_once()

    @pytest.mark.asyncio
    async def test_upload_to_s3_puts_file_to_presigned_url(
        self, uploader, mock_note_file
    ):
        """Test that _upload_to_s3 uploads file to S3 presigned URL."""
        # Real API: url = presigned S3 URL, s3Authorization + xamzDate are headers
        upload_info = {
            "url": "https://s3.amazonaws.com/bucket/key.note",
            "s3Authorization": "AWS4-HMAC-SHA256 Credential=...",
            "xamzDate": "20260414T200355Z",
        }

        with patch("paia_supernote.uploader.httpx.AsyncClient") as mock_client_class:
            mock_response = Mock()
            mock_response.status_code = 200
            mock_response.raise_for_status = Mock()

            mock_client = AsyncMock()
            mock_client.put = AsyncMock(return_value=mock_response)
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=None)

            mock_client_class.return_value = mock_client

            await uploader._upload_to_s3(mock_note_file, upload_info)

            mock_client.put.assert_called_once()
            call_args = mock_client.put.call_args
            assert call_args[0][0] == upload_info["url"]
            assert "content" in call_args[1]
            assert "x-amz-content-sha256" in call_args[1]["headers"]
            assert (
                call_args[1]["headers"]["Authorization"]
                == upload_info["s3Authorization"]
            )

    @pytest.mark.asyncio
    async def test_finish_upload_posts_to_finish_endpoint(
        self, uploader, mock_note_file
    ):
        """Test that _finish_upload makes POST request to upload/finish endpoint."""
        mock_page = Mock()
        upload_info = {
            "url": "https://s3.amazonaws.com/key.note",
            "fileServer": "2",
            "innerName": None,
        }

        # evaluate is called by _api_call inside _finish_upload
        mock_page.evaluate = AsyncMock(
            return_value={"status": 200, "body": {"success": True}}
        )
        uploader.page = mock_page

        await uploader._finish_upload(mock_note_file, "Quick.note", upload_info)

        mock_page.evaluate.assert_called_once()
        # The JS string passed to evaluate should reference /api/file/upload/finish
        call_args = mock_page.evaluate.call_args
        js_or_args = str(call_args)
        assert "/api/file/upload/finish" in js_or_args

    @pytest.mark.asyncio
    async def test_reauth_triggered_on_401_from_apply(self, uploader, mock_note_file):
        """Test that 401 from upload/apply triggers interactive re-auth and retries."""
        uploader.page = Mock()

        # First call to _initiate_upload raises UploadAuthError (401)
        # Second call succeeds after re-auth
        upload_info = {"uploadUrl": "https://s3.example.com/key", "headers": {}}

        call_count = 0

        async def mock_initiate(target_path, file_path, directory_id=None):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise UploadAuthError("Upload apply returned 401")
            return upload_info

        with replace_steps(
            uploader,
            _resolve_notebook_location=AsyncMock(return_value=(None, ROOT_ID)),
            _initiate_upload=AsyncMock(side_effect=mock_initiate),
            _interactive_reauth=AsyncMock(),
            _upload_to_s3=AsyncMock(),
            _finish_upload=AsyncMock(),
        ) as steps:
            result = await uploader.upload_notebook(mock_note_file, "Quick.note")

            assert result is True
            # Re-auth was triggered after the 401
            steps._interactive_reauth.assert_called_once()
            # _initiate_upload was called twice (first 401, then retry)
            assert steps._initiate_upload.await_count == 2

    @pytest.mark.asyncio
    async def test_initiate_upload_raises_upload_auth_error_on_401(
        self, uploader, mock_note_file
    ):
        """Test that _initiate_upload raises UploadAuthError on 401 response."""
        mock_page = Mock()
        mock_page.evaluate = AsyncMock(return_value={"status": 401, "body": None})
        uploader.page = mock_page

        with pytest.raises(UploadAuthError, match="401"):
            await uploader._initiate_upload(mock_note_file, "Quick.note")

    @pytest.mark.asyncio
    async def test_initiate_upload_raises_upload_auth_error_on_403(
        self, uploader, mock_note_file
    ):
        """Test that _initiate_upload raises UploadAuthError on 403 response."""
        mock_page = Mock()
        mock_page.evaluate = AsyncMock(return_value={"status": 403, "body": None})
        mock_page.goto = AsyncMock()
        mock_page.wait_for_function = AsyncMock()
        uploader.page = mock_page

        with pytest.raises(UploadAuthError, match="403"):
            await uploader._initiate_upload(mock_note_file, "Quick.note")

    @pytest.mark.asyncio
    async def test_download_notebook_raises_without_browser(self, uploader):
        """Test that download_notebook raises RuntimeError when browser not started."""
        uploader.page = None
        with pytest.raises(RuntimeError, match="Browser not started"):
            await uploader.download_notebook("Quick.note")

    @pytest.mark.asyncio
    async def test_download_notebook_raises_if_file_not_found(self, uploader):
        """download_notebook raises when the file is not in the Note folder."""
        uploader.page = Mock()
        with (
            patch.object(uploader, "_ensure_authenticated", new_callable=AsyncMock),
            patch.object(
                uploader, "_resolve_notebook_entry", new_callable=AsyncMock, return_value=None
            ),
        ):
            with pytest.raises(RuntimeError, match="not found"):
                await uploader.download_notebook("NoSuchFile.note")

    @pytest.mark.asyncio
    async def test_download_notebook_restarts_session_once_after_list_auth_error(
        self, uploader
    ):
        """A stale browser context should be restarted before giving up on downloads."""
        uploader.page = Mock()
        file_id = "123456789"
        presigned_url = "https://s3.amazonaws.com/bucket/Quick.note?sig=abc"
        expected_bytes = b"fake note content"

        uploader._api_call = AsyncMock(
            return_value={"status": 200, "body": {"url": presigned_url}}
        )

        with (
            patch.object(
                uploader,
                "_resolve_notebook_entry",
                new_callable=AsyncMock,
                side_effect=[UploadAuthError("list/query returned 403"), {"id": file_id, "_directoryId": ROOT_ID}],
            ) as mock_find,
            patch.object(
                uploader, "_restart_browser_session", new_callable=AsyncMock
            ) as mock_restart,
            patch("paia_supernote.uploader.httpx.AsyncClient") as mock_client_class,
        ):

            mock_response = Mock()
            mock_response.content = expected_bytes
            mock_response.raise_for_status = Mock()

            mock_client = AsyncMock()
            mock_client.get = AsyncMock(return_value=mock_response)
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=None)
            mock_client_class.return_value = mock_client

            result = await uploader.download_notebook("Quick.note")

        assert result == expected_bytes
        assert mock_find.await_count == 2
        mock_restart.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_download_notebook_fetches_presigned_url_and_downloads(
        self, uploader
    ):
        """Test that download_notebook calls download/url API then GETs from S3."""
        mock_page = Mock()
        file_id = "123456789"
        presigned_url = "https://s3.amazonaws.com/bucket/Quick.note?sig=abc"
        expected_bytes = b"fake note content"

        mock_page.evaluate = AsyncMock(
            return_value={"status": 200, "body": {"url": presigned_url}}
        )
        uploader.page = mock_page

        with (
            patch.object(
                uploader,
                "_resolve_notebook_entry",
                new_callable=AsyncMock,
                return_value={"id": file_id, "_directoryId": ROOT_ID},
            ),
            patch("paia_supernote.uploader.httpx.AsyncClient") as mock_client_class,
        ):

            mock_response = Mock()
            mock_response.content = expected_bytes
            mock_response.raise_for_status = Mock()

            mock_client = AsyncMock()
            mock_client.get = AsyncMock(return_value=mock_response)
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=None)
            mock_client_class.return_value = mock_client

            result = await uploader.download_notebook("Quick.note")

            assert result == expected_bytes
            mock_client.get.assert_called_once_with(presigned_url, timeout=120.0)

    @pytest.mark.asyncio
    async def test_download_notebook_raises_on_missing_url_in_response(self, uploader):
        """Test that download_notebook raises RuntimeError when API returns no URL."""
        mock_page = Mock()
        mock_page.evaluate = AsyncMock(
            return_value={"status": 200, "body": {"success": True}}  # no 'url' key
        )
        uploader.page = mock_page

        with patch.object(
            uploader, "_resolve_notebook_entry", new_callable=AsyncMock, return_value={"id": "some-id", "_directoryId": ROOT_ID}
        ):
            with pytest.raises(RuntimeError, match="No URL"):
                await uploader.download_notebook("Quick.note")

    @pytest.mark.asyncio
    async def test_api_call_recovers_when_page_target_is_closed(self, uploader):
        """_api_call restarts the session once when the Playwright target is closed."""
        dead_page = Mock()
        dead_page.evaluate = AsyncMock(
            side_effect=RuntimeError(
                "Page.evaluate: Target page, context or browser has been closed"
            )
        )
        live_page = Mock()
        live_page.evaluate = AsyncMock(
            return_value={"status": 200, "body": {"success": True}}
        )
        uploader.page = dead_page

        async def fake_start() -> None:
            uploader.page = live_page

        with (
            patch.object(uploader, "stop", new_callable=AsyncMock) as mock_stop,
            patch.object(uploader, "start", side_effect=fake_start) as mock_start,
        ):
            result = await uploader._api_call("/api/file/list/query", {"pageNo": 1})

        assert result == {"status": 200, "body": {"success": True}}
        mock_stop.assert_awaited_once()
        mock_start.assert_awaited_once()
        dead_page.evaluate.assert_awaited_once()
        live_page.evaluate.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_ensure_authenticated_recovers_when_page_target_is_closed(
        self, uploader
    ):
        """Restart the session once when the API probe hits a closed page target."""
        closed_err = RuntimeError(
            "Page.evaluate: Target page, context or browser has been closed"
        )
        dead_page = Mock()
        dead_page.evaluate = AsyncMock(side_effect=closed_err)
        live_page = Mock()
        live_page.evaluate = AsyncMock(
            return_value={"status": 200, "body": {"userFileVOList": []}}
        )
        uploader.page = dead_page

        async def fake_start() -> None:
            uploader.page = live_page

        with (
            patch.object(uploader, "stop", new_callable=AsyncMock) as mock_stop,
            patch.object(uploader, "start", side_effect=fake_start) as mock_start,
            patch.object(
                uploader, "_interactive_reauth", new_callable=AsyncMock
            ) as mock_reauth,
        ):
            await uploader._ensure_authenticated()

        mock_stop.assert_awaited_once()
        mock_start.assert_awaited_once()
        mock_reauth.assert_not_called()

    @pytest.mark.asyncio
    async def test_api_call_takes_a_fresh_token_per_call_and_retries_on_403(
        self, uploader
    ):
        """Each call fetches /api/csrf then POSTs; a 403 is retried the same way.

        2026-12-07: the cloud rotates the XSRF token on every request from any
        client on the shared session, so the cookie the old code sent was stale
        by finish. The old retry reloaded the page and re-sent that same stale
        cookie.
        """
        mock_page = Mock()
        mock_page.evaluate = AsyncMock(
            side_effect=[
                {
                    "status": 403,
                    "body": '{"error":"CSRF token validation failed",'
                    '"code":"CSRF_TOKEN_EXPIRED"}',
                },
                {
                    "status": 200,
                    "body": {"success": True},
                },
            ]
        )
        mock_page.goto = AsyncMock()
        uploader.page = mock_page

        result = await uploader._api_call("/api/file/list/query", {"pageNo": 1})

        assert result == {"status": 200, "body": {"success": True}}
        assert mock_page.evaluate.await_count == 2
        for call in mock_page.evaluate.await_args_list:
            script = call.args[0]
            assert "fetch('/api/csrf'" in script
            assert "csrf.headers.get('x-xsrf-token') || cookieToken" in script
            assert script.index("/api/csrf") < script.index("fetch(endpoint")
        mock_page.goto.assert_not_awaited()  # no reload-and-hope

    @pytest.mark.asyncio
    async def test_api_call_gives_up_after_bounded_403_retries(self, uploader):
        """A 403 on every attempt is the caller's to raise (a dead session)."""
        uploader.CSRF_RETRY_BACKOFF_SECONDS = 0
        mock_page = Mock()
        mock_page.evaluate = AsyncMock(
            return_value={"status": 403, "body": '{"code":"CSRF_TOKEN_EXPIRED"}'}
        )
        uploader.page = mock_page

        result = await uploader._api_call("/api/file/list/query", {"pageNo": 1})

        assert result["status"] == 403
        assert mock_page.evaluate.await_count == uploader.CSRF_RETRY_ATTEMPTS

    @pytest.mark.asyncio
    async def test_api_call_does_not_retry_a_401(self, uploader):
        """401 is a dead session, not a rotated token: re-auth, not retry."""
        mock_page = Mock()
        mock_page.evaluate = AsyncMock(
            return_value={"status": 401, "body": ""}
        )
        uploader.page = mock_page

        result = await uploader._api_call("/api/file/list/query", {"pageNo": 1})

        assert result["status"] == 401
        assert mock_page.evaluate.await_count == 1

    @pytest.mark.asyncio
    async def test_api_call_is_wrapped_by_cloud_api_lock(self, uploader):
        """Cloud API calls should serialize across uploader instances."""
        events: list[str] = []

        @asynccontextmanager
        async def fake_lock():
            events.append("lock_enter")
            try:
                yield
            finally:
                events.append("lock_exit")

        mock_page = Mock()

        async def evaluate(*_args, **_kwargs):
            events.append("evaluate")
            return {"status": 200, "body": {"success": True}}

        mock_page.evaluate = AsyncMock(side_effect=evaluate)
        uploader.page = mock_page

        with patch.object(uploader, "_cloud_api_lock", fake_lock):
            result = await uploader._api_call("/api/file/list/query", {"pageNo": 1})

        assert result == {"status": 200, "body": {"success": True}}
        assert events == ["lock_enter", "evaluate", "lock_exit"]

    @pytest.mark.asyncio
    async def test_refresh_csrf_token_prefers_the_csrf_route(self, uploader):
        """A fresh token comes from GET /api/csrf (the SPA's source), no reload."""
        mock_page = Mock()
        mock_page.url = "https://cloud.supernote.com/#/home"
        mock_page.evaluate = AsyncMock(
            return_value={"status": 200, "token": "fresh-token"}
        )
        mock_page.goto = AsyncMock()
        uploader.page = mock_page

        await uploader._refresh_csrf_token()

        assert mock_page.evaluate.await_count == 1
        assert "/api/csrf" in mock_page.evaluate.call_args.args[0]
        assert "x-xsrf-token" in mock_page.evaluate.call_args.args[0]
        mock_page.goto.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_refresh_csrf_token_lands_on_the_cloud_origin_first(self, uploader):
        """A fresh page is about:blank: no origin, no cookies. Land before fetching."""
        mock_page = Mock()
        mock_page.url = "about:blank"
        mock_page.evaluate = AsyncMock(
            return_value={"status": 200, "token": "fresh-token"}
        )
        mock_page.goto = AsyncMock()
        uploader.page = mock_page

        await uploader._refresh_csrf_token()

        mock_page.goto.assert_awaited_once_with(
            "https://cloud.supernote.com/#/home",
            wait_until="domcontentloaded",
        )
        assert mock_page.evaluate.await_count == 1

    @pytest.mark.asyncio
    async def test_refresh_csrf_token_falls_back_to_the_app_route(self, uploader):
        """Without a token from the csrf route, reload the shell for the cookie."""
        mock_page = Mock()
        mock_page.url = "https://cloud.supernote.com/#/home"
        mock_page.evaluate = AsyncMock(return_value={"status": 403, "token": None})
        mock_page.goto = AsyncMock()
        mock_page.wait_for_function = AsyncMock()
        uploader.page = mock_page

        await uploader._refresh_csrf_token()

        mock_page.goto.assert_awaited_once_with(
            "https://cloud.supernote.com/#/home",
            wait_until="domcontentloaded",
        )
        mock_page.wait_for_function.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_list_note_files_raises_auth_error_on_401(self, uploader):
        """Auth failures must not be collapsed into an empty Note folder listing."""
        uploader._api_call = AsyncMock(return_value={"status": 401, "body": ""})

        with pytest.raises(UploadAuthError, match="list/query returned 401"):
            await uploader._list_note_files()


# --- Folder support: resolve notebooks across Cloud subfolders ----------------

COS_ID = "1283876382790647808"
ROOT_ID = SupernoteUploader.NOTE_FOLDER_ID
FOLDER_TREE = {
    ROOT_ID: [
        {"id": "mgmt-1", "fileName": "Mgmt.note", "isFolder": "N"},
        {"id": COS_ID, "fileName": "cos", "isFolder": "Y"},
    ],
    COS_ID: [
        {"id": "lfw-1", "fileName": "LFW.note", "isFolder": "N"},
        {"id": "synth-1", "fileName": "Synth.note", "isFolder": "N"},
        {"id": "nav-1", "fileName": "Navicyte.note", "isFolder": "N"},
    ],
}


def _listing_api(tree):
    async def _api(endpoint, body):
        if endpoint == "/api/file/list/query":
            return {
                "status": 200,
                "body": {"userFileVOList": list(tree.get(body["directoryId"], []))},
            }
        raise AssertionError(f"unexpected api call {endpoint}")

    return _api


class TestFolderSupport:
    """Notebooks in Cloud subfolders (cos/, know/) must be resolvable by name."""

    @pytest.mark.asyncio
    async def test_resolve_root_notebook_does_not_recurse(self, uploader):
        seen = []

        async def api(endpoint, body):
            seen.append(body["directoryId"])
            return {
                "status": 200,
                "body": {"userFileVOList": list(FOLDER_TREE.get(body["directoryId"], []))},
            }

        uploader._api_call = api
        entry = await uploader._resolve_notebook_entry("Mgmt.note")
        assert entry is not None and entry["id"] == "mgmt-1"
        assert entry["_directoryId"] == ROOT_ID
        assert seen == [ROOT_ID]  # root hit short-circuits; no subfolder queries

    @pytest.mark.asyncio
    async def test_resolve_recurses_into_subfolder(self, uploader):
        uploader._api_call = _listing_api(FOLDER_TREE)
        entry = await uploader._resolve_notebook_entry("LFW.note")
        assert entry is not None and entry["id"] == "lfw-1"
        assert entry["_directoryId"] == COS_ID

    @pytest.mark.asyncio
    async def test_resolve_returns_none_when_absent(self, uploader):
        uploader._api_call = _listing_api(FOLDER_TREE)
        assert await uploader._resolve_notebook_entry("Ghost.note") is None

    @pytest.mark.asyncio
    async def test_resolve_location_defaults_new_notebook_to_root(self, uploader):
        uploader._api_call = _listing_api(FOLDER_TREE)
        file_id, directory_id = await uploader._resolve_notebook_location("NewBook.note")
        assert file_id is None
        assert directory_id == ROOT_ID  # new notebooks upload to the root Note folder

    @pytest.mark.asyncio
    async def test_download_notebook_resolves_subfolder_notebook(self, uploader):
        uploader.page = Mock()

        async def api(endpoint, body):
            if endpoint == "/api/file/list/query":
                return {
                    "status": 200,
                    "body": {"userFileVOList": list(FOLDER_TREE.get(body["directoryId"], []))},
                }
            if endpoint == "/api/file/download/url":
                assert body["id"] == "lfw-1"  # resolved cos/ file id, not a root miss
                return {"status": 200, "body": {"url": "https://s3.example.com/lfw"}}
            raise AssertionError(endpoint)

        uploader._api_call = api
        with (
            patch.object(uploader, "_ensure_authenticated", new_callable=AsyncMock),
            patch("paia_supernote.uploader.httpx.AsyncClient") as mock_client_cls,
        ):
            client = AsyncMock()
            resp = Mock()
            resp.content = b"lfw-bytes"
            resp.raise_for_status = Mock()
            client.get = AsyncMock(return_value=resp)
            client.__aenter__ = AsyncMock(return_value=client)
            client.__aexit__ = AsyncMock(return_value=False)
            mock_client_cls.return_value = client

            data = await uploader.download_notebook("LFW.note")
            assert data == b"lfw-bytes"

    @pytest.mark.asyncio
    async def test_upload_threads_subfolder_directory_into_apply_and_finish(
        self, uploader, mock_note_file
    ):
        uploader.page = Mock()
        order: list[str] = []
        with replace_steps(
            uploader,
            _resolve_notebook_location=AsyncMock(return_value=("lfw-1", COS_ID)),
            _delete_by_ids=AsyncMock(
                side_effect=lambda ids, **_kwargs: order.append("delete")
            ),
            _initiate_upload_with_recovery=AsyncMock(return_value={}),
            _upload_to_s3=AsyncMock(),
            _finish_upload=AsyncMock(),
            _verify_cloud_copy=AsyncMock(
                return_value=True, side_effect=lambda *a: order.append("verify")
            ),
            _rename_cloud_file=AsyncMock(
                side_effect=lambda *a: order.append("rename")
            ),
        ) as steps:
            result = await uploader.upload_notebook(mock_note_file, "LFW.note")
            assert result is True
            steps._delete_by_ids.assert_awaited_once_with(
                ["lfw-1"], directory_id=COS_ID
            )  # the cos/ copy by id, in the folder it lives in
            _, apply_kwargs = steps._initiate_upload_with_recovery.call_args
            assert apply_kwargs.get("directory_id") == COS_ID
            _, finish_kwargs = steps._finish_upload.call_args
            assert finish_kwargs.get("directory_id") == COS_ID
            # the old copy goes only once the staged copy is verified, then the name
            assert order == ["verify", "delete", "rename"]

    @pytest.mark.asyncio
    async def test_upload_new_notebook_defaults_to_root_folder(self, uploader, mock_note_file):
        uploader.page = Mock()
        with replace_steps(
            uploader,
            _resolve_notebook_location=AsyncMock(return_value=(None, ROOT_ID)),
            _delete_by_ids=AsyncMock(),
            _initiate_upload_with_recovery=AsyncMock(return_value={}),
            _upload_to_s3=AsyncMock(),
            _finish_upload=AsyncMock(),
        ) as steps:
            await uploader.upload_notebook(mock_note_file, "NewBook.note")
            steps._delete_by_ids.assert_not_awaited()  # nothing existing to delete
            _, apply_kwargs = steps._initiate_upload_with_recovery.call_args
            assert apply_kwargs.get("directory_id") == ROOT_ID


class TestStopTeardown:
    """stop() must guarantee the teardown of the playwright session.

    `playwright.stop()` only closes the driver's stdin and waits for the
    process to exit. A driver that ignores stdin-close hangs that wait; the
    STOP_TIMEOUT around it cancels it mid-flight; and everything the old
    connection holds used to stay alive in the event loop afterwards — the
    driver process, the pending Connection.run() task, its registered pipe
    reader. On m3 (2026-11-17) that left eleven orphaned playwright node
    drivers after eleven days of organizer restarts, one broken
    Connection.run() per restart in organizer.stderr.log, and a
    main-thread asyncio loop that never idles with zero clients.
    """

    @staticmethod
    def _fake_playwright() -> tuple:
        """A playwright handle whose internals match the real object's shape:
        _impl_obj._connection._transport._proc, plus a stop() coroutine."""
        proc = Mock(returncode=None)
        proc.kill = Mock()
        proc.wait = AsyncMock(return_value=9)
        transport = Mock()
        transport._proc = proc
        connection = Mock()
        connection._transport = transport
        impl = Mock()
        impl._connection = connection
        handle = Mock()
        handle._impl_obj = impl
        return handle, transport, proc

    @pytest.mark.asyncio
    async def test_stop_kills_the_driver_when_stop_will_not_finish(self, uploader):
        """A hung stop() is cancelled by its bound, and the session it was
        closing is torn down anyway: the driver is killed and reaped, so no
        half-closed connection survives into the next start()."""

        async def hang_forever():
            await asyncio.sleep(60)

        handle, transport, proc = self._fake_playwright()
        handle.stop = AsyncMock(side_effect=hang_forever)
        uploader._playwright = handle
        with patch.object(SupernoteUploader, "STOP_TIMEOUT", 0.05):
            await asyncio.wait_for(uploader.stop(), timeout=5)
        handle.stop.assert_awaited_once()  # the graceful close is tried first
        transport.request_stop.assert_called()  # tell the transport loop to stop
        proc.kill.assert_called_once()  # the guarantee: the driver cannot outlive the session
        proc.wait.assert_awaited_once()  # and it is reaped, not left for init

    @pytest.mark.asyncio
    async def test_stop_never_kills_a_driver_that_exited_gracefully(self, uploader):
        """A stop() that finishes on its own is the happy path: nothing is
        killed, the library closed the session itself."""
        handle, transport, proc = self._fake_playwright()
        handle.stop = AsyncMock(return_value=None)
        uploader._playwright = handle
        await uploader.stop()
        handle.stop.assert_awaited_once()
        proc.kill.assert_not_called()
        transport.request_stop.assert_not_called()

    @pytest.mark.asyncio
    async def test_stop_survives_a_handle_without_playwright_internals(self, uploader):
        """A handle missing the private attributes (a newer playwright, a
        test double) degrades to best-effort: stop() still returns, raises
        nothing, and clears the session."""
        uploader._playwright = object()  # no .stop, no internals
        with patch.object(SupernoteUploader, "STOP_TIMEOUT", 0.05):
            await asyncio.wait_for(uploader.stop(), timeout=5)
        assert uploader._playwright is None

    @pytest.mark.asyncio
    async def test_stop_clears_the_session_even_on_the_force_path(self, uploader):
        handle, transport, proc = self._fake_playwright()
        handle.stop = AsyncMock(side_effect=RuntimeError("already closing"))
        uploader._playwright = handle
        await uploader.stop()
        handle.stop.assert_awaited_once()
        proc.kill.assert_called_once()
        assert uploader._playwright is None

    @pytest.mark.asyncio
    async def test_force_path_kills_the_browsers_the_dead_driver_leaves_behind(self):
        """A killed driver cannot close the browser it launched, and the shell
        is reparented to launchd and outlives every restart (m3, 2026-12-13:
        191 such shells at ppid=1 pinned the box). The force path must take the
        driver's children with it. Real processes: a driver stand-in that
        spawns one child, the way the Playwright driver spawns chromium."""
        uploader = SupernoteUploader()
        driver, browser = _spawn_driver_with_child()
        try:
            uploader._playwright = _handle_over(driver)
            uploader._playwright.stop = AsyncMock(side_effect=RuntimeError("no stop"))
            with patch.object(SupernoteUploader, "STOP_TIMEOUT", 5.0):
                await asyncio.wait_for(uploader.stop(), timeout=15)
            assert _wait_gone(driver.pid), "the driver must be killed"
            assert _wait_gone(browser), "the browser it launched must go too"
        finally:
            _reap_quietly(driver.pid, browser)

    @pytest.mark.asyncio
    async def test_force_path_leaves_a_process_outside_the_driver_tree_alone(self):
        """The sweep reaches the driver's own tree and nothing else: a browser
        with a live parent is somebody's running session."""
        uploader = SupernoteUploader()
        driver, browser = _spawn_driver_with_child()
        bystander = subprocess.Popen(["sleep", "60"])
        try:
            uploader._playwright = _handle_over(driver)
            uploader._playwright.stop = AsyncMock(side_effect=RuntimeError("no stop"))
            with patch.object(SupernoteUploader, "STOP_TIMEOUT", 5.0):
                await asyncio.wait_for(uploader.stop(), timeout=15)
            assert _wait_gone(browser), "the browser must be killed"
            assert bystander.poll() is None, "a process outside the tree must survive"
        finally:
            _reap_quietly(driver.pid, browser, bystander.pid)

    def test_descendant_pids_lists_a_real_tree_parents_first(self):
        driver, browser = _spawn_driver_with_child()
        try:
            kids = SupernoteUploader._descendant_pids(driver.pid)
            assert browser in kids
        finally:
            _reap_quietly(driver.pid, browser)


class _AsyncPopen:
    """A real process with the async shape the force path awaits."""

    def __init__(self, popen: subprocess.Popen) -> None:
        self._popen = popen
        self.pid = popen.pid
        self.returncode = None

    def kill(self) -> None:
        self._popen.kill()

    async def wait(self) -> int:
        self.returncode = self._popen.wait(timeout=5)
        return self.returncode


def _spawn_driver_with_child() -> tuple:
    """A stand-in for the Playwright driver: spawns one child, prints its pid, waits."""
    driver = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import subprocess, sys\n"
            "child = subprocess.Popen(['sleep', '60'])\n"
            "print(child.pid, flush=True)\n"
            "child.wait()\n",
        ],
        stdout=subprocess.PIPE,
        text=True,
    )
    child_pid = int(driver.stdout.readline().strip())
    return driver, child_pid


def _handle_over(popen: subprocess.Popen) -> Mock:
    """A playwright handle whose driver process is the real one, no internals."""
    transport = Mock()
    transport._proc = _AsyncPopen(popen)
    connection = Mock()
    connection._transport = transport
    impl = Mock()
    impl._connection = connection
    handle = Mock()
    handle._impl_obj = impl
    handle.stop = AsyncMock(return_value=None)
    return handle


def _reap_quietly(*pids: int) -> None:
    """SIGKILL whatever of these is still running; gone is fine."""
    for pid in pids:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass


def _wait_gone(pid: int, seconds: float = 3.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except OSError:
            return True
        # a killed but unreaped child still answers kill(0); ask ps for its state
        state = subprocess.run(
            ["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True
        ).stdout.strip()
        if not state or state.startswith("Z"):
            return True
        time.sleep(0.05)
    return False


class _FakeResponse:
    def __init__(self, content: bytes = b"") -> None:
        self.content = content

    def raise_for_status(self) -> None:
        return None


class FakeHttpClient:
    """Stands in for httpx.AsyncClient: the S3 PUT stores bytes, a GET returns them."""

    def __init__(self, cloud: "FakeCloud") -> None:
        self._cloud = cloud

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def put(self, url, content=b"", headers=None, timeout=None):
        stored = self._cloud.put_override or bytes(content)
        self._cloud.s3[urlparse(url).path.lstrip("/")] = stored
        self._cloud.events.append("s3-put")
        return _FakeResponse()

    async def get(self, url, timeout=None):
        record = self._cloud.records[url.rsplit("/", 1)[-1]]
        return _FakeResponse(record["bytes"])


class FakeCloud:
    """An in-memory Supernote Cloud behind the uploader's real ``_api_call`` boundary.

    Records come into being only through ``upload/finish`` (as on the real
    cloud); ``apply`` hands out an S3 slot; ``delete`` removes records by id;
    ``rename`` changes a record's name and refuses a duplicate with E0304.
    ``events`` is the order of cloud calls (and the S3 PUT) for order asserts.
    """

    def __init__(
        self,
        files: dict[str, bytes] | None = None,
        subfolders: dict[str, dict[str, bytes]] | None = None,
    ) -> None:
        self.root = SupernoteUploader.NOTE_FOLDER_ID
        self.records: dict[str, dict] = {}
        self.s3: dict[str, bytes] = {}
        self.calls: list[tuple[str, dict]] = []
        self.events: list[str] = []
        self.fail_next_finish: dict | None = None
        self.fail_rename: dict | None = None
        self.rename_divert: tuple[str, str] | None = None
        self.put_override: bytes | None = None
        self.folders: dict[str, str] = {}
        self._next_id = 0
        for name, data in (files or {}).items():
            self._record(name, self.root, data)
        for folder_name, members in (subfolders or {}).items():
            self._next_id += 1
            folder_id = f"folder-{self._next_id}"
            self.folders[folder_id] = folder_name
            for name, data in members.items():
                self._record(name, folder_id, data)

    def _record(self, name: str, directory_id: str, data: bytes) -> dict:
        self._next_id += 1
        record = {
            "id": str(self._next_id),
            "fileName": name,
            "directoryId": directory_id,
            "bytes": data,
            "key": f"inner/{name}",
            # Pre-existing files read as an hour old; a test sets a fresh
            # updateTime on purpose when it wants an in-flight staging copy.
            "updateTime": int((time.time() - 3600) * 1000),
        }
        self.s3[record["key"]] = data
        self.records[record["id"]] = record
        return record

    def names(self) -> list[str]:
        return sorted(r["fileName"] for r in self.records.values())

    def bytes_of(self, name: str) -> bytes | None:
        for record in self.records.values():
            if record["fileName"] == name:
                return record["bytes"]
        return None

    def endpoints(self) -> list[str]:
        return [endpoint for endpoint, _ in self.calls]

    async def api_call(self, endpoint: str, body: dict) -> dict:
        self.calls.append((endpoint, dict(body)))
        self.events.append(endpoint)
        if endpoint == "/api/file/list/query":
            entries = [
                {
                    "id": r["id"],
                    "fileName": r["fileName"],
                    "isFolder": "N",
                    "updateTime": r["updateTime"],
                }
                for r in self.records.values()
                if r["directoryId"] == body["directoryId"]
            ]
            entries += [
                {"id": folder_id, "fileName": name, "isFolder": "Y"}
                for folder_id, name in self.folders.items()
                if body["directoryId"] == self.root
            ]
            return {"status": 200, "body": {"userFileVOList": entries}}
        if endpoint == "/api/file/upload/apply":
            key = f"inner/{body['fileName']}"
            existing = next(
                (
                    s3_key
                    for s3_key, data in self.s3.items()
                    if hashlib.md5(data).hexdigest() == body["md5"]
                ),
                None,
            )
            if existing is not None:
                # E0310: identical bytes already held; finish links that key.
                return {
                    "status": 200,
                    "body": {"success": False, "errorCode": "E0310", "url": existing},
                }
            return {
                "status": 200,
                "body": {
                    "success": True,
                    "url": f"https://s3.example.com/{key}",
                    "s3Authorization": "auth",
                    "xamzDate": "date",
                    "fileServer": "2",
                },
            }
        if endpoint == "/api/file/upload/finish":
            if self.fail_next_finish is not None:
                failure, self.fail_next_finish = self.fail_next_finish, None
                return failure
            data = self.s3[body["innerName"]]
            self._record(body["fileName"], body["directoryId"], data)
            return {"status": 200, "body": {"success": True}}
        if endpoint == "/api/file/delete":
            for file_id in body["idList"]:
                self.records.pop(file_id, None)
            return {"status": 200, "body": {"success": True}}
        if endpoint == "/api/file/rename":
            if self.fail_rename is not None:
                failure, self.fail_rename = self.fail_rename, None
                return failure
            record = self.records[body["id"]]
            clash = any(
                r["fileName"] == body["newName"]
                and r["directoryId"] == record["directoryId"]
                for r in self.records.values()
            )
            if clash:
                return {"status": 200, "body": {"success": False, "errorCode": "E0304"}}
            record["fileName"] = body["newName"]
            if self.rename_divert and body["newName"] == self.rename_divert[0]:
                # the cloud's own conflict rule: the file lands under a
                # NAME_CONFLICT_<stamp>.note instead of the requested name
                record["fileName"] = self.rename_divert[1]
            return {"status": 200, "body": {"success": True}}
        if endpoint == "/api/file/download/url":
            return {"status": 200, "body": {"url": f"fake://download/{body['id']}"}}
        if endpoint == "/api/file/folder/add":
            name = body["fileName"].strip()
            existing = [fid for fid, n in self.folders.items() if n == name]
            if existing:
                return {"status": 200, "body": {"success": False, "errorCode": "E0301"}}
            self._next_id += 1
            folder_id = f"folder-{self._next_id}"
            self.folders[folder_id] = name
            return {"status": 200, "body": {"success": True}}
        if endpoint == "/api/file/move":
            for record in self.records.values():
                if record["id"] in body["idList"]:
                    record["directoryId"] = body["goDirectoryId"]
            return {"status": 200, "body": {"success": True}}
        raise AssertionError(f"unexpected endpoint {endpoint}")


class TestUploadNeverLeavesZeroCopies:
    """2026-12-07: the uploader deleted the cloud notebook before finish linked
    the new file; a 403 at finish left no Mgmt.note at all. The cloud must
    hold a copy at every point of the replace."""

    @staticmethod
    def _no_waits(uploader: SupernoteUploader) -> None:
        uploader.SETTLE_SECONDS = 0
        uploader.ABSENT_POLL_SECONDS = 0
        uploader.VERIFY_POLL_SECONDS = 0

    def _wired(self, uploader: SupernoteUploader, cloud: FakeCloud):
        self._no_waits(uploader)
        uploader.page = Mock()
        return (
            patch.object(uploader, "_ensure_authenticated", new_callable=AsyncMock),
            patch.object(uploader, "_api_call", new=cloud.api_call),
            patch(
                "paia_supernote.uploader.httpx.AsyncClient",
                new=lambda: FakeHttpClient(cloud),
            ),
        )

    @pytest.mark.asyncio
    async def test_failed_finish_leaves_the_old_notebook_in_the_cloud(
        self, uploader, tmp_path
    ):
        cloud = FakeCloud({"Mgmt.note": b"old-mgmt-bytes"})
        local = tmp_path / "Mgmt.note"
        local.write_bytes(b"new-mgmt-bytes")
        cloud.fail_next_finish = {
            "status": 403,
            "body": '{"code":"CSRF_TOKEN_EXPIRED"}',
        }

        auth, api, http = self._wired(uploader, cloud)
        with auth, api, http:
            with pytest.raises(RuntimeError, match="finish"):
                await uploader.upload_notebook(str(local), "Mgmt.note")

        assert cloud.names() == ["Mgmt.note"]
        assert cloud.bytes_of("Mgmt.note") == b"old-mgmt-bytes"
        assert "/api/file/delete" not in cloud.endpoints()

    @pytest.mark.asyncio
    async def test_replace_stages_verifies_then_swaps(self, uploader, tmp_path):
        """One Mgmt.note at the end with the new bytes, nothing staged left over."""
        cloud = FakeCloud({"Mgmt.note": b"old-mgmt-bytes"})
        local = tmp_path / "Mgmt.note"
        local.write_bytes(b"new-mgmt-bytes")
        staging = staging_name_for("Mgmt.note")

        auth, api, http = self._wired(uploader, cloud)
        with auth, api, http:
            assert await uploader.upload_notebook(str(local), "Mgmt.note") is True

        assert cloud.names() == ["Mgmt.note"]
        assert cloud.bytes_of("Mgmt.note") == b"new-mgmt-bytes"
        order = cloud.endpoints()
        assert (
            order.index("/api/file/upload/finish")
            < order.index("/api/file/download/url")
            < order.index("/api/file/delete")
            < order.index("/api/file/rename")
        )
        # apply and finish were for the staging name, never the real one
        for endpoint, body in cloud.calls:
            if endpoint in ("/api/file/upload/apply", "/api/file/upload/finish"):
                assert body["fileName"] == staging
        rename_body = next(b for e, b in cloud.calls if e == "/api/file/rename")
        assert rename_body["newName"] == "Mgmt.note"

    @pytest.mark.asyncio
    async def test_failed_rename_after_delete_leaves_the_verified_staged_copy(
        self, uploader, tmp_path
    ):
        """Between the delete and the rename the cloud still holds the new bytes."""
        staging = staging_name_for("Mgmt.note")
        cloud = FakeCloud({"Mgmt.note": b"old-mgmt-bytes"})
        local = tmp_path / "Mgmt.note"
        local.write_bytes(b"new-mgmt-bytes")
        cloud.fail_rename = {"status": 200, "body": {"success": False, "errorCode": "E0304"}}

        auth, api, http = self._wired(uploader, cloud)
        with auth, api, http:
            with pytest.raises(RuntimeError, match="paia-uploading"):
                await uploader.upload_notebook(str(local), "Mgmt.note")

        assert cloud.names() == [staging]
        assert cloud.bytes_of(staging) == b"new-mgmt-bytes"

    @pytest.mark.asyncio
    async def test_stale_staging_from_an_interrupted_replace_is_discarded(
        self, uploader, tmp_path
    ):
        """A leftover staging copy is removed first; it is never his only copy."""
        staging = staging_name_for("Mgmt.note")
        cloud = FakeCloud(
            {"Mgmt.note": b"old-mgmt-bytes", staging: b"half-done-bytes"}
        )
        local = tmp_path / "Mgmt.note"
        local.write_bytes(b"new-mgmt-bytes")

        auth, api, http = self._wired(uploader, cloud)
        with auth, api, http:
            assert await uploader.upload_notebook(str(local), "Mgmt.note") is True

        assert cloud.names() == ["Mgmt.note"]
        assert cloud.bytes_of("Mgmt.note") == b"new-mgmt-bytes"
        deletes = [b for e, b in cloud.calls if e == "/api/file/delete"]
        assert [b["idList"] for b in deletes] == [["2"], ["1"]]

    @pytest.mark.asyncio
    async def test_staged_copy_that_reads_back_different_leaves_the_old_copy(
        self, uploader, tmp_path
    ):
        """A finish response is not proof: the read-back must match the local file."""
        cloud = FakeCloud({"Mgmt.note": b"old-mgmt-bytes"})
        cloud.put_override = b"truncated-on-the-way"
        local = tmp_path / "Mgmt.note"
        local.write_bytes(b"new-mgmt-bytes")

        auth, api, http = self._wired(uploader, cloud)
        with auth, api, http:
            with pytest.raises(RuntimeError, match="not the local file"):
                await uploader.upload_notebook(str(local), "Mgmt.note")

        assert cloud.names() == ["Mgmt.note", staging_name_for("Mgmt.note")]
        assert cloud.bytes_of("Mgmt.note") == b"old-mgmt-bytes"
        assert "/api/file/delete" not in cloud.endpoints()

    @pytest.mark.asyncio
    async def test_conflict_copy_in_another_folder_does_not_block_the_upload(
        self, uploader, tmp_path
    ):
        """An archived conflict copy is history, not an ambiguity in the folder.

        The guard walked every subfolder, so a conflict copy moved to
        Note/_archive/ went on refusing every upload of the notebook.
        """
        archived = "Mgmt_CONFLICT_20261207072326524.note"
        cloud = FakeCloud(
            {"Mgmt.note": b"old-mgmt-bytes"},
            subfolders={"_archive": {archived: b"the-morning-restore"}},
        )
        local = tmp_path / "Mgmt.note"
        local.write_bytes(b"new-mgmt-bytes")

        auth, api, http = self._wired(uploader, cloud)
        with auth, api, http:
            assert await uploader.upload_notebook(str(local), "Mgmt.note") is True

        assert cloud.names() == ["Mgmt.note", archived]
        assert cloud.bytes_of("Mgmt.note") == b"new-mgmt-bytes"
        assert cloud.bytes_of(archived) == b"the-morning-restore"

    @pytest.mark.asyncio
    async def test_conflict_copy_in_the_notebooks_own_folder_still_blocks(
        self, uploader, tmp_path
    ):
        cloud = FakeCloud(
            {"Mgmt.note": b"old-mgmt-bytes", "Mgmt_CONFLICT_1.note": b"rival"}
        )
        local = tmp_path / "Mgmt.note"
        local.write_bytes(b"new-mgmt-bytes")

        auth, api, http = self._wired(uploader, cloud)
        with auth, api, http:
            with pytest.raises(SupernoteUploadConflictError, match="blocking cloud copies"):
                await uploader.upload_notebook(str(local), "Mgmt.note")

        assert "/api/file/upload/apply" not in cloud.endpoints()

    @pytest.mark.asyncio
    async def test_stale_staging_with_no_target_is_recovered_not_discarded(
        self, uploader, tmp_path
    ):
        """A leftover staging copy with no target is the only copy: it takes
        the name before anything else happens (bytes match: nothing to upload)."""
        staging = staging_name_for("Mgmt.note")
        cloud = FakeCloud({staging: b"new-mgmt-bytes"})
        local = tmp_path / "Mgmt.note"
        local.write_bytes(b"new-mgmt-bytes")

        auth, api, http = self._wired(uploader, cloud)
        with auth, api, http:
            assert await uploader.upload_notebook(str(local), "Mgmt.note") is True

        assert cloud.names() == ["Mgmt.note"]
        assert cloud.bytes_of("Mgmt.note") == b"new-mgmt-bytes"
        assert "/api/file/delete" not in cloud.endpoints()

    @pytest.mark.asyncio
    async def test_stale_staging_with_other_bytes_is_recovered_then_replaced(
        self, uploader, tmp_path
    ):
        """The leftover goes under the real name first, then the normal
        replace runs on top of it; a delete only ever follows a read-back."""
        staging = staging_name_for("Mgmt.note")
        cloud = FakeCloud({staging: b"earlier-attempt"})
        local = tmp_path / "Mgmt.note"
        local.write_bytes(b"new-mgmt-bytes")

        auth, api, http = self._wired(uploader, cloud)
        with auth, api, http:
            assert await uploader.upload_notebook(str(local), "Mgmt.note") is True

        assert cloud.names() == ["Mgmt.note"]
        assert cloud.bytes_of("Mgmt.note") == b"new-mgmt-bytes"
        order = cloud.events
        first_rename = order.index("/api/file/rename")
        assert first_rename < order.index("/api/file/upload/apply")
        assert order.index("/api/file/download/url") < order.index("/api/file/delete")
        assert order.count("/api/file/rename") == 2  # recover, then the swap

    @pytest.mark.asyncio
    async def test_archive_file_moves_a_conflict_copy_into_an_archive_folder(
        self, uploader, tmp_path
    ):
        """Archiving is a move, never a delete: the copy stays in the cloud,
        leaves the notebook's folder, and the upload is no longer refused."""
        archived = "Mgmt_CONFLICT_20261207072326524.note"
        cloud = FakeCloud({"Mgmt.note": b"old-mgmt-bytes", archived: b"the-morning-restore"})
        local = tmp_path / "Mgmt.note"
        local.write_bytes(b"new-mgmt-bytes")

        auth, api, http = self._wired(uploader, cloud)
        with auth, api, http:
            with pytest.raises(SupernoteUploadConflictError, match="blocking cloud copies"):
                await uploader.upload_notebook(str(local), "Mgmt.note")

            assert await uploader.archive_file(archived, "_archive") is True

            assert cloud.bytes_of(archived) == b"the-morning-restore"  # moved, not deleted
            folder_id = next(fid for fid, n in cloud.folders.items() if n == "_archive")
            record = next(r for r in cloud.records.values() if r["fileName"] == archived)
            assert record["directoryId"] == folder_id
            assert "/api/file/delete" not in cloud.endpoints()

            assert await uploader.upload_notebook(str(local), "Mgmt.note") is True
        assert cloud.names() == ["Mgmt.note", archived]

    @pytest.mark.asyncio
    async def test_archive_file_reuses_an_existing_archive_folder_and_refuses_the_unknown(
        self, uploader
    ):
        archived = "Quick_CONFLICT_1.note"
        cloud = FakeCloud(
            {archived: b"x"}, subfolders={"_archive": {"older.note": b"y"}}
        )
        auth, api, http = self._wired(uploader, cloud)
        with auth, api, http:
            assert await uploader.archive_file(archived, "_archive") is True
            folder_adds = [b for e, b in cloud.calls if e == "/api/file/folder/add"]
            assert folder_adds == []  # the folder was already there
            with pytest.raises(RuntimeError, match="not found"):
                await uploader.archive_file("Nope_CONFLICT_1.note", "_archive")

    @pytest.mark.asyncio
    async def test_rename_diverted_to_a_conflict_copy_fails_closed_with_the_recipe(
        self, uploader, tmp_path
    ):
        """Seen live once (2026-12-07): the cloud parks the renamed copy as
        NAME_CONFLICT_<stamp>. The new bytes are safe under that name; the
        upload says so and how to finish the swap."""
        parked = "Mgmt_CONFLICT_20261207075606346.note"
        cloud = FakeCloud({"Mgmt.note": b"old-mgmt-bytes"})
        cloud.rename_divert = ("Mgmt.note", parked)
        local = tmp_path / "Mgmt.note"
        local.write_bytes(b"new-mgmt-bytes")

        auth, api, http = self._wired(uploader, cloud)
        with auth, api, http:
            with pytest.raises(SupernoteUploadConflictError, match="parked the new copy as") as exc:
                await uploader.upload_notebook(str(local), "Mgmt.note")

        assert parked in str(exc.value)
        assert "Rename it to Mgmt.note" in str(exc.value)
        assert cloud.names() == [parked]
        assert cloud.bytes_of(parked) == b"new-mgmt-bytes"

    @pytest.mark.asyncio
    async def test_fresh_staging_copy_means_another_upload_is_in_flight(
        self, uploader, tmp_path
    ):
        """The upload lock is per-process: a seconds-old staging copy is someone
        else's upload in flight and is left alone; the upload refuses."""
        staging = staging_name_for("Mgmt.note")
        cloud = FakeCloud({"Mgmt.note": b"old-mgmt-bytes", staging: b"in-flight"})
        cloud.records["2"]["updateTime"] = int(time.time() * 1000) - 5_000
        local = tmp_path / "Mgmt.note"
        local.write_bytes(b"new-mgmt-bytes")

        auth, api, http = self._wired(uploader, cloud)
        with auth, api, http:
            with pytest.raises(SupernoteUploadConflictError, match="in flight"):
                await uploader.upload_notebook(str(local), "Mgmt.note")

        assert cloud.names() == ["Mgmt.note", staging]
        assert cloud.bytes_of(staging) == b"in-flight"
        assert "/api/file/delete" not in cloud.endpoints()
        assert "/api/file/upload/apply" not in cloud.endpoints()

    @pytest.mark.asyncio
    async def test_identical_bytes_already_in_place_upload_nothing(
        self, uploader, tmp_path
    ):
        """E0310 with the old copy already byte-identical: the replace is done."""
        cloud = FakeCloud({"Mgmt.note": b"same-bytes"})
        local = tmp_path / "Mgmt.note"
        local.write_bytes(b"same-bytes")

        auth, api, http = self._wired(uploader, cloud)
        with auth, api, http:
            assert await uploader.upload_notebook(str(local), "Mgmt.note") is True

        endpoints = cloud.endpoints()
        assert "/api/file/download/url" in endpoints  # it checked, not assumed
        for untouched in ("/api/file/upload/finish", "/api/file/delete", "/api/file/rename"):
            assert untouched not in endpoints
        assert cloud.names() == ["Mgmt.note"]

    @pytest.mark.asyncio
    async def test_new_notebook_is_staged_verified_and_renamed_into_place(
        self, uploader, tmp_path
    ):
        cloud = FakeCloud()
        local = tmp_path / "PaiaTest.note"
        local.write_bytes(b"fresh-bytes")

        auth, api, http = self._wired(uploader, cloud)
        with auth, api, http:
            assert await uploader.upload_notebook(str(local), "PaiaTest.note") is True

        assert cloud.names() == ["PaiaTest.note"]
        assert cloud.bytes_of("PaiaTest.note") == b"fresh-bytes"
        endpoints = cloud.endpoints()
        assert "/api/file/delete" not in endpoints
        assert "/api/file/rename" in endpoints

    @pytest.mark.asyncio
    async def test_subfolder_replace_stages_and_renames_in_that_folder(
        self, uploader, tmp_path
    ):
        cloud = FakeCloud(subfolders={"cos": {"LFW.note": b"old-lfw"}})
        local = tmp_path / "LFW.note"
        local.write_bytes(b"new-lfw")
        staging = staging_name_for("LFW.note")

        auth, api, http = self._wired(uploader, cloud)
        with auth, api, http:
            assert await uploader.upload_notebook(str(local), "LFW.note") is True

        assert cloud.names() == ["LFW.note"]
        assert cloud.bytes_of("LFW.note") == b"new-lfw"
        staged_at = next(
            r["directoryId"] for r in cloud.records.values() if r["fileName"] == "LFW.note"
        )
        assert staged_at in cloud.folders  # still in cos/, not a root copy
        apply_body = next(b for e, b in cloud.calls if e == "/api/file/upload/apply")
        assert apply_body["fileName"] == staging
        assert apply_body["directoryId"] == staged_at
