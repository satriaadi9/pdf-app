"""Image ↔ PDF conversions.

images_to_pdf  JPEG/PNG/TIFF/GIF are embedded by img2pdf without re-encoding; HEIC/WebP/AVIF/BMP
               (and PNGs with alpha) are converted with libvips first.
pdf_to_images  PDFium renders each page; PNG/JPEG/WebP via Pillow.
convert_images libvips: format, quality, optional resize; metadata dropped unless asked.
"""

from pathlib import Path

import img2pdf
import magic
import pypdfium2 as pdfium
import pyvips

from app.engine.errors import EngineError
from app.engine.options import ConvertImagesOptions, ImagesToPdfOptions, PdfToImagesOptions
from app.engine.organize import parse_ranges

MM = 72 / 25.4
PAGE_SIZES_PT = {"a4": (210 * MM, 297 * MM), "letter": (8.5 * 72, 11 * 72)}
NATIVE_FOR_PDF = {"image/jpeg", "image/png", "image/tiff", "image/gif"}
LOSSY_SOURCES = {"image/heic", "image/heif", "image/webp", "image/avif"}
MAX_RENDER_PAGES = 500

SAVE_ARGS = {
    "jpeg": {
        "suffix": ".jpg",
        "kw": lambda q: {"Q": q, "optimize_coding": True, "interlace": True},
    },
    "png": {"suffix": ".png", "kw": lambda q: {"compression": 6}},
    "webp": {"suffix": ".webp", "kw": lambda q: {"Q": q, "effort": 4}},
    "avif": {"suffix": ".avif", "kw": lambda q: {"Q": q, "compression": "av1", "effort": 4}},
}


def _open_image(path: Path) -> pyvips.Image:
    try:
        return pyvips.Image.new_from_file(str(path), access="sequential").autorot()
    except pyvips.Error:
        raise EngineError("One of the images is damaged or in a format we can't read.") from None


def _flatten(img: pyvips.Image) -> pyvips.Image:
    return img.flatten(background=[255]) if img.hasalpha() else img


def _srgb(img: pyvips.Image) -> pyvips.Image:
    if img.interpretation not in ("srgb", "b-w", "rgb16", "grey16"):
        img = img.colourspace("srgb")
    return img


def _pdf_ready(path: Path, work: Path, index: int) -> Path:
    """Return a file img2pdf embeds as-is, converting only when it has to."""
    mime = magic.from_file(str(path), mime=True)
    img = _open_image(path)  # header only until pixels are needed
    if mime in NATIVE_FOR_PDF and not img.hasalpha():
        return path
    img = _srgb(_flatten(img))
    if mime in LOSSY_SOURCES:  # already lossy: high-quality JPEG keeps the size sane
        dest = work / f"{index:03d}.jpg"
        img.jpegsave(str(dest), Q=95, keep="icc")
    else:
        dest = work / f"{index:03d}.png"
        img.pngsave(str(dest), compression=6, keep="icc")
    return dest


def images_to_pdf(inputs: list[Path], opts: ImagesToPdfOptions, out_dir: Path) -> list[Path]:
    work = out_dir / ".work"
    work.mkdir(parents=True, exist_ok=True)
    ready = [str(_pdf_ready(p, work, i)) for i, p in enumerate(inputs)]

    layout = img2pdf.default_layout_fun
    if opts.page_size != "fit":
        w, h = PAGE_SIZES_PT[opts.page_size]
        if opts.orientation == "landscape":
            w, h = h, w
        border = (opts.margin_mm * MM, opts.margin_mm * MM)
        layout = img2pdf.get_layout_fun(
            pagesize=(w, h), border=border, fit=img2pdf.FitMode.into,
            auto_orient=opts.orientation == "auto",
        )  # fmt: skip
    dest = out_dir / "result.pdf"
    try:
        data = img2pdf.convert(ready, layout_fun=layout, rotation=img2pdf.Rotation.ifvalid)
    except Exception:
        raise EngineError("One of the images is damaged or in a format we can't read.") from None
    dest.write_bytes(data)
    for p in work.iterdir():
        p.unlink()
    work.rmdir()
    return [dest]


def pdf_to_images(inputs: list[Path], opts: PdfToImagesOptions, out_dir: Path) -> list[Path]:
    [path] = inputs
    try:
        doc = pdfium.PdfDocument(path)
    except pdfium.PdfiumError as exc:
        if "password" in str(exc).lower():
            raise EngineError(
                "This PDF is password-protected. Remove the password first."
            ) from None
        raise EngineError("This file is damaged or is not a valid PDF.") from None
    try:
        count = len(doc)
        if opts.pages.strip():
            pages = [p for a, b in parse_ranges(opts.pages, count) for p in range(a, b + 1)]
        else:
            pages = list(range(1, count + 1))
        if len(pages) > MAX_RENDER_PAGES:
            raise EngineError(
                f"That's {len(pages)} pages; convert at most {MAX_RENDER_PAGES} at once."
            )
        width = len(str(count))
        ext = SAVE_ARGS[opts.format]["suffix"]
        outputs = []
        for n in dict.fromkeys(pages):  # keep order, drop repeats
            image = doc[n - 1].render(scale=opts.dpi / 72).to_pil()
            dest = out_dir / f"page-{n:0{width}d}{ext}"
            if opts.format == "png":
                image.save(dest, "PNG", compress_level=6, dpi=(opts.dpi, opts.dpi))
            elif opts.format == "jpeg":
                image.convert("RGB").save(dest, "JPEG", quality=90, optimize=True,
                                          dpi=(opts.dpi, opts.dpi))  # fmt: skip
            else:
                image.save(dest, "WEBP", quality=85, method=4)
            outputs.append(dest)
        return outputs
    finally:
        doc.close()


def convert_images(inputs: list[Path], opts: ConvertImagesOptions, out_dir: Path) -> list[Path]:
    spec = SAVE_ARGS[opts.format]
    keep = "all" if opts.keep_metadata else "icc"
    outputs = []
    for path in inputs:
        if opts.max_size:
            try:
                img = pyvips.Image.thumbnail(
                    str(path), opts.max_size, height=opts.max_size, size="down"
                )
            except pyvips.Error:
                raise EngineError(
                    "One of the images is damaged or in a format we can't read."
                ) from None
        else:
            img = _open_image(path)
        if opts.format == "jpeg":
            img = _flatten(img)
        img = _srgb(img)
        dest = out_dir / f"{path.stem}{spec['suffix']}"
        try:
            img.write_to_file(str(dest), keep=keep, **spec["kw"](opts.quality))
        except pyvips.Error:
            raise EngineError("One of the images couldn't be converted.") from None
        outputs.append(dest)
    return outputs
