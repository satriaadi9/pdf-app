from pathlib import Path

import pytest

from app.engine.errors import EngineError
from app.engine.ocr import ocr
from app.engine.options import OcrOptions
from tests.samples import encrypted_pdf, page_texts, render_hashes, text_pdf, text_scan_pdf

LINES = ("Ujian Tengah Semester", "Mata kuliah: Statistika", "Universitas Ciputra Surabaya")


@pytest.fixture
def out(tmp_path: Path) -> Path:
    d = tmp_path / "out"
    d.mkdir()
    return d


def test_scan_becomes_searchable_and_looks_the_same(tmp_path: Path, out: Path) -> None:
    src = text_scan_pdf(tmp_path / "scan.pdf", LINES)
    assert page_texts(src) == [""]
    [dest] = ocr([src], OcrOptions(), out)
    text = " ".join(page_texts(dest)[0].split())
    for word in ("Ujian", "Tengah", "Semester", "Statistika", "Ciputra", "Surabaya"):
        assert word in text
    assert render_hashes(dest, 0.5) == render_hashes(src, 0.5)  # invisible text layer only


def test_pages_with_text_are_skipped(tmp_path: Path, out: Path) -> None:
    src = text_pdf(tmp_path / "doc.pdf", 2)
    [dest] = ocr([src], OcrOptions(mode="skip", language="eng"), out)
    assert page_texts(dest) == ["P1", "P2"]


def test_page_limit_and_locked_pdf(tmp_path: Path, out: Path) -> None:
    with pytest.raises(EngineError, match="has 3 pages; OCR handles at most 2 per file"):
        ocr([text_pdf(tmp_path / "d.pdf", 3)], OcrOptions(max_pages=2), out)
    with pytest.raises(EngineError, match="password"):
        ocr([encrypted_pdf(tmp_path / "e.pdf")], OcrOptions(), out)


def test_redo_and_deskew_conflict() -> None:
    with pytest.raises(ValueError, match="Straightening"):
        OcrOptions(mode="redo", deskew=True)
