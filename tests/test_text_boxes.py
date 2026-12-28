from __future__ import annotations

from pathlib import Path

import pytest

from paia_supernote.text_boxes import TextBoxStore


def test_save_list_update_and_remove_roundtrip(tmp_path: Path) -> None:
    store = TextBoxStore(tmp_path / "state.db")

    saved = store.save(
        "Mgmt",
        {"page_id": "page-a", "x": 100, "y": 200, "w": 400, "h": 80, "text": "hello"},
    )
    assert saved.id
    assert [box.text for box in store.list("Mgmt")] == ["hello"]

    updated = store.save(
        "Mgmt",
        {"id": saved.id, "page_id": "page-a", "x": 100, "y": 200, "w": 400, "h": 80, "text": "changed"},
    )
    assert updated.id == saved.id
    assert [box.text for box in store.list("Mgmt")] == ["changed"]

    assert store.remove("Mgmt", saved.id) is True
    assert store.list("Mgmt") == []
    assert store.remove("Mgmt", saved.id) is False


def test_save_requires_a_page_id(tmp_path: Path) -> None:
    store = TextBoxStore(tmp_path / "state.db")
    with pytest.raises(ValueError):
        store.save("Mgmt", {"text": "nowhere"})


def test_save_clamps_numbers_and_keeps_boxes_per_notebook(tmp_path: Path) -> None:
    store = TextBoxStore(tmp_path / "state.db")

    box = store.save("Mgmt", {"page_id": "p", "x": -50, "w": 10, "font_size": 999})
    assert box.x == 0.0
    assert box.w == 24.0
    assert box.font_size == 160.0

    store.save("Quick", {"page_id": "p", "text": "other"})
    assert len(store.list("Mgmt")) == 1
    assert len(store.list("Quick")) == 1
