"""Watermarks and page numbers: a vector text overlay per page (reportlab), merged with pikepdf.

Content streams of the original pages are left as they are; the overlay is drawn on top.
Overlays are drawn at the page's visual size; qpdf's add_overlay undoes /Rotate, so text is upright.
"""

import io
import math
from collections.abc import Callable
from pathlib import Path

import pikepdf
from reportlab.lib.colors import Color
from reportlab.pdfgen.canvas import Canvas

from app.engine.options import PageNumbersOptions, WatermarkOptions
from app.engine.organize import parse_ranges
from app.engine.pdf import open_pdf, save_lossless

MM = 72 / 25.4
COLORS = {"gray": (0.45, 0.45, 0.45), "red": (0.8, 0.1, 0.1), "blue": (0.1, 0.25, 0.7)}
FORMATS = {
    "n": "{n}",
    "n_of_total": "{n} / {total}",
    "page_n_of_total": "Page {n} of {total}",
    "halaman_n_dari_total": "Halaman {n} dari {total}",
}

# Draws on a canvas whose coordinates are the visible page: (0, 0) bottom-left, size (w, h).
Draw = Callable[[Canvas, float, float], None]


def _visual_size(page: pikepdf.Page) -> tuple[float, float]:
    box = page.cropbox
    w, h = float(box[2]) - float(box[0]), float(box[3]) - float(box[1])
    return (h, w) if int(page.obj.get("/Rotate", 0)) % 180 else (w, h)


def _stamp(path: Path, out_dir: Path, draws: dict[int, Draw]) -> list[Path]:
    """draws maps a 0-based page index to what to draw on it."""
    with open_pdf(path) as pdf:
        buf = io.BytesIO()
        canvas = Canvas(buf, pageCompression=1)
        order = sorted(draws)
        for i in order:
            w, h = _visual_size(pdf.pages[i])
            canvas.setPageSize((w, h))
            draws[i](canvas, w, h)
            canvas.showPage()
        canvas.save()
        with pikepdf.open(io.BytesIO(buf.getvalue())) as overlay:
            for i, over in zip(order, overlay.pages, strict=True):
                page = pdf.pages[i]
                page.add_overlay(over, pikepdf.Rectangle(*[float(v) for v in page.cropbox]))
            return [save_lossless(pdf, out_dir / "result.pdf")]


def _page_count(path: Path) -> int:
    with open_pdf(path) as pdf:
        return len(pdf.pages)


def _selected(spec: str, count: int) -> list[int]:
    if not spec.strip():
        return list(range(count))
    return sorted({p - 1 for a, b in parse_ranges(spec, count) for p in range(a, b + 1)})


def watermark(inputs: list[Path], opts: WatermarkOptions, out_dir: Path) -> list[Path]:
    [path] = inputs
    r, g, b = COLORS[opts.color]
    color = Color(r, g, b, alpha=opts.opacity / 100)

    def draw(c: Canvas, w: float, h: float) -> None:
        width = c.stringWidth(opts.text, "Helvetica-Bold", opts.size)
        cos, sin = abs(math.cos(math.radians(opts.angle))), abs(math.sin(math.radians(opts.angle)))
        room = min(w / cos if cos > 1e-6 else math.inf, h / sin if sin > 1e-6 else math.inf)
        size = opts.size * min(1.0, 0.85 * room / max(width, 1))  # shrink long text to fit
        c.setFillColor(color)
        c.setFont("Helvetica-Bold", size)
        c.translate(w / 2, h / 2)
        c.rotate(opts.angle)
        c.drawCentredString(0, -size * 0.35, opts.text)

    pages = _selected(opts.pages, _page_count(path))
    return _stamp(path, out_dir, dict.fromkeys(pages, draw))


def page_numbers(inputs: list[Path], opts: PageNumbersOptions, out_dir: Path) -> list[Path]:
    [path] = inputs
    count = _page_count(path)
    first = 1 if opts.skip_first else 0
    total = opts.start + (count - first) - 1
    template = FORMATS[opts.format]
    vertical, horizontal = opts.position.split("-")
    margin = opts.margin_mm * MM

    def draw_for(label: str) -> Draw:
        def draw(c: Canvas, w: float, h: float) -> None:
            c.setFillColor(Color(0, 0, 0))
            c.setFont("Helvetica", opts.size)
            y = margin if vertical == "bottom" else h - margin - opts.size * 0.7
            if horizontal == "left":
                c.drawString(margin, y, label)
            elif horizontal == "right":
                c.drawRightString(w - margin, y, label)
            else:
                c.drawCentredString(w / 2, y, label)

        return draw

    draws = {
        i: draw_for(template.format(n=opts.start + i - first, total=total))
        for i in range(first, count)
    }
    if not draws:  # a one-page PDF with the first page skipped
        with open_pdf(path) as pdf:
            return [save_lossless(pdf, out_dir / "result.pdf")]
    return _stamp(path, out_dir, draws)
