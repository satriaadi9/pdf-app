import subprocess
from pathlib import Path

import pikepdf

from app.engine.errors import EngineError

pikepdf.settings.set_flate_compression_level(9)


def open_pdf(path: Path) -> pikepdf.Pdf:
    try:
        return pikepdf.open(path)
    except pikepdf.PasswordError:
        raise EngineError("This PDF is password-protected. Remove the password first.") from None
    except pikepdf.PdfError:
        raise EngineError("This file is damaged or is not a valid PDF.") from None


def save_lossless(pdf: pikepdf.Pdf, dest: Path) -> Path:
    """Repack without touching content: identical rendering, usually smaller."""
    pdf.remove_unreferenced_resources()
    pdf.save(
        dest,
        compress_streams=True,
        recompress_flate=True,
        stream_decode_level=pikepdf.StreamDecodeLevel.generalized,
        object_stream_mode=pikepdf.ObjectStreamMode.generate,
        linearize=False,
    )
    return dest


def run(cmd: list[str], timeout: int) -> None:
    try:
        subprocess.run(cmd, check=True, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise EngineError("This file took too long to process.") from None
    except subprocess.CalledProcessError as exc:
        raise EngineError("This file could not be processed.") from exc
