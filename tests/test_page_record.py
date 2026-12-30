"""The page record: readings kept per (page id, content hash), written out as files."""

from pathlib import Path

from paia_supernote.page_record import Observed, Reading, Record

T0 = "2026-12-30T10:00:00+00:00"
T1 = "2026-12-30T11:00:00+00:00"


def _record(tmp_path: Path) -> Record:
    record = Record(tmp_path / "record.db")
    record.init_schema()
    return record


def _reading(
    page_id: str = "P1",
    page_hash: str = "h1",
    model: str = "glm-5.3-vision",
    read_at: str = T0,
    text: str = "Top Actors",
) -> Reading:
    return Reading(
        page_id=page_id,
        page_hash=page_hash,
        model=model,
        read_at=read_at,
        text=text,
    )


def test_a_reading_is_kept_and_the_same_fact_twice_is_one_fact(tmp_path: Path) -> None:
    record = _record(tmp_path)
    first = _reading()
    second = _reading(model="qwen3-vl", read_at=T1, text="Top Actors again")

    assert record.append(first) is True
    assert record.append(second) is True
    assert record.append(second) is False

    assert record.has("P1", "h1") is True
    assert record.has("P1", "h2") is False
    assert [reading.text for reading in record.readings("P1")] == [
        "Top Actors",
        "Top Actors again",
    ]
    assert record.latest("P1", "h1") == second


def test_observe_tracks_pages_by_id_hash_and_order(tmp_path: Path) -> None:
    record = _record(tmp_path)

    assert record.observe("Quick", [("P1", "h1"), ("P2", "h2")]) == Observed(
        added=("P1", "P2"), changed=(), moved=(), removed=()
    )
    assert record.observe("Quick", [("P2", "h2"), ("P1", "h1")]) == Observed(
        added=(), changed=(), moved=(), removed=()
    )
    assert record.observe("Quick", [("P2", "h3"), ("P1", "h1")]) == Observed(
        added=(), changed=("P2",), moved=(), removed=()
    )
    assert record.observe("Quick", [("P1", "h1")]) == Observed(
        added=(), changed=(), moved=(), removed=("P2",)
    )
    assert [(spot.page_id, spot.page_index) for spot in record.pages("Quick")] == [
        ("P1", 0)
    ]


def test_a_page_that_moves_notebook_leaves_no_corpse_behind(tmp_path: Path) -> None:
    record = _record(tmp_path)
    record.observe("Quick", [("P1", "h1"), ("P2", "h2")])

    assert record.observe("Quick", [("P1", "h1")]) == Observed(
        added=(), changed=(), moved=(), removed=("P2",)
    )
    assert record.observe("Dev", [("P2", "h2")]) == Observed(
        added=("P2",), changed=(), moved=("P2",), removed=()
    )
    assert [spot.page_id for spot in record.pages("Quick")] == ["P1"]
    assert [spot.page_id for spot in record.pages("Dev")] == ["P2"]
    assert [spot.page_id for spot in record.pages("Quick", include_gone=True)] == ["P1"]


def test_a_copied_page_in_two_notebooks_reads_the_same_ink_once(tmp_path: Path) -> None:
    record = _record(tmp_path)
    record.observe("PKM", [("P5", "h5"), ("P6", "h6")])
    assert record.observe("Zettle", [("P5", "h5")]).added == ("P5",)

    assert [(s.notebook, s.page_id) for s in record.unread()] == [
        ("PKM", "P5"),
        ("PKM", "P6"),
        ("Zettle", "P5"),
    ]

    record.append(_reading(page_id="P5", page_hash="h5"))
    assert [(s.notebook, s.page_id) for s in record.unread()] == [("PKM", "P6")]


def test_a_page_id_twice_in_one_notebook_is_one_spot(tmp_path: Path) -> None:
    record = _record(tmp_path)

    assert record.observe("Zettle", [("P1", "h1"), ("P1", "h1")]).added == ("P1",)
    assert len(record.pages("Zettle")) == 1


def test_unread_is_every_current_page_hash_with_no_reading(tmp_path: Path) -> None:
    record = _record(tmp_path)
    record.observe("Quick", [("P1", "h1"), ("P2", "h2")])
    record.observe("Dev", [("P3", "h3")])

    assert [(p.notebook, p.page_id) for p in record.unread()] == [
        ("Dev", "P3"),
        ("Quick", "P1"),
        ("Quick", "P2"),
    ]

    record.append(_reading(page_id="P1", page_hash="h1"))
    assert [(p.notebook, p.page_id) for p in record.unread()] == [
        ("Dev", "P3"),
        ("Quick", "P2"),
    ]

    # New ink on a page that was read makes its new hash unread again.
    record.observe("Quick", [("P1", "h1b"), ("P2", "h2")])
    assert [(p.notebook, p.page_id) for p in record.unread()] == [
        ("Dev", "P3"),
        ("Quick", "P1"),
        ("Quick", "P2"),
    ]


def test_export_writes_one_file_per_page_and_an_order_file(tmp_path: Path) -> None:
    record = _record(tmp_path)
    record.observe("Quick", [("P1", "h1"), ("P2", "h2")])
    record.append(_reading(page_id="P1", page_hash="h1", text="Top Actors\nto suck out"))
    root = tmp_path / "record"

    record.export(root)

    notebook = (root / "Quick" / "_notebook.md").read_text()
    assert "notebook: Quick" in notebook
    assert "1. [P1](P1.md)" in notebook
    assert "2. [P2](P2.md)" in notebook

    page = (root / "Quick" / "P1.md").read_text()
    assert "page: P1" in page
    assert "hash: h1" in page
    assert "state: read" in page
    assert "model: glm-5.3-vision" in page
    assert "Top Actors\nto suck out" in page

    unread = (root / "Quick" / "P2.md").read_text()
    assert "state: unread" in unread
    assert "model:" not in unread

    assert sorted(p.name for p in (root / "Quick").iterdir()) == [
        "P1.md",
        "P2.md",
        "_notebook.md",
    ]


def test_export_is_the_same_bytes_every_time(tmp_path: Path) -> None:
    record = _record(tmp_path)
    record.observe("Quick", [("P1", "h1"), ("P2", "h2")])
    record.append(_reading(page_id="P1", page_hash="h1"))
    root = tmp_path / "record"

    record.export(root)
    first = {p: p.read_bytes() for p in root.rglob("*.md")}
    record.export(root)
    second = {p: p.read_bytes() for p in root.rglob("*.md")}

    assert first == second


def test_an_earlier_reading_of_older_ink_stays_in_the_file(tmp_path: Path) -> None:
    record = _record(tmp_path)
    record.observe("Quick", [("P1", "h1")])
    record.append(_reading(page_id="P1", page_hash="h1", text="first reading"))
    record.observe("Quick", [("P1", "h2")])
    record.append(
        _reading(
            page_id="P1",
            page_hash="h2",
            model="qwen3-vl",
            read_at=T1,
            text="second reading",
        )
    )

    record.export(tmp_path / "record")
    page = (tmp_path / "record" / "Quick" / "P1.md").read_text()

    assert "second reading" in page
    assert "## Earlier ink" in page
    assert "first reading" in page
    assert page.index("second reading") < page.index("first reading")


def test_a_page_that_moves_notebook_moves_its_file_and_keeps_its_reading(
    tmp_path: Path,
) -> None:
    record = _record(tmp_path)
    root = tmp_path / "record"
    record.observe("Quick", [("P1", "h1"), ("P2", "h2")])
    record.append(_reading(page_id="P2", page_hash="h2", text="P2 text"))
    record.export(root)

    record.observe("Quick", [("P1", "h1")])
    record.observe("Dev", [("P2", "h2")])
    record.export(root)

    assert not (root / "Quick" / "P2.md").exists()
    assert "P2 text" in (root / "Dev" / "P2.md").read_text()
    assert "P2" not in (root / "Quick" / "_notebook.md").read_text()


def test_a_removed_page_keeps_its_file_and_its_text(tmp_path: Path) -> None:
    record = _record(tmp_path)
    root = tmp_path / "record"
    record.observe("Quick", [("P1", "h1"), ("P2", "h2")])
    record.append(_reading(page_id="P2", page_hash="h2", text="gone page text"))

    record.observe("Quick", [("P1", "h1")])
    record.export(root)

    page = (root / "Quick" / "P2.md").read_text()
    assert "state: gone" in page
    assert "gone page text" in page
    notebook = (root / "Quick" / "_notebook.md").read_text()
    assert "2. [P2](P2.md)" not in notebook
    assert "Gone" in notebook


def test_the_index_can_be_rebuilt_from_the_files_alone(tmp_path: Path) -> None:
    from paia_supernote.page_record import load_record

    record = _record(tmp_path)
    record.observe("Quick", [("P1", "h1"), ("P2", "h2"), ("P3", "h3")])
    record.append(_reading(page_id="P1", page_hash="h1", text="first line\nsecond line"))
    record.append(
        _reading(page_id="P1", page_hash="h1", model="qwen3-vl", read_at=T1, text="read again")
    )
    record.append(_reading(page_id="P1", page_hash="h0", read_at="2026-12-01T00:00:00+00:00", text="older ink"))
    record.append(_reading(page_id="P2", page_hash="h2", text="page two"))
    record.append(_reading(page_id="P99", page_hash="h99", text="unfiled page"))
    record.observe("Quick", [("P1", "h1"), ("P3", "h3")])
    record.observe("Dev", [("P9", "h9")])
    root = tmp_path / "record"
    record.export(root)
    before = {p.relative_to(root): p.read_bytes() for p in root.rglob("*.md")}

    rebuilt = load_record(root, tmp_path / "rebuilt.db")
    rebuilt_root = tmp_path / "rebuilt"
    rebuilt.export(rebuilt_root)
    after = {
        p.relative_to(rebuilt_root): p.read_bytes()
        for p in rebuilt_root.rglob("*.md")
    }

    assert before == after
