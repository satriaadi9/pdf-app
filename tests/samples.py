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
