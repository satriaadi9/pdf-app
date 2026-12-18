from pathlib import Path

import magic
import pikepdf
import pytest
import pyvips

from app.engine.convert import convert_images, images_to_pdf, pdf_to_images
from app.engine.errors import EngineError
from app.engine.options import ConvertImagesOptions, ImagesToPdfOptions, PdfToImagesOptions
from tests.samples import encrypted_pdf, heic_photo, jpeg_with_gps, photo, text_pdf


@pytest.fixture
def out(tmp_path: Path) -> Path:
    d = tmp_path / "out"
    d.mkdir()
    return d


def _boxes(pdf_path: Path) -> list[tuple[float, float]]:
    with pikepdf.open(pdf_path) as pdf:
        return [(round(float(p.mediabox[2])), round(float(p.mediabox[3]))) for p in pdf.pages]


# --- images → PDF ---------------------------------------------------------------------------


def test_jpeg_is_embedded_byte_for_byte(tmp_path: Path, out: Path) -> None:
    src = photo(tmp_path / "p.jpg")
    [pdf_path] = images_to_pdf([src], ImagesToPdfOptions(page_size="fit"), out)
    with pikepdf.open(pdf_path) as pdf:
        [image] = pdf.pages[0].get_images().values()
        assert image.read_raw_bytes() == src.read_bytes()
    assert not (out / ".work").exists()


def test_a4_portrait_landscape_and_auto(tmp_path: Path, out: Path) -> None:
    wide = photo(tmp_path / "wide.jpg", 1200, 600)
    [p] = images_to_pdf([wide], ImagesToPdfOptions(page_size="a4", orientation="portrait"), out)
    assert _boxes(p) == [(595, 842)]
    [p] = images_to_pdf([wide], ImagesToPdfOptions(page_size="a4", orientation="auto"), out)
    assert _boxes(p) == [(842, 595)]
    [p] = images_to_pdf(
        [wide], ImagesToPdfOptions(page_size="letter", orientation="landscape"), out
    )
    assert _boxes(p) == [(792, 612)]


def test_fit_pages_follow_image_order_and_size(tmp_path: Path, out: Path) -> None:
    a = photo(tmp_path / "a.jpg", 300, 200)
    b = photo(tmp_path / "b.png", 200, 400, fmt="png")
    [p] = images_to_pdf([b, a], ImagesToPdfOptions(page_size="fit"), out)
    sizes = _boxes(p)
    assert len(sizes) == 2 and sizes[0][1] > sizes[0][0] and sizes[1][0] > sizes[1][1]


@pytest.mark.parametrize(
    ("name", "fmt", "alpha"),
    [("alpha.png", "png", True), ("p.webp", "webp", False), ("p.avif", "avif", False)],
)
def test_non_native_images_converted(
    tmp_path: Path, out: Path, name: str, fmt: str, alpha: bool
) -> None:
    src = photo(tmp_path / name, fmt=fmt, alpha=alpha)
    [p] = images_to_pdf([src], ImagesToPdfOptions(), out)
    assert _boxes(p) == [(842, 595)]  # 800x600 on A4, auto orientation


def test_heic_to_pdf_and_to_jpeg(tmp_path: Path, out: Path) -> None:
    src = heic_photo(tmp_path / "IMG_0001.heic")
    assert magic.from_file(str(src), mime=True) in {"image/heic", "image/heif"}
    [p] = images_to_pdf([src], ImagesToPdfOptions(page_size="fit"), out)
    assert _boxes(p) == [(480, 360)]  # img2pdf assumes 96 dpi when the file has none
    [jpg] = convert_images([src], ConvertImagesOptions(format="jpeg"), out)
    img = pyvips.Image.new_from_file(str(jpg))
    assert (img.width, img.height, img.get("vips-loader")) == (640, 480, "jpegload")


def test_damaged_image_rejected(tmp_path: Path, out: Path) -> None:
    bad = tmp_path / "bad.jpg"
    bad.write_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 50)
    with pytest.raises(EngineError, match="damaged"):
        images_to_pdf([bad], ImagesToPdfOptions(), out)


# --- PDF → images ---------------------------------------------------------------------------


def test_pdf_to_png_all_pages_at_dpi(tmp_path: Path, out: Path) -> None:
    src = text_pdf(tmp_path / "doc.pdf", pages=3)  # A6: 105 x 148 mm
    files = pdf_to_images([src], PdfToImagesOptions(format="png", dpi=150), out)
    assert [f.name for f in files] == ["page-1.png", "page-2.png", "page-3.png"]
    img = pyvips.Image.new_from_file(str(files[0]))
    assert abs(img.width - round(105 / 25.4 * 150)) <= 1
    assert round(img.xres * 25.4) == 150  # dpi stored in the file


@pytest.mark.parametrize(("fmt", "suffix"), [("jpeg", ".jpg"), ("webp", ".webp")])
def test_pdf_to_images_range_and_format(tmp_path: Path, out: Path, fmt: str, suffix: str) -> None:
    src = text_pdf(tmp_path / "doc.pdf", pages=12)
    files = pdf_to_images([src], PdfToImagesOptions(format=fmt, dpi=72, pages="2-3, 12, 3"), out)
    assert [f.name for f in files] == [f"page-02{suffix}", f"page-03{suffix}", f"page-12{suffix}"]


def test_pdf_to_images_errors(tmp_path: Path, out: Path) -> None:
    with pytest.raises(EngineError, match="password"):
        pdf_to_images([encrypted_pdf(tmp_path / "l.pdf")], PdfToImagesOptions(), out)
    with pytest.raises(EngineError, match="Page 9"):
        pdf_to_images([text_pdf(tmp_path / "d.pdf", 2)], PdfToImagesOptions(pages="9"), out)


# --- convert images -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("fmt", "mime_loader"),
    [("webp", "webpload"), ("avif", "heifload"), ("png", "pngload"), ("jpeg", "jpegload")],
)
def test_convert_formats(tmp_path: Path, out: Path, fmt: str, mime_loader: str) -> None:
    src = photo(tmp_path / "p.jpg")
    [dest] = convert_images([src], ConvertImagesOptions(format=fmt), out)
    img = pyvips.Image.new_from_file(str(dest))
    assert img.get("vips-loader").startswith(mime_loader.removesuffix("load"))
    assert (img.width, img.height) == (800, 600)


def test_convert_resizes_long_edge_only_down(tmp_path: Path, out: Path) -> None:
    big = photo(tmp_path / "000_big.png", 2000, 1000, fmt="png")
    small = photo(tmp_path / "001_small.jpg", 300, 200)
    a, b = convert_images([big, small], ConvertImagesOptions(max_size=1000), out)
    assert [a.name, b.name] == ["000_big.jpg", "001_small.jpg"]  # stem kept, format changed
    assert pyvips.Image.new_from_file(str(a)).width == 1000
    assert pyvips.Image.new_from_file(str(b)).width == 300  # never upscaled


def test_convert_strips_gps_unless_asked(tmp_path: Path, out: Path) -> None:
    src = jpeg_with_gps(tmp_path / "gps.jpg")
    assert "exif-data" in pyvips.Image.new_from_file(str(src)).get_fields()
    [stripped] = convert_images([src], ConvertImagesOptions(), out)
    assert "exif-data" not in pyvips.Image.new_from_file(str(stripped)).get_fields()
    keep_dir = out / "keep"
    keep_dir.mkdir()
    [kept] = convert_images([src], ConvertImagesOptions(keep_metadata=True), keep_dir)
    assert "exif-data" in pyvips.Image.new_from_file(str(kept)).get_fields()


def test_alpha_png_to_jpeg_flattens(tmp_path: Path, out: Path) -> None:
    src = photo(tmp_path / "a.png", fmt="png", alpha=True)
    [dest] = convert_images([src], ConvertImagesOptions(format="jpeg"), out)
    assert pyvips.Image.new_from_file(str(dest)).bands == 3
