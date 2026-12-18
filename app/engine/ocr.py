"""Searchable PDFs with OCRmyPDF + Tesseract. Pages that already have text are left alone."""

import logging
import os
from pathlib import Path

import ocrmypdf
from ocrmypdf import exceptions as ocr_errors

from app.engine.errors import EngineError
from app.engine.options import OcrOptions
from app.engine.pdf import open_pdf

TESSERACT_PAGE_TIMEOUT = 180


def ocr(inputs: list[Path], opts: OcrOptions, out_dir: Path) -> list[Path]:
    [path] = inputs
    with open_pdf(path) as pdf:
        count = len(pdf.pages)
    if count > opts.max_pages:
        raise EngineError(
            f"This PDF has {count} pages; OCR handles at most {opts.max_pages} per file."
        )
    logging.getLogger("ocrmypdf").setLevel(logging.ERROR)  # its INFO lines include file paths
    dest = out_dir / "result.pdf"
    try:
        ocrmypdf.ocr(
            path,
            dest,
            language=opts.language.split("+"),
            skip_text=opts.mode == "skip",
            redo_ocr=opts.mode == "redo",
            deskew=opts.deskew,
            rotate_pages=True,  # sets /Rotate only; no re-encoding
            output_type="pdf",  # PDF/A would rewrite the whole file through Ghostscript
            optimize=1,  # lossless only
            jobs=min(4, os.cpu_count() or 1),
            tesseract_timeout=TESSERACT_PAGE_TIMEOUT,
            progress_bar=False,
        )
    except ocr_errors.EncryptedPdfError:
        raise EngineError("This PDF is password-protected. Remove the password first.") from None
    except ocr_errors.DigitalSignatureError:
        raise EngineError(
            "This PDF is digitally signed; adding text would break the signature."
        ) from None
    except ocr_errors.PriorOcrFoundError:
        raise EngineError("This PDF already has text. Choose 'Replace existing text'.") from None
    except (ocr_errors.InputFileError, ocr_errors.UnsupportedImageFormatError):
        raise EngineError("This PDF could not be read for OCR.") from None
    return [dest]
