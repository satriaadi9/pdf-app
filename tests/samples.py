"""Generate small test documents on the fly (no binary fixtures in git)."""

import hashlib
from pathlib import Path

import img2pdf
import pikepdf
import pypdfium2 as pdfium
import pyvips
from reportlab.lib.pagesizes import A6
from reportlab.pdfgen import canvas


def text_pdf(path: Path, pages: int = 3, label: str = "P") -> Path:
    """Each page shows '<label><n>' so order can be checked via text extraction."""
    c = canvas.Canvas(str(path), pagesize=A6, pageCompression=0)  # uncompressed: repack wins
    for i in range(1, pages + 1):
        c.setFont("Helvetica", 40)
        c.drawString(40, 200, f"{label}{i}")
        c.rect(20, 20, 100, 60)
        c.showPage()
    c.save()
    return path


def scan_pdf(path: Path, pages: int = 2, dpi: int = 600) -> Path:
    """Noisy colour JPEG pages at high dpi, like a phone or copier scan."""
    w, h = int(3 * dpi), int(4 * dpi)
    images = []
    for i in range(pages):
        bands = [pyvips.Image.gaussnoise(w, h, mean=120 + 20 * i, sigma=25) for _ in range(3)]
        img = bands[0].bandjoin(bands[1:]).cast("uchar")
        images.append(img.jpegsave_buffer(Q=95))
    layout = img2pdf.get_fixed_dpi_layout_fun((dpi, dpi))
    path.write_bytes(img2pdf.convert(images, layout_fun=layout))
    return path


def encrypted_pdf(path: Path) -> Path:
    src = text_pdf(path.with_suffix(".plain.pdf"), pages=1)
    with pikepdf.open(src) as pdf:
        pdf.save(path, encryption=pikepdf.Encryption(user="secret", owner="owner"))
    return path


def page_texts(path: Path) -> list[str]:
    doc = pdfium.PdfDocument(path)
    try:
        return [doc[i].get_textpage().get_text_range().strip() for i in range(len(doc))]
    finally:
        doc.close()


def render_hashes(path: Path, scale: float = 1.0) -> list[str]:
    doc = pdfium.PdfDocument(path)
    try:
        return [
            hashlib.sha256(bytes(doc[i].render(scale=scale).buffer)).hexdigest()
            for i in range(len(doc))
        ]
    finally:
        doc.close()


def rotations(path: Path) -> list[int]:
    with pikepdf.open(path) as pdf:
        return [int(p.obj.get("/Rotate", 0)) for p in pdf.pages]


def photo(path: Path, w: int = 800, h: int = 600, fmt: str = "jpeg", alpha: bool = False) -> Path:
    """A smooth colour gradient (compresses like a photo), saved in `fmt`."""
    x = pyvips.Image.xyz(w, h)
    r = (x[0] * 255 / w).cast("uchar")
    g = (x[1] * 255 / h).cast("uchar")
    b = ((x[0] + x[1]) * 255 / (w + h)).cast("uchar")
    img = r.bandjoin([g, b]).copy(interpretation="srgb")
    if alpha:
        img = img.bandjoin(128)
    kw = {"jpeg": {"Q": 90}, "png": {}, "webp": {"Q": 80}, "avif": {"Q": 60, "compression": "av1"}}
    img.write_to_file(str(path), **kw[fmt])
    return path


def jpeg_with_gps(path: Path) -> Path:
    from PIL import Image

    img = Image.new("RGB", (64, 48), (200, 120, 40))
    exif = Image.Exif()
    exif[0x010F] = "PhoneMaker"  # Make
    exif[0x8825] = {1: "S", 2: (7.0, 17.0, 0.0), 3: "E", 4: (112.0, 37.0, 0.0)}  # GPS IFD
    img.save(path, "JPEG", exif=exif)
    return path


def heic_photo(path: Path, w: int = 640, h: int = 480) -> Path:
    """iPhone-style HEIC. Needs the x265 encoder, installed in the dev image only."""
    img = pyvips.Image.new_from_file(str(photo(path.with_suffix(".src.png"), w, h, fmt="png")))
    img.heifsave(str(path), compression="hevc", Q=60)
    return path


def text_scan_pdf(path: Path, lines: tuple[str, ...], dpi: int = 300) -> Path:
    """An image-only PDF of printed text (no text layer), like a scanned handout."""
    src = path.with_suffix(".src.pdf")
    c = canvas.Canvas(str(src), pagesize=(595, 842))
    c.setFont("Helvetica", 22)
    for i, line in enumerate(lines):
        c.drawString(60, 760 - 40 * i, line)
    c.save()
    doc = pdfium.PdfDocument(src)
    try:
        img = doc[0].render(scale=dpi / 72, grayscale=True).to_pil()
    finally:
        doc.close()
    buf = path.with_suffix(".png")
    img.save(buf, dpi=(dpi, dpi))
    path.write_bytes(img2pdf.convert(str(buf)))
    return path


def rotated_blank_pdf(path: Path, rotate: int) -> Path:
    """One blank A6 page with /Rotate set, so any ink comes from the overlay."""
    src = path.with_suffix(".src.pdf")
    c = canvas.Canvas(str(src), pagesize=A6)
    c.showPage()
    c.save()
    with pikepdf.open(src) as pdf:
        pdf.pages[0].rotate(rotate, relative=False)
        pdf.save(path)
    return path


def ink_box(path: Path, page: int = 0, scale: float = 0.5) -> tuple[float, float, float, float]:
    """Bounding box of dark pixels as fractions (left, top, right, bottom) of the rendered page."""
    doc = pdfium.PdfDocument(path)
    try:
        img = doc[page].render(scale=scale, grayscale=True).to_pil()
    finally:
        doc.close()
    w, h = img.size
    box = img.point(lambda v: 255 if v < 128 else 0).getbbox()
    assert box, "page is blank"
    return box[0] / w, box[1] / h, box[2] / w, box[3] / h
