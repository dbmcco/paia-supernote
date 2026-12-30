from __future__ import annotations

from dataclasses import dataclass
import hashlib
from pathlib import Path

from PIL import Image
import pytest

from paia_supernote.note_snapshot import (
    NoteMetadataIndex,
    NotebookSnapshot,
    PageRecord,
)
from paia_supernote.uploader import UploadAuthError


def _api_module():
    try:
        from paia_supernote import organizer_api
    except ImportError as exc:
        pytest.fail(f"expected organizer_api module to exist: {exc}")
    return organizer_api


@dataclass
class _FakeImageResult:
    path: Path
    cache_hit: bool
    width: int
    height: int
    media_type: str = "image/png"


class _FakeUploader:
    def __init__(self) -> None:
        self.downloaded: list[str] = []
        self.uploaded: list[tuple[str, str]] = []
        self.uploaded_bytes: list[bytes] = []
        self.download_payloads: dict[str, bytes] = {}
        self.fail_upload_targets: set[str] = set()

    async def list_notebooks(self) -> list[dict]:
        return [
            {"fileName": "LFW.note", "isFolder": "N", "id": "file-1", "updateTime": 10},
            {"fileName": "Archive", "isFolder": "Y", "id": "folder-1", "updateTime": 11},
            {"fileName": "notes.pdf", "isFolder": "N", "id": "file-2", "updateTime": 12},
        ]

    async def download_notebook(self, target_name: str) -> bytes:
        self.downloaded.append(target_name)
        return self.download_payloads.get(target_name, b"notebook-bytes")

    async def upload_notebook(self, notebook_path: str, target_name: str) -> bool:
        self.uploaded.append((notebook_path, target_name))
        self.uploaded_bytes.append(Path(notebook_path).read_bytes())
        if target_name in self.fail_upload_targets:
            raise RuntimeError(f"upload failed for {target_name}")
        return True


class _FakeCache:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.requests: list[dict] = []

    def get_or_render(self, **kwargs) -> _FakeImageResult:
        self.requests.append(kwargs)
        image = kwargs["renderer"]()
        image.save(self.path, format="PNG")
        return _FakeImageResult(
            path=self.path,
            cache_hit=False,
            width=image.width,
            height=image.height,
        )


def _snapshot() -> NotebookSnapshot:
    page_a = PageRecord(
        page_id="page-a",
        page_index=0,
        starred=True,
        page_metadata={"PAGEID": "page-a", "FIVESTAR": "native-star"},
        content_hash="abc",
        image_width=1404,
        image_height=1872,
    )
    page_b = PageRecord(
        page_id="page-b",
        page_index=1,
        starred=False,
        page_metadata={"PAGEID": "page-b"},
        content_hash="def",
        image_width=1404,
        image_height=1872,
    )
    return NotebookSnapshot(
        notebook_name="LFW",
        revision="rev-1",
        page_order=["page-a", "page-b"],
        pages={"page-a": page_a, "page-b": page_b},
        metadata=NoteMetadataIndex(
            headings_by_page_id={"page-a": []},
            keywords_by_page_id={"page-a": []},
            links_by_page_id={"page-a": []},
            stars_by_page_id={"page-a": True},
        ),
    )


def _target_snapshot() -> NotebookSnapshot:
    page = PageRecord(
        page_id="target-page",
        page_index=0,
        starred=False,
        page_metadata={"PAGEID": "target-page"},
        content_hash="target",
        image_width=1404,
        image_height=1872,
    )
    return NotebookSnapshot(
        notebook_name="Quick",
        revision="target-rev",
        page_order=["target-page"],
        pages={"target-page": page},
        metadata=NoteMetadataIndex(
            headings_by_page_id={},
            keywords_by_page_id={},
            links_by_page_id={},
            stars_by_page_id={},
        ),
    )


def _move_api(tmp_path, uploader: _FakeUploader):
    organizer_api = _api_module()
    snapshots = {
        ("LFW", b"source-bytes"): _snapshot(),
        ("Quick", b"target-bytes"): _target_snapshot(),
    }
    return organizer_api.OrganizerApi(
        uploader=uploader,
        snapshot_loader=lambda name, note_bytes: snapshots.get(
            (name, note_bytes), _snapshot()
        ),
        image_cache=_FakeCache(tmp_path / "page.png"),
        page_renderer=lambda _snapshot, _page_id: Image.new("RGB", (20, 10), "white"),
    )


@pytest.mark.asyncio
async def test_list_notebooks_returns_cloud_note_files_only(tmp_path) -> None:
    organizer_api = _api_module()
    api = organizer_api.OrganizerApi(
        uploader=_FakeUploader(),
        snapshot_loader=lambda _name, _bytes: _snapshot(),
        image_cache=_FakeCache(tmp_path / "page.png"),
        page_renderer=lambda _snapshot, _page_id: Image.new("RGB", (20, 10), "white"),
    )

    result = await api.list_notebooks()

    assert result == [
        {
            "name": "LFW",
            "file_name": "LFW.note",
            "file_id": "file-1",
            "update_time": 10,
        }
    ]


class _RecursiveUploader:
    """Mirrors SupernoteUploader's real surface: root + recursive listing."""

    async def list_note_files(self) -> list[dict]:
        # root only — misses notebooks living in cloud subfolders (e.g. cos/)
        return [
            {"fileName": "Mgmt.note", "isFolder": "N", "id": "root-mgmt", "updateTime": 1},
        ]

    async def list_note_files_recursive(self) -> list[dict]:
        # walks the tree — includes subfolder notebooks plus folder entries
        return [
            {"fileName": "Mgmt.note", "isFolder": "N", "id": "root-mgmt",
             "updateTime": 1, "_directoryId": "ROOT"},
            {"fileName": "cos", "isFolder": "Y", "id": "cos-folder",
             "updateTime": 2, "_directoryId": "ROOT"},
            {"fileName": "LFW.note", "isFolder": "N", "id": "cos-lfw",
             "updateTime": 3, "_directoryId": "cos-folder"},
        ]


@pytest.mark.asyncio
async def test_list_notebooks_includes_subfolder_notebooks(tmp_path) -> None:
    organizer_api = _api_module()
    api = organizer_api.OrganizerApi(
        uploader=_RecursiveUploader(),
        snapshot_loader=lambda _name, _bytes: _snapshot(),
        image_cache=_FakeCache(tmp_path / "page.png"),
        page_renderer=lambda _snapshot, _page_id: Image.new("RGB", (20, 10), "white"),
    )

    result = await api.list_notebooks()

    names = [entry["name"] for entry in result]
    assert "Mgmt" in names and "LFW" in names
    assert "cos" not in names  # folder entries must be filtered out
    # the cos/ notebook keeps its own cloud identity
    lfw = next(entry for entry in result if entry["name"] == "LFW")
    assert lfw["file_id"] == "cos-lfw"


class _ReauthUploader:
    """Simulates a cloud session that is stale on first read, fresh after reauth."""

    def __init__(self) -> None:
        self.list_calls = 0
        self.ensure_calls = 0

    async def list_note_files_recursive(self) -> list[dict]:
        self.list_calls += 1
        if self.list_calls == 1:
            raise UploadAuthError("list/query returned 403")
        return [{"fileName": "LFW.note", "isFolder": "N", "id": "cos-lfw", "updateTime": 3}]

    async def ensure_authenticated(self) -> None:
        self.ensure_calls += 1


class _AlwaysDeadUploader:
    """Session stays dead even after reauth — error must propagate, not loop."""

    def __init__(self) -> None:
        self.ensure_calls = 0

    async def list_note_files_recursive(self) -> list[dict]:
        raise UploadAuthError("list/query returned 403")

    async def ensure_authenticated(self) -> None:
        self.ensure_calls += 1


@pytest.mark.asyncio
async def test_list_notebooks_reauths_on_403_then_retries(tmp_path) -> None:
    organizer_api = _api_module()
    uploader = _ReauthUploader()
    api = organizer_api.OrganizerApi(
        uploader=uploader,
        snapshot_loader=lambda _name, _bytes: _snapshot(),
        image_cache=_FakeCache(tmp_path / "page.png"),
        page_renderer=lambda _snapshot, _page_id: Image.new("RGB", (20, 10), "white"),
    )

    result = await api.list_notebooks()

    # first read 403'd, reauth ran once, second read succeeded
    assert uploader.list_calls == 2
    assert uploader.ensure_calls == 1
    assert [entry["name"] for entry in result] == ["LFW"]


@pytest.mark.asyncio
async def test_reauth_propagates_when_retry_still_fails(tmp_path) -> None:
    organizer_api = _api_module()
    uploader = _AlwaysDeadUploader()
    api = organizer_api.OrganizerApi(
        uploader=uploader,
        snapshot_loader=lambda _name, _bytes: _snapshot(),
        image_cache=_FakeCache(tmp_path / "page.png"),
        page_renderer=lambda _snapshot, _page_id: Image.new("RGB", (20, 10), "white"),
    )

    # reauth runs once, retry still 403s — the error surfaces instead of looping
    with pytest.raises(UploadAuthError):
        await api.list_notebooks()
    assert uploader.ensure_calls == 1


@pytest.mark.asyncio
async def test_get_snapshot_downloads_notebook_and_returns_page_metadata(tmp_path) -> None:
    organizer_api = _api_module()
    uploader = _FakeUploader()
    api = organizer_api.OrganizerApi(
        uploader=uploader,
        snapshot_loader=lambda _name, _bytes: _snapshot(),
        image_cache=_FakeCache(tmp_path / "page.png"),
        page_renderer=lambda _snapshot, _page_id: Image.new("RGB", (20, 10), "white"),
    )

    result = await api.get_snapshot("LFW")

    assert uploader.downloaded == ["LFW.note"]
    assert result["notebook_name"] == "LFW"
    assert result["revision"] == "rev-1"
    assert result["page_order"] == ["page-a", "page-b"]
    assert result["pages"]["page-a"]["starred"] is True
    assert result["pages"]["page-a"]["image_width"] == 1404


@pytest.mark.asyncio
async def test_get_page_image_uses_snapshot_revision_page_id_and_cache(tmp_path) -> None:
    organizer_api = _api_module()
    cache = _FakeCache(tmp_path / "page.png")
    api = organizer_api.OrganizerApi(
        uploader=_FakeUploader(),
        snapshot_loader=lambda _name, _bytes: _snapshot(),
        image_cache=cache,
        page_renderer=lambda _snapshot, _page_id: Image.new("RGB", (20, 10), "white"),
    )

    result = await api.get_page_image("LFW", "page-a", scale=0.5)

    assert result["media_type"] == "image/png"
    assert result["width"] == 20
    assert result["height"] == 10
    assert cache.requests[0]["notebook_name"] == "LFW"
    assert cache.requests[0]["revision"] == "rev-1"
    assert cache.requests[0]["page_id"] == "page-a"
    assert cache.requests[0]["scale"] == 0.5


@pytest.mark.asyncio
async def test_get_page_image_uses_cached_revision_without_redownloading(tmp_path) -> None:
    organizer_api = _api_module()
    uploader = _FakeUploader()
    cache = _FakeCache(tmp_path / "page.png")
    api = organizer_api.OrganizerApi(
        uploader=uploader,
        snapshot_loader=lambda _name, _bytes: _snapshot(),
        image_cache=cache,
        page_renderer=lambda _snapshot, _page_id: Image.new("RGB", (20, 10), "white"),
    )

    await api.get_snapshot("LFW")
    result = await api.get_page_image("LFW", "page-a", scale=0.25, revision="rev-1")

    assert result["media_type"] == "image/png"
    assert uploader.downloaded == ["LFW.note"]
    assert cache.requests[0]["revision"] == "rev-1"


@pytest.mark.asyncio
async def test_get_page_image_rejects_stale_revision_after_fallback_download(tmp_path) -> None:
    organizer_api = _api_module()
    uploader = _FakeUploader()
    api = organizer_api.OrganizerApi(
        uploader=uploader,
        snapshot_loader=lambda _name, _bytes: _snapshot(),
        image_cache=_FakeCache(tmp_path / "page.png"),
        page_renderer=lambda _snapshot, _page_id: Image.new("RGB", (20, 10), "white"),
    )

    with pytest.raises(KeyError, match="cached snapshot not found"):
        await api.get_page_image("LFW", "page-a", scale=0.25, revision="stale-rev")

    assert uploader.downloaded == ["LFW.note"]


@pytest.mark.asyncio
async def test_preview_reorder_rejects_stale_revision(tmp_path) -> None:
    organizer_api = _api_module()
    api = organizer_api.OrganizerApi(
        uploader=_FakeUploader(),
        snapshot_loader=lambda _name, _bytes: _snapshot(),
        image_cache=_FakeCache(tmp_path / "page.png"),
        page_renderer=lambda _snapshot, _page_id: Image.new("RGB", (20, 10), "white"),
    )

    result = await api.preview_reorder(
        "LFW",
        expected_revision="old-revision",
        page_order=["page-b", "page-a"],
    )

    assert result == {
        "ok": False,
        "reason": "stale_revision",
        "current_revision": "rev-1",
    }


@pytest.mark.asyncio
async def test_preview_reorder_rejects_invalid_page_order(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    organizer_api = _api_module()
    api = organizer_api.OrganizerApi(
        uploader=_FakeUploader(),
        snapshot_loader=lambda _name, _bytes: _snapshot(),
        image_cache=_FakeCache(tmp_path / "page.png"),
        page_renderer=lambda _snapshot, _page_id: Image.new("RGB", (20, 10), "white"),
    )
    monkeypatch.setattr(
        organizer_api.note_reorder,
        "reorder_pages",
        lambda _bytes, *, page_order: (_ for _ in ()).throw(ValueError("bad order")),
    )

    result = await api.preview_reorder(
        "LFW",
        expected_revision="rev-1",
        page_order=["page-a", "page-a"],
    )

    assert result["ok"] is False
    assert result["reason"] == "invalid_page_order"
    assert "bad order" in result["error"]


@pytest.mark.asyncio
async def test_preview_reorder_rejects_unsupported_link_metadata(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    organizer_api = _api_module()
    api = organizer_api.OrganizerApi(
        uploader=_FakeUploader(),
        snapshot_loader=lambda _name, _bytes: _snapshot(),
        image_cache=_FakeCache(tmp_path / "page.png"),
        page_renderer=lambda _snapshot, _page_id: Image.new("RGB", (20, 10), "white"),
    )
    monkeypatch.setattr(
        organizer_api.note_reorder,
        "reorder_pages",
        lambda _bytes, *, page_order: (_ for _ in ()).throw(
            organizer_api.note_reorder.UnsupportedLinkMetadataError("unsafe link")
        ),
    )

    result = await api.preview_reorder(
        "LFW",
        expected_revision="rev-1",
        page_order=["page-b", "page-a"],
    )

    assert result["ok"] is False
    assert result["reason"] == "unsupported_link_metadata"
    assert "unsafe link" in result["error"]


@pytest.mark.asyncio
async def test_apply_reorder_uploads_reordered_bytes_without_second_download(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    organizer_api = _api_module()
    uploader = _FakeUploader()
    api = organizer_api.OrganizerApi(
        uploader=uploader,
        snapshot_loader=lambda _name, _bytes: _snapshot(),
        image_cache=_FakeCache(tmp_path / "page.png"),
        page_renderer=lambda _snapshot, _page_id: Image.new("RGB", (20, 10), "white"),
    )
    monkeypatch.setattr(
        organizer_api.note_reorder,
        "reorder_pages",
        lambda _bytes, *, page_order: b"reordered-bytes",
    )

    result = await api.apply_reorder(
        "LFW",
        expected_revision="rev-1",
        page_order=["page-b", "page-a"],
    )

    assert result["ok"] is True
    assert result["revision"] == hashlib.sha256(b"reordered-bytes").hexdigest()
    assert uploader.uploaded[0][1] == "LFW.note"
    assert uploader.uploaded_bytes == [b"reordered-bytes"]
    assert uploader.downloaded == ["LFW.note"]


@pytest.mark.asyncio
async def test_upgrade_notebook_format_rebuilds_an_old_note_and_backs_it_up(
    tmp_path,
) -> None:
    import supernotelib.parser as sn_parser

    from tests.notebook_probe import FIXTURE

    organizer_api = _api_module()
    latest = sn_parser.SupernoteXParser.SN_SIGNATURES[-1]
    old_bytes = FIXTURE.read_bytes().replace(
        latest.encode(), b"SN_FILE_VER_20230015"
    )
    uploader = _FakeUploader()
    uploader.download_payloads = {"Deloitte.note": old_bytes}
    api = organizer_api.OrganizerApi(
        uploader=uploader,
        snapshot_loader=lambda _name, _bytes: _snapshot(),
        image_cache=_FakeCache(tmp_path / "page.png"),
        page_renderer=lambda _snapshot, _page_id: Image.new("RGB", (20, 10), "white"),
        backups_root=tmp_path / "backups",
    )

    result = await api.upgrade_notebook_format("Deloitte")

    assert result["ok"] is True
    assert result["changed"] is True
    assert [target for _path, target in uploader.uploaded] == ["Deloitte.note"]
    assert latest.encode() in uploader.uploaded_bytes[0]
    assert Path(result["backup"]).read_bytes() == old_bytes
    assert result["backup"].startswith(str(tmp_path / "backups"))


@pytest.mark.asyncio
async def test_upgrade_notebook_format_leaves_a_current_note_alone(tmp_path) -> None:
    from tests.notebook_probe import FIXTURE

    organizer_api = _api_module()
    uploader = _FakeUploader()
    uploader.download_payloads = {"Quick.note": FIXTURE.read_bytes()}
    api = organizer_api.OrganizerApi(
        uploader=uploader,
        snapshot_loader=lambda _name, _bytes: _snapshot(),
        image_cache=_FakeCache(tmp_path / "page.png"),
        page_renderer=lambda _snapshot, _page_id: Image.new("RGB", (20, 10), "white"),
        backups_root=tmp_path / "backups",
    )

    result = await api.upgrade_notebook_format("Quick")

    assert result == {"ok": True, "changed": False, "reason": "already_current"}
    assert uploader.uploaded == []


@pytest.mark.asyncio
async def test_move_page_to_notebook_uploads_target_then_source(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    organizer_api = _api_module()
    uploader = _FakeUploader()
    uploader.download_payloads = {
        "LFW.note": b"source-bytes",
        "Quick.note": b"target-bytes",
    }
    api = _move_api(tmp_path, uploader)
    monkeypatch.setattr(
        organizer_api.note_page_ops,
        "copy_pages_to_end",
        lambda source, target, *, source_pages: b"target-with-page",
    )
    monkeypatch.setattr(
        organizer_api.note_page_ops,
        "remove_pages",
        lambda source, *, pages: b"source-without-page",
    )

    result = await api.move_page_to_notebook(
        "LFW",
        "page-b",
        source_revision="rev-1",
        target_notebook="Quick",
    )

    assert result["ok"] is True
    assert result["source_notebook"] == "LFW"
    assert result["target_notebook"] == "Quick"
    assert result["page_id"] == "page-b"
    assert result["source_revision"] == hashlib.sha256(b"source-without-page").hexdigest()
    assert result["target_revision"] == hashlib.sha256(b"target-with-page").hexdigest()
    assert uploader.downloaded == ["LFW.note", "Quick.note"]
    assert [target for _path, target in uploader.uploaded] == ["Quick.note", "LFW.note"]
    assert uploader.uploaded_bytes == [b"target-with-page", b"source-without-page"]


@pytest.mark.asyncio
async def test_move_page_to_notebook_refuses_an_old_file_format(
    tmp_path,
    monkeypatch: [REDACTED],
) -> None:
    organizer_api = _api_module()
    uploader = _FakeUploader()
    uploader.download_payloads = {
        "LFW.note": b"source-bytes",
        "Quick.note": b"target-bytes",
    }
    api = _move_api(tmp_path, uploader)

    def _old_format(*_args, **_kwargs):
        raise ValueError(
            "Only latest file format version is supported "
            "(SN_FILE_VER_20230015 != SN_FILE_VER_20260016)"
        )

    monkeypatch.setattr(organizer_api.note_page_ops, "copy_pages_to_end", _old_format)

    result = await api.move_page_to_notebook(
        "LFW",
        "page-b",
        source_revision="rev-1",
        target_notebook="Quick",
    )

    assert result["ok"] is False
    assert result["reason"] == "unsupported_file_format"
    assert "older Supernote file format" in result["error"]
    assert uploader.uploaded == []


@pytest.mark.asyncio
async def test_reorder_preview_refuses_an_old_file_format(
    tmp_path,
    monkeypatch: [REDACTED],
) -> None:
    organizer_api = _api_module()
    api = organizer_api.OrganizerApi(
        uploader=_FakeUploader(),
        snapshot_loader=lambda _name, _bytes: _snapshot(),
        image_cache=_FakeCache(tmp_path / "page.png"),
        page_renderer=lambda _snapshot, _page_id: Image.new("RGB", (20, 10), "white"),
    )
    monkeypatch.setattr(
        organizer_api.note_reorder,
        "reorder_pages",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            ValueError(
                "Only latest file format version is supported "
                "(SN_FILE_VER_20230015 != SN_FILE_VER_20260016)"
            )
        ),
    )

    result = await api.preview_reorder(
        "LFW",
        expected_revision="rev-1",
        page_order=["page-b", "page-a"],
    )

    assert result["ok"] is False
    assert result["reason"] == "unsupported_file_format"
    assert "older Supernote file format" in result["error"]


@pytest.mark.asyncio
async def test_move_page_to_notebook_rejects_stale_source_revision(tmp_path) -> None:
    uploader = _FakeUploader()
    uploader.download_payloads = {"LFW.note": b"source-bytes"}
    api = _move_api(tmp_path, uploader)

    result = await api.move_page_to_notebook(
        "LFW",
        "page-b",
        source_revision="old-rev",
        target_notebook="Quick",
    )

    assert result == {
        "ok": False,
        "reason": "stale_revision",
        "current_revision": "rev-1",
    }
    assert uploader.downloaded == ["LFW.note"]
    assert uploader.uploaded == []


@pytest.mark.asyncio
async def test_move_page_to_notebook_rejects_same_notebook(tmp_path) -> None:
    uploader = _FakeUploader()
    api = _move_api(tmp_path, uploader)

    result = await api.move_page_to_notebook(
        "LFW",
        "page-b",
        source_revision="rev-1",
        target_notebook="LFW",
    )

    assert result == {"ok": False, "reason": "same_notebook"}
    assert uploader.downloaded == []
    assert uploader.uploaded == []


@pytest.mark.asyncio
async def test_move_page_to_notebook_rejects_unknown_source_page(tmp_path) -> None:
    uploader = _FakeUploader()
    uploader.download_payloads = {"LFW.note": b"source-bytes"}
    api = _move_api(tmp_path, uploader)

    result = await api.move_page_to_notebook(
        "LFW",
        "missing-page",
        source_revision="rev-1",
        target_notebook="Quick",
    )

    assert result == {
        "ok": False,
        "reason": "unknown_page_id",
        "page_id": "missing-page",
    }
    assert uploader.downloaded == ["LFW.note"]
    assert uploader.uploaded == []


@pytest.mark.asyncio
async def test_move_page_to_notebook_reports_partial_failure_after_target_upload(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    organizer_api = _api_module()
    uploader = _FakeUploader()
    uploader.download_payloads = {
        "LFW.note": b"source-bytes",
        "Quick.note": b"target-bytes",
    }
    uploader.fail_upload_targets = {"LFW.note"}
    api = _move_api(tmp_path, uploader)
    monkeypatch.setattr(
        organizer_api.note_page_ops,
        "copy_pages_to_end",
        lambda source, target, *, source_pages: b"target-with-page",
    )
    monkeypatch.setattr(
        organizer_api.note_page_ops,
        "remove_pages",
        lambda source, *, pages: b"source-without-page",
    )

    result = await api.move_page_to_notebook(
        "LFW",
        "page-b",
        source_revision="rev-1",
        target_notebook="Quick",
    )

    assert result["ok"] is False
    assert result["reason"] == "partial_move_target_uploaded_source_failed"
    assert result["source_notebook"] == "LFW"
    assert result["target_notebook"] == "Quick"
    assert result["page_id"] == "page-b"
    assert "upload failed for LFW.note" in result["error"]
    assert [target for _path, target in uploader.uploaded] == ["Quick.note", "LFW.note"]


# --- listing + snapshot caches (the /organizer render cost fix) ---------------


class _MutableListingUploader(_FakeUploader):
    """Listing fake whose updateTime/size can change, like the cloud after a
    real device sync or a write from elsewhere."""

    def __init__(self) -> None:
        super().__init__()
        self.update_time = 10
        self.size = 100
        self.list_calls = 0

    async def list_notebooks(self) -> list[dict]:
        self.list_calls += 1
        return [
            {
                "fileName": "LFW.note",
                "isFolder": "N",
                "id": "file-1",
                "updateTime": self.update_time,
                "size": self.size,
            }
        ]


def _snapshot_with_revision(revision: str) -> NotebookSnapshot:
    snapshot = _snapshot()
    return NotebookSnapshot(
        notebook_name=snapshot.notebook_name,
        revision=revision,
        page_order=list(snapshot.page_order),
        pages=dict(snapshot.pages),
        metadata=snapshot.metadata,
    )


def _cacheable_api(tmp_path, uploader, **kwargs):
    organizer_api = _api_module()
    snapshots = {
        b"v1": _snapshot(),
        b"v2": _snapshot_with_revision("rev-2"),
    }
    return organizer_api.OrganizerApi(
        uploader=uploader,
        snapshot_loader=lambda name, note_bytes: snapshots.get(note_bytes, _snapshot()),
        image_cache=_FakeCache(tmp_path / "page.png"),
        page_renderer=lambda _snapshot, _page_id: Image.new("RGB", (20, 10), "white"),
        **kwargs,
    )


@pytest.mark.asyncio
async def test_list_notebooks_reuses_one_listing_within_ttl(tmp_path) -> None:
    uploader = _MutableListingUploader()
    api = _cacheable_api(tmp_path, uploader)

    first = await api.list_notebooks()
    second = await api.list_notebooks()

    assert [entry["name"] for entry in first] == ["LFW"]
    assert first == second
    assert uploader.list_calls == 1


@pytest.mark.asyncio
async def test_list_notebooks_refetches_listing_after_ttl(tmp_path) -> None:
    uploader = _MutableListingUploader()
    api = _cacheable_api(tmp_path, uploader, listing_ttl_s=0.0)

    await api.list_notebooks()
    uploader.update_time = 11
    second = await api.list_notebooks()

    assert uploader.list_calls == 2
    assert second[0]["update_time"] == 11


@pytest.mark.asyncio
async def test_get_snapshot_serves_cached_payload_without_redownload(tmp_path) -> None:
    uploader = _MutableListingUploader()
    uploader.download_payloads = {"LFW.note": b"v1"}
    api = _cacheable_api(tmp_path, uploader)

    first = await api.get_snapshot("LFW")
    second = await api.get_snapshot("LFW")

    assert uploader.downloaded == ["LFW.note"]
    assert second == first
    assert second["revision"] == "rev-1"


@pytest.mark.asyncio
async def test_get_snapshot_invalidates_on_real_cloud_change(tmp_path) -> None:
    """A real change on the cloud (updateTime/size move) must invalidate the
    cached snapshot on the next request — not on a timer."""
    uploader = _MutableListingUploader()
    uploader.download_payloads = {"LFW.note": b"v1"}
    api = _cacheable_api(tmp_path, uploader, listing_ttl_s=0.0)

    first = await api.get_snapshot("LFW")
    assert first["revision"] == "rev-1"

    # the device synced a change: same file, new updateTime and size
    uploader.update_time = 11
    uploader.size = 140
    uploader.download_payloads = {"LFW.note": b"v2"}

    second = await api.get_snapshot("LFW")

    assert uploader.downloaded == ["LFW.note", "LFW.note"]
    assert second["revision"] == "rev-2"


@pytest.mark.asyncio
async def test_get_snapshot_redownloads_after_max_age_with_unchanged_listing(
    tmp_path,
) -> None:
    """Distrust ceiling: if the cloud metadata never moves, the cache still
    refreshes within snapshot_max_age_s so a lying updateTime cannot pin a
    stale page forever."""
    uploader = _MutableListingUploader()
    uploader.download_payloads = {"LFW.note": b"v1"}
    api = _cacheable_api(tmp_path, uploader, snapshot_max_age_s=0.0)

    await api.get_snapshot("LFW")
    await api.get_snapshot("LFW")

    assert uploader.downloaded == ["LFW.note", "LFW.note"]


@pytest.mark.asyncio
async def test_get_snapshot_redownloads_when_listing_fails(tmp_path) -> None:
    """The cache check must never break the page: a listing failure falls back
    to the uncached download path."""

    class _BrokenListingUploader(_MutableListingUploader):
        fail_listing = False

        async def list_notebooks(self) -> list[dict]:
            if self.fail_listing:
                raise RuntimeError("listing unavailable")
            return await super().list_notebooks()

    uploader = _BrokenListingUploader()
    uploader.download_payloads = {"LFW.note": b"v1"}
    api = _cacheable_api(tmp_path, uploader, listing_ttl_s=0.0)

    first = await api.get_snapshot("LFW")
    uploader.fail_listing = True

    second = await api.get_snapshot("LFW")

    assert uploader.downloaded == ["LFW.note", "LFW.note"]
    assert second == first


@pytest.mark.asyncio
async def test_apply_reorder_invalidates_snapshot_and_listing_caches(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    organizer_api = _api_module()
    uploader = _MutableListingUploader()
    uploader.download_payloads = {"LFW.note": b"v1"}
    api = _cacheable_api(tmp_path, uploader)
    monkeypatch.setattr(
        organizer_api.note_reorder,
        "reorder_pages",
        lambda _bytes, *, page_order: b"v2",
    )

    await api.get_snapshot("LFW")
    result = await api.apply_reorder(
        "LFW",
        expected_revision="rev-1",
        page_order=["page-b", "page-a"],
    )

    assert result["ok"] is True
    # the organizer's own write invalidated the cache: the next read re-lists
    # (new updateTime) and re-downloads instead of serving the pre-write page
    uploader.update_time = 11
    uploader.download_payloads = {"LFW.note": b"v2"}
    after = await api.get_snapshot("LFW")
    assert uploader.list_calls == 2
    assert uploader.downloaded == ["LFW.note", "LFW.note", "LFW.note"]
    assert after["revision"] == "rev-2"


@pytest.mark.asyncio
async def test_move_page_invalidates_source_and_target_snapshot_caches(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    organizer_api = _api_module()
    uploader = _MutableListingUploader()
    uploader.download_payloads = {"LFW.note": b"v1"}
    api = _cacheable_api(tmp_path, uploader)
    monkeypatch.setattr(
        organizer_api.note_page_ops,
        "copy_pages_to_end",
        lambda source, target, *, source_pages: b"v2",
    )
    monkeypatch.setattr(
        organizer_api.note_page_ops,
        "remove_pages",
        lambda source, *, pages: b"v2",
    )

    await api.get_snapshot("LFW")
    result = await api.move_page_to_notebook(
        "LFW",
        "page-b",
        source_revision="rev-1",
        target_notebook="Quick",
    )

    assert result["ok"] is True
    uploader.update_time = 11
    uploader.download_payloads = {"LFW.note": b"v2"}
    after = await api.get_snapshot("LFW")
    assert uploader.downloaded == [
        "LFW.note",
        "LFW.note",
        "Quick.note",
        "LFW.note",
    ]
    assert after["revision"] == "rev-2"


@pytest.mark.asyncio
async def test_partial_move_failure_invalidates_uploaded_target_cache(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    organizer_api = _api_module()
    uploader = _MutableListingUploader()
    uploader.download_payloads = {"LFW.note": b"v1", "Quick.note": b"v1"}
    uploader.fail_upload_targets = {"LFW.note"}
    api = _cacheable_api(tmp_path, uploader)
    monkeypatch.setattr(
        organizer_api.note_page_ops,
        "copy_pages_to_end",
        lambda source, target, *, source_pages: b"v2",
    )
    monkeypatch.setattr(
        organizer_api.note_page_ops,
        "remove_pages",
        lambda source, *, pages: b"v2",
    )

    await api.get_snapshot("Quick")
    result = await api.move_page_to_notebook(
        "LFW",
        "page-b",
        source_revision="rev-1",
        target_notebook="Quick",
    )

    assert result["ok"] is False
    # the target really changed on the cloud even though the move reported
    # failure — its cached snapshot must not be served again
    uploader.download_payloads = {"Quick.note": b"v2"}
    after = await api.get_snapshot("Quick")
    assert uploader.downloaded == [
        "Quick.note",
        "LFW.note",
        "Quick.note",
        "Quick.note",
    ]
    assert after["revision"] == "rev-2"


@pytest.mark.asyncio
async def test_get_snapshot_labels_a_heading_with_the_pages_ocr_first_line(tmp_path) -> None:
    organizer_api = _api_module()
    from paia_supernote.note_snapshot import MetadataRecord

    snapshot = _snapshot()
    snapshot.pages["page-a"].headings.append(
        MetadataRecord(
            kind="heading",
            page_id="page-a",
            page_index=0,
            metadata={"TITLERECT": "455,116,527,46", "TITLELEVEL": "1"},
        )
    )
    api = organizer_api.OrganizerApi(
        uploader=_FakeUploader(),
        snapshot_loader=lambda _name, _bytes: snapshot,
        image_cache=_FakeCache(tmp_path / "page.png"),
        page_renderer=lambda _snapshot, _page_id: Image.new("RGB", (20, 10), "white"),
        page_text=lambda _name: {0: "**THE WORK VS TOOLS**\n\nbody line"},
    )

    result = await api.get_snapshot("LFW")

    headings = result["pages"]["page-a"]["headings"]
    assert len(headings) == 1
    assert headings[0]["label"] == "THE WORK VS TOOLS"
    assert headings[0]["rect"] == "455,116,527,46"
    assert result["pages"]["page-b"]["headings"] == []



@pytest.mark.asyncio
async def test_text_boxes_save_list_remove_and_land_in_the_snapshot(tmp_path) -> None:
    organizer_api = _api_module()
    from paia_supernote.text_boxes import TextBoxStore

    store = TextBoxStore(tmp_path / "state.db")
    api = organizer_api.OrganizerApi(
        uploader=_FakeUploader(),
        snapshot_loader=lambda _name, _bytes: _snapshot(),
        image_cache=_FakeCache(tmp_path / "page.png"),
        page_renderer=lambda _snapshot, _page_id: Image.new("RGB", (20, 10), "white"),
        text_boxes=store,
    )

    first = await api.get_snapshot("LFW")
    assert first["pages"]["page-a"]["textboxes"] == []
    assert first["pages"]["page-a"]["textbox_count"] == 0

    saved = api.save_text_box(
        "LFW",
        {"page_id": "page-a", "x": 10, "y": 20, "w": 300, "h": 80, "text": "buy apples"},
    )
    assert saved["ok"] is True
    box_id = saved["box"]["id"]
    assert [box["id"] for box in api.list_text_boxes("LFW")] == [box_id]

    second = await api.get_snapshot("LFW")
    assert second["pages"]["page-a"]["textboxes"][0]["text"] == "buy apples"
    assert second["pages"]["page-a"]["textbox_count"] == 1

    assert api.remove_text_box("LFW", box_id) == {"ok": True, "id": box_id}
    third = await api.get_snapshot("LFW")
    assert third["pages"]["page-a"]["textboxes"] == []


class _ArtifactUploader(_FakeUploader):
    async def list_notebooks(self) -> list[dict]:
        return [
            {"fileName": "Quick.note", "isFolder": "N", "id": "q", "updateTime": 1},
            {"fileName": "Mgmt_CONFLICT_20261221074357036.note", "isFolder": "N", "id": "c", "updateTime": 2},
            {"fileName": ".20240120_094205_54e0d50fedc6_tmp.note", "isFolder": "N", "id": "t", "updateTime": 3},
            {"fileName": "PaiaUploadProbe_CONFLICT_20261225.note", "isFolder": "N", "id": "p", "updateTime": 4},
        ]


@pytest.mark.asyncio
async def test_list_notebooks_hides_cloud_write_artifacts(tmp_path) -> None:
    organizer_api = _api_module()
    api = organizer_api.OrganizerApi(
        uploader=_ArtifactUploader(),
        snapshot_loader=lambda _name, _bytes: _snapshot(),
        image_cache=_FakeCache(tmp_path / "page.png"),
        page_renderer=lambda _snapshot, _page_id: Image.new("RGB", (20, 10), "white"),
    )

    result = await api.list_notebooks()

    assert [notebook["name"] for notebook in result] == ["Quick"]


def test_first_text_line_drops_a_short_line_and_cuts_a_long_one() -> None:
    organizer_api = _api_module()

    assert organizer_api.first_text_line("**THE WORK VS TOOLS**\n\nbody line") == "THE WORK VS TOOLS"
    assert organizer_api.first_text_line("GWN\nsecond line") is None
    assert organizer_api.first_text_line("") is None

    long_line = "lets Sar I want my Claude Deselup as my pattern including any artefacts " + "word " * 20
    label = organizer_api.first_text_line(long_line)

    assert label is not None
    assert label.endswith("\u2026")
    assert len(label) <= 81
    stem = label[:-1]
    assert long_line.startswith(stem)
    assert long_line[len(stem)] == " "


@pytest.mark.asyncio
async def test_page_reading_answers_from_the_record_for_the_current_ink(tmp_path) -> None:
    from paia_supernote.page_record import Reading, Record

    organizer_api = _api_module()
    record = Record(tmp_path / "record.db")
    record.init_schema()
    api = organizer_api.OrganizerApi(
        uploader=_FakeUploader(),
        snapshot_loader=lambda _name, _bytes: _snapshot(),
        image_cache=_FakeCache(tmp_path / "page.png"),
        page_renderer=lambda _snapshot, _page_id: Image.new("RGB", (20, 10), "white"),
        record=record,
    )

    assert await api.page_reading("LFW", "page-a") == {"state": "unread"}

    record.append(
        Reading(
            page_id="page-a",
            page_hash="abc",
            model="glm-5.3-vision",
            read_at="2026-12-30T12:00:00+00:00",
            text="hello",
        )
    )
    assert await api.page_reading("LFW", "page-a") == {
        "state": "read",
        "text": "hello",
        "model": "glm-5.3-vision",
        "read_at": "2026-12-30T12:00:00+00:00",
    }
    assert await api.page_reading("LFW", "nope") == {"state": "unknown"}


@pytest.mark.asyncio
async def test_page_reading_says_unavailable_without_a_record(tmp_path) -> None:
    organizer_api = _api_module()
    api = organizer_api.OrganizerApi(
        uploader=_FakeUploader(),
        snapshot_loader=lambda _name, _bytes: _snapshot(),
        image_cache=_FakeCache(tmp_path / "page.png"),
        page_renderer=lambda _snapshot, _page_id: Image.new("RGB", (20, 10), "white"),
    )

    assert await api.page_reading("LFW", "page-a") == {"state": "unavailable"}
