from pathlib import Path

import pytest

from app.engine.compress import LEVELS, compress, estimate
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


# --- target size and estimate ---------------------------------------------------------------

MB = 1024 * 1024


def test_target_fits_and_uses_best_level_that_fits(scan: Path, tmp_path: Path) -> None:
    high = _run(scan, "high", tmp_path).stat().st_size
    target = high * 0.6  # below level 1, so it must step down
    out = tmp_path / "t"
    out.mkdir()
    [res] = compress([scan], CompressOptions(mode="target", target_mb=target / MB, level=1), out)
    size = res.stat().st_size
    assert size <= target
    assert size > target * 0.15  # not needlessly crushed


def test_target_unreachable_returns_smallest(scan: Path, tmp_path: Path) -> None:
    out = tmp_path / "t"
    out.mkdir()
    [res] = compress([scan], CompressOptions(mode="target", target_mb=0.02, level=4), out)
    assert res.stat().st_size < scan.stat().st_size  # did its best, still valid output
    assert sorted(p.name for p in out.iterdir()) == ["result.pdf"]


def test_target_above_original_keeps_quality(tmp_path: Path) -> None:
    src = text_pdf(tmp_path / "doc.pdf")
    out = tmp_path / "t"
    out.mkdir()
    [res] = compress([src], CompressOptions(mode="target", target_mb=50), out)
    assert render_hashes(res) == render_hashes(src)  # only the lossless pass ran


def test_target_option_validation() -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="target size"):
        CompressOptions(mode="target")
    with pytest.raises(ValidationError):
        CompressOptions(mode="target", target_mb=1, level=9)


def test_estimate_predicts_real_sizes(scan: Path, tmp_path: Path) -> None:
    est = estimate([scan], CompressOptions(), tmp_path)
    assert est["original"] == scan.stat().st_size and est["pages"] == 2
    sizes = [lv["bytes"] for lv in est["levels"]]
    assert [lv["dpi"] for lv in est["levels"]] == [LEVELS[i].dpi for i in sorted(LEVELS)]
    # Not always monotonic: Ghostscript may pick Flate over JPEG at some levels (noise images
    # trigger it). Callers pick the best level that fits, which doesn't need monotonic sizes.
    assert min(sizes) < sizes[0] < est["original"]
    real_high = _run(scan, "high", tmp_path).stat().st_size
    assert abs(sizes[0] - real_high) / real_high < 0.15  # whole file sampled: close to real
    assert not (tmp_path / ".estimate").exists()


def test_estimate_on_sampled_long_document(tmp_path: Path) -> None:
    src = scan_pdf(tmp_path / "long.pdf", pages=5, dpi=300)
    est = estimate([src], CompressOptions(), tmp_path)
    assert est["sampled_pages"] == 2 and est["pages"] == 5
    real = _run(src, "small", tmp_path).stat().st_size
    predicted = est["levels"][est["presets"]["small"] - 1]["bytes"]
    assert abs(predicted - real) / real < 0.25
