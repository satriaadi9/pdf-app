from pathlib import Path

import pytest
from pydantic import ValidationError

from app.engine.errors import EngineError
from app.engine.options import MergeOptions, OrganizeOptions, PageSpec, SplitOptions
from app.engine.organize import merge, organize, parse_ranges, split
from tests.samples import page_texts, render_hashes, rotations, text_pdf


@pytest.fixture
def out(tmp_path: Path) -> Path:
    d = tmp_path / "out"
    d.mkdir()
    return d


def test_merge_keeps_order(tmp_path: Path, out: Path) -> None:
    a = text_pdf(tmp_path / "a.pdf", 2, "A")
    b = text_pdf(tmp_path / "b.pdf", 3, "B")
    [result] = merge([b, a], MergeOptions(), out)
    assert page_texts(result) == ["B1", "B2", "B3", "A1", "A2"]


def test_merge_pages_render_identically(tmp_path: Path, out: Path) -> None:
    a = text_pdf(tmp_path / "a.pdf", 2, "A")
    b = text_pdf(tmp_path / "b.pdf", 1, "B")
    [result] = merge([a, b], MergeOptions(), out)
    assert render_hashes(result) == render_hashes(a) + render_hashes(b)


def test_merge_needs_two(tmp_path: Path, out: Path) -> None:
    with pytest.raises(EngineError, match="two"):
        merge([text_pdf(tmp_path / "a.pdf")], MergeOptions(), out)


def test_organize_reorders_rotates_and_deletes(tmp_path: Path, out: Path) -> None:
    src = text_pdf(tmp_path / "doc.pdf", 4)
    opts = OrganizeOptions(pages=[PageSpec(page=3), PageSpec(page=0, rotate=90), PageSpec(page=2)])
    [result] = organize([src], opts, out)
    assert page_texts(result) == ["P4", "P1", "P3"]
    assert rotations(result) == [0, 90, 0]


def test_organize_rejects_missing_page(tmp_path: Path, out: Path) -> None:
    src = text_pdf(tmp_path / "doc.pdf", 2)
    with pytest.raises(EngineError, match="Page 5"):
        organize([src], OrganizeOptions(pages=[PageSpec(page=4)]), out)


def test_organize_options_reject_duplicates_and_bad_rotation() -> None:
    with pytest.raises(ValidationError, match="once"):
        OrganizeOptions(pages=[PageSpec(page=0), PageSpec(page=0)])
    with pytest.raises(ValidationError):
        PageSpec(page=0, rotate=45)
    with pytest.raises(ValidationError):
        OrganizeOptions(pages=[])


def test_split_every_n(tmp_path: Path, out: Path) -> None:
    src = text_pdf(tmp_path / "doc.pdf", 5)
    parts = split([src], SplitOptions(mode="every", every=2), out)
    assert [p.name for p in parts] == ["pages-1-2.pdf", "pages-3-4.pdf", "pages-5.pdf"]
    assert [page_texts(p) for p in parts] == [["P1", "P2"], ["P3", "P4"], ["P5"]]


def test_split_ranges(tmp_path: Path, out: Path) -> None:
    src = text_pdf(tmp_path / "doc.pdf", 12)
    parts = split([src], SplitOptions(mode="ranges", ranges="1-3, 12, 5-5"), out)
    assert [p.name for p in parts] == ["pages-01-03.pdf", "pages-12.pdf", "pages-05.pdf"]
    assert page_texts(parts[1]) == ["P12"]


@pytest.mark.parametrize(
    ("spec", "message"),
    [
        ("1-3, x", '"x" is not a page'),
        ("4-2", "not a valid range"),
        ("0", "not a valid range"),
        ("1-11", "Page 11 doesn't exist"),
        (" , ", "Enter the page ranges"),
    ],
)
def test_parse_ranges_errors(spec: str, message: str) -> None:
    with pytest.raises(EngineError, match=message):
        parse_ranges(spec, 10)


def test_parse_ranges_ok() -> None:
    assert parse_ranges("1-3,5, 8 - 10", 10) == [(1, 3), (5, 5), (8, 10)]


def test_merge_page_level_across_files(tmp_path: Path, out: Path) -> None:
    from app.engine.options import MergePageSpec as P

    a = text_pdf(tmp_path / "a.pdf", 2, "A")
    b = text_pdf(tmp_path / "b.pdf", 2, "B")
    opts = MergeOptions(pages=[P(file=1, page=1), P(file=0, page=0, rotate=180), P(file=1, page=0)])
    [result] = merge([a, b], opts, out)
    assert page_texts(result) == ["B2", "A1", "B1"]
    assert rotations(result) == [0, 180, 0]


def test_merge_page_spec_errors(tmp_path: Path, out: Path) -> None:
    from app.engine.options import MergePageSpec as P

    a = text_pdf(tmp_path / "a.pdf", 1, "A")
    b = text_pdf(tmp_path / "b.pdf", 1, "B")
    with pytest.raises(EngineError, match="File 2 has no page 3"):
        merge([a, b], MergeOptions(pages=[P(file=1, page=2)]), out)
    with pytest.raises(EngineError, match="wasn't uploaded"):
        merge([a, b], MergeOptions(pages=[P(file=5, page=0)]), out)
    with pytest.raises(ValidationError, match="once"):
        MergeOptions(pages=[P(file=0, page=0), P(file=0, page=0)])
