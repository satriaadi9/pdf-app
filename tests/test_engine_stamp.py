from pathlib import Path

import pytest

from app.engine.options import PageNumbersOptions, WatermarkOptions
from app.engine.stamp import page_numbers, watermark
from tests.samples import ink_box, page_texts, render_hashes, rotated_blank_pdf, text_pdf


@pytest.fixture
def out(tmp_path: Path) -> Path:
    d = tmp_path / "out"
    d.mkdir()
    return d


def test_watermark_selected_pages_only(tmp_path: Path, out: Path) -> None:
    src = text_pdf(tmp_path / "src.pdf", 3)
    [dest] = watermark([src], WatermarkOptions(text="DRAFT", pages="2"), out)
    before, after = render_hashes(src), render_hashes(dest)
    assert after[0] == before[0] and after[2] == before[2]
    assert after[1] != before[1]
    assert "DRAFT" in page_texts(dest)[1] and page_texts(dest)[0] == "P1"


def test_long_watermark_is_shrunk_to_fit(tmp_path: Path, out: Path) -> None:
    src = text_pdf(tmp_path / "src.pdf", 1)
    text = "UNIVERSITAS CIPUTRA - FOR INTERNAL REVIEW ONLY"
    opts = WatermarkOptions(text=text, size=200, opacity=100, angle=0, color="gray")
    [dest] = watermark([src], opts, out)
    left, _, right, _ = ink_box(dest)
    assert left > 0.0 and right < 1.0  # inside the page, not clipped


@pytest.mark.parametrize(
    ("fmt", "start", "skip_first", "expected"),
    [
        ("n", 1, False, ["1", "2", "3"]),
        ("n_of_total", 1, False, ["1 / 3", "2 / 3", "3 / 3"]),
        ("halaman_n_dari_total", 1, True, [None, "Halaman 1 dari 2", "Halaman 2 dari 2"]),
        ("page_n_of_total", 5, False, ["Page 5 of 7", "Page 6 of 7", "Page 7 of 7"]),
    ],
)
def test_page_number_formats(tmp_path: Path, out: Path, fmt, start, skip_first, expected) -> None:
    src = text_pdf(tmp_path / "src.pdf", 3)
    opts = PageNumbersOptions(format=fmt, start=start, skip_first=skip_first)
    [dest] = page_numbers([src], opts, out)
    for i, (text, label) in enumerate(zip(page_texts(dest), expected, strict=True)):
        if label is None:
            assert text == f"P{i + 1}"
        else:
            assert text.endswith(label)


@pytest.mark.parametrize("rotate", [0, 90, 180, 270])
def test_page_number_is_upright_at_visual_bottom(tmp_path: Path, out: Path, rotate: int) -> None:
    src = rotated_blank_pdf(tmp_path / "r.pdf", rotate)
    opts = PageNumbersOptions(position="bottom-center", format="page_n_of_total", size=14)
    [dest] = page_numbers([src], opts, out)
    left, top, right, bottom = ink_box(dest, scale=1)
    assert abs((left + right) / 2 - 0.5) < 0.03  # centred as the reader sees the page
    assert top > 0.8  # at the bottom as the reader sees it
    assert right - left > bottom - top  # a horizontal line of text, not sideways


def test_skip_first_on_one_page_pdf_is_unchanged(tmp_path: Path, out: Path) -> None:
    src = text_pdf(tmp_path / "src.pdf", 1)
    [dest] = page_numbers([src], PageNumbersOptions(skip_first=True), out)
    assert render_hashes(dest) == render_hashes(src)
