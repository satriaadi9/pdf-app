from pathlib import Path

import pytest

from app.engine.compress import compress
from app.engine.errors import EngineError
from app.engine.options import CompressOptions
from tests.samples import encrypted_pdf, render_hashes, scan_pdf, text_pdf


def _run(src: Path, mode: str, tmp_path: Path) -> Path:
    out = tmp_path / f"out-{mode}"
    out.mkdir()
    [result] = compress([src], CompressOptions(mode=mode), out)
    assert result == out / "result.pdf"
    assert sorted(p.name for p in out.iterdir()) == ["result.pdf"]  # work dir cleaned up
    return result


@pytest.fixture(scope="module")
def scan(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return scan_pdf(tmp_path_factory.mktemp("scan") / "scan.pdf")


def test_lossless_is_pixel_identical_and_smaller(tmp_path: Path) -> None:
    src = text_pdf(tmp_path / "doc.pdf", pages=4)
    result = _run(src, "lossless", tmp_path)
    assert result.stat().st_size < src.stat().st_size
    assert render_hashes(result) == render_hashes(src)


@pytest.mark.parametrize("mode", ["lossless", "high", "small"])
def test_never_bigger_than_input(scan: Path, tmp_path: Path, mode: str) -> None:
    assert _run(scan, mode, tmp_path).stat().st_size <= scan.stat().st_size


def test_high_shrinks_600dpi_scan_and_small_shrinks_more(scan: Path, tmp_path: Path) -> None:
    size = scan.stat().st_size
    high = _run(scan, "high", tmp_path).stat().st_size
    small = _run(scan, "small", tmp_path).stat().st_size
    assert high < size * 0.6, (size, high)
    assert small < high


def test_already_optimized_returns_original_bytes(tmp_path: Path) -> None:
    src = text_pdf(tmp_path / "doc.pdf")
    once = _run(src, "lossless", tmp_path)
    again_dir = tmp_path / "again"
    again_dir.mkdir()
    [twice] = compress([once], CompressOptions(mode="lossless"), again_dir)
    assert twice.read_bytes() == once.read_bytes()


def test_high_keeps_pages_and_text(tmp_path: Path) -> None:
    from tests.samples import page_texts

    src = text_pdf(tmp_path / "doc.pdf", pages=3)
    assert page_texts(_run(src, "high", tmp_path)) == ["P1", "P2", "P3"]


def test_password_protected_rejected(tmp_path: Path) -> None:
    with pytest.raises(EngineError, match="password"):
        compress([encrypted_pdf(tmp_path / "locked.pdf")], CompressOptions(), tmp_path)


def test_garbage_rejected(tmp_path: Path) -> None:
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"%PDF-1.7\nnot really a pdf")
    with pytest.raises(EngineError, match="damaged"):
        compress([bad], CompressOptions(), tmp_path)
