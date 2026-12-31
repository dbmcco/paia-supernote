from __future__ import annotations

import json
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from paia_supernote import truth_review

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 16


def _corpus(tmp_path):
    (tmp_path / "truth-drafts").mkdir()
    (tmp_path / "truth").mkdir()
    for name, notebook in (("A-p00", "A"), ("B-p00", "B")):
        (tmp_path / (name + ".png")).write_bytes(PNG)
        (tmp_path / "truth-drafts" / (name + ".txt")).write_text("draft " + name, encoding="utf-8")
        (tmp_path / "truth" / (name + ".txt")).write_text(truth_review.PLACEHOLDER, encoding="utf-8")
    (tmp_path / "sources.tsv").write_text(
        "name\tnotebook\tpage\tpage_id\tpage_hash\tchars\n"
        "A-p00\tA\t0\tPA\th1\t10\n"
        "B-p00\tB\t1\tPB\th2\t10\n",
        encoding="utf-8",
    )
    return tmp_path


def test_list_pages_reports_the_draft_and_uncorrected_truth(tmp_path):
    pages = truth_review.list_pages(_corpus(tmp_path))
    assert [p["name"] for p in pages] == ["A-p00", "B-p00"]
    assert pages[0]["draft"] == "draft A-p00"
    assert pages[0]["corrected"] is False
    assert pages[0]["notebook"] == "A"
    assert pages[1]["page"] == 1


def test_save_truth_writes_the_file_and_reports_corrected(tmp_path):
    corpus = _corpus(tmp_path)
    result = truth_review.save_truth(corpus, "A-p00", "what I actually wrote\nsecond line")
    assert result == {"ok": True, "name": "A-p00", "corrected": True, "chars": 33}
    assert (corpus / "truth" / "A-p00.txt").read_text(encoding="utf-8") == "what I actually wrote\nsecond line"
    pages = {p["name"]: p for p in truth_review.list_pages(corpus)}
    assert pages["A-p00"]["corrected"] is True
    assert pages["B-p00"]["corrected"] is False


def test_save_truth_keeps_a_blank_or_placeholder_uncorrected(tmp_path):
    corpus = _corpus(tmp_path)
    assert truth_review.save_truth(corpus, "A-p00", truth_review.PLACEHOLDER)["corrected"] is False
    assert truth_review.save_truth(corpus, "A-p00", "  \n ")["corrected"] is False


def test_save_truth_rejects_an_unknown_page(tmp_path):
    with pytest.raises(KeyError):
        truth_review.save_truth(_corpus(tmp_path), "Nope-p00", "x")


def test_is_corrected_needs_real_text():
    assert truth_review.is_corrected("hello") is True
    assert truth_review.is_corrected(truth_review.PLACEHOLDER) is False
    assert truth_review.is_corrected("") is False
    assert truth_review.is_corrected(None) is False


def _get(url):
    with urlopen(url, timeout=5) as response:
        return response.status, response.headers.get("Content-Type", ""), response.read()


def _post_json(url, payload):
    request = Request(url, data=json.dumps(payload).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST")
    with urlopen(request, timeout=5) as response:
        return response.status, json.loads(response.read())


def test_server_serves_the_page_list_image_and_save(tmp_path):
    corpus = _corpus(tmp_path)
    server = truth_review.make_server(corpus, "127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        status, ctype, body = _get(base + "/")
        assert status == 200 and "text/html" in ctype and b"Supernote OCR truth" in body

        status, ctype, body = _get(base + "/api/pages")
        assert status == 200 and "application/json" in ctype
        assert len(json.loads(body)["pages"]) == 2

        status, ctype, body = _get(base + "/img/A-p00.png")
        assert status == 200 and ctype == "image/png" and body == PNG

        status, result = _post_json(base + "/api/save", {"name": "A-p00", "text": "fixed text"})
        assert status == 200 and result["ok"] is True and result["corrected"] is True
        assert (corpus / "truth" / "A-p00.txt").read_text(encoding="utf-8") == "fixed text"
    finally:
        server.shutdown()
        server.server_close()


def test_server_rejects_unknown_pages_and_bad_paths(tmp_path):
    corpus = _corpus(tmp_path)
    server = truth_review.make_server(corpus, "127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        with pytest.raises(HTTPError) as img_err:
            _get(base + "/img/..%2Fsources.tsv")
        assert img_err.value.code == 404
        with pytest.raises(HTTPError) as save_err:
            _post_json(base + "/api/save", {"name": "Nope", "text": "x"})
        assert save_err.value.code == 404
        with pytest.raises(HTTPError) as bad_body:
            _post_json(base + "/api/save", {"name": "A-p00", "text": 5})
        assert bad_body.value.code == 400
    finally:
        server.shutdown()
        server.server_close()
