"""The page record: every Supernote page's text, appended by (page id, content hash).

A reading is a fact: the text a named model produced from a page's ink at a
given content hash, at a given time. Facts are appended and never edited. The
present — which pages a notebook holds, in what order, what each one says now —
is a view over those facts and the last snapshot seen.

The Markdown tree written by export() is the record's durable form: one file
per page, one order file per notebook, plain enough for git to diff. The SQLite
file is the index the sync writes through.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .db import connect, migrate

@dataclass(frozen=True, slots=True)
class Reading:
    """One model's reading of one page at one content hash."""

    page_id: str
    page_hash: str
    model: str
    read_at: str
    text: str


@dataclass(frozen=True, slots=True)
class PageSpot:
    """A page as the record last saw it: where it lives and what its ink hashes to."""

    notebook: str
    page_id: str
    page_hash: str
    page_index: int
    active: bool = True


@dataclass(frozen=True, slots=True)
class Observed:
    added: tuple[str, ...] = ()
    changed: tuple[str, ...] = ()
    moved: tuple[str, ...] = ()
    removed: tuple[str, ...] = ()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _folder_name(notebook: str) -> str:
    name = notebook.replace("/", "-").replace("\\", "-").strip()
    return name or "unnamed"


class Record:
    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)

    def init_schema(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with connect(self.db_path) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS reading (
                    page_id TEXT NOT NULL,
                    page_hash TEXT NOT NULL,
                    model TEXT NOT NULL,
                    read_at TEXT NOT NULL,
                    text TEXT NOT NULL,
                    PRIMARY KEY (page_id, page_hash, model, read_at)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS page (
                    notebook TEXT NOT NULL,
                    page_id TEXT NOT NULL,
                    page_hash TEXT NOT NULL,
                    page_index INTEGER NOT NULL,
                    active INTEGER NOT NULL DEFAULT 1,
                    first_seen TEXT NOT NULL,
                    last_seen TEXT NOT NULL,
                    gone_at TEXT,
                    PRIMARY KEY (notebook, page_id)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS notebook (
                    name TEXT PRIMARY KEY,
                    last_seen TEXT NOT NULL
                )
                """
            )
            migrate(conn)

    # -- readings ---------------------------------------------------------

    def append(self, reading: Reading) -> bool:
        """Keep a reading. The same fact appended twice is one fact."""
        with connect(self.db_path) as conn:
            cursor = conn.execute(
                """
                INSERT OR IGNORE INTO reading
                    (page_id, page_hash, model, read_at, text)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    reading.page_id,
                    reading.page_hash,
                    reading.model,
                    reading.read_at,
                    reading.text,
                ),
            )
            return cursor.rowcount == 1

    def has(self, page_id: str, page_hash: str) -> bool:
        with connect(self.db_path) as conn:
            row = conn.execute(
                "SELECT 1 FROM reading WHERE page_id = ? AND page_hash = ? LIMIT 1",
                (page_id, page_hash),
            ).fetchone()
        return row is not None

    def readings(self, page_id: str) -> list[Reading]:
        with connect(self.db_path) as conn:
            rows = conn.execute(
                """
                SELECT page_id, page_hash, model, read_at, text
                FROM reading WHERE page_id = ?
                ORDER BY read_at ASC, rowid ASC
                """,
                (page_id,),
            ).fetchall()
        return [Reading(*row) for row in rows]

    def latest(self, page_id: str, page_hash: str) -> Reading | None:
        with connect(self.db_path) as conn:
            row = conn.execute(
                """
                SELECT page_id, page_hash, model, read_at, text
                FROM reading WHERE page_id = ? AND page_hash = ?
                ORDER BY read_at DESC, rowid DESC LIMIT 1
                """,
                (page_id, page_hash),
            ).fetchone()
        return Reading(*row) if row is not None else None

    # -- the pages seen ---------------------------------------------------

    def observe(
        self,
        notebook: str,
        pages: list[tuple[str, str]],
        *,
        now: str | None = None,
    ) -> Observed:
        """Record what a notebook holds now: page ids in order, each with its hash.

        A spot is (notebook, page id): a page id copied into a second notebook
        is a second spot that reads the same ink, and a page id that appears
        twice inside one notebook (a duplicated page) is one spot. A spot that
        goes away while the same page id is active in another notebook moved;
        it is dropped there rather than kept as a corpse.
        """
        stamp = now or _now_iso()
        added: list[str] = []
        changed: list[str] = []
        moved: list[str] = []
        removed: list[str] = []
        ordered: list[tuple[str, str]] = []
        for page_id, page_hash in pages:
            if any(seen_id == page_id for seen_id, _hash in ordered):
                continue
            ordered.append((page_id, page_hash))
        seen = {page_id for page_id, _hash in ordered}
        with connect(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO notebook (name, last_seen) VALUES (?, ?)
                ON CONFLICT(name) DO UPDATE SET last_seen = excluded.last_seen
                """,
                (notebook, stamp),
            )
            known = {
                row[0]: (row[1], bool(row[2]))
                for row in conn.execute(
                    "SELECT page_id, page_hash, active FROM page WHERE notebook = ?",
                    (notebook,),
                )
            }
            for index, (page_id, page_hash) in enumerate(ordered):
                previous = known.get(page_id)
                if previous is None:
                    added.append(page_id)
                    gone_elsewhere = conn.execute(
                        "DELETE FROM page WHERE page_id = ? AND active = 0",
                        (page_id,),
                    )
                    if gone_elsewhere.rowcount:
                        moved.append(page_id)
                    conn.execute(
                        """
                        INSERT INTO page (notebook, page_id, page_hash, page_index,
                                          active, first_seen, last_seen, gone_at)
                        VALUES (?, ?, ?, ?, 1, ?, ?, NULL)
                        """,
                        (notebook, page_id, page_hash, index, stamp, stamp),
                    )
                    continue
                previous_hash, _active = previous
                if previous_hash != page_hash:
                    changed.append(page_id)
                conn.execute(
                    """
                    UPDATE page SET page_hash = ?, page_index = ?, active = 1,
                                    last_seen = ?, gone_at = NULL
                    WHERE notebook = ? AND page_id = ?
                    """,
                    (page_hash, index, stamp, notebook, page_id),
                )
            for page_id in sorted(
                page_id
                for page_id, (_hash, active) in known.items()
                if active and page_id not in seen
            ):
                elsewhere = conn.execute(
                    "SELECT 1 FROM page WHERE page_id = ? AND active = 1 AND notebook <> ? LIMIT 1",
                    (page_id, notebook),
                ).fetchone()
                if elsewhere is not None:
                    conn.execute(
                        "DELETE FROM page WHERE notebook = ? AND page_id = ?",
                        (notebook, page_id),
                    )
                    moved.append(page_id)
                else:
                    conn.execute(
                        """
                        UPDATE page SET active = 0, gone_at = ?, last_seen = ?
                        WHERE notebook = ? AND page_id = ?
                        """,
                        (stamp, stamp, notebook, page_id),
                    )
                    removed.append(page_id)
        return Observed(
            added=tuple(added),
            changed=tuple(changed),
            moved=tuple(moved),
            removed=tuple(removed),
        )

    def pages(self, notebook: str, *, include_gone: bool = False) -> list[PageSpot]:
        query = (
            "SELECT notebook, page_id, page_hash, page_index, active FROM page "
            "WHERE notebook = ?"
        )
        if not include_gone:
            query += " AND active = 1"
        query += " ORDER BY active DESC, page_index ASC, page_id ASC"
        with connect(self.db_path) as conn:
            rows = conn.execute(query, (notebook,)).fetchall()
        return [
            PageSpot(
                notebook=row[0],
                page_id=row[1],
                page_hash=row[2],
                page_index=row[3],
                active=bool(row[4]),
            )
            for row in rows
        ]

    def notebooks(self) -> list[str]:
        with connect(self.db_path) as conn:
            rows = conn.execute("SELECT name FROM notebook ORDER BY name").fetchall()
        return [row[0] for row in rows]

    def unread(self, notebook: str | None = None) -> list[PageSpot]:
        """Active pages whose current content hash has no reading yet."""
        query = """
            SELECT p.notebook, p.page_id, p.page_hash, p.page_index
            FROM page p
            WHERE p.active = 1
              AND NOT EXISTS (
                  SELECT 1 FROM reading r
                  WHERE r.page_id = p.page_id AND r.page_hash = p.page_hash
              )
        """
        params: tuple[object, ...] = ()
        if notebook is not None:
            query += " AND p.notebook = ?"
            params = (notebook,)
        query += " ORDER BY p.notebook ASC, p.page_index ASC, p.page_id ASC"
        with connect(self.db_path) as conn:
            rows = conn.execute(query, params).fetchall()
        return [
            PageSpot(
                notebook=row[0],
                page_id=row[1],
                page_hash=row[2],
                page_index=row[3],
            )
            for row in rows
        ]

    def orphan_page_ids(self) -> list[str]:
        """Pages that have a reading but are in no notebook the record knows."""
        with connect(self.db_path) as conn:
            rows = conn.execute(
                """
                SELECT DISTINCT r.page_id FROM reading r
                WHERE NOT EXISTS (SELECT 1 FROM page p WHERE p.page_id = r.page_id)
                ORDER BY r.page_id
                """
            ).fetchall()
        return [row[0] for row in rows]

    # -- the files --------------------------------------------------------

    def export(self, root: Path) -> list[Path]:
        """Write the record as Markdown: one folder per notebook, one file per page."""
        root = Path(root)
        root.mkdir(parents=True, exist_ok=True)
        written: list[Path] = []
        for notebook in self.notebooks():
            folder = root / _folder_name(notebook)
            folder.mkdir(parents=True, exist_ok=True)
            active = self.pages(notebook)
            gone = [spot for spot in self.pages(notebook, include_gone=True) if not spot.active]
            names: set[str] = {"_notebook.md"}
            order_path = folder / "_notebook.md"
            order_path.write_text(_render_notebook(notebook, active, gone))
            written.append(order_path)
            for spot in [*active, *gone]:
                page_path = folder / f"{spot.page_id}.md"
                page_path.write_text(_render_page(spot, self.readings(spot.page_id)))
                names.add(page_path.name)
                written.append(page_path)
            for stale in folder.glob("*.md"):
                if stale.name not in names:
                    stale.unlink()
        orphans = self.orphan_page_ids()
        if orphans:
            folder = root / "_unfiled"
            folder.mkdir(parents=True, exist_ok=True)
            names = set()
            for page_id in orphans:
                readings = self.readings(page_id)
                spot = PageSpot(
                    notebook="_unfiled",
                    page_id=page_id,
                    page_hash=readings[-1].page_hash,
                    page_index=0,
                    active=False,
                )
                path = folder / f"{page_id}.md"
                path.write_text(
                    _render_page(spot, readings, state_override="unfiled")
                )
                names.add(path.name)
                written.append(path)
            for stale in folder.glob("*.md"):
                if stale.name not in names:
                    stale.unlink()
        return written


EARLIER_HEADING = "## Earlier ink"
_EARLIER_LINE = re.compile(r"^### (\S+) \u2014 (.+), (\S+)$")


def _frontmatter(text: str) -> dict[str, str]:
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        return {}
    values: dict[str, str] = {}
    for line in lines[1:]:
        if line.strip() == "---":
            break
        name, _, value = line.partition(":")
        if name.strip():
            values[name.strip()] = value.strip()
    return values


def _parse_page_file(path: Path) -> dict:
    """Read one exported page file back: its frontmatter and its readings."""
    text = path.read_text()
    front = _frontmatter(text)
    body = text
    if text.startswith("---\n"):
        parts = text.split("\n---\n", 1)
        body = parts[1] if len(parts) == 2 else ""
    head, _, earlier = body.partition(EARLIER_HEADING)
    readings: list[tuple[str, str, str, str]] = []
    if front.get("model") and front.get("read_at"):
        readings.append(
            (
                front.get("hash", ""),
                front.get("model", ""),
                front.get("read_at", ""),
                head.strip("\n").rstrip(),
            )
        )
    if earlier:
        chunks = re.split(r"(?m)^(?=### )", earlier)
        for chunk in chunks:
            first, _, rest = chunk.partition("\n")
            match = _EARLIER_LINE.match(first)
            if match is None:
                continue
            hash_, model, read_at = match.groups()
            readings.append((hash_, model, read_at, rest.strip("\n").rstrip()))
    return {"front": front, "readings": readings}


def load_record(root: Path, db_path: Path) -> Record:
    """Rebuild the index from the Markdown tree alone: the files are the record."""
    root = Path(root)
    record = Record(db_path)
    record.init_schema()
    stamp = _now_iso()
    for folder in sorted(path for path in root.iterdir() if path.is_dir()):
        order_file = folder / "_notebook.md"
        if not order_file.exists():
            continue
        order_text = order_file.read_text()
        notebook = _frontmatter(order_text).get("notebook") or folder.name
        active_ids = re.findall(r"^\d+\. \[([^\]]+)\]", order_text, flags=re.M)
        gone_ids = re.findall(r"^- \[([^\]]+)\]", order_text, flags=re.M)
        ordered: list[tuple[str, str]] = []
        for page_id in active_ids:
            parsed = _parse_page_file(folder / f"{page_id}.md")
            hash_ = parsed["front"].get("hash", "")
            ordered.append((page_id, hash_))
            for page_hash, model, read_at, text in parsed["readings"]:
                record.append(
                    Reading(
                        page_id=page_id,
                        page_hash=page_hash,
                        model=model,
                        read_at=read_at,
                        text=text,
                    )
                )
        record.observe(notebook, ordered, now=stamp)
        for page_id in gone_ids:
            parsed = _parse_page_file(folder / f"{page_id}.md")
            hash_ = parsed["front"].get("hash", "")
            for page_hash, model, read_at, text in parsed["readings"]:
                record.append(
                    Reading(
                        page_id=page_id,
                        page_hash=page_hash,
                        model=model,
                        read_at=read_at,
                        text=text,
                    )
                )
            with connect(record.db_path) as conn:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO page (notebook, page_id, page_hash, page_index,
                                                 active, first_seen, last_seen, gone_at)
                    VALUES (?, ?, ?, ?, 0, ?, ?, ?)
                    """,
                    (
                        notebook,
                        page_id,
                        hash_,
                        len(ordered) + len(gone_ids),
                        stamp,
                        stamp,
                        stamp,
                    ),
                )
    unfiled = root / "_unfiled"
    if unfiled.is_dir():
        for page_file in sorted(unfiled.glob("*.md")):
            parsed = _parse_page_file(page_file)
            page_id = parsed["front"].get("page") or page_file.stem
            for page_hash, model, read_at, text in parsed["readings"]:
                record.append(
                    Reading(
                        page_id=page_id,
                        page_hash=page_hash,
                        model=model,
                        read_at=read_at,
                        text=text,
                    )
                )
    return record


def _render_notebook(notebook: str, active: list[PageSpot], gone: list[PageSpot]) -> str:
    lines = [
        "---",
        f"notebook: {notebook}",
        f"pages: {len(active)}",
        "---",
        "",
    ]
    for number, spot in enumerate(active, start=1):
        lines.append(f"{number}. [{spot.page_id}]({spot.page_id}.md)")
    if gone:
        lines += ["", "## Gone", ""]
        for spot in gone:
            lines.append(f"- [{spot.page_id}]({spot.page_id}.md)")
    return "\n".join(lines) + "\n"


def _render_page(
    spot: PageSpot, readings: list[Reading], *, state_override: str | None = None
) -> str:
    current = next(
        (
            reading
            for reading in reversed(readings)
            if reading.page_hash == spot.page_hash
        ),
        None,
    )
    if state_override is not None:
        state = state_override
    elif not spot.active:
        state = "gone"
    elif current is not None:
        state = "read"
    else:
        state = "unread"
    lines = [
        "---",
        f"page: {spot.page_id}",
        f"notebook: {spot.notebook}",
        f"hash: {spot.page_hash}",
        f"state: {state}",
    ]
    if current is not None:
        lines.append(f"model: {current.model}")
        lines.append(f"read_at: {current.read_at}")
    lines.append("---")
    if current is not None:
        lines += ["", current.text.rstrip("\n")]
    earlier = [reading for reading in readings if reading != current]
    if earlier:
        lines += ["", "## Earlier ink"]
        for reading in sorted(
            earlier, key=lambda r: (r.read_at, r.model), reverse=True
        ):
            lines += [
                "",
                f"### {reading.page_hash} — {reading.model}, {reading.read_at}",
                "",
                reading.text.rstrip("\n"),
            ]
    return "\n".join(lines) + "\n"
