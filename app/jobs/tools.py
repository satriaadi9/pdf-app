from collections.abc import Callable
from dataclasses import dataclass
from pathlib import PurePath
from typing import Any

from pydantic import BaseModel

from app.engine.options import (
    CompressOptions,
    ConvertImagesOptions,
    ImagesToPdfOptions,
    MergeOptions,
    OcrOptions,
    OrganizeOptions,
    PageNumbersOptions,
    PdfToImagesOptions,
    ProtectOptions,
    SplitOptions,
    UnlockOptions,
    WatermarkOptions,
)
from app.policy import Policy
from app.queues import FAST, HEAVY

PDF = frozenset({"application/pdf"})
PASSWORD = frozenset({"password"})
IMAGES = frozenset({"image/jpeg", "image/png", "image/webp", "image/heic", "image/heif",
                    "image/avif", "image/tiff", "image/gif"})  # fmt: skip
IMAGE_EXTS = ".jpg,.jpeg,.png,.webp,.heic,.heif,.avif,.tif,.tiff,.gif"


@dataclass(frozen=True)
class Tool:
    key: str
    title: str
    summary: str
    queue: str
    accepts: frozenset[str]
    min_files: int
    max_files: int | None  # None → policy.max_files_per_job
    options: type[BaseModel]
    timeout: int  # seconds, enforced by killing the engine process
    suffix: str  # appended to the download name
    analyzer: str | None = None  # engine analyzer for a pre-start estimate
    # Sent only with POST /start, kept in Redis until the worker takes them, never in Postgres.
    secret_fields: frozenset[str] = frozenset()
    # Options the worker sets from the admin policy, overriding whatever the client sent.
    policy_options: Callable[[Policy], dict[str, Any]] | None = None

    @property
    def takes_images(self) -> bool:
        return self.accepts == IMAGES

    @property
    def accepts_label(self) -> str:
        return (
            "a supported image (JPG, PNG, WebP, HEIC, AVIF, TIFF, GIF)"
            if self.takes_images
            else "a PDF"
        )

    @property
    def accept_attr(self) -> str:
        return f"image/*,{IMAGE_EXTS}" if self.takes_images else "application/pdf,.pdf"


TOOLS: dict[str, Tool] = {
    t.key: t
    for t in [
        Tool("compress", "Compress PDF", "Make a PDF smaller without visible quality loss.",
             HEAVY, PDF, 1, 1, CompressOptions, 600, "compressed", "analyze:compress"),
        Tool("merge", "Merge PDFs", "Combine several PDFs into one, in the order you choose.",
             FAST, PDF, 2, None, MergeOptions, 120, "merged"),
        Tool("organize", "Organize pages", "Reorder, rotate or remove pages.",
             FAST, PDF, 1, 1, OrganizeOptions, 120, "organized"),
        Tool("split", "Split PDF", "Save page ranges as separate PDFs.",
             FAST, PDF, 1, 1, SplitOptions, 120, "split"),
        Tool("images-to-pdf", "Images to PDF", "Put photos or scans into one PDF, one per page.",
             FAST, IMAGES, 1, None, ImagesToPdfOptions, 180, "images"),
        Tool("pdf-to-images", "PDF to images", "Save each page as a PNG, JPG or WebP image.",
             HEAVY, PDF, 1, 1, PdfToImagesOptions, 300, "pages"),
        Tool("convert-images", "Convert images", "Change image format or size, e.g. HEIC to JPG.",
             FAST, IMAGES, 1, None, ConvertImagesOptions, 180, "converted"),
        Tool("protect", "Protect PDF", "Add a password, and optionally block printing or copying.",
             FAST, PDF, 1, 1, ProtectOptions, 120, "protected", secret_fields=PASSWORD),
        Tool("unlock", "Unlock PDF", "Remove the password from a PDF you can open.",
             FAST, PDF, 1, 1, UnlockOptions, 120, "unlocked", secret_fields=PASSWORD),
        Tool("watermark", "Watermark", "Stamp text such as DRAFT or CONFIDENTIAL across pages.",
             FAST, PDF, 1, 1, WatermarkOptions, 120, "watermarked"),
        Tool("page-numbers", "Page numbers", "Add page numbers to every page.",
             FAST, PDF, 1, 1, PageNumbersOptions, 120, "numbered"),
        Tool("ocr", "Make searchable (OCR)", "Recognise text in scans so it can be searched.",
             HEAVY, PDF, 1, 1, OcrOptions, 900, "ocr",
             policy_options=lambda p: {"max_pages": p.max_ocr_pages}),
    ]
}  # fmt: skip

# Home page sections, in display order.
GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("PDF", ("compress", "merge", "organize", "split")),
    ("Convert", ("images-to-pdf", "pdf-to-images", "convert-images")),
    ("Protect and stamp", ("protect", "unlock", "watermark", "page-numbers", "ocr")),
)

TOOLS_BY_QUEUE: dict[str, frozenset[str]] = {
    q: frozenset(k for k, t in TOOLS.items() if t.queue == q) for q in (FAST, HEAVY)
}


def result_name(tool: Tool, display_name: str | None, outputs: list[PurePath]) -> str:
    stem = PurePath(display_name or "file").stem or "file"
    if len(outputs) > 1:
        return f"{stem}-{tool.suffix}.zip"
    out = outputs[0]
    if tool.key in ("split", "pdf-to-images"):  # a single range or page: say which
        return f"{stem}-{out.stem}{out.suffix}"
    if tool.key == "convert-images":
        return f"{stem}{out.suffix}"
    return f"{stem}-{tool.suffix}{out.suffix}"
