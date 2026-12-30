"""
ABOUTME: Supernote Cloud uploader — three-step flow (apply → S3 PUT → finish).
ABOUTME: Uses Playwright browser context for auth; httpx for the direct S3 PUT.

Upload flow (calibrated against live Supernote Cloud 2026-04-14):
  1. POST /api/file/upload/apply  → presigned S3 URL + s3Authorization + xamzDate
  2. PUT  <s3_url>                → S3 direct upload
                                      (Authorization + x-amz-date headers)
  3. POST /api/file/upload/finish → { innerName: <s3_object_key>, ... }

Replacing a notebook (2026-12-07, after a 403 at finish left no Mgmt.note in
the cloud): the new bytes are uploaded under a staging name and read back
before the old copy is removed, then renamed into place. See
``SupernoteUploader.upload_notebook``.

CSRF: the cloud rotates the XSRF token on every request, and the session is
shared (the service's own pollers, the CLI), so a token read from the cookie
a second ago can already be stale — that was the ``CSRF_TOKEN_EXPIRED`` at
finish on 2026-12-07. Every API call therefore takes a fresh token from
``GET /api/csrf`` (the SPA's source; response header ``x-xsrf-token``) in the
same breath as the request. See ``SupernoteUploader._api_call``.

All notebooks (Quick.note, LFW.note, Synth.note) live in the "Note" folder,
directoryId = NOTE_FOLDER_ID.  Files sync at SYNC_BASE on Mac.
"""

import asyncio
import fcntl
import hashlib
import os
import re
import signal
import subprocess
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import httpx
from playwright.async_api import (
    Browser,
    BrowserContext,
    Page,
    async_playwright,
)
from playwright.async_api import (
    Error as PlaywrightError,
)
from playwright.async_api import (
    TimeoutError as PlaywrightTimeoutError,
)

#: Seconds `ps` may take to list a dead driver's children during a force teardown.
_PS_TIMEOUT = 5.0


class UploadAuthError(Exception):
    """Raised when an upload API call returns 401/403, indicating session expiry."""


class UploadSyncInProgressError(RuntimeError):
    """Raised when Supernote Cloud reports the target is still syncing."""


class SupernoteUploadConflictError(RuntimeError):
    """Raised when a target has duplicate/conflict cloud copies."""


_UPLOAD_LOCKS: dict[str, asyncio.Lock] = {}


class SupernoteUploader:
    """Handles uploads to Supernote Cloud via Playwright browser automation."""

    CLOUD_URL = "https://cloud.supernote.com"
    CLOUD_HOME_URL = f"{CLOUD_URL}/#/home"
    SESSION_FILE = Path("~/.paia/supernote/session.json").expanduser()
    CLOUD_API_LOCK_FILE = Path("~/.paia/supernote/cloud-api.lock").expanduser()

    # All user notebooks live in the "Note" folder on the cloud
    NOTE_FOLDER_ID = "955311389939859457"

    # Local Partner-app sync path
    SYNC_BASE = Path(
        "~/Library/Containers/com.ratta.supernote/Data/Library/"
        "Application Support/com.ratta.supernote/908410628964298752/Supernote/Note"
    ).expanduser()

    # --- Wedge bounds (2026-10-26 incident) ---------------------------------
    # A stalled cloud.supernote.com response used to hang the browser-side
    # fetch inside page.evaluate forever, holding the cross-process cloud-api
    # lock and leaking one organizer request thread per poll until the
    # process hit its thread ceiling (49,885 "can't start new thread").
    # Every wait below is now bounded so a wedge fails fast and drains.

    #: Browser-side fetch abort deadline in _api_call (milliseconds).
    API_CALL_FETCH_TIMEOUT_MS = 60_000
    #: Max seconds to wait for the cross-process cloud-api lock.
    CLOUD_API_LOCK_TIMEOUT = 180.0
    #: Max seconds per close/stop await when tearing down a session.
    STOP_TIMEOUT = 15.0

    #: Max seconds per launch/restore await when starting a session.
    START_TIMEOUT = 30.0

    # --- Replace waits -------------------------------------------------------
    #: Seconds the cloud takes to settle a finished upload before listing it.
    SETTLE_SECONDS = 3.0
    #: Seconds between polls for a deleted name to leave the listing.
    ABSENT_POLL_SECONDS = 0.5
    #: Seconds between read-back attempts of a just-finished upload.
    VERIFY_POLL_SECONDS = 1.0
    #: Read-back attempts before the staged copy counts as unverified.
    VERIFY_ATTEMPTS = 10

    # --- CSRF retries ---------------------------------------------------------
    #: Attempts for a call the cloud answers 403. The XSRF token rotates on
    #: every request from any client on the shared session; the cloud-api
    #: lock keeps the /api/csrf + POST pair atomic against other lock-holders,
    #: and these retries cover a client that does not hold it. A dead session
    #: is 403 on every attempt and still surfaces as an auth error.
    CSRF_RETRY_ATTEMPTS = 4
    #: Base seconds between those attempts, scaled by the attempt number.
    CSRF_RETRY_BACKOFF_SECONDS = 0.25

    # --- Staging ownership -------------------------------------------------------
    #: A staging copy younger than this (seconds) is another process's upload
    #: in flight: the upload lock is per-process, so age is the only signal.
    STALE_STAGING_SECONDS = 600.0

    def __init__(self, headless: bool = True) -> None:
        self.browser: Optional[Browser] = None
        self.context: Optional[BrowserContext] = None
        self.page: Optional[Page] = None
        self._playwright = None
        self._recovery_lock = asyncio.Lock()
        self._headless = headless

    async def start(self) -> None:
        """Launch browser and restore session if available.

        Each launch/restore await is bounded by START_TIMEOUT so a hung
        Playwright transport inside a restart path cannot wedge the process
        (and, via the recovery lock, the whole service).
        """
        self._playwright = await asyncio.wait_for(
            async_playwright().start(), timeout=self.START_TIMEOUT
        )
        self.browser = await asyncio.wait_for(
            self._playwright.chromium.launch(headless=self._headless),
            timeout=self.START_TIMEOUT,
        )

        if self.SESSION_FILE.exists():
            self.context = await asyncio.wait_for(
                self.browser.new_context(storage_state=str(self.SESSION_FILE)),
                timeout=self.START_TIMEOUT,
            )
        else:
            self.context = await asyncio.wait_for(
                self.browser.new_context(), timeout=self.START_TIMEOUT
            )

        self.page = await asyncio.wait_for(
            self.context.new_page(), timeout=self.START_TIMEOUT
        )
        await self._refresh_csrf_token()

    @staticmethod
    def _descendant_pids(root_pid: int) -> List[int]:
        """Every process below ``root_pid``, read from ps, parents before children."""
        try:
            listing = subprocess.run(
                ["ps", "-axo", "pid=,ppid="],
                capture_output=True,
                text=True,
                timeout=_PS_TIMEOUT,
            ).stdout
        except Exception:
            return []  # best-effort: no listing means nothing to kill
        children: Dict[int, List[int]] = {}
        for line in listing.splitlines():
            fields = line.split()
            if len(fields) != 2 or not (fields[0].isdigit() and fields[1].isdigit()):
                continue
            children.setdefault(int(fields[1]), []).append(int(fields[0]))
        found: List[int] = []
        pending = [root_pid]
        while pending:
            for child in children.get(pending.pop(), []):
                found.append(child)
                pending.append(child)
        return found

    @staticmethod
    def _kill_pids(pids: List[int]) -> None:
        """SIGKILL each pid, ignoring ones that are already gone."""
        for pid in pids:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass

    async def _force_close_playwright(self, playwright_handle: Any) -> None:
        """Guarantee the teardown `stop()` could not finish on its own.

        `playwright.stop()` closes the driver's stdin and waits for the
        process to exit; a driver that ignores stdin-close hangs that wait,
        the STOP_TIMEOUT around it cancels it mid-flight, and everything the
        old connection holds stays alive in the event loop: the driver
        process, the pending Connection.run() task and its registered pipe
        reader. On m3 (2026-11-17) that left eleven orphaned playwright node
        drivers after eleven days of organizer restarts, one broken
        Connection.run() per restart in organizer.stderr.log, and a
        main-thread loop that never idles with zero clients. Killing the
        driver puts its pipes at EOF — the pending reads end and the
        connection task can exit — so a restart starts from a clean loop.
        The driver's children go with it. A SIGKILLed driver never closes the
        browser it launched: the chromium shell is reparented to launchd and
        stops belonging to anybody, and on m3 (2026-12-13) 191 of them at
        ppid=1 pinned the box for days — so many that launch-worker refused
        every launch, reading the box as full. The descendants are collected
        while they are still children of this driver, and only then killed
        with the driver; a session whose stop() finishes never comes here, so
        no live browser of anyone else's is in reach.

        Best-effort by design: every step is guarded, the session is being
        discarded either way.
        """
        impl = getattr(playwright_handle, "_impl_obj", None)
        connection = getattr(impl, "_connection", None) if impl is not None else None
        transport = getattr(connection, "_transport", None) if connection is not None else None
        proc = getattr(transport, "_proc", None) if transport is not None else None
        if transport is not None:
            try:
                transport.request_stop()
            except Exception:
                pass  # best-effort: the kill below is the guarantee
        if proc is None:
            return
        tree = self._descendant_pids(proc.pid) if getattr(proc, "pid", None) else []
        try:
            if proc.returncode is None:
                proc.kill()
            await asyncio.wait_for(proc.wait(), timeout=self.STOP_TIMEOUT)
        except Exception:
            pass  # already dead, or reaping failed: nothing left to guarantee
        if tree:
            self._kill_pids(tree)

    async def stop(self) -> None:
        """Persist session and close browser. Safe to call more than once.

        Every teardown await is bounded by STOP_TIMEOUT: a wedged transport
        must not make stop() (and the restart path that calls it) hang forever.
        A stop that will not finish is not swallowed either: the session it
        was closing is force-torn-down (see _force_close_playwright) so no
        half-closed connection outlives the restart.
        """
        if self.context:
            try:
                self.SESSION_FILE.parent.mkdir(parents=True, exist_ok=True)
                await asyncio.wait_for(
                    self.context.storage_state(path=str(self.SESSION_FILE)),
                    timeout=self.STOP_TIMEOUT,
                )
            except Exception:
                pass  # context already closed (double-stop or forced shutdown)
            try:
                await asyncio.wait_for(
                    self.context.close(), timeout=self.STOP_TIMEOUT
                )
            except Exception:
                pass
            self.context = None
        if self.browser:
            try:
                await asyncio.wait_for(
                    self.browser.close(), timeout=self.STOP_TIMEOUT
                )
            except Exception:
                pass
            self.browser = None
        if self._playwright:
            playwright_handle = self._playwright
            self._playwright = None
            try:
                await asyncio.wait_for(
                    playwright_handle.stop(), timeout=self.STOP_TIMEOUT
                )
            except Exception:
                # stop() hung or died mid-teardown: without this, the old
                # driver process and its half-closed connection leak into
                # the event loop (one more orphan per restart, 2026-11-17)
                await self._force_close_playwright(playwright_handle)

    async def upload_notebook(self, notebook_path: str, target_name: str) -> bool:
        """Upload .note file to Supernote Cloud (three-step flow).

        This is the low-level mutation primitive. Agent-facing write routes must
        perform their ledger base-revision guard before calling this method.

        Replace strategy (2026-12-07): the cloud holds a copy of his notebook at
        every point. The new bytes go up under a staging name while the old
        copy stays; the staged copy is read back and compared before anything
        is removed; only then is the old copy deleted and the staged one
        renamed into place. A failure before the swap leaves the old notebook
        untouched. A failure between the delete and the rename leaves the
        verified staged copy (``<stem>.paia-uploading.note``), which the next
        run discards before staging again.

        The old flow deleted first so the upload would take the exact name (the
        cloud suffixes a second file of one name as ``name(1).note``). A 403 at
        finish then left no Mgmt.note at all.

        Args:
            notebook_path: Local path to the .note file.
            target_name:   Cloud filename, e.g. "Quick.note".

        On 401/403 from the apply step, triggers interactive re-auth and retries once.
        Returns True on success.
        """
        if not self.page:
            raise RuntimeError("Browser not started. Call start() first.")

        async with _upload_lock(target_name):
            await self._ensure_authenticated()

            staging_name = staging_name_for(target_name)
            # A leftover staging copy with no target beside it is the only
            # copy of the last attempt: it takes the real name before anything
            # else, so the cloud never goes without one.
            await self._settle_staging(staging_name, target_name)

            # Resolve the notebook's current folder so the upload writes back to
            # the same folder (cos/, know/), not a new copy in the root. New
            # notebooks default to the root Note folder. Conflict and numbered
            # copies only count in that folder: one archived elsewhere is
            # history, not an ambiguity.
            file_id, directory_id = await self._resolve_notebook_location(target_name)
            blocking_siblings = await self._find_blocking_sibling_names(
                target_name, directory_id=directory_id
            )
            if blocking_siblings:
                joined = ", ".join(blocking_siblings)
                raise SupernoteUploadConflictError(
                    f"{target_name} has blocking cloud copies: {joined}"
                )
            local_bytes = Path(notebook_path).read_bytes()

            # 1. Stage: the new bytes under the staging name, old copy untouched.
            upload_info = await self._initiate_upload_with_recovery(
                notebook_path, staging_name, directory_id=directory_id
            )
            if upload_info.get("_skip_s3") and file_id:
                # E0310: the cloud already holds these exact bytes. When the
                # old copy is that file, the replace is already done.
                if await self._cloud_copy_matches(target_name, local_bytes):
                    return True
            if not upload_info.get("_skip_s3"):
                await self._upload_to_s3(notebook_path, upload_info)
            # Every API call takes a fresh XSRF token in the same breath
            # (_api_call), so finish is never sent on a token that aged out
            # across apply + PUT.
            await self._finish_upload(
                notebook_path, staging_name, upload_info, directory_id=directory_id
            )

            # 2. Verify: the staged copy reads back byte-identical.
            await self._verify_cloud_copy(staging_name, local_bytes)

            # 3. Swap: remove the old copy, put the verified bytes under the name.
            if file_id:
                await self._delete_by_ids([file_id], directory_id=directory_id)
                await self._wait_for_target_absent(target_name)
            await self._rename_cloud_file(staging_name, target_name)
            await self._wait_for_stable_single_target(
                target_name, directory_id=directory_id
            )

            return True

    async def download_notebook(self, target_name: str) -> bytes:
        """Download a .note file from Supernote Cloud by filename.

        Looks up the file ID in the Note folder, fetches a presigned download
        URL via /api/file/download/url, then GETs the bytes from S3.

        Args:
            target_name: Cloud filename, e.g. "Quick.note".

        Returns:
            Raw .note bytes.

        Raises:
            RuntimeError: If browser not started, file not found, or download fails.
        """
        if not self.page:
            raise RuntimeError("Browser not started. Call start() first.")

        await self._ensure_authenticated()
        try:
            entry = await self._resolve_notebook_entry(target_name)
        except UploadAuthError:
            await self._restart_browser_session()
            entry = await self._resolve_notebook_entry(target_name)
        if not entry:
            raise RuntimeError(f"{target_name!r} not found in Note folder")

        # Use the resolved file ID (unique across the whole folder tree).
        file_id = entry["id"]

        result = await self._api_call(
            "/api/file/download/url",
            {
                "id": file_id,
                "type": "1",
            },
        )
        if result["status"] != 200 or not isinstance(result["body"], dict):
            raise RuntimeError(
                f"download/url failed ({result['status']}): {result['body']}"
            )

        download_url = result["body"].get("url")
        if not download_url:
            raise RuntimeError(f"No URL in download/url response: {result['body']}")

        async with httpx.AsyncClient() as client:
            response = await client.get(download_url, timeout=120.0)
            response.raise_for_status()
            return response.content

    async def _find_file_ids(self, target_name: str) -> List[str]:
        """Return cloud file IDs matching target_name anywhere in the Note tree."""
        files = await self.list_note_files_recursive()
        return [
            str(f["id"])
            for f in files
            if f.get("fileName") == target_name and f.get("isFolder") == "N"
        ]

    async def _list_folder(self, directory_id: str) -> list[dict[str, Any]]:
        """List file + folder entries in one Cloud folder by directoryId."""
        result = await self._api_call(
            "/api/file/list/query",
            {
                "directoryId": directory_id,
                "pageNo": 1,
                "pageSize": 200,
                "order": "time",
                "sequence": "desc",
                "filterType": 0,
            },
        )
        if result["status"] in (401, 403):
            raise UploadAuthError(f"list/query returned {result['status']}")
        if result["status"] != 200 or not isinstance(result["body"], dict):
            return []
        return list(result["body"].get("userFileVOList", []))

    async def list_note_files(self) -> list[dict[str, Any]]:
        """Return current file entries in the cloud Note folder (root only)."""
        return await self._list_folder(self.NOTE_FOLDER_ID)

    async def list_note_files_recursive(self) -> list[dict[str, Any]]:
        """Walk the Note folder tree and return every entry (root + subfolders).

        Each entry is annotated with ``_directoryId`` — the folder it lives in —
        so callers can route reads and target uploads back to the right folder.
        """
        collected: list[dict[str, Any]] = []
        queue = [self.NOTE_FOLDER_ID]
        seen: set[str] = set()
        while queue:
            directory_id = queue.pop(0)
            if directory_id in seen:
                continue
            seen.add(directory_id)
            for entry in await self._list_folder(directory_id):
                entry["_directoryId"] = directory_id
                collected.append(entry)
                if entry.get("isFolder") == "Y":
                    child = str(entry.get("id") or "")
                    if child and child not in seen:
                        queue.append(child)
        return collected

    async def _resolve_notebook_entry(self, target_name: str) -> dict[str, Any] | None:
        """Find a .note file by name anywhere in the Note folder tree.

        Returns the matching entry annotated with ``_directoryId`` (its folder),
        or None when no folder contains it. Walks breadth-first and returns as
        soon as the name matches, so a root hit costs a single root listing.
        """
        queue = [self.NOTE_FOLDER_ID]
        seen: set[str] = set()
        while queue:
            directory_id = queue.pop(0)
            if directory_id in seen:
                continue
            seen.add(directory_id)
            entries = await self._list_folder(directory_id)
            for entry in entries:
                if entry.get("isFolder") == "N" and entry.get("fileName") == target_name:
                    entry["_directoryId"] = directory_id
                    return entry
            for entry in entries:
                if entry.get("isFolder") == "Y":
                    child = str(entry.get("id") or "")
                    if child and child not in seen:
                        queue.append(child)
        return None

    async def _resolve_notebook_location(self, target_name: str) -> tuple[str | None, str]:
        """Return ``(file_id, directory_id)`` for target_name in the tree.

        ``directory_id`` is the folder the notebook currently lives in, so an
        upload writes back to the same folder. When the notebook doesn't exist,
        returns ``(None, NOTE_FOLDER_ID)`` so new notebooks upload to the root.
        """
        entry = await self._resolve_notebook_entry(target_name)
        if entry is None:
            return None, self.NOTE_FOLDER_ID
        return str(entry["id"]), str(entry["_directoryId"])

    async def _find_blocking_sibling_names(
        self, target_name: str, *, directory_id: str | None = None
    ) -> list[str]:
        """Return conflict or numbered copies for target_name.

        Scoped to ``directory_id`` when given (the notebook's own folder: the
        cloud's duplicate and conflict naming is per folder, so a copy in
        another folder cannot collide with it); the whole Note tree otherwise.
        """
        stem = target_name.removesuffix(".note")
        if directory_id is not None:
            files = await self._list_folder(directory_id)
        else:
            files = await self.list_note_files_recursive()
        return sorted(
            {
                str(f.get("fileName") or "")
                for f in files
                if f.get("isFolder") == "N"
                and _is_blocking_sibling_name(str(f.get("fileName") or ""), stem)
            }
        )

    async def _delete_by_ids(
        self, file_ids: list, *, directory_id: str | None = None
    ) -> None:
        """Delete cloud files by ID list. No-op on empty list.

        The cloud checks the folder: an id that lives in a Note subfolder is
        refused with E0305 ("The file or folder has been moved") when it is
        sent with the root id, so the caller passes the folder the files are
        in. Defaults to the root Note folder.
        """
        if not file_ids:
            return
        result = await self._api_call(
            "/api/file/delete",
            {
                "idList": file_ids,
                "directoryId": directory_id or self.NOTE_FOLDER_ID,
            },
        )
        if result.get("status") != 200:
            raise RuntimeError(
                f"delete failed ({result.get('status')}): {result.get('body')}"
            )
        body = result.get("body")
        if isinstance(body, dict) and not body.get("success", False):
            raise RuntimeError(f"delete failed: {body}")

    async def ensure_authenticated(self) -> None:
        """Verify auth via a real API probe; trigger interactive re-auth if dead.

        The Supernote cloud SPA returns a 200 shell for the home route even on an
        expired session (it redirects to /login client-side, after JS runs), so
        checking the navigation response status or URL is unreliable and can
        falsely report "Session saved" while the API is actually unauthorized.
        We probe the authenticated file-list API instead: a normal return means
        the session is alive; an UploadAuthError (401/403) means it is dead and
        we re-auth.
        """

        async def do_check() -> None:
            if not self.page:
                raise RuntimeError("Browser not started")
            try:
                await self._list_note_files()
            except UploadAuthError:
                await self._interactive_reauth()
            except PlaywrightError:
                # The SPA was still settling (e.g. an unauthenticated session
                # redirecting home -> login aborted the probe fetch). A
                # controlled re-auth lands us on a known-good, settled page.
                await self._interactive_reauth()

        await self._retry_on_closed_target(do_check)

    # Back-compat aliases; production callers should use the public names above.
    _list_note_files = list_note_files
    _ensure_authenticated = ensure_authenticated

    async def _fetch_csrf_token(self) -> Dict[str, Any]:
        """``GET /api/csrf`` from the page: the token the next call must send.

        The page must sit on the cloud origin first: a fresh page is
        ``about:blank``, where a relative fetch has no origin and no cookies.
        Returns ``{"status": <int>, "token": <str | None>}``.
        """
        if not self.page:
            raise RuntimeError("Browser not started")
        await self._ensure_cloud_origin()
        result: Dict[str, Any] = await self.page.evaluate(
            """
            async () => {
                const resp = await fetch('/api/csrf', {
                    method: 'GET',
                    credentials: 'include',
                    signal: AbortSignal.timeout(%(fetch_timeout_ms)d),
                });
                const token = resp.headers.get('x-xsrf-token');
                return {status: resp.status, token: token || null};
            }
        """
            % {"fetch_timeout_ms": self.API_CALL_FETCH_TIMEOUT_MS}
        )
        return result  # type: ignore[return-value]

    async def _refresh_csrf_token(self) -> None:
        """Prime the session with a live token (``GET /api/csrf``).

        Calls do not rely on a stored token: ``_api_call`` takes a fresh one
        per request. This is the start-of-session probe that lands the page
        on the cloud origin and proves the session answers. Should the route
        fail, fall back to reloading the app shell and waiting for the
        XSRF-TOKEN cookie; a dead session surfaces as 401/403 on the next
        call and goes through re-auth.
        """

        async def do_refresh() -> None:
            if not self.page:
                raise RuntimeError("Browser not started")
            result = await self._fetch_csrf_token()
            if result.get("status") == 200 and result.get("token"):
                return
            await self._reload_app_for_xsrf_cookie()

        await self._retry_on_closed_target(do_refresh)

    async def _ensure_cloud_origin(self) -> None:
        """Land the page on the cloud origin when it is anywhere else.

        Every API call is a same-origin fetch with the session cookies, so a
        page that has not loaded the app yet (``about:blank`` after
        ``new_page``) cannot make one.
        """
        if not self.page:
            raise RuntimeError("Browser not started")
        if not str(self.page.url or "").startswith(self.CLOUD_URL):
            await self.page.goto(self.CLOUD_HOME_URL, wait_until="domcontentloaded")

    async def _reload_app_for_xsrf_cookie(self) -> None:
        """Fallback token source: reload the app shell and wait for the cookie.

        Uses ``domcontentloaded`` (not ``networkidle``) so the SPA's long-lived
        connections never stall the wait, then best-effort waits for the
        XSRF-TOKEN cookie. If the cookie never appears (e.g. an expired session),
        the API probe will return 401/403 and trigger re-auth.
        """
        if not self.page:
            raise RuntimeError("Browser not started")
        await self.page.goto(self.CLOUD_HOME_URL, wait_until="domcontentloaded")
        try:
            await self.page.wait_for_function(
                "() => document.cookie.split(';').some("
                "c => c.trim().startsWith('XSRF-TOKEN='))",
                timeout=10_000,
            )
        except PlaywrightTimeoutError:
            pass  # no XSRF yet; the API probe + reauth handle it

    async def _interactive_reauth(self) -> None:
        """Re-authenticate with Supernote Cloud, silently when credentials exist.

        If SN_PHONE and SN_PASSWORD are present in the environment, the login
        form is filled and submitted programmatically (works headless, no human).
        Otherwise the login page is opened in a visible browser and we wait for a
        person to complete the login.

        A login that does not complete in time raises UploadAuthError with an
        actionable message rather than a raw Playwright timeout.
        """
        if not self.page:
            raise RuntimeError("Browser not started")

        phone = os.environ.get("SN_PHONE")
        password = os.environ.get("SN_PASSWORD")
        try:
            if phone and password:
                await self._login_programmatically(phone, password)
            else:
                await self._wait_for_human_login()
        except PlaywrightTimeoutError as exc:
            raise UploadAuthError(
                "Supernote Cloud login did not complete in time. "
                "If SN_PHONE/SN_PASSWORD are set, verify the credentials and that "
                "the cloud login form has not changed."
            ) from exc
        await self._persist_session()

    async def _login_programmatically(self, phone: str, password: str) -> None:
        """Fill and submit the Supernote Cloud login form using env credentials.

        The login page is an Element-UI SPA. We fill the phone + password fields,
        tick the agreement checkbox if it is not already ticked, click Login, then
        wait for the hash router to leave /login (which only happens on success).
        """
        if not self.page:
            raise RuntimeError("Browser not started")
        await self.page.goto(f"{self.CLOUD_URL}/#/login")
        await self.page.wait_for_selector("input[type='text']", timeout=20_000)
        await self.page.fill("input[type='text']", phone)
        await self.page.fill("input[type='password']", password)
        # Agreement checkbox: check it only if it is not already checked.
        checkbox = await self.page.query_selector(".el-checkbox")
        if checkbox is not None:
            classes = await checkbox.get_attribute("class") or ""
            if "is-checked" not in classes:
                await checkbox.click()
        # Submit. "Login" is the password-login button; "Login with code" is a
        # sibling SMS-code button, so match the label exactly to avoid ambiguity.
        await self.page.get_by_role("button", name="Login", exact=True).click()
        await self.page.wait_for_function(
            "() => !window.location.hash.includes('/login')",
            timeout=30_000,
        )

    async def _wait_for_human_login(self) -> None:
        """Open the login page and wait for a human to complete authentication."""
        if not self.page:
            raise RuntimeError("Browser not started")
        await self.page.goto(f"{self.CLOUD_URL}/#/login")
        # SPA hash routing: wait until hash no longer contains /login
        await self.page.wait_for_function(
            "() => !window.location.hash.includes('/login')",
            timeout=300_000,
        )

    async def _persist_session(self) -> None:
        """Save the authenticated storage state to the shared session file."""
        if self.context:
            self.SESSION_FILE.parent.mkdir(parents=True, exist_ok=True)
            await self.context.storage_state(path=str(self.SESSION_FILE))

    async def _api_call(self, endpoint: str, body: Dict[str, Any]) -> Dict[str, Any]:
        """Make an authenticated API call via the Playwright page context."""

        async def do_call() -> Dict[str, Any]:
            if not self.page:
                raise RuntimeError("Browser not started")
            result = await self.page.evaluate(
                """
                async ([endpoint, body]) => {
                    const xsrfCookie = document.cookie.split(';')
                        .map(c => c.trim())
                        .find(c => c.startsWith('XSRF-TOKEN='));
                    const cookieToken = xsrfCookie
                        ? decodeURIComponent(xsrfCookie.split('=')[1])
                        : '';
                    // The cloud rotates the XSRF token on every request, from
                    // any client on the shared session, so a cookie read even a
                    // second ago can be stale (CSRF_TOKEN_EXPIRED at finish,
                    // 2026-12-07). Take a fresh token and send it in the same
                    // breath.
                    const csrf = await fetch('/api/csrf', {
                        method: 'GET',
                        credentials: 'include',
                        signal: AbortSignal.timeout(%(fetch_timeout_ms)d),
                    });
                    const xsrfToken = csrf.headers.get('x-xsrf-token') || cookieToken;

                    const resp = await fetch(endpoint, {
                        method: 'POST',
                        headers: {
                            'Content-Type': 'application/json',
                            'X-XSRF-TOKEN': xsrfToken,
                        },
                        body: JSON.stringify(body),
                        // Abort on a deadline: a stalled cloud response must
                        // never hang this evaluate (and the cloud-api lock)
                        // forever (2026-10-26 wedge).
                        signal: AbortSignal.timeout(%(fetch_timeout_ms)d),
                    });
                    return {
                        status: resp.status,
                        body: resp.ok ? await resp.json() : await resp.text(),
                    };
                }
            """
                % {"fetch_timeout_ms": self.API_CALL_FETCH_TIMEOUT_MS},
                [endpoint, body],
            )
            return result  # type: ignore[return-value]

        async with self._cloud_api_lock():
            result = await self._retry_on_closed_target(do_call)
            attempt = 1
            while (
                self._is_csrf_expired_response(result)
                and attempt < self.CSRF_RETRY_ATTEMPTS
            ):
                # Another client on the shared session can rotate the token
                # between /api/csrf and the POST. Each attempt takes a fresh
                # one; a 403 that outlasts the attempts is the caller's to raise.
                await asyncio.sleep(self.CSRF_RETRY_BACKOFF_SECONDS * attempt)
                result = await self._retry_on_closed_target(do_call)
                attempt += 1
        return result  # type: ignore[return-value]

    @asynccontextmanager
    async def _cloud_api_lock(self):
        """Serialize Supernote Cloud API calls across service processes.

        Bounded acquisition (2026-10-26 wedge): when another process holds the
        lock — e.g. it is wedged on a stalled cloud call — waiters used to
        block forever. Now we retry non-blocking flock until
        CLOUD_API_LOCK_TIMEOUT and then fail fast; the caller surfaces an
        error instead of queueing a request thread that never drains.
        """
        self.CLOUD_API_LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
        lock_file = self.CLOUD_API_LOCK_FILE.open("a+")
        acquired = False
        try:
            deadline = time.monotonic() + self.CLOUD_API_LOCK_TIMEOUT
            while True:
                acquired = await asyncio.to_thread(_try_flock_exclusive, lock_file.fileno())
                if acquired:
                    break
                if time.monotonic() >= deadline:
                    raise RuntimeError(
                        "cloud-api lock not acquired within "
                        f"{self.CLOUD_API_LOCK_TIMEOUT}s (another paia-supernote "
                        f"process is likely wedged on the lock: "
                        f"{self.CLOUD_API_LOCK_FILE})"
                    )
                await asyncio.sleep(0.25)
            yield
        finally:
            if acquired:
                await asyncio.to_thread(_funlock, lock_file.fileno())
            lock_file.close()

    async def _retry_on_closed_target(self, operation):
        try:
            return await operation()
        except Exception as exc:
            if not self._is_closed_target_error(exc):
                raise
            await self._restart_browser_session()
            return await operation()

    async def _restart_browser_session(self) -> None:
        async with self._recovery_lock:
            await self.stop()
            await self.start()

    @staticmethod
    def _is_closed_target_error(exc: Exception) -> bool:
        message = str(exc)
        return "Target page, context or browser has been closed" in message

    @staticmethod
    def _is_csrf_expired_response(result: Dict[str, Any]) -> bool:
        """Treat any 403 as potentially CSRF-related — refresh token and retry once."""
        return result.get("status") == 403

    async def _initiate_upload(
        self, file_path: str, target_name: str, directory_id: str | None = None
    ) -> Dict[str, Any]:
        """POST /api/file/upload/apply — returns S3 presigned URL + auth headers."""
        if not self.page:
            raise RuntimeError("Browser not started")

        directory_id = directory_id or self.NOTE_FOLDER_ID
        data = Path(file_path).read_bytes()
        md5 = hashlib.md5(data).hexdigest()
        size = len(data)

        result = await self._api_call(
            "/api/file/upload/apply",
            {
                "directoryId": directory_id,
                "fileName": target_name,
                "md5": md5,
                "size": size,
            },
        )

        if result["status"] in (401, 403):
            raise UploadAuthError(f"upload/apply returned {result['status']}")
        if result["status"] != 200 or not isinstance(result["body"], dict):
            raise RuntimeError(
                f"upload/apply failed ({result['status']}): {result['body']}"
            )

        body = result["body"]
        # E0310 = identical MD5 already exists; go straight to finish.
        # Mark with a flag so upload_notebook can skip _upload_to_s3.
        if not body.get("success") and body.get("errorCode") == "E0310":
            body["_skip_s3"] = True
            return body

        if not body.get("success") and body.get("errorCode") == "E0301":
            raise UploadSyncInProgressError(
                str(body.get("errorMsg") or "Sync in progress")
            )

        if not body.get("success"):
            raise RuntimeError(f"upload/apply error: {body}")

        return body

    async def _initiate_upload_with_recovery(
        self,
        notebook_path: str,
        target_name: str,
        directory_id: str | None = None,
    ) -> Dict[str, Any]:
        """Initiate upload with auth recovery and bounded sync-in-progress waits."""
        attempts = 0
        while True:
            attempts += 1
            try:
                return await self._initiate_upload(notebook_path, target_name, directory_id)
            except UploadAuthError:
                if attempts > 1:
                    raise
                await self._interactive_reauth()
            except UploadSyncInProgressError:
                if attempts >= 6:
                    raise
                await asyncio.sleep(min(2**attempts, 10))

    async def _wait_for_target_absent(self, target_name: str) -> None:
        """Wait briefly for a deleted target name to disappear from cloud listing."""
        for _ in range(10):
            if not await self._find_file_ids(target_name):
                return
            await asyncio.sleep(self.ABSENT_POLL_SECONDS)
        raise RuntimeError(f"{target_name} still exists after delete")

    async def _wait_for_stable_single_target(
        self, target_name: str, *, directory_id: str | None = None
    ) -> None:
        """Verify the upload settled as exactly one target and no generated siblings."""
        await asyncio.sleep(self.SETTLE_SECONDS)
        exact_ids = await self._find_file_ids(target_name)
        blocking_siblings = await self._find_blocking_sibling_names(
            target_name, directory_id=directory_id
        )
        if len(exact_ids) != 1 or blocking_siblings:
            details = {
                "exact_count": len(exact_ids),
                "blocking_siblings": blocking_siblings,
            }
            hint = ""
            parked = (
                not exact_ids
                and len(blocking_siblings) == 1
                and "conflict" in blocking_siblings[0].casefold()
            )
            if parked:
                hint = (
                    f" The cloud parked the new copy as {blocking_siblings[0]}; its "
                    f"bytes are the verified upload. Rename it to {target_name} (or "
                    f"delete it and re-run); until then uploads of {target_name} "
                    f"are refused."
                )
            raise SupernoteUploadConflictError(
                f"{target_name} did not settle as a single cloud notebook: "
                f"{details}{hint}"
            )

    async def archive_file(self, file_name: str, folder_name: str) -> bool:
        """Move a cloud file into ``folder_name`` under the Note root.

        A move, never a delete: the copy stays in the cloud and leaves the
        notebook's folder, so the conflict guard stops counting it. The folder
        is created when it is not there. Raises when the file is not found or
        the cloud refuses the move.
        """
        await self._ensure_authenticated()
        folder_id = await self._ensure_folder(folder_name)
        entry = await self._resolve_notebook_entry(file_name)
        if entry is None:
            raise RuntimeError(f"{file_name} not found in Note folder")
        from_directory = str(entry["_directoryId"])
        result = await self._api_call(
            "/api/file/move",
            {
                "directoryId": from_directory,
                "goDirectoryId": folder_id,
                "idList": [str(entry["id"])],
            },
        )
        if result["status"] != 200 or not isinstance(result["body"], dict):
            raise RuntimeError(
                f"file/move failed ({result['status']}): {result['body']}"
            )
        if not result["body"].get("success"):
            raise RuntimeError(f"file/move error: {result['body']}")
        for _ in range(10):
            still_there = any(
                e.get("isFolder") == "N" and e.get("fileName") == file_name
                for e in await self._list_folder(from_directory)
            )
            if not still_there:
                return True
            await asyncio.sleep(self.ABSENT_POLL_SECONDS)
        raise RuntimeError(f"{file_name} still listed in its folder after move")

    async def _ensure_folder(self, folder_name: str) -> str:
        """Return the id of ``folder_name`` under the Note root, creating it if
        it is not there yet."""
        folder_id = await self._folder_id_under_root(folder_name)
        if folder_id:
            return folder_id
        result = await self._api_call(
            "/api/file/folder/add",
            {"fileName": folder_name.strip(), "directoryId": self.NOTE_FOLDER_ID},
        )
        if result["status"] != 200 or not isinstance(result["body"], dict):
            raise RuntimeError(
                f"folder/add failed ({result['status']}): {result['body']}"
            )
        body = result["body"]
        if not body.get("success") and body.get("errorCode") != "E0301":
            raise RuntimeError(f"folder/add {folder_name} error: {body}")
        folder_id = await self._folder_id_under_root(folder_name)
        if not folder_id:
            raise RuntimeError(f"{folder_name} not listed under Note after folder/add")
        return folder_id

    async def _folder_id_under_root(self, folder_name: str) -> str | None:
        for entry in await self.list_note_files():
            if entry.get("isFolder") == "Y" and entry.get("fileName") == folder_name:
                return str(entry["id"])
        return None

    async def _settle_staging(self, staging_name: str, target_name: str) -> None:
        """Deal with a staging copy a previous, interrupted replace left behind.

        The staging name is this module's own (``staging_name_for``); nothing
        else writes it. A copy younger than ``STALE_STAGING_SECONDS`` is another
        process's replace in flight and is left alone: the upload refuses
        rather than race it. A stale one beside its target is a leftover and
        is removed. A stale one with no target beside it is the only copy of
        the last attempt: it takes the real name first (so the cloud never goes
        without a copy), and the replace runs on top of it.
        """
        stale: list[tuple[str, int, str]] = []  # (id, updateTime ms, directory)
        fresh_age: float | None = None
        for entry in await self.list_note_files_recursive():
            if entry.get("isFolder") != "N" or entry.get("fileName") != staging_name:
                continue
            updated_ms = int(entry.get("updateTime") or 0)
            age = time.time() - updated_ms / 1000 if updated_ms else 0.0
            if age >= self.STALE_STAGING_SECONDS:
                directory = str(entry.get("_directoryId") or self.NOTE_FOLDER_ID)
                stale.append((str(entry["id"]), updated_ms, directory))
            else:
                fresh_age = age if fresh_age is None else min(fresh_age, age)
        if fresh_age is not None:
            raise SupernoteUploadConflictError(
                f"{staging_name} was updated {fresh_age:.0f}s ago: another upload "
                f"of this notebook is in flight; not touching it"
            )
        if not stale:
            return
        if await self._resolve_notebook_entry(target_name) is not None:
            await self._delete_in_folders(
                [(file_id, directory) for file_id, _updated, directory in stale]
            )
            await self._wait_for_target_absent(staging_name)
            return
        # No target: the newest leftover is the best copy there is. Put it under
        # the real name; any older duplicates are then beside a target and go.
        stale.sort(key=lambda item: item[1], reverse=True)
        await self._rename_cloud_file(staging_name, target_name)
        leftovers = [
            (str(entry["id"]), str(entry.get("_directoryId") or self.NOTE_FOLDER_ID))
            for entry in await self.list_note_files_recursive()
            if entry.get("isFolder") == "N" and entry.get("fileName") == staging_name
        ]
        if leftovers:
            await self._delete_in_folders(leftovers)
            await self._wait_for_target_absent(staging_name)

    async def _delete_in_folders(self, targets: list[tuple[str, str]]) -> None:
        """Delete files one folder at a time: the cloud checks the folder."""
        by_directory: dict[str, list[str]] = {}
        for file_id, directory_id in targets:
            by_directory.setdefault(directory_id, []).append(file_id)
        for directory_id, file_ids in by_directory.items():
            await self._delete_by_ids(file_ids, directory_id=directory_id)

    async def _cloud_copy_matches(self, target_name: str, local_bytes: bytes) -> bool:
        """Return True when the cloud copy of target_name is byte-identical."""
        try:
            cloud_bytes = await self.download_notebook(target_name)
        except RuntimeError:
            return False
        cloud_digest = hashlib.sha256(cloud_bytes).digest()
        return cloud_digest == hashlib.sha256(local_bytes).digest()

    async def _verify_cloud_copy(self, target_name: str, local_bytes: bytes) -> bool:
        """Read a just-finished upload back and require it to match the local bytes.

        Nothing is removed on the strength of a finish response alone: the
        staged copy must download byte-identical first. The listing and the
        download URL can lag the finish by a moment, so this polls a few times
        before it declares the copy unverified.
        """
        local_digest = hashlib.sha256(local_bytes).hexdigest()
        last_error: Exception | None = None
        for attempt in range(self.VERIFY_ATTEMPTS):
            try:
                cloud_bytes = await self.download_notebook(target_name)
            except RuntimeError as exc:
                last_error = exc
                cloud_bytes = None
            if cloud_bytes is not None:
                if hashlib.sha256(cloud_bytes).hexdigest() == local_digest:
                    return True
                last_error = RuntimeError(
                    f"{target_name} uploaded {len(cloud_bytes)} bytes but local is "
                    f"{len(local_bytes)}; the staged copy is not the local file"
                )
            if attempt + 1 < self.VERIFY_ATTEMPTS:
                await asyncio.sleep(self.VERIFY_POLL_SECONDS)
        raise RuntimeError(
            f"{target_name} could not be read back after finish: {last_error}"
        )

    async def _rename_cloud_file(self, current_name: str, new_name: str) -> None:
        """Rename a cloud file in place (``POST /api/file/rename``).

        Same shape the cloud SPA sends: ``{newName, id}``. A sync in progress
        (E0301) waits with the apply step's backoff; a name that already exists
        (E0304) is an error, since the point of the rename is that it doesn't.
        """
        entry = await self._resolve_notebook_entry(current_name)
        if entry is None:
            raise RuntimeError(f"{current_name} not found in Note folder for rename")
        file_id = str(entry["id"])

        attempts = 0
        while True:
            attempts += 1
            result = await self._api_call(
                "/api/file/rename", {"newName": new_name, "id": file_id}
            )
            if result["status"] in (401, 403):
                raise UploadAuthError(f"file/rename returned {result['status']}")
            if result["status"] != 200 or not isinstance(result["body"], dict):
                raise RuntimeError(
                    f"file/rename failed ({result['status']}): {result['body']}"
                )
            body = result["body"]
            if body.get("success"):
                return
            if body.get("errorCode") == "E0301":
                if attempts >= 6:
                    raise UploadSyncInProgressError(
                        f"{current_name} still syncing; not renamed to {new_name}"
                    )
                await asyncio.sleep(min(2**attempts, 10))
                continue
            raise RuntimeError(
                f"file/rename {current_name} -> {new_name} error: {body}"
            )

    async def _upload_to_s3(self, file_path: str, upload_info: Dict[str, Any]) -> None:
        """PUT file bytes directly to S3 using the presigned URL."""
        file_data = Path(file_path).read_bytes()
        s3_url = upload_info["url"]

        headers = {
            "Authorization": upload_info["s3Authorization"],
            "x-amz-date": upload_info["xamzDate"],
            "x-amz-content-sha256": "UNSIGNED-PAYLOAD",
        }

        async with httpx.AsyncClient() as client:
            response = await client.put(
                s3_url,
                content=file_data,
                headers=headers,
                timeout=120.0,
            )
            response.raise_for_status()

    @staticmethod
    def _compute_file_md5(file_path: str) -> str:
        """Return hex MD5 of file contents."""
        return hashlib.md5(Path(file_path).read_bytes()).hexdigest()

    async def _finish_upload(
        self,
        file_path: str,
        target_name: str,
        upload_info: Dict[str, Any],
        directory_id: str | None = None,
    ) -> None:
        """POST /api/file/upload/finish to link S3 object to the account."""
        if not self.page:
            raise RuntimeError("Browser not started")

        directory_id = directory_id or self.NOTE_FOLDER_ID
        data = Path(file_path).read_bytes()
        md5 = hashlib.md5(data).hexdigest()
        size = len(data)

        # innerName: for a normal upload, extract from the presigned S3 URL path.
        # For E0310 dedup, the apply response returns the inner key directly in 'url'.
        raw_url = upload_info["url"]
        if upload_info.get("_skip_s3"):
            # Dedup case: 'url' is already the S3 key (not a presigned URL)
            s3_key = raw_url
        else:
            s3_key = urlparse(raw_url).path.lstrip("/")

        result = await self._api_call(
            "/api/file/upload/finish",
            {
                "directoryId": directory_id,
                "fileName": target_name,
                "md5": md5,
                "size": size,
                "fileSize": size,
                "fileServer": upload_info.get("fileServer", "2"),
                "innerName": s3_key,
            },
        )

        if result["status"] != 200 or not isinstance(result["body"], dict):
            raise RuntimeError(
                f"upload/finish failed ({result['status']}): {result['body']}"
            )
        if not result["body"].get("success"):
            raise RuntimeError(f"upload/finish error: {result['body']}")


def _try_flock_exclusive(fd: int) -> bool:
    """Try to take an exclusive flock without blocking; False if held."""
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


def _funlock(fd: int) -> None:
    """Release a flock taken by _try_flock_exclusive."""
    fcntl.flock(fd, fcntl.LOCK_UN)


def _upload_lock(target_name: str) -> asyncio.Lock:
    key = target_name.casefold()
    lock = _UPLOAD_LOCKS.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _UPLOAD_LOCKS[key] = lock
    return lock


def staging_name_for(target_name: str) -> str:
    """The cloud name a replace uploads under first.

    ``<stem>.paia-uploading.note``: still a .note (the cloud renames within
    the type), never one of his notebooks, and not a blocking sibling by the
    cloud's own ``name(1).note`` rule.
    """
    stem = target_name.removesuffix(".note")
    return f"{stem}.paia-uploading.note"


def _is_blocking_sibling_name(file_name: str, target_stem: str) -> bool:
    lower_name = file_name.casefold()
    lower_stem = target_stem.casefold()
    if not lower_name.endswith(".note"):
        return False
    if lower_name.startswith(f"{lower_stem}_") and "conflict" in lower_name:
        return True
    return (
        re.fullmatch(rf"{re.escape(lower_stem)}\(\d+\)\.note", lower_name) is not None
    )
