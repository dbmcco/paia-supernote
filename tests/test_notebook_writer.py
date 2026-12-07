"""
ABOUTME: Tests for notebook_writer module — append_page_to_notebook accepts path or bytes.
"""

import os
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from PIL import Image

from paia_supernote import ratta_rle
from paia_supernote.notebook_writer import append_page_to_notebook
from paia_supernote.page_print import blank_bitmap

# A real (blank) RATTA_RLE page: print_page renders it into the background PNG.
FAKE_RLE = ratta_rle.encode(Image.new("L", (1404, 1872), 255))


def _make_mock_notebook(tmp_path: Path) -> str:
    """Create a temp file that looks like a .note path for mocking purposes."""
    note_file = tmp_path / "fake.note"
    note_file.write_bytes(b"fake content")
    return str(note_file)


def _mock_load_notebook(path: str):
    """Return a fake Notebook object with one page."""
    mock_layer = MagicMock()
    mock_layer.get_name.return_value = "MAINLAYER"
    mock_bg = MagicMock()
    mock_bg.get_name.return_value = "BGLAYER"

    mock_page = MagicMock()
    mock_page.metadata = {"PAGEID": "OLDID", "RECOGNSTATUS": "0"}
    mock_page.is_layer_supported.return_value = True
    mock_page.get_layer.return_value = mock_layer
    mock_page.get_layers.return_value = [mock_layer, mock_bg]
    mock_page.layers = [mock_layer, mock_bg]
    mock_page.get_totalpath.return_value = None
    mock_page.RECOGNSTATUS_NONE = 0

    mock_notebook = MagicMock()
    mock_notebook.get_total_pages.return_value = 1
    mock_notebook.get_width.return_value = 1404
    mock_notebook.get_height.return_value = 1872
    mock_notebook.get_page.return_value = mock_page
    mock_notebook.pages = [mock_page]
    return mock_notebook


class TestAppendPageToNotebook:
    """Tests for append_page_to_notebook."""

    def test_raises_file_not_found_for_missing_path(self, tmp_path):
        """FileNotFoundError raised when path does not exist."""
        with pytest.raises(FileNotFoundError):
            append_page_to_notebook(str(tmp_path / "missing.note"), FAKE_RLE)

    def test_raises_file_not_found_for_missing_path_object(self, tmp_path):
        """FileNotFoundError raised when Path object does not exist."""
        with pytest.raises(FileNotFoundError):
            append_page_to_notebook(tmp_path / "missing.note", FAKE_RLE)

    def test_accepts_file_path_as_string(self, tmp_path):
        """Accepts a string file path and calls load_notebook with it."""
        note_path = _make_mock_notebook(tmp_path)
        mock_nb = _mock_load_notebook(note_path)

        with patch("paia_supernote.notebook_writer.load_notebook_preserving",
                   return_value=mock_nb) as mock_load, \
             patch("paia_supernote.notebook_writer.reconstruct_preserving",
                   return_value=b"reconstructed"):
            result = append_page_to_notebook(note_path, FAKE_RLE)

        mock_load.assert_called_once_with(note_path)
        assert result == b"reconstructed"

    def test_accepts_file_path_as_path_object(self, tmp_path):
        """Accepts a Path object and converts to string for load_notebook."""
        note_path = Path(_make_mock_notebook(tmp_path))
        mock_nb = _mock_load_notebook(str(note_path))

        with patch("paia_supernote.notebook_writer.load_notebook_preserving",
                   return_value=mock_nb), \
             patch("paia_supernote.notebook_writer.reconstruct_preserving",
                   return_value=b"reconstructed"):
            result = append_page_to_notebook(note_path, FAKE_RLE)

        assert result == b"reconstructed"

    def test_accepts_bytes_and_writes_temp_file(self, tmp_path):
        """When bytes passed, writes to temp file, loads, cleans up."""
        note_bytes = b"fake note bytes"
        mock_nb = _mock_load_notebook("/tmp/fake.note")

        captured_paths = []

        def capturing_load(path):
            captured_paths.append(path)
            assert os.path.exists(path), "Temp file must exist during load"
            return mock_nb

        with patch("paia_supernote.notebook_writer.load_notebook_preserving",
                   side_effect=capturing_load), \
             patch("paia_supernote.notebook_writer.reconstruct_preserving",
                   return_value=b"reconstructed"):
            result = append_page_to_notebook(note_bytes, FAKE_RLE)

        assert result == b"reconstructed"
        assert len(captured_paths) == 1
        # Temp file must be cleaned up after the call
        assert not os.path.exists(captured_paths[0])

    def test_bytes_temp_file_cleaned_up_on_error(self):
        """Temp file is removed even when load_notebook raises."""
        note_bytes = b"fake note bytes"
        captured_paths = []

        def failing_load(path):
            captured_paths.append(path)
            raise RuntimeError("load failed")

        with patch("paia_supernote.notebook_writer.load_notebook_preserving",
                   side_effect=failing_load):
            with pytest.raises(RuntimeError, match="load failed"):
                append_page_to_notebook(note_bytes, FAKE_RLE)

        assert len(captured_paths) == 1
        assert not os.path.exists(captured_paths[0])

    def test_new_page_gets_unique_id(self, tmp_path):
        """Appended page should have a different PAGEID from the template."""
        note_path = _make_mock_notebook(tmp_path)
        mock_nb = _mock_load_notebook(note_path)
        original_id = mock_nb.get_page(0).metadata["PAGEID"]

        with patch("paia_supernote.notebook_writer.load_notebook_preserving",
                   return_value=mock_nb), \
             patch("paia_supernote.notebook_writer.reconstruct_preserving",
                   return_value=b"ok"):
            append_page_to_notebook(note_path, FAKE_RLE)

        appended_page = mock_nb.pages[-1]
        assert appended_page.metadata["PAGEID"] != original_id

    def test_page_goes_into_the_background_and_the_main_layer_is_blank(self, tmp_path):
        """The page is printed into BGLAYER as a PNG; MAINLAYER gets a blank bitmap."""
        note_path = _make_mock_notebook(tmp_path)
        mock_nb = _mock_load_notebook(note_path)

        with patch("paia_supernote.notebook_writer.load_notebook_preserving",
                   return_value=mock_nb), \
             patch("paia_supernote.notebook_writer.reconstruct_preserving",
                   return_value=b"ok"):
            append_page_to_notebook(note_path, FAKE_RLE)

        appended_page = mock_nb.pages[-1]
        background, main = appended_page.layers[1], appended_page.layers[0]
        (png,) = background.set_content.call_args[0]
        assert png.startswith(b"\x89PNG\r\n\x1a\n"), "the page goes into the background"
        main.set_content.assert_called_once_with(blank_bitmap(1404, 1872))
        assert appended_page.metadata["PAGESTYLE"] == "user_pdf_paia_2"


class TestAppendKeepsWhatTheDeviceSees:
    """2026-12-07: an append rewrote Mgmt.note 13.8 MB -> 3.6 MB with every page
    hash identical, because the hash covers bitmaps only. The rewrite had zeroed
    every existing page's stroke paths, recognition data, links and id table."""

    def test_append_keeps_every_existing_pages_sections_byte_for_byte(self, tmp_path):
        from tests.notebook_probe import FIXTURE, page_sections

        before = page_sections(FIXTURE)
        assert before[0]["TOTALPATH"] and before[0]["EXTERNALLINKINFO"]
        assert before[1]["RECOGNTEXT"] and before[1]["IDTABLE"]

        rewritten = append_page_to_notebook(str(FIXTURE), FAKE_RLE)
        out = tmp_path / "appended.note"
        out.write_bytes(rewritten)

        after = page_sections(out)
        assert len(after) == 3
        assert after[:2] == before

    def test_the_appended_page_starts_with_no_sections_of_its_own(self, tmp_path):
        from tests.notebook_probe import FIXTURE, page_sections

        out = tmp_path / "appended.note"
        out.write_bytes(append_page_to_notebook(str(FIXTURE), FAKE_RLE))

        new_page = page_sections(out)[-1]
        for key in ("TOTALPATH", "RECOGNFILE", "RECOGNTEXT", "EXTERNALLINKINFO", "IDTABLE"):
            assert new_page[key] is None, key
        assert new_page["RECOGNSTATUS"] == "0"
        assert new_page["RECOGNFILESTATUS"] == "0"
