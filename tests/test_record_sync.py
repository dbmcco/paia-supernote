"""Record sync: observe a notebook, read the unread pages, export, commit."""

import sqlite3
import subprocess
from pathlib import Path

import pytest

from paia_supernote.note_snapshot import (
    NoteMetadataIndex,
    NotebookSnapshot,
    PageRecord,
)
from paia_supernote.page_record import Reading, Record
from paia_supernote.record_sync import (
    commit_record,
    import_page_state,
    sync_notebook,
)


def _snapshot(pages, notebook="Quick"):
    page_order = [pid for pid, _hash in pages]
    records = {
        pid: PageRecord(
            page_id=pid,
            page_index=index,
            starred=False,
            page_metadata={},
            content_hash=page_hash,
        )
        for index, (pid, page_hash) in enumerate(pages)
    }
    return NotebookSnapshot(
        notebook_name=notebook,
        revision="r1",
        page_order=page_order,
        pages=records,
        metadata=NoteMetadataIndex(
            headings_by_page_id={},
            keywords_by_page_id={},
            links_by_page_id={},
            stars_by_page_id={},
        ),
    )


class _FakeReader:
    vision_model_name = "fake-vision"

    def __init__(self, snapshot, texts=None, failures=None):
        self.snapshot = snapshot
        self.texts = texts or {}
        self.failures = failures or {}
        self.requested = []

    def build_snapshot(self, note_bytes, notebook, revision):
        return self.snapshot

    async def transcribe_pages(self, note_bytes, *, pages):
        self.requested.append(list(pages))
        texts = {p: self.texts[p] for p in pages if p in self.texts}
        failures = {p: self.failures[p] for p in pages if p in self.failures}
        return texts, failures


def _record(tmp_path: Path) -> Record:
    record = Record(tmp_path / "record.db")
    record.init_schema()
    return record


@pytest.mark.asyncio
async def test_sync_reads_the_unread_pages_and_keeps_their_text(tmp_path: Path) -> None:
    record = _record(tmp_path)
    reader = _FakeReader(_snapshot([("P1", "h1"), ("P2", "h2")]), texts={0: "first page", 1: "second page"})

    outcome = await sync_notebook("Quick", b"note", record=record, reader=reader, now="T")

    assert outcome.pages == 2
    assert outcome.read == ("P1", "P2")
    assert outcome.unread == 0
    assert reader.requested == [[0, 1]]
    first = record.latest("P1", "h1")
    assert first.text == "first page"
    assert first.model == "fake-vision"
    assert first.read_at == "T"


@pytest.mark.asyncio
async def test_sync_reads_nothing_the_second_time(tmp_path: Path) -> None:
    record = _record(tmp_path)
    reader = _FakeReader(_snapshot([("P1", "h1")]), texts={0: "first page"})
    await sync_notebook("Quick", b"note", record=record, reader=reader, now="T")

    outcome = await sync_notebook("Quick", b"note", record=record, reader=reader, now="T2")

    assert outcome.read == ()
    assert reader.requested == [[0]]


@pytest.mark.asyncio
async def test_sync_stops_at_the_cap_and_says_what_is_left(tmp_path: Path) -> None:
    record = _record(tmp_path)
    reader = _FakeReader(_snapshot([("P1", "h1"), ("P2", "h2")]), texts={0: "one", 1: "two"})

    first = await sync_notebook("Quick", b"note", record=record, reader=reader, cap=1, now="T")
    assert first.read == ("P1",)
    assert first.unread == 1
    assert reader.requested == [[0]]

    second = await sync_notebook("Quick", b"note", record=record, reader=reader, cap=1, now="T2")
    assert second.read == ("P2",)
    assert second.unread == 0


@pytest.mark.asyncio
async def test_a_page_whose_ink_changed_is_read_again_and_keeps_both_readings(
    tmp_path: Path,
) -> None:
    record = _record(tmp_path)
    reader = _FakeReader(_snapshot([("P1", "h1")]), texts={0: "v1"})
    await sync_notebook("Quick", b"note", record=record, reader=reader, now="T")

    reader.snapshot = _snapshot([("P1", "h1b")])
    reader.texts = {0: "v2"}
    outcome = await sync_notebook("Quick", b"note", record=record, reader=reader, now="T2")

    assert outcome.changed == ("P1",)
    assert outcome.read == ("P1",)
    assert [r.text for r in record.readings("P1")] == ["v1", "v2"]


@pytest.mark.asyncio
async def test_a_page_the_model_could_not_read_stays_unread(tmp_path: Path) -> None:
    record = _record(tmp_path)
    reader = _FakeReader(
        _snapshot([("P1", "h1"), ("P2", "h2")]),
        texts={0: "one"},
        failures={1: "vision timeout"},
    )

    outcome = await sync_notebook("Quick", b"note", record=record, reader=reader, now="T")

    assert outcome.read == ("P1",)
    assert outcome.failed == ("P2",)
    assert outcome.unread == 1
    assert record.has("P2", "h2") is False

    reader.failures = {}
    reader.texts = {1: "two"}
    again = await sync_notebook("Quick", b"note", record=record, reader=reader, now="T2")
    assert again.read == ("P2",)
    assert again.unread == 0


def test_import_page_state_keeps_the_readings_it_can_place(tmp_path: Path) -> None:
    record = _record(tmp_path)
    state_db = tmp_path / "state.db"
    conn = sqlite3.connect(state_db)
    conn.execute(
        """
        CREATE TABLE page_state (
            notebook TEXT, page INTEGER, source_revision TEXT, raw_text TEXT,
            ocr_model TEXT, ocr_updated_at TEXT
        )
        """
    )
    conn.execute(
        "INSERT INTO page_state VALUES (?,?,?,?,?,?)",
        (
            "Quick",
            3,
            "1798585740000:abc:P20261112105213865436dY1mCjA0OuXh:" + "a" * 64,
            "Top Actors",
            "qwen3-vl:8b",
            "2026-12-29T22:07:00+00:00",
        ),
    )
    conn.execute(
        "INSERT INTO page_state VALUES (?,?,?,?,?,?)",
        (
            "Mgmt",
            2,
            "1797847224000:def:9EC4EE6DD0C44B4C8334C2FA11EE23C3:" + "b" * 64,
            "Old reading",
            "glm-4.5v",
            "2026-12-21T10:00:57+00:00",
        ),
    )
    conn.execute(
        "INSERT INTO page_state VALUES (?,?,?,?,?,?)",
        ("LFW", 1, "1798585740000:onlytwo", "No page id here", "m", "T")
    )
    conn.commit()
    conn.close()

    assert import_page_state(record, state_db) == 2
    assert record.has("P20261112105213865436dY1mCjA0OuXh", "a" * 64) is True
    assert record.has("9EC4EE6DD0C44B4C8334C2FA11EE23C3", "b" * 64) is True
    assert import_page_state(record, state_db) == 0


def test_commit_record_commits_only_when_something_changed(tmp_path: Path) -> None:
    root = tmp_path / "record"
    root.mkdir()
    for command in (
        ["init", "-q"],
        ["config", "user.email", "t@example.com"],
        ["config", "user.name", "test"],
    ):
        subprocess.run(["git", "-C", str(root), *command], check=True)

    record = _record(tmp_path)
    record.observe("Quick", [("P1", "h1")])
    record.export(root)

    assert commit_record(root, "Quick: 1 page") is True
    assert commit_record(root, "Quick: nothing") is False
    record.append(
        Reading(page_id="P1", page_hash="h1", model="m", read_at="T", text="hi")
    )
    record.export(root)
    assert commit_record(root, "Quick: read P1") is True


@pytest.mark.asyncio
async def test_transcribe_pages_reads_each_page_and_isolates_a_failing_one(
    monkeypatch,
) -> None:
    from paia_supernote.reader import SupernoteReader
    from tests.notebook_probe import FIXTURE

    reader = SupernoteReader(
        vision_backend="lunaroute", lunaroute_vision_model="fake-vision"
    )
    seen: list[int] = []

    async def fake_transcribe(self, page_image):
        seen.append(1)
        if len(seen) == 2:
            raise RuntimeError("vision timeout")
        return "text of page " + str(len(seen))

    monkeypatch.setattr(SupernoteReader, "_transcribe_page", fake_transcribe)

    texts, failures = await reader.transcribe_pages(
        FIXTURE.read_bytes(), pages=[0, 1, 9]
    )

    assert texts == {0: "text of page 1"}
    assert "vision timeout" in failures[1]
    assert failures[9] == "page not in the note"
    assert reader.vision_model_name == "fake-vision"
